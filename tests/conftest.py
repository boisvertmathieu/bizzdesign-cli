import os
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_horizzon import FakeHorizzon  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BZD_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("BZD_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BZD_NO_KEYRING", "1")
    # Local fake servers must never go through an outbound proxy.
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    monkeypatch.setenv("no_proxy", "localhost,127.0.0.1")
    for k in list(os.environ):
        if k.startswith("BZD_") and k not in ("BZD_BROWSER_PATH", "BZD_CONFIG_DIR", "BZD_STATE_DIR", "BZD_NO_KEYRING"):
            monkeypatch.delenv(k, raising=False)
    yield


@pytest.fixture
def fake():
    with FakeHorizzon() as f:
        yield f


@pytest.fixture
def unused_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def browser_available():
    """Skip browser tests when Playwright or a Chromium build is missing."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright not installed")
    try:
        with sync_playwright() as pw:
            kw = {"executable_path": os.environ["BZD_BROWSER_PATH"]} if os.environ.get("BZD_BROWSER_PATH") else {}
            pw.chromium.launch(**kw).close()
    except Exception as e:  # pragma: no cover - environment specific
        pytest.skip(f"Chromium not available: {e}")
