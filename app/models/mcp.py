"""MCP access: each user's agent access settings, their tokens and the tokens' patients."""

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import relationship

from .base import Base, get_utc_now
from .types import UtcDateTime


class McpUserAccess(Base):
    """One user's MCP settings. A user without a row has the defaults: all off, all None."""

    __tablename__ = "mcp_user_access"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    # Set by an administrator; while False the user cannot turn MCP on
    allowed = Column(Boolean, default=False, nullable=False)
    allowed_changed_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    allowed_changed_at = Column(UtcDateTime, nullable=True)
    # The user's own switch
    enabled = Column(Boolean, default=False, nullable=False)
    # Access matrix {category: level}; a missing category is "none"
    scopes = Column(JSON, nullable=False, default=dict)
    # Why access was last taken away without the user doing it, shown to the user
    notice = Column(String(32), nullable=True)
    notice_at = Column(UtcDateTime, nullable=True)

    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )


class McpToken(Base):
    """A personal API token for an MCP client. Only a SHA-256 of the secret is stored."""

    __tablename__ = "mcp_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(100), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True)
    # The first characters of the secret's random part, for recognising it
    token_prefix = Column(String(12), nullable=False)
    # Snapshot taken at creation {category: level}; never widened afterwards
    scopes = Column(JSON, nullable=False, default=dict)
    expires_at = Column(UtcDateTime, nullable=False)
    revoked_at = Column(UtcDateTime, nullable=True)
    revoked_reason = Column(String(32), nullable=True)
    last_used_at = Column(UtcDateTime, nullable=True)
    last_used_ip = Column(String(45), nullable=True)
    # Reported by the client itself, so shown but never trusted
    last_client_name = Column(String(100), nullable=True)

    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    patients = relationship(
        "McpTokenPatient",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="McpTokenPatient.patient_id",
    )

    __table_args__ = (Index("idx_mcp_tokens_user_id", "user_id"),)


class McpTokenPatient(Base):
    """A patient a token may reach."""

    __tablename__ = "mcp_token_patients"

    token_id = Column(
        Integer, ForeignKey("mcp_tokens.id", ondelete="CASCADE"), primary_key=True
    )
    patient_id = Column(
        Integer, ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True
    )

    __table_args__ = (Index("idx_mcp_token_patients_patient_id", "patient_id"),)
