"""alembic-output — the end-state schema of your migrations, without a database."""

from __future__ import annotations

import pathlib
import sys
import typing

import typer

from . import errors, project, revisions, schema
from .render import markdown, mermaid, structured

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="See the end-state schema of your Alembic migrations. No database required.",
)

Out = typing.Annotated[pathlib.Path | None, typer.Option("--out", "-o")]
At = typing.Annotated[str, typer.Option("--at", help="Revision to stop at")]
Head = typing.Annotated[str | None, typer.Option(help="Which head, if the project has several")]


def _die(msg: str) -> typing.NoReturn:
    typer.secho(f"alembic-output: {msg}", fg="red", err=True)
    raise typer.Exit(1)


def _probe(ctx: typer.Context) -> dict[str, typing.Any]:
    try:
        return project.probe(**ctx.obj)
    except errors.Error as exc:
        _die(str(exc))


def _scope(data: dict[str, typing.Any], head: str | None, at: str) -> list[dict[str, typing.Any]]:
    try:
        return revisions.ancestry(revisions.for_head(data, head), at)
    except errors.Error as exc:
        _die(str(exc))


def _warn(
    data: dict[str, typing.Any], revs: list[dict[str, typing.Any]]
) -> list[dict[str, typing.Any]]:
    hits = revisions.warnings(data, revs)
    for w in hits:
        typer.secho(f"warning: [{w['rev']}] {w['message']}", fg="yellow", err=True)
    return hits


def _format(fmt: str, allowed: tuple[str, ...]) -> str:
    if fmt not in allowed:
        _die(f"unknown format {fmt!r}; expected one of {', '.join(allowed)}")
    return fmt


def _emit(text: str, out: pathlib.Path | None) -> None:
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        typer.secho(f"wrote {out}", fg="green", err=True)
    else:
        sys.stdout.write(text)


@app.callback()
def main(
    ctx: typer.Context,
    config: typing.Annotated[
        pathlib.Path | None, typer.Option("--config", "-c", help="Path to alembic.ini")
    ] = None,
    python: typing.Annotated[
        pathlib.Path | None,
        typer.Option("--python", help="Interpreter that can import the project"),
    ] = None,
    dialect: typing.Annotated[
        str | None,
        typer.Option(help="Render types for this dialect (default: generic SQL types)"),
    ] = None,
    bind_dialect: typing.Annotated[
        str,
        typer.Option(help="What op.get_bind().dialect.name reports to the migrations"),
    ] = "postgresql",
) -> None:
    # --dialect moves both: if you're rendering Postgres types, the migrations should take their
    # Postgres branches too.
    ctx.obj = {
        "config": config,
        "python": python,
        "dialect": dialect,
        "bind_dialect": dialect or bind_dialect,
    }


@app.command()
def state(
    ctx: typer.Context,
    at: At = "head",
    head: Head = None,
    fmt: typing.Annotated[
        str, typer.Option("--format", "-f", help="json|yaml|md|mermaid")
    ] = "yaml",
    out: Out = None,
) -> None:
    """The accumulated schema, as of a revision."""
    _format(fmt, ("json", "yaml", "md", "mermaid"))
    data = _probe(ctx)
    revs = _scope(data, head, at)
    warnings = _warn(data, revs)
    snap = revisions.snapshot(revs)
    if fmt == "mermaid":
        _emit(mermaid.er(snap) + "\n", out)
    elif fmt == "md":
        _emit(markdown.snapshot(snap, warnings), out)
    else:
        _emit(structured.dump({**snap, "unmodeled": warnings}, fmt), out)


@app.command()
def diff(
    ctx: typer.Context,
    revs_arg: typing.Annotated[
        str, typer.Argument(metavar="A..B", help="e.g. base..head")
    ] = "base..head",
    each: typing.Annotated[
        bool, typer.Option("--each", help="One section per revision, accumulating")
    ] = False,
    head: Head = None,
    fmt: typing.Annotated[str, typer.Option("--format", "-f", help="json|yaml|md")] = "md",
    out: Out = None,
) -> None:
    """What changed between two revisions."""
    _format(fmt, ("json", "yaml", "md"))
    data = _probe(ctx)
    lo_ref, _, hi_ref = revs_arg.partition("..")
    hi_ref = hi_ref or lo_ref
    before, after = _scope(data, head, lo_ref), _scope(data, head, hi_ref)
    seen = {r["rev"] for r in before}
    path = [r for r in after if r["rev"] not in seen]
    _warn(data, path)

    if each:
        if not path:
            _die(f"{hi_ref!r} is not a descendant of {lo_ref!r}; nothing accumulates between them")
        steps = []
        acc = list(before)
        for rev in path:
            steps.append(
                (rev, schema.diff(revisions.snapshot(acc), revisions.snapshot([*acc, rev])))
            )
            acc.append(rev)
        if fmt == "md":
            _emit(markdown.accumulation(steps), out)
        else:
            _emit(structured.dump([{"rev": r["rev"], "diff": d} for r, d in steps], fmt), out)
        return

    delta = schema.diff(revisions.snapshot(before), revisions.snapshot(after))
    if fmt == "md":
        _emit(markdown.delta(delta, f"{lo_ref or 'base'} → {hi_ref}"), out)
    else:
        _emit(structured.dump(delta, fmt), out)


@app.command()
def history(
    ctx: typer.Context,
    fmt: typing.Annotated[str, typer.Option("--format", "-f", help="json|yaml|md|mermaid")] = "md",
    out: Out = None,
) -> None:
    """The revision graph, branches and merges included."""
    _format(fmt, ("json", "yaml", "md", "mermaid"))
    data = _probe(ctx)
    revs, heads = data["revisions"], data["heads"]
    _warn(data, revs)
    if fmt == "mermaid":
        _emit(mermaid.history(revs, heads) + "\n", out)
    elif fmt == "md":
        _emit(markdown.history(revs, heads), out)
    else:
        _emit(
            structured.dump(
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
    at: At = "head",
    head: Head = None,
    fmt: typing.Annotated[str, typer.Option("--format", "-f", help="mermaid|md")] = "mermaid",
    out: Out = None,
) -> None:
    """A Mermaid ER diagram of the schema."""
    _format(fmt, ("mermaid", "md"))
    data = _probe(ctx)
    revs = _scope(data, head, at)
    warnings = _warn(data, revs)
    diagram = mermaid.er(revisions.snapshot(revs))
    if fmt == "md" or (out and out.suffix == ".md"):
        _emit(markdown.er(diagram, warnings), out)
    else:
        _emit(diagram + "\n", out)


if __name__ == "__main__":
    app()
