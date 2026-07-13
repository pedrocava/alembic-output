"""create users

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from app import GUID, STATUSES  # project-local import; only resolves via prepend_sys_path

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", GUID(), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("name", sa.String(100), nullable=True, comment="display name"),
        sa.Column("status", sa.Enum(*STATUSES, name="user_status"), nullable=False),
        sa.Column("balance", sa.Numeric(10, 2), server_default="0.00"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()")),
        sa.CheckConstraint("balance >= 0", name="ck_users_balance_nonneg"),
        comment="application users",
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)


def downgrade():
    op.drop_table("users")
