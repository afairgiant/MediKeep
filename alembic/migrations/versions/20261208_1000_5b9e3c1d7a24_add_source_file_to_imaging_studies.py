"""record the attachment an imaging study was imported from

Revision ID: 5b9e3c1d7a24
Revises: 7631e9778fb7
Create Date: 2026-12-08 10:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "5b9e3c1d7a24"
down_revision = "7631e9778fb7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("imaging_studies") as batch_op:
        batch_op.add_column(sa.Column("source_file_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_imaging_studies_source_file_id",
            "entity_files",
            ["source_file_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("idx_imaging_studies_source_file_id", ["source_file_id"])


def downgrade() -> None:
    with op.batch_alter_table("imaging_studies") as batch_op:
        batch_op.drop_index("idx_imaging_studies_source_file_id")
        batch_op.drop_constraint(
            "fk_imaging_studies_source_file_id", type_="foreignkey"
        )
        batch_op.drop_column("source_file_id")
