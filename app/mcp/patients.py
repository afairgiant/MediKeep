"""A patient's profile as agents read it: list_patients, and what update_patients returns."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.mcp.ids import decode_id, encode_id
from app.mcp.principal import McpPrincipal
from app.mcp.record_args import GetArgs
from app.mcp.records import patient_statement, read_value, render_ref, resolve_refs
from app.mcp.registry import PATIENT_KIND, Ref
from app.mcp.result import NotFound, ToolResult
from app.mcp.scopes import AccessLevel, level_of
from app.models.activity_log import EntityType
from app.models.patient import Patient

# The primary care physician, shown (and set) like any record's practitioner
PHYSICIAN_REF = Ref("physician", "physician_id", "practitioners")

# What the profile adds to a patient's name and birth date, in the order shown
PROFILE_FIELDS = (
    "gender",
    "relationship_to_self",
    "address",
    "blood_type",
    "height",
    "weight",
)


def patients_readable(principal: McpPrincipal) -> bool:
    """Whether the token may read patient details: the one rule for every tool that does."""
    return level_of(principal.scopes, "patient") >= AccessLevel.READ


def patient_rows(db: Session, principal: McpPrincipal) -> list[Patient]:
    """The token's patients, if it may read patient details; ownership re-checked here."""
    if not patients_readable(principal):
        return []
    return list(
        db.scalars(
            select(Patient)
            .where(
                Patient.id.in_(principal.patient_ids),
                Patient.owner_user_id == principal.user_id,
            )
            .order_by(Patient.last_name, Patient.first_name, Patient.id)
        )
    )


def patient_identity(principal: McpPrincipal, row: Patient) -> dict[str, Any]:
    """What tells one patient from another: the id, the name and the birth date."""
    return {
        "id": encode_id(principal.token_id, "patient", row.id),
        "first_name": row.first_name,
        "last_name": row.last_name,
        "birth_date": read_value("birth_date", row.birth_date),
    }


def patient_profiles(
    db: Session, principal: McpPrincipal, rows: list[Patient]
) -> list[dict[str, Any]]:
    """Patients with their whole profile, and the updated_at an update needs.

    The physician is left out, not null, for a token that cannot read the directory.
    """
    resolved = resolve_refs(db, principal, (PHYSICIAN_REF,), rows)
    items = []
    for row in rows:
        item = patient_identity(principal, row)
        for name in PROFILE_FIELDS:
            item[name] = read_value(name, getattr(row, name))
        if PHYSICIAN_REF.key in resolved:
            item[PHYSICIAN_REF.key] = render_ref(
                principal, PHYSICIAN_REF, resolved, row
            )
        item["updated_at"] = read_value("updated_at", row.updated_at)
        items.append(item)
    return items


def get_patient(db: Session, principal: McpPrincipal, args: GetArgs) -> ToolResult:
    """One patient's profile by the id list_patients gave, as list_patients shows it.

    Raises:
        NotFound: the same answer for a forged id, another token's id, a patient the
            token does not cover or no longer owns, and a token that may not read
            patient details.
    """
    subject = "Patient record"
    if not patients_readable(principal):
        raise NotFound(subject, PATIENT_KIND, "category_not_readable")
    patient_id = decode_id(principal.token_id, "patient", args.record_id)
    if patient_id is None:
        raise NotFound(subject, PATIENT_KIND, "invalid_id")
    row = db.scalars(patient_statement(principal, patient_id)).first()
    if row is None:
        raise NotFound(subject, PATIENT_KIND, "not_found_or_not_allowed")
    return ToolResult(
        {"category": PATIENT_KIND, "record": patient_profiles(db, principal, [row])[0]},
        patient_id=row.id,
        entity_id=row.id,
        entity_type=EntityType.PATIENT,
        description="Agent viewed patient record",
        details={"category": PATIENT_KIND},
    )
