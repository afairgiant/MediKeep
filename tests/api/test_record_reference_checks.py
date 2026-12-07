"""A record may only name records of its own patient, whoever asks."""

# pylint: disable=redefined-outer-name

from datetime import date
from typing import NamedTuple

import pytest

from app.models.models import (
    Allergy,
    Condition,
    Encounter,
    Medication,
    Patient,
    PatientShare,
    Procedure,
    Symptom,
    SymptomCondition,
    SymptomMedication,
    SymptomTreatment,
    Treatment,
)
from tests.utils.user import create_random_user, create_user_token_headers

MISSING_ID = 999999
TARGETS = {
    "condition_id": (Condition, {"diagnosis": "Asthma", "status": "active"}),
    "medication_id": (Medication, {"medication_name": "Albuterol"}),
    "treatment_id": (
        Treatment,
        {"treatment_name": "Inhaler", "start_date": date(2025, 1, 10)},
    ),
}


class Reference(NamedTuple):
    path: str
    model: type
    body: dict
    field: str


REFERENCES = {
    "visit": Reference(
        "encounters",
        Encounter,
        {"reason": "Checkup", "date": "2025-01-10"},
        "condition_id",
    ),
    "treatment": Reference(
        "treatments",
        Treatment,
        {
            "treatment_name": "Physiotherapy",
            "treatment_type": "Therapy",
            "start_date": "2025-01-10",
            "status": "active",
        },
        "condition_id",
    ),
    "procedure": Reference(
        "procedures",
        Procedure,
        {"procedure_name": "Biopsy", "date": "2025-01-10", "status": "completed"},
        "condition_id",
    ),
    "allergy": Reference(
        "allergies",
        Allergy,
        {"allergen": "Latex", "severity": "mild", "reaction": "Hives"},
        "medication_id",
    ),
}
# A procedure's update schema takes no condition
UPDATABLE = {key: ref for key, ref in REFERENCES.items() if key != "procedure"}
SYMPTOM_LINKS = {
    "condition": (SymptomCondition, "condition_id"),
    "medication": (SymptomMedication, "medication_id"),
    "treatment": (SymptomTreatment, "treatment_id"),
}


def _add(db, model, **values):
    record = model(**values)
    db.add(record)
    db.commit()
    return record.id


def _target(db, field, patient_id):
    model, values = TARGETS[field]
    return _add(db, model, patient_id=patient_id, **values)


def _patient(db, user_id):
    return _add(
        db,
        Patient,
        user_id=user_id,
        owner_user_id=user_id,
        first_name="Another",
        last_name="Patient",
        birth_date=date(1990, 1, 1),
    )


@pytest.fixture
def stranger(db_session):
    """Another account and its patient."""
    user = create_random_user(db_session)["user"]
    patient_id = _patient(db_session, user.id)
    user.active_patient_id = patient_id
    db_session.commit()
    return {"user": user, "patient_id": patient_id}


def _create(client, headers, reference, patient_id, record_id):
    return client.post(
        f"/api/v1/{reference.path}/",
        json={**reference.body, "patient_id": patient_id, reference.field: record_id},
        headers=headers,
    )


def _stored(db, model):
    db.expire_all()
    return db.query(model).count()


@pytest.mark.parametrize("reference", REFERENCES.values(), ids=REFERENCES)
def test_create_refuses_another_patients_record_as_it_refuses_a_missing_one(
    client, authenticated_headers, patient_id, stranger, db_session, reference
):
    theirs = _target(db_session, reference.field, stranger["patient_id"])
    before = _stored(db_session, reference.model)

    other = _create(client, authenticated_headers, reference, patient_id, theirs)
    missing = _create(client, authenticated_headers, reference, patient_id, MISSING_ID)

    assert other.status_code == missing.status_code == 404
    assert other.json()["message"] == missing.json()["message"]
    assert _stored(db_session, reference.model) == before


@pytest.mark.parametrize("reference", UPDATABLE.values(), ids=UPDATABLE)
def test_update_takes_only_the_patients_own_record_and_can_clear_it(
    client, authenticated_headers, patient_id, stranger, db_session, reference
):
    mine = _target(db_session, reference.field, patient_id)
    theirs = _target(db_session, reference.field, stranger["patient_id"])
    created = _create(client, authenticated_headers, reference, patient_id, mine)
    assert created.status_code == 200, created.text
    url = f"/api/v1/{reference.path}/{created.json()['id']}"

    def put(value):
        return client.put(
            url, json={reference.field: value}, headers=authenticated_headers
        )

    def stored():
        db_session.expire_all()
        record = db_session.get(reference.model, created.json()["id"])
        return getattr(record, reference.field)

    assert put(theirs).status_code == put(MISSING_ID).status_code == 404
    assert stored() == mine
    assert put(mine).status_code == 200
    assert put(None).status_code == 200
    assert stored() is None


def test_another_patient_of_the_same_account_is_refused(
    client, authenticated_headers, user_with_patient, db_session
):
    user = user_with_patient["user"]
    second = _patient(db_session, user.id)
    theirs = _target(db_session, "condition_id", second)

    response = _create(
        client,
        authenticated_headers,
        REFERENCES["visit"],
        user_with_patient["patient"].id,
        theirs,
    )

    assert response.status_code == 404


def test_someone_who_may_edit_a_shared_patient_can_name_its_records(
    client, patient_id, user_with_patient, stranger, db_session
):
    _add(
        db_session,
        PatientShare,
        patient_id=patient_id,
        shared_by_user_id=user_with_patient["user"].id,
        shared_with_user_id=stranger["user"].id,
        permission_level="edit",
        is_active=True,
    )
    theirs = _target(db_session, "condition_id", patient_id)

    response = _create(
        client,
        create_user_token_headers(stranger["user"].username),
        REFERENCES["visit"],
        patient_id,
        theirs,
    )

    assert response.status_code == 200, response.text


@pytest.fixture
def symptoms(db_session, patient_id, stranger):
    """A symptom of the signed-in user's patient and one of the stranger's."""
    return tuple(
        _add(
            db_session,
            Symptom,
            patient_id=owner,
            symptom_name="Cough",
            first_occurrence_date=date(2025, 1, 10),
        )
        for owner in (patient_id, stranger["patient_id"])
    )


@pytest.mark.parametrize("kind", SYMPTOM_LINKS)
def test_a_symptom_links_only_to_its_own_patients_records(
    client, authenticated_headers, patient_id, stranger, symptoms, db_session, kind
):
    model, field = SYMPTOM_LINKS[kind]
    mine = _target(db_session, field, patient_id)
    theirs = _target(db_session, field, stranger["patient_id"])

    def link(record_id):
        return client.post(
            f"/api/v1/symptoms/{symptoms[0]}/link-{kind}",
            json={"symptom_id": symptoms[0], field: record_id},
            headers=authenticated_headers,
        )

    other, missing = link(theirs), link(MISSING_ID)

    assert other.status_code == missing.status_code == 404
    assert other.json()["message"] == missing.json()["message"]
    assert _stored(db_session, model) == 0
    assert link(mine).status_code == 200


@pytest.mark.parametrize("kind", SYMPTOM_LINKS)
def test_the_symptom_in_the_address_is_linked_whatever_the_body_says(
    client, authenticated_headers, patient_id, stranger, symptoms, db_session, kind
):
    model, field = SYMPTOM_LINKS[kind]
    mine_symptom, their_symptom = symptoms
    mine = _target(db_session, field, patient_id)
    theirs = _target(db_session, field, stranger["patient_id"])

    def link(record_id):
        return client.post(
            f"/api/v1/symptoms/{mine_symptom}/link-{kind}",
            json={"symptom_id": their_symptom, field: record_id},
            headers=authenticated_headers,
        )

    assert link(theirs).status_code == 404
    assert link(mine).status_code == 200
    db_session.expire_all()
    assert [row.symptom_id for row in db_session.query(model)] == [mine_symptom]
