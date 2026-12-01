"""Resetting all MCP access: at startup with the feature flag off, and after a restore.

The reset revokes every token, turns the instance switch off and puts every user's
access back to the defaults (not allowed, switched off, all-None matrix). It returns
the users who had MCP on or held an active token, so the caller can notify them.
"""

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.events import publish_in_background
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.events.security_events import McpAccessResetEvent
from app.mcp.instance import (
    load_token_max_days,
    set_instance_enabled,
    sync_instance_state_at_startup,
)
from app.mcp.revocation import RevokeReason
from app.services.mcp_access_service import Notice, reset_all

logger = get_logger(__name__, "security")


def _reset(db: Session, reason: str, notice: str) -> tuple[int, ...]:
    result = reset_all(db, reason, notice)
    if result.tokens_revoked or result.affected_user_ids:
        logger.warning(
            "MCP access reset: every token revoked and every user's access cleared",
            extra={
                LogFields.CATEGORY: "security",
                LogFields.EVENT: "mcp_access_reset",
                "reason": reason,
                "tokens_revoked": result.tokens_revoked,
                "users_affected": len(result.affected_user_ids),
            },
        )
    return result.affected_user_ids


def sync_at_startup(db: Session) -> tuple[int, ...]:
    """Load the instance switch; with the feature flag off, also reset all MCP access.

    Idempotent: a second run with the flag still off changes nothing.
    """
    sync_instance_state_at_startup(db)
    if settings.FEATURE_MCP_ENABLED:
        return ()
    return _reset(db, RevokeReason.FEATURE_DISABLED, Notice.FEATURE_DISABLED)


def reset_after_restore(db: Session) -> tuple[int, ...]:
    """Reset all MCP access after a database restore, whatever the feature flag.

    A restored database could otherwise bring back revoked tokens or a switched-on
    instance. The running process is switched off first, so a failure leaves MCP off.
    """
    settings.MCP_INSTANCE_ENABLED = False
    set_instance_enabled(db, False)
    load_token_max_days(db)  # the restored database has its own
    return _reset(db, RevokeReason.RESTORE, Notice.RESTORE)


def notify_reset(user_ids: tuple[int, ...], reason: str) -> None:
    """Tell each user that MCP access was reset, without waiting for delivery.

    Call from async code on the app's event loop.
    """
    for user_id in user_ids:
        publish_in_background(McpAccessResetEvent(user_id=user_id, reason=reason))
