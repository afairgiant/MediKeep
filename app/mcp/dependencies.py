"""FastAPI dependencies shared by the MCP REST routes."""

from fastapi import HTTPException, status

from app.core.config import settings


def require_mcp_feature() -> None:
    """MCP routes do not exist while the feature flag is off.

    List this before any authentication dependency, so unauthenticated,
    non-admin and admin callers all get the same 404 instead of a 401 or 403
    that would show the route exists.
    """
    if not settings.FEATURE_MCP_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="API endpoint not found"
        )
