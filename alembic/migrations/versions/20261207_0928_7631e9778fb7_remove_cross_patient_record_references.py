"""remove record references that cross patients

A record may only name records of its own patient. This clears every stored
reference or link that does not, and keeps what was removed in
removed_record_references so that a downgrade can put it back. That table has no
model: it belongs to this migration alone.

Revision ID: 7631e9778fb7
Revises: af6cb4b15008
Create Date: 2026-12-07 09:28:00

"""

import json
import logging
from datetime import date, datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "7631e9778fb7"
down_revision = "af6cb4b15008"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")

BACKUP_TABLE = "removed_record_references"

# (table, column, table the column names)
REFERENCES = (
    ("allergies", "medication_id", "medications"),
    ("encounters", "condition_id", "conditions"),
    ("procedures", "condition_id", "conditions"),
    ("treatments", "condition_id", "conditions"),
)

# link table, then each end as (column, table the column names)
LINKS = (
    (
        "condition_medications",
        "condition_id",
        "conditions",
        "medication_id",
        "medications",
    ),
    (
        "encounter_conditions",
        "encounter_id",
        "encounters",
        "condition_id",
        "conditions",
    ),
    (
        "encounter_imaging_studies",
        "encounter_id",
        "encounters",
        "imaging_study_id",
        "imaging_studies",
    ),
    ("encounter_injuries", "encounter_id", "encounters", "injury_id", "injuries"),
    (
        "encounter_lab_results",
        "encounter_id",
        "encounters",
        "lab_result_id",
        "lab_results",
    ),
    (
        "encounter_medications",
        "encounter_id",
        "encounters",
        "medication_id",
        "medications",
    ),
    (
        "encounter_procedures",
        "encounter_id",
        "encounters",
        "procedure_id",
        "procedures",
    ),
    ("encounter_symptoms", "encounter_id", "encounters", "symptom_id", "symptoms"),
    (
        "imaging_study_conditions",
        "imaging_study_id",
        "imaging_studies",
        "condition_id",
        "conditions",
    ),
    (
        "imaging_study_procedures",
        "imaging_study_id",
        "imaging_studies",
        "procedure_id",
        "procedures",
    ),
    ("injury_conditions", "injury_id", "injuries", "condition_id", "conditions"),
    ("injury_medications", "injury_id", "injuries", "medication_id", "medications"),
    ("injury_procedures", "injury_id", "injuries", "procedure_id", "procedures"),
    ("injury_treatments", "injury_id", "injuries", "treatment_id", "treatments"),
    (
        "lab_result_conditions",
        "lab_result_id",
        "lab_results",
        "condition_id",
        "conditions",
    ),
    (
        "lab_result_medications",
        "lab_result_id",
        "lab_results",
        "medication_id",
        "medications",
    ),
    (
        "lab_result_procedures",
        "lab_result_id",
        "lab_results",
        "procedure_id",
        "procedures",
    ),
    ("symptom_conditions", "symptom_id", "symptoms", "condition_id", "conditions"),
    ("symptom_medications", "symptom_id", "symptoms", "medication_id", "medications"),
    ("symptom_treatments", "symptom_id", "symptoms", "treatment_id", "treatments"),
    (
        "treatment_encounters",
        "treatment_id",
        "treatments",
        "encounter_id",
        "encounters",
    ),
    (
        "treatment_equipment",
        "treatment_id",
        "treatments",
        "equipment_id",
        "medical_equipment",
    ),
    (
        "treatment_lab_results",
        "treatment_id",
        "treatments",
        "lab_result_id",
        "lab_results",
    ),
    (
        "treatment_medications",
        "treatment_id",
        "treatments",
        "medication_id",
        "medications",
    ),
)


def _reflect(bind, metadata: sa.MetaData, name: str) -> sa.Table:
    return sa.Table(name, metadata, autoload_with=bind)


def upgrade() -> None:
    op.create_table(
        BACKUP_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("table_name", sa.String(64), nullable=False),
        sa.Column("row_id", sa.Integer(), nullable=False),
        # Null when the whole row (a link) was removed
        sa.Column("column_name", sa.String(64), nullable=True),
        sa.Column("removed_data", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    bind = op.get_bind()
    metadata = sa.MetaData()
    backup = _reflect(bind, metadata, BACKUP_TABLE)
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    def keep(table_name, row_id, column_name, data):
        bind.execute(
            backup.insert().values(
                table_name=table_name,
                row_id=row_id,
                column_name=column_name,
                removed_data=json.dumps(data, default=str),
                created_at=now,
                updated_at=now,
            )
        )

    for name, column, target_name in REFERENCES:
        table = _reflect(bind, metadata, name)
        target = _reflect(bind, metadata, target_name)
        # A visit may have no patient, which != would pass over
        crossing = (
            sa.select(table.c.id, table.c[column])
            .select_from(table.join(target, table.c[column] == target.c.id))
            .where(table.c.patient_id.is_distinct_from(target.c.patient_id))
        )
        for row_id, value in bind.execute(crossing).all():
            keep(name, row_id, column, {column: value})
            bind.execute(
                table.update().where(table.c.id == row_id).values({column: None})
            )

    for name, first_column, first_name, second_column, second_name in LINKS:
        table = _reflect(bind, metadata, name)
        first = _reflect(bind, metadata, first_name)
        second = _reflect(bind, metadata, second_name)
        crossing = (
            sa.select(table)
            .select_from(
                table.join(first, table.c[first_column] == first.c.id).join(
                    second, table.c[second_column] == second.c.id
                )
            )
            .where(first.c.patient_id.is_distinct_from(second.c.patient_id))
        )
        for row in bind.execute(crossing).mappings().all():
            keep(name, row["id"], None, dict(row))
            bind.execute(table.delete().where(table.c.id == row["id"]))

    removed = bind.execute(sa.select(sa.func.count()).select_from(backup)).scalar_one()
    if removed:
        logger.warning(
            "Removed %s record references that named another patient's record; "
            "kept in %s",
            removed,
            BACKUP_TABLE,
        )


def _typed(column: sa.Column, value):
    """A value read back from JSON, as the column's type takes it."""
    if isinstance(value, str) and isinstance(column.type, sa.DateTime):
        return datetime.fromisoformat(value)
    if isinstance(value, str) and isinstance(column.type, sa.Date):
        return date.fromisoformat(value)
    return value


def downgrade() -> None:
    bind = op.get_bind()
    metadata = sa.MetaData()
    backup = _reflect(bind, metadata, BACKUP_TABLE)
    named_by_column = {(name, column): target for name, column, target in REFERENCES}
    ends = {
        name: ((first_column, first), (second_column, second))
        for name, first_column, first, second_column, second in LINKS
    }

    def exists(table_name, record_id):
        table = _reflect(bind, metadata, table_name)
        found = bind.execute(sa.select(table.c.id).where(table.c.id == record_id))
        return found.first() is not None

    kept_rows = bind.execute(sa.select(backup).order_by(backup.c.id)).mappings().all()
    for kept in kept_rows:
        name, column = kept["table_name"], kept["column_name"]
        table = _reflect(bind, metadata, name)
        data = json.loads(kept["removed_data"])
        # A record deleted since the upgrade cannot be named again
        if column:
            if exists(named_by_column[(name, column)], data[column]):
                bind.execute(
                    table.update()
                    .where(table.c.id == kept["row_id"], table.c[column].is_(None))
                    .values({column: data[column]})
                )
        elif all(exists(target, data[end]) for end, target in ends[name]):
            # The old row id may have been used again, so the row gets a new one
            values = {
                key: _typed(table.c[key], value)
                for key, value in data.items()
                if key != "id"
            }
            # An optional record a link names (a pharmacy, a prescriber) may be
            # gone too: clear it, as deleting it would have done
            for foreign_key in table.foreign_keys:
                key = foreign_key.parent.name
                if values[key] is not None and not exists(
                    foreign_key.column.table.name, values[key]
                ):
                    values[key] = None
            bind.execute(table.insert().values(values))

    op.drop_table(BACKUP_TABLE)
