"""create orgs, link users to them

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "orgs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(50), nullable=False),
        sa.UniqueConstraint("slug", name="uq_orgs_slug"),
    )
    # inline FK on the column — the common shape, and the one that feeds the ER edges
    op.add_column(
        "users",
        sa.Column("org_id", sa.Integer(), sa.ForeignKey("orgs.id", ondelete="CASCADE")),
    )


def downgrade():
    op.drop_column("users", "org_id")
    op.drop_table("orgs")
