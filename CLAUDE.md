# alembic-output

Computes the end-state schema of an Alembic project's migrations **without a database**, and
exports it as YAML, JSON, Markdown and Mermaid.

@docs/guidelines.md

## Architecture

`probe.py` is the only code that touches the target project, and it speaks JSON. It is exec'd by
path under the *target project's* interpreter (auto-detected `.venv`, override with `--python`),
because migrations import project code (`from myapp.models import GUID`) that our own isolated env
cannot resolve. Everything else — folding, diffing, rendering — runs in our env against that JSON.

Two constraints follow, and both are load-bearing:

- `probe.py` may import **only** stdlib + `alembic` + `sqlalchemy` (guaranteed present in any
  Alembic project), and must stay **Python 3.9-compatible** — it has to clear the *target's*
  floor, not ours. The rest of the package requires 3.11+.
- Nothing in the probe may open a connection, build an engine, or run `env.py`.

`cli.py` is the only module that imports `typer`. Everything else raises `errors.Error` for a
problem that is the user's to fix, and the CLI turns it into a one-line message at the boundary.
Anything *else* escaping is a bug in us and should look like one — a traceback.

### Deliberate exception to "more small modules"

`probe.py` stays a **single file, exec'd by path**, against the small-modules guideline. Being one
self-contained file is what makes it trivially portable into any interpreter; a package would have
to become `python -m` with `PYTHONPATH` juggling. The trade-off was weighed and portability won.
Split it only if you're willing to re-verify the `uvx` cold-start and 3.9 paths.

## Alembic internals we depend on

Verified against alembic 1.18 source. Each is counterintuitive and fails *silently* if regressed,
so `tests/probe.py` pins one test per item:

- `Operations.invoke()` is the single choke point — all 30 `@register_operation` sugar methods
  funnel through it. It must return `operation.to_table()` for `CreateTableOp`, because migrations
  do `t = op.create_table(...); op.bulk_insert(t, ...)`.
- The `op` proxy installs by **plain assignment** (`alembic.op._proxy = recorder`).
  `_install_proxy()` silently no-ops on a subclass (its registry is keyed by exact class), and
  `Operations.context()` hardcodes `Operations(...)`, ignoring `cls`.
- `batch_alter_table()` **bypasses `invoke()`** — it hardcodes `BatchOperations` rather than
  `type(self)`, and its `flush()` reflects the table from a live database. It is overridden
  wholesale; never call `BatchOperationsImpl.flush()`.
- `op.get_bind()` returns `None` connectionless, but `op.get_bind().dialect.name` is a very common
  idiom, so it returns a mock engine.
- `walk_revisions()` yields **head→base**. Use `_upgrade_revs("heads", "base")`.

## The correctness hole, and how we treat it

`op.execute("ALTER TABLE ...")` is opaque to the schema model. Raw SQL is recorded and flagged
loudly — in stderr, in the report, and in the structured output — and **never** silently folded in
or guessed at. Any change here must keep it loud. A quietly-wrong schema is the one failure mode
that would make this tool worse than useless.

Revision refs resolve by **ancestry**, never by slicing the linearized revision list: sibling
branches are interleaved arbitrarily-but-validly there, so a slice sweeps in unrelated branches.
