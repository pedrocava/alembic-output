"""Human-readable reports."""

from __future__ import annotations

import typing

from .. import schema
from . import mermaid

Warnings = list[dict[str, typing.Any]]


def _fmt(v: typing.Any) -> str:
    return "—" if v in (None, "") else f"`{v}`"


def unmodeled(warnings: Warnings) -> str:
    out = [
        "> ### ⚠ Unmodeled operations",
        "> The schema below is **incomplete**. These operations changed the database in ways "
        "this tool cannot see:",
        ">",
    ]
    for w in warnings:
        out.append(f"> - `{w['rev']}` — {w['message']}")
    return "\n".join(out)


def snapshot(snap: schema.Snapshot, warnings: Warnings | None = None) -> str:
    out = ["# Schema", ""]
    if warnings:
        out += [unmodeled(warnings), ""]
    if not snap["tables"]:
        out.append("_No tables._")
    for key, t in snap["tables"].items():
        out.append(f"## `{key}`")
        if t.get("inferred"):
            out.append(
                "> ⚠ **Inferred table.** It was never created by an `op.create_table()` — "
                "something outside the model (almost certainly raw SQL) made it. "
                "The columns below are only the ones we saw touched."
            )
        if t["comment"]:
            out.append(f"_{t['comment']}_")
        out += ["", "| column | type | null | default | comment |", "|---|---|---|---|---|"]
        for col in t["columns"].values():
            flag = " 🔑" if col["name"] in t["primary_key"] else ""
            out.append(
                f"| `{col['name']}`{flag} | {_fmt(col['type'])} | "
                f"{'yes' if col['nullable'] else 'no'} | {_fmt(col['server_default'])} | "
                f"{col.get('comment') or ''} |"
            )
        out.append("")
        for col in t["columns"].values():
            if col.get("enum"):
                e = col["enum"]
                out.append(f"- enum `{e['name']}` on `{col['name']}`: {', '.join(e['values'])}")
        for fk in t["foreign_keys"]:
            ref = f"{fk['referent_table']}({', '.join(fk['referent_columns'])})"
            od = f" on delete {fk['ondelete']}" if fk.get("ondelete") else ""
            out.append(f"- foreign key `{', '.join(fk['columns'])}` → `{ref}`{od}")
        for u in t["unique"].values():
            out.append(f"- unique `{u['name']}`: {', '.join(u['columns'])}")
        for c in t["checks"].values():
            out.append(f"- check `{c['name']}`: `{c['condition']}`")
        for i in t["indexes"].values():
            kind = "unique index" if i["unique"] else "index"
            out.append(f"- {kind} `{i['name']}`: {', '.join(i['columns'])}")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def er(diagram: str, warnings: Warnings) -> str:
    body = f"# Schema\n\n{mermaid.fence(diagram)}"
    if warnings:
        body += "\n" + unmodeled(warnings) + "\n"
    return body


def _body(
    delta: dict[str, typing.Any], renames: dict[str, dict[str, str]] | None = None
) -> list[str]:
    """`renames` maps table -> {old_column: new_column}, so a rename doesn't read as a drop."""
    renames = renames or {}
    out: list[str] = []
    for key, t in delta["tables_added"].items():
        cols = ", ".join(f"`{c}`" for c in t["columns"])
        out.append(f"- **+ table** `{key}` ({cols or 'no columns'})")
    for key in delta["tables_removed"]:
        out.append(f"- **− table** `{key}`")
    for key, d in delta["tables_changed"].items():
        out.append(f"- **~ table** `{key}`")
        renamed = renames.get(key, {})
        for old, new in renamed.items():
            out.append(f"    - ↻ column `{old}` renamed to `{new}`")
        for col in d.get("columns", {}).get("added", {}):
            if col not in renamed.values():
                out.append(f"    - + column `{col}`")
        for col in d.get("columns", {}).get("removed", {}):
            if col not in renamed:
                out.append(f"    - − column `{col}`")
        for col, ch in d.get("columns", {}).get("changed", {}).items():
            for field in ("type", "nullable", "server_default", "comment"):
                if ch["from"].get(field) != ch["to"].get(field):
                    out.append(
                        f"    - ~ column `{col}`.{field}: "
                        f"{_fmt(ch['from'].get(field))} → {_fmt(ch['to'].get(field))}"
                    )
        if "primary_key" in d:
            out.append(
                f"    - ~ primary key: {d['primary_key']['from']} → {d['primary_key']['to']}"
            )
        for part, verb in (("unique", "unique"), ("checks", "check"), ("indexes", "index")):
            for name in d.get(part, {}).get("added", {}):
                out.append(f"    - + {verb} `{name}`")
            for name in d.get(part, {}).get("removed", {}):
                out.append(f"    - − {verb} `{name}`")
        for fk in d.get("foreign_keys", {}).get("added", []):
            out.append(
                f"    - + foreign key `{', '.join(fk['columns'])}` → `{fk['referent_table']}`"
            )
        for fk in d.get("foreign_keys", {}).get("removed", []):
            out.append(f"    - − foreign key `{', '.join(fk['columns'])}`")
        if "comment" in d:
            out.append(
                f"    - ~ comment: {_fmt(d['comment']['from'])} → {_fmt(d['comment']['to'])}"
            )
    return out


def delta(d: dict[str, typing.Any], title: str = "Diff") -> str:
    body = _body(d)
    return "\n".join([f"## {title}", "", *(body or ["_No schema change._"])]).rstrip() + "\n"


def _renames(rev: dict[str, typing.Any]) -> dict[str, dict[str, str]]:
    # ponytail: only used for single-revision diffs, where a rename is unambiguous. Over a
    # multi-revision range a column renamed twice (a->b->c) would need chain-following;
    # there, add+drop is the honest reading.
    out: dict[str, dict[str, str]] = {}
    for op in rev["ops"]:
        if op["kind"] == "alter_column" and "name" in op["changes"]:
            out.setdefault(op["table"], {})[op["column"]] = op["changes"]["name"]
    return out


def accumulation(steps: list[tuple[dict[str, typing.Any], dict[str, typing.Any]]]) -> str:
    """Per-revision sections: the schema accumulating, one migration at a time."""
    out = ["# Accumulated changes", ""]
    for rev, d in steps:
        doc = (rev.get("doc") or "").split("\n")[0]
        out.append(f"## `{rev['rev']}` — {doc}")
        body = _body(d, _renames(rev))
        out += body if body else ["_No schema change._"]
        for o in rev["ops"]:
            if o["kind"] == "raw_sql":
                out.append(f"    - ⚠ **raw SQL, not modeled**: `{o['sql'].strip()}`")
            elif o["kind"] == "bulk_insert":
                out.append(f"    - (data) bulk insert of {o['rows']} row(s) into `{o['table']}`")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def history(revisions: list[dict[str, typing.Any]], heads: list[str]) -> str:
    out = ["# Revision history", ""]
    for r in revisions:
        doc = (r.get("doc") or "").split("\n")[0]
        down = ", ".join(f"`{d}`" for d in r["down"]) or "_base_"
        tag = " **← head**" if r["rev"] in heads else ""
        merge = " _(merge)_" if len(r["down"]) > 1 else ""
        out.append(f"- `{r['rev']}`{tag}{merge} — {doc}  \n  from: {down}")
    return "\n".join(out).rstrip() + "\n"
