"""Record what a project's migrations do to its schema, without a database.

This file is exec'd by path under the *target project's* interpreter, so it may import
only stdlib + alembic + sqlalchemy (both guaranteed present in an Alembic project) and
must stay Python 3.9-compatible. It prints one JSON document to stdout.

Never runs env.py, never builds an engine, never opens a connection.
"""

import argparse
import json
import os
import re
import sys
import traceback
from contextlib import contextmanager

import sqlalchemy as sa
from alembic.config import Config
from alembic.operations import BatchOperations, Operations, ops
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

# ---------------------------------------------------------------- recording


class _BatchImpl:
    """Stand-in for BatchOperationsImpl.

    The real one reflects the table from a live database on flush(), and on SQLite
    `requires_recreate_in_batch` is true for nearly everything, so that's the normal
    path, not an edge case. The batch sugar methods only ever read these two
    attributes off `operations.impl`, so this is the whole contract.
    """

    def __init__(self, table_name, schema):
        self.table_name = table_name
        self.schema = schema


class _RecordingBatch(BatchOperations):
    def __init__(self, migration_context, impl, sink):
        BatchOperations.__init__(self, migration_context, impl=impl)
        self._sink = sink

    def invoke(self, operation):
        self._sink.append(operation)
        return None


class RecordingOperations(Operations):
    """Captures ops instead of executing them. All 30 sugar methods funnel through invoke()."""

    def __init__(self, migration_context, warn):
        Operations.__init__(self, migration_context)
        self.recorded = []
        self._warn = warn
        dialect = migration_context.dialect.name
        self._bind = sa.create_mock_engine(
            f"{dialect}://",
            lambda sql, *a, **kw: self._warn(
                "sql-via-get-bind", "executed SQL through get_bind(); not modeled"
            ),
        )

    def invoke(self, operation):
        self.recorded.append(operation)
        # Migrations do `t = op.create_table(...); op.bulk_insert(t, ...)`, so the real
        # Table has to come back out. Everything else returns None, as upstream does.
        if isinstance(operation, ops.CreateTableOp):
            return operation.to_table()
        return None

    def get_bind(self):
        # Connectionless, this would be None, and `op.get_bind().dialect.name` is a very
        # common idiom. Hand back a mock connection so the dialect branch resolves.
        return self._bind

    @contextmanager
    def batch_alter_table(self, table_name, schema=None, **kw):
        # Upstream hardcodes BatchOperations(...) rather than type(self), so every op
        # inside a batch block would escape invoke() entirely. Override wholesale, and
        # never call BatchOperationsImpl.flush().
        batch = _RecordingBatch(
            self.migration_context, _BatchImpl(table_name, schema), self.recorded
        )
        yield batch


# ---------------------------------------------------------------- normalizing

_UNSET = object()


def _type_str(type_, dialect):
    if type_ is None:
        return None
    try:
        return str(type_.compile(dialect=dialect))
    except Exception:
        return str(type_)


def _default_str(default):
    if default is None or default is False:
        return None
    if isinstance(default, sa.schema.DefaultClause):
        default = default.arg
    return str(default)


def _column(col, dialect):
    out = {
        "name": col.name,
        "type": _type_str(col.type, dialect),
        "nullable": bool(col.nullable),
        "primary_key": bool(col.primary_key),
        "server_default": _default_str(col.server_default),
        "comment": col.comment,
    }
    # Enum members are part of the declared scope, and the generic compile of sa.Enum is
    # just VARCHAR(n), which loses them.
    if isinstance(col.type, sa.Enum):
        out["enum"] = {"name": col.type.name, "values": list(col.type.enums)}
    # Inline `sa.Column("oid", sa.Integer, sa.ForeignKey("orgs.id"))` — without this the
    # ER diagram loses most of its edges.
    fks = [
        {"target": fk.target_fullname, "ondelete": fk.ondelete, "onupdate": fk.onupdate}
        for fk in col.foreign_keys
    ]
    if fks:
        out["foreign_keys"] = fks
    return out


def _table_constraint(c):
    """Constraints passed positionally into create_table, alongside the columns."""
    if isinstance(c, sa.PrimaryKeyConstraint):
        cols = [col.name for col in c.columns]
        if not cols:
            return None  # implied by the column-level primary_key flags
        return {"type": "primary_key", "name": c.name, "columns": cols}
    if isinstance(c, sa.UniqueConstraint):
        return {
            "type": "unique",
            "name": c.name,
            "columns": [col.name for col in c.columns],
        }
    if isinstance(c, sa.CheckConstraint):
        return {"type": "check", "name": c.name, "condition": str(c.sqltext)}
    if isinstance(c, sa.ForeignKeyConstraint):
        return {
            "type": "foreign_key",
            "name": c.name,
            "columns": [col.name for col in c.columns],
            "referent": [e.target_fullname for e in c.elements],
            "ondelete": c.ondelete,
            "onupdate": c.onupdate,
        }
    return None


def _normalize(op, dialect, warn):
    """One alembic ops object -> one plain dict. Field names verified against alembic 1.18."""
    t = type(op).__name__

    if t == "CreateTableOp":
        cols, cons = [], []
        for item in op.columns:
            if isinstance(item, sa.Column):
                cols.append(_column(item, dialect))
            else:
                c = _table_constraint(item)
                if c:
                    cons.append(c)
        return {
            "kind": "create_table",
            "table": op.table_name,
            "schema": op.schema,
            "comment": op.comment,
            "columns": cols,
            "constraints": cons,
        }

    if t == "DropTableOp":
        return {"kind": "drop_table", "table": op.table_name, "schema": op.schema}

    if t == "RenameTableOp":
        return {
            "kind": "rename_table",
            "table": op.table_name,
            "new_name": op.new_table_name,
            "schema": op.schema,
        }

    if t == "AddColumnOp":
        return {
            "kind": "add_column",
            "table": op.table_name,
            "schema": op.schema,
            "column": _column(op.column, dialect),
        }

    if t == "DropColumnOp":
        return {
            "kind": "drop_column",
            "table": op.table_name,
            "schema": op.schema,
            "column": op.column_name,
        }

    if t == "AlterColumnOp":
        # Two different sentinels upstream: name/type/nullable use None, but
        # server_default/comment use False, because None means "drop it". Only emit keys
        # that were actually modified.
        changes = {}
        if op.modify_name is not None:
            changes["name"] = op.modify_name
        if op.modify_type is not None:
            changes["type"] = _type_str(op.modify_type, dialect)
            if isinstance(op.modify_type, sa.Enum):
                changes["enum"] = {
                    "name": op.modify_type.name,
                    "values": list(op.modify_type.enums),
                }
        if op.modify_nullable is not None:
            changes["nullable"] = bool(op.modify_nullable)
        if op.modify_server_default is not False:
            changes["server_default"] = _default_str(op.modify_server_default)
        if op.modify_comment is not False:
            changes["comment"] = op.modify_comment
        return {
            "kind": "alter_column",
            "table": op.table_name,
            "schema": op.schema,
            "column": op.column_name,
            "changes": changes,
        }

    if t == "CreateIndexOp":
        return {
            "kind": "create_index",
            "table": op.table_name,
            "schema": op.schema,
            "name": op.index_name,
            "columns": [str(c) for c in op.columns],
            "unique": bool(op.unique),
        }

    if t == "DropIndexOp":
        return {
            "kind": "drop_index",
            "table": op.table_name,
            "schema": op.schema,
            "name": op.index_name,
        }

    if t == "CreateForeignKeyOp":
        return {
            "kind": "create_foreign_key",
            "table": op.source_table,  # NB: not table_name, unlike every other op
            "schema": op.kw.get("source_schema"),
            "name": op.constraint_name,
            "columns": list(op.local_cols),
            "referent_table": op.referent_table,
            "referent_columns": list(op.remote_cols),
            "ondelete": op.kw.get("ondelete"),
            "onupdate": op.kw.get("onupdate"),
        }

    if t == "CreateUniqueConstraintOp":
        return {
            "kind": "create_unique",
            "table": op.table_name,
            "schema": op.schema,
            "name": op.constraint_name,
            "columns": list(op.columns),
        }

    if t == "CreatePrimaryKeyOp":
        return {
            "kind": "create_primary_key",
            "table": op.table_name,
            "schema": op.schema,
            "name": op.constraint_name,
            "columns": list(op.columns),
        }

    if t == "CreateCheckConstraintOp":
        return {
            "kind": "create_check",
            "table": op.table_name,
            "schema": op.schema,
            "name": op.constraint_name,
            "condition": str(op.condition),
        }

    if t == "DropConstraintOp":
        return {
            "kind": "drop_constraint",
            "table": op.table_name,
            "schema": op.schema,
            "name": op.constraint_name,
            "constraint_type": op.constraint_type,
        }

    if t in ("CreateTableCommentOp", "DropTableCommentOp"):
        return {
            "kind": "table_comment",
            "table": op.table_name,
            "schema": op.schema,
            "comment": getattr(op, "comment", None),
        }

    if t == "ExecuteSQLOp":
        sql = op.sqltext if isinstance(op.sqltext, str) else str(op.sqltext)
        warn("raw-sql", f"op.execute() is opaque to the schema model: {_snip(sql)}")
        return {"kind": "raw_sql", "sql": sql}

    if t == "BulkInsertOp":
        # Data only, no schema effect. Recorded so the report can say it happened.
        name = getattr(op.table, "name", str(op.table))
        return {"kind": "bulk_insert", "table": name, "rows": len(op.rows)}

    warn("unknown-op", f"unhandled operation {t}, ignored")
    return {"kind": "unknown", "op": t}


def _snip(s, n=80):
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------------------------------------------------------------- walking


def _apply_prepend_sys_path(config, ini_dir):
    # Normally env.py's caller does this. We don't run env.py.
    raw = config.get_main_option("prepend_sys_path")
    if not raw:
        return
    for p in re.split(r"[,;\s]+", raw):
        if p:
            sys.path.insert(0, str((ini_dir / p).resolve()))


def run(ini_path, bind_dialect, render_dialect):
    import pathlib

    ini = pathlib.Path(ini_path).resolve()
    # alembic resolves a relative script_location against the CWD, which is why you run
    # `alembic` from the project root. Same rules here. We're a one-shot subprocess.
    os.chdir(ini.parent)
    config = Config(str(ini))
    _apply_prepend_sys_path(config, ini.parent)
    script = ScriptDirectory.from_config(config)

    rdialect = None
    if render_dialect:
        rdialect = sa.engine.url.make_url(f"{render_dialect}://").get_dialect()()

    ctx = MigrationContext.configure(dialect_name=bind_dialect)  # connection=None; no DB
    warnings = []
    current = {"rev": None}

    def warn(kind, message):
        warnings.append({"rev": current["rev"], "kind": kind, "message": message})

    recorder = RecordingOperations(ctx, warn)

    revisions = []
    import alembic.op

    alembic.op._proxy = recorder  # _install_proxy() no-ops on a subclass; this is all it does
    try:
        # walk_revisions() yields head->base. _upgrade_revs is the exact list alembic
        # itself executes, and hands back migration_fn already bound to module.upgrade.
        for step in script._upgrade_revs("heads", "base"):
            s = step.revision
            current["rev"] = s.revision
            recorder.recorded = []
            try:
                step.migration_fn()
            except Exception as exc:
                sys.stderr.write(
                    f"alembic-output: revision {s.revision} ({s.path}) failed to replay:\n\n"
                    f"{traceback.format_exc()}\n"
                )
                raise SystemExit(1) from exc
            down = s.down_revision
            revisions.append(
                {
                    "rev": s.revision,
                    "down": list(down) if isinstance(down, tuple) else ([down] if down else []),
                    "branch_labels": sorted(s.branch_labels or []),
                    "doc": s.doc,
                    "ops": [_normalize(o, rdialect, warn) for o in recorder.recorded],
                }
            )
    finally:
        alembic.op._proxy = None

    return {
        "heads": list(script.get_heads()),
        "bind_dialect": bind_dialect,
        "render_dialect": render_dialect,
        "revisions": revisions,
        "warnings": warnings,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--bind-dialect", default="postgresql")
    ap.add_argument("--render-dialect", default=None)
    a = ap.parse_args()
    json.dump(run(a.config, a.bind_dialect, a.render_dialect), sys.stdout)


if __name__ == "__main__":
    main()
