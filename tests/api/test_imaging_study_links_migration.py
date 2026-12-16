"""Upgrade/downgrade of the migration moving imaging study links into junction tables.

Runs the real migration functions against an in-memory SQLite database, checks the
new tables against the SQLAlchemy models, and checks that each study's procedure and
encounter survive the trip there and back.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.models.associations import (
    EncounterImagingStudy,
    ImagingStudyCondition,
    ImagingStudyProcedure,
)

MIGRATION_PATH = next(
    Path(__file__)
    .resolve()
    .parents[2]
    .glob(
        "alembic/migrations/versions/*_move_imaging_study_links_to_junction_tables.py"
    )
)

MODELS = [EncounterImagingStudy, ImagingStudyProcedure, ImagingStudyCondition]


def _load_migration():
    spec = importlib.util.spec_from_file_location("imaging_links_mig", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _engine_before_migration():
    """The parent tables, and imaging_studies with its two link columns."""
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for table in ("encounters", "procedures", "conditions"):
            conn.execute(sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
        conn.execute(
            sa.text(
                "CREATE TABLE imaging_studies ("
                "id INTEGER PRIMARY KEY, "
                "procedure_id INTEGER REFERENCES procedures(id), "
                "encounter_id INTEGER REFERENCES encounters(id))"
            )
        )
        conn.execute(
            sa.text(
                "CREATE INDEX idx_imaging_studies_procedure_id "
                "ON imaging_studies (procedure_id)"
            )
        )
        conn.execute(
            sa.text(
                "CREATE INDEX idx_imaging_studies_encounter_id "
                "ON imaging_studies (encounter_id)"
            )
        )
        conn.execute(sa.text("INSERT INTO procedures (id) VALUES (10)"))
        conn.execute(sa.text("INSERT INTO encounters (id) VALUES (20)"))
        conn.execute(
            sa.text(
                "INSERT INTO imaging_studies (id, procedure_id, encounter_id) "
                "VALUES (1, 10, 20), (2, NULL, NULL)"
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


def test_upgrade_matches_models():
    migration = _load_migration()
    engine = _engine_before_migration()

    _run(engine, migration.upgrade)
    inspector = sa.inspect(engine)

    for model in MODELS:
        table = model.__table__
        db_columns = {c["name"]: c for c in inspector.get_columns(table.name)}
        assert set(db_columns) == {c.name for c in table.columns}
        for column in table.columns:
            assert db_columns[column.name]["nullable"] == column.nullable

        assert {i["name"] for i in inspector.get_indexes(table.name)} == {
            i.name for i in table.indexes
        }
        assert {u["name"] for u in inspector.get_unique_constraints(table.name)} == {
            c.name for c in table.constraints if isinstance(c, sa.UniqueConstraint)
        }
        assert {
            (tuple(fk["constrained_columns"]), fk["referred_table"])
            for fk in inspector.get_foreign_keys(table.name)
        } == {((fk.parent.name,), fk.column.table.name) for fk in table.foreign_keys}

    study_columns = {c["name"] for c in inspector.get_columns("imaging_studies")}
    assert not study_columns & {"procedure_id", "encounter_id"}


def test_upgrade_moves_each_studys_links():
    migration = _load_migration()
    engine = _engine_before_migration()

    _run(engine, migration.upgrade)

    assert _rows(
        engine, "SELECT imaging_study_id, procedure_id FROM imaging_study_procedures"
    ) == [(1, 10)]
    assert _rows(
        engine, "SELECT imaging_study_id, encounter_id FROM encounter_imaging_studies"
    ) == [(1, 20)]
    assert _rows(engine, "SELECT COUNT(*) FROM imaging_study_conditions") == [(0,)]


def test_downgrade_restores_the_oldest_link_and_drops_the_tables():
    migration = _load_migration()
    engine = _engine_before_migration()
    _run(engine, migration.upgrade)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO procedures (id) VALUES (11)"))
        conn.execute(
            sa.text(
                "INSERT INTO imaging_study_procedures "
                "(imaging_study_id, procedure_id, created_at, updated_at) "
                "VALUES (1, 11, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )

    _run(engine, migration.downgrade)

    assert _rows(
        engine,
        "SELECT id, procedure_id, encounter_id FROM imaging_studies ORDER BY id",
    ) == [(1, 10, 20), (2, None, None)]
    remaining = set(sa.inspect(engine).get_table_names())
    assert not remaining & {model.__table__.name for model in MODELS}


def test_upgrade_after_downgrade_is_repeatable():
    migration = _load_migration()
    engine = _engine_before_migration()
    _run(engine, migration.upgrade)
    _run(engine, migration.downgrade)
    _run(engine, migration.upgrade)
    assert _rows(
        engine, "SELECT imaging_study_id, procedure_id FROM imaging_study_procedures"
    ) == [(1, 10)]
