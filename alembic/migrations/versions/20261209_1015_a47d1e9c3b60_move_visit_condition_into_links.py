"""move a visit's condition_id into the visit's condition links

Copies each visit's condition_id into encounter_conditions, unless the visit already
links that condition, then drops the column. A visit's conditions are its links.
Downgrade puts back the oldest condition link of each visit; the links stay.

Revision ID: a47d1e9c3b60
Revises: 5b9e3c1d7a24
Create Date: 2026-12-09 10:15:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "a47d1e9c3b60"
down_revision = "5b9e3c1d7a24"
branch_labels = None
depends_on = None

# The name PostgreSQL gave the foreign key the column was first created with
FOREIGN_KEY = "encounters_condition_id_fkey"


def _tables():
    """Lightweight table handles for the columns copied."""
    encounters = sa.table(
        "encounters",
        sa.column("id"),
        sa.column("patient_id"),
        sa.column("condition_id"),
    )
    conditions = sa.table("conditions", sa.column("id"), sa.column("patient_id"))
    links = sa.table(
        "encounter_conditions",
        sa.column("id"),
        sa.column("encounter_id"),
        sa.column("condition_id"),
        sa.column("created_at"),
        sa.column("updated_at"),
    )
    return encounters, conditions, links


def upgrade() -> None:
    encounters, conditions, links = _tables()
    already_linked = (
        sa.select(links.c.id)
        .where(
            links.c.encounter_id == encounters.c.id,
            links.c.condition_id == encounters.c.condition_id,
        )
        .exists()
    )
    # Only a condition of the visit's own patient is linked: another patient's was
    # removed from the visit before, and a link must never cross patients
    op.execute(
        links.insert().from_select(
            ["encounter_id", "condition_id", "created_at", "updated_at"],
            sa.select(
                encounters.c.id,
                encounters.c.condition_id,
                sa.func.current_timestamp(),
                sa.func.current_timestamp(),
            )
            .select_from(
                encounters.join(
                    conditions, conditions.c.id == encounters.c.condition_id
                )
            )
            .where(
                encounters.c.condition_id.is_not(None),
                conditions.c.patient_id == encounters.c.patient_id,
                ~already_linked,
            ),
        )
    )

    with op.batch_alter_table("encounters") as batch_op:
        batch_op.drop_column("condition_id")


def downgrade() -> None:
    with op.batch_alter_table("encounters") as batch_op:
        batch_op.add_column(sa.Column("condition_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(FOREIGN_KEY, "conditions", ["condition_id"], ["id"])

    # A visit held one condition, so its oldest link is the one kept
    encounters, _conditions, links = _tables()
    oldest_link = (
        sa.select(links.c.condition_id)
        .where(links.c.encounter_id == encounters.c.id)
        .order_by(links.c.id)
        .limit(1)
        .scalar_subquery()
    )
    op.execute(encounters.update().values(condition_id=oldest_link))
