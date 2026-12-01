"""Authenticated HTTP client for the Bizzdesign Open API."""

from __future__ import annotations

import os
import ssl
import sys
import time
from typing import Any, Iterator

import httpx

from . import __version__, store
from .auth import oauth
from .config import Profile


class AuthRequired(RuntimeError):
    pass


class ApiError(RuntimeError):
    def __init__(self, status: int, message: str, detail: str | None = None):
        super().__init__(f"HTTP {status}: {message}" + (f" ({detail})" if detail else ""))
        self.status, self.message, self.detail = status, message, detail


HINTS = {
    401: "the token was rejected",
    403: "access denied: the account or API client has no access to this repository or operation "
         "(audit events need an API client with the Admin permission)",
    404: "not found",
    429: "rate limited by Horizzon",
}


def tls_verify() -> bool | ssl.SSLContext:
    """Honour corporate CA bundles (common behind TLS-inspecting proxies)."""
    if os.environ.get("BZD_INSECURE") == "1":
        return False
    bundle = os.environ.get("BZD_CA_BUNDLE") or os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("SSL_CERT_FILE")
    return ssl.create_default_context(cafile=bundle) if bundle else True


def creds_from_env(instance: str | None) -> dict[str, Any] | None:
    """Pre-authenticated credentials from environment variables (CI, scripts)."""
    token, secret = os.environ.get("BZD_TOKEN"), os.environ.get("BZD_CLIENT_SECRET")
    if not (token or secret):
        return None
    if not instance:
        raise AuthRequired("BZD_INSTANCE must be set when using BZD_TOKEN or BZD_CLIENT_SECRET")
    if token:
        return {"type": "token", "instance": instance, "access_token": token,
                "expires_at": oauth.expiry(token), "ephemeral": True}
    client_id = os.environ.get("BZD_CLIENT_ID")
    if not client_id:
        raise AuthRequired("BZD_CLIENT_ID must be set together with BZD_CLIENT_SECRET")
    return {"type": "client", "instance": instance, "client_id": client_id, "client_secret": secret,
            "access_token": None, "expires_at": 0, "ephemeral": True}


class HorizzonClient:
    def __init__(self, profile: Profile, creds: dict[str, Any] | None = None, *, allow_relogin: bool = True,
                 timeout: float = 60.0, debug: bool = False):
        self.profile = profile
        self.verify = tls_verify()
        self.creds = creds or creds_from_env(profile.instance) or store.load(profile.name)
        if not self.creds:
            raise AuthRequired(f"Not signed in (profile '{profile.name}'). Run: bzd login")
        self.instance = self.creds["instance"].rstrip("/")
        self.api_base = f"/api/{profile.api_version}"
        self.allow_relogin = allow_relogin
        self.debug = debug or os.environ.get("BZD_DEBUG") == "1"
        self._dirty = False
        self.http = httpx.Client(
            base_url=self.instance, verify=self.verify, timeout=timeout, follow_redirects=False,
            headers={"Accept": "application/json", "User-Agent": f"bizzdesign-cli/{__version__}"},
        )

    # ---- auth plumbing -------------------------------------------------
    def _expired(self, margin: int = 30) -> bool:
        exp = self.creds.get("expires_at")
        return not self.creds.get("access_token") or (exp is not None and exp - time.time() < margin)

    def _renew(self, browser: bool = True) -> bool:
        """Get a fresh access token: refresh grant, client credentials, or (if *browser*) silent SSO sign-in."""
        c = self.creds
        if c["type"] == "token":
            return False
        if c["type"] == "client" or c.get("refresh_token"):
            try:
                self.creds = {**oauth.refresh(c, verify=self.verify), **({"ephemeral": True} if c.get("ephemeral") else {})}
                self._dirty = True
                return True
            except oauth.OAuthError as e:
                if c["type"] == "client":
                    raise AuthRequired(str(e)) from e
        if browser and c["type"] == "browser" and self.allow_relogin and not c.get("ephemeral"):
            from .auth.browser import silent_relogin
            sys.stderr.write("Horizzon session expired; renewing through SSO in the background...\n")
            new = silent_relogin(self.instance, self.profile.name, login_path=self.profile.login_path)
            if new:
                self.creds, self._dirty = new, True
                return True
        return False

    def save(self) -> None:
        if self._dirty and not self.creds.get("ephemeral"):
            store.save(self.profile.name, self.creds)
            self._dirty = False

    def close(self) -> None:
        self.save()
        self.http.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- requests ------------------------------------------------------
    def url(self, path: str) -> str:
        """Paths are relative to /api/<version> unless they already start with /api/ or /oauth/."""
        p = "/" + path.lstrip("/")
        if p.startswith("/api/") or p.startswith("/oauth/"):
            return p
        return self.api_base + p

    def request(self, method: str, path: str, **kw) -> httpx.Response:
        if self._expired() and not self._renew() and self.creds["type"] != "token":
            raise AuthRequired("Session expired. Run: bzd login")
        r = self._send(method, path, **kw)
        # A 401 on a token that has not expired yet: try the refresh grant, but do not replay the
        # browser sign-in (it would give the same kind of token).
        if r.status_code == 401 and self._renew(browser=self._expired()):
            r = self._send(method, path, **kw)
        if r.status_code == 401:
            hint = ""
            if self.creds["type"] == "browser":
                hint = (" If this persists right after `bzd login`, the Open API may not accept user sign-in tokens "
                        "on this tenant: use a named API client (`bzd login --method client`).")
            raise AuthRequired("Not authorised (401). Run: bzd login." + hint)
        if r.status_code >= 400:
            msg, detail = HINTS.get(r.status_code, r.reason_phrase), None
            try:
                body = r.json()
                detail = body.get("message") or body.get("error") or body.get("title") or None
            except ValueError:
                detail = r.text[:200].strip() or None
            raise ApiError(r.status_code, msg, detail)
        return r

    def _send(self, method: str, path: str, **kw) -> httpx.Response:
        headers = {**kw.pop("headers", {}), "Authorization": f"Bearer {self.creds['access_token']}"}
        url = self.url(path)
        for attempt in range(5):
            t0 = time.monotonic()
            r = self.http.request(method, url, headers=headers, **kw)
            if self.debug:
                sys.stderr.write(f"{method} {r.request.url} -> {r.status_code} "
                                 f"{len(r.content)}B {int((time.monotonic() - t0) * 1000)}ms\n")
            if r.status_code != 429 or attempt == 4:
                return r
            try:
                wait = min(float(r.headers.get("retry-after", "")), 30.0)
            except ValueError:
                wait = 2.0 ** attempt
            sys.stderr.write(f"Rate limited by Horizzon (429); retrying in {wait:.0f}s...\n")
            time.sleep(wait)
        return r  # pragma: no cover

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        r = self.request("GET", path, params={k: v for k, v in (params or {}).items() if v is not None})
        return r.json() if r.content else None

    def paged(self, path: str, params: dict[str, Any] | None = None, *, limit: int = 100,
              page_size: int = 1000, method: str = "GET", json_body: Any = None) -> Iterator[dict[str, Any]]:
        """Yield up to *limit* items from an offset-paged endpoint (``_items`` / ``_offset`` / ``_limit``).

        ``limit <= 0`` means all items.
        """
        got, offset = 0, 0
        while limit <= 0 or got < limit:
            n = page_size if limit <= 0 else min(page_size, limit - got)
            q = {**(params or {}), "offset": offset, "limit": n}
            q = {k: v for k, v in q.items() if v is not None}
            if method == "GET":
                body = self.request("GET", path, params=q).json()
            else:
                body = self.request(method, path, params=q, json=json_body).json()
            items = body.get("_items") if isinstance(body, dict) else body
            items = items or []
            yield from items[: (None if limit <= 0 else limit - got)]
            got += len(items)
            offset += len(items)
            if len(items) < n:
                break

    # ---- helpers -------------------------------------------------------
    def repositories(self) -> list[dict[str, Any]]:
        body = self.get_json("/repositories") or {}
        return body.get("_items", body if isinstance(body, list) else [])

    def resolve_repository(self, explicit: int | str | None = None) -> int:
        """Explicit value > profile default > the only repository available."""
        value = explicit if explicit not in (None, "") else self.profile.repository
        repos: list[dict[str, Any]] | None = None
        if value not in (None, ""):
            if str(value).isdigit():
                return int(value)
            repos = self.repositories()
            want = str(value).casefold()
            hits = [r for r in repos if str(r.get("masterCollaborationName", "")).casefold() == want]
            hits = hits or [r for r in repos if want in str(r.get("masterCollaborationName", "")).casefold()]
            if len(hits) == 1:
                return int(hits[0]["id"])
            raise LookupError(f"Repository '{value}' matches {len(hits)} repositories; use its id (bzd repos).")
        repos = repos if repos is not None else self.repositories()
        if len(repos) == 1:
            return int(repos[0]["id"])
        if not repos:
            raise LookupError("No repository is visible with these credentials (check the API client's model package access).")
        names = ", ".join(f"{r['id']} ({r.get('masterCollaborationName')})" for r in repos[:10])
        raise LookupError(f"Several repositories are available; pass -r <id> or run "
                          f"`bzd configure --repository <id>`. Repositories: {names}")
