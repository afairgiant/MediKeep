"""Rename the MCP "encounters" access category to "visits"

Revision ID: e3a91c5d7b42
Revises: af6cb4b15008
Create Date: 2026-12-06 11:00:00.000000

MCP names the category of visit records "visits", as the rest of the app does. Stored
access lists (each user's matrix and each token's scopes) are {category: level}, and
a category the server no longer knows is ignored, so every grant on "encounters"
would silently turn into no access. This moves those grants to the new name.
"""

import sqlalchemy as sa
from alembic import op

revision = "e3a91c5d7b42"
down_revision = "af6cb4b15008"
branch_labels = None
depends_on = None

TABLES = ("mcp_user_access", "mcp_tokens")


def _rename_scope(old: str, new: str) -> None:
    """Move each stored grant from one category name to another.

    If a row somehow holds both names, the new name's level stands and the old entry
    is dropped, so a rename never raises a level.
    """
    bind = op.get_bind()
    for name in TABLES:
        table = sa.table(
            name, sa.column("id", sa.Integer), sa.column("scopes", sa.JSON)
        )
        rows = bind.execute(sa.select(table.c.id, table.c.scopes)).all()
        for row_id, scopes in rows:
            if not isinstance(scopes, dict) or old not in scopes:
                continue
            renamed = {
                (new if key == old else key): value
                for key, value in scopes.items()
                if not (key == old and new in scopes)
            }
            bind.execute(
                sa.update(table).where(table.c.id == row_id).values(scopes=renamed)
            )


def upgrade() -> None:
    _rename_scope("encounters", "visits")


def downgrade() -> None:
    _rename_scope("visits", "encounters")
