"""The migration that renames the MCP "encounters" access category to "visits".

Runs the real upgrade and downgrade against an in-memory SQLite database holding both
tables of stored scopes, because the normal suite builds its schema without migrations.
"""

import json

import sqlalchemy as sa

from tests.utils.migrations import run_migration

MIGRATION = "20261206_1100_e3a91c5d7b42_rename_encounters_mcp_scope_to_visits.py"

BEFORE = {
    1: {"patient": "read", "encounters": "write", "vitals": "read"},
    2: {"encounters": "read"},
    3: {},
    4: {"vitals": "write"},
    5: {"encounters": "write", "visits": "read"},
}


def _engine():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for table in ("mcp_user_access", "mcp_tokens"):
            conn.execute(
                sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, scopes JSON)")
            )
            for row_id, scopes in BEFORE.items():
                conn.execute(
                    sa.text(f"INSERT INTO {table} (id, scopes) VALUES (:id, :scopes)"),
                    {"id": row_id, "scopes": json.dumps(scopes)},
                )
    return engine


def _stored(engine, table):
    with engine.connect() as conn:
        rows = conn.execute(sa.text(f"SELECT id, scopes FROM {table}")).all()
    return {row_id: json.loads(scopes) for row_id, scopes in rows}


def test_upgrade_moves_each_grant_to_visits_in_both_tables():
    engine = _engine()

    run_migration(engine, MIGRATION, "upgrade")

    for table in ("mcp_user_access", "mcp_tokens"):
        stored = _stored(engine, table)
        assert stored[1] == {"patient": "read", "visits": "write", "vitals": "read"}
        assert stored[2] == {"visits": "read"}
        assert stored[3] == {}
        assert stored[4] == {"vitals": "write"}


def test_a_row_holding_both_names_keeps_the_new_names_level():
    engine = _engine()

    run_migration(engine, MIGRATION, "upgrade")

    assert _stored(engine, "mcp_user_access")[5] == {"visits": "read"}


def test_downgrade_restores_the_old_name_and_upgrade_is_repeatable():
    engine = _engine()

    run_migration(engine, MIGRATION, "upgrade")
    run_migration(engine, MIGRATION, "downgrade")

    for table in ("mcp_user_access", "mcp_tokens"):
        stored = _stored(engine, table)
        assert stored[1] == {"patient": "read", "encounters": "write", "vitals": "read"}
        assert stored[2] == {"encounters": "read"}
        assert stored[4] == {"vitals": "write"}

    run_migration(engine, MIGRATION, "upgrade")
    assert _stored(engine, "mcp_tokens")[2] == {"visits": "read"}
