"""Schemas for the MCP admin and user APIs."""

import unicodedata
from datetime import datetime
from typing import Literal, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_serializer,
    field_validator,
    model_validator,
)

from app.core.config import MAX_MCP_TOKEN_DAYS
from app.schemas.vitals import serialize_datetime_utc
from app.services.mcp_token_service import NAME_MAX_LENGTH

# More entries than there are categories is never a real request
_MAX_SCOPE_ENTRIES = 40
_MAX_TOKEN_PATIENTS = 50
_MAX_BULK_USERS = 1000


class McpAdminStatus(BaseModel):
    """What Admin > Tools > MCP shows."""

    instance_enabled: bool
    # The longest token lifetime allowed now, and the most an admin can set
    token_max_days: int
    token_max_days_limit: int


class McpTokenLifetimeUpdate(BaseModel):
    """Set the longest token lifetime. Applies to existing tokens too."""

    model_config = ConfigDict(extra="forbid")

    max_days: StrictInt = Field(..., ge=1, le=MAX_MCP_TOKEN_DAYS)


class McpInstanceUpdate(BaseModel):
    """Turn MCP on or off for the whole instance."""

    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool


# ---------------------------------------------------------------------------
# The signed-in user's own MCP settings (/users/me/mcp)
# ---------------------------------------------------------------------------


class McpReauth(BaseModel):
    """Proof of identity for changes that widen access.

    Accounts with a password give it (and a code when two-factor is on); accounts
    without one, or under SSO-only mode, must have signed in within the last minutes.
    """

    model_config = ConfigDict(extra="forbid")

    current_password: Optional[str] = Field(None, min_length=1, max_length=256)
    code: Optional[str] = Field(None, min_length=1, max_length=32)


class McpCategoryLevels(BaseModel):
    category: str
    levels: list[str]


class McpReauthRequirement(BaseModel):
    """What the UI must ask for before a change that widens access."""

    method: Literal["password", "recent_sign_in"]
    code_required: bool


class McpUserStatus(BaseModel):
    instance_enabled: bool
    allowed: bool
    enabled: bool
    access: dict[str, str]
    catalog: list[McpCategoryLevels]
    reauth: McpReauthRequirement
    # Why access was last taken away without the user doing it, and when
    notice: Optional[str] = None
    notice_at: Optional[datetime] = None
    default_token_days: int
    max_token_days: int

    # Stored values are naive UTC; without the offset a browser reads local time
    @field_serializer("notice_at")
    def notice_at_utc(self, value: Optional[datetime]) -> Optional[str]:
        return serialize_datetime_utc(value)


class McpEnabledUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool


class McpAccessUpdate(McpReauth):
    """The whole access matrix; categories left out are set to none."""

    access: dict[str, str] = Field(..., max_length=_MAX_SCOPE_ENTRIES)


class McpTokenCreate(McpReauth):
    name: str = Field(..., min_length=1, max_length=NAME_MAX_LENGTH)
    # Defaults to DEFAULT_TOKEN_DAYS
    expires_in_days: Optional[StrictInt] = Field(None, ge=1)
    patient_ids: list[StrictInt] = Field(
        ..., min_length=1, max_length=_MAX_TOKEN_PATIENTS
    )
    # Defaults to the user's whole access matrix; may only be narrower
    scopes: Optional[dict[str, str]] = Field(None, max_length=_MAX_SCOPE_ENTRIES)

    @field_validator("name")
    @classmethod
    def no_control_characters(cls, v: str) -> str:
        if any(unicodedata.category(ch).startswith("C") for ch in v):
            raise ValueError("must not contain control characters")
        if not v.strip():
            raise ValueError("must not be blank")
        return v.strip()


class McpTokenOut(BaseModel):
    """A token as its owner sees it; the secret is never shown again."""

    id: int
    name: str
    token_prefix: str
    scopes: dict[str, str]
    patient_ids: list[int]
    created_at: datetime
    expires_at: datetime
    last_used_at: Optional[datetime] = None
    last_client_name: Optional[str] = None

    @field_serializer("created_at", "expires_at", "last_used_at")
    def times_utc(self, value: Optional[datetime]) -> Optional[str]:
        return serialize_datetime_utc(value)


class McpTokenCreated(BaseModel):
    token: McpTokenOut
    # Shown once; only its hash is stored
    secret: str


# ---------------------------------------------------------------------------
# Administrators (/admin/mcp)
# ---------------------------------------------------------------------------


class McpAdminUserRow(BaseModel):
    id: int
    username: str
    full_name: Optional[str] = None
    allowed: bool
    enabled: bool
    active_tokens: int


class McpAdminUserList(BaseModel):
    items: list[McpAdminUserRow]
    total: int
    page: int
    per_page: int


class McpAdminTokenOut(BaseModel):
    """A token as an administrator sees it: no secret, scopes or patients."""

    id: int
    name: str
    token_prefix: str
    created_at: datetime
    expires_at: datetime
    last_used_at: Optional[datetime] = None
    last_client_name: Optional[str] = None

    @field_serializer("created_at", "expires_at", "last_used_at")
    def times_utc(self, value: Optional[datetime]) -> Optional[str]:
        return serialize_datetime_utc(value)


class McpAdminUserDetail(BaseModel):
    id: int
    username: str
    full_name: Optional[str] = None
    allowed: bool
    allowed_changed_by: Optional[str] = None
    allowed_changed_at: Optional[datetime] = None
    enabled: bool
    tokens: list[McpAdminTokenOut]

    @field_serializer("allowed_changed_at")
    def allowed_changed_at_utc(self, value: Optional[datetime]) -> Optional[str]:
        return serialize_datetime_utc(value)


class McpAllowedUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: StrictBool


class McpBulkTarget(BaseModel):
    """Either some users by id, or all: every user that exists at that moment."""

    model_config = ConfigDict(extra="forbid")

    user_ids: Optional[list[StrictInt]] = Field(
        None, min_length=1, max_length=_MAX_BULK_USERS
    )
    all: StrictBool = False

    @model_validator(mode="after")
    def exactly_one_target(self) -> "McpBulkTarget":
        if self.all == (self.user_ids is not None):
            raise ValueError("give either user_ids or all: true")
        return self

    @property
    def target(self) -> Optional[list[int]]:
        """The user ids, or None for every user."""
        return None if self.all else list(dict.fromkeys(self.user_ids or []))


class McpBulkResult(BaseModel):
    users: int
    tokens_revoked: int
