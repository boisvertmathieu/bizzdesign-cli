"""OAuth 2.0 against the Horizzon authorization server.

Observed in the Bizzdesign Open API documentation (see docs/reverse-engineering.md):

* Token endpoint: ``https://<org>.horizzon.cloud/oauth/token`` (same host as the
  web application and the Enterprise Studio clients).
* Named API clients use ``grant_type=client_credentials`` with ``client_id`` and
  ``client_secret`` sent as ``application/x-www-form-urlencoded``. The answer is
  a JWT ``access_token`` with ``expires_in``; 401 means bad credentials, 403 means
  the licence does not include the Open API.
* The web application and the Activity Console are *public* and *confidential*
  OAuth clients of the same server. Their access tokens are short-lived (300 s by
  default for the web application) and renewed with a refresh token (1 day by
  default for public clients). ``refresh()`` reuses the token endpoint and the
  public ``client_id`` captured during the browser sign-in.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import httpx

TOKEN_PATH = "/oauth/token"


class OAuthError(RuntimeError):
    pass


def jwt_claims(token: str | None) -> dict[str, Any]:
    """Decode a JWT payload without verifying it (display and expiry only)."""
    if not token or token.count(".") != 2:
        return {}
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
        return data if isinstance(data, dict) else {}
    except (ValueError, json.JSONDecodeError):
        return {}


def looks_like_jwt(value: Any) -> bool:
    return isinstance(value, str) and value.count(".") == 2 and value.startswith("eyJ") and len(value) > 40


def expiry(access_token: str, expires_in: Any = None) -> int | None:
    exp = jwt_claims(access_token).get("exp")
    if isinstance(exp, (int, float)):
        return int(exp)
    if expires_in not in (None, ""):
        try:
            return int(time.time()) + int(expires_in)
        except (TypeError, ValueError):
            return None
    return None


def _post_token(instance: str, data: dict[str, str], verify: Any, token_url: str | None = None) -> dict[str, Any]:
    url = token_url or f"{instance}{TOKEN_PATH}"
    try:
        with httpx.Client(verify=verify, timeout=30) as c:
            r = c.post(url, data=data, headers={"Accept": "application/json"})
    except httpx.HTTPError as e:
        raise OAuthError(f"Cannot reach the token endpoint {url}: {e}") from e
    if r.status_code == 401:
        raise OAuthError("Token endpoint returned 401: invalid client_id / client_secret (or expired refresh token).")
    if r.status_code == 403:
        raise OAuthError("Token endpoint returned 403: the licence does not include the Bizzdesign Open API, "
                         "or this client is not allowed.")
    try:
        body = r.json()
    except ValueError:
        body = {"error": r.text[:200]}
    if r.status_code != 200 or "access_token" not in body:
        detail = body.get("error_description") or body.get("error") or body.get("message") or body
        raise OAuthError(f"Token endpoint returned {r.status_code}: {detail}")
    return body


def client_credentials(instance: str, client_id: str, client_secret: str, *, verify: Any = True) -> dict[str, Any]:
    """Get an access token for a named API client (Horizzon > Clients)."""
    if not client_id or not client_secret:
        raise OAuthError("A client_id and a client_secret are required (Horizzon > Clients > Create API client).")
    tok = _post_token(instance, {"grant_type": "client_credentials", "client_id": client_id,
                                 "client_secret": client_secret}, verify)
    return {
        "type": "client",
        "instance": instance,
        "client_id": client_id,
        "client_secret": client_secret,
        "access_token": tok["access_token"],
        "expires_at": expiry(tok["access_token"], tok.get("expires_in")),
        "obtained_at": int(time.time()),
    }


def refresh(creds: dict[str, Any], *, verify: Any = True) -> dict[str, Any]:
    """Renew an expired access token. Returns updated credentials."""
    if creds.get("type") == "client":
        return client_credentials(creds["instance"], creds["client_id"], creds["client_secret"], verify=verify)
    if not creds.get("refresh_token"):
        raise OAuthError("No refresh token stored; run `bzd login` again.")
    data = {"grant_type": "refresh_token", "refresh_token": creds["refresh_token"]}
    if creds.get("client_id"):
        data["client_id"] = creds["client_id"]
    tok = _post_token(creds["instance"], data, verify, creds.get("token_url"))
    new = dict(creds)
    new["access_token"] = tok["access_token"]
    new["refresh_token"] = tok.get("refresh_token") or creds["refresh_token"]
    new["expires_at"] = expiry(tok["access_token"], tok.get("expires_in"))
    new["refreshed_at"] = int(time.time())
    return new
