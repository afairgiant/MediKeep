from typing import Any, Dict, Optional

from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    or_,
)
from sqlalchemy.orm import relationship as orm_relationship

from app.models.base import Base, get_utc_now
from app.models.types import UtcDateTime


class ActivityLog(Base):
    """
    Centralized activity logging table for tracking all user actions
    and system events in the medical records system.
    """

    __tablename__ = "activity_logs"

    id = Column(Integer, primary_key=True)

    # User context
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=True)

    # Activity details
    action = Column(
        String, nullable=False
    )  # 'created', 'updated', 'deleted', 'viewed', 'downloaded'
    entity_type = Column(
        String, nullable=False
    )  # 'patient', 'medication', 'lab_result', 'condition', etc.
    entity_id = Column(Integer, nullable=True)  # ID of the affected record

    # Human-readable description
    description = Column(Text, nullable=False)
    # Technical details (JSON for flexibility)
    event_metadata = Column(
        JSON, nullable=True
    )  # Store additional context like IP, changes made, etc.
    # Timestamps
    timestamp = Column(UtcDateTime, default=get_utc_now, nullable=False)

    # Client information
    ip_address = Column(String, nullable=True)
    user_agent = Column(String, nullable=True)

    # Who acted: NULL for a person, ActorType.MCP for an agent using user_id's token.
    # The token's name and client are also kept in event_metadata, because token rows
    # are purged after they end and this link is then cleared.
    actor_type = Column(String(16), nullable=True)
    mcp_token_id = Column(
        Integer, ForeignKey("mcp_tokens.id", ondelete="SET NULL"), nullable=True
    )

    # Indexes for performance
    __table_args__ = (
        Index("idx_activity_user_timestamp", "user_id", "timestamp"),
        Index("idx_activity_patient_timestamp", "patient_id", "timestamp"),
        Index("idx_activity_entity", "entity_type", "entity_id"),
        Index("idx_activity_timestamp", "timestamp"),
        Index("idx_activity_action", "action"),
        Index("idx_activity_actor_type", "actor_type"),
    )

    # Relationships
    user = orm_relationship("User", foreign_keys=[user_id])
    patient = orm_relationship("Patient", foreign_keys=[patient_id])

    @property
    def _metadata_object(self) -> Dict[str, Any]:
        """event_metadata if it is an object, else empty: the column takes any JSON."""
        stored = self.event_metadata
        return stored if isinstance(stored, dict) else {}

    @property
    def failure_reason(self) -> Optional[str]:
        """The LoginFailureReason of a login_failed entry, else None."""
        if self.action != ActionType.LOGIN_FAILED:
            return None
        return self._metadata_object.get("reason")

    def _agent_detail(self, key: str) -> Optional[str]:
        """One copied detail of an agent entry; None for a person's entry."""
        if self.actor_type != ActorType.MCP:
            return None
        return self._metadata_object.get(key) or None

    @classmethod
    def excluding_agent_reads(cls):
        """A filter for Recent activity lists that leaves out what agents only read.

        One agent conversation writes an entry for every call, so these would fill a
        short feed. They stay in the admin Audit Log. Written to keep rows with no
        actor: a plain != would also drop them (NULL is not unequal to anything).
        """
        return or_(
            cls.actor_type.is_(None),
            cls.actor_type != ActorType.MCP,
            cls.action != ActionType.VIEWED,
        )

    @property
    def agent_token_name(self) -> Optional[str]:
        """The name of the token an agent acted through, as it was at the time."""
        return self._agent_detail(AgentMetadata.TOKEN_NAME)

    @property
    def agent_client(self) -> Optional[str]:
        """The client name the agent reported, when it reported one."""
        return self._agent_detail(AgentMetadata.CLIENT)

    @property
    def lockout_end_cause(self) -> Optional[str]:
        """How the lockout of a sign_in_lockout_cleared entry ended, else None."""
        if self.action != ActionType.SIGN_IN_LOCKOUT_CLEARED:
            return None
        # Entries without one are older than the other causes: an administrator's
        return self._metadata_object.get("cause", "admin")

    @property
    def lockout_username(self) -> Optional[str]:
        """Whose lockout such an entry is about, else None."""
        if self.action != ActionType.SIGN_IN_LOCKOUT_CLEARED:
            return None
        # Whoever writes these ends the description with the account's name
        return (self.description or "").rpartition(": ")[2] or None

    def to_dict(self) -> Dict[str, Any]:
        """Convert activity log to dictionary for API responses"""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "patient_id": self.patient_id,
            "action": self.action,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "description": self.description,
            "metadata": self.event_metadata,
            "timestamp": (
                self.timestamp.isoformat() if self.timestamp is not None else None
            ),
            "ip_address": self.ip_address,
            "user_agent": self.user_agent,
            "actor_type": self.actor_type,
            "mcp_token_id": self.mcp_token_id,
        }

    @classmethod
    def create_activity(
        cls,
        action: str,
        entity_type: str,
        description: str,
        user_id: Optional[int] = None,
        patient_id: Optional[int] = None,
        entity_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        actor_type: Optional[str] = None,
        mcp_token_id: Optional[int] = None,
    ) -> "ActivityLog":
        """
        Factory method to create a new activity log entry

        Args:
            action: The action performed (use ActionType constants)
            entity_type: Type of entity affected (use EntityType constants)
            description: Human-readable description
            user_id: ID of user who performed the action
            patient_id: ID of patient whose data was affected
            entity_id: ID of the specific record affected
            metadata: Additional context data
            ip_address: Client IP address
            user_agent: Client user agent string
            actor_type: None for a person, ActorType.MCP for an agent
            mcp_token_id: The agent's token, with actor_type ActorType.MCP

        Returns:
            ActivityLog instance
        """
        return cls(
            action=action,
            entity_type=entity_type,
            description=description,
            user_id=user_id,
            patient_id=patient_id,
            entity_id=entity_id,
            event_metadata=metadata or {},
            ip_address=ip_address,
            user_agent=user_agent,
            actor_type=actor_type,
            mcp_token_id=mcp_token_id,
            timestamp=get_utc_now(),
        )


class EntityType:
    """Constants for entity types that can be logged"""

    # Core entities
    USER = "user"
    PATIENT = "patient"
    PRACTITIONER = "practitioner"

    # Medical records
    MEDICATION = "medication"
    LAB_RESULT = "lab_result"
    LAB_RESULT_FILE = "lab_result_file"
    LAB_TEST_COMPONENT = "lab_test_component"
    ENTITY_FILE = "entity_file"
    CONDITION = "condition"
    TREATMENT = "treatment"
    IMMUNIZATION = "immunization"
    ALLERGY = "allergy"
    PROCEDURE = "procedure"
    ENCOUNTER = "encounter"
    EMERGENCY_CONTACT = "emergency_contact"
    PHARMACY = "pharmacy"
    PRACTICE = "practice"
    MEDICAL_SPECIALTY = "medical_specialty"
    FAMILY_MEMBER = "family_member"
    INSURANCE = "insurance"
    FAMILY_CONDITION = "family_condition"
    VITALS = "vitals"
    SYMPTOM = "symptom"
    INJURY = "injury"
    INJURY_TYPE = "injury_type"
    MEDICAL_EQUIPMENT = "medical_equipment"
    BLOOD_DONATION = "blood_donation"
    IMAGING_STUDY = "imaging_study"
    TAG = "tag"
    HEALTH_RECORD_IMPORT = "health_record_import"

    # System entities
    SYSTEM = "system"
    BACKUP = "backup"

    @classmethod
    def get_all_types(cls) -> list:
        """Get all available entity types"""
        return [
            cls.USER,
            cls.PATIENT,
            cls.PRACTITIONER,
            cls.MEDICATION,
            cls.LAB_RESULT,
            cls.LAB_RESULT_FILE,
            cls.LAB_TEST_COMPONENT,
            cls.ENTITY_FILE,
            cls.CONDITION,
            cls.TREATMENT,
            cls.IMMUNIZATION,
            cls.ALLERGY,
            cls.PROCEDURE,
            cls.ENCOUNTER,
            cls.EMERGENCY_CONTACT,
            cls.PHARMACY,
            cls.PRACTICE,
            cls.MEDICAL_SPECIALTY,
            cls.FAMILY_MEMBER,
            cls.INSURANCE,
            cls.FAMILY_CONDITION,
            cls.VITALS,
            cls.SYMPTOM,
            cls.INJURY,
            cls.INJURY_TYPE,
            cls.MEDICAL_EQUIPMENT,
            cls.BLOOD_DONATION,
            cls.IMAGING_STUDY,
            cls.TAG,
            cls.HEALTH_RECORD_IMPORT,
            cls.SYSTEM,
            cls.BACKUP,
        ]


class ActionType:
    """Constants for action types that can be performed"""

    # CRUD operations
    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"
    VIEWED = "viewed"

    # File operations
    UPLOADED = "uploaded"
    DOWNLOADED = "downloaded"
    IMPORTED = "imported"

    # Authentication events
    LOGIN = "login"
    LOGIN_FAILED = "login_failed"
    LOGOUT = "logout"
    TWO_FACTOR_ENABLED = "two_factor_enabled"
    TWO_FACTOR_DISABLED = "two_factor_disabled"
    TWO_FACTOR_RESET = "two_factor_reset"
    BACKUP_CODES_REGENERATED = "backup_codes_regenerated"
    SESSIONS_REVOKED = "sessions_revoked"
    SIGN_IN_LOCKOUT_CLEARED = "sign_in_lockout_cleared"

    # Status changes
    ACTIVATED = "activated"
    DEACTIVATED = "deactivated"
    COMPLETED = "completed"
    CANCELLED = "cancelled"

    # System events
    BACKUP_CREATED = "backup_created"
    MAINTENANCE_STARTED = "maintenance_started"
    MAINTENANCE_COMPLETED = "maintenance_completed"

    @classmethod
    def get_all_actions(cls) -> list:
        """Get all available action types"""
        return [
            cls.CREATED,
            cls.UPDATED,
            cls.DELETED,
            cls.VIEWED,
            cls.UPLOADED,
            cls.DOWNLOADED,
            cls.IMPORTED,
            cls.LOGIN,
            cls.LOGIN_FAILED,
            cls.LOGOUT,
            cls.TWO_FACTOR_ENABLED,
            cls.TWO_FACTOR_DISABLED,
            cls.TWO_FACTOR_RESET,
            cls.BACKUP_CODES_REGENERATED,
            cls.SESSIONS_REVOKED,
            cls.SIGN_IN_LOCKOUT_CLEARED,
            cls.ACTIVATED,
            cls.DEACTIVATED,
            cls.COMPLETED,
            cls.CANCELLED,
            cls.BACKUP_CREATED,
            cls.MAINTENANCE_STARTED,
            cls.MAINTENANCE_COMPLETED,
        ]


class ActorType:
    """Who performed an action, when it was not the person themselves."""

    MCP = "mcp"


class AgentMetadata:
    """Keys of event_metadata under which an agent entry keeps a copy of the token's
    name, prefix and the client's reported name. Every writer and reader of agent
    entries goes through these, so a renamed key cannot leave some of them blind."""

    TOKEN_NAME = "mcp_token_name"
    TOKEN_PREFIX = "mcp_token_prefix"
    CLIENT = "mcp_client"


class LoginFailureReason:
    """Why a sign-in was refused, stored as the reason of a login_failed entry."""

    WRONG_PASSWORD = "wrong_password"
    UNKNOWN_USER = "unknown_user"
    DEACTIVATED = "deactivated"
    WRONG_CODE = "wrong_code"
    CODE_REUSED = "code_reused"
    LOCKED = "locked"


class ActivityCategory:
    """Constants for activity categorization"""

    # Patient management
    PATIENT_CREATED = "patient_created"
    PATIENT_UPDATED = "patient_updated"
    PATIENT_VIEWED = "patient_viewed"
    PATIENT_DELETED = "patient_deleted"

    # Medical records
    MEDICATION_ADDED = "medication_added"
    MEDICATION_UPDATED = "medication_updated"
    MEDICATION_DELETED = "medication_deleted"

    LAB_RESULT_CREATED = "lab_result_created"
    LAB_RESULT_UPDATED = "lab_result_updated"
    LAB_RESULT_VIEWED = "lab_result_viewed"
    LAB_RESULT_DELETED = "lab_result_deleted"
    LAB_FILE_UPLOADED = "lab_file_uploaded"
    LAB_FILE_DOWNLOADED = "lab_file_downloaded"
    LAB_FILE_DELETED = "lab_file_deleted"

    CONDITION_ADDED = "condition_added"
    CONDITION_UPDATED = "condition_updated"
    CONDITION_DELETED = "condition_deleted"

    TREATMENT_STARTED = "treatment_started"
    TREATMENT_UPDATED = "treatment_updated"
    TREATMENT_COMPLETED = "treatment_completed"
    TREATMENT_DELETED = "treatment_deleted"

    IMMUNIZATION_ADDED = "immunization_added"
    IMMUNIZATION_UPDATED = "immunization_updated"
    IMMUNIZATION_DELETED = "immunization_deleted"

    ALLERGY_ADDED = "allergy_added"
    ALLERGY_UPDATED = "allergy_updated"
    ALLERGY_DELETED = "allergy_deleted"

    PROCEDURE_ADDED = "procedure_added"
    PROCEDURE_UPDATED = "procedure_updated"
    PROCEDURE_DELETED = "procedure_deleted"

    ENCOUNTER_ADDED = "encounter_added"
    ENCOUNTER_UPDATED = "encounter_updated"
    ENCOUNTER_DELETED = "encounter_deleted"

    INSURANCE_ADDED = "insurance_added"
    INSURANCE_UPDATED = "insurance_updated"
    INSURANCE_DELETED = "insurance_deleted"
    INSURANCE_SET_PRIMARY = "insurance_set_primary"

    INJURY_ADDED = "injury_added"
    INJURY_UPDATED = "injury_updated"
    INJURY_DELETED = "injury_deleted"

    INJURY_TYPE_ADDED = "injury_type_added"
    INJURY_TYPE_DELETED = "injury_type_deleted"

    # System events
    USER_LOGIN = "user_login"
    USER_LOGOUT = "user_logout"
    USER_REGISTERED = "user_registered"
    PASSWORD_CHANGED = "password_changed"

    # Admin events
    ADMIN_ACCESS = "admin_access"
    BACKUP_CREATED = "backup_created"
    SYSTEM_MAINTENANCE = "system_maintenance"
    BULK_OPERATION = "bulk_operation"

    @classmethod
    def get_medical_activities(cls) -> list:
        """Get all medical-related activity categories"""
        return [
            cls.PATIENT_CREATED,
            cls.PATIENT_UPDATED,
            cls.PATIENT_VIEWED,
            cls.PATIENT_DELETED,
            cls.MEDICATION_ADDED,
            cls.MEDICATION_UPDATED,
            cls.MEDICATION_DELETED,
            cls.LAB_RESULT_CREATED,
            cls.LAB_RESULT_UPDATED,
            cls.LAB_RESULT_VIEWED,
            cls.LAB_RESULT_DELETED,
            cls.LAB_FILE_UPLOADED,
            cls.LAB_FILE_DOWNLOADED,
            cls.LAB_FILE_DELETED,
            cls.CONDITION_ADDED,
            cls.CONDITION_UPDATED,
            cls.CONDITION_DELETED,
            cls.TREATMENT_STARTED,
            cls.TREATMENT_UPDATED,
            cls.TREATMENT_COMPLETED,
            cls.TREATMENT_DELETED,
            cls.IMMUNIZATION_ADDED,
            cls.IMMUNIZATION_UPDATED,
            cls.IMMUNIZATION_DELETED,
            cls.ALLERGY_ADDED,
            cls.ALLERGY_UPDATED,
            cls.ALLERGY_DELETED,
            cls.PROCEDURE_ADDED,
            cls.PROCEDURE_UPDATED,
            cls.PROCEDURE_DELETED,
            cls.ENCOUNTER_ADDED,
            cls.ENCOUNTER_UPDATED,
            cls.ENCOUNTER_DELETED,
            cls.INSURANCE_ADDED,
            cls.INSURANCE_UPDATED,
            cls.INSURANCE_DELETED,
            cls.INSURANCE_SET_PRIMARY,
            cls.INJURY_ADDED,
            cls.INJURY_UPDATED,
            cls.INJURY_DELETED,
            cls.INJURY_TYPE_ADDED,
            cls.INJURY_TYPE_DELETED,
        ]

    @classmethod
    def get_admin_activities(cls) -> list:
        """Get all admin-related activity categories"""
        return [
            cls.ADMIN_ACCESS,
            cls.BACKUP_CREATED,
            cls.SYSTEM_MAINTENANCE,
            cls.BULK_OPERATION,
        ]

    @classmethod
    def get_user_activities(cls) -> list:
        """Get all user-related activity categories"""
        return [
            cls.USER_LOGIN,
            cls.USER_LOGOUT,
            cls.USER_REGISTERED,
            cls.PASSWORD_CHANGED,
        ]


class ActivityPriority:
    """Constants for activity priority levels"""

    LOW = "low"  # Regular viewing, routine updates
    MEDIUM = "medium"  # Creating/updating medical records
    HIGH = "high"  # Deleting records, admin actions
    CRITICAL = "critical"  # Security events, system failures

    @classmethod
    def get_priority_for_action(cls, action: str, entity_type: str) -> str:
        """
        Determine priority level based on action and entity type

        Args:
            action: Action performed
            entity_type: Type of entity affected

        Returns:
            Priority level string
        """
        # Critical priority actions
        if action in [ActionType.DELETED]:
            return cls.CRITICAL

        # High priority actions
        if (
            action in [ActionType.LOGIN, ActionType.LOGOUT]
            and entity_type == EntityType.USER
        ):
            return cls.HIGH

        # Medium priority actions
        if action in [ActionType.CREATED, ActionType.UPDATED]:
            return cls.MEDIUM

        # Default to low priority
        return cls.LOW
