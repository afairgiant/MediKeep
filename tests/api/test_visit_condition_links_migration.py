"""Upgrade/downgrade of the migration moving a visit's condition_id into its links.

Runs the real migration functions against an in-memory SQLite database holding the
schema as it was before: encounters with a condition_id column, and the existing
encounter_conditions table.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

MIGRATION_PATH = next(
    Path(__file__)
    .resolve()
    .parents[2]
    .glob("alembic/migrations/versions/*_move_visit_condition_into_links.py")
)

# visit id -> (its patient, its condition_id)
VISITS = {
    # Not linked yet, so linked
    1: (1, 10),
    # Already linked to the same condition, with a note that must be kept
    2: (1, 11),
    # No condition
    3: (1, None),
    # A condition of another patient: never linked
    4: (1, 12),
    # Another patient's own condition
    5: (2, 12),
    # Another visit naming the same condition as visit 1
    6: (1, 10),
    # Linked to another condition already, which stays its oldest link
    7: (1, 11),
}


def _load_migration():
    spec = importlib.util.spec_from_file_location("visit_condition_mig", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _engine_before_migration():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE patients (id INTEGER PRIMARY KEY)"))
        conn.execute(
            sa.text(
                "CREATE TABLE conditions (id INTEGER PRIMARY KEY, "
                "patient_id INTEGER REFERENCES patients(id))"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE encounters (id INTEGER PRIMARY KEY, "
                "patient_id INTEGER REFERENCES patients(id), "
                "condition_id INTEGER REFERENCES conditions(id))"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE encounter_conditions ("
                "id INTEGER PRIMARY KEY, "
                "encounter_id INTEGER NOT NULL REFERENCES encounters(id), "
                "condition_id INTEGER NOT NULL REFERENCES conditions(id), "
                "relevance_note VARCHAR, "
                "created_at DATETIME NOT NULL, "
                "updated_at DATETIME NOT NULL, "
                "CONSTRAINT uq_encounter_condition "
                "UNIQUE (encounter_id, condition_id))"
            )
        )
        conn.execute(sa.text("INSERT INTO patients (id) VALUES (1), (2)"))
        conn.execute(
            sa.text(
                "INSERT INTO conditions (id, patient_id) "
                "VALUES (10, 1), (11, 1), (12, 2)"
            )
        )
        for visit_id, (patient_id, condition_id) in VISITS.items():
            conn.execute(
                sa.text(
                    "INSERT INTO encounters (id, patient_id, condition_id) "
                    "VALUES (:id, :patient, :condition)"
                ),
                {"id": visit_id, "patient": patient_id, "condition": condition_id},
            )
        conn.execute(
            sa.text(
                "INSERT INTO encounter_conditions "
                "(id, encounter_id, condition_id, relevance_note, created_at, updated_at) "
                "VALUES (1, 2, 11, 'kept', '2026-01-01', '2026-01-01'), "
                "(2, 7, 10, NULL, '2026-01-01', '2026-01-01')"
            )
        )
    return engine


def _run(engine, fn):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            fn()


def _rows(engine, sql):
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(sa.text(sql))]


def _links(engine):
    return _rows(
        engine,
        "SELECT encounter_id, condition_id, relevance_note FROM encounter_conditions "
        "ORDER BY id",
    )


def test_upgrade_links_each_visits_condition_once_and_drops_the_column():
    engine = _engine_before_migration()

    _run(engine, _load_migration().upgrade)

    assert "condition_id" not in {
        c["name"] for c in sa.inspect(engine).get_columns("encounters")
    }
    # Existing links first and unchanged, then the copied ones in visit order
    assert _links(engine) == [
        (2, 11, "kept"),
        (7, 10, None),
        (1, 10, None),
        (5, 12, None),
        (6, 10, None),
        (7, 11, None),
    ]
    assert _rows(
        engine,
        "SELECT COUNT(*) FROM encounter_conditions "
        "WHERE created_at IS NULL OR updated_at IS NULL",
    ) == [(0,)]
    # The visits themselves are untouched
    assert _rows(engine, "SELECT id, patient_id FROM encounters ORDER BY id") == [
        (visit_id, patient_id) for visit_id, (patient_id, _) in VISITS.items()
    ]


def test_downgrade_puts_back_the_oldest_link_and_keeps_the_links():
    engine = _engine_before_migration()
    migration = _load_migration()
    _run(engine, migration.upgrade)
    links = _links(engine)

    _run(engine, migration.downgrade)

    assert _rows(engine, "SELECT id, condition_id FROM encounters ORDER BY id") == [
        (1, 10),
        (2, 11),
        (3, None),
        # Its condition belonged to another patient, so it was never linked
        (4, None),
        (5, 12),
        (6, 10),
        # Linked to 10 and then 11: the oldest is the one put back
        (7, 10),
    ]
    assert _links(engine) == links
    foreign_keys = sa.inspect(engine).get_foreign_keys("encounters")
    assert {
        (tuple(fk["constrained_columns"]), fk["referred_table"]) for fk in foreign_keys
    } >= {(("condition_id",), "conditions")}
