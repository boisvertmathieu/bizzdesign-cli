"""Helpers on top of the Open API: names, search, resolution, relations, type counts.

The Open API has no full-text search: objects are listed (optionally filtered by
type, model, scheme or parent) and ``bzd`` matches names locally. Listing is fast
when data blocks are left out (``excludeDataBlocks=true``, since 3.0.1).
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any, Iterable

from .client import ApiError, HorizzonClient

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
SCAN_PAGE = 5000


def is_uuid(value: str) -> bool:
    return bool(UUID_RE.match(value or ""))


def pick_name(names: Any, lang: str = "en") -> str:
    """Pick a display name from a multilingual name object ({"en": ..., "nl": ...})."""
    if isinstance(names, str):
        return names
    if not isinstance(names, dict) or not names:
        return ""
    for key in (lang, lang.split("-")[0], "en"):
        if names.get(key):
            return str(names[key])
    return next((str(v) for v in names.values() if v), "")


def fold(text: str) -> str:
    """Case- and accent-insensitive form used for matching."""
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in nfkd if not unicodedata.combining(c)).casefold().strip()


def object_names(obj: dict[str, Any]) -> dict[str, str]:
    n = obj.get("objectName") or obj.get("name") or {}
    return n if isinstance(n, dict) else {"": str(n)}


def object_row(obj: dict[str, Any], lang: str = "en") -> dict[str, Any]:
    """Compact, stable view of an object for tables and agents."""
    row: dict[str, Any] = {
        "id": obj.get("id"),
        "name": pick_name(object_names(obj), lang),
        "type": obj.get("type") or obj.get("term"),
        "parentId": obj.get("parentId"),
    }
    if obj.get("externalId"):
        row["externalId"] = obj["externalId"]
    blocks = obj.get("documents") or obj.get("dataBlocks")
    if blocks:
        row["dataBlocks"] = [f"{b.get('schemaNamespace')}:{b.get('schemaName')}" for b in blocks]
    row["updatedAt"] = obj.get("updatedAtAggregated") or obj.get("updatedAt")
    return row


def relation_row(rel: dict[str, Any], lang: str = "en", focus: str | None = None) -> dict[str, Any]:
    row = {
        "relationId": rel.get("relationId") or rel.get("id"),
        "relationType": rel.get("relationType") or rel.get("term"),
        "relationName": pick_name(rel.get("relationName") or rel.get("name"), lang),
        "fromId": rel.get("fromId"),
        "fromName": pick_name(rel.get("fromName"), lang),
        "fromType": rel.get("fromType"),
        "toId": rel.get("toId"),
        "toName": pick_name(rel.get("toName"), lang),
        "toType": rel.get("toType"),
    }
    if focus:
        out = rel.get("fromId") == focus
        row = {
            "direction": "out" if out else "in",
            "relationType": row["relationType"],
            "relationName": row["relationName"],
            "otherId": row["toId"] if out else row["fromId"],
            "otherName": row["toName"] if out else row["fromName"],
            "otherType": row["toType"] if out else row["fromType"],
            "relationId": row["relationId"],
        }
    return row


def iter_objects(cl: HorizzonClient, repo: int, *, type_: str | None = None, model: str | None = None,
                 scheme: str | None = None, parent: str | None = None, updated_after: str | None = None,
                 with_blocks: bool = False, extra: dict[str, Any] | None = None, limit: int = 100,
                 page_size: int = 1000) -> Iterable[dict[str, Any]]:
    params = {"type": type_, "modelId": model, "schemeId": scheme, "parentId": parent,
              "updatedAfter": updated_after, "excludeDataBlocks": None if with_blocks else "true", **(extra or {})}
    return cl.paged(f"/repositories/{repo}/objects", params, limit=limit, page_size=page_size)


def search_objects(cl: HorizzonClient, repo: int, text: str, *, type_: str | None = None,
                   model: str | None = None, exact: bool = False, limit: int = 20, max_scan: int = 0,
                   lang: str = "en") -> dict[str, Any]:
    """Match object names (all languages) locally. Returns rows ranked exact > prefix > word > substring."""
    want = fold(text)
    words = want.split()
    scored: list[tuple[int, str, dict[str, Any]]] = []
    scanned = 0
    for obj in iter_objects(cl, repo, type_=type_, model=model, limit=max_scan, page_size=SCAN_PAGE):
        scanned += 1
        best = 0
        for name in object_names(obj).values():
            f = fold(name)
            if not f:
                continue
            if f == want:
                best = max(best, 4)
            elif exact:
                continue
            elif f.startswith(want):
                best = max(best, 3)
            elif want in f:
                best = max(best, 2)
            elif words and all(w in f for w in words):
                best = max(best, 1)
        if best:
            row = object_row(obj, lang)
            scored.append((best, fold(row["name"]), row))
    scored.sort(key=lambda t: (-t[0], t[1]))
    rows = [r for _, _, r in scored]
    return {"query": text, "type": type_, "scanned": scanned, "truncated": bool(max_scan) and scanned >= max_scan,
            "total_matches": len(rows), "rows": rows[:limit] if limit > 0 else rows}


def resolve_object(cl: HorizzonClient, repo: int, ident: str, *, type_: str | None = None,
                   lang: str = "en") -> dict[str, Any]:
    """Return the full object for a UUID, or for a name that matches exactly one object."""
    if is_uuid(ident):
        return cl.get_json(f"/repositories/{repo}/objects/{ident}",
                           {"includeExternalId": "true", "includeProfiles": "true", "includeMetrics": "true"})
    res = search_objects(cl, repo, ident, type_=type_, limit=0, lang=lang)
    rows = res["rows"]
    exact = [r for r in rows if fold(r["name"]) == fold(ident)]
    hits = exact or rows
    if not hits:
        raise LookupError(f"No object named '{ident}'" + (f" of type {type_}" if type_ else "")
                          + ". Try `bzd search` with a shorter text.")
    if len(hits) > 1:
        lines = "\n".join(f"  {r['id']}  {r['type']}  {r['name']}" for r in hits[:15])
        more = f"\n  ... {len(hits) - 15} more" if len(hits) > 15 else ""
        raise LookupError(f"'{ident}' is ambiguous ({len(hits)} objects); pass an id or --type:\n{lines}{more}")
    return resolve_object(cl, repo, hits[0]["id"], lang=lang)


def related(cl: HorizzonClient, repo: int, obj_id: str, *, direction: str = "both",
            relation_type: str | None = None, limit: int = 0) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if direction in ("both", "out"):
        out += list(cl.paged(f"/repositories/{repo}/relations", {"fromId": obj_id, "relationType": relation_type},
                             limit=limit, page_size=SCAN_PAGE))
    if direction in ("both", "in"):
        out += list(cl.paged(f"/repositories/{repo}/relations", {"toId": obj_id, "relationType": relation_type},
                             limit=limit, page_size=SCAN_PAGE))
    seen, uniq = set(), []
    for r in out:
        key = r.get("relationId")
        if key not in seen:
            seen.add(key)
            uniq.append(r)
    return uniq


def type_counts(cl: HorizzonClient, repo: int, *, model: str | None = None, prefix: str | None = None,
                max_scan: int = 0) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    for obj in iter_objects(cl, repo, model=model, limit=max_scan, page_size=SCAN_PAGE):
        t = obj.get("type") or "?"
        if not prefix or fold(t).startswith(fold(prefix)):
            counts[t] += 1
    return [{"type": t, "count": n} for t, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def objects_by_ids(cl: HorizzonClient, repo: int, ids: list[str], *, with_blocks: bool = True) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in range(0, len(ids), 10000):
        chunk = ids[i:i + 10000]
        try:
            out += list(cl.paged(f"/repositories/{repo}/objects/by-ids",
                                 {"excludeDataBlocks": None if with_blocks else "true"},
                                 limit=0, page_size=len(chunk), method="POST", json_body={"objectIds": chunk}))
        except ApiError as e:
            if e.status not in (404, 405):
                raise
            # Before 3.0.1: one request per object.
            out += [cl.get_json(f"/repositories/{repo}/objects/{oid}") for oid in chunk]
    return out
