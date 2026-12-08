"""correct symptom occurrence dates from their episodes

A symptom's last occurrence date is that of its latest episode, and its first is
never later than its earliest. Earlier code could save either wrong: logging an
older episode moved the last date back, an episode before the first date did not
move it, and deleting every episode left the last date behind. This puts them right
and keeps the old values in corrected_symptom_dates so that a downgrade can put
them back. That table has no model: it belongs to this migration alone.

Revision ID: 242d1e012af0
Revises: e3a91c5d7b42
Create Date: 2026-12-08 09:18:00

"""

import logging
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "242d1e012af0"
down_revision = "e3a91c5d7b42"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")

BACKUP_TABLE = "corrected_symptom_dates"

SYMPTOMS = sa.table(
    "symptoms",
    sa.column("id", sa.Integer),
    sa.column("first_occurrence_date", sa.Date),
    sa.column("last_occurrence_date", sa.Date),
)
EPISODES = sa.table(
    "symptom_occurrences",
    sa.column("symptom_id", sa.Integer),
    sa.column("occurrence_date", sa.Date),
)


def upgrade() -> None:
    backup = op.create_table(
        BACKUP_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symptom_id", sa.Integer(), nullable=False),
        sa.Column("old_first_occurrence_date", sa.Date(), nullable=False),
        sa.Column("old_last_occurrence_date", sa.Date(), nullable=True),
        sa.Column("new_first_occurrence_date", sa.Date(), nullable=False),
        sa.Column("new_last_occurrence_date", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    bind = op.get_bind()
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    found = (
        sa.select(
            EPISODES.c.symptom_id,
            sa.func.min(EPISODES.c.occurrence_date).label("earliest"),
            sa.func.max(EPISODES.c.occurrence_date).label("latest"),
        )
        .group_by(EPISODES.c.symptom_id)
        .subquery()
    )
    rows = bind.execute(
        sa.select(SYMPTOMS, found.c.earliest, found.c.latest).select_from(
            SYMPTOMS.outerjoin(found, found.c.symptom_id == SYMPTOMS.c.id)
        )
    ).all()

    corrected = 0
    for symptom_id, first, last, earliest, latest in rows:
        # The first date a person entered is only ever moved earlier
        new_first = min(first, earliest) if earliest else first
        if (new_first, latest) == (first, last):
            continue
        bind.execute(
            backup.insert().values(
                symptom_id=symptom_id,
                old_first_occurrence_date=first,
                old_last_occurrence_date=last,
                new_first_occurrence_date=new_first,
                new_last_occurrence_date=latest,
                created_at=now,
                updated_at=now,
            )
        )
        bind.execute(
            SYMPTOMS.update()
            .where(SYMPTOMS.c.id == symptom_id)
            .values(first_occurrence_date=new_first, last_occurrence_date=latest)
        )
        corrected += 1
    if corrected:
        logger.info(
            "Corrected the occurrence dates of %s symptoms; old values kept in %s",
            corrected,
            BACKUP_TABLE,
        )


def downgrade() -> None:
    bind = op.get_bind()
    backup = sa.Table(BACKUP_TABLE, sa.MetaData(), autoload_with=bind)
    for kept in bind.execute(sa.select(backup)).mappings().all():
        # Only where the dates are still the ones the upgrade set
        bind.execute(
            SYMPTOMS.update()
            .where(
                SYMPTOMS.c.id == kept["symptom_id"],
                SYMPTOMS.c.first_occurrence_date == kept["new_first_occurrence_date"],
                SYMPTOMS.c.last_occurrence_date.is_not_distinct_from(
                    kept["new_last_occurrence_date"]
                ),
            )
            .values(
                first_occurrence_date=kept["old_first_occurrence_date"],
                last_occurrence_date=kept["old_last_occurrence_date"],
            )
        )
    op.drop_table(BACKUP_TABLE)
