"""create_ and update_ tools for allergies, conditions, immunizations, medical equipment,
blood donations, insurance, emergency contacts, treatments and the other plain kinds:
what they save, what they refuse, and what they log.

The first part runs one set of checks over every kind in CASES. Then each kind's own
rules; insurance and emergency contacts have theirs in test_write_insurance_contacts.
"""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from dataclasses import dataclass
from datetime import date, timedelta

import pytest

from app.mcp import audit as mcp_audit
from app.mcp.ids import decode_id, encode_id
from app.mcp.registry import REGISTRY
from app.models.activity_log import ActionType
from app.models.clinical import (
    Symptom,
    Allergy,
    BloodDonation,
    Condition,
    Immunization,
    StandardizedVaccine,
    Medication,
)
from app.models.family import FamilyMember
from app.models.injuries import Injury
from app.models.patient import EmergencyContact, Insurance
from app.models.procedures import MedicalEquipment, Treatment
from app.schemas.medical_equipment import EQUIPMENT_TYPES
from tests.row_lock_recorder import recorded_locks
from tests.mcp.conftest import call_tool, make_patient, tool_data, tool_error
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_write_tools import _agent_entries, _opaque, _rpc, _tools

TODAY = date.today()
# The schemas allow a day ahead, for a person's time zone, so a clear miss is a month
NEXT_MONTH = TODAY + timedelta(days=30)
WRITE_THESE = {
    **READ_EVERYTHING,
    "allergies": "write",
    "blood_donations": "write",
    "conditions": "write",
    "emergency_contacts": "write",
    "family_history": "write",
    "immunizations": "write",
    "injuries": "write",
    "insurance": "write",
    "medical_equipment": "write",
    "symptoms": "write",
    "treatments": "write",
}
PRACTITIONER_NOT_FOUND = (
    "Referenced practitioner record could not be found or does not exist."
)
MEDICATION_NOT_FOUND = (
    "Referenced medication record could not be found or does not exist."
)
CHANGED_SINCE = "The record changed since you read it"


@dataclass
class Case:  # pylint: disable=too-many-instance-attributes
    """One kind: a small valid record, a record with every field, and what to expect."""

    kind: str
    model: type
    # The least a create needs
    record: dict
    # Every field, as an agent might send it, and the columns it should be stored as
    full: dict
    stored: dict
    # A change to one field, and the column it sets
    change: dict
    # Fields that cannot be cleared (an update with null is refused)
    never_null: tuple
    # Fields an update clears with null, and what a cleared one is stored as
    clearable: tuple
    # What a clearing stores, if not null
    emptied: dict
    # Fields a create takes and an update does not offer
    fixed: tuple = ()


CASES = [
    Case(
        kind="allergies",
        model=Allergy,
        record={"allergen": "Penicillin", "severity": "severe"},
        full={
            "allergen": "  Peanut ",
            "reaction": "Hives",
            "severity": "Moderate",
            "onset_date": "2020-02-03",
            "status": "Resolved",
            "notes": "Carries an auto-injector",
            "tags": ["Food"],
        },
        stored={
            "allergen": "Peanut",
            "reaction": "Hives",
            "severity": "moderate",
            "onset_date": date(2020, 2, 3),
            "status": "resolved",
            "notes": "Carries an auto-injector",
            "tags": ["food"],
        },
        change={"reaction": "Swelling"},
        never_null=("allergen", "severity", "status"),
        clearable=("onset_date", "notes", "tags", "reaction"),
        emptied={"reaction": "", "tags": []},
    ),
    Case(
        kind="conditions",
        model=Condition,
        record={"diagnosis": "Hypertension"},
        full={
            "diagnosis": " Type 2 diabetes ",
            "condition_name": "Diabetes",
            "status": "Chronic",
            "severity": "Moderate",
            "onset_date": "2015-05-01",
            "end_date": "2016-01-01",
            "icd10_code": " E11.9 ",
            "snomed_code": "44054006",
            "code_description": "Type 2 diabetes mellitus",
            "notes": "Diet controlled",
            "tags": ["Metabolic"],
        },
        stored={
            "diagnosis": "Type 2 diabetes",
            "condition_name": "Diabetes",
            "status": "chronic",
            "severity": "moderate",
            "onset_date": date(2015, 5, 1),
            "end_date": date(2016, 1, 1),
            "icd10_code": "E11.9",
            "snomed_code": "44054006",
            "code_description": "Type 2 diabetes mellitus",
            "notes": "Diet controlled",
            "tags": ["metabolic"],
        },
        change={"notes": "Monitor weekly"},
        never_null=("diagnosis", "status"),
        clearable=("condition_name", "severity", "onset_date", "icd10_code", "tags"),
        emptied={"tags": []},
    ),
    Case(
        kind="immunizations",
        model=Immunization,
        record={"vaccine_name": "Influenza", "date_administered": "2025-01-10"},
        full={
            "vaccine_name": " Tetanus ",
            "vaccine_trade_name": "Tenivac",
            "date_administered": "2024-03-04",
            "dose_number": 2,
            "lot_number": " L123 ",
            "ndc_number": "49281-0215-10",
            "manufacturer": "Sanofi",
            "site": "Left_Arm",
            "route": "Intramuscular",
            "expiration_date": "2026-03-04",
            "location": "Corner Pharmacy",
            "notes": "No reaction",
            "tags": ["Booster"],
        },
        stored={
            "vaccine_name": "Tetanus",
            "vaccine_trade_name": "Tenivac",
            "date_administered": date(2024, 3, 4),
            "dose_number": 2,
            "lot_number": "L123",
            "ndc_number": "49281-0215-10",
            "manufacturer": "Sanofi",
            "site": "left_arm",
            "route": "intramuscular",
            "expiration_date": date(2026, 3, 4),
            "location": "Corner Pharmacy",
            "notes": "No reaction",
            "tags": ["booster"],
        },
        change={"lot_number": "ABC123"},
        never_null=("vaccine_name", "date_administered"),
        clearable=("dose_number", "site", "route", "expiration_date", "notes", "tags"),
        emptied={"tags": []},
    ),
    Case(
        kind="medical_equipment",
        model=MedicalEquipment,
        record={"equipment_name": "CPAP machine", "equipment_type": "cpap"},
        full={
            "equipment_name": " ResMed AirSense 11 ",
            "equipment_type": "CPAP",
            "manufacturer": "ResMed",
            "model_number": "AS11",
            "serial_number": "SN-0042",
            "prescribed_date": "2024-01-02",
            "last_service_date": "2024-06-01",
            "next_service_date": "2025-06-01",
            "usage_instructions": "Nightly",
            "status": "Replaced",
            "supplier": "Home Medical Supply",
            "notes": "Mask size M",
            "tags": ["Sleep"],
        },
        stored={
            "equipment_name": "ResMed AirSense 11",
            "equipment_type": "cpap",
            "manufacturer": "ResMed",
            "model_number": "AS11",
            "serial_number": "SN-0042",
            "prescribed_date": date(2024, 1, 2),
            "last_service_date": date(2024, 6, 1),
            "next_service_date": date(2025, 6, 1),
            "usage_instructions": "Nightly",
            "status": "replaced",
            "supplier": "Home Medical Supply",
            "notes": "Mask size M",
            "tags": ["sleep"],
        },
        change={"model_number": "AS11-B"},
        never_null=("equipment_name", "equipment_type", "status"),
        clearable=("manufacturer", "prescribed_date", "next_service_date", "tags"),
        emptied={"tags": []},
    ),
    Case(
        kind="blood_donations",
        model=BloodDonation,
        record={"donation_date": "2025-01-10", "donation_type": "whole_blood"},
        full={
            "donation_date": "2024-11-12",
            "donation_type": "Plasma",
            "location": " Red Cross ",
            "systolic_bp": 118,
            "diastolic_bp": 76,
            "temperature": 98.2,
            "hemoglobin": 14.1,
            "notes": "Felt fine",
            "tags": ["Routine"],
        },
        stored={
            "donation_date": date(2024, 11, 12),
            "donation_type": "plasma",
            "location": "Red Cross",
            "systolic_bp": 118,
            "diastolic_bp": 76,
            "temperature": 98.2,
            "hemoglobin": 14.1,
            "notes": "Felt fine",
            "tags": ["routine"],
        },
        change={"location": "Blood bank"},
        never_null=("donation_date", "donation_type"),
        clearable=("location", "systolic_bp", "temperature", "hemoglobin", "tags"),
        emptied={"tags": []},
    ),
    Case(
        kind="injuries",
        model=Injury,
        record={"injury_name": "Sprained ankle", "body_part": "Ankle"},
        full={
            "injury_name": " Broken toe ",
            "body_part": " Left foot ",
            "laterality": "Left",
            "date_of_injury": "2024-05-06",
            "mechanism": "Dropped a box",
            "severity": "Moderate",
            "status": "Healing",
            "treatment_received": "Taped",
            "recovery_notes": "Less swelling",
            "notes": "Wear stiff shoes",
            "tags": ["Home"],
        },
        stored={
            "injury_name": "Broken toe",
            "body_part": "Left foot",
            "laterality": "left",
            "date_of_injury": date(2024, 5, 6),
            "mechanism": "Dropped a box",
            "severity": "moderate",
            "status": "healing",
            "treatment_received": "Taped",
            "recovery_notes": "Less swelling",
            "notes": "Wear stiff shoes",
            "tags": ["home"],
        },
        change={"recovery_notes": "Walking again"},
        never_null=("injury_name", "body_part", "status"),
        clearable=("laterality", "date_of_injury", "severity", "notes", "tags"),
        emptied={"tags": []},
    ),
    Case(
        kind="symptoms",
        model=Symptom,
        record={"symptom_name": "Migraine", "first_occurrence_date": "2024-01-05"},
        full={
            "symptom_name": " Back pain ",
            "category": " Musculoskeletal ",
            "status": "resolved",
            "is_chronic": True,
            "first_occurrence_date": "2023-02-03",
            "resolved_date": "2024-02-03",
            "typical_triggers": [" Heavy Lifting ", "Heavy Lifting", "Cold"],
            "general_notes": "Lower back",
            "tags": ["Home"],
        },
        stored={
            "symptom_name": "Back pain",
            "category": "Musculoskeletal",
            "status": "resolved",
            "is_chronic": True,
            "first_occurrence_date": date(2023, 2, 3),
            "last_occurrence_date": None,
            "resolved_date": date(2024, 2, 3),
            "typical_triggers": ["Heavy Lifting", "Cold"],
            "general_notes": "Lower back",
            "tags": ["home"],
        },
        change={"general_notes": "Better with rest"},
        never_null=("symptom_name", "first_occurrence_date", "status", "is_chronic"),
        clearable=("category", "resolved_date", "typical_triggers", "tags"),
        emptied={"typical_triggers": [], "tags": []},
    ),
    Case(
        kind="insurance",
        model=Insurance,
        record={
            "insurance_type": "medical",
            "company_name": "Acme Health",
            "member_name": "Pat Doe",
            "member_id": "M-100",
            "effective_date": "2025-01-01",
        },
        full={
            "insurance_type": "Medical",
            "company_name": " Acme Health ",
            "employer_group": "Initech",
            "member_name": "Pat Doe",
            "member_id": " M-100 ",
            "group_number": "G-7",
            "plan_name": "Silver",
            "policy_holder_name": "Sam Doe",
            "relationship_to_holder": "Spouse",
            "effective_date": "2024-01-01",
            "expiration_date": "2027-01-01",
            "status": "Pending",
            "is_primary": True,
            "coverage_details": {"plan_type": "PPO", "copay_specialist": 40},
            "contact_info": {"customer_service_phone": " 800 555 0100 "},
            "notes": "Card in wallet",
            "tags": ["Work"],
        },
        stored={
            "insurance_type": "medical",
            "company_name": "Acme Health",
            "employer_group": "Initech",
            "member_name": "Pat Doe",
            "member_id": "M-100",
            "group_number": "G-7",
            "plan_name": "Silver",
            "policy_holder_name": "Sam Doe",
            "relationship_to_holder": "spouse",
            "effective_date": date(2024, 1, 1),
            "expiration_date": date(2027, 1, 1),
            "status": "pending",
            "is_primary": True,
            "coverage_details": {"plan_type": "ppo", "copay_specialist": 40},
            "contact_info": {"customer_service_phone": "800 555 0100"},
            "notes": "Card in wallet",
            "tags": ["work"],
        },
        change={"plan_name": "Gold Plus"},
        fixed=("insurance_type",),
        never_null=(
            "company_name",
            "member_name",
            "member_id",
            "effective_date",
            "status",
            "is_primary",
            "coverage_details",
            "contact_info",
        ),
        clearable=(
            "employer_group",
            "group_number",
            "plan_name",
            "relationship_to_holder",
            "expiration_date",
            "notes",
            "tags",
        ),
        emptied={"tags": []},
    ),
    Case(
        kind="emergency_contacts",
        model=EmergencyContact,
        record={
            "name": "Ann Lee",
            "relationship": "friend",
            "phone_number": "555-0100",
        },
        full={
            "name": " Sam Roe ",
            "relationship": "Spouse",
            "phone_number": " 555 0101 ",
            "secondary_phone": "+1 (555) 010-2",
            "email": " Sam@Example.com ",
            "is_primary": True,
            "is_active": False,
            "address": "1 High Street",
            "notes": "Weekdays only",
        },
        stored={
            "name": "Sam Roe",
            "relationship": "spouse",
            "phone_number": "555 0101",
            "secondary_phone": "+1 (555) 010-2",
            "email": "sam@example.com",
            "is_primary": True,
            "is_active": False,
            "address": "1 High Street",
            "notes": "Weekdays only",
        },
        change={"address": "2 Low Street"},
        never_null=(
            "name",
            "relationship",
            "phone_number",
            "is_primary",
            "is_active",
        ),
        clearable=("secondary_phone", "email", "address", "notes"),
        emptied={},
    ),
    Case(
        kind="family_history",
        model=FamilyMember,
        record={"name": "John", "relationship": "father"},
        full={
            "name": " Mary Jones ",
            "relationship": "mother",
            "gender": "female",
            "birth_year": 1950,
            "death_year": 2020,
            "is_deceased": True,
            "notes": "Moved abroad",
        },
        stored={
            "name": "Mary Jones",
            "relationship": "mother",
            "gender": "female",
            "birth_year": 1950,
            "death_year": 2020,
            "is_deceased": True,
            "notes": "Moved abroad",
        },
        change={"notes": "Changed"},
        never_null=("name", "relationship", "is_deceased"),
        clearable=("gender", "birth_year", "death_year", "notes"),
        emptied={},
    ),
    Case(
        kind="treatments",
        model=Treatment,
        record={"treatment_name": "Physical therapy"},
        full={
            "treatment_name": " Knee rehabilitation ",
            "treatment_type": " physical_therapy ",
            "status": "On_Hold",
            "mode": "advanced",
            "start_date": "2024-02-01",
            "end_date": "2024-05-01",
            "dosage": "1 session",
            "frequency": "Weekly",
            "description": "Strength work",
            "treatment_category": "outpatient",
            "location": "City Clinic",
            "outcome": "Full range of motion",
            "notes": "Bring shorts",
            "tags": ["Knee"],
        },
        stored={
            "treatment_name": "Knee rehabilitation",
            "treatment_type": "physical_therapy",
            "status": "on_hold",
            "mode": "advanced",
            "start_date": date(2024, 2, 1),
            "end_date": date(2024, 5, 1),
            "dosage": "1 session",
            "frequency": "Weekly",
            "description": "Strength work",
            "treatment_category": "outpatient",
            "location": "City Clinic",
            "outcome": "Full range of motion",
            "notes": "Bring shorts",
            "tags": ["knee"],
        },
        change={"notes": "Changed"},
        never_null=("treatment_name", "status", "mode"),
        clearable=(
            "treatment_type",
            "start_date",
            "end_date",
            "dosage",
            "frequency",
            "description",
            "treatment_category",
            "location",
            "outcome",
            "notes",
            "tags",
        ),
        emptied={"tags": []},
    ),
]
IDS = [case.kind for case in CASES]
REQUIRED = [(case.kind, name) for case in CASES for name in case.record]
BY_KIND = {case.kind: case for case in CASES}


@pytest.fixture
def writer(world):
    """(token, secret) that may write these kinds and read everything else."""
    world.set_matrix(WRITE_THESE)
    return world.token_with(None, name="Records")


def _create(world, writer, kind, **record):
    """The create call's raw result."""
    return call_tool(
        world.client,
        writer[1],
        f"create_{kind}",
        {"record": {**BY_KIND[kind].record, **record}},
    )


def _new(world, writer, kind, **record):
    """A record created through the tool, as it came back."""
    result = _create(world, writer, kind, **record)
    assert result.get("isError") is not True, result
    return result["structuredContent"]["record"]


def _row(db, token, kind, opaque_id):
    db.expire_all()
    return db.get(BY_KIND[kind].model, decode_id(token.id, kind, opaque_id))


def _change(world, writer, kind, record, changes, updated_at="read"):
    return call_tool(
        world.client,
        writer[1],
        f"update_{kind}",
        {
            "id": record["id"],
            "updated_at": record["updated_at"] if updated_at == "read" else updated_at,
            "changes": changes,
        },
    )


def _fine(result):
    assert result.get("isError") is not True, result
    return result["structuredContent"]["record"]


def _error_of(result):
    assert result.get("isError") is True, result
    return result["content"][0]["text"]


def _count(db, kind):
    db.expire_all()
    return db.query(BY_KIND[kind].model).count()


def _not_found(kind):
    return f"{REGISTRY[kind].label} record could not be found or does not exist."


def _snapshot(row):
    """Every column but the ones a write moves."""
    return {
        column.name: getattr(row, column.name)
        for column in row.__table__.columns
        if column.name != "updated_at"
    }


def _directory_id(world, writer, category):
    (item,) = tool_data(
        world.client, writer[1], "list_records", {"category": category}
    )["items"]
    return item["id"]


@pytest.mark.parametrize("kind", IDS)
class TestEveryKind:
    def test_the_tools_are_listed_only_for_a_token_that_may_write(
        self, world, writer, kind
    ):
        assert f"create_{kind}" not in _tools(world.client, world.secret)

        listed = _tools(world.client, writer[1])

        assert listed[f"create_{kind}"]["annotations"]["destructiveHint"] is False
        assert listed[f"update_{kind}"]["annotations"]["destructiveHint"] is True

    def test_writing_another_kind_does_not_grant_them(self, world, kind):
        others = {k: "write" for k in IDS if k != kind}
        world.set_matrix({**READ_EVERYTHING, **others})
        _, secret = world.token_with(None)

        answer = _rpc(
            world.client,
            secret,
            "tools/call",
            {"name": f"create_{kind}", "arguments": {"record": BY_KIND[kind].record}},
        )

        assert f"create_{kind}" not in _tools(world.client, secret)
        assert answer["error"]["message"] == f"Unknown tool: create_{kind}"

    def test_the_tools_offer_what_must_be_given_and_what_cannot_be_cleared(
        self, world, writer, kind
    ):
        case = BY_KIND[kind]
        listed = _tools(world.client, writer[1])

        create = listed[f"create_{kind}"]["inputSchema"]["properties"]["record"]
        update = listed[f"update_{kind}"]["inputSchema"]["properties"]["changes"]

        assert sorted(create["required"]) == sorted(case.record)
        assert set(update["properties"]) >= set(case.full) - set(case.fixed)
        assert not set(update["properties"]) & set(case.fixed)
        for name in case.never_null:
            assert "null" not in update["properties"][name]["type"]
        for name in case.clearable:
            assert "null" in update["properties"][name]["type"]

    def test_a_record_is_saved_with_every_field(self, world, writer, db_session, kind):
        case = BY_KIND[kind]
        token = writer[0]

        record = _new(world, writer, kind, **case.full)

        row = _row(db_session, token, kind, record["id"])
        assert row.patient_id == world.patient.id
        for column, value in case.stored.items():
            assert getattr(row, column) == value, column
        assert record["id"] and record["updated_at"]

    @pytest.mark.parametrize("name", ["patient_id", "id", "bogus"])
    def test_an_unknown_field_is_refused(self, world, writer, db_session, kind, name):
        before = _count(db_session, kind)

        error = _error_of(_create(world, writer, kind, **{name: 1}))

        assert "Unknown field" in error or f"{name} cannot be set" in error
        assert _count(db_session, kind) == before

    def test_only_the_fields_sent_change(self, world, writer, db_session, kind):
        case = BY_KIND[kind]
        record = _new(world, writer, kind, **case.full)
        before = _snapshot(_row(db_session, writer[0], kind, record["id"]))

        _fine(_change(world, writer, kind, record, case.change))

        after = _snapshot(_row(db_session, writer[0], kind, record["id"]))
        changed = {name for name in before if before[name] != after[name]}
        assert changed == set(case.change)

    def test_what_a_record_always_has_cannot_be_cleared(
        self, world, writer, db_session, kind
    ):
        case = BY_KIND[kind]
        record = _new(world, writer, kind, **case.full)

        for name in case.never_null:
            error = _error_of(_change(world, writer, kind, record, {name: None}))
            assert error == f"{name} cannot be cleared."

    def test_other_fields_can_be_cleared(self, world, writer, db_session, kind):
        case = BY_KIND[kind]
        record = _new(world, writer, kind, **case.full)

        for name in case.clearable:
            record = _fine(_change(world, writer, kind, record, {name: None}))

        row = _row(db_session, writer[0], kind, record["id"])
        for name in case.clearable:
            assert getattr(row, name) == case.emptied.get(name), name

    def test_a_change_made_since_the_read_writes_nothing(
        self, world, writer, db_session, kind
    ):
        case = BY_KIND[kind]
        record = _new(world, writer, kind, **case.full)
        row = _row(db_session, writer[0], kind, record["id"])
        columns = case.model.__table__.columns
        # A symptom calls its notes "general_notes"
        setattr(row, "notes" if "notes" in columns else "general_notes", "Elsewhere")
        db_session.commit()
        before = _snapshot(_row(db_session, writer[0], kind, record["id"]))

        result = _change(world, writer, kind, record, case.change)

        assert CHANGED_SINCE in _error_of(result)
        assert _snapshot(_row(db_session, writer[0], kind, record["id"])) == before

    def test_another_patients_record_reads_like_a_forged_id(
        self, world, writer, db_session, kind
    ):
        case = BY_KIND[kind]
        outside = make_patient(db_session, world.user, "Outside")
        theirs = _make_row(case, outside.id)
        db_session.add(theirs)
        db_session.commit()
        record = _new(world, writer, kind)
        before = _snapshot(theirs)

        answers = [
            _error_of(
                _change(world, writer, kind, {**record, "id": opaque}, case.change)
            )
            for opaque in (encode_id(writer[0].id, kind, theirs.id), "made_up")
        ]

        assert answers == [_not_found(kind)] * 2
        db_session.refresh(theirs)
        assert _snapshot(theirs) == before

    def test_a_create_and_an_update_are_logged_as_the_agents(
        self, world, writer, db_session, kind
    ):
        case = BY_KIND[kind]
        record = _new(world, writer, kind, **case.full)

        _fine(_change(world, writer, kind, record, case.change))

        created, updated = _agent_entries(db_session)
        assert (created.action, updated.action) == (
            ActionType.CREATED,
            ActionType.UPDATED,
        )
        assert created.entity_type == updated.entity_type == REGISTRY[kind].entity_type
        assert created.patient_id == world.patient.id
        assert created.mcp_token_id == writer[0].id
        assert created.event_metadata["tool"] == f"create_{kind}"
        for text in ("Carries an auto-injector", "Diet controlled", "Mask size M"):
            assert text not in str(created.event_metadata)
        assert list(case.change.values())[0] not in str(updated.event_metadata)

    def test_when_the_entry_cannot_be_written_nothing_is_saved(
        self, world, writer, db_session, monkeypatch, kind
    ):
        monkeypatch.setattr(mcp_audit, "log_crud_activity", lambda *a, **k: False)
        before = _count(db_session, kind)

        error = _error_of(_create(world, writer, kind))

        assert error.startswith("Something went wrong")
        assert _count(db_session, kind) == before
        assert _agent_entries(db_session) == []


@pytest.mark.parametrize("kind, name", REQUIRED)
def test_what_is_required_must_be_given(world, writer, db_session, kind, name):
    record = {k: v for k, v in BY_KIND[kind].record.items() if k != name}
    before = _count(db_session, kind)

    error = _error_of(
        call_tool(world.client, writer[1], f"create_{kind}", {"record": record})
    )

    assert name in error
    assert _count(db_session, kind) == before


def _make_row(case, patient_id):
    """A stored record of this kind, as a web user might have saved it."""
    base = {
        "allergies": {"allergen": "Dust", "severity": "mild", "reaction": ""},
        "conditions": {"diagnosis": "Asthma", "status": "active"},
        "immunizations": {"vaccine_name": "MMR", "date_administered": date(2020, 1, 1)},
        "medical_equipment": {
            "equipment_name": "Cane",
            "equipment_type": "cane",
            "status": "active",
        },
        "blood_donations": {
            "donation_date": date(2020, 1, 1),
            "donation_type": "plasma",
        },
        "insurance": {
            "insurance_type": "medical",
            "company_name": "Old Mutual",
            "member_name": "Old",
            "member_id": "O-1",
            "effective_date": date(2020, 1, 1),
        },
        "injuries": {"injury_name": "Old sprain", "body_part": "Knee"},
        "family_history": {"name": "Old Aunt", "relationship": "aunt"},
        "treatments": {"treatment_name": "Old therapy", "status": "active"},
        "symptoms": {
            "symptom_name": "Old ache",
            "first_occurrence_date": date(2020, 1, 1),
        },
        "emergency_contacts": {
            "name": "Old Friend",
            "relationship": "friend",
            "phone_number": "555-0199",
        },
    }[case.kind]
    return case.model(patient_id=patient_id, **base)


def _stored(world, writer, db, kind, **columns):
    """A record saved directly, as an older or web-made one, read back as the tool
    shows it."""
    row = _make_row(BY_KIND[kind], world.patient.id)
    for name, value in columns.items():
        setattr(row, name, value)
    db.add(row)
    db.commit()
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {"category": kind, "id": _opaque(writer[0], kind, row)},
    )["record"]


class TestTreatments:
    def test_a_new_treatment_is_planned_and_simple(self, world, writer, db_session):
        record = _new(world, writer, "treatments", start_date=NEXT_MONTH.isoformat())

        row = _row(db_session, writer[0], "treatments", record["id"])
        assert (row.status, row.mode) == ("planned", "simple")
        assert row.start_date == NEXT_MONTH

    @pytest.mark.parametrize(
        "values",
        [
            {"status": "active", "start_date": NEXT_MONTH.isoformat()},
            {"start_date": "2024-05-02", "end_date": "2024-05-01"},
            {"treatment_name": " a "},
            {"status": "on-hold"},
            {"mode": "outpatient"},
            {"dosage": "x" * 201},
        ],
    )
    def test_what_cannot_be_is_not_created(self, world, writer, db_session, values):
        before = _count(db_session, "treatments")

        _error_of(_create(world, writer, "treatments", **values))

        assert _count(db_session, "treatments") == before

    def test_a_future_treatment_cannot_be_made_active(self, world, writer, db_session):
        record = _new(world, writer, "treatments", start_date=NEXT_MONTH.isoformat())

        error = _error_of(
            _change(world, writer, "treatments", record, {"status": "active"})
        )

        assert "cannot be in the future" in error
        row = _row(db_session, writer[0], "treatments", record["id"])
        assert row.status == "planned"

    def test_a_stored_mode_that_is_not_offered_does_not_block_other_changes(
        self, world, writer, db_session
    ):
        record = _stored(world, writer, db_session, "treatments", mode="outpatient")

        _fine(_change(world, writer, "treatments", record, {"notes": "Moved"}))

        row = _row(db_session, writer[0], "treatments", record["id"])
        assert (row.mode, row.notes) == ("outpatient", "Moved")

    def test_it_names_a_condition_and_a_practitioner_of_the_patient(
        self, world, writer, db_session
    ):
        condition = _directory_id(world, writer, "conditions")
        doctor = _directory_id(world, writer, "practitioners")

        record = _new(
            world, writer, "treatments", condition=condition, practitioner=doctor
        )

        row = _row(db_session, writer[0], "treatments", record["id"])
        assert row.condition_id == world.records["conditions"].id
        assert row.practitioner_id is not None

    def test_another_patients_condition_is_not_found(self, world, writer, db_session):
        other = make_patient(db_session, world.user, first_name="Other")
        theirs = Condition(patient_id=other.id, diagnosis="Theirs", status="active")
        db_session.add(theirs)
        db_session.commit()
        before = _count(db_session, "treatments")

        error = _error_of(
            _create(
                world,
                writer,
                "treatments",
                condition=_opaque(writer[0], "conditions", theirs),
            )
        )

        assert "could not be found" in error
        assert _count(db_session, "treatments") == before


class TestAllergies:
    def test_only_a_changed_medication_is_locked(self, world, writer, db_session):
        """Locking the one the allergy already names deadlocks with its delete: the
        delete holds the medication and waits for the allergy. SQLite ignores row
        locks, so the locks asked for are checked."""
        allergy = world.records["allergies"]
        current = _opaque(writer[0], "medications", world.records["medications"])
        second = Medication(
            patient_id=world.patient.id, medication_name="Aspirin", status="active"
        )
        db_session.add(second)
        db_session.commit()
        other = _opaque(writer[0], "medications", second)

        def update(medication):
            """The locks the update asked for."""
            opaque = _opaque(writer[0], "allergies", allergy)
            seen = tool_data(
                world.client,
                writer[1],
                "get_record",
                {"category": "allergies", "id": opaque},
            )["record"]["updated_at"]
            with recorded_locks() as locked:
                tool_data(
                    world.client,
                    writer[1],
                    "update_allergies",
                    {
                        "id": opaque,
                        "updated_at": seen,
                        "changes": {"medication": medication},
                    },
                )
            return locked

        assert update(current) == ["patients", "allergies"]
        assert update(other) == ["patients", "allergies", "medications"]

    def test_no_reaction_is_the_empty_text_the_form_saves(
        self, world, writer, db_session
    ):
        for given in ({}, {"reaction": None}, {"reaction": "  "}):
            record = _new(world, writer, "allergies", **given)
            row = _row(db_session, writer[0], "allergies", record["id"])
            assert row.reaction == ""

    def test_a_reaction_is_cleared_to_the_empty_text(self, world, writer, db_session):
        record = _new(world, writer, "allergies", reaction="Hives")

        _fine(_change(world, writer, "allergies", record, {"reaction": None}))

        assert _row(db_session, writer[0], "allergies", record["id"]).reaction == ""

    def test_a_new_allergy_is_active_unless_a_status_is_sent(
        self, world, writer, db_session
    ):
        plain = _new(world, writer, "allergies")
        sent = _new(world, writer, "allergies", status="unconfirmed")

        assert [
            _row(db_session, writer[0], "allergies", r["id"]).status
            for r in (plain, sent)
        ] == ["active", "unconfirmed"]

    @pytest.mark.parametrize(
        "bad",
        [
            {"severity": "critical"},
            {"status": "gone"},
            {"onset_date": NEXT_MONTH.isoformat()},
            {"allergen": "x"},
            {"reaction": "r" * 501},
            {"reaction_type": "skin"},
        ],
    )
    def test_bad_values_are_refused(self, world, writer, db_session, bad):
        before = _count(db_session, "allergies")

        _error_of(_create(world, writer, "allergies", **bad))

        assert _count(db_session, "allergies") == before

    def test_the_form_s_own_severities_are_accepted(self, world, writer):
        for severity in ("none", "mild", "moderate", "severe", "life-threatening"):
            _new(world, writer, "allergies", severity=severity)

    def test_a_medication_is_set_changed_and_cleared(self, world, writer, db_session):
        medication = _directory_id(world, writer, "medications")
        record = _new(world, writer, "allergies")

        set_ = _fine(
            _change(world, writer, "allergies", record, {"medication": medication})
        )
        assert (
            _row(db_session, writer[0], "allergies", record["id"]).medication_id
            == world.records["medications"].id
        )
        assert set_["medication"]["name"]

        cleared = _change(world, writer, "allergies", set_, {"medication": None})

        _fine(cleared)
        assert (
            _row(db_session, writer[0], "allergies", record["id"]).medication_id is None
        )

    def test_a_medication_that_is_not_the_tokens_reads_like_a_forged_id(
        self, world, writer, db_session
    ):
        forged = encode_id(
            world.token.id, "medications", world.records["medications"].id
        )
        before = _count(db_session, "allergies")

        errors = [
            _error_of(_create(world, writer, "allergies", medication=value))
            for value in ("medi_made-up", forged)
        ]

        assert errors == [MEDICATION_NOT_FOUND] * 2
        assert _count(db_session, "allergies") == before

    def test_a_reaction_stored_as_null_by_an_old_version_does_not_block_a_change(
        self, world, writer, db_session
    ):
        record = _stored(world, writer, db_session, "allergies", notes="Before")

        _fine(_change(world, writer, "allergies", record, {"notes": "After"}))

        assert _row(db_session, writer[0], "allergies", record["id"]).notes == "After"


class TestConditions:
    def test_a_new_condition_is_active_unless_a_status_is_sent(
        self, world, writer, db_session
    ):
        plain = _new(world, writer, "conditions")
        sent = _new(world, writer, "conditions", status="recurrence")

        assert [
            _row(db_session, writer[0], "conditions", r["id"]).status
            for r in (plain, sent)
        ] == ["active", "recurrence"]

    def test_the_backends_own_statuses_are_accepted(self, world, writer):
        for status in (
            "active",
            "inactive",
            "resolved",
            "chronic",
            "recurrence",
            "relapse",
        ):
            _new(world, writer, "conditions", status=status)

    @pytest.mark.parametrize(
        "bad, message",
        [
            ({"status": "gone"}, "status must be one of"),
            ({"severity": "critical"}, "severity must be one of"),
            (
                {"onset_date": NEXT_MONTH.isoformat()},
                "Onset date cannot be in the future",
            ),
            ({"end_date": NEXT_MONTH.isoformat()}, "End date cannot be in the future"),
            (
                {"onset_date": "2020-05-01", "end_date": "2020-04-30"},
                "End date cannot be before onset date",
            ),
            ({"diagnosis": "x"}, "diagnosis"),
            ({"icd10_code": "I" * 11}, "icd10_code"),
            ({"snomed_code": "1" * 21}, "snomed_code"),
        ],
    )
    def test_bad_values_are_refused(self, world, writer, db_session, bad, message):
        before = _count(db_session, "conditions")

        error = _error_of(_create(world, writer, "conditions", **bad))

        assert message in error
        assert _count(db_session, "conditions") == before

    def test_the_end_and_onset_are_checked_against_the_stored_other(
        self, world, writer, db_session
    ):
        record = _new(
            world, writer, "conditions", onset_date="2020-05-01", end_date="2020-06-01"
        )

        late_onset = _change(
            world, writer, "conditions", record, {"onset_date": "2020-07-01"}
        )
        early_end = _change(
            world, writer, "conditions", record, {"end_date": "2020-04-01"}
        )

        assert "End date cannot be before onset date" in _error_of(late_onset)
        assert "End date cannot be before onset date" in _error_of(early_end)
        row = _row(db_session, writer[0], "conditions", record["id"])
        assert (row.onset_date, row.end_date) == (date(2020, 5, 1), date(2020, 6, 1))

    def test_a_stored_fault_does_not_block_other_changes(
        self, world, writer, db_session
    ):
        record = _stored(
            world,
            writer,
            db_session,
            "conditions",
            onset_date=date(2020, 5, 1),
            end_date=date(2020, 4, 1),
            notes="Before",
        )

        _fine(_change(world, writer, "conditions", record, {"notes": "After"}))

        assert _row(db_session, writer[0], "conditions", record["id"]).notes == "After"

    def test_a_practitioner_is_set_and_cleared(self, world, writer, db_session):
        doctor = _directory_id(world, writer, "practitioners")
        record = _new(world, writer, "conditions", practitioner=doctor)
        row = _row(db_session, writer[0], "conditions", record["id"])
        assert row.practitioner_id == world.directory["practitioners"].id

        _fine(_change(world, writer, "conditions", record, {"practitioner": None}))

        assert (
            _row(db_session, writer[0], "conditions", record["id"]).practitioner_id
            is None
        )

    def test_a_practitioner_that_is_not_the_tokens_reads_like_a_forged_id(
        self, world, writer, db_session
    ):
        pharmacy = encode_id(
            writer[0].id, "pharmacies", world.directory["pharmacies"].id
        )
        before = _count(db_session, "conditions")

        errors = [
            _error_of(_create(world, writer, "conditions", practitioner=value))
            for value in ("prac_made-up", pharmacy)
        ]

        assert errors == [PRACTITIONER_NOT_FOUND] * 2
        assert _count(db_session, "conditions") == before


class TestImmunizations:
    def test_a_record_is_matched_to_the_vaccine_library_by_name(
        self, world, writer, db_session
    ):
        vaccine = StandardizedVaccine(
            vaccine_name="Influenza", short_name="Flu", common_names=["flu shot"]
        )
        db_session.add(vaccine)
        db_session.commit()

        matched = _new(world, writer, "immunizations", vaccine_name="Influenza")
        other = _new(world, writer, "immunizations", vaccine_name="Mystery")

        assert (
            _row(
                db_session, writer[0], "immunizations", matched["id"]
            ).standardized_vaccine_id
            == vaccine.id
        )
        assert (
            _row(
                db_session, writer[0], "immunizations", other["id"]
            ).standardized_vaccine_id
            is None
        )

        _fine(_change(world, writer, "immunizations", other, {"vaccine_name": "Flu"}))
        _fine(
            _change(
                world,
                writer,
                "immunizations",
                matched,
                {"lot_number": "L1"},
            )
        )
        assert (
            _row(
                db_session, writer[0], "immunizations", other["id"]
            ).standardized_vaccine_id
            == vaccine.id
        )
        assert (
            _row(
                db_session, writer[0], "immunizations", matched["id"]
            ).standardized_vaccine_id
            == vaccine.id
        )

    @pytest.mark.parametrize(
        "bad, message",
        [
            ({"date_administered": NEXT_MONTH.isoformat()}, "cannot be in the future"),
            (
                {"date_administered": "2025-01-10", "expiration_date": "2025-01-09"},
                "Expiration date cannot be before administration date",
            ),
            ({"dose_number": 0}, "dose_number"),
            ({"dose_number": 2**31}, "dose_number"),
            ({"route": "inhalation"}, "route must be one of"),
            ({"site": "forehead"}, "site must be one of"),
            ({"vaccine_name": "x"}, "vaccine_name"),
            ({"standardized_vaccine_who_code": "x"}, "Unknown field"),
        ],
    )
    def test_bad_values_are_refused(self, world, writer, db_session, bad, message):
        before = _count(db_session, "immunizations")

        error = _error_of(_create(world, writer, "immunizations", **bad))

        assert message in error
        assert _count(db_session, "immunizations") == before

    def test_an_intravenous_route_is_saved(self, world, writer):
        record = _new(world, writer, "immunizations", route="Intravenous")

        assert record["route"] == "intravenous"

    def test_the_largest_dose_number_the_database_holds_is_saved(
        self, world, writer, db_session
    ):
        record = _new(world, writer, "immunizations", dose_number=2**31 - 1)

        assert (
            _row(db_session, writer[0], "immunizations", record["id"]).dose_number
            == 2**31 - 1
        )

    def test_the_expiry_and_the_day_given_are_checked_against_the_stored_other(
        self, world, writer, db_session
    ):
        record = _new(
            world,
            writer,
            "immunizations",
            date_administered="2025-01-10",
            expiration_date="2026-01-10",
        )

        too_late = _change(
            world, writer, "immunizations", record, {"date_administered": "2026-06-01"}
        )
        too_early = _change(
            world, writer, "immunizations", record, {"expiration_date": "2025-01-01"}
        )

        assert "Expiration date cannot be before" in _error_of(too_late)
        assert "Expiration date cannot be before" in _error_of(too_early)

    def test_a_practitioner_is_set_and_cleared(self, world, writer, db_session):
        doctor = _directory_id(world, writer, "practitioners")
        record = _new(world, writer, "immunizations", practitioner=doctor)
        assert (
            _row(db_session, writer[0], "immunizations", record["id"]).practitioner_id
            == world.directory["practitioners"].id
        )

        _fine(_change(world, writer, "immunizations", record, {"practitioner": None}))

        assert (
            _row(db_session, writer[0], "immunizations", record["id"]).practitioner_id
            is None
        )


class TestMedicalEquipment:
    def test_a_new_item_is_active_unless_a_status_is_sent(
        self, world, writer, db_session
    ):
        plain = _new(world, writer, "medical_equipment")
        sent = _new(world, writer, "medical_equipment", status="lost")

        assert [
            _row(db_session, writer[0], "medical_equipment", r["id"]).status
            for r in (plain, sent)
        ] == ["active", "lost"]

    @pytest.mark.parametrize(
        "bad, message",
        [
            ({"equipment_type": "sleep machine"}, "equipment_type must be one of"),
            ({"status": "gone"}, "status must be one of"),
            (
                {"last_service_date": "2025-06-01", "next_service_date": "2025-05-01"},
                "Next service date cannot be before last service date",
            ),
            ({"equipment_name": "x"}, "equipment_name"),
            ({"serial_number": "s" * 101}, "serial_number"),
        ],
    )
    def test_bad_values_are_refused(self, world, writer, db_session, bad, message):
        before = _count(db_session, "medical_equipment")

        error = _error_of(_create(world, writer, "medical_equipment", **bad))

        assert message in error
        assert _count(db_session, "medical_equipment") == before

    def test_the_service_dates_are_checked_against_the_stored_other(
        self, world, writer, db_session
    ):
        record = _new(
            world,
            writer,
            "medical_equipment",
            last_service_date="2025-01-01",
            next_service_date="2025-06-01",
        )

        late_last = _change(
            world,
            writer,
            "medical_equipment",
            record,
            {"last_service_date": "2025-07-01"},
        )
        early_next = _change(
            world,
            writer,
            "medical_equipment",
            record,
            {"next_service_date": "2024-12-01"},
        )

        assert "Next service date cannot be before" in _error_of(late_last)
        assert "Next service date cannot be before" in _error_of(early_next)

    def test_the_types_offered_are_the_ones_the_form_and_backend_share(
        self, world, writer
    ):
        listed = _tools(world.client, writer[1])["create_medical_equipment"]

        offered = listed["inputSchema"]["properties"]["record"]["properties"][
            "equipment_type"
        ]["enum"]

        assert list(offered) == list(EQUIPMENT_TYPES)

    def test_a_practitioner_is_set_and_cleared(self, world, writer, db_session):
        doctor = _directory_id(world, writer, "practitioners")
        record = _new(world, writer, "medical_equipment", practitioner=doctor)
        assert (
            _row(
                db_session, writer[0], "medical_equipment", record["id"]
            ).practitioner_id
            == world.directory["practitioners"].id
        )

        _fine(
            _change(world, writer, "medical_equipment", record, {"practitioner": None})
        )

        assert (
            _row(
                db_session, writer[0], "medical_equipment", record["id"]
            ).practitioner_id
            is None
        )


class TestBloodDonations:
    @pytest.mark.parametrize(
        "bad, message",
        [
            ({"donation_date": NEXT_MONTH.isoformat()}, "cannot be in the future"),
            ({"donation_type": "marrow"}, "donation_type must be one of"),
            ({"systolic_bp": 59}, "systolic_bp"),
            ({"systolic_bp": 251}, "systolic_bp"),
            ({"diastolic_bp": 29}, "diastolic_bp"),
            ({"diastolic_bp": 151}, "diastolic_bp"),
            # A Celsius reading is the wrong unit, not a low temperature
            ({"temperature": 37.0}, "temperature"),
            ({"temperature": 116}, "temperature"),
            ({"hemoglobin": 2.9}, "hemoglobin"),
            ({"hemoglobin": 25.1}, "hemoglobin"),
            (
                {"systolic_bp": 80, "diastolic_bp": 80},
                "Systolic blood pressure must be greater than diastolic",
            ),
            ({"practitioner": "prac_x"}, "Unknown field"),
        ],
    )
    def test_bad_values_are_refused(self, world, writer, db_session, bad, message):
        before = _count(db_session, "blood_donations")

        error = _error_of(_create(world, writer, "blood_donations", **bad))

        assert message in error
        assert _count(db_session, "blood_donations") == before

    def test_values_at_the_limits_are_saved(self, world, writer, db_session):
        record = _new(
            world,
            writer,
            "blood_donations",
            systolic_bp=250,
            diastolic_bp=149,
            temperature=115,
            hemoglobin=3,
        )

        row = _row(db_session, writer[0], "blood_donations", record["id"])
        assert (row.systolic_bp, row.diastolic_bp) == (250, 149)
        assert (row.temperature, row.hemoglobin) == (115, 3)

    def test_the_pressures_are_checked_against_the_stored_other(
        self, world, writer, db_session
    ):
        record = _new(
            world, writer, "blood_donations", systolic_bp=120, diastolic_bp=80
        )

        low_systolic = _change(
            world, writer, "blood_donations", record, {"systolic_bp": 70}
        )
        high_diastolic = _change(
            world, writer, "blood_donations", record, {"diastolic_bp": 130}
        )

        for result in (low_systolic, high_diastolic):
            assert "Systolic blood pressure must be greater" in _error_of(result)
        row = _row(db_session, writer[0], "blood_donations", record["id"])
        assert (row.systolic_bp, row.diastolic_bp) == (120, 80)

    def test_one_pressure_can_be_cleared_alone(self, world, writer, db_session):
        record = _new(
            world, writer, "blood_donations", systolic_bp=120, diastolic_bp=80
        )

        _fine(_change(world, writer, "blood_donations", record, {"systolic_bp": None}))

        row = _row(db_session, writer[0], "blood_donations", record["id"])
        assert (row.systolic_bp, row.diastolic_bp) == (None, 80)

    def test_the_units_are_stated_in_the_tool_descriptions(self, world, writer):
        listed = _tools(world.client, writer[1])

        for tool in ("create_blood_donations", "update_blood_donations"):
            assert "degrees Fahrenheit" in listed[tool]["description"]
            assert "g/dL" in listed[tool]["description"]
