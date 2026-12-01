"""`bzd` - query Bizzdesign Horizzon (Open API) from the terminal, behind single sign-on."""

from __future__ import annotations

import functools
import json
import os
import sys
import time
from typing import Any

import click

from . import __version__, model, store
from .auth import oauth
from .client import ApiError, AuthRequired, HorizzonClient, tls_verify
from .config import Config, Profile, normalize_instance, state_dir
from .output import FORMATS, emit_json, emit_record, emit_rows, err
from .wsl import is_wsl

FMT = click.option("--format", "-F", "fmt", type=click.Choice(FORMATS), default="table", show_default=True,
                   help="Output format. Agents and scripts: json.")
REPO = click.option("--repo", "-r", "repo", help="Repository id or model package name (default: profile or the only one).")


def _split(values: tuple[str, ...] | list[str] | None) -> list[str]:
    out: list[str] = []
    for v in values or ():
        out.extend(x.strip() for x in v.split(",") if x.strip())
    return out


class Ctx:
    def __init__(self, profile_name: str | None, debug: bool):
        self.config = Config.load()
        self.profile: Profile = self.config.profile(profile_name)
        self.debug = debug

    def require_instance(self, override: str | None = None) -> str:
        if override:
            self.profile.instance = normalize_instance(override)
        if not self.profile.instance:
            raise click.UsageError("No instance configured. Run: bzd configure --instance <org|host|url>")
        return self.profile.instance

    def client(self) -> HorizzonClient:
        return HorizzonClient(self.profile, debug=self.debug)


pass_ctx = click.make_pass_decorator(Ctx)


def api_errors(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except (AuthRequired, ApiError, LookupError, ValueError, oauth.OAuthError) as e:
            raise click.ClickException(str(e))
    return wrapper


@click.group(context_settings={"help_option_names": ["-h", "--help"], "max_content_width": 110})
@click.option("--profile", "-P", envvar="BZD_PROFILE", help="Configuration profile (default: 'default').")
@click.option("--debug", is_flag=True, help="Print each HTTP request, status, size and duration on stderr.")
@click.version_option(__version__, prog_name="bzd")
@click.pass_context
def main(ctx: click.Context, profile: str | None, debug: bool):
    """Query Bizzdesign Horizzon from the terminal (SSO-friendly, agent-friendly).

    \b
    Quick start:
      bzd configure --instance acme         # https://acme.horizzon.cloud
      bzd login                             # browser SSO (or --method client)
      bzd repos
      bzd search "customer portal"
      bzd get "Customer Portal" -F json
      bzd related "Customer Portal"
    """
    ctx.obj = Ctx(profile, debug)


# =========================================================================== configure
@main.command()
@click.option("--instance", "-i", help="Tenant name (acme), host (acme.horizzon.cloud) or URL.")
@click.option("--auth-method", type=click.Choice(["browser", "client", "token"]), help="Default sign-in method.")
@click.option("--client-id", help="Client ID of a named API client (Horizzon > Clients), for --auth-method client.")
@click.option("--repository", "repository", help="Default repository id (see `bzd repos`). Empty value to clear.")
@click.option("--language", help="Preferred language for object names (en, fr, nl...).")
@click.option("--api-version", help="Open API version (default 3.0).")
@click.option("--login-path", help="Path that starts the sign-in, if the home page does not (rare).")
@click.option("--make-default", is_flag=True, help="Make this profile the default one.")
@click.option("--show", is_flag=True, help="Print the effective configuration.")
@pass_ctx
def configure(c: Ctx, instance, auth_method, client_id, repository, language, api_version, login_path,
              make_default, show):
    """Create or update a profile (no secret is stored here)."""
    p = c.profile
    changed = False
    if instance:
        p.instance, changed = normalize_instance(instance), True
    if auth_method:
        p.auth_method, changed = auth_method, True
    if client_id is not None:
        p.client_id, changed = client_id or None, True
    if repository is not None:
        if repository and not repository.isdigit():
            raise click.BadParameter("must be a numeric repository id (see `bzd repos`)", param_hint="--repository")
        p.repository, changed = (int(repository) if repository else None), True
    if language:
        p.language, changed = language, True
    if api_version:
        p.api_version, changed = api_version, True
    if login_path is not None:
        p.login_path, changed = login_path, True
    if changed or make_default:
        c.config.put_profile(p, make_default)
        c.config.save()
        err.print(f"[green]Saved profile '{p.name}'.[/green]")
    if show or not (changed or make_default):
        emit_json({"profile": p.name, **p.to_dict()})


# =========================================================================== login / logout / status
def _status(msg: str) -> None:
    err.print(f"[cyan]{msg}[/cyan]")


@main.command()
@click.option("--method", "-m", type=click.Choice(["browser", "client", "token"]),
              help="browser: SSO in a browser window (default) | client: named API client (client credentials) "
                   "| token: paste an access token copied from the browser.")
@click.option("--instance", "-i", help="Override the profile's instance.")
@click.option("--client-id", help="Named API client id (for --method client).")
@click.option("--token", "token_value", help="Access token for --method token (otherwise prompted, hidden).")
@click.option("--timeout", default=300, show_default=True, help="Seconds to wait for the browser sign-in.")
@pass_ctx
def login(c: Ctx, method, instance, client_id, token_value, timeout):
    """Sign in and store the credentials for the profile.

    \b
    browser  Your usual sign-in page opens (SSO, MFA). bzd keeps the tokens the
             Horizzon web application receives and renews them on its own.
    client   A named API client created by an administrator (Horizzon > Clients).
             The secret is read from BZD_CLIENT_SECRET or prompted.
    token    Paste a bearer token (browser DevTools > Network > a request to
             /api/ > Authorization header). Short-lived, not renewed.
    """
    inst = c.require_instance(instance)
    method = method or c.profile.auth_method
    verify = tls_verify()
    try:
        if method == "browser":
            from .auth.browser import browser_login
            _status(f"Opening a browser window on {inst} ...")
            creds = browser_login(inst, c.profile.name, login_path=c.profile.login_path, timeout=timeout,
                                  status=_status)
        elif method == "client":
            cid = client_id or c.profile.client_id or click.prompt("API client id")
            secret = os.environ.get("BZD_CLIENT_SECRET") or click.prompt("API client secret", hide_input=True)
            creds = oauth.client_credentials(inst, cid, secret, verify=verify)
            if cid != c.profile.client_id:
                c.profile.client_id = cid
                c.config.put_profile(c.profile)
                c.config.save()
        else:
            if not token_value:
                err.print("In the browser, signed in to Horizzon: DevTools > Network > a request to /api/ > "
                          "Request Headers > copy the value after 'Authorization: Bearer'.")
                token_value = click.prompt("Access token", hide_input=True)
            token_value = token_value.strip()
            if token_value.lower().startswith("bearer "):
                token_value = token_value[7:].strip()
            creds = {"type": "token", "instance": inst, "access_token": token_value,
                     "expires_at": oauth.expiry(token_value), "obtained_at": int(time.time())}
    except click.ClickException:
        raise
    except Exception as e:
        raise click.ClickException(str(e))

    where = store.save(c.profile.name, creds)
    if not c.config.has_profile(c.profile.name):
        c.config.put_profile(c.profile)
        c.config.save()
    claims = oauth.jwt_claims(creds["access_token"])
    who = claims.get("email") or claims.get("preferred_username") or claims.get("name") or claims.get("sub") \
        or creds.get("client_id") or "?"
    err.print(f"[green]Signed in to {inst} as {who} ({creds['type']}).[/green]")
    try:
        with HorizzonClient(c.profile, creds, allow_relogin=False, debug=c.debug) as cl:
            repos = cl.repositories()
        err.print(f"[green]Open API reachable: {len(repos)} repository(ies) visible.[/green]")
    except Exception as e:
        err.print(f"[yellow]Credentials stored, but the Open API check failed: {e}[/yellow]")
    err.print(f"[dim]Credentials stored in {where}[/dim]")


@main.command()
@click.option("--forget-browser", is_flag=True, help="Also delete the saved browser profile (identity provider cookies).")
@pass_ctx
def logout(c: Ctx, forget_browser):
    """Forget the stored credentials of the profile."""
    import shutil
    store.delete(c.profile.name)
    if forget_browser:
        shutil.rmtree(state_dir() / "browser-profile" / c.profile.name, ignore_errors=True)
    err.print(f"Logged out of profile '{c.profile.name}'.")


def _token_info(creds: dict[str, Any] | None) -> dict[str, Any]:
    if not creds:
        return {"auth": "not signed in"}
    claims = oauth.jwt_claims(creds.get("access_token"))
    info: dict[str, Any] = {"auth": creds["type"] + (f" ({creds['source']})" if creds.get("source") else "")}
    for k in ("email", "preferred_username", "name", "sub", "client_id"):
        if claims.get(k):
            info[k] = claims[k]
    if creds.get("client_id") and "client_id" not in info:
        info["client_id"] = creds["client_id"]
    if creds.get("expires_at"):
        info["access_token_expires_in_s"] = int(creds["expires_at"] - time.time())
    info["renewable"] = creds["type"] == "client" or bool(creds.get("refresh_token")) or creds["type"] == "browser"
    if creds.get("obtained_at"):
        info["obtained"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(creds["obtained_at"]))
    if creds.get("ephemeral"):
        info["from_environment"] = True
    return info


@main.command()
@pass_ctx
def status(c: Ctx):
    """Show profile and token state without calling Horizzon."""
    from .client import creds_from_env
    try:
        creds = creds_from_env(c.profile.instance) or store.load(c.profile.name)
    except AuthRequired as e:
        raise click.ClickException(str(e))
    emit_json({"profile": c.profile.name, "instance": c.profile.instance, "repository": c.profile.repository,
               "wsl": is_wsl(), **_token_info(creds)})


@main.command()
@FMT
@pass_ctx
@api_errors
def whoami(c: Ctx, fmt):
    """Show the signed-in identity and check the Open API (one request)."""
    with c.client() as cl:
        repos = cl.repositories()
        info = {"instance": cl.instance, **_token_info(cl.creds), "repositories": len(repos)}
    emit_record(info, fmt)


# =========================================================================== read: repositories & objects
@main.command()
@FMT
@pass_ctx
@api_errors
def repos(c: Ctx, fmt):
    """List repositories (one per model package) visible to you."""
    with c.client() as cl:
        rows = [{"id": r.get("id"), "name": r.get("masterCollaborationName"),
                 "description": r.get("masterCollaborationDescription"),
                 "collaborationId": r.get("masterCollaborationId")} for r in cl.repositories()]
    emit_rows(rows, fmt, title=f"repositories ({len(rows)})")


@main.command()
@click.argument("text", nargs=-1, required=True)
@REPO
@click.option("--type", "-t", "type_", help="Only this type, e.g. ArchiMate:ApplicationComponent (see `bzd types`).")
@click.option("--model", "model_id", help="Only objects of this model / collection (UUID).")
@click.option("--exact", is_flag=True, help="Exact name only (case and accents ignored).")
@click.option("--limit", "-n", default=20, show_default=True, help="Maximum matches returned (0 = all).")
@click.option("--max-scan", default=0, help="Stop after scanning this many objects (0 = whole repository).")
@click.option("--fields", "-f", multiple=True, help="Columns to keep (comma-separated).")
@FMT
@pass_ctx
@api_errors
def search(c: Ctx, text, repo, type_, model_id, exact, limit, max_scan, fields, fmt):
    """Find objects by name (all languages, case and accents ignored).

    The Open API has no text search: objects are listed and matched locally.
    Add --type to make it much faster on large repositories.
    """
    q = " ".join(text)
    with c.client() as cl:
        rid = cl.resolve_repository(repo)
        res = model.search_objects(cl, rid, q, type_=type_, model=model_id, exact=exact, limit=limit,
                                   max_scan=max_scan, lang=c.profile.language)
    if fmt == "json":
        emit_json({"repository": rid, **res})
        return
    emit_rows(res["rows"], fmt, title=f"{res['total_matches']} match(es) for '{q}'", fields=_split(fields) or None)
    if fmt == "table":
        note = f"[dim]{res['scanned']} object(s) scanned in repository {rid}"
        if res["total_matches"] > len(res["rows"]):
            note += f"; {res['total_matches'] - len(res['rows'])} more match(es), use -n 0"
        if res["truncated"]:
            note += "; scan stopped by --max-scan"
        err.print(note + "[/dim]")


@main.command()
@REPO
@click.option("--type", "-t", "type_", help="Fully qualified type, e.g. ArchiMate:ApplicationComponent.")
@click.option("--model", "model_id", help="Parent model or collection (UUID).")
@click.option("--scheme", "scheme_id", help="Parent scheme (layer / folder) or container (UUID).")
@click.option("--parent", "parent_id", help="Direct parent object (UUID).")
@click.option("--updated-after", help="ISO date/time, e.g. 2026-01-31T00:00:00Z.")
@click.option("--with-blocks", is_flag=True, help="Include data block values (slower).")
@click.option("--profiles", is_flag=True, help="Include profile attribute values (Enterprise Studio objects).")
@click.option("--metrics", is_flag=True, help="Include metric values (Enterprise Studio objects).")
@click.option("--limit", "-n", default=100, show_default=True, help="Maximum objects (0 = all).")
@click.option("--all", "-a", "all_", is_flag=True, help="All objects (same as -n 0).")
@click.option("--fields", "-f", multiple=True, help="Columns to keep (comma-separated).")
@click.option("--raw", is_flag=True, help="JSON objects exactly as returned by the API.")
@click.option("--count", "-c", is_flag=True, help="Only print the number of objects.")
@FMT
@pass_ctx
@api_errors
def objects(c: Ctx, repo, type_, model_id, scheme_id, parent_id, updated_after, with_blocks, profiles, metrics,
            limit, all_, fields, raw, count, fmt):
    """List objects (elements, relations, views, models...) with server-side filters."""
    extra = {"includeProfiles": "true" if profiles else None, "includeMetrics": "true" if metrics else None,
             "includeExternalIds": "true"}
    with c.client() as cl:
        rid = cl.resolve_repository(repo)
        items = list(model.iter_objects(cl, rid, type_=type_, model=model_id, scheme=scheme_id, parent=parent_id,
                                        updated_after=updated_after, with_blocks=with_blocks or raw, extra=extra,
                                        limit=0 if (all_ or count) else limit))
    if count:
        print(len(items))
        return
    if raw:
        emit_json(items)
        return
    rows = []
    for o in items:
        row = model.object_row(o, c.profile.language)
        if profiles and o.get("profiles"):
            row["profiles"] = o["profiles"]
        if metrics and o.get("metrics"):
            row["metrics"] = o["metrics"]
        rows.append(row)
    emit_rows(rows, fmt, title=f"objects ({len(rows)})", fields=_split(fields) or None)
    if fmt == "table" and not all_ and limit and len(rows) == limit:
        err.print(f"[dim]{limit} objects shown; more may exist (-n 0 or --all, or narrow with --type).[/dim]")


@main.command()
@click.argument("ident", nargs=-1, required=True)
@REPO
@click.option("--type", "-t", "type_", help="Disambiguate a name by type.")
@click.option("--fields", "-f", multiple=True, help="Only these top-level fields (comma-separated).")
@FMT
@pass_ctx
@api_errors
def get(c: Ctx, ident, repo, type_, fields, fmt):
    """Show one object (with data blocks, profiles, metrics) by UUID or exact name."""
    with c.client() as cl:
        rid = cl.resolve_repository(repo)
        obj = model.resolve_object(cl, rid, " ".join(ident), type_=type_, lang=c.profile.language)
    keep = _split(fields)
    if keep:
        obj = {k: obj.get(k) for k in keep}
    if fmt == "json":
        emit_json(obj)
        return
    rec = model.object_row(obj, c.profile.language) if not keep else obj
    if not keep:
        names = model.object_names(obj)
        if len(names) > 1:
            rec["names"] = names
        for b in obj.get("documents") or []:
            rec[f"{b.get('schemaNamespace')}:{b.get('schemaName')}"] = b.get("values")
        for k in ("profiles", "metrics"):
            if obj.get(k):
                rec[k] = obj[k]
        rec.pop("dataBlocks", None)
    emit_record(rec, fmt)


@main.command()
@click.argument("ident", nargs=-1, required=True)
@REPO
@click.option("--type", "-t", "type_", help="Disambiguate a name by type.")
@click.option("--direction", "-d", type=click.Choice(["both", "out", "in"]), default="both", show_default=True)
@click.option("--relation-type", "-R", help="Only this relation type, e.g. ArchiMate:ServingRelation.")
@click.option("--other-type", help="Only relations whose other end has this type.")
@FMT
@pass_ctx
@api_errors
def related(c: Ctx, ident, repo, type_, direction, relation_type, other_type, fmt):
    """Relations of one object: what it is connected to, in which direction, by which relation type."""
    with c.client() as cl:
        rid = cl.resolve_repository(repo)
        name = " ".join(ident)
        oid = name if model.is_uuid(name) else model.resolve_object(cl, rid, name, type_=type_,
                                                                    lang=c.profile.language)["id"]
        rels = model.related(cl, rid, oid, direction=direction, relation_type=relation_type)
    rows = [model.relation_row(r, c.profile.language, focus=oid) for r in rels]
    if other_type:
        rows = [r for r in rows if r["otherType"] == other_type]
    rows.sort(key=lambda r: (r["direction"], r["relationType"] or "", r["otherName"] or ""))
    if fmt == "json":
        emit_json({"repository": rid, "objectId": oid, "relations": rows})
        return
    emit_rows(rows, fmt, title=f"{len(rows)} relation(s) of {name}")


@main.command()
@REPO
@click.option("--type", "-t", "type_", help="Relation type, e.g. ArchiMate:FlowRelation.")
@click.option("--from-type", help="Type of the source object (not with --from).")
@click.option("--to-type", help="Type of the target object (not with --to).")
@click.option("--from", "from_id", help="Source object UUID.")
@click.option("--to", "to_id", help="Target object UUID.")
@click.option("--limit", "-n", default=100, show_default=True, help="Maximum relations (0 = all).")
@click.option("--count", "-c", is_flag=True, help="Only print the number of relations.")
@FMT
@pass_ctx
@api_errors
def relations(c: Ctx, repo, type_, from_type, to_type, from_id, to_id, limit, count, fmt):
    """List relations and links with server-side filters (e.g. all flows between application components)."""
    if from_type and from_id or to_type and to_id:
        raise click.UsageError("--from-type cannot be combined with --from, nor --to-type with --to.")
    with c.client() as cl:
        rid = cl.resolve_repository(repo)
        items = list(cl.paged(f"/repositories/{rid}/relations",
                              {"relationType": type_, "fromType": from_type, "toType": to_type, "fromId": from_id,
                               "toId": to_id, "includeExternalIds": "true"},
                              limit=0 if count else limit, page_size=model.SCAN_PAGE))
    if count:
        print(len(items))
        return
    rows = [model.relation_row(r, c.profile.language) for r in items]
    emit_rows(rows, fmt, title=f"relations ({len(rows)})")


@main.command()
@REPO
@click.option("--model", "model_id", help="Only objects of this model / collection (UUID).")
@click.option("--prefix", help="Only types starting with this text, e.g. ArchiMate:Application.")
@click.option("--max-scan", default=0, help="Stop after scanning this many objects (0 = whole repository).")
@FMT
@pass_ctx
@api_errors
def types(c: Ctx, repo, model_id, prefix, max_scan, fmt):
    """Object types present in the repository, with counts (to find exact type names)."""
    with c.client() as cl:
        rid = cl.resolve_repository(repo)
        rows = model.type_counts(cl, rid, model=model_id, prefix=prefix, max_scan=max_scan)
    emit_rows(rows, fmt, title=f"types in repository {rid} ({len(rows)})")


# =========================================================================== data blocks
@main.command()
@click.argument("ident", nargs=-1, required=True)
@REPO
@click.option("--type", "-t", "type_", help="Disambiguate a name by type.")
@click.option("--block", "-b", help="Only this data block, as namespace:name.")
@FMT
@pass_ctx
@api_errors
def datablocks(c: Ctx, ident, repo, type_, block, fmt):
    """Data blocks (editable attribute sets) attached to an object."""
    with c.client() as cl:
        rid = cl.resolve_repository(repo)
        name = " ".join(ident)
        oid = name if model.is_uuid(name) else model.resolve_object(cl, rid, name, type_=type_,
                                                                    lang=c.profile.language)["id"]
        if block:
            ns, _, bn = block.partition(":")
            if not bn:
                raise click.BadParameter("expected namespace:name", param_hint="--block")
            data = cl.get_json(f"/repositories/{rid}/objects/{oid}/datablocks/{ns}/{bn}")
            blocks = [data] if isinstance(data, dict) else []
        else:
            body = cl.get_json(f"/repositories/{rid}/objects/{oid}/datablocks") or {}
            blocks = body.get("_items", body if isinstance(body, list) else [])
    if fmt == "json":
        emit_json({"objectId": oid, "dataBlocks": blocks})
        return
    rows = []
    for b in blocks:
        for k, v in (b.get("values") or {}).items():
            rows.append({"block": f"{b.get('schemaNamespace')}:{b.get('schemaName')}", "field": k, "value": v,
                         "updatedAt": b.get("updatedAt")})
    emit_rows(rows, fmt, title=f"data blocks of {name} ({len(blocks)})")


@main.command()
@click.argument("name", required=False)
@REPO
@FMT
@pass_ctx
@api_errors
def definitions(c: Ctx, name, repo, fmt):
    """Data block definitions of the repository, or one definition (namespace:name) with its fields."""
    with c.client() as cl:
        rid = cl.resolve_repository(repo)
        if name:
            ns, _, bn = name.partition(":")
            if not bn:
                raise click.BadParameter("expected namespace:name")
            d = cl.get_json(f"/repositories/{rid}/schemas/{ns}/{bn}")
            if fmt == "json":
                emit_json(d)
                return
            rows = [{"field": f.get("name"), "schema": f.get("schema"), "label": f.get("label"),
                     "constraints": f.get("constraints")} for f in d.get("fields") or []]
            emit_rows(rows, fmt, title=f"{ns}:{bn} - {d.get('label') or ''} (types: {', '.join(d.get('types') or [])})")
            return
        items = list(cl.paged(f"/repositories/{rid}/schemas", limit=0))
    if fmt == "json":
        emit_json(items)
        return
    rows = [{"definition": f"{d.get('namespace')}:{d.get('name')}", "label": d.get("label"),
             "types": d.get("types"), "fields": [f.get("name") for f in d.get("fields") or []],
             "updatedAt": d.get("updatedAt")} for d in items]
    emit_rows(rows, fmt, title=f"data block definitions ({len(rows)})")


# =========================================================================== external data & audit
@main.command()
@click.argument("collection", required=False)
@REPO
@FMT
@pass_ctx
@api_errors
def collections(c: Ctx, collection, repo, fmt):
    """Collections of external data (models managed outside Enterprise Studio), or the containers of one."""
    with c.client() as cl:
        rid = cl.resolve_repository(repo)
        path = f"/repositories/{rid}/collections" + (f"/{collection}/containers" if collection else "")
        body = cl.get_json(path) or {}
    items = body.get("_items", body if isinstance(body, list) else [])
    if fmt == "json":
        emit_json(items)
        return
    rows = [{"id": i.get("id"), "externalId": i.get("externalId"), "name": model.pick_name(i.get("name"), c.profile.language),
             "term": i.get("term"), "updatedAt": i.get("updatedAt")} for i in items]
    emit_rows(rows, fmt, title=("containers" if collection else "collections") + f" ({len(rows)})")


@main.command()
@click.option("--since", help="ISO date/time (inclusive), e.g. 2026-11-01T00:00:00Z.")
@click.option("--until", help="ISO date/time (exclusive).")
@click.option("--name", "names", multiple=True, help="Keep only these event names (e.g. 'Login Success').")
@click.option("--limit", "-n", default=100, show_default=True, help="Maximum events (0 = all).")
@FMT
@pass_ctx
@api_errors
def audit(c: Ctx, since, until, names, limit, fmt):
    """Horizzon audit log events (needs an API client with the Admin permission)."""
    with c.client() as cl:
        items = list(cl.paged("/auditevents", {"since": since, "until": until}, limit=limit, page_size=1000))
    want = set(_split(names))
    if want:
        items = [e for e in items if e.get("name") in want]
    if fmt == "json":
        emit_json(items)
        return
    rows = [{"date": e.get("date"), "name": e.get("name"), "source": e.get("eventSourceUsername"),
             "target": e.get("eventTargetUsername"), "modelPackage": e.get("collaborationName"),
             "group": e.get("groupName")} for e in items]
    emit_rows(rows, fmt, title=f"audit events ({len(rows)})")


@main.command()
@click.argument("path")
@click.option("--method", "-X", default="GET", show_default=True)
@click.option("--param", "-p", multiple=True, help="Query parameter key=value (repeatable).")
@click.option("--data", "-d", help="JSON body, or @file.json, or @- for stdin.")
@pass_ctx
@api_errors
def api(c: Ctx, path, method, param, data):
    """Call any Open API endpoint with your credentials.

    \b
    PATH is relative to /api/<version>:
      bzd api /repositories
      bzd api /repositories/171/objects -p type=ArchiMate:Node -p limit=5
      bzd api /repositories/171/objects/<id>/datablocks/default/appinfo -X PATCH -d '{"values":{"owner":"x"}}'
    """
    params = {}
    for p in param:
        if "=" not in p:
            raise click.BadParameter(f"expected key=value, got '{p}'", param_hint="--param")
        k, v = p.split("=", 1)
        params[k] = v
    kwargs: dict[str, Any] = {"params": params}
    if data:
        raw = sys.stdin.read() if data == "@-" else open(data[1:]).read() if data.startswith("@") else data
        kwargs["json"] = json.loads(raw)
    with c.client() as cl:
        r = cl.request(method.upper(), path, **kwargs)
    if not r.content:
        err.print(f"[dim]HTTP {r.status_code} (empty body)[/dim]")
        return
    try:
        emit_json(r.json())
    except ValueError:
        sys.stdout.write(r.text)


# =========================================================================== hidden helpers
@main.command("_install-browser", hidden=True, context_settings={"ignore_unknown_options": True})
@click.argument("args", nargs=-1, type=click.UNPROCESSED)
def install_browser(args):
    """Install Chromium for `bzd login` (used by the skill launcher)."""
    from playwright.__main__ import main as playwright_main
    sys.argv = ["playwright", "install", *args, "chromium"]
    playwright_main()


if __name__ == "__main__":  # pragma: no cover
    main()
