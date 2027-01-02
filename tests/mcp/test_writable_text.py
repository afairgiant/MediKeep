"""Text typed into any writable kind: trimmed, blank is no value, length without spaces.

It runs over every kind in WRITABLES, so a kind added later is held to the same rule.
"""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.mcp.writables import WRITABLES

# The least a create schema needs besides the field under test
MINIMAL = {
    "patients": {"first_name": "Pat", "last_name": "Doe", "birth_date": "1990-01-01"},
    "vitals": {"patient_id": 1, "recorded_date": datetime.now(timezone.utc)},
    "visits": {"patient_id": 1, "reason": "Checkup", "date": "2025-01-01"},
    "lab_results": {"patient_id": 1, "test_name": "CBC"},
    "lab_components": {"lab_result_id": 1, "test_name": "WBC"},
    "medications": {"patient_id": 1, "medication_name": "Lisinopril"},
    "allergies": {"patient_id": 1, "allergen": "Pollen", "severity": "mild"},
    "immunizations": {
        "patient_id": 1,
        "vaccine_name": "Influenza",
        "date_administered": "2025-01-01",
    },
    "medical_equipment": {
        "patient_id": 1,
        "equipment_name": "CPAP machine",
        "equipment_type": "cpap",
    },
    "blood_donations": {
        "patient_id": 1,
        "donation_date": "2025-01-01",
        "donation_type": "whole_blood",
    },
    "conditions": {"patient_id": 1, "diagnosis": "Hypertension", "status": "active"},
    "injuries": {"patient_id": 1, "injury_name": "Sprain", "body_part": "Ankle"},
    "symptoms": {
        "patient_id": 1,
        "symptom_name": "Ache",
        "first_occurrence_date": "2025-01-01",
    },
    "family_history": {"patient_id": 1, "name": "John", "relationship": "father"},
    # Never created through MCP: its update schema stands in
    "imaging_studies": {},
    "treatments": {"patient_id": 1, "treatment_name": "Physical therapy"},
    "family_conditions": {"family_member_id": 1, "condition_name": "Asthma"},
    "symptom_occurrences": {
        "symptom_id": 1,
        "occurrence_date": "2025-01-01",
        "severity": "mild",
    },
    "insurance": {
        "patient_id": 1,
        "insurance_type": "medical",
        "company_name": "Acme Health",
        "member_name": "Pat Doe",
        "member_id": "M-100",
        "effective_date": "2025-01-01",
    },
    "emergency_contacts": {
        "name": "Ann Lee",
        "relationship": "friend",
        "phone_number": "555-0100",
    },
    "practitioners": {"name": "Dr. Ada", "specialty_id": 1},
    "practices": {"name": "Heart Clinic"},
    "pharmacies": {"name": "Corner Pharmacy"},
    "procedures": {
        "patient_id": 1,
        "procedure_name": "Appendectomy",
        "date": "2025-01-01",
        "status": "completed",
    },
}

TEXT_FIELDS = [
    (kind, field.name)
    for kind, spec in WRITABLES.items()
    for field in spec.fields
    if field.kind == "text"
]
OPTIONAL = [
    (kind, name) for kind, name in TEXT_FIELDS if name not in WRITABLES[kind].required
]
NAMES = [(kind, name) for kind, name in TEXT_FIELDS if name in WRITABLES[kind].required]


PHONES = ("phone_number", "secondary_phone", "fax_number")
# Already with a scheme, which the schemas would otherwise add
ADDRESSES = ("website", "patient_portal_url")


def _sample(name, length):
    """Text of that length which the field takes: not every field takes letters."""
    if name in PHONES:
        return "5" * length
    if name in ADDRESSES:
        return "http://" + "a" * max(length - 10, 1) + ".co"
    if name == "email":
        return "a" * (length - 5) + "@b.co"
    return "a" * length


def _checked(kind, name, value, schema_of):
    """The field as the create or update schema keeps it."""
    spec = WRITABLES[kind]
    schema, base = (
        (spec.create_schema, MINIMAL[kind])
        if schema_of == "create"
        else (spec.update_schema, {})
    )
    return getattr(schema.model_validate({**base, name: value}), name)


def test_every_writable_kind_has_a_minimal_record_here():
    assert set(MINIMAL) == set(WRITABLES)


@pytest.mark.parametrize("schema_of", ["create", "update"])
@pytest.mark.parametrize("kind, name", TEXT_FIELDS)
def test_outer_spaces_are_not_kept(kind, name, schema_of):
    sent = _sample(name, 8)

    kept = _checked(kind, name, f"  {sent}  ", schema_of)

    # A code may also be put in capitals; the spaces are what this checks
    assert kept == kept.strip()
    assert kept.lower() == sent


@pytest.mark.parametrize("capitals, padding", [(False, "  "), (True, "")])
@pytest.mark.parametrize("kind, name", TEXT_FIELDS)
def test_update_keeps_the_text_as_create_keeps_it(kind, name, capitals, padding):
    text = _sample(name, 8)
    # An address is refused with its scheme in capitals, on create and update alike
    titled = capitals and name not in ADDRESSES
    value = f"{padding}{text.title() if titled else text}{padding}"

    assert _checked(kind, name, value, "update") == _checked(
        kind, name, value, "create"
    )


def _no_value(kind, name):
    """What blank text is kept as: null, or the empty string for a column that
    cannot be null."""
    field = next(f for f in WRITABLES[kind].fields if f.name == name)
    return "" if field.stored_empty else None


@pytest.mark.parametrize("schema_of", ["create", "update"])
@pytest.mark.parametrize("blank", ["", "   ", " \t "])
@pytest.mark.parametrize("kind, name", OPTIONAL)
def test_blank_text_is_no_value(kind, name, blank, schema_of):
    assert _checked(kind, name, blank, schema_of) == _no_value(kind, name)


@pytest.mark.parametrize("schema_of", ["create", "update"])
# Only spaces: an empty string in a medication update means "not sent"
@pytest.mark.parametrize("blank", ["   ", " \t "])
@pytest.mark.parametrize("kind, name", NAMES)
def test_a_name_of_only_spaces_is_refused(kind, name, blank, schema_of):
    with pytest.raises(ValidationError):
        _checked(kind, name, blank, schema_of)


@pytest.mark.parametrize("schema_of", ["create", "update"])
@pytest.mark.parametrize(
    "kind, name",
    [
        (kind, field.name)
        for kind, spec in WRITABLES.items()
        for field in spec.fields
        if field.kind == "text" and field.max_length
    ],
)
def test_the_length_is_measured_without_outer_spaces(kind, name, schema_of):
    """As the tools measure it, so what they let through the schema accepts."""
    limit = next(f.max_length for f in WRITABLES[kind].fields if f.name == name)

    kept = _checked(kind, name, f"  {_sample(name, limit)}  ", schema_of)

    assert len(kept) == limit
