"""The imaging study source file migration: an empty column that clears with its file."""

from sqlalchemy import create_engine, inspect

from tests.utils.migrations import run_migration, table_columns

MIGRATION = "20261208_1000_5b9e3c1d7a24_add_source_file_to_imaging_studies.py"


def _engine():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE entity_files (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql(
            "CREATE TABLE imaging_studies "
            "(id INTEGER PRIMARY KEY, study_description VARCHAR)"
        )
        conn.exec_driver_sql("INSERT INTO entity_files VALUES (5)")
        conn.exec_driver_sql("INSERT INTO imaging_studies VALUES (1, 'CT CHEST')")
    return engine


def test_upgrade_adds_an_empty_source_that_clears_with_its_file():
    engine = _engine()

    run_migration(engine, MIGRATION, "upgrade")

    assert table_columns(engine, "imaging_studies")["source_file_id"]["nullable"]
    assert "idx_imaging_studies_source_file_id" in {
        index["name"] for index in inspect(engine).get_indexes("imaging_studies")
    }
    with engine.begin() as conn:
        assert (
            conn.exec_driver_sql("SELECT source_file_id FROM imaging_studies").scalar()
            is None
        )
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.exec_driver_sql("UPDATE imaging_studies SET source_file_id = 5")
        conn.exec_driver_sql("DELETE FROM entity_files WHERE id = 5")
        assert (
            conn.exec_driver_sql("SELECT source_file_id FROM imaging_studies").scalar()
            is None
        )
    engine.dispose()


def test_downgrade_removes_the_column():
    engine = _engine()
    run_migration(engine, MIGRATION, "upgrade")

    run_migration(engine, MIGRATION, "downgrade")

    assert "source_file_id" not in table_columns(engine, "imaging_studies")
    assert table_columns(engine, "imaging_studies")["study_description"]
    engine.dispose()
