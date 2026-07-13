import json
import subprocess
import sys
from pathlib import Path

import pytest

from alembic_output import schema

PROJ = Path(__file__).parent / "fixtures" / "proj"
PROBE = Path(__file__).parent.parent / "src" / "alembic_output" / "probe.py"


@pytest.fixture(scope="session")
def probed():
    """The probe, run for real as a subprocess against the fixture project."""
    proc = subprocess.run(
        [sys.executable, str(PROBE), "--config", str(PROJ / "alembic.ini")],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.fixture(scope="session")
def head(probed):
    return schema.fold([op for r in probed["revisions"] for op in r["ops"]])
