"""Everything that touches the world outside this process: their files, their interpreter."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import typing

from . import errors

PROBE = pathlib.Path(__file__).parent / "probe.py"


def find_ini(explicit: pathlib.Path | None) -> pathlib.Path:
    if explicit:
        if not explicit.is_file():
            raise errors.Error(f"no alembic.ini at {explicit}")
        return explicit
    for d in [pathlib.Path.cwd(), *pathlib.Path.cwd().parents]:
        candidate = d / "alembic.ini"
        if candidate.is_file():
            return candidate
    raise errors.Error("no alembic.ini found here or in any parent directory (pass --config)")


def find_python(explicit: pathlib.Path | None, root: pathlib.Path) -> str:
    """The interpreter that can import the target project's code.

    We run in an isolated env (uvx), so the migrations' own imports — `from myapp.models import
    GUID` — only resolve under the project's interpreter, not ours.
    """
    if explicit:
        return str(explicit)
    for d in [root, *root.parents]:
        venv = d / ".venv" / "bin" / "python"
        if venv.is_file():
            return str(venv)
    return sys.executable


def probe(
    config: pathlib.Path | None,
    python: pathlib.Path | None,
    dialect: str | None,
    bind_dialect: str,
) -> dict[str, typing.Any]:
    """Replay the migrations under their interpreter, and read back the JSON."""
    ini = find_ini(config)
    interpreter = find_python(python, ini.parent)
    cmd = [interpreter, str(PROBE), "--config", str(ini), "--bind-dialect", bind_dialect]
    if dialect:
        cmd += ["--render-dialect", dialect]

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        if (
            "No module named 'alembic'" in proc.stderr
            or "No module named 'sqlalchemy'" in proc.stderr
        ):
            # We run in an isolated env; the probe runs in theirs. If theirs can't import
            # alembic, it isn't the project's interpreter — say so, rather than making them read
            # a traceback to find out.
            raise errors.Error(
                f"{interpreter} can't import alembic, so it isn't this project's interpreter.\n"
                "  Point at the right one with --python /path/to/.venv/bin/python,\n"
                "  or run from a directory whose .venv has alembic installed."
            )
        raise errors.Error(
            f"could not replay migrations under {interpreter}.\n"
            "  If that's the wrong interpreter for this project, pass --python."
        )
    try:
        data: dict[str, typing.Any] = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        sys.stderr.write(proc.stderr)
        raise errors.Error(f"probe returned no usable JSON (ran under {interpreter})") from exc
    return data
