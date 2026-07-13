"""merge the branches, tighten constraints

Revision ID: 0004
Revises: 0003a, 0003b
"""

from alembic import op

revision = "0004"
down_revision = ("0003a", "0003b")  # merge point: down_revision is a tuple
branch_labels = None
depends_on = None


def upgrade():
    op.create_check_constraint("ck_users_email_nonempty", "users", "email <> ''")
    op.create_index("ix_audit_user", "audit_log", ["user_id"])
    op.drop_index("ix_users_email", table_name="users")
    op.create_unique_constraint("uq_users_email", "users", ["email"])
    op.create_table_comment("orgs", "tenant organisations")


def downgrade():
    pass
