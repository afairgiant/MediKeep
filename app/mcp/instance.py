"""The admin's instance-wide MCP switch.

Stored in system_settings under its own key, outside PERSISTED_SETTINGS, so the
generic admin settings API never lists or changes it. It is managed only through
/api/v1/admin/mcp, which answers 404 while the feature flag is off.
"""

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.crud.system_setting import system_setting

logger = get_logger(__name__, "security")

INSTANCE_SETTING_KEY = "mcp_enabled"


def is_instance_enabled() -> bool:
    """Whether MCP is available on this instance. Read on every request."""
    return settings.FEATURE_MCP_ENABLED and settings.MCP_INSTANCE_ENABLED


def set_instance_enabled(db: Session, enabled: bool) -> None:
    """Persist the switch and apply it to the running process immediately."""
    system_setting.set_setting(db, INSTANCE_SETTING_KEY, "true" if enabled else "false")
    settings.MCP_INSTANCE_ENABLED = enabled


def sync_instance_state_at_startup(db: Session) -> None:
    """Load the stored switch, or turn it off when the feature flag is off.

    Fails closed: with the flag off, a stored "on" is overwritten, so turning the
    flag back on later starts from a clean slate.
    """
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
