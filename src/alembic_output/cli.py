"""alembic-output — the end-state schema of your migrations, without a database."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from . import render, schema

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="See the end-state schema of your Alembic migrations. No database required.",
)

PROBE = Path(__file__).parent / "probe.py"


def _die(msg: str) -> None:
    typer.secho(f"alembic-output: {msg}", fg="red", err=True)
    raise typer.Exit(1)


def _find_ini(explicit: Path | None) -> Path:
    if explicit:
        if not explicit.is_file():
            _die(f"no alembic.ini at {explicit}")
        return explicit
    for d in [Path.cwd(), *Path.cwd().parents]:
        candidate = d / "alembic.ini"
        if candidate.is_file():
            return candidate
    _die("no alembic.ini found here or in any parent directory (pass --config)")
    raise AssertionError  # unreachable; keeps mypy happy


def _find_python(explicit: Path | None, project_root: Path) -> str:
    """The interpreter that can import the target project's code.

    We run in an isolated env (uvx), so the migrations' own imports — `from myapp.models
    import GUID` — only resolve under the project's interpreter, not ours.
    """
    if explicit:
        return str(explicit)
    for d in [project_root, *project_root.parents]:
        venv = d / ".venv" / "bin" / "python"
        if venv.is_file():
            return str(venv)
    return sys.executable


def _probe(ctx: typer.Context) -> dict[str, Any]:
    o = ctx.obj
    ini = _find_ini(o["config"])
    python = _find_python(o["python"], ini.parent)
    cmd = [python, str(PROBE), "--config", str(ini), "--bind-dialect", o["bind_dialect"]]
    if o["dialect"]:
        cmd += ["--render-dialect", o["dialect"]]

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        if (
            "No module named 'alembic'" in proc.stderr
            or "No module named 'sqlalchemy'" in proc.stderr
        ):
            # We run in an isolated env; the probe runs in theirs. If theirs can't import
            # alembic, it isn't the project's interpreter — say so, rather than making them
            # read a traceback to find out.
            _die(
                f"{python} can't import alembic, so it isn't this project's interpreter.\n"
                "  Point at the right one with --python /path/to/.venv/bin/python,\n"
                "  or run from a directory whose .venv has alembic installed."
            )
        _die(
            f"could not replay migrations under {python}.\n"
            "  If that's the wrong interpreter for this project, pass --python."
        )
    try:
        data: dict[str, Any] = json.loads(proc.stdout)
    except json.JSONDecodeError:
        sys.stderr.write(proc.stderr)
        _die(f"probe returned no usable JSON (ran under {python})")
    return data


def _warnings(data: dict[str, Any], revs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Only the warnings from revisions actually in scope, echoed to stderr.

    A warning that fires for a revision the user didn't ask about is how people learn to
    ignore warnings.
    """
    in_scope = {r["rev"] for r in revs}
    hits = [w for w in data["warnings"] if w["rev"] in in_scope]
    for w in hits:
        typer.secho(f"warning: [{w['rev']}] {w['message']}", fg="yellow", err=True)
    return hits


def _revisions(data: dict[str, Any], head: str | None) -> list[dict[str, Any]]:
    """The linearized revision list, restricted to one head's ancestry if asked."""
    revs: list[dict[str, Any]] = data["revisions"]
    heads: list[str] = data["heads"]
    if head is None:
        if len(heads) > 1:
            _die(
                "this project has multiple heads, so there is no single end state:\n"
                + "".join(f"  - {h}\n" for h in heads)
                + "  Pick one with --head."
            )
        return revs
    return _ancestry(revs, head)


def _ancestry(revs: list[dict[str, Any]], ref: str) -> list[dict[str, Any]]:
    """A revision reference -> every revision it depends on, in apply order.

    Ancestry, not a slice of the linearized list: sibling branches are interleaved
    arbitrarily-but-validly in that list, so slicing `0002..0003a` would sweep up an
    unrelated `0003b` that isn't on the path at all.
    """
    if ref in ("base", ""):
        return []
    if ref in ("head", "heads"):
        return revs

    matches = [r["rev"] for r in revs if r["rev"] == ref] or [
        r["rev"] for r in revs if r["rev"].startswith(ref)
    ]
    if not matches:
        _die(f"unknown revision {ref!r}")
    if len(matches) > 1:
        _die(f"ambiguous revision {ref!r} matches {', '.join(matches)}")

    by_id = {r["rev"]: r for r in revs}
    keep: set[str] = set()
    stack = [matches[0]]
    while stack:
        r = stack.pop()
        if r in keep or r not in by_id:
            continue
        keep.add(r)
        stack.extend(by_id[r]["down"])
    return [r for r in revs if r["rev"] in keep]  # keeps topological order


def _fold(revs: list[dict[str, Any]]) -> dict[str, Any]:
    return schema.fold([op for r in revs for op in r["ops"]])


def _emit(text: str, out: Path | None) -> None:
    if out:
        out.write_text(text)
        typer.secho(f"wrote {out}", fg="green", err=True)
    else:
        sys.stdout.write(text)


@app.callback()
def main(
    ctx: typer.Context,
    config: Annotated[
        Path | None, typer.Option("--config", "-c", help="Path to alembic.ini")
    ] = None,
    python: Annotated[
        Path | None, typer.Option("--python", help="Interpreter that can import the project")
    ] = None,
    dialect: Annotated[
        str | None,
        typer.Option(help="Render types for this dialect (default: generic SQL types)"),
    ] = None,
    bind_dialect: Annotated[
        str,
        typer.Option(help="What op.get_bind().dialect.name reports to the migrations"),
    ] = "postgresql",
) -> None:
    # --dialect moves both: if you're rendering Postgres types, the migrations should take
    # their Postgres branches too.
    ctx.obj = {
        "config": config,
        "python": python,
        "dialect": dialect,
        "bind_dialect": dialect or bind_dialect,
    }


@app.command()
def state(
    ctx: typer.Context,
    at: Annotated[str, typer.Option("--at", help="Revision to stop at")] = "head",
    head: Annotated[str | None, typer.Option(help="Which head, if the project has several")] = None,
    fmt: Annotated[str, typer.Option("--format", "-f", help="json|yaml|md|mermaid")] = "yaml",
    out: Annotated[Path | None, typer.Option("--out", "-o")] = None,
) -> None:
    """The accumulated schema, as of a revision."""
    data = _probe(ctx)
    revs = _ancestry(_revisions(data, head), at)
    warnings = _warnings(data, revs)
    snap = _fold(revs)
    if fmt == "mermaid":
        _emit(render.er_diagram(snap) + "\n", out)
    elif fmt == "md":
        _emit(render.snapshot_md(snap, warnings), out)
    else:
        _emit(render.structured({**snap, "unmodeled": warnings}, fmt), out)


@app.command()
def diff(
    ctx: typer.Context,
    revs_arg: Annotated[str, typer.Argument(metavar="A..B", help="e.g. base..head")] = "base..head",
    each: Annotated[
        bool, typer.Option("--each", help="One section per revision, accumulating")
    ] = False,
    head: Annotated[str | None, typer.Option(help="Which head, if the project has several")] = None,
    fmt: Annotated[str, typer.Option("--format", "-f", help="json|yaml|md")] = "md",
    out: Annotated[Path | None, typer.Option("--out", "-o")] = None,
) -> None:
    """What changed between two revisions."""
    data = _probe(ctx)
    revs = _revisions(data, head)
    lo_ref, _, hi_ref = revs_arg.partition("..")
    hi_ref = hi_ref or lo_ref
    before, after = _ancestry(revs, lo_ref), _ancestry(revs, hi_ref)
    seen_before = {r["rev"] for r in before}
    _warnings(data, [r for r in after if r["rev"] not in seen_before])

    if each:
        path = [r for r in after if r["rev"] not in seen_before]
        if not path:
            _die(f"{hi_ref!r} is not a descendant of {lo_ref!r}; nothing accumulates between them")
        steps = []
        acc = list(before)
        for rev in path:
            steps.append((rev, schema.diff(_fold(acc), _fold(acc + [rev]))))
            acc.append(rev)
        if fmt == "md":
            _emit(render.accumulation_md(steps), out)
        else:
            _emit(render.structured([{"rev": r["rev"], "diff": d} for r, d in steps], fmt), out)
        return

    delta = schema.diff(_fold(before), _fold(after))
    if fmt == "md":
        _emit(render.delta_md(delta, f"{lo_ref or 'base'} → {hi_ref}"), out)
    else:
        _emit(render.structured(delta, fmt), out)


@app.command()
def history(
    ctx: typer.Context,
    fmt: Annotated[str, typer.Option("--format", "-f", help="json|yaml|md|mermaid")] = "md",
    out: Annotated[Path | None, typer.Option("--out", "-o")] = None,
) -> None:
    """The revision graph, branches and merges included."""
    data = _probe(ctx)
    revs, heads = data["revisions"], data["heads"]
    _warnings(data, revs)
    if fmt == "mermaid":
        _emit(render.history_graph(revs, heads) + "\n", out)
    elif fmt == "md":
        _emit(render.history_md(revs, heads), out)
    else:
        _emit(
            render.structured(
                {
                    "heads": heads,
                    "revisions": [{k: r[k] for k in ("rev", "down", "doc")} for r in revs],
                },
                fmt,
            ),
            out,
        )


@app.command()
def er(
    ctx: typer.Context,
    at: Annotated[str, typer.Option("--at", help="Revision to stop at")] = "head",
    head: Annotated[str | None, typer.Option(help="Which head, if the project has several")] = None,
    fmt: Annotated[str, typer.Option("--format", "-f", help="mermaid|md")] = "mermaid",
    out: Annotated[Path | None, typer.Option("--out", "-o")] = None,
) -> None:
    """A Mermaid ER diagram of the schema."""
    data = _probe(ctx)
    revs = _ancestry(_revisions(data, head), at)
    warnings = _warnings(data, revs)
    diagram = render.er_diagram(_fold(revs))
    if fmt == "md" or (out and out.suffix == ".md"):
        body = f"# Schema\n\n{render.fence(diagram)}"
        if warnings:
            body += "\n" + render.unmodeled_md(warnings) + "\n"
        _emit(body, out)
    else:
        _emit(diagram + "\n", out)


if __name__ == "__main__":
    app()
