"""The admin's instance-wide MCP settings: the switch and the longest token lifetime.

Each is stored in system_settings under its own key, outside PERSISTED_SETTINGS, so
the generic admin settings API never lists or changes them. They are managed only
through /api/v1/admin/mcp, which answers 404 while the feature flag is off.
"""

from sqlalchemy.orm import Session

from app.core.config import DEFAULT_MCP_TOKEN_MAX_DAYS, MAX_MCP_TOKEN_DAYS, settings
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.crud.system_setting import system_setting
from app.mcp.revocation import make_expiry_final

logger = get_logger(__name__, "security")

INSTANCE_SETTING_KEY = "mcp_enabled"
TOKEN_MAX_DAYS_SETTING_KEY = "mcp_token_max_days"


def is_instance_enabled() -> bool:
    """Whether MCP is available on this instance. Read on every request."""
    return settings.FEATURE_MCP_ENABLED and settings.MCP_INSTANCE_ENABLED


def set_instance_enabled(db: Session, enabled: bool) -> None:
    """Persist the switch and apply it to the running process immediately."""
    system_setting.set_setting(db, INSTANCE_SETTING_KEY, "true" if enabled else "false")
    settings.MCP_INSTANCE_ENABLED = enabled


def set_token_max_days(db: Session, days: int) -> None:
    """Persist the longest token lifetime and apply it immediately.

    It also applies to tokens that already exist (see
    mcp_token_service.effective_expiry), and one that it expires stays expired.
    """
    make_expiry_final(db, settings.MCP_TOKEN_MAX_DAYS, days)
    # Commits the tokens and the limit together
    system_setting.set_setting(db, TOKEN_MAX_DAYS_SETTING_KEY, str(days))
    settings.MCP_TOKEN_MAX_DAYS = days


def load_token_max_days(db: Session) -> None:
    """Apply the stored lifetime limit; the starting limit if none or unreadable."""
    stored = system_setting.get_setting(db, TOKEN_MAX_DAYS_SETTING_KEY)
    try:
        days = int(stored)
    except (TypeError, ValueError):
        days = DEFAULT_MCP_TOKEN_MAX_DAYS
    if not 1 <= days <= MAX_MCP_TOKEN_DAYS:
        days = DEFAULT_MCP_TOKEN_MAX_DAYS
    settings.MCP_TOKEN_MAX_DAYS = days


def sync_instance_state_at_startup(db: Session) -> None:
    """Load the stored settings, turning the switch off when the feature flag is off.

    Fails closed: with the flag off, a stored "on" is overwritten, so turning the
    flag back on later starts from a clean slate.
    """
    load_token_max_days(db)
    stored = system_setting.get_setting(db, INSTANCE_SETTING_KEY)
    stored_on = stored is not None and stored.strip().lower() == "true"

    if not settings.FEATURE_MCP_ENABLED:
        settings.MCP_INSTANCE_ENABLED = False
        if stored_on:
            system_setting.set_setting(db, INSTANCE_SETTING_KEY, "false")
            logger.warning(
                "MCP feature flag is off: instance switch turned off",
                extra={
                    LogFields.CATEGORY: "security",
                    LogFields.EVENT: "mcp_feature_disabled_reset",
                },
            )
        return

    settings.MCP_INSTANCE_ENABLED = stored_on
