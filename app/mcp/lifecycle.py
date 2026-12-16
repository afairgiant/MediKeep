"""Ending MCP access server-wide: the kill switch, and revoking tokens after a restore.

Kill switch: a startup with FEATURE_MCP_ENABLED off revokes every token and turns the
instance switch off. The administrator's per-user allow and each user's switch and
access matrix are kept, so with the flag back on users need only new tokens.

After a restore every token is revoked, because a restored one may have been revoked
or may have expired after the backup was made. Every other MCP setting is restored
data like any other.

Both return the users whose active tokens were revoked, so the caller can notify them.
"""

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.events import publish_in_background
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.crud.system_setting import system_setting
from app.events.security_events import McpAccessResetEvent
from app.mcp.instance import INSTANCE_SETTING_KEY, load_instance_state
from app.mcp.revocation import RevokeReason
from app.services.mcp_access_service import BulkResult, Notice, revoke_every_token

logger = get_logger(__name__, "security")

# Committed on its own by a startup with the flag off, before the kill switch runs,
# and cleared in the kill switch's own commit. If that fails, the next startup (flag
# on or off), or an administrator turning MCP on, applies it before MCP can be used.
KILL_SWITCH_PENDING_KEY = "mcp_kill_switch_pending"


def _log_revoked(result: BulkResult, reason: str) -> None:
    if not result.tokens_revoked and not result.affected_user_ids:
        return
    # The counts go in the message: the log file keeps only listed extra fields
    logger.warning(
        f"Every MCP token revoked ({reason}): {result.tokens_revoked} tokens, "
        f"{len(result.affected_user_ids)} users notified",
        extra={
            LogFields.CATEGORY: "security",
            LogFields.EVENT: "mcp_all_tokens_revoked",
            "reason": reason,
            "tokens_revoked": result.tokens_revoked,
            "users_affected": len(result.affected_user_ids),
        },
    )


def is_kill_switch_pending(db: Session) -> bool:
    return system_setting.get_setting(db, KILL_SWITCH_PENDING_KEY) == "true"


def apply_pending_kill_switch(db: Session) -> tuple[int, ...]:
    """If the kill switch is pending, revoke every token and turn the instance off.

    Users' MCP settings are kept. The marker is cleared in the same commit, so a
    failure leaves it pending. Returns the users whose active tokens were revoked.
    """
    if not is_kill_switch_pending(db):
        return ()
    try:
        result = revoke_every_token(
            db, RevokeReason.FEATURE_DISABLED, Notice.FEATURE_DISABLED
        )
        system_setting.set_setting(db, INSTANCE_SETTING_KEY, "false", commit=False)
        system_setting.delete_setting(db, KILL_SWITCH_PENDING_KEY, commit=False)
        db.commit()
    except Exception:
        db.rollback()
        raise
    settings.MCP_INSTANCE_ENABLED = False
    _log_revoked(result, RevokeReason.FEATURE_DISABLED)
    return result.affected_user_ids


def sync_at_startup(db: Session) -> tuple[int, ...]:
    """Apply the kill switch when the feature flag is off, then load the MCP settings.

    The marker is committed before anything else, so a kill switch that fails is
    applied later rather than forgotten. Idempotent: a second run with the flag still
    off changes nothing.
    """
    if not settings.FEATURE_MCP_ENABLED:
        system_setting.set_setting(db, KILL_SWITCH_PENDING_KEY, "true")
    affected = apply_pending_kill_switch(db)
    load_instance_state(db)
    return affected


def revoke_after_restore(db: Session) -> tuple[int, ...]:
    """Revoke every token in a restored database, then load its MCP settings.

    A restored token may have been revoked or may have expired after the backup was
    made, so none survives. The other settings are loaded as at startup, so the
    feature flag still applies. MCP is off in this process until the tokens are
    revoked, so a failure leaves it off.
    """
    settings.MCP_INSTANCE_ENABLED = False
    try:
        result = revoke_every_token(db, RevokeReason.RESTORE, Notice.RESTORE)
        # Every token is revoked here, so a restored marker would only turn MCP off
        system_setting.delete_setting(db, KILL_SWITCH_PENDING_KEY, commit=False)
        db.commit()
    except Exception:
        db.rollback()
        raise
    load_instance_state(db)
    _log_revoked(result, RevokeReason.RESTORE)
    return result.affected_user_ids


def notify_reset(user_ids: tuple[int, ...], reason: str) -> None:
    """Tell each user that their MCP tokens were revoked, without waiting for delivery.

    Call from async code on the app's event loop.
    """
    for user_id in user_ids:
        publish_in_background(McpAccessResetEvent(user_id=user_id, reason=reason))
