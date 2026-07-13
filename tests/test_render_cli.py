import re

import pytest
from typer.testing import CliRunner

from alembic_output import render
from alembic_output.cli import app

from .conftest import PROJ

runner = CliRunner()


def run(*args):
    result = runner.invoke(app, ["--config", str(PROJ / "alembic.ini"), *args])
    assert result.exit_code == 0, result.output
    return result


# ---------------------------------------------------------------- mermaid


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("VARCHAR(255)", "VARCHAR(255)"),  # parens are legal
        ("NUMERIC(10, 2)", "NUMERIC(10_2)"),  # comma+space are not
        ("DOUBLE PRECISION", "DOUBLE_PRECISION"),
        ("TIMESTAMP WITHOUT TIME ZONE", "TIMESTAMP_WITHOUT_TIME_ZONE"),
        (None, "unknown"),
    ],
)
def test_er_types_are_sanitized_for_mermaid(raw, expected):
    # mermaid's erDiagram grammar rejects spaces and commas in an attribute type, and one
    # bad type doesn't degrade the diagram — it breaks the whole thing.
    assert render._er_type(raw) == expected


def test_er_diagram_has_no_illegal_attribute_chars(head):
    body = render.er_diagram(head)
    for line in body.splitlines():
        line = line.strip()
        # attribute lines look like: TYPE name [PK,FK] "note"
        if not line or line.startswith(("erDiagram", "}")) or "{" in line or "--" in line:
            continue
        attr_type = line.split()[0]
        assert re.fullmatch(r"[A-Za-z][A-Za-z0-9_()\[\]-]*", attr_type), line


def test_er_diagram_draws_edges_from_foreign_keys(head):
    body = render.er_diagram(head)
    assert 'orgs ||--o{ users : "references"' in body  # nullable FK -> optional
    assert 'users ||--|{ audit_log : "fk_audit_user"' in body  # not-null FK -> mandatory


def test_er_diagram_marks_keys(head):
    body = render.er_diagram(head)
    assert "VARCHAR(36) id PK" in body
    assert "INTEGER org_id FK" in body
    assert "VARCHAR(255) email UK" in body


# ---------------------------------------------------------------- cli


def test_state_yaml_carries_the_unmodeled_warning():
    out = run("state", "-f", "yaml").stdout
    assert "unmodeled:" in out
    assert "legacy_flag" in out  # the raw-SQL hole is in the machine-readable output too


def test_state_at_a_revision_excludes_the_sibling_branch():
    # 0003a and 0003b are siblings. Ancestry, not a slice of the linearized list.
    out = run("state", "--at", "0003a", "-f", "yaml").stdout
    assert "audit_log" not in out
    assert "orgs" in out


def test_diff_range_walks_ancestry_not_the_linear_order():
    out = run("diff", "0002..0003a", "--each").stdout
    assert "0003a" in out
    assert "0003b" not in out  # the sibling branch is not on this path


def test_diff_each_reads_a_rename_as_a_rename():
    out = run("diff", "0002..0003a", "--each").stdout
    assert "renamed to `full_name`" in out
    assert "− column `name`" not in out  # not a drop


def test_diff_each_surfaces_raw_sql_inline():
    out = run("diff", "base..head", "--each").stdout
    assert "raw SQL, not modeled" in out


def test_diff_rejects_a_backwards_range():
    result = runner.invoke(
        app, ["--config", str(PROJ / "alembic.ini"), "diff", "0004..0002", "--each"]
    )
    assert result.exit_code == 1
    assert "not a descendant" in result.output


def test_diff_across_sibling_branches_is_allowed():
    # 0003b isn't a descendant of 0003a, but "what would 0003b do on top of 0003a" is
    # exactly what the merge revision resolves, so it's a legitimate question to ask.
    out = run("diff", "0003a..0003b", "--each").stdout
    assert "audit_log" in out


def test_history_mermaid_shows_the_branch_and_merge():
    out = run("history", "-f", "mermaid").stdout
    assert "0002 --> 0003a" in out
    assert "0002 --> 0003b" in out
    assert "0003a --> 0004" in out
    assert "0003b --> 0004" in out


def test_er_to_markdown_fences_the_diagram_and_warns(tmp_path):
    dest = tmp_path / "schema.md"
    run("er", "--out", str(dest))
    body = dest.read_text()
    assert body.startswith("# Schema")
    assert "```mermaid\nerDiagram" in body
    assert "Unmodeled operations" in body


def test_unknown_revision_fails_loudly():
    result = runner.invoke(app, ["--config", str(PROJ / "alembic.ini"), "state", "--at", "nope"])
    assert result.exit_code == 1
    assert "unknown revision" in result.output
