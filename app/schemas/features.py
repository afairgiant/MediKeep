"""Schema for the deployment feature flags the UI reads."""

from pydantic import BaseModel


class FeatureFlags(BaseModel):
    """Booleans only: nothing else about the deployment is exposed here."""

    mcp: bool
