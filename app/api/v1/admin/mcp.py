"""Admin API for MCP: the instance-wide switch.

Registered on api_router, not inside app.api.v1.admin.router: that router runs
get_current_admin_user before anything else, and the feature-flag check must come
first so callers cannot tell the route exists while the flag is off.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin_user, get_db
from app.core.config import settings
from app.core.logging.config import get_logger
from app.core.logging.helpers import log_endpoint_error, log_security_event
from app.mcp.dependencies import require_mcp_feature
from app.mcp.instance import set_instance_enabled
from app.models.models import User
from app.schemas.mcp import McpAdminStatus, McpInstanceUpdate

logger = get_logger(__name__, "security")

router = APIRouter(dependencies=[Depends(require_mcp_feature)])


@router.get(
    "",
    response_model=McpAdminStatus,
    dependencies=[Depends(get_current_admin_user)],
)
def get_mcp_admin_status() -> McpAdminStatus:
    """The instance switch's current state."""
    return McpAdminStatus(instance_enabled=settings.MCP_INSTANCE_ENABLED)


@router.put("/instance", response_model=McpAdminStatus)
def set_mcp_instance(
    update: McpInstanceUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
) -> McpAdminStatus:
    """Turn MCP on or off for the whole instance. Takes effect immediately."""
    try:
        set_instance_enabled(db, update.enabled)
    except Exception as exc:
        log_endpoint_error(
            logger,
            request,
            "Failed to update the MCP instance switch",
            exc,
            user_id=current_user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update the MCP setting",
        ) from exc

    log_security_event(
        logger,
        "mcp_instance_toggled",
        request,
        f"MCP turned {'on' if update.enabled else 'off'} for this instance",
        user_id=current_user.id,
        username=current_user.username,
        enabled=update.enabled,
    )
    return McpAdminStatus(instance_enabled=settings.MCP_INSTANCE_ENABLED)
