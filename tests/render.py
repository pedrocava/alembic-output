import re

import pytest

from alembic_output.render import mermaid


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
    # mermaid's erDiagram grammar rejects spaces and commas in an attribute type, and one bad
    # type doesn't degrade the diagram — it breaks the whole thing.
    assert mermaid._type(raw) == expected


def test_er_diagram_has_no_illegal_attribute_chars(head):
    body = mermaid.er(head)
    for line in body.splitlines():
        line = line.strip()
        # attribute lines look like: TYPE name [PK,FK] "note"
        if not line or line.startswith(("erDiagram", "}")) or "{" in line or "--" in line:
            continue
        attr_type = line.split()[0]
        assert re.fullmatch(r"[A-Za-z][A-Za-z0-9_()\[\]-]*", attr_type), line


def test_er_diagram_draws_edges_from_foreign_keys(head):
    body = mermaid.er(head)
    assert 'orgs ||--o{ users : "references"' in body  # nullable FK -> optional
    assert 'users ||--|{ audit_log : "fk_audit_user"' in body  # not-null FK -> mandatory


def test_er_diagram_marks_keys(head):
    body = mermaid.er(head)
    assert "VARCHAR(36) id PK" in body
    assert "INTEGER org_id FK" in body
    assert "VARCHAR(255) email UK" in body
