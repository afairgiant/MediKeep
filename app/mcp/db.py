"""Database sessions for the MCP gateway and tools.

They run outside FastAPI's dependency injection, so they open their own sessions
here; tests point session_factory at the test database.
"""

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.database.database import SessionLocal

session_factory: sessionmaker = SessionLocal


@contextmanager
def mcp_session() -> Iterator[Session]:
    """A session for one unit of MCP work; rolled back unless the work committed."""
    db = session_factory()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


def mcp_engine() -> Engine:
    """The engine the MCP sessions use."""
    probe = session_factory()
    try:
        return probe.get_bind()
    finally:
        probe.close()


@contextmanager
def mcp_write_session() -> Iterator[Session]:
    """A session whose work lands as one transaction, or not at all.

    The CRUD layer commits as it goes. In this session each of its commits only
    releases a savepoint inside one outer transaction, which is committed when the
    block ends normally and rolled back when it raises. A record and the activity
    entry for it are therefore saved together, and a failure part-way saves nothing.
    """
    with mcp_engine().connect() as connection:
        transaction = connection.begin()
        if connection.dialect.name == "sqlite":
            # pysqlite starts a transaction only before a write, so the first
            # SAVEPOINT would start one and its RELEASE would commit it
            if not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql("BEGIN")
        db = session_factory(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield db
            db.flush()
            transaction.commit()
        except BaseException:
            transaction.rollback()
            raise
        finally:
            db.close()
