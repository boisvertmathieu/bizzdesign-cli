"""Interactive single sign-on through a real browser window (Playwright).

The user signs in to Horizzon exactly as usual: the web application redirects to
the identity provider configured for the tenant (SAML 2.0, Entra ID, AD FS, or
e-mail and password), MFA included, then comes back to
``https://<org>.horizzon.cloud/callback``. The web application is a *public*
OAuth client of the Horizzon authorization server: on ``/callback`` it exchanges
the authorization code at the token endpoint and receives a short-lived access
token (JWT) and, depending on the tenant settings, a refresh token.

``bzd`` does not need to know the client id or the exact endpoints in advance. It
watches the browser and keeps, in order of preference:

1. the answer of the token request made by the web application (access token,
   refresh token, token URL and the public ``client_id`` from the request body),
   so that ``bzd`` can later renew the access token itself;
2. otherwise the bearer token the web application sends to ``/api/...``;
3. otherwise an access token found in the page's web storage (OIDC libraries keep
   it there).

Only tokens coming from the tenant's own domain are considered. A persistent
browser profile is kept so that the identity provider's "stay signed in" cookies
survive: when the refresh token has expired, ``silent_relogin`` replays the
sign-in headlessly, without a window, as long as the IdP session is valid.

On Ubuntu under WSL the window is shown through WSLg. Without a display, use
``bzd login --method token`` (paste a token from the browser DevTools) or a named
API client (``--method client``).
"""

from __future__ import annotations

import os
import time
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from ..config import state_dir
from .oauth import expiry, jwt_claims, looks_like_jwt

SIGN_IN_PATH_MARKERS = ("/callback", "/login", "/signin", "/sign-in", "/oauth/", "/connect/", "/saml", "/sso")

_STORAGE_SCAN_JS = """() => {
  const out = [];
  for (const store of [window.sessionStorage, window.localStorage]) {
    try {
      for (let i = 0; i < store.length; i++) {
        const k = store.key(i);
        out.push([k, store.getItem(k)]);
      }
    } catch (e) {}
  }
  return out;
}"""


class BrowserLoginError(RuntimeError):
    pass


def browser_profile_dir(profile: str) -> str:
    d = state_dir() / "browser-profile" / profile
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return str(d)


def _launch(pw, profile: str, headless: bool):
    kwargs: dict[str, Any] = {"headless": headless, "viewport": None if not headless else {"width": 1280, "height": 900}}
    exe = os.environ.get("BZD_BROWSER_PATH")
    channel = os.environ.get("BZD_BROWSER_CHANNEL")  # e.g. "chrome" or "msedge" if installed in WSL
    if exe:
        kwargs["executable_path"] = exe
    elif channel:
        kwargs["channel"] = channel
    if os.environ.get("BZD_BROWSER_NO_SANDBOX"):
        kwargs["args"] = ["--no-sandbox"]
    try:
        return pw.chromium.launch_persistent_context(browser_profile_dir(profile), **kwargs)
    except Exception as e:  # pragma: no cover - environment specific
        raise BrowserLoginError(
            f"Could not start the browser: {e}\n"
            'Install it with:  "$(uv tool dir)/bizzdesign-cli/bin/playwright" install --with-deps chromium\n'
            "(from a source checkout: uv run playwright install --with-deps chromium)\n"
            "On WSL, a visible window needs WSLg; otherwise use `bzd login --method token` or `--method client`."
        ) from e


def same_tenant_domain(url: str, instance: str) -> bool:
    """True for the instance host and hosts of the same parent domain (e.g. *.horizzon.cloud)."""
    host = (urlparse(url).hostname or "").lower()
    inst = (urlparse(instance).hostname or "").lower()
    if not host or not inst:
        return False
    if host == inst:
        return True
    labels = inst.split(".")
    if len(labels) < 3:  # IP address, localhost or bare domain: exact match only
        return False
    return host.endswith("." + ".".join(labels[-2:]))


class TokenCatcher:
    """Collects OAuth tokens from browser traffic and storage. Independent of Playwright for testing."""

    def __init__(self, instance: str):
        self.instance = instance
        self.token_response: dict[str, Any] | None = None
        self.api_bearer: str | None = None
        self.storage_token: dict[str, Any] | None = None

    # Called with (url, method, post_data, response_json)
    def on_token_response(self, url: str, method: str, post_data: str | None, body: Any) -> None:
        if method != "POST" or not isinstance(body, dict) or not looks_like_jwt(body.get("access_token")):
            return
        if not same_tenant_domain(url, self.instance):
            return
        form = {k: v[0] for k, v in parse_qs(post_data or "").items()}
        if form.get("grant_type") == "client_credentials":
            return
        self.token_response = {
            "access_token": body["access_token"],
            "refresh_token": body.get("refresh_token"),
            "expires_in": body.get("expires_in"),
            "token_url": url.split("?", 1)[0],
            "client_id": form.get("client_id"),
            "grant_type": form.get("grant_type"),
        }

    def on_request(self, url: str, headers: dict[str, str]) -> None:
        if not same_tenant_domain(url, self.instance) or "/api/" not in urlparse(url).path:
            return
        auth = headers.get("authorization") or headers.get("Authorization") or ""
        if auth.lower().startswith("bearer ") and looks_like_jwt(auth[7:].strip()):
            self.api_bearer = auth[7:].strip()

    def on_storage(self, items: list[list[str]]) -> None:
        import json
        best: dict[str, Any] | None = None
        for key, raw in items:
            if not raw:
                continue
            cand: dict[str, Any] | None = None
            if looks_like_jwt(raw):
                cand = {"access_token": raw}
            else:
                try:
                    data = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if isinstance(data, dict) and looks_like_jwt(data.get("access_token")):
                    cand = {"access_token": data["access_token"], "refresh_token": data.get("refresh_token"),
                            "expires_in": data.get("expires_in")}
                    # oidc-client-ts keys look like "oidc.user:<authority>:<client_id>"
                    if key.startswith("oidc.user:") and key.count(":") >= 2:
                        cand["client_id"] = key.rsplit(":", 1)[1]
                        cand["token_url"] = key[len("oidc.user:"):].rsplit(":", 1)[0].rstrip("/") + "/oauth/token"
            if cand and (best is None or (cand.get("refresh_token") and not best.get("refresh_token"))):
                best = cand
        if best:
            self.storage_token = best

    @staticmethod
    def _fresh(tok: dict[str, Any]) -> bool:
        exp = expiry(tok["access_token"], tok.get("expires_in"))
        return exp is None or exp > time.time() + 15 or bool(tok.get("refresh_token"))

    def result(self) -> dict[str, Any] | None:
        candidates = [(self.token_response, "token-response"),
                      ({"access_token": self.api_bearer} if self.api_bearer else None, "api-request"),
                      (self.storage_token, "web-storage")]
        for tok, source in candidates:
            if tok and self._fresh(tok):
                return {**tok, "source": source}
        return None


def _signed_in_page(context, instance: str) -> bool:
    host = urlparse(instance).hostname
    for p in context.pages:
        u = urlparse(p.url)
        if u.hostname == host and not any(m in u.path.lower() for m in SIGN_IN_PATH_MARKERS):
            return True
    return False


def make_browser_creds(instance: str, tok: dict[str, Any]) -> dict[str, Any]:
    claims = jwt_claims(tok["access_token"])
    return {
        "type": "browser",
        "instance": instance,
        "access_token": tok["access_token"],
        "refresh_token": tok.get("refresh_token"),
        "expires_at": expiry(tok["access_token"], tok.get("expires_in")),
        "token_url": tok.get("token_url"),
        "client_id": tok.get("client_id") or claims.get("client_id") or claims.get("azp"),
        "source": tok.get("source"),
        "obtained_at": int(time.time()),
    }


def browser_login(instance: str, profile: str, *, login_path: str = "", headless: bool = False,
                  timeout: float = 300.0, status: Callable[[str], None] = lambda s: None,
                  _page_hook: Callable[[Any], None] | None = None) -> dict[str, Any]:
    """Open Horizzon, wait for the user to finish SSO, return OAuth credentials."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise BrowserLoginError(
            "Browser sign-in needs Playwright. Reinstall with the 'browser' extra:\n"
            '  uv tool install --force "bizzdesign-cli[browser] @ git+https://github.com/boisvertmathieu/bizzdesign-cli.git"\n'
            '  "$(uv tool dir)/bizzdesign-cli/bin/playwright" install --with-deps chromium'
        ) from e

    catcher = TokenCatcher(instance)

    def on_response(resp):
        try:
            req = resp.request
            if req.method != "POST" or "json" not in (resp.headers.get("content-type") or ""):
                return
            catcher.on_token_response(resp.url, req.method, req.post_data, resp.json())
        except Exception:
            pass

    def on_request(req):
        try:
            catcher.on_request(req.url, req.headers)
        except Exception:
            pass

    def is_token_url(url: str) -> bool:
        path = urlparse(url).path.lower()
        return same_tenant_domain(url, instance) and path.rstrip("/").endswith("/token")

    def on_token_route(route):
        # The web application navigates away right after the token exchange, which makes the
        # response body unreadable from a plain listener: fetch it here, then hand it back.
        req = route.request
        if req.method != "POST":
            return route.continue_()
        try:
            resp = route.fetch()
        except Exception:
            return route.continue_()
        try:
            if "json" in (resp.headers.get("content-type") or ""):
                catcher.on_token_response(req.url, req.method, req.post_data, resp.json())
        except Exception:
            pass
        route.fulfill(response=resp)

    start_url = f"{instance}/{login_path.lstrip('/')}"
    with sync_playwright() as pw:
        ctx = _launch(pw, profile, headless)
        try:
            ctx.route(is_token_url, on_token_route)
            ctx.on("response", on_response)
            ctx.on("request", on_request)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(start_url, wait_until="domcontentloaded")
            if _page_hook:
                _page_hook(page)
            status("Complete the sign-in in the browser window (SSO / MFA)...")
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if not ctx.pages:
                    raise BrowserLoginError("The browser window was closed before sign-in completed.")
                if _signed_in_page(ctx, instance):
                    if not catcher.result():
                        for p in ctx.pages:
                            try:
                                catcher.on_storage(p.evaluate(_STORAGE_SCAN_JS))
                            except Exception:
                                pass
                    tok = catcher.result()
                    if tok:
                        return make_browser_creds(instance, tok)
                ctx.pages[0].wait_for_timeout(500)
            raise BrowserLoginError(f"Timed out after {int(timeout)}s waiting for sign-in.")
        finally:
            ctx.close()


def silent_relogin(instance: str, profile: str, *, login_path: str = "", timeout: float = 25.0) -> dict[str, Any] | None:
    """Renew the tokens headlessly with the identity provider cookies kept in the browser profile."""
    try:
        return browser_login(instance, profile, login_path=login_path, headless=True, timeout=timeout)
    except Exception:
        return None
