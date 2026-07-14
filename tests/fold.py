"""fold() is the only nontrivial logic in the project. Pure dicts in, pure dicts out."""

from alembic_output import schema


def col(name, type_="INTEGER", **kw):
    return {
        "name": name,
        "type": type_,
        "nullable": kw.get("nullable", True),
        "primary_key": kw.get("primary_key", False),
        "server_default": kw.get("server_default"),
        "comment": kw.get("comment"),
        **({"foreign_keys": kw["foreign_keys"]} if "foreign_keys" in kw else {}),
    }


def create(table, *cols, constraints=()):
    return {
        "kind": "create_table",
        "table": table,
        "schema": None,
        "comment": None,
        "columns": list(cols),
        "constraints": list(constraints),
    }


def test_create_and_drop_table():
    snap = schema.fold(
        [
            create("t", col("id", primary_key=True)),
            {"kind": "drop_table", "table": "t", "schema": None},
        ]
    )
    assert snap["tables"] == {}


def test_primary_key_from_column_flag():
    snap = schema.fold([create("t", col("id", primary_key=True), col("x"))])
    assert snap["tables"]["t"]["primary_key"] == ["id"]


def test_inline_foreign_key_is_lifted_to_the_table():
    ops = [
        create(
            "t",
            col(
                "oid", foreign_keys=[{"target": "orgs.id", "ondelete": "CASCADE", "onupdate": None}]
            ),
        )
    ]
    fks = schema.fold(ops)["tables"]["t"]["foreign_keys"]
    assert fks == [
        {
            "name": None,
            "columns": ["oid"],
            "referent_table": "orgs",
            "referent_columns": ["id"],
            "ondelete": "CASCADE",
            "onupdate": None,
        }
    ]
    # and it must not linger on the column, or it'd be reported twice
    assert "foreign_keys" not in schema.fold(ops)["tables"]["t"]["columns"]["oid"]


def test_alter_column_applies_only_the_fields_that_changed():
    ops = [
        create("t", col("x", "VARCHAR(10)", nullable=True, comment="hi")),
        {
            "kind": "alter_column",
            "table": "t",
            "schema": None,
            "column": "x",
            "changes": {"nullable": False},
        },
    ]
    c = schema.fold(ops)["tables"]["t"]["columns"]["x"]
    assert c["nullable"] is False
    assert c["type"] == "VARCHAR(10)"  # untouched
    assert c["comment"] == "hi"  # untouched


def test_alter_column_can_clear_a_default():
    # server_default uses False as its "not modified" sentinel upstream precisely because
    # None is meaningful: it means drop the default.
    ops = [
        create("t", col("x", server_default="0")),
        {
            "kind": "alter_column",
            "table": "t",
            "schema": None,
            "column": "x",
            "changes": {"server_default": None},
        },
    ]
    assert schema.fold(ops)["tables"]["t"]["columns"]["x"]["server_default"] is None


def test_rename_column_keeps_position_and_rewrites_references():
    ops = [
        create("t", col("a"), col("b"), col("c")),
        {
            "kind": "create_index",
            "table": "t",
            "schema": None,
            "name": "ix",
            "columns": ["b"],
            "unique": False,
        },
        {
            "kind": "alter_column",
            "table": "t",
            "schema": None,
            "column": "b",
            "changes": {"name": "bee"},
        },
    ]
    t = schema.fold(ops)["tables"]["t"]
    assert list(t["columns"]) == ["a", "bee", "c"]  # order preserved
    assert t["columns"]["bee"]["name"] == "bee"
    assert t["indexes"]["ix"]["columns"] == ["bee"]  # index follows the rename


def test_dropping_a_column_takes_its_index_and_constraints_with_it():
    ops = [
        create("t", col("id", primary_key=True), col("email")),
        {
            "kind": "create_index",
            "table": "t",
            "schema": None,
            "name": "ix",
            "columns": ["email"],
            "unique": True,
        },
        {"kind": "create_unique", "table": "t", "schema": None, "name": "uq", "columns": ["email"]},
        {
            "kind": "create_check",
            "table": "t",
            "schema": None,
            "name": "ck",
            "condition": "email <> ''",
        },
        {
            "kind": "create_check",
            "table": "t",
            "schema": None,
            "name": "ck_id",
            "condition": "id > 0",
        },
        {"kind": "drop_column", "table": "t", "schema": None, "column": "email"},
    ]
    t = schema.fold(ops)["tables"]["t"]
    assert t["indexes"] == {}
    assert t["unique"] == {}
    assert set(t["checks"]) == {"ck_id"}  # the check *on* email went; the one on id stayed


def test_check_pruning_matches_whole_words_only():
    ops = [
        create("t", col("balance"), col("balance_owed")),
        {
            "kind": "create_check",
            "table": "t",
            "schema": None,
            "name": "ck",
            "condition": "balance_owed >= 0",
        },
        {"kind": "drop_column", "table": "t", "schema": None, "column": "balance"},
    ]
    # dropping `balance` must not take a check that only mentions `balance_owed`
    assert set(schema.fold(ops)["tables"]["t"]["checks"]) == {"ck"}


def test_rename_table_moves_the_table():
    ops = [
        create("old", col("id")),
        {"kind": "rename_table", "table": "old", "new_name": "new", "schema": None},
    ]
    tables = schema.fold(ops)["tables"]
    assert set(tables) == {"new"}
    assert tables["new"]["name"] == "new"


def test_op_on_an_unseen_table_is_inferred_not_a_crash():
    # A table created by raw SQL is invisible to us. A later add_column on it must not
    # blow up — it stubs the table and marks it, so the report can say the model is
    # incomplete there.
    ops = [{"kind": "add_column", "table": "ghost", "schema": None, "column": col("x")}]
    t = schema.fold(ops)["tables"]["ghost"]
    assert t["inferred"] is True
    assert list(t["columns"]) == ["x"]


def test_raw_sql_and_bulk_insert_have_no_schema_effect():
    ops = [
        create("t", col("id")),
        {"kind": "raw_sql", "sql": "ALTER TABLE t ADD COLUMN sneaky int"},
        {"kind": "bulk_insert", "table": "t", "rows": 3},
    ]
    assert list(schema.fold(ops)["tables"]["t"]["columns"]) == ["id"]


def test_schema_qualified_tables_do_not_collide():
    ops = [create("t", col("a")), {**create("t", col("b")), "schema": "other"}]
    tables = schema.fold(ops)["tables"]
    assert set(tables) == {"t", "other.t"}


# ---------------------------------------------------------------- diff


def test_diff_reports_added_removed_and_changed():
    a = schema.fold([create("keep", col("x")), create("gone", col("y"))])
    b = schema.fold(
        [
            create("keep", col("x", nullable=False)),
            create("fresh", col("z")),
        ]
    )
    d = schema.diff(a, b)
    assert set(d["tables_added"]) == {"fresh"}
    assert d["tables_removed"] == ["gone"]
    assert d["tables_changed"]["keep"]["columns"]["changed"]["x"]["to"]["nullable"] is False


def test_diff_of_identical_snapshots_is_empty():
    a = schema.fold([create("t", col("x"))])
    d = schema.diff(a, schema.fold([create("t", col("x"))]))
    assert not (d["tables_added"] or d["tables_removed"] or d["tables_changed"])


def test_end_state_matches_the_fixture_chain(head):
    users = head["tables"]["users"]
    assert list(users["columns"]) == [
        "id",
        "email",
        "full_name",  # renamed from `name` in batch
        "status",
        "created_at",
        "org_id",
        "locale",  # added in batch
    ]
    assert "balance" not in users["columns"]  # dropped in batch
    assert users["columns"]["full_name"]["type"] == "TEXT"  # retyped in batch
    assert users["columns"]["full_name"]["nullable"] is False
    assert users["comment"] == "application users"
    assert head["tables"]["orgs"]["comment"] == "tenant organisations"
    # the check on the dropped `balance` column went with it
    assert set(users["checks"]) == {"ck_users_email_nonempty"}
    assert users["indexes"] == {}  # ix_users_email was dropped at the merge
    assert set(users["unique"]) == {"uq_users_email"}
