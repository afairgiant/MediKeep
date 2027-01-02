"""Activity-log entries for what agents do, attributed to the token that did it.

The token's name, prefix and client are copied onto the entry, because token rows are
purged some time after they end and the entry's link to the token is then cleared.
Read entries hold no record contents. A change is described as the same change made
in the web app is, which names the record (a visit's reason and day, say).
"""

from typing import Any, Optional

from sqlalchemy.orm import Session

from app.api.activity_logging import ActivityActor, log_crud_activity
from app.core.logging.constants import sanitize_log_input
from app.crud.activity_log import activity_log
from app.mcp.principal import McpPrincipal
from app.models.activity_log import ActionType, ActorType, AgentMetadata


class AuditFailed(RuntimeError):
    """The activity entry for an agent's change could not be written."""


def _agent_metadata(
    principal: McpPrincipal, tool: str, client_name: Optional[str]
) -> dict[str, Any]:
    return {
        "tool": tool,
        AgentMetadata.TOKEN_NAME: principal.token_name,
        AgentMetadata.TOKEN_PREFIX: principal.token_prefix,
        AgentMetadata.CLIENT: client_name,
    }


def _clean_user_agent(user_agent: Optional[str]) -> Optional[str]:
    return sanitize_log_input(user_agent) if user_agent else None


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
        metadata={**_agent_metadata(principal, tool, client_name), **(details or {})},
        ip_address=ip_address,
        user_agent=_clean_user_agent(user_agent),
        actor_type=ActorType.MCP,
        mcp_token_id=principal.token_id,
    )


def record_change(
    db: Session,
    principal: McpPrincipal,
    *,
    tool: str,
    action: str,
    entity_type: str,
    entity: Any,
    client_name: Optional[str],
    ip_address: Optional[str],
    user_agent: Optional[str],
    patient_id: Optional[int] = None,
    description: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
) -> None:
    """Add a CREATED or UPDATED entry for an agent's change to the write's transaction.

    patient_id is for an entity that has none of its own; description and details
    replace the entity's usual description and add to the entry's metadata, for a
    call that changed several rows with one entry.

    Raises:
        AuditFailed: the entry could not be written. The caller rolls back the
            change, so no agent change is ever saved without its entry.
    """
    written = log_crud_activity(
        db,
        action=action,
        entity_type=entity_type,
        entity_obj=entity,
        user_id=principal.user_id,
        description=description,
        metadata=details,
        commit=False,
        patient_id=patient_id,
        actor=ActivityActor(
            actor_type=ActorType.MCP,
            mcp_token_id=principal.token_id,
            ip_address=ip_address,
            user_agent=_clean_user_agent(user_agent),
            metadata=_agent_metadata(principal, tool, client_name),
        ),
    )
    if not written:
        raise AuditFailed(f"No activity entry for {action} {entity_type}")
