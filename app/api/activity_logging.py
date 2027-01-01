"""
Centralized Activity Logging for API Endpoints

This module provides reusable functions and decorators to eliminate duplicate
activity logging code across all API endpoints.
"""

from dataclasses import dataclass, field
from datetime import datetime
from functools import wraps
from typing import Any, Dict, Mapping, Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.logging.config import get_logger
from app.core.logging.constants import sanitize_log_input
from app.core.utils.client_ip import request_audit_fields
from app.core.utils.datetime_utils import to_local
from app.crud.activity_log import activity_log
from app.models.activity_log import ActionType, EntityType

logger = get_logger(__name__, "activity_logging")


@dataclass(frozen=True)
class ActivityActor:
    """Who made a change when it was not the signed-in person: an agent, through an
    MCP token. Its address and client come from the agent's own request."""

    actor_type: str
    mcp_token_id: int
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    # Copied onto the entry as given: the caller has already cleaned these, and the
    # sensitive-field filter would redact the token's name and prefix
    metadata: Mapping[str, Any] = field(default_factory=dict)


def _is_sensitive_field(field_name: str) -> bool:
    """
    Check if a field name contains sensitive information that should not be logged.

    Args:
        field_name: The field name to check

    Returns:
        True if the field is considered sensitive, False otherwise
    """
    sensitive_patterns = {
        "password",
        "token",
        "secret",
        "key",
        "ssn",
        "social_security",
        "credit_card",
        "bank_account",
        "routing_number",
        "api_key",
        "private_key",
        "hash",
        "salt",
        "session_id",
    }

    field_lower = field_name.lower()
    return any(pattern in field_lower for pattern in sensitive_patterns)


def _sanitize_entity_value(field_name: str, value: Any) -> str:
    """
    Sanitize entity field values, redacting sensitive information.

    Args:
        field_name: Name of the field
        value: Value to sanitize

    Returns:
        Sanitized string representation of the value
    """
    if value is None:
        return "None"

    # Check if this is a sensitive field
    if _is_sensitive_field(field_name):
        return "[REDACTED]"

    # For non-sensitive fields, sanitize the value
    return sanitize_log_input(str(value))


def get_entity_description(entity_obj: Any, entity_type: str, action: str) -> str:
    """
    Generate a human-readable description for an entity based on its type and action.

    Args:
        entity_obj: The database entity object
        entity_type: Type of entity (from EntityType constants)
        action: Action performed (from ActionType constants)

    Returns:
        Human-readable description string
    """
    action_word = action.capitalize()

    # Map entity types to their identifying fields (with fallback options)
    entity_field_map = {
        EntityType.MEDICATION: ["medication_name", "name"],
        EntityType.ALLERGY: ["allergen"],
        EntityType.CONDITION: [
            "condition_name",
            "diagnosis",
        ],  # Try condition_name first, then diagnosis
        EntityType.PROCEDURE: ["procedure_name", "name"],
        EntityType.TREATMENT: ["treatment_name", "name"],
        EntityType.IMMUNIZATION: ["vaccine_name", "name"],
        EntityType.ENCOUNTER: ["reason"],
        EntityType.PRACTITIONER: ["name"],
        EntityType.LAB_RESULT: ["test_name", "name"],
        EntityType.LAB_RESULT_FILE: ["file_name", "name"],
        EntityType.EMERGENCY_CONTACT: ["name"],
        EntityType.INSURANCE: ["company_name"],
        "vitals": [
            "recorded_date"
        ],  # For vitals, use the date since there's no single identifying field
        EntityType.BLOOD_DONATION: ["donation_date"],
        EntityType.IMAGING_STUDY: ["study_date"],
        "pharmacy": ["name"],
        EntityType.PRACTICE: ["name"],
        "patient": ["first_name", "last_name"],  # Combine first and last name
        "user": ["full_name", "username"],
    }

    # Get the identifying field(s) for this entity type
    field_names = entity_field_map.get(entity_type, [])
    if not isinstance(field_names, list):
        field_names = [field_names]

    # Try each field name until we find one that exists and has a value
    for field_name in field_names:
        if hasattr(entity_obj, field_name):
            entity_name = getattr(entity_obj, field_name, None)
            if entity_name:  # Only use if it's not None or empty
                # A stored instant reads as the facility's wall time, as times are shown
                if isinstance(entity_name, datetime):
                    entity_name = to_local(entity_name).replace(tzinfo=None)
                # Sanitize the entity name before logging
                entity_name = _sanitize_entity_value(field_name, entity_name)

                # Special handling for patient names
                if entity_type == "patient" and field_name == "first_name":
                    last_name = getattr(entity_obj, "last_name", "")
                    last_name = (
                        _sanitize_entity_value("last_name", last_name)
                        if last_name
                        else ""
                    )
                    entity_name = f"{entity_name} {last_name}".strip()
                # Special handling for encounters - include both reason and date
                elif entity_type == EntityType.ENCOUNTER and field_name == "reason":
                    encounter_date = getattr(entity_obj, "date", None)
                    if encounter_date:
                        if hasattr(encounter_date, "strftime"):
                            date_str = encounter_date.strftime("%Y-%m-%d")
                        else:
                            date_str = _sanitize_entity_value("date", encounter_date)
                        entity_name = f"{entity_name} on {date_str}"

                # Use friendly display names
                entity_display_names = {
                    EntityType.ENCOUNTER: "Visit",
                    "encounter": "Visit",
                    EntityType.MEDICATION: "Medication",
                    EntityType.ALLERGY: "Allergy",
                    EntityType.CONDITION: "Condition",
                    EntityType.PROCEDURE: "Procedure",
                    EntityType.TREATMENT: "Treatment",
                    EntityType.IMMUNIZATION: "Immunization",
                    EntityType.PRACTITIONER: "Practitioner",
                    EntityType.LAB_RESULT: "Lab Result",
                    EntityType.LAB_RESULT_FILE: "Lab Result File",
                    EntityType.EMERGENCY_CONTACT: "Emergency Contact",
                    EntityType.INSURANCE: "Insurance",
                    EntityType.BLOOD_DONATION: "Blood Donation",
                    EntityType.IMAGING_STUDY: "Imaging Study",
                    "vitals": "Vitals",
                    "pharmacy": "Pharmacy",
                    EntityType.PRACTICE: "Practice",
                    "patient": "Patient",
                    "user": "User",
                }

                display_name = entity_display_names.get(
                    entity_type, entity_type.replace("_", " ")
                )
                return f"{action_word} {display_name}: {entity_name}"

    # Special case for vitals - create a more descriptive name
    if entity_type == "vitals":
        recorded_date = getattr(entity_obj, "recorded_date", None)
        if recorded_date and hasattr(recorded_date, "strftime"):
            date_str = recorded_date.strftime("%Y-%m-%d")
        else:
            date_str = (
                _sanitize_entity_value("recorded_date", recorded_date)
                if recorded_date
                else "Unknown date"
            )
        return f"{action_word} vitals recorded on {date_str}"

    # Fallback to generic description with friendly names
    entity_display_names = {
        EntityType.ENCOUNTER: "Visit",
        "encounter": "Visit",
        EntityType.MEDICATION: "Medication",
        EntityType.ALLERGY: "Allergy",
        EntityType.CONDITION: "Condition",
        EntityType.PROCEDURE: "Procedure",
        EntityType.TREATMENT: "Treatment",
        EntityType.IMMUNIZATION: "Immunization",
        EntityType.PRACTITIONER: "Practitioner",
        EntityType.LAB_RESULT: "Lab Result",
        EntityType.LAB_RESULT_FILE: "Lab Result File",
        EntityType.EMERGENCY_CONTACT: "Emergency Contact",
        EntityType.INSURANCE: "Insurance",
        EntityType.BLOOD_DONATION: "Blood Donation",
        EntityType.IMAGING_STUDY: "Imaging Study",
        "vitals": "Vitals",
        "pharmacy": "Pharmacy",
        EntityType.PRACTICE: "Practice",
        "patient": "Patient",
        "user": "User",
    }

    display_name = entity_display_names.get(entity_type, entity_type.replace("_", " "))
    return f"{action_word} {display_name}"


def log_crud_activity(
    db: Session,
    action: str,
    entity_type: str,
    entity_obj: Any,
    user_id: int,
    description: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    request: Optional[Request] = None,
    commit: bool = True,
    actor: Optional[ActivityActor] = None,
    patient_id: Optional[int] = None,
) -> bool:
    """
    Log a CRUD activity for an entity object.

    Args:
        db: Database session
        action: Action performed (use ActionType constants)
        entity_type: Type of entity (use EntityType constants)
        entity_obj: The database entity object
        user_id: ID of the user who performed the action
        description: Optional custom description (auto-generated if not provided)
        metadata: Optional additional metadata
        request: Optional FastAPI request object for IP/user agent
        commit: False adds the entry to the caller's transaction (flushed,
            not committed), so it lands or rolls back with the caller's work.
            True also commits the caller's pending work. A failed audit write
            leaves that work pending; only a failed commit rolls it back.
        actor: An agent that made the change, in place of request's address and
            client; None for a person
        patient_id: The patient, for an entity that has none of its own (an inner
            row such as a lab test component); ignored if the entity has one

    Returns:
        True if logging succeeded, False otherwise
    """
    try:
        # begin_nested would flush the caller's pending work first; a failure there is theirs
        db.flush()
    except Exception as e:
        if commit:
            # A session whose flush failed is unusable until rolled back
            db.rollback()
        _log_activity_failure(e, action, entity_type, user_id)
        return False

    try:
        # Generate description if not provided, otherwise sanitize the provided description
        if not description:
            description = get_entity_description(entity_obj, entity_type, action)
        else:
            description = sanitize_log_input(description)

        # Extract entity details
        entity_id = getattr(entity_obj, "id", None)
        patient_id = getattr(entity_obj, "patient_id", None) or patient_id

        log_kwargs = {
            "db": db,
            "action": action,
            "entity_type": entity_type,
            "description": description,
            "user_id": user_id,
            "patient_id": patient_id,
            "entity_id": entity_id,
            "metadata": _safe_metadata(metadata, actor),
            **_origin_fields(request, actor),
        }

        connection = db.connection()
        if connection.dialect.name == "sqlite":
            # Legacy SQLite mode needs BEGIN before SAVEPOINT to preserve rollback.
            if not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql("BEGIN")
        with db.begin_nested():
            activity_log.log_activity(**log_kwargs, commit=False)
    except Exception as e:
        # The savepoint already undid the audit row; the caller's work is untouched
        _log_activity_failure(e, action, entity_type, user_id)
        return False

    if commit:
        try:
            db.commit()
        except Exception as e:
            # A session whose commit failed is unusable until rolled back
            db.rollback()
            _log_activity_failure(e, action, entity_type, user_id)
            return False

    return True


def _safe_metadata(
    metadata: Optional[Dict[str, Any]], actor: Optional[ActivityActor]
) -> Optional[Dict[str, Any]]:
    """metadata with sensitive keys and values sanitized, then the actor's own."""
    safe_metadata = None
    if metadata:
        safe_metadata = {}
        for key, value in metadata.items():
            # Sanitize both keys and values
            safe_key = sanitize_log_input(str(key))
            safe_value = _sanitize_entity_value(key, value)
            safe_metadata[safe_key] = safe_value
    if actor is not None and actor.metadata:
        safe_metadata = {**(safe_metadata or {}), **actor.metadata}
    return safe_metadata


def _origin_fields(
    request: Optional[Request], actor: Optional[ActivityActor]
) -> Dict[str, Any]:
    """Where a change came from: the request, or the agent that made it."""
    if actor is None:
        ip_address, user_agent = request_audit_fields(request)
        return {"ip_address": ip_address, "user_agent": user_agent}
    return {
        "ip_address": actor.ip_address,
        "user_agent": actor.user_agent,
        "actor_type": actor.actor_type,
        "mcp_token_id": actor.mcp_token_id,
    }


def _log_activity_failure(
    error: Exception, action: str, entity_type: str, user_id: Optional[int]
) -> None:
    safe_error_msg = sanitize_log_input(str(error))
    sanitized_entity_type = (
        "[REDACTED]" if _is_sensitive_field(entity_type) else entity_type
    )
    logger.error(
        f"Failed to log activity: {action} {entity_type}",
        extra={
            "error": safe_error_msg,
            "user_id": user_id,
            "entity_type": sanitized_entity_type,
            "action": action,
        },
    )


def safe_log_activity(
    db: Session,
    action: str,
    entity_type: str,
    entity_obj: Any,
    user_id: int,
    description: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    request: Optional[Request] = None,
    commit: bool = True,
) -> None:
    """
    Safely log an activity without raising exceptions.

    This function ensures that activity logging failures don't break the main operation.
    It logs errors but continues execution.

    Args:
        db: Database session
        action: Action performed (use ActionType constants)
        entity_type: Type of entity (use EntityType constants)
        entity_obj: The database entity object
        user_id: ID of the user who performed the action
        description: Optional custom description (auto-generated if not provided)
        metadata: Optional additional metadata
        request: Optional FastAPI request object for IP/user agent
        commit: Passed through to log_crud_activity
    """
    try:
        log_crud_activity(
            db=db,
            action=action,
            entity_type=entity_type,
            entity_obj=entity_obj,
            user_id=user_id,
            description=description,
            metadata=metadata,
            request=request,
            commit=commit,
        )
    except Exception as e:
        # Sanitize error message to prevent sensitive data exposure in logs
        safe_error_msg = sanitize_log_input(str(e))
        sanitized_entity_type = (
            "[REDACTED]" if _is_sensitive_field(entity_type) else entity_type
        )
        logger.warning(
            f"Activity logging failed for {action} {entity_type}: {safe_error_msg}",
            extra={
                "user_id": user_id,
                "entity_type": sanitized_entity_type,
                "action": action,
                "error": safe_error_msg,
            },
        )


def activity_logger(
    action: str,
    entity_type: str,
    description_field: Optional[str] = None,  # pylint: disable=unused-argument
):
    """
    Decorator to automatically log activities for CRUD operations.

    Args:
        action: Action performed (use ActionType constants)
        entity_type: Type of entity (use EntityType constants)
        description_field: Optional field name to use for description

    Example:
        @activity_logger(ActionType.CREATED, EntityType.MEDICATION)
        def create_medication(db, medication_in, current_user_id):
            return medication.create(db=db, obj_in=medication_in)
    """

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            # Extract common parameters
            db = kwargs.get("db")
            current_user_id = kwargs.get("current_user_id")
            request = kwargs.get("request")

            # Execute the main function
            result = func(*args, **kwargs)

            # Log the activity if we have the required parameters
            if db and current_user_id and result:
                safe_log_activity(
                    db=db,
                    action=action,
                    entity_type=entity_type,
                    entity_obj=result,
                    user_id=current_user_id,
                    request=request,
                )

            return result

        return wrapper

    return decorator


# Convenience functions for common CRUD operations
def log_create(
    db: Session,
    entity_type: str,
    entity_obj: Any,
    user_id: int,
    request: Optional[Request] = None,
) -> None:
    """Log a CREATE operation."""
    safe_log_activity(
        db=db,
        action=ActionType.CREATED,
        entity_type=entity_type,
        entity_obj=entity_obj,
        user_id=user_id,
        request=request,
    )


def log_update(
    db: Session,
    entity_type: str,
    entity_obj: Any,
    user_id: int,
    request: Optional[Request] = None,
) -> None:
    """Log an UPDATE operation."""
    safe_log_activity(
        db=db,
        action=ActionType.UPDATED,
        entity_type=entity_type,
        entity_obj=entity_obj,
        user_id=user_id,
        request=request,
    )


def log_delete(
    db: Session,
    entity_type: str,
    entity_obj: Any,
    user_id: int,
    request: Optional[Request] = None,
) -> None:
    """Log a DELETE operation."""
    safe_log_activity(
        db=db,
        action=ActionType.DELETED,
        entity_type=entity_type,
        entity_obj=entity_obj,
        user_id=user_id,
        request=request,
    )


def log_view(
    db: Session,
    entity_type: str,
    entity_obj: Any,
    user_id: int,
    request: Optional[Request] = None,
) -> None:
    """Log a VIEW operation."""
    safe_log_activity(
        db=db,
        action=ActionType.VIEWED,
        entity_type=entity_type,
        entity_obj=entity_obj,
        user_id=user_id,
        request=request,
    )
