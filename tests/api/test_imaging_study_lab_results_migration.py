"""Upgrade/downgrade of the migration adding the imaging study - lab result link table."""

import sqlalchemy as sa

from app.models.associations import ImagingStudyLabResult
from tests.utils.migrations import run_migration, table_columns

MIGRATION = "20261220_1200_7c2e9a4f1b53_add_imaging_study_lab_results.py"
TABLE = ImagingStudyLabResult.__table__


def _engine_before_migration():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for table in ("imaging_studies", "lab_results"):
            conn.execute(sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
    return engine


def _tables(engine):
    return set(sa.inspect(engine).get_table_names())


def test_upgrade_matches_model():
    engine = _engine_before_migration()

    run_migration(engine, MIGRATION, "upgrade")
    inspector = sa.inspect(engine)

    db_columns = table_columns(engine, TABLE.name)
    assert set(db_columns) == {c.name for c in TABLE.columns}
    for column in TABLE.columns:
        assert db_columns[column.name]["nullable"] == column.nullable
    assert {i["name"] for i in inspector.get_indexes(TABLE.name)} == {
        i.name for i in TABLE.indexes
    }
    assert {u["name"] for u in inspector.get_unique_constraints(TABLE.name)} == {
        c.name for c in TABLE.constraints if isinstance(c, sa.UniqueConstraint)
    }
    assert {
        (tuple(fk["constrained_columns"]), fk["referred_table"])
        for fk in inspector.get_foreign_keys(TABLE.name)
    } == {((fk.parent.name,), fk.column.table.name) for fk in TABLE.foreign_keys}


def test_downgrade_drops_the_table_and_upgrade_repeats():
    engine = _engine_before_migration()

    run_migration(engine, MIGRATION, "upgrade")
    run_migration(engine, MIGRATION, "downgrade")
    assert TABLE.name not in _tables(engine)

    run_migration(engine, MIGRATION, "upgrade")
    assert TABLE.name in _tables(engine)
