"""Backfilling the vitals bmi column from stored weight and height."""

import sqlalchemy as sa

from tests.utils.migrations import run_migration

MIGRATION = "20261221_1200_cb7e3ce9839d_backfill_vitals_bmi.py"

metadata = sa.MetaData()
vitals = sa.Table(
    "vitals",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("weight", sa.Float),
    sa.Column("height", sa.Float),
    sa.Column("bmi", sa.Float),
)

ROWS = [
    {"id": 1, "weight": 200.0, "height": 74.0, "bmi": None},
    {"id": 2, "weight": 150.0, "height": 68.0, "bmi": 40.0},
    {"id": 3, "weight": 1.0, "height": 12.0, "bmi": 30.0},
    {"id": 4, "weight": 150.0, "height": 0.0, "bmi": None},
    {"id": 5, "weight": 150.0, "height": None, "bmi": 22.0},
    {"id": 6, "weight": None, "height": None, "bmi": None},
]


def _bmi_by_id(engine):
    with engine.connect() as conn:
        return dict(conn.execute(sa.select(vitals.c.id, vitals.c.bmi)).all())


def test_upgrade_derives_bmi_from_weight_and_height():
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(vitals.insert(), ROWS)

    run_migration(engine, MIGRATION, "upgrade")

    assert _bmi_by_id(engine) == {
        1: 25.7,
        2: 22.8,
        3: None,
        4: None,
        5: 22.0,
        6: None,
    }


def test_upgrade_survives_extreme_height():
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(
            vitals.insert(),
            [
                {"id": 1, "weight": 150.0, "height": 1e-200, "bmi": None},
                {"id": 2, "weight": 150.0, "height": 1e200, "bmi": None},
            ],
        )

    run_migration(engine, MIGRATION, "upgrade")

    assert _bmi_by_id(engine) == {1: None, 2: None}


def test_upgrade_skips_a_reading_edited_after_it_was_read():
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(vitals.insert(), ROWS[:2])

    @sa.event.listens_for(engine, "before_cursor_execute")
    def edit_before_backfill_write(_conn, cursor, statement, *_args):
        if statement.startswith("UPDATE vitals SET bmi"):
            cursor.execute("UPDATE vitals SET weight = 180.0, bmi = 23.1 WHERE id = 1")

    run_migration(engine, MIGRATION, "upgrade")

    assert _bmi_by_id(engine) == {1: 23.1, 2: 22.8}


def test_downgrade_clears_derived_bmi_and_keeps_legacy_values():
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(vitals.insert(), ROWS)

    run_migration(engine, MIGRATION, "upgrade")
    run_migration(engine, MIGRATION, "downgrade")

    assert _bmi_by_id(engine) == {
        1: None,
        2: None,
        3: None,
        4: None,
        5: 22.0,
        6: None,
    }
