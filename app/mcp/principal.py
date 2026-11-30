"""Who an authenticated MCP request acts for, and with what access."""

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from app.mcp.scopes import AccessLevel


@dataclass(frozen=True)
class McpPrincipal:
    """An agent acting for user_id through one token, computed afresh for each request."""

    user_id: int
    token_id: int
    token_name: str
    token_prefix: str
    expires_at: datetime
    # Token scopes intersected with the user's access matrix, as of this request
    scopes: Mapping[str, AccessLevel]
    # The token's patients that the user still owns
    patient_ids: tuple[int, ...]
