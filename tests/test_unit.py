import json
import time

import pytest

from bzdcli import model
from bzdcli.auth.browser import TokenCatcher, same_tenant_domain
from bzdcli.auth.oauth import expiry, jwt_claims, looks_like_jwt
from bzdcli.config import normalize_instance
from fake_horizzon import make_jwt


@pytest.mark.parametrize("value,expected", [
    ("acme", "https://acme.horizzon.cloud"),
    ("acme.horizzon.cloud", "https://acme.horizzon.cloud"),
    ("https://acme.horizzon.cloud/", "https://acme.horizzon.cloud"),
    ("https://acme.horizzon.cloud/models/1", "https://acme.horizzon.cloud"),
    ("http://127.0.0.1:8080", "http://127.0.0.1:8080"),
    ("ea.example.com", "https://ea.example.com"),
])
def test_normalize_instance(value, expected):
    assert normalize_instance(value) == expected


def test_jwt_helpers():
    tok = make_jwt({"sub": "jdoe", "exp": 2_000_000_000})
    assert looks_like_jwt(tok)
    assert jwt_claims(tok)["sub"] == "jdoe"
    assert expiry(tok) == 2_000_000_000
    assert jwt_claims("not-a-jwt") == {}
    assert abs(expiry("opaque", 60) - (time.time() + 60)) < 5


def test_same_tenant_domain():
    inst = "https://acme.horizzon.cloud"
    assert same_tenant_domain("https://acme.horizzon.cloud/oauth/token", inst)
    assert same_tenant_domain("https://auth.horizzon.cloud/oauth/token", inst)
    assert not same_tenant_domain("https://login.microsoftonline.com/x/oauth2/v2.0/token", inst)
    assert not same_tenant_domain("http://127.0.0.2/oauth/token", "http://127.0.0.1:9")


def test_token_catcher_prefers_token_response():
    inst = "https://acme.horizzon.cloud"
    c = TokenCatcher(inst)
    user = make_jwt({"sub": "jdoe", "exp": int(time.time()) + 300})
    # Tokens from the identity provider's own domain are ignored.
    c.on_token_response("https://login.microsoftonline.com/t/oauth2/v2.0/token", "POST", "", {"access_token": user})
    assert c.result() is None
    c.on_request(f"{inst}/api/3.0/repositories", {"authorization": f"Bearer {user}"})
    assert c.result()["source"] == "api-request"
    c.on_token_response(f"{inst}/oauth/token", "POST",
                        "grant_type=authorization_code&client_id=horizzon-web&code=x", 
                        {"access_token": user, "refresh_token": "r1", "expires_in": 300})
    r = c.result()
    assert r["source"] == "token-response" and r["client_id"] == "horizzon-web" and r["refresh_token"] == "r1"
    assert r["token_url"] == f"{inst}/oauth/token"


def test_token_catcher_ignores_client_credentials_and_stale_storage():
    inst = "https://acme.horizzon.cloud"
    c = TokenCatcher(inst)
    tok = make_jwt({"exp": int(time.time()) + 300})
    c.on_token_response(f"{inst}/oauth/token", "POST", "grant_type=client_credentials&client_id=x", {"access_token": tok})
    assert c.result() is None
    stale = make_jwt({"exp": int(time.time()) - 10})
    c.on_storage([["hz.tokens", json.dumps({"access_token": stale})]])
    assert c.result() is None
    c.on_storage([[f"oidc.user:{inst}:web-client", json.dumps({"access_token": tok, "refresh_token": "r"})]])
    r = c.result()
    assert r["source"] == "web-storage" and r["client_id"] == "web-client"
    assert r["token_url"] == f"{inst}/oauth/token"


def test_names_and_matching():
    assert model.pick_name({"nl": "Klant", "en": "Customer"}, "fr") == "Customer"
    assert model.pick_name({"fr": "Client", "en": "Customer"}, "fr-CA") == "Client"
    assert model.fold("Réseau Étendu") == "reseau etendu"
    assert model.is_uuid("11111111-1111-4111-8111-111111111111") and not model.is_uuid("CRM")


def test_relation_row_focus():
    rel = {"relationId": "r", "relationType": "ArchiMate:FlowRelation", "fromId": "a", "fromName": {"en": "A"},
           "fromType": "T", "toId": "b", "toName": {"en": "B"}, "toType": "U"}
    assert model.relation_row(rel, focus="a")["direction"] == "out"
    row = model.relation_row(rel, focus="b")
    assert (row["direction"], row["otherName"], row["otherType"]) == ("in", "A", "T")
