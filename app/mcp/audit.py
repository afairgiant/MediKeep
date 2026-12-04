"""Activity-log entries for what agents do, attributed to the token that did it.

The token's name, prefix and client are copied onto the entry, because token rows are
purged some time after they end and the entry's link to the token is then cleared.
Entries never hold record contents.
"""

from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.logging.constants import sanitize_log_input
from app.crud.activity_log import activity_log
from app.mcp.principal import McpPrincipal
from app.models.activity_log import ActionType, ActorType, AgentMetadata


def record_tool_use(
    db: Session,
    principal: McpPrincipal,
    *,
    tool: str,
    entity_type: str,
    description: str,
    client_name: Optional[str],
    ip_address: Optional[str],
    user_agent: Optional[str],
    details: Optional[dict[str, Any]] = None,
    patient_id: Optional[int] = None,
    entity_id: Optional[int] = None,
) -> None:
    """Write a VIEWED entry for a read tool call and commit it.

    patient_id and entity_id are for reads that succeeded: a call that was denied, or
    that named a patient the token cannot reach, must not be tied to a patient.
    """
    activity_log.log_activity(
        db,
        action=ActionType.VIEWED,
        entity_type=entity_type,
        description=description,
        user_id=principal.user_id,
        patient_id=patient_id,
        entity_id=entity_id,
        metadata={
            "tool": tool,
            AgentMetadata.TOKEN_NAME: principal.token_name,
            AgentMetadata.TOKEN_PREFIX: principal.token_prefix,
            AgentMetadata.CLIENT: client_name,
            **(details or {}),
        },
        ip_address=ip_address,
        user_agent=sanitize_log_input(user_agent) if user_agent else None,
        actor_type=ActorType.MCP,
        mcp_token_id=principal.token_id,
    )
