"""Writing symptom occurrences, symptom links and the primary emergency contact, and
sending a medication test reminder, need edit access; viewing access is not enough."""

# pylint: disable=redefined-outer-name

from datetime import date

import pytest

from app.models.models import (
    Condition,
    EmergencyContact,
    Medication,
    Patient,
    PatientShare,
    Symptom,
    SymptomCondition,
    SymptomMedication,
    SymptomOccurrence,
    SymptomTreatment,
    Treatment,
)
from tests.utils.user import create_random_user, create_user_token_headers

LINKS = {
    "condition": (SymptomCondition, Condition, {"diagnosis": "A", "status": "active"}),
    "medication": (SymptomMedication, Medication, {"medication_name": "M"}),
    "treatment": (
        SymptomTreatment,
        Treatment,
        {"treatment_name": "T", "start_date": date(2025, 1, 10)},
    ),
}
ROUTES = ["add occurrence", "edit occurrence", "delete occurrence", "set primary"] + [
    f"{action} {kind}" for kind in LINKS for action in ("link", "unlink")
]


def _add(db, model, **values):
    record = model(**values)
    db.add(record)
    db.commit()
    return record.id


def _contact(db, patient_id, is_primary=False):
    return _add(
        db,
        EmergencyContact,
        patient_id=patient_id,
        name="Contact",
        relationship="friend",
        phone_number="5551234567",
        is_primary=is_primary,
    )


@pytest.fixture
def sharer(db_session, user_with_patient):
    """Another user, with their own patient, who may view the owner's patient."""
    user = create_random_user(db_session)["user"]
    own_patient = _add(
        db_session,
        Patient,
        user_id=user.id,
        owner_user_id=user.id,
        first_name="Sharer",
        last_name="Patient",
        birth_date=date(1990, 1, 1),
    )
    share = PatientShare(
        patient_id=user_with_patient["patient"].id,
        shared_by_user_id=user_with_patient["user"].id,
        shared_with_user_id=user.id,
        permission_level="view",
        is_active=True,
    )
    db_session.add(share)
    user.active_patient_id = own_patient
    db_session.commit()
    return {
        "user": user,
        "own_patient": own_patient,
        "share": share,
        "headers": create_user_token_headers(user.username),
    }


def _request(db, patient_id, route):
    """Seed what the route needs and return (method, path, body)."""
    action, _, kind = route.partition(" ")
    if route == "set primary":
        contact = _contact(db, patient_id)
        return "POST", f"emergency-contacts/{contact}/set-primary", None
    symptom = _add(
        db,
        Symptom,
        patient_id=patient_id,
        symptom_name="Cough",
        first_occurrence_date=date(2025, 1, 10),
    )
    base = f"symptoms/{symptom}"
    if kind == "occurrence":
        body = {"symptom_id": symptom, "occurrence_date": "2025-01-11"}
        if action == "add":
            return "POST", f"{base}/occurrences", {**body, "severity": "mild"}
        occurrence = _add(
            db,
            SymptomOccurrence,
            symptom_id=symptom,
            occurrence_date=date(2025, 1, 11),
            severity="mild",
        )
        path = f"{base}/occurrences/{occurrence}"
        if action == "edit":
            return "PUT", path, {"notes": "changed"}
        return "DELETE", path, None
    link_model, model, values = LINKS[kind]
    target = _add(db, model, patient_id=patient_id, **values)
    if action == "link":
        body = {"symptom_id": symptom, f"{kind}_id": target}
        return "POST", f"{base}/link-{kind}", body
    _add(db, link_model, symptom_id=symptom, **{f"{kind}_id": target})
    return "DELETE", f"{base}/unlink-{kind}/{target}", None


def _state(db):
    db.expire_all()
    return [
        sorted(
            (row.id, getattr(row, "notes", None), getattr(row, "is_primary", None))
            for row in db.query(model)
        )
        for model in (
            SymptomOccurrence,
            SymptomCondition,
            SymptomMedication,
            SymptomTreatment,
            EmergencyContact,
        )
    ]


@pytest.mark.parametrize("route", ROUTES)
def test_view_access_changes_nothing_and_edit_access_does(
    client, db_session, patient_id, sharer, route
):
    method, path, body = _request(db_session, patient_id, route)
    # The sharer has switched to the shared patient, as the web app does
    sharer["user"].active_patient_id = patient_id
    db_session.commit()
    before = _state(db_session)

    def call():
        return client.request(
            method, f"/api/v1/{path}", json=body, headers=sharer["headers"]
        )

    refused = call()

    assert refused.status_code == 404, refused.text
    assert _state(db_session) == before

    sharer["share"].permission_level = "edit"
    db_session.commit()
    allowed = call()

    assert allowed.status_code == 200, allowed.text
    assert _state(db_session) != before


def test_a_medication_test_reminder_needs_edit_access(
    client, db_session, patient_id, sharer
):
    medication = _add(
        db_session,
        Medication,
        patient_id=patient_id,
        medication_name="M",
        reminder_enabled=True,
    )
    path = f"/api/v1/medications/{medication}/reminders/test"

    refused = client.post(path, headers=sharer["headers"])
    sharer["share"].permission_level = "edit"
    db_session.commit()
    allowed = client.post(path, headers=sharer["headers"])

    assert refused.status_code == 404, refused.text
    # Past the access check: only the owner's missing notification channel stops it
    assert allowed.status_code == 422, allowed.text


def test_primary_contact_is_set_for_the_contacts_patient_not_the_active_one(
    client, db_session, patient_id, sharer
):
    own_primary = _contact(db_session, sharer["own_patient"], is_primary=True)
    shared_primary = _contact(db_session, patient_id, is_primary=True)
    new_primary = _contact(db_session, patient_id)
    sharer["share"].permission_level = "edit"
    db_session.commit()

    response = client.post(
        f"/api/v1/emergency-contacts/{new_primary}/set-primary",
        headers=sharer["headers"],
    )

    assert response.status_code == 200, response.text
    db_session.expire_all()
    assert {
        contact: db_session.get(EmergencyContact, contact).is_primary
        for contact in (own_primary, shared_primary, new_primary)
    } == {own_primary: True, shared_primary: False, new_primary: True}
