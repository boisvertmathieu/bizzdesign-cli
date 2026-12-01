"""A fake Horizzon tenant and a fake identity provider, for end-to-end tests.

Horizzon side (one origin):
  /                     web application: redirects to /oauth/authorize (public client, PKCE S256)
  /oauth/authorize      issues a code if the Horizzon SSO cookie is set, otherwise sends to the IdP
  /sso/acs              "assertion consumer": the IdP comes back here, Horizzon sets its session cookie
  /callback             web application callback: exchanges the code at /oauth/token, keeps the tokens
                        in sessionStorage, then calls the Open API like the real application does
  /oauth/token          client_credentials, authorization_code (+PKCE), refresh_token
  /api/3.0/...          the read endpoints of the Open API used by bzd, plus a data block PATCH

IdP side (another origin): a sign-in form; a persistent cookie makes later sign-ins silent.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlparse

PASSWORD = "correct horse"
PUBLIC_CLIENT = "horizzon-web"
API_CLIENT, API_SECRET = "integration", "s3cret"
ADMIN_CLIENT, ADMIN_SECRET = "auditor", "adm1n"

R1, R2 = 171, 172
CP, CRM, BILL, NET, CUST, VIEW, MODEL = (
    "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222",
    "33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444",
    "55555555-5555-4555-8555-555555555555", "66666666-6666-4666-8666-666666666666",
    "77777777-7777-4777-8777-777777777777")
CP2 = "88888888-8888-4888-8888-888888888888"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_jwt(claims: dict[str, Any]) -> str:
    return ".".join([b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode()), b64(json.dumps(claims).encode()),
                     b64(secrets.token_bytes(32))])


def seed_objects() -> dict[int, list[dict[str, Any]]]:
    def o(oid, name, typ, parent=MODEL, blocks=None, **kw):
        return {"id": oid, "type": typ, "parentId": parent, "objectName": name, "documents": blocks or [],
                "updatedAt": "2026-10-01T10:00:00Z", "updatedAtAggregated": "2026-10-02T10:00:00Z",
                "profiles": {"Lifecycle": "Production"} if typ.endswith("Component") else {}, "metrics": {}, **kw}
    info = {"objectId": CP, "schemaNamespace": "default", "schemaName": "applicationinfo",
            "values": {"owner": "Team Digital", "usercount": 1337}, "updatedAt": "2026-10-02T10:00:00Z"}
    return {
        R1: [
            o(MODEL, {"en": "Enterprise Architecture"}, "ArchiMate:ArchimateModel", parent=None),
            o(CP, {"en": "Customer Portal", "fr": "Portail client"}, "ArchiMate:ApplicationComponent", blocks=[info]),
            o(CRM, {"en": "CRM"}, "ArchiMate:ApplicationComponent"),
            o(BILL, {"en": "Billing Engine"}, "ArchiMate:ApplicationComponent"),
            o(NET, {"en": "Réseau étendu"}, "ArchiMate:Node"),
            o(CUST, {"en": "Customer"}, "ArchiMate:BusinessActor"),
            o(VIEW, {"en": "Application landscape"}, "ArchiMate:ArchimateView"),
        ],
        R2: [o(CP2, {"en": "Customer Portal"}, "ArchiMate:ApplicationComponent", parent=None)],
    }


def seed_relations() -> dict[int, list[dict[str, Any]]]:
    def r(rid, typ, f, ft, fn, t, tt, tn):
        return {"relationId": rid, "relationType": typ, "relationName": {"en": ""}, "fromId": f, "fromType": ft,
                "fromName": {"en": fn}, "toId": t, "toType": tt, "toName": {"en": tn}}
    AC, BA, ND = "ArchiMate:ApplicationComponent", "ArchiMate:BusinessActor", "ArchiMate:Node"
    return {R1: [
        r("aaaaaaaa-0000-4000-8000-000000000001", "ArchiMate:FlowRelation", CP, AC, "Customer Portal", CRM, AC, "CRM"),
        r("aaaaaaaa-0000-4000-8000-000000000002", "ArchiMate:FlowRelation", CRM, AC, "CRM", BILL, AC, "Billing Engine"),
        r("aaaaaaaa-0000-4000-8000-000000000003", "ArchiMate:ServingRelation", CP, AC, "Customer Portal", CUST, BA, "Customer"),
        r("aaaaaaaa-0000-4000-8000-000000000004", "ArchiMate:RealizationRelation", NET, ND, "Réseau étendu", CP, AC, "Customer Portal"),
    ], R2: []}


@dataclass
class State:
    url: str = ""
    idp_url: str = ""
    access_lifetime: int = 300
    issue_refresh_to_web: bool = True
    accept_user_tokens: bool = True
    rate_limit_next: int = 0
    tokens: dict[str, dict[str, Any]] = field(default_factory=dict)
    refresh_tokens: dict[str, dict[str, Any]] = field(default_factory=dict)
    codes: dict[str, dict[str, Any]] = field(default_factory=dict)
    hz_sessions: dict[str, str] = field(default_factory=dict)
    idp_sessions: dict[str, str] = field(default_factory=dict)
    objects: dict[int, list[dict[str, Any]]] = field(default_factory=seed_objects)
    relations: dict[int, list[dict[str, Any]]] = field(default_factory=seed_relations)
    log: list[str] = field(default_factory=list)
    token_requests: list[dict[str, str]] = field(default_factory=list)

    def issue(self, subject: dict[str, Any], *, refresh: bool) -> dict[str, Any]:
        claims = {**subject, "iss": self.url, "exp": int(time.time()) + self.access_lifetime, "jti": secrets.token_hex(8)}
        tok = make_jwt(claims)
        self.tokens[tok] = claims
        out = {"access_token": tok, "token_type": "Bearer", "expires_in": self.access_lifetime}
        if refresh:
            rt = secrets.token_urlsafe(24)
            self.refresh_tokens[rt] = subject
            out["refresh_token"] = rt
        return out


SPA = """<!doctype html><html><head><title>Horizzon</title></head><body><div id=app>Loading...</div><script>
const t = JSON.parse(sessionStorage.getItem('hz.tokens') || 'null');
async function go() {
  if (t && t.expires_at > Date.now()) {
    const r = await fetch('/api/3.0/repositories', {headers: {Authorization: 'Bearer ' + t.access_token}});
    document.getElementById('app').textContent = 'Horizzon home - API ' + r.status;
    return;
  }
  const v = Array.from(crypto.getRandomValues(new Uint8Array(32)), b => b.toString(16).padStart(2, '0')).join('');
  sessionStorage.setItem('hz.verifier', v);
  const d = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(v)));
  const ch = btoa(String.fromCharCode(...d)).replace(/\\+/g, '-').replace(/\\//g, '_').replace(/=+$/, '');
  location.href = '/oauth/authorize?' + new URLSearchParams({response_type: 'code', client_id: '%(client)s',
    redirect_uri: location.origin + '/callback', code_challenge: ch, code_challenge_method: 'S256', state: 'xyz'});
}
go();
</script></body></html>"""

CALLBACK = """<!doctype html><html><body>Processing sign-in<script>
(async () => {
  const p = new URLSearchParams(location.search);
  const body = new URLSearchParams({grant_type: 'authorization_code', code: p.get('code'), client_id: '%(client)s',
    redirect_uri: location.origin + '/callback', code_verifier: sessionStorage.getItem('hz.verifier')});
  const r = await fetch('/oauth/token', {method: 'POST', body});
  const j = await r.json();
  j.expires_at = Date.now() + j.expires_in * 1000;
  sessionStorage.setItem('hz.tokens', JSON.stringify(j));
  location.href = '/';
})();
</script></body></html>"""


class _Base(BaseHTTPRequestHandler):
    state: State

    def log_message(self, *a):
        pass

    def cookies(self) -> dict[str, str]:
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return {k: v.value for k, v in c.items()}

    def body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def send(self, code: int, body: Any = b"", ctype: str = "application/json", headers: dict[str, str] | None = None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, location: str, cookie: str | None = None):
        h = {"Location": location}
        if cookie:
            h["Set-Cookie"] = cookie
        self.send(302, b"", "text/plain", h)


class IdpHandler(_Base):
    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path != "/login":
            return self.send(404, {"message": "not found"})
        user = self.state.idp_sessions.get(self.cookies().get("idp", ""))
        if user:  # silent sign-in
            return self.redirect(self._acs(user, q.get("return", "")))
        form = (f"<html><body><h1>Corporate sign-in</h1><form method=post action='/login'>"
                f"<input name=return type=hidden value=\"{q.get('return', '')}\">"
                "<input name=username id=username><input name=password id=password type=password>"
                "<button id=submit type=submit>Sign in</button></form></body></html>")
        self.send(200, form, "text/html")

    def do_POST(self):  # noqa: N802
        f = {k: v[0] for k, v in parse_qs(self.body().decode()).items()}
        if f.get("password") != PASSWORD:
            return self.send(401, "<h1>Wrong password</h1>", "text/html")
        sid = secrets.token_hex(16)
        self.state.idp_sessions[sid] = f["username"]
        self.redirect(self._acs(f["username"], f.get("return", "")), f"idp={sid}; Path=/; Max-Age=86400; HttpOnly")

    def _acs(self, user: str, ret: str) -> str:
        return f"{self.state.url}/sso/acs?" + urlencode({"user": user, "return": ret})


class HorizzonHandler(_Base):
    # ---------------------------------------------------------------- web app + OAuth
    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        self.state.log.append(f"GET {u.path}")
        if u.path == "/":
            return self.send(200, SPA % {"client": PUBLIC_CLIENT}, "text/html")
        if u.path == "/callback":
            return self.send(200, CALLBACK % {"client": PUBLIC_CLIENT}, "text/html")
        if u.path == "/oauth/authorize":
            user = self.state.hz_sessions.get(self.cookies().get("hz_sso", ""))
            if not user:
                ret = f"{self.state.url}{self.path}"
                return self.redirect(f"{self.state.idp_url}/login?return={quote(ret, safe='')}")
            code = secrets.token_urlsafe(16)
            self.state.codes[code] = {"user": user, "challenge": q.get("code_challenge"),
                                      "redirect_uri": q.get("redirect_uri"), "client_id": q.get("client_id")}
            return self.redirect(f"{q['redirect_uri']}?" + urlencode({"code": code, "state": q.get("state", "")}))
        if u.path == "/sso/acs":
            sid = secrets.token_hex(16)
            self.state.hz_sessions[sid] = q["user"]
            return self.redirect(q.get("return") or "/", f"hz_sso={sid}; Path=/; HttpOnly")  # session cookie
        if u.path.startswith("/api/3.0/"):
            return self.api("GET", u.path[len("/api/3.0"):], q)
        self.send(404, {"message": "not found"})

    def do_POST(self):  # noqa: N802
        u = urlparse(self.path)
        raw = self.body()
        self.state.log.append(f"POST {u.path}")
        if u.path == "/oauth/token":
            return self.token({k: v[0] for k, v in parse_qs(raw.decode()).items()})
        if u.path.startswith("/api/3.0/"):
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            return self.api("POST", u.path[len("/api/3.0"):], q, json.loads(raw or b"{}"))
        self.send(404, {"message": "not found"})

    def do_PATCH(self):  # noqa: N802
        u = urlparse(self.path)
        self.state.log.append(f"PATCH {u.path}")
        return self.api("PATCH", u.path[len("/api/3.0"):], {}, json.loads(self.body() or b"{}"))

    def token(self, f: dict[str, str]):
        s = self.state
        s.token_requests.append(f)
        gt = f.get("grant_type")
        if gt == "client_credentials":
            secrets_ = {API_CLIENT: API_SECRET, ADMIN_CLIENT: ADMIN_SECRET}
            if secrets_.get(f.get("client_id")) != f.get("client_secret"):
                return self.send(401, b"")
            return self.send(200, s.issue({"client_id": f["client_id"], "kind": "client",
                                           "admin": f["client_id"] == ADMIN_CLIENT}, refresh=False))
        if gt == "authorization_code":
            c = s.codes.pop(f.get("code", ""), None)
            if not c or f.get("client_id") != PUBLIC_CLIENT or f.get("redirect_uri") != c["redirect_uri"]:
                return self.send(400, {"error": "invalid_grant"})
            if b64(hashlib.sha256(f.get("code_verifier", "").encode()).digest()) != c["challenge"]:
                return self.send(400, {"error": "invalid_grant", "error_description": "PKCE verification failed"})
            subject = {"sub": c["user"], "email": f"{c['user']}@example.com", "client_id": PUBLIC_CLIENT, "kind": "user"}
            return self.send(200, s.issue(subject, refresh=s.issue_refresh_to_web))
        if gt == "refresh_token":
            subject = s.refresh_tokens.pop(f.get("refresh_token", ""), None)
            if not subject or f.get("client_id") != subject.get("client_id"):
                return self.send(400, {"error": "invalid_grant"})
            return self.send(200, s.issue(subject, refresh=True))
        self.send(400, {"error": "unsupported_grant_type"})

    # ---------------------------------------------------------------- Open API
    def principal(self) -> dict[str, Any] | None:
        auth = self.headers.get("Authorization", "")
        claims = self.state.tokens.get(auth[7:]) if auth.startswith("Bearer ") else None
        if not claims or claims["exp"] < time.time():
            return None
        if claims.get("kind") == "user" and not self.state.accept_user_tokens:
            return None
        return claims

    def api(self, method: str, path: str, q: dict[str, str], body: Any = None):
        s = self.state
        if s.rate_limit_next > 0:
            s.rate_limit_next -= 1
            return self.send(429, {"message": "Too Many Requests"}, headers={"Retry-After": "0"})
        who = self.principal()
        if not who:
            return self.send(401, b"")

        def page(items):
            off, lim = int(q.get("offset", 0)), int(q.get("limit", 100))
            return self.send(200, {"_items": items[off:off + lim], "_offset": off, "_limit": lim})

        if path == "/auditevents":
            if not who.get("admin"):
                return self.send(403, {"message": "The client is not authorized to read audit events"})
            ev = [{"eventNumber": i, "name": "Login Success" if i % 2 else "Model package published",
                   "date": f"2026-11-{i:02d}T08:00:00Z", "eventSourceUsername": "jdoe@example.com"} for i in range(1, 6)]
            return page(ev)
        if path == "/repositories":
            return self.send(200, {"_items": [
                {"id": R1, "masterCollaborationId": 185, "masterCollaborationName": "ACME Production",
                 "masterCollaborationDescription": "Main model package"},
                {"id": R2, "masterCollaborationId": 186, "masterCollaborationName": "Sandbox",
                 "masterCollaborationDescription": ""}]})
        m = re.match(r"^/repositories/(\d+)(/.*)$", path)
        if not m or int(m.group(1)) not in s.objects:
            return self.send(404, {"message": "The repository was not found"})
        rid, rest = int(m.group(1)), m.group(2)
        objs = s.objects[rid]

        def view(o):
            o = dict(o)
            if q.get("excludeDataBlocks") == "true":
                o.pop("documents", None)
            if q.get("includeProfiles") != "true":
                o.pop("profiles", None)
            if q.get("includeMetrics") != "true":
                o.pop("metrics", None)
            return o

        if rest == "/objects" and method == "GET":
            items = [o for o in objs
                     if (not q.get("type") or o["type"] == q["type"])
                     and (not q.get("parentId") or o["parentId"] == q["parentId"])
                     and (not q.get("modelId") or o["parentId"] == q["modelId"])]
            return page([view(o) for o in items])
        if rest == "/objects/by-ids" and method == "POST":
            ids = set(body.get("objectIds") or [])
            return page([view(o) for o in objs if o["id"] in ids])
        mo = re.match(r"^/objects/([0-9a-f-]{36})(/datablocks(?:/([^/]+)/([^/]+))?)?$", rest)
        if mo:
            obj = next((o for o in objs if o["id"] == mo.group(1)), None)
            if not obj:
                return self.send(404, {"message": "The object was not found"})
            if not mo.group(2):
                return self.send(200, view(obj))
            if not mo.group(3):
                return self.send(200, {"_items": obj["documents"]})
            blk = next((b for b in obj["documents"] if (b["schemaNamespace"], b["schemaName"]) == mo.group(3, 4)), None)
            if not blk:
                return self.send(404, {"message": "The data block was not found"})
            if method == "PATCH":
                blk["values"].update(body.get("values") or {})
            return self.send(200, blk)
        if rest == "/relations":
            rels = [r for r in s.relations[rid]
                    if all(not q.get(k) or r[k] == q[k] for k in ("fromId", "toId", "fromType", "toType", "relationType"))]
            return page(rels)
        if rest == "/schemas":
            return page([self._definition()])
        if rest == "/schemas/default/applicationinfo":
            return self.send(200, self._definition())
        if rest == "/collections":
            return self.send(200, {"_items": [{"id": "c0c0c0c0-0000-4000-8000-000000000001", "externalId": "cmdb",
                                               "term": "ArchiMate", "name": {"en": "CMDB import"},
                                               "updatedAt": "2026-10-01T00:00:00Z"}]})
        return self.send(404, {"message": "not found"})

    @staticmethod
    def _definition():
        return {"namespace": "default", "name": "applicationinfo", "label": "Application information",
                "fields": [{"name": "owner", "schema": "string", "label": "Owner"},
                           {"name": "usercount", "schema": "integer", "label": "Users"}],
                "schemas": [], "types": ["ArchiMate:ApplicationComponent"], "publishedForRepository": True,
                "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-02-01T00:00:00Z"}


class FakeHorizzon:
    def __init__(self):
        self.state = State()

    def __enter__(self) -> "FakeHorizzon":
        h = type("H", (HorizzonHandler,), {"state": self.state})
        i = type("I", (IdpHandler,), {"state": self.state})
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), h)
        self.idp = ThreadingHTTPServer(("127.0.0.1", 0), i)
        self.state.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        # "localhost" gives the IdP a different origin (separate cookie jar), like a real IdP.
        self.state.idp_url = f"http://localhost:{self.idp.server_address[1]}"
        for s in (self.srv, self.idp):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        return self

    @property
    def url(self) -> str:
        return self.state.url

    def __exit__(self, *exc):
        for s in (self.srv, self.idp):
            s.shutdown()
            s.server_close()
