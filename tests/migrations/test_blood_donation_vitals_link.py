"""Linking vitals readings to blood donations, and recording existing donations.

Runs the real migration against an in-memory SQLite database holding the tables as
they were before: blood donations, and vitals without a link column.
"""

# pylint: disable=redefined-outer-name

from datetime import date, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy import event, inspect

from tests.utils.migrations import run_migration

MIGRATION = "20261211_1000_e3a7c5b21d84_add_blood_donation_link_to_vitals.py"

metadata = sa.MetaData()
patients = sa.Table("patients", metadata, sa.Column("id", sa.Integer, primary_key=True))
donations = sa.Table(
    "blood_donations",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("patient_id", sa.Integer, sa.ForeignKey("patients.id"), nullable=False),
    sa.Column("donation_date", sa.Date, nullable=False),
    sa.Column("systolic_bp", sa.Integer),
    sa.Column("diastolic_bp", sa.Integer),
    sa.Column("temperature", sa.Float),
    sa.Column("hemoglobin", sa.Float),
)
vitals = sa.Table(
    "vitals",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("patient_id", sa.Integer, sa.ForeignKey("patients.id"), nullable=False),
    sa.Column("recorded_date", sa.DateTime, nullable=False),
    sa.Column("systolic_bp", sa.Integer),
    sa.Column("diastolic_bp", sa.Integer),
    sa.Column("heart_rate", sa.Integer),
    sa.Column("temperature", sa.Float),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
)

LONG_AGO = datetime(2026, 1, 1)

# donation id -> (patient, date, systolic, diastolic, temperature)
DONATIONS = {
    # Nothing recorded by hand: both measurements are recorded
    1: (1, date(2026, 5, 1), 125, 80, 98.4),
    # Blood pressure copied by hand, same day: nothing left, so no reading
    2: (1, date(2026, 5, 10), 120, 80, None),
    # Temperature copied by hand: the reading holds just the blood pressure
    3: (1, date(2026, 5, 20), 118, 76, 98.0),
    # Hemoglobin only: nothing to record
    4: (1, date(2026, 6, 1), None, None, None),
    # Past the vitals limits, except the diastolic pressure
    5: (1, date(2026, 6, 10), 300, 80, 70.0),
    # Past every limit
    6: (1, date(2026, 6, 20), 20, 200, 130.0),
    # The same values as donation 1, on its day: its reading is not a hand entry
    7: (1, date(2026, 5, 1), 125, 80, 98.4),
    # A hand-entered reading that day with other values
    8: (1, date(2026, 7, 1), 130, 85, 99.0),
    # The same temperature, but the hand-entered reading is on the day before (UTC)
    9: (1, date(2026, 7, 10), None, None, 97.5),
    # Another patient's hand-entered reading (101) with the same values does not count
    10: (2, date(2026, 5, 10), 120, 80, None),
    # A diastolic pressure alone is not the same as a full pressure
    11: (1, date(2026, 8, 1), None, 70, None),
    # An empty value matches only an empty one: systolic alone matches systolic alone
    12: (1, date(2026, 8, 5), 140, None, None),
}

# id -> (patient, recorded_date, systolic, diastolic, heart_rate, temperature)
BY_HAND = {
    101: (1, datetime(2026, 5, 10, 8, 30), 120, 80, None, None),
    102: (1, datetime(2026, 5, 20, 23, 59), None, None, 70, 98.0),
    103: (1, datetime(2026, 7, 1, 6, 0), 120, 78, None, 98.6),
    104: (1, datetime(2026, 7, 9, 23, 59), None, None, None, 97.5),
    106: (1, datetime(2026, 8, 1, 9, 0), 120, 70, None, None),
    107: (1, datetime(2026, 8, 5, 9, 0), 140, None, None, None),
}


@pytest.fixture
def engine():
    engine = sa.create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def _foreign_keys_on(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(patients.insert(), [{"id": 1}, {"id": 2}])
        for donation_id, (patient, day, sys, dia, temp) in DONATIONS.items():
            conn.execute(
                donations.insert().values(
                    id=donation_id,
                    patient_id=patient,
                    donation_date=day,
                    systolic_bp=sys,
                    diastolic_bp=dia,
                    temperature=temp,
                    hemoglobin=14.0,
                )
            )
        for reading_id, (patient, when, sys, dia, rate, temp) in BY_HAND.items():
            conn.execute(
                vitals.insert().values(
                    id=reading_id,
                    patient_id=patient,
                    recorded_date=when,
                    systolic_bp=sys,
                    diastolic_bp=dia,
                    heart_rate=rate,
                    temperature=temp,
                    created_at=LONG_AGO,
                    updated_at=LONG_AGO,
                )
            )
    yield engine
    engine.dispose()


def _noon(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 12)


def _linked(engine):
    """donation id -> (recorded_date, systolic, diastolic, temperature, patient)."""
    with engine.connect() as conn:
        rows = conn.execute(
            sa.text(
                "SELECT blood_donation_id, recorded_date, systolic_bp, diastolic_bp, "
                "temperature, patient_id FROM vitals "
                "WHERE blood_donation_id IS NOT NULL"
            )
        ).fetchall()
    # Raw SQL returns the stored text of the date and time
    return {row[0]: (datetime.fromisoformat(row[1]), *row[2:]) for row in rows}


def _hand_entered(engine):
    with engine.connect() as conn:
        return conn.execute(
            sa.select(vitals).where(vitals.c.id.in_(BY_HAND)).order_by(vitals.c.id)
        ).fetchall()


class TestUpgrade:
    def test_adds_a_unique_indexed_link_to_donations(self, engine):
        run_migration(engine, MIGRATION, "upgrade")

        inspector = inspect(engine)
        columns = {c["name"]: c for c in inspector.get_columns("vitals")}
        assert columns["blood_donation_id"]["nullable"] is True
        index = next(
            i
            for i in inspector.get_indexes("vitals")
            if i["column_names"] == ["blood_donation_id"]
        )
        assert index["unique"]
        link = next(
            fk
            for fk in inspector.get_foreign_keys("vitals")
            if fk["constrained_columns"] == ["blood_donation_id"]
        )
        assert link["referred_table"] == "blood_donations"
        assert link["options"].get("ondelete") == "CASCADE"

    def test_records_existing_donations_by_the_saving_rules(self, engine):
        run_migration(engine, MIGRATION, "upgrade")

        linked = _linked(engine)
        assert set(linked) == {1, 3, 5, 7, 8, 9, 10, 11}
        assert linked[1] == (_noon(date(2026, 5, 1)), 125, 80, 98.4, 1)
        # Only the temperature was copied by hand
        assert linked[3] == (_noon(date(2026, 5, 20)), 118, 76, None, 1)
        # The out-of-limit values are left out, the diastolic pressure is kept
        assert linked[5] == (_noon(date(2026, 6, 10)), None, 80, None, 1)
        # A linked reading is not a hand entry
        assert linked[7] == (_noon(date(2026, 5, 1)), 125, 80, 98.4, 1)
        assert linked[8] == (_noon(date(2026, 7, 1)), 130, 85, 99.0, 1)
        # The hand-entered reading is on the day before, in UTC
        assert linked[9] == (_noon(date(2026, 7, 10)), None, None, 97.5, 1)
        # Another patient's reading does not match
        assert linked[10] == (_noon(date(2026, 5, 10)), 120, 80, None, 2)
        assert linked[11] == (_noon(date(2026, 8, 1)), None, 70, None, 1)

    def test_nothing_is_recorded_when_nothing_is_left(self, engine):
        run_migration(engine, MIGRATION, "upgrade")

        linked = _linked(engine)

        for donation_id in (2, 4, 6, 12):
            assert donation_id not in linked

    def test_sets_the_audit_columns_the_models_default_would(self, engine):
        run_migration(engine, MIGRATION, "upgrade")

        with engine.connect() as conn:
            rows = conn.execute(
                sa.text(
                    "SELECT created_at, updated_at FROM vitals "
                    "WHERE blood_donation_id IS NOT NULL"
                )
            ).fetchall()

        assert rows
        assert all(created and updated for created, updated in rows)

    def test_readings_entered_by_hand_are_untouched(self, engine):
        before = _hand_entered(engine)

        run_migration(engine, MIGRATION, "upgrade")

        assert _hand_entered(engine) == before

    def test_a_donation_has_at_most_one_reading_and_takes_it_along_when_deleted(
        self, engine
    ):
        run_migration(engine, MIGRATION, "upgrade")

        with engine.begin() as conn:
            with pytest.raises(sa.exc.IntegrityError):
                conn.execute(
                    sa.text(
                        "INSERT INTO vitals (patient_id, recorded_date, created_at, "
                        "updated_at, blood_donation_id) "
                        "VALUES (1, '2026-05-01 12:00:00', '2026-01-01', '2026-01-01', 1)"
                    )
                )

        with engine.begin() as conn:
            conn.execute(sa.text("DELETE FROM blood_donations WHERE id = 1"))
        assert 1 not in _linked(engine)
        assert len(_hand_entered(engine)) == len(BY_HAND)


class TestDowngrade:
    def test_deletes_the_linked_readings_and_drops_the_link(self, engine):
        run_migration(engine, MIGRATION, "upgrade")
        assert _linked(engine)

        run_migration(engine, MIGRATION, "downgrade")

        inspector = inspect(engine)
        assert "blood_donation_id" not in {
            c["name"] for c in inspector.get_columns("vitals")
        }
        assert not [
            i
            for i in inspector.get_indexes("vitals")
            if "blood_donation_id" in i["column_names"]
        ]
        with engine.connect() as conn:
            kept = conn.execute(sa.select(vitals.c.id).order_by(vitals.c.id)).fetchall()
            donation_count = conn.execute(
                sa.select(sa.func.count()).select_from(donations)
            ).scalar()
        assert [row[0] for row in kept] == sorted(BY_HAND)
        # The values stay on the donations
        assert donation_count == len(DONATIONS)

    def test_can_run_again_after_a_downgrade(self, engine):
        run_migration(engine, MIGRATION, "upgrade")
        first = _linked(engine)
        run_migration(engine, MIGRATION, "downgrade")

        run_migration(engine, MIGRATION, "upgrade")

        assert _linked(engine) == first
