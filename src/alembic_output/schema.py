"""Fold recorded operations into a schema state, and diff two states.

Plain dicts in, plain dicts out. No SQLAlchemy here — the probe already rendered types to
strings, which is what lets this module stay pure and testable without a database or even
alembic installed.
"""

from __future__ import annotations

import re
from typing import Any

Snapshot = dict[str, Any]
Table = dict[str, Any]
Op = dict[str, Any]


def _key(table: str, schema: str | None) -> str:
    return f"{schema}.{table}" if schema else table


def _new_table(name: str, schema: str | None) -> Table:
    return {
        "name": name,
        "schema": schema,
        "comment": None,
        "columns": {},
        "primary_key": [],
        "foreign_keys": [],
        "unique": {},
        "checks": {},
        "indexes": {},
    }


def _split_fks(col: dict[str, Any]) -> list[dict[str, Any]]:
    """Pull inline `sa.Column(..., sa.ForeignKey("orgs.id"))` up to the table level.

    Table-level and column-level foreign keys mean the same thing, and the ER renderer
    should only have to look in one place.
    """
    out = []
    for fk in col.pop("foreign_keys", []):
        target = fk["target"]  # "orgs.id" or "schema.orgs.id"
        ref_table, _, ref_col = target.rpartition(".")
        out.append(
            {
                "name": None,
                "columns": [col["name"]],
                "referent_table": ref_table,
                "referent_columns": [ref_col],
                "ondelete": fk.get("ondelete"),
                "onupdate": fk.get("onupdate"),
            }
        )
    return out


def fold(ops: list[Op]) -> Snapshot:
    """Apply an ordered list of normalized operations to an empty schema."""
    tables: dict[str, Table] = {}

    def get(op: Op) -> Table:
        k = _key(op["table"], op.get("schema"))
        if k not in tables:
            # The table was created somewhere we can't see — almost always a raw-SQL
            # op.execute("CREATE TABLE ..."). Stub it rather than crashing, and mark it so
            # the report can say the model is incomplete here.
            tables[k] = _new_table(op["table"], op.get("schema"))
            tables[k]["inferred"] = True
        return tables[k]

    for op in ops:
        kind = op["kind"]

        if kind == "create_table":
            t = _new_table(op["table"], op.get("schema"))
            t["comment"] = op.get("comment")
            for col in op["columns"]:
                col = dict(col)
                t["foreign_keys"].extend(_split_fks(col))
                t["columns"][col["name"]] = col
                if col.get("primary_key"):
                    t["primary_key"].append(col["name"])
            for c in op.get("constraints", []):
                _add_constraint(t, c)
            tables[_key(op["table"], op.get("schema"))] = t

        elif kind == "drop_table":
            tables.pop(_key(op["table"], op.get("schema")), None)

        elif kind == "rename_table":
            old = _key(op["table"], op.get("schema"))
            if old in tables:
                t = tables.pop(old)
                t["name"] = op["new_name"]
                tables[_key(op["new_name"], op.get("schema"))] = t

        elif kind == "add_column":
            t = get(op)
            col = dict(op["column"])
            t["foreign_keys"].extend(_split_fks(col))
            t["columns"][col["name"]] = col
            if col.get("primary_key"):
                t["primary_key"].append(col["name"])

        elif kind == "drop_column":
            t = get(op)
            t["columns"].pop(op["column"], None)
            _prune_column(t, op["column"])

        elif kind == "alter_column":
            t = get(op)
            col = t["columns"].get(op["column"])
            if col is None:
                continue
            ch = op["changes"]
            for field in ("type", "nullable", "server_default", "comment", "enum"):
                if field in ch:
                    col[field] = ch[field]
            if "name" in ch:
                _rename_column(t, op["column"], ch["name"])

        elif kind == "create_index":
            t = get(op)
            t["indexes"][op["name"]] = {
                "name": op["name"],
                "columns": op["columns"],
                "unique": op["unique"],
            }

        elif kind == "drop_index":
            get(op)["indexes"].pop(op["name"], None)

        elif kind == "create_foreign_key":
            get(op)["foreign_keys"].append(
                {
                    "name": op["name"],
                    "columns": op["columns"],
                    "referent_table": op["referent_table"],
                    "referent_columns": op["referent_columns"],
                    "ondelete": op.get("ondelete"),
                    "onupdate": op.get("onupdate"),
                }
            )

        elif kind == "create_unique":
            get(op)["unique"][op["name"]] = {"name": op["name"], "columns": op["columns"]}

        elif kind == "create_primary_key":
            get(op)["primary_key"] = list(op["columns"])

        elif kind == "create_check":
            get(op)["checks"][op["name"]] = {"name": op["name"], "condition": op["condition"]}

        elif kind == "drop_constraint":
            t = get(op)
            name = op["name"]
            t["unique"].pop(name, None)
            t["checks"].pop(name, None)
            t["foreign_keys"] = [fk for fk in t["foreign_keys"] if fk["name"] != name]

        elif kind == "table_comment":
            get(op)["comment"] = op.get("comment")

        # raw_sql, bulk_insert, unknown: no modelable schema effect. The probe already
        # warned about them; they are reported, not folded.

    return {"tables": tables}


def _add_constraint(t: Table, c: dict[str, Any]) -> None:
    kind = c["type"]
    if kind == "primary_key":
        t["primary_key"] = list(c["columns"])
    elif kind == "unique":
        t["unique"][c["name"]] = {"name": c["name"], "columns": c["columns"]}
    elif kind == "check":
        t["checks"][c["name"]] = {"name": c["name"], "condition": c["condition"]}
    elif kind == "foreign_key":
        ref = [e.rpartition(".") for e in c["referent"]]
        t["foreign_keys"].append(
            {
                "name": c["name"],
                "columns": c["columns"],
                "referent_table": ref[0][0] if ref else None,
                "referent_columns": [r[2] for r in ref],
                "ondelete": c.get("ondelete"),
                "onupdate": c.get("onupdate"),
            }
        )


def _prune_column(t: Table, name: str) -> None:
    """A dropped column takes its indexes and constraints with it, as in a real database."""
    t["primary_key"] = [c for c in t["primary_key"] if c != name]
    t["foreign_keys"] = [fk for fk in t["foreign_keys"] if name not in fk["columns"]]
    t["unique"] = {k: u for k, u in t["unique"].items() if name not in u["columns"]}
    t["indexes"] = {k: i for k, i in t["indexes"].items() if name not in i["columns"]}
    # A CHECK references its columns inside a SQL string, so this is a word-boundary match
    # rather than a lookup. ponytail: no SQL parsing — a column name appearing inside a
    # string literal in the condition would false-positive. Parse the condition if that
    # ever actually bites.
    ref = re.compile(rf"\b{re.escape(name)}\b")
    t["checks"] = {k: c for k, c in t["checks"].items() if not ref.search(c["condition"])}


def _rename_column(t: Table, old: str, new: str) -> None:
    # Rebuild to preserve column order — a renamed column stays where it was.
    t["columns"] = {
        (new if k == old else k): ({**v, "name": new} if k == old else v)
        for k, v in t["columns"].items()
    }
    t["primary_key"] = [new if c == old else c for c in t["primary_key"]]
    for fk in t["foreign_keys"]:
        fk["columns"] = [new if c == old else c for c in fk["columns"]]
    for group in (t["unique"], t["indexes"]):
        for item in group.values():
            item["columns"] = [new if c == old else c for c in item["columns"]]


# ---------------------------------------------------------------- diff


def _dict_diff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    added = {k: v for k, v in b.items() if k not in a}
    removed = {k: v for k, v in a.items() if k not in b}
    changed = {k: {"from": a[k], "to": b[k]} for k in a if k in b and a[k] != b[k]}
    return {"added": added, "removed": removed, "changed": changed}


def _table_diff(a: Table, b: Table) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for part in ("columns", "unique", "checks", "indexes"):
        d = _dict_diff(a[part], b[part])
        if any(d.values()):
            out[part] = d
    if a["primary_key"] != b["primary_key"]:
        out["primary_key"] = {"from": a["primary_key"], "to": b["primary_key"]}
    if a["comment"] != b["comment"]:
        out["comment"] = {"from": a["comment"], "to": b["comment"]}
    # FKs are a list (they can be unnamed), so compare as a set of their content
    fa = {_fk_id(f) for f in a["foreign_keys"]}
    fb = {_fk_id(f) for f in b["foreign_keys"]}
    if fa != fb:
        out["foreign_keys"] = {
            "added": [f for f in b["foreign_keys"] if _fk_id(f) not in fa],
            "removed": [f for f in a["foreign_keys"] if _fk_id(f) not in fb],
        }
    return out


def _fk_id(fk: dict[str, Any]) -> tuple[Any, ...]:
    return (
        tuple(fk["columns"]),
        fk["referent_table"],
        tuple(fk["referent_columns"]),
        fk.get("ondelete"),
    )


def diff(before: Snapshot, after: Snapshot) -> dict[str, Any]:
    """Structural delta between two folded snapshots."""
    a, b = before["tables"], after["tables"]
    changed = {}
    for k in a:
        if k in b:
            d = _table_diff(a[k], b[k])
            if d:
                changed[k] = d
    return {
        "tables_added": {k: v for k, v in b.items() if k not in a},
        "tables_removed": sorted(k for k in a if k not in b),
        "tables_changed": changed,
    }


def is_empty(delta: dict[str, Any]) -> bool:
    return not (delta["tables_added"] or delta["tables_removed"] or delta["tables_changed"])
