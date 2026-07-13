"""audit log, with a dialect branch and some raw SQL (branch B)

Revision ID: 0003b
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003b"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
    )
    op.create_foreign_key(
        "fk_audit_user", "audit_log", "users", ["user_id"], ["id"], ondelete="SET NULL"
    )

    # get_bind() is None without a connection; `.dialect.name` here is the idiom that
    # would blow up. The probe hands back a mock connection so this branch resolves.
    if op.get_bind().dialect.name == "postgresql":
        op.add_column("audit_log", sa.Column("payload", sa.JSON(), nullable=True))

    # Opaque to the schema model — must be flagged, never silently folded in.
    op.execute("ALTER TABLE audit_log ADD COLUMN legacy_flag boolean DEFAULT false")

    op.bulk_insert(
        sa.table("audit_log", sa.column("action")),
        [{"action": "seed"}],
    )


def downgrade():
    op.drop_table("audit_log")
