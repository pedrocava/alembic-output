"""The probe's four traps: project imports, batch, dialect branching, raw SQL.

Each of these fails silently rather than loudly if the probe regresses, which is why they
get a test apiece.
"""


def _ops(probed, rev):
    return next(r["ops"] for r in probed["revisions"] if r["rev"] == rev)


def test_project_local_imports_resolve(head):
    # 0001 does `from app import GUID, STATUSES`, which only works via prepend_sys_path.
    # If it silently failed we'd never get here, but pin the *result* too: GUID is a
    # TypeDecorator over String(36).
    assert head["tables"]["users"]["columns"]["id"]["type"] == "VARCHAR(36)"
    assert head["tables"]["users"]["columns"]["status"]["enum"]["values"] == [
        "active",
        "suspended",
        "banned",
    ]


def test_batch_alter_table_ops_are_captured(probed):
    # Upstream batch_alter_table() hardcodes BatchOperations and bypasses invoke(), so
    # without the override these three ops vanish entirely and the test schema looks
    # unchanged — the worst kind of failure, because nothing errors.
    kinds = [o["kind"] for o in _ops(probed, "0003a")]
    assert kinds == ["alter_column", "add_column", "drop_column"]


def test_batch_ops_land_on_the_enclosing_table(probed):
    for op in _ops(probed, "0003a"):
        assert op["table"] == "users"


def test_get_bind_dialect_branch_is_taken(probed):
    # `if op.get_bind().dialect.name == "postgresql"` — get_bind() is None without a
    # connection, so this would AttributeError without the mock engine.
    added = [o for o in _ops(probed, "0003b") if o["kind"] == "add_column"]
    assert [o["column"]["name"] for o in added] == ["payload"]


def test_raw_sql_is_flagged_not_swallowed(probed):
    raw = [w for w in probed["warnings"] if w["kind"] == "raw-sql"]
    assert len(raw) == 1
    assert raw[0]["rev"] == "0003b"
    assert "legacy_flag" in raw[0]["message"]


def test_raw_sql_column_is_absent_from_the_model(head):
    # The honest outcome: we do NOT invent the column that op.execute() added. The user
    # learns about it from the warning, not from a hallucinated schema.
    assert "legacy_flag" not in head["tables"]["audit_log"]["columns"]


def test_merge_revision_has_two_parents(probed):
    merge = next(r for r in probed["revisions"] if r["rev"] == "0004")
    assert sorted(merge["down"]) == ["0003a", "0003b"]
    assert probed["heads"] == ["0004"]


def test_revisions_arrive_in_upgrade_order(probed):
    # walk_revisions() yields head->base; if we regress to it, 0004 would come first.
    order = [r["rev"] for r in probed["revisions"]]
    assert order[0] == "0001"
    assert order[-1] == "0004"
    assert order.index("0002") < order.index("0003a")
