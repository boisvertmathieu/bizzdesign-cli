"""End-to-end tests of the CLI against the fake Horizzon tenant (no browser)."""

import json
import time

import pytest
from click.testing import CliRunner

from bzdcli import store
from bzdcli.cli import main
from fake_horizzon import ADMIN_CLIENT, ADMIN_SECRET, API_CLIENT, API_SECRET, CP, CRM, CUST, NET, R1


def run(*args, env=None, ok=True, input=None):
    res = CliRunner().invoke(main, list(args), env=env, input=input, catch_exceptions=False)
    if ok:
        assert res.exit_code == 0, (res.output, res.stderr)
    return res


def js(*args, **kw):
    return json.loads(run(*args, **kw).stdout)


@pytest.fixture
def signed_in(fake):
    run("configure", "--instance", fake.url, "--repository", str(R1))
    run("login", "--method", "client", "--client-id", API_CLIENT, env={"BZD_CLIENT_SECRET": API_SECRET})
    return fake


def test_client_credentials_login_and_status(signed_in):
    st = js("status")
    assert st["auth"] == "client" and st["client_id"] == API_CLIENT and st["repository"] == R1
    who = js("whoami", "-F", "json")
    assert who["repositories"] == 2
    creds = store.load("default")
    assert creds["client_secret"] == API_SECRET  # kept to renew tokens


def test_bad_secret(fake):
    run("configure", "--instance", fake.url)
    res = run("login", "-m", "client", "--client-id", API_CLIENT, env={"BZD_CLIENT_SECRET": "nope"}, ok=False)
    assert res.exit_code == 1 and "401" in res.stderr


def test_repos_and_repository_resolution(signed_in):
    rows = js("repos", "-F", "json")
    assert [r["id"] for r in rows] == [171, 172]
    # Name of the model package works too.
    assert js("search", "portal", "-r", "sandbox", "-F", "json")["repository"] == 172


def test_repository_required_when_several(fake):
    run("configure", "--instance", fake.url)
    run("login", "-m", "client", "--client-id", API_CLIENT, env={"BZD_CLIENT_SECRET": API_SECRET})
    res = run("search", "crm", ok=False)
    assert "Several repositories" in res.stderr and "171 (ACME Production)" in res.stderr


def test_search_ranks_and_folds_accents(signed_in):
    res = js("search", "reseau", "-F", "json")
    assert [r["id"] for r in res["rows"]] == [NET]
    res = js("search", "customer", "-F", "json")
    assert [r["name"] for r in res["rows"]] == ["Customer", "Customer Portal"]  # exact first
    res = js("search", "portail", "-F", "json")  # French name
    assert res["rows"][0]["id"] == CP
    res = js("search", "customer", "-t", "ArchiMate:BusinessActor", "-F", "json")
    assert [r["id"] for r in res["rows"]] == [CUST]


def test_get_by_name_and_uuid(signed_in):
    obj = js("get", "Customer", "Portal", "-F", "json")
    assert obj["id"] == CP and obj["documents"][0]["values"]["usercount"] == 1337
    assert obj["profiles"]["Lifecycle"] == "Production"
    assert js("get", CRM, "-F", "json")["objectName"]["en"] == "CRM"
    out = run("get", "Customer Portal").stdout
    assert "default:applicationinfo" in out and "Portail client" in out


def test_get_ambiguous_and_missing(signed_in):
    res = run("get", "Cust", ok=False)  # prefix of two objects, no exact match
    assert "ambiguous" in res.stderr and CUST in res.stderr
    res = run("get", "Mainframe", ok=False)
    assert "No object named" in res.stderr


def test_related(signed_in):
    res = js("related", "Customer Portal", "-F", "json")
    rows = {(r["direction"], r["relationType"], r["otherName"]) for r in res["relations"]}
    assert rows == {("out", "ArchiMate:FlowRelation", "CRM"), ("out", "ArchiMate:ServingRelation", "Customer"),
                    ("in", "ArchiMate:RealizationRelation", "Réseau étendu")}
    res = js("related", CP, "-d", "out", "-R", "ArchiMate:FlowRelation", "-F", "json")
    assert [r["otherId"] for r in res["relations"]] == [CRM]


def test_objects_relations_types(signed_in):
    rows = js("objects", "-t", "ArchiMate:ApplicationComponent", "-F", "json")
    assert len(rows) == 3 and "dataBlocks" not in rows[0]
    assert run("objects", "-t", "ArchiMate:ApplicationComponent", "-c").stdout.strip() == "3"
    assert run("relations", "-t", "ArchiMate:FlowRelation", "-c").stdout.strip() == "2"
    types = {r["type"]: r["count"] for r in js("types", "-F", "json")}
    assert types["ArchiMate:ApplicationComponent"] == 3
    assert js("types", "--prefix", "archimate:app", "-F", "json") == [{"type": "ArchiMate:ApplicationComponent", "count": 3}]
    tsv = run("objects", "-t", "ArchiMate:Node", "-f", "id,name", "-F", "tsv").stdout.splitlines()
    assert tsv == ["id\tname", f"{NET}\tRéseau étendu"]


def test_paging_follows_offsets(signed_in):
    from bzdcli.client import HorizzonClient
    from bzdcli.config import Config
    with HorizzonClient(Config.load().profile()) as cl:
        items = list(cl.paged(f"/repositories/{R1}/objects", limit=0, page_size=2))
    assert len(items) == 7
    assert sum(1 for line in signed_in.state.log if line == f"GET /api/3.0/repositories/{R1}/objects") == 4


def test_datablocks_and_definitions(signed_in):
    res = js("datablocks", "Customer Portal", "-F", "json")
    assert res["dataBlocks"][0]["values"]["owner"] == "Team Digital"
    res = js("datablocks", "Customer Portal", "-b", "default:applicationinfo", "-F", "json")
    assert res["dataBlocks"][0]["schemaName"] == "applicationinfo"
    defs = js("definitions", "-F", "json")
    assert defs[0]["name"] == "applicationinfo"
    assert "usercount" in run("definitions", "default:applicationinfo").stdout


def test_api_raw_and_write(signed_in):
    assert js("api", "/repositories")["_items"][0]["id"] == R1
    body = js("api", f"/repositories/{R1}/objects", "-p", "type=ArchiMate:Node")
    assert body["_items"][0]["id"] == NET
    out = js("api", f"/repositories/{R1}/objects/{CP}/datablocks/default/applicationinfo", "-X", "PATCH",
             "-d", '{"values": {"owner": "Team Web"}}')
    assert out["values"]["owner"] == "Team Web"


def test_audit_needs_admin(signed_in):
    res = run("audit", ok=False)
    assert "403" in res.stderr and "Admin permission" in res.stderr
    run("login", "-m", "client", "--client-id", ADMIN_CLIENT, env={"BZD_CLIENT_SECRET": ADMIN_SECRET})
    ev = js("audit", "--name", "Login Success", "-F", "json")
    assert len(ev) == 3


def test_collections(signed_in):
    assert js("collections", "-F", "json")[0]["externalId"] == "cmdb"


def test_client_token_renewed_when_expired(signed_in):
    creds = store.load("default")
    creds["expires_at"] = int(time.time()) - 1
    store.save("default", creds)
    n = len(signed_in.state.token_requests)
    run("repos")
    assert len(signed_in.state.token_requests) == n + 1
    assert store.load("default")["expires_at"] > time.time()


def test_401_triggers_renewal(signed_in):
    signed_in.state.tokens.clear()  # server forgets every token
    assert js("repos", "-F", "json")[0]["id"] == R1


def test_rate_limit_retry(signed_in):
    signed_in.state.rate_limit_next = 2
    res = run("repos", "-F", "json")
    assert json.loads(res.stdout)[0]["id"] == R1 and "429" in res.stderr


def test_env_credentials_are_not_persisted(fake):
    env = {"BZD_INSTANCE": fake.url, "BZD_CLIENT_ID": API_CLIENT, "BZD_CLIENT_SECRET": API_SECRET,
           "BZD_REPOSITORY": str(R1)}
    assert js("search", "crm", "-F", "json", env=env)["rows"][0]["id"] == CRM
    assert store.load("default") is None


def test_env_token(fake):
    tok = fake.state.issue({"client_id": API_CLIENT, "kind": "client"}, refresh=False)["access_token"]
    assert js("repos", "-F", "json", env={"BZD_INSTANCE": fake.url, "BZD_TOKEN": tok})[1]["id"] == 172


def test_pasted_token_login(fake):
    tok = fake.state.issue({"sub": "jdoe", "kind": "user", "client_id": "horizzon-web"}, refresh=False)["access_token"]
    run("configure", "--instance", fake.url)
    res = run("login", "-m", "token", input=f"Bearer {tok}\n")
    assert "Open API reachable" in res.stderr
    assert js("status")["auth"] == "token"
    fake.state.tokens.clear()
    res = run("repos", ok=False)
    assert "401" in res.stderr


def test_user_tokens_refused_hint(fake):
    fake.state.accept_user_tokens = False
    tok = fake.state.issue({"sub": "jdoe", "kind": "user"}, refresh=False)["access_token"]
    store.save("default", {"type": "browser", "instance": fake.url, "access_token": tok,
                           "expires_at": int(time.time()) + 300})
    run("configure", "--instance", fake.url)
    res = run("repos", ok=False)
    assert "named API client" in res.stderr


def test_not_signed_in(fake):
    run("configure", "--instance", fake.url)
    res = run("repos", ok=False)
    assert "Not signed in" in res.stderr
