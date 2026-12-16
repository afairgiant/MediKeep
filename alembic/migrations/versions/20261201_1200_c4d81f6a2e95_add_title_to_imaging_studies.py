"""add a user-editable title to imaging studies

Revision ID: c4d81f6a2e95
Revises: 7daea8664b24
Create Date: 2026-12-01 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "c4d81f6a2e95"
down_revision = "7daea8664b24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("imaging_studies") as batch_op:
        batch_op.add_column(sa.Column("title", sa.String(length=255), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("imaging_studies") as batch_op:
        batch_op.drop_column("title")
