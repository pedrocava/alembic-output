from typer import testing

from alembic_output import cli

from . import conftest

runner = testing.CliRunner()


def invoke(*args):
    return runner.invoke(cli.app, ["--config", str(conftest.PROJ / "alembic.ini"), *args])


def run(*args):
    result = invoke(*args)
    assert result.exit_code == 0, result.output
    return result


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
    result = invoke("diff", "0004..0002", "--each")
    assert result.exit_code == 1
    assert "not a descendant" in result.output


def test_diff_across_sibling_branches_is_allowed():
    # 0003b isn't a descendant of 0003a, but "what would 0003b do on top of 0003a" is exactly
    # what the merge revision resolves, so it's a legitimate question to ask.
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
    result = invoke("state", "--at", "nope")
    assert result.exit_code == 1
    assert "unknown revision" in result.output


def test_unknown_format_is_rejected_not_silently_yaml():
    # The whole point of this tool is never being quietly wrong. A typo'd --format used to fall
    # through to YAML and hand you a different format than you asked for.
    result = invoke("state", "-f", "garbage")
    assert result.exit_code == 1
    assert "unknown format" in result.output


def test_format_allowed_set_is_per_verb():
    assert invoke("diff", "-f", "mermaid").exit_code == 1  # diff has no mermaid rendering
    assert invoke("er", "-f", "json").exit_code == 1  # er is a diagram, not a data dump


def test_out_creates_missing_parent_directories(tmp_path):
    dest = tmp_path / "deep" / "ly" / "nested" / "schema.md"
    run("er", "--out", str(dest))
    assert dest.read_text().startswith("# Schema")
