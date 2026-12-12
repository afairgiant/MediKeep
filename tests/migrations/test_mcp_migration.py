"""Upgrade/downgrade of the MCP access and tokens migration."""

import sqlalchemy as sa

from tests.utils.migrations import run_migration

MIGRATION = "20261130_1000_b5d8e2f4a917_add_mcp_access_and_tokens.py"
MCP_TABLES = {"mcp_user_access", "mcp_tokens", "mcp_token_patients"}


def _engine_with_existing_tables():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE patients (id INTEGER PRIMARY KEY)"))
        conn.execute(
            sa.text(
                "CREATE TABLE activity_logs (id INTEGER PRIMARY KEY, "
                "action VARCHAR NOT NULL, description TEXT NOT NULL)"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO activity_logs (id, action, description) "
                "VALUES (1, 'viewed', 'kept')"
            )
        )
    return engine


def _foreign_keys(inspector, table):
    return {
        (tuple(fk["constrained_columns"]), fk["referred_table"]): fk["options"].get(
            "ondelete"
        )
        for fk in inspector.get_foreign_keys(table)
    }


def test_upgrade_adds_tables_and_actor_columns_and_downgrade_removes_them():
    engine = _engine_with_existing_tables()

    run_migration(engine, MIGRATION, "upgrade")

    inspector = sa.inspect(engine)
    assert MCP_TABLES <= set(inspector.get_table_names())
    assert _foreign_keys(inspector, "mcp_user_access") == {
        (("user_id",), "users"): "CASCADE",
        (("allowed_changed_by",), "users"): "SET NULL",
    }
    assert _foreign_keys(inspector, "mcp_tokens") == {
        (("user_id",), "users"): "CASCADE"
    }
    assert _foreign_keys(inspector, "mcp_token_patients") == {
        (("token_id",), "mcp_tokens"): "CASCADE",
        (("patient_id",), "patients"): "CASCADE",
    }
    assert {
        (tuple(u["column_names"]))
        for u in inspector.get_unique_constraints("mcp_tokens")
    } == {("token_hash",)}
    assert {c["name"] for c in inspector.get_columns("activity_logs")} >= {
        "actor_type",
        "mcp_token_id",
    }
    assert _foreign_keys(inspector, "activity_logs") == {
        (("mcp_token_id",), "mcp_tokens"): "SET NULL"
    }
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT description FROM activity_logs")).all() == [
            ("kept",)
        ]

    run_migration(engine, MIGRATION, "downgrade")

    inspector = sa.inspect(engine)
    assert not MCP_TABLES & set(inspector.get_table_names())
    columns = {c["name"] for c in inspector.get_columns("activity_logs")}
    assert not {"actor_type", "mcp_token_id"} & columns
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT description FROM activity_logs")).all() == [
            ("kept",)
        ]
