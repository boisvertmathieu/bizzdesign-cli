"""Rendering: rich tables for humans, JSON / CSV / TSV for scripts and agents."""

from __future__ import annotations

import csv
import json
import sys
from typing import Any

from rich.console import Console
from rich.table import Table

console = Console()
err = Console(stderr=True)

FORMATS = ("table", "json", "csv", "tsv")
WIDE = {"name", "otherName", "fromName", "toName", "masterCollaborationName", "description", "label"}


def cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return "; ".join(cell(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def emit_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def columns(rows: list[dict[str, Any]], fields: list[str] | None = None) -> list[str]:
    if fields:
        return fields
    cols: list[str] = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    return cols


def emit_rows(rows: list[dict[str, Any]], fmt: str, title: str | None = None, fields: list[str] | None = None,
              headers: bool = True) -> None:
    if fields:
        rows = [{k: r.get(k) for k in fields} for r in rows]
    if fmt == "json":
        emit_json(rows)
        return
    cols = columns(rows, fields)
    if fmt in ("csv", "tsv"):
        w = csv.writer(sys.stdout, delimiter="," if fmt == "csv" else "\t", lineterminator="\n")
        if headers:
            w.writerow(cols)
        for r in rows:
            w.writerow([cell(r.get(c)) for c in cols])
        return
    t = Table(title=title, header_style="bold cyan", title_justify="left", show_header=headers)
    for c in cols:
        t.add_column(c, overflow="fold", no_wrap=c in ("id", "type", "relationType"),
                     max_width=60 if c in WIDE else None)
    for r in rows:
        t.add_row(*[cell(r.get(c)) for c in cols])
    console.print(t)


def emit_record(rec: dict[str, Any], fmt: str) -> None:
    if fmt == "json":
        emit_json(rec)
        return
    if fmt in ("csv", "tsv"):
        emit_rows([rec], fmt)
        return
    t = Table(show_header=False, box=None, pad_edge=False)
    t.add_column(style="bold cyan", no_wrap=True)
    t.add_column(overflow="fold")
    for k, v in rec.items():
        s = cell(v)
        if s != "":
            t.add_row(k, s)
    console.print(t)
