"""rename+retype user name, via batch (branch A)

Revision ID: 0003a
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003a"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    # batch_alter_table bypasses Operations.invoke() upstream and its flush() reflects
    # from a live DB — if the probe didn't override it, every op in here would vanish.
    with op.batch_alter_table("users") as batch:
        batch.alter_column(
            "name",
            new_column_name="full_name",
            type_=sa.Text(),
            nullable=False,
            existing_type=sa.String(100),
        )
        batch.add_column(sa.Column("locale", sa.String(8), server_default="en"))
        batch.drop_column("balance")


def downgrade():
    pass
