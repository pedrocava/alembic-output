"""Mermaid diagrams: the schema as an ER diagram, the revisions as a DAG."""

from __future__ import annotations

import re
import typing

from .. import schema

# Mermaid's erDiagram grammar allows parens and brackets in an attribute type, but NOT spaces
# or commas — so "DOUBLE PRECISION" and "NUMERIC(10, 2)" break the whole diagram, not just
# their own line.
_BAD_TYPE = re.compile(r"[^A-Za-z0-9_()\[\]-]+")


def _type(t: str | None) -> str:
    if not t:
        return "unknown"
    return _BAD_TYPE.sub("_", t).strip("_") or "unknown"


def _name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", name)


def er(snap: schema.Snapshot) -> str:
    lines = ["erDiagram"]
    tables = snap["tables"]

    for key, t in tables.items():
        fk_cols = {c for fk in t["foreign_keys"] for c in fk["columns"]}
        uq_cols = {c for u in t["unique"].values() for c in u["columns"]}
        lines.append(f"    {_name(key)} {{")
        for col in t["columns"].values():
            keys = []
            if col["name"] in t["primary_key"]:
                keys.append("PK")
            if col["name"] in fk_cols:
                keys.append("FK")
            if col["name"] in uq_cols:
                keys.append("UK")
            parts = [_type(col["type"]), _name(col["name"])]
            if keys:
                parts.append(",".join(keys))
            note = col.get("comment") or ("nullable" if col["nullable"] else "not null")
            parts.append(f'"{note}"')
            lines.append("        " + " ".join(parts))
        lines.append("    }")

    for key, t in tables.items():
        for fk in t["foreign_keys"]:
            parent = fk["referent_table"]
            if not parent or parent not in tables:
                continue  # dangling reference; don't invent an entity for it
            optional = any(t["columns"].get(c, {}).get("nullable", True) for c in fk["columns"])
            arrow = "||--o{" if optional else "||--|{"
            label = fk["name"] or "references"
            lines.append(f'    {_name(parent)} {arrow} {_name(key)} : "{label}"')

    return "\n".join(lines)


def history(revisions: list[dict[str, typing.Any]], heads: list[str]) -> str:
    lines = ["graph TD"]
    for r in revisions:
        doc = (r.get("doc") or "").replace('"', "'").split("\n")[0]
        tag = " ⬅ head" if r["rev"] in heads else ""
        lines.append(f'    {_name(r["rev"])}["{r["rev"]}<br/>{doc}{tag}"]')
    for r in revisions:
        for down in r["down"]:
            lines.append(f"    {_name(down)} --> {_name(r['rev'])}")
    return "\n".join(lines)


def fence(diagram: str) -> str:
    return f"```mermaid\n{diagram}\n```\n"
