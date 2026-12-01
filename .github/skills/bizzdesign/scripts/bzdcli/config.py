"""Profiles, paths and environment overrides."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

APP = "bzdcli"
DEFAULT_DOMAIN = "horizzon.cloud"
DEFAULT_API_VERSION = "3.0"


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


def config_dir() -> Path:
    return Path(os.environ.get("BZD_CONFIG_DIR") or _xdg("XDG_CONFIG_HOME", ".config") / APP)


def state_dir() -> Path:
    return Path(os.environ.get("BZD_STATE_DIR") or _xdg("XDG_STATE_HOME", ".local/state") / APP)


def config_file() -> Path:
    return config_dir() / "config.json"


def normalize_instance(value: str) -> str:
    """Accept 'acme', 'acme.horizzon.cloud' or a full URL; return 'https://host[:port]'."""
    v = value.strip().rstrip("/")
    if not v:
        raise ValueError("instance is empty")
    if "://" not in v:
        if "." not in v and ":" not in v:
            v = f"{v}.{DEFAULT_DOMAIN}"
        v = f"https://{v}"
    scheme, rest = v.split("://", 1)
    return f"{scheme}://{rest.split('/', 1)[0]}"


@dataclass
class Profile:
    name: str
    instance: str | None = None
    auth_method: str = "browser"  # browser | client | token
    client_id: str | None = None  # named API client (client credentials)
    api_version: str = DEFAULT_API_VERSION
    repository: int | None = None  # default repository id
    language: str = "en"  # preferred language for object names
    login_path: str = ""  # page that starts the SSO sign-in (default: the home page)

    def to_dict(self) -> dict[str, Any]:
        return {
            "instance": self.instance,
            "auth_method": self.auth_method,
            "client_id": self.client_id,
            "api_version": self.api_version,
            "repository": self.repository,
            "language": self.language,
            "login_path": self.login_path,
        }

    @classmethod
    def from_dict(cls, name: str, d: dict[str, Any]) -> "Profile":
        p = cls(name=name)
        for k in ("instance", "auth_method", "client_id", "api_version", "repository", "language", "login_path"):
            if d.get(k) not in (None, ""):
                setattr(p, k, d[k])
        return p


class Config:
    def __init__(self, data: dict[str, Any] | None = None):
        self.data = data or {"default_profile": "default", "profiles": {}}

    @classmethod
    def load(cls) -> "Config":
        f = config_file()
        if f.exists():
            return cls(json.loads(f.read_text()))
        return cls()

    def save(self) -> None:
        f = config_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(self.data, indent=2) + "\n")

    def profile(self, name: str | None = None) -> Profile:
        name = name or os.environ.get("BZD_PROFILE") or self.data.get("default_profile") or "default"
        p = Profile.from_dict(name, self.data.get("profiles", {}).get(name, {}))
        if os.environ.get("BZD_INSTANCE"):
            p.instance = normalize_instance(os.environ["BZD_INSTANCE"])
        if os.environ.get("BZD_REPOSITORY"):
            p.repository = int(os.environ["BZD_REPOSITORY"])
        if os.environ.get("BZD_CLIENT_ID"):
            p.client_id = os.environ["BZD_CLIENT_ID"]
        return p

    def has_profile(self, name: str) -> bool:
        return name in self.data.get("profiles", {})

    def put_profile(self, p: Profile, make_default: bool = False) -> None:
        self.data.setdefault("profiles", {})[p.name] = p.to_dict()
        if make_default or not self.data.get("default_profile"):
            self.data["default_profile"] = p.name
