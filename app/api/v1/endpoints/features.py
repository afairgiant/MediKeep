"""Deployment feature flags, so the UI can hide features that are not enabled."""

from fastapi import APIRouter, Depends

from app.api import deps
from app.core.config import settings
from app.schemas.features import FeatureFlags

router = APIRouter()


@router.get(
    "", response_model=FeatureFlags, dependencies=[Depends(deps.get_current_user)]
)
def get_feature_flags() -> FeatureFlags:
    """Which optional features this deployment has turned on."""
    return FeatureFlags(mcp=settings.FEATURE_MCP_ENABLED)
