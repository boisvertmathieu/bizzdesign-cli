"""Browser SSO sign-in in a real (headless) Chromium against the fake tenant and IdP."""

import time

import pytest
from click.testing import CliRunner

from bzdcli import store
from bzdcli.auth.browser import browser_login, silent_relogin
from bzdcli.cli import main
from bzdcli.client import HorizzonClient
from bzdcli.config import Config
from fake_horizzon import PASSWORD, PUBLIC_CLIENT, R1

pytestmark = pytest.mark.usefixtures("browser_available")


def sign_in(page):
    """What the user does in the window: the corporate sign-in form of the IdP."""
    page.wait_for_selector("#username", timeout=15000)
    page.fill("#username", "jdoe")
    page.fill("#password", PASSWORD)
    page.click("#submit")


def test_browser_login_captures_tokens_and_refreshes(fake):
    creds = browser_login(fake.url, "default", headless=True, timeout=60, _page_hook=sign_in)
    assert creds["type"] == "browser" and creds["source"] == "token-response"
    assert creds["client_id"] == PUBLIC_CLIENT and creds["refresh_token"]
    assert creds["token_url"] == f"{fake.url}/oauth/token"
    # The code exchange made by the web application used PKCE; bzd never saw the code verifier.
    assert any(r.get("grant_type") == "authorization_code" and r.get("code_verifier") for r in fake.state.token_requests)

    store.save("default", creds)
    p = Config.load().profile()
    p.instance = fake.url
    with HorizzonClient(p) as cl:
        assert [r["id"] for r in cl.repositories()] == [171, 172]

    # Expired access token: renewed with the refresh token, no browser.
    creds = store.load("default")
    creds["expires_at"] = int(time.time()) - 1
    store.save("default", creds)
    with HorizzonClient(p, allow_relogin=False) as cl:
        assert cl.repositories()
    new = store.load("default")
    assert new["access_token"] != creds["access_token"] and new["refresh_token"] != creds["refresh_token"]
    assert fake.state.token_requests[-1]["grant_type"] == "refresh_token"
    assert fake.state.token_requests[-1]["client_id"] == PUBLIC_CLIENT


def test_silent_relogin_uses_idp_session(fake):
    browser_login(fake.url, "default", headless=True, timeout=60, _page_hook=sign_in)
    # New browser process: the Horizzon session cookie is gone, the IdP's persistent cookie remains.
    t0 = time.monotonic()
    creds = silent_relogin(fake.url, "default", timeout=30)
    assert creds and creds["refresh_token"] and time.monotonic() - t0 < 30


def test_expired_refresh_token_falls_back_to_silent_sso(fake):
    creds = browser_login(fake.url, "default", headless=True, timeout=60, _page_hook=sign_in)
    fake.state.refresh_tokens.clear()  # refresh token expired on the server
    creds["expires_at"] = int(time.time()) - 1
    store.save("default", creds)
    p = Config.load().profile()
    p.instance = fake.url
    with HorizzonClient(p) as cl:
        assert cl.resolve_repository(R1) == R1 and cl.repositories()
    assert store.load("default")["access_token"] != creds["access_token"]


def test_web_app_without_refresh_token(fake):
    fake.state.issue_refresh_to_web = False
    creds = browser_login(fake.url, "default", headless=True, timeout=60, _page_hook=sign_in)
    assert creds["source"] == "token-response" and not creds["refresh_token"]


def test_cli_login_command(fake, monkeypatch):
    import bzdcli.auth.browser as b
    real = b.browser_login
    monkeypatch.setattr(b, "browser_login", lambda *a, **kw: real(*a, **{**kw, "headless": True, "_page_hook": sign_in}))
    r = CliRunner()
    assert r.invoke(main, ["configure", "--instance", fake.url]).exit_code == 0
    res = r.invoke(main, ["login", "--timeout", "60"])
    assert res.exit_code == 0, res.stderr
    assert "jdoe@example.com" in res.stderr and "2 repository(ies) visible" in res.stderr
