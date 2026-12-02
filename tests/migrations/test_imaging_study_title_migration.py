"""The imaging study title migration: upgrade keeps existing rows, downgrade removes the column."""

from sqlalchemy import create_engine

from tests.utils.migrations import run_migration, table_columns

MIGRATION = "20261201_1200_c4d81f6a2e95_add_title_to_imaging_studies.py"


def test_upgrade_adds_an_empty_title_and_downgrade_removes_it():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE imaging_studies "
            "(id INTEGER PRIMARY KEY, study_description VARCHAR)"
        )
        conn.exec_driver_sql("INSERT INTO imaging_studies VALUES (1, 'CT CHEST')")

    run_migration(engine, MIGRATION, "upgrade")

    assert table_columns(engine, "imaging_studies")["title"]["nullable"]
    with engine.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT study_description, title FROM imaging_studies"
        ).one()
    assert tuple(row) == ("CT CHEST", None)

    run_migration(engine, MIGRATION, "downgrade")

    assert "title" not in table_columns(engine, "imaging_studies")
    engine.dispose()
