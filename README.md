# alembic-output

See the **end-state schema** of your Alembic migrations — without a database.

Alembic tells you how a schema *changes*, one revision at a time, but never what the schema *is*.
To see the end state today you have to run every migration against a live database and reflect it.
That's structural, [per Alembic's author](https://github.com/sqlalchemy/alembic/discussions/927):

> alembic does not have the architectural capability to squash migrations into a virtual schema …
> it simply runs the `op.XYZ()` commands you give it straight into a database and it doesn't really
> have internal knowledge of how these things build up a schema.

`alembic-output` builds that knowledge. It replays your migrations through a recording proxy —
no database, no engine, no `env.py` — folds the operations into an in-memory schema model, and
exports it.

## Usage

From inside your Alembic project, with nothing installed:

```bash
uvx alembic-output state --at head -f yaml     # the schema, as of any revision
uvx alembic-output diff base..head --each      # what each migration added, accumulating
uvx alembic-output history -f mermaid          # the revision DAG, branches and merges
uvx alembic-output er --out schema.md          # Mermaid ER diagram
```

Every verb takes `--format json|yaml|md|mermaid` and `--out FILE`.

```mermaid
erDiagram
    users {
        VARCHAR(36) id PK "not null"
        VARCHAR(255) email UK "not null"
        TEXT full_name "display name"
        INTEGER org_id FK "nullable"
    }
    orgs {
        INTEGER id PK "not null"
        VARCHAR(50) slug UK "not null"
    }
    orgs ||--o{ users : "references"
```

## How it works

Your migrations import your app's code (`from myapp.models import GUID`), so they can only run
under *your* interpreter — not the isolated one `uvx` gives us. So the part that touches your
project is a small probe with no dependencies beyond `alembic` and `sqlalchemy`, which we exec
under your project's Python (auto-detected `.venv/`, override with `--python`). It replays the
migrations, records the operations, and hands back JSON. Rendering happens back in our own env.

Two consequences worth knowing: our dependencies can never conflict with yours, and Poetry, PDM,
pip and conda projects all work — we only need a path to a Python that can import your code.

## Limits

**Raw SQL is opaque to us.** `op.execute("ALTER TABLE ...")` changes the database in ways this tool
cannot see. We record every such statement and flag it loudly — in stderr, in the Markdown report,
and in the machine-readable output — but the schema we show you is incomplete wherever they appear.
We will never quietly pretend otherwise. Same for data-dependent `SELECT`s inside data migrations.

`--dialect` has teeth: it sets both how column types render *and* what `op.get_bind().dialect.name`
reports to your migrations, so it decides which branch a dialect-checking migration takes. The
default reports `postgresql` and renders generic SQL types.

## Development

```bash
uv sync
uv run pytest
uv run ruff check . && uv run mypy src/
```

Pure Python, no npm, no Node. To check a Mermaid diagram renders, paste it into
[mermaid.live](https://mermaid.live).

## Releasing

No tags. Bump `version` in `pyproject.toml`, merge to `main`, and CI publishes to PyPI via trusted
publishing (no API tokens). If the version is unchanged, it just doesn't publish — so ordinary
commits to `main` are safe.

The very first release is the exception: `0.1.0` was introduced in the initial commit, so it never
*changes* and can't be detected. Publish it once by hand from the Actions tab (`Run workflow`).

One-time setup: add a [pending publisher](https://docs.pypi.org/trusted-publishers/) on PyPI for
this repo, workflow `ci.yml`, environment `pypi`.

## License

MIT
