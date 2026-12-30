from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import relationship as orm_relationship

from .base import Base, get_utc_now
from .types import UtcDateTime


class User(Base):
    """Represents an application user with authentication and patient access controls."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, nullable=False)
    email = Column(String, unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    full_name = Column(String, nullable=False)  # Role-based access control
    role = Column(String, nullable=False)  # e.g., 'admin', 'user', 'guest'

    # SSO fields
    auth_method = Column(
        String(20), nullable=False, default="local"
    )  # 'local', 'sso', 'hybrid'
    external_id = Column(
        String(255), nullable=True, unique=True
    )  # SSO provider user ID
    sso_provider = Column(String(50), nullable=True)  # 'google', 'github', 'oidc', etc.
    sso_metadata = Column(JSON, nullable=True)  # Additional SSO data
    last_sso_login = Column(UtcDateTime, nullable=True)  # Last SSO login timestamp
    account_linked_at = Column(
        UtcDateTime, nullable=True
    )  # When account was linked to SSO
    sso_linking_preference = Column(
        String(20), nullable=True
    )  # 'auto_link', 'create_separate', 'always_ask'

    # Force password change on next login (e.g. for default/emergency accounts)
    must_change_password = Column(Boolean, default=False, nullable=False)

    # Account status
    is_active = Column(Boolean, default=True, nullable=False)
    last_login_at = Column(UtcDateTime, nullable=True)

    # Carried in each JWT as "sv"; raising it ends every session issued before
    session_version = Column(Integer, default=0, server_default="0", nullable=False)

    # Timestamps
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # V1: Current patient context - which patient they're managing
    active_patient_id = Column(
        Integer,
        ForeignKey(
            "patients.id", name="fk_users_active_patient_id", ondelete="SET NULL"
        ),
        nullable=True,
    )

    # Original relationship (specify foreign key to avoid ambiguity)
    patient = orm_relationship(
        "Patient", foreign_keys="Patient.user_id", back_populates="user", uselist=False
    )

    # V1: New relationships
    owned_patients = orm_relationship(
        "Patient", foreign_keys="Patient.owner_user_id", overlaps="owner"
    )
    current_patient_context = orm_relationship(
        "Patient", foreign_keys=[active_patient_id]
    )

    # V1: Patient sharing relationships
    shared_patients_by_me = orm_relationship(
        "PatientShare",
        foreign_keys="PatientShare.shared_by_user_id",
        overlaps="shared_by",
    )
    shared_patients_with_me = orm_relationship(
        "PatientShare",
        foreign_keys="PatientShare.shared_with_user_id",
        overlaps="shared_with",
    )

    # User preferences relationship with cascade delete
    preferences = orm_relationship(
        "UserPreferences",
        back_populates="user",
        cascade="all, delete-orphan",
        uselist=False,
    )

    # Notification channels relationship with cascade delete
    notification_channels = orm_relationship(
        "NotificationChannel", back_populates="user", cascade="all, delete-orphan"
    )

    # Indexes for performance
    __table_args__ = (Index("idx_users_email", "email"),)

    @hybrid_property
    def has_usable_password(self) -> bool:
        """False for accounts whose password_hash is a discarded random token.

        SSO-created accounts (crud/user.py create_from_sso) are given a random
        password that is never revealed to anyone, so password-based flows
        (forced change, local login) cannot be satisfied. password_hash is
        nullable=False, so there is no "no password" state to check directly -
        auth_method is the only signal. Admin password reset promotes 'sso' to
        'hybrid' precisely so this stays true.
        """
        return self.auth_method != "sso"


class UserPreferences(Base):
    """Stores per-user settings including units, language, session timeout, and integrations."""

    __tablename__ = "user_preferences"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True)

    # Unit system preference: 'imperial' or 'metric'
    unit_system = Column(String, default="imperial", nullable=False)

    # Session timeout in minutes (default 120 minutes)
    session_timeout_minutes = Column(Integer, default=120, nullable=False)

    # Language preference (ISO 639-1 code); NULL means the user never chose one,
    # so browser detection applies instead of an assumed English
    language = Column(String(10), nullable=True)

    # Date format preference: 'mdy' (US), 'dmy' (European), 'ymd' (ISO)
    date_format = Column(String(10), default="mdy", nullable=False)

    # Blood donation minimum intervals in days per donation type, e.g.
    # {"whole_blood": 56}. NULL or missing keys fall back to defaults.
    blood_donation_intervals = Column(JSON, nullable=True)

    # Unit hemoglobin is entered and shown in (HemoglobinUnit value). NULL means g/dL.
    hemoglobin_unit = Column(String(10), nullable=True)

    # Paperless-ngx integration fields
    paperless_enabled = Column(Boolean, default=False, nullable=False)
    paperless_url = Column(String(500), nullable=True)
    paperless_api_token_encrypted = Column(Text, nullable=True)  # Encrypted API token
    paperless_username_encrypted = Column(Text, nullable=True)  # Encrypted username
    paperless_password_encrypted = Column(Text, nullable=True)  # Encrypted password
    # Chosen authentication method (see app.services.paperless_auth_methods).
    # NULL means never chosen: the first method with saved credentials is used.
    paperless_auth_method = Column(String(32), nullable=True)
    default_storage_backend = Column(
        String(20), default="local", nullable=False
    )  # 'local', 'paperless', or 'papra'
    paperless_auto_sync = Column(Boolean, default=False, nullable=False)
    paperless_sync_tags = Column(Boolean, default=True, nullable=False)
    paperless_connection_verified = Column(Boolean, default=False, nullable=False)
    paperless_verified_url = Column(String(500), nullable=True)

    # Papra integration fields
    papra_enabled = Column(Boolean, default=False, nullable=False)
    papra_url = Column(String(500), nullable=True)
    papra_api_token_encrypted = Column(Text, nullable=True)  # Encrypted API token
    papra_organization_id = Column(
        String(255), nullable=True
    )  # Default organization ID
    papra_connection_verified = Column(Boolean, default=False, nullable=False)
    papra_verified_url = Column(String(500), nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Relationships
    user = orm_relationship("User", back_populates="preferences")


class UserTag(Base):
    """Model for user-created tags"""

    __tablename__ = "user_tags"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    tag = Column(String(100), nullable=False)
    color = Column(String(7), nullable=True)  # Hex color e.g. #228be6, NULL = default
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)

    # Relationships
    user = orm_relationship("User")

    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint("user_id", "tag", name="uq_user_tag"),
        Index("idx_user_tags_user_id", "user_id"),
        Index("idx_user_tags_tag", "tag"),
    )


class SystemSetting(Base):
    """
    System-wide settings stored as key-value pairs.

    Used for storing configuration values, feature flags, migration status,
    library versions, and other system-level metadata.

    Examples:
    - test_library_version: "1.2.3"
    - canonical_name_migration_complete: "true"
    - last_sync_timestamp: "2026-01-31T12:00:00Z"
    """

    __tablename__ = "system_settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=True)

    # Timestamps
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )
