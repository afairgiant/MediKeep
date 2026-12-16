"""
Pydantic schemas for notification framework
"""

import re
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.core.config import settings
from app.core.utils.url_security import validate_integration_url


def _validate_url_protocol(
    url: str, allowed_protocols: tuple = ("http://", "https://")
) -> str:
    """Validate that URL starts with an allowed protocol."""
    url = url.strip().rstrip("/")
    if not any(url.startswith(p) for p in allowed_protocols):
        protocols = " or ".join(allowed_protocols)
        raise ValueError(f"URL must start with {protocols}")
    return url


def _validate_channel_url(url: str) -> str:
    """Protocol check plus the integration address rules; unresolved hosts pass here."""
    url = _validate_url_protocol(url)
    validate_integration_url(
        url,
        allow_private=settings.ALLOW_PRIVATE_INTEGRATION_URLS,
        allow_unresolved=True,
    )
    return url


def smtp_host_url(host: str) -> str:
    """The SMTP host as a URL, so it can go through the integration address rules."""
    # Bare IPv6 literals need brackets to parse as a URL host
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"smtp://{host}"


class ChannelType(str, Enum):
    """Supported notification channel types"""

    DISCORD = "discord"
    EMAIL = "email"
    GOTIFY = "gotify"
    NTFY = "ntfy"
    WEBHOOK = "webhook"


class EventType(str, Enum):
    """Supported notification event types"""

    # Backup events
    BACKUP_COMPLETED = "backup_completed"
    BACKUP_FAILED = "backup_failed"

    # Sharing/collaboration events
    INVITATION_RECEIVED = "invitation_received"
    INVITATION_ACCEPTED = "invitation_accepted"
    SHARE_REVOKED = "share_revoked"

    # Security events
    PASSWORD_CHANGED = "password_changed"
    TWO_FACTOR_DISABLED = "two_factor_disabled"
    BACKUP_CODE_USED = "backup_code_used"
    SESSIONS_REVOKED = "sessions_revoked"
    TWO_FACTOR_FAILURES = "two_factor_failures"
    MCP_TOKEN_CREATED = "mcp_token_created"
    MCP_ACCESS_REVOKED_BY_ADMIN = "mcp_access_revoked_by_admin"
    MCP_ACCESS_RESET = "mcp_access_reset"

    # Medical events
    MEDICATION_REMINDER_DUE = "medication_reminder_due"
    VISIT_REMINDER_DUE = "visit_reminder_due"


class NotificationStatus(str, Enum):
    """Notification delivery status"""

    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


# ============================================================================
# Channel Configuration Schemas
# ============================================================================


class DiscordChannelConfig(BaseModel):
    """Configuration for Discord webhook notifications"""

    webhook_url: str = Field(..., description="Discord webhook URL")

    @field_validator("webhook_url")
    @classmethod
    def validate_webhook_url(cls, v):
        v = v.strip()
        valid_prefixes = (
            "https://discord.com/api/webhooks/",
            "https://discordapp.com/api/webhooks/",
        )
        if not v.startswith(valid_prefixes):
            raise ValueError("Invalid Discord webhook URL format")
        return v


class EmailChannelConfig(BaseModel):
    """Configuration for SMTP email notifications"""

    smtp_host: str = Field(..., description="SMTP server hostname")
    smtp_port: int = Field(587, ge=1, le=65535, description="SMTP port")
    smtp_user: str = Field(..., description="SMTP username")
    smtp_password: str = Field(..., description="SMTP password")
    from_email: str = Field(..., description="Sender email address")
    to_email: str = Field(..., description="Recipient email address")
    use_tls: bool = Field(True, description="Use TLS encryption")

    @field_validator("smtp_host")
    @classmethod
    def validate_smtp_host(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("SMTP host cannot be empty")
        validate_integration_url(
            smtp_host_url(v),
            allow_private=settings.ALLOW_PRIVATE_INTEGRATION_URLS,
            allow_unresolved=True,
        )
        return v

    @field_validator("from_email", "to_email")
    @classmethod
    def validate_email(cls, v):
        v = v.strip()
        if "@" not in v or "." not in v:
            raise ValueError("Invalid email format")
        return v


class GotifyChannelConfig(BaseModel):
    """Configuration for Gotify push notifications"""

    server_url: str = Field(..., description="Gotify server URL")
    app_token: str = Field(..., description="Gotify application token")
    priority: int = Field(5, ge=0, le=10, description="Notification priority (0-10)")

    @field_validator("server_url")
    @classmethod
    def validate_server_url(cls, v):
        return _validate_channel_url(v)

    @field_validator("app_token")
    @classmethod
    def validate_app_token(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("App token cannot be empty")
        return v


_NTFY_TOPIC_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


class NtfyChannelConfig(BaseModel):
    """Configuration for ntfy push notifications"""

    server_url: str = Field("https://ntfy.sh", description="ntfy server URL")
    topic: str = Field(..., description="ntfy topic name")
    auth_token: Optional[str] = Field(
        None, description="Bearer token for protected topics"
    )
    priority: Optional[int] = Field(
        None, ge=1, le=5, description="Notification priority (1-5)"
    )

    @field_validator("server_url")
    @classmethod
    def validate_server_url(cls, v):
        return _validate_channel_url(v)

    @field_validator("topic")
    @classmethod
    def validate_topic(cls, v):
        # ntfy topics: letters, digits, underscore, dash; 1-64 chars.
        # Interpolated into the Apprise URL path, so reserved URL chars would silently misroute.
        v = v.strip()
        if not v:
            raise ValueError("Topic cannot be empty")
        if len(v) > 64:
            raise ValueError("Topic cannot exceed 64 characters")
        if not _NTFY_TOPIC_PATTERN.match(v):
            raise ValueError(
                "Topic may only contain letters, digits, underscores, and dashes"
            )
        return v


class WebhookChannelConfig(BaseModel):
    """Configuration for generic webhook notifications"""

    url: str = Field(..., description="Webhook URL")
    method: str = Field("POST", description="HTTP method (GET or POST)")
    headers: Optional[Dict[str, str]] = Field(None, description="Custom headers")
    auth_token: Optional[str] = Field(None, description="Authorization token")

    @field_validator("url")
    @classmethod
    def validate_url(cls, v):
        return _validate_channel_url(v)

    @field_validator("method")
    @classmethod
    def validate_method(cls, v):
        v = v.upper()
        if v not in ("GET", "POST"):
            raise ValueError("Method must be GET or POST")
        return v


CHANNEL_CONFIG_SCHEMAS = {
    ChannelType.DISCORD: DiscordChannelConfig,
    ChannelType.EMAIL: EmailChannelConfig,
    ChannelType.GOTIFY: GotifyChannelConfig,
    ChannelType.NTFY: NtfyChannelConfig,
    ChannelType.WEBHOOK: WebhookChannelConfig,
}

_CHANNEL_DESTINATIONS = {
    ChannelType.GOTIFY.value: lambda c: c.get("server_url", ""),
    ChannelType.NTFY.value: lambda c: c.get("server_url", "https://ntfy.sh"),
    ChannelType.WEBHOOK.value: lambda c: c.get("url", ""),
    ChannelType.EMAIL.value: lambda c: smtp_host_url(c.get("smtp_host", "")),
}


def validate_channel_config(channel_type: str, config: Dict[str, Any]) -> None:
    """Check config against the channel type's schema; raises ValueError."""
    try:
        CHANNEL_CONFIG_SCHEMAS[ChannelType(channel_type)](**config)
    except ValidationError as exc:
        raise ValueError(exc.errors()[0]["msg"]) from exc


def channel_destination_url(channel_type: str, config: Dict) -> Optional[str]:
    """The user-supplied address a channel connects to; None for fixed-host channels."""
    destination = _CHANNEL_DESTINATIONS.get(channel_type)
    return destination(config) if destination else None


# ============================================================================
# Channel CRUD Schemas
# ============================================================================


class ChannelCreate(BaseModel):
    """Schema for creating a notification channel"""

    name: str = Field(..., min_length=1, max_length=100, description="Channel name")
    channel_type: ChannelType = Field(..., description="Channel type")
    config: Dict[str, Any] = Field(..., description="Channel-specific configuration")
    is_enabled: bool = Field(True, description="Whether the channel is enabled")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("Channel name cannot be empty")
        return v

    @model_validator(mode="after")
    def validate_config_for_type(self):
        """Validate that config matches channel type"""
        validator = CHANNEL_CONFIG_SCHEMAS.get(self.channel_type)
        if validator:
            # This will raise validation errors if config is invalid
            validator(**self.config)

        return self


class ChannelUpdate(BaseModel):
    """Schema for updating a notification channel"""

    name: Optional[str] = Field(
        None, min_length=1, max_length=100, description="Channel name"
    )
    config: Optional[Dict[str, Any]] = Field(
        None, description="Channel-specific configuration"
    )
    is_enabled: Optional[bool] = Field(
        None, description="Whether the channel is enabled"
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v):
        if v is not None:
            v = v.strip()
            if not v:
                raise ValueError("Channel name cannot be empty")
        return v


class ChannelResponse(BaseModel):
    """Schema for channel response (without sensitive config)"""

    id: int
    name: str
    channel_type: str
    is_enabled: bool
    is_verified: bool
    last_test_at: Optional[datetime]
    last_test_status: Optional[str]
    last_used_at: Optional[datetime]
    total_notifications_sent: int
    created_at: datetime
    updated_at: datetime
    config_valid: bool = True
    config_error: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class ChannelWithConfigResponse(ChannelResponse):
    """Schema for channel response with masked config (for edit forms)"""

    config_masked: Dict[str, Any] = Field(
        ..., description="Config with sensitive fields masked"
    )


# ============================================================================
# Preference Schemas
# ============================================================================


class PreferenceCreate(BaseModel):
    """Schema for creating/updating a notification preference"""

    channel_id: int = Field(..., gt=0, description="Channel ID")
    event_type: EventType = Field(..., description="Event type")
    is_enabled: bool = Field(
        True, description="Whether notification is enabled for this event/channel"
    )
    remind_before_minutes: Optional[int] = Field(
        None, ge=0, description="Reminder time in minutes"
    )


class PreferenceResponse(BaseModel):
    """Schema for preference response"""

    id: int
    channel_id: int
    channel_name: str
    event_type: str
    is_enabled: bool
    remind_before_minutes: Optional[int]
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PreferenceMatrix(BaseModel):
    """Schema for the full preference matrix (events x channels)"""

    channels: List[ChannelResponse]
    events: List[str]
    preferences: Dict[str, Dict[int, bool]]  # event_type -> channel_id -> is_enabled


# ============================================================================
# History Schemas
# ============================================================================


class HistoryResponse(BaseModel):
    """Schema for notification history entry"""

    id: int
    event_type: str
    title: str
    message_preview: Optional[str]
    channel_name: Optional[str]
    channel_type: Optional[str]
    status: str
    attempt_count: int
    error_message: Optional[str]
    created_at: datetime
    sent_at: Optional[datetime]

    model_config = ConfigDict(from_attributes=True)


class HistoryListResponse(BaseModel):
    """Schema for paginated history response"""

    items: List[HistoryResponse]
    total: int
    page: int
    page_size: int


# ============================================================================
# Notification Test Schemas
# ============================================================================


class TestNotificationRequest(BaseModel):
    """Schema for sending a test notification"""

    message: Optional[str] = Field(
        "This is a test notification from MediKeep",
        max_length=500,
        description="Custom test message",
    )


class TestNotificationResponse(BaseModel):
    """Schema for test notification result"""

    success: bool
    message: str
    channel_name: str
    sent_at: Optional[datetime]


# ============================================================================
# Event Types Response
# ============================================================================


class EventTypeInfo(BaseModel):
    """Schema for event type information"""

    value: str
    label: str
    description: str
    category: str
    is_implemented: bool = Field(
        True,
        description="Whether this event has triggers implemented in the application",
    )


class EventTypesResponse(BaseModel):
    """Schema for list of available event types"""

    event_types: List[EventTypeInfo]
