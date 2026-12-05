"""Database sessions for the MCP gateway and tools.

They run outside FastAPI's dependency injection, so they open their own sessions
here; tests point session_factory at the test database.
"""

from contextlib import contextmanager
from typing import Callable, Iterator

from sqlalchemy.orm import Session

from app.core.database.database import SessionLocal

session_factory: Callable[[], Session] = SessionLocal


@contextmanager
def mcp_session() -> Iterator[Session]:
    """A session for one unit of MCP work; rolled back unless the work committed."""
    db = session_factory()
    try:
        yield db
    finally:
        db.rollback()
        db.close()
