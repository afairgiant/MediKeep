"""move imaging study procedure and encounter links into junction tables

Adds encounter_imaging_studies, imaging_study_procedures and imaging_study_conditions,
copies each study's procedure_id and encounter_id into them, then drops both columns.
Downgrade puts back the oldest procedure and encounter link of each study.

Revision ID: 16d3c7fd61b7
Revises: c4d81f6a2e95
Create Date: 2026-12-04 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "16d3c7fd61b7"
down_revision = "c4d81f6a2e95"
branch_labels = None
depends_on = None

# (table, owner key, owner table, linked key, linked table)
LINK_TABLES = [
    (
        "encounter_imaging_studies",
        "encounter",
        "encounters",
        "imaging_study",
        "imaging_studies",
    ),
    (
        "imaging_study_procedures",
        "imaging_study",
        "imaging_studies",
        "procedure",
        "procedures",
    ),
    (
        "imaging_study_conditions",
        "imaging_study",
        "imaging_studies",
        "condition",
        "conditions",
    ),
]

# (column on imaging_studies, also named so in its junction table; junction table)
MOVED_COLUMNS = [
    ("procedure_id", "imaging_study_procedures"),
    ("encounter_id", "encounter_imaging_studies"),
]


def _tables(column, table):
    """Lightweight table handles for copying one link column."""
    studies = sa.table("imaging_studies", sa.column("id"), sa.column(column))
    links = sa.table(
        table,
        sa.column("id"),
        sa.column("imaging_study_id"),
        sa.column(column),
        sa.column("created_at"),
        sa.column("updated_at"),
    )
    return studies, links


def upgrade() -> None:
    for table, owner, owner_table, linked, linked_table in LINK_TABLES:
        op.create_table(
            table,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column(f"{owner}_id", sa.Integer(), nullable=False),
            sa.Column(f"{linked}_id", sa.Integer(), nullable=False),
            sa.Column("relevance_note", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(
                [f"{owner}_id"], [f"{owner_table}.id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                [f"{linked}_id"], [f"{linked_table}.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                f"{owner}_id", f"{linked}_id", name=f"uq_{owner}_{linked}"
            ),
        )
        op.create_index(
            f"idx_{owner}_{linked}_{owner}_id", table, [f"{owner}_id"], unique=False
        )
        op.create_index(
            f"idx_{owner}_{linked}_{linked}_id", table, [f"{linked}_id"], unique=False
        )

    for column, table in MOVED_COLUMNS:
        studies, links = _tables(column, table)
        op.execute(
            links.insert().from_select(
                ["imaging_study_id", column, "created_at", "updated_at"],
                sa.select(
                    studies.c.id,
                    studies.c[column],
                    sa.func.current_timestamp(),
                    sa.func.current_timestamp(),
                ).where(studies.c[column].is_not(None)),
            )
        )

    op.drop_index("idx_imaging_studies_encounter_id", table_name="imaging_studies")
    op.drop_index("idx_imaging_studies_procedure_id", table_name="imaging_studies")
    with op.batch_alter_table("imaging_studies") as batch_op:
        batch_op.drop_column("encounter_id")
        batch_op.drop_column("procedure_id")


def downgrade() -> None:
    with op.batch_alter_table("imaging_studies") as batch_op:
        for column, parent in (
            ("procedure_id", "procedures"),
            ("encounter_id", "encounters"),
        ):
            batch_op.add_column(sa.Column(column, sa.Integer(), nullable=True))
            # The name PostgreSQL gave the original constraint
            batch_op.create_foreign_key(
                f"imaging_studies_{column}_fkey",
                parent,
                [column],
                ["id"],
                ondelete="SET NULL",
            )
    op.create_index(
        "idx_imaging_studies_procedure_id", "imaging_studies", ["procedure_id"]
    )
    op.create_index(
        "idx_imaging_studies_encounter_id", "imaging_studies", ["encounter_id"]
    )

    # A study held one link of each kind, so its oldest link is the one kept
    for column, table in MOVED_COLUMNS:
        studies, links = _tables(column, table)
        oldest_link = (
            sa.select(links.c[column])
            .where(links.c.imaging_study_id == studies.c.id)
            .order_by(links.c.id)
            .limit(1)
            .scalar_subquery()
        )
        op.execute(studies.update().values({column: oldest_link}))

    for table, owner, _owner_table, linked, _linked_table in reversed(LINK_TABLES):
        op.drop_index(f"idx_{owner}_{linked}_{linked}_id", table_name=table)
        op.drop_index(f"idx_{owner}_{linked}_{owner}_id", table_name=table)
        op.drop_table(table)
