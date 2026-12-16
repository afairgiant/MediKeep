"""link vitals readings to blood donations and record existing donations in vitals

Adds vitals.blood_donation_id (unique, deleted with the donation) and gives each
blood donation with a blood pressure or temperature a linked vitals reading, as
saving a donation does now. A measurement that a reading entered by hand already
records for the donation's day (same patient, same UTC date, same value) is left
out, and so are values outside the vitals limits; a donation with nothing left gets
no reading. Downgrade deletes the linked readings and drops the column; the values
stay on the donations.

The rules are written out here, not imported, so this migration keeps doing what it
did when it was written. They match app/services/blood_donation_vitals.py.

Revision ID: e3a7c5b21d84
Revises: a47d1e9c3b60
Create Date: 2026-12-11 10:00:00.000000

"""

from datetime import datetime, time, timedelta, timezone

import sqlalchemy as sa
from alembic import op

revision = "e3a7c5b21d84"
down_revision = "a47d1e9c3b60"
branch_labels = None
depends_on = None

# The name PostgreSQL gives such a foreign key by default
FOREIGN_KEY = "vitals_blood_donation_id_fkey"
INDEX = "idx_vitals_blood_donation_id"

SYSTOLIC_RANGE = (60, 250)
DIASTOLIC_RANGE = (30, 150)
TEMPERATURE_RANGE = (80.0, 115.0)

# A donation has no time of day; noon UTC is on its day in most time zones
READING_TIME_UTC = time(12, 0)


def _tables():
    """Lightweight table handles for the columns read and written."""
    donations = sa.table(
        "blood_donations",
        sa.column("id", sa.Integer),
        sa.column("patient_id", sa.Integer),
        sa.column("donation_date", sa.Date),
        sa.column("systolic_bp", sa.Integer),
        sa.column("diastolic_bp", sa.Integer),
        sa.column("temperature", sa.Float),
    )
    vitals = sa.table(
        "vitals",
        sa.column("id", sa.Integer),
        sa.column("patient_id", sa.Integer),
        sa.column("recorded_date", sa.DateTime),
        sa.column("systolic_bp", sa.Integer),
        sa.column("diastolic_bp", sa.Integer),
        sa.column("temperature", sa.Float),
        sa.column("blood_donation_id", sa.Integer),
        sa.column("created_at", sa.DateTime),
        sa.column("updated_at", sa.DateTime),
    )
    return donations, vitals


def _within(value, limits):
    """The value, or None when it is empty or outside the limits."""
    if value is None or not limits[0] <= value <= limits[1]:
        return None
    return value


def _hand_entered_that_day(vitals, patient_id, day):
    """A filter on readings of the patient not linked to a donation, on a UTC day."""
    start = datetime.combine(day, time.min)
    return [
        vitals.c.patient_id == patient_id,
        vitals.c.blood_donation_id.is_(None),
        vitals.c.recorded_date >= start,
        vitals.c.recorded_date < start + timedelta(days=1),
    ]


def _record_existing_donations(conn):
    donations, vitals = _tables()
    # Donations are read first so their readings can be written while looping
    rows = conn.execute(
        sa.select(donations)
        .where(
            sa.or_(
                donations.c.systolic_bp.is_not(None),
                donations.c.diastolic_bp.is_not(None),
                donations.c.temperature.is_not(None),
            )
        )
        .order_by(donations.c.id)
    ).fetchall()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for donation in rows:
        systolic = _within(donation.systolic_bp, SYSTOLIC_RANGE)
        diastolic = _within(donation.diastolic_bp, DIASTOLIC_RANGE)
        temperature = _within(donation.temperature, TEMPERATURE_RANGE)
        same_day = _hand_entered_that_day(
            vitals, donation.patient_id, donation.donation_date
        )

        if (systolic is not None or diastolic is not None) and conn.execute(
            sa.select(
                sa.exists().where(
                    *same_day,
                    # == None compares as IS NULL: an empty value matches only an empty one
                    vitals.c.systolic_bp == systolic,
                    vitals.c.diastolic_bp == diastolic,
                )
            )
        ).scalar():
            systolic = diastolic = None

        if (
            temperature is not None
            and conn.execute(
                sa.select(
                    sa.exists().where(*same_day, vitals.c.temperature == temperature)
                )
            ).scalar()
        ):
            temperature = None

        if systolic is None and diastolic is None and temperature is None:
            continue

        conn.execute(
            vitals.insert().values(
                patient_id=donation.patient_id,
                recorded_date=datetime.combine(
                    donation.donation_date, READING_TIME_UTC
                ),
                systolic_bp=systolic,
                diastolic_bp=diastolic,
                temperature=temperature,
                blood_donation_id=donation.id,
                # Rows inserted here do not get the model's defaults
                created_at=now,
                updated_at=now,
            )
        )


def upgrade() -> None:
    with op.batch_alter_table("vitals") as batch_op:
        batch_op.add_column(sa.Column("blood_donation_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            FOREIGN_KEY,
            "blood_donations",
            ["blood_donation_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_index(INDEX, ["blood_donation_id"], unique=True)

    _record_existing_donations(op.get_bind())


def downgrade() -> None:
    _donations, vitals = _tables()
    op.execute(vitals.delete().where(vitals.c.blood_donation_id.is_not(None)))

    with op.batch_alter_table("vitals") as batch_op:
        batch_op.drop_index(INDEX)
        batch_op.drop_column("blood_donation_id")
