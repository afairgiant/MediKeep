"""add imaging_study_lab_results link table

Revision ID: 7c2e9a4f1b53
Revises: b8d4f1a6c3e9
Create Date: 2026-12-20 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "7c2e9a4f1b53"
down_revision = "b8d4f1a6c3e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "imaging_study_lab_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("imaging_study_id", sa.Integer(), nullable=False),
        sa.Column("lab_result_id", sa.Integer(), nullable=False),
        sa.Column("relevance_note", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["imaging_study_id"], ["imaging_studies.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["lab_result_id"], ["lab_results.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "imaging_study_id", "lab_result_id", name="uq_imaging_study_lab_result"
        ),
    )
    op.create_index(
        "idx_imaging_study_lab_result_imaging_study_id",
        "imaging_study_lab_results",
        ["imaging_study_id"],
        unique=False,
    )
    op.create_index(
        "idx_imaging_study_lab_result_lab_result_id",
        "imaging_study_lab_results",
        ["lab_result_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "idx_imaging_study_lab_result_lab_result_id",
        table_name="imaging_study_lab_results",
    )
    op.drop_index(
        "idx_imaging_study_lab_result_imaging_study_id",
        table_name="imaging_study_lab_results",
    )
    op.drop_table("imaging_study_lab_results")
