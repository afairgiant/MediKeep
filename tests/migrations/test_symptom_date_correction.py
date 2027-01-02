"""The migration that corrects symptom occurrence dates saved wrong by earlier code.

Runs the real upgrade and downgrade against an in-memory SQLite database, because
the normal suite builds its schema without migrations.
"""

from datetime import date

import sqlalchemy as sa

from tests.utils.migrations import run_migration

MIGRATION = "20261208_0918_242d1e012af0_correct_symptom_occurrence_dates.py"

# id: (first, last, the days of its episodes)
BEFORE = {
    # An older episode logged later moved the last date back
    1: ("2024-01-05", "2025-03-01", ["2025-06-01", "2025-03-01"]),
    # An episode before the first date did not move it
    2: ("2024-01-05", "2023-05-01", ["2023-05-01", "2025-06-01"]),
    # Every episode deleted
    3: ("2024-01-05", "2025-06-01", []),
    # Right already: a first date earlier than any episode stays
    4: ("2020-01-01", "2025-06-01", ["2025-06-01"]),
    5: ("2024-01-05", None, []),
}
AFTER = {
    1: ("2024-01-05", "2025-06-01"),
    2: ("2023-05-01", "2025-06-01"),
    3: ("2024-01-05", None),
    4: ("2020-01-01", "2025-06-01"),
    5: ("2024-01-05", None),
}


def _engine():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "CREATE TABLE symptoms (id INTEGER PRIMARY KEY, "
                "first_occurrence_date DATE NOT NULL, last_occurrence_date DATE)"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE symptom_occurrences (id INTEGER PRIMARY KEY, "
                "symptom_id INTEGER NOT NULL, occurrence_date DATE NOT NULL)"
            )
        )
        for symptom_id, (first, last, days) in BEFORE.items():
            conn.execute(
                sa.text("INSERT INTO symptoms VALUES (:id, :first, :last)"),
                {"id": symptom_id, "first": first, "last": last},
            )
            for day in days:
                conn.execute(
                    sa.text(
                        "INSERT INTO symptom_occurrences (symptom_id, occurrence_date)"
                        " VALUES (:id, :day)"
                    ),
                    {"id": symptom_id, "day": day},
                )
    return engine


def _stored(engine):
    with engine.connect() as conn:
        rows = conn.execute(sa.text("SELECT * FROM symptoms ORDER BY id")).all()
    return {symptom_id: (first, last) for symptom_id, first, last in rows}


def _original():
    return {key: (first, last) for key, (first, last, _) in BEFORE.items()}


def test_upgrade_corrects_only_what_is_wrong():
    engine = _engine()

    run_migration(engine, MIGRATION, "upgrade")

    assert _stored(engine) == AFTER
    with engine.connect() as conn:
        kept = conn.execute(
            sa.text("SELECT symptom_id FROM corrected_symptom_dates ORDER BY 1")
        ).scalars()
        assert list(kept) == [1, 2, 3]


def test_downgrade_restores_the_old_dates():
    engine = _engine()

    run_migration(engine, MIGRATION, "upgrade")
    run_migration(engine, MIGRATION, "downgrade")

    assert _stored(engine) == _original()
    assert "corrected_symptom_dates" not in sa.inspect(engine).get_table_names()


def test_downgrade_leaves_dates_changed_since_the_upgrade():
    engine = _engine()
    run_migration(engine, MIGRATION, "upgrade")
    edited = date(2022, 2, 2).isoformat()
    with engine.begin() as conn:
        conn.execute(
            sa.text("UPDATE symptoms SET first_occurrence_date = :day WHERE id = 1"),
            {"day": edited},
        )

    run_migration(engine, MIGRATION, "downgrade")

    assert _stored(engine)[1] == (edited, AFTER[1][1])
    assert _stored(engine)[2] == _original()[2]
