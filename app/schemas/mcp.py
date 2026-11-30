"""Schemas for the MCP admin and user APIs."""

from pydantic import BaseModel, ConfigDict, StrictBool


class McpAdminStatus(BaseModel):
    """What Admin > Tools > MCP shows."""

    instance_enabled: bool


class McpInstanceUpdate(BaseModel):
    """Turn MCP on or off for the whole instance."""

    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool
