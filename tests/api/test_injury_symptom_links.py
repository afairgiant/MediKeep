"""
The links injuries and symptoms have with other records: changing a link's note (and a
medication link's type) on the injury's or symptom's routes, the names in the lists,
and the lists on the other record's side.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.crud.patient import patient as patient_crud
from app.models.models import (
    InjuryCondition,
    InjuryMedication,
    InjuryProcedure,
    InjuryTreatment,
    Patient,
    PatientShare,
    SymptomCondition,
    SymptomMedication,
    SymptomTreatment,
)
from app.schemas.patient import PatientCreate
from tests.utils.user import create_random_user, create_user_token_headers

# kind of record -> its body
RECORDS = {
    "medications": {"medication_name": "Ibuprofen"},
    "conditions": {"diagnosis": "Tendinitis", "status": "active"},
    "treatments": {
        "treatment_name": "Physio",
        "treatment_type": "therapy",
        "status": "active",
        "start_date": "2025-01-02",
    },
    "procedures": {
        "procedure_name": "X-ray",
        "date": "2025-01-02",
        "status": "completed",
    },
}
OWNERS = {
    "injuries": {"injury_name": "Sprain", "body_part": "Ankle"},
    "symptoms": {"symptom_name": "Aching", "first_occurrence_date": "2025-01-02"},
}
LINK_MODELS = {
    ("injuries", "conditions"): InjuryCondition,
    ("injuries", "medications"): InjuryMedication,
    ("injuries", "procedures"): InjuryProcedure,
    ("injuries", "treatments"): InjuryTreatment,
    ("symptoms", "conditions"): SymptomCondition,
    ("symptoms", "medications"): SymptomMedication,
    ("symptoms", "treatments"): SymptomTreatment,
}
PAIRS = list(LINK_MODELS)


def _singular(kind):
    return kind[:-1] if kind != "injuries" else "injury"


def _name_field(kind):
    return "diagnosis" if kind == "conditions" else f"{_singular(kind)}_name"


def _account(db: Session):
    """A user with a patient of their own, as auth headers and the patient id."""
    user_data = create_random_user(db)
    patient = patient_crud.create_for_user(
        db,
        user_id=user_data["user"].id,
        patient_data=PatientCreate(
            first_name="John", last_name="Doe", birth_date=date(1990, 1, 1)
        ),
    )
    user_data["user"].active_patient_id = patient.id
    db.commit()
    return create_user_token_headers(user_data["user"].username), patient.id


def _view_sharer(db: Session, patient_id: int):
    viewer = create_random_user(db)
    db.add(
        PatientShare(
            patient_id=patient_id,
            shared_by_user_id=db.get(Patient, patient_id).user_id,
            shared_with_user_id=viewer["user"].id,
            permission_level="view",
            is_active=True,
        )
    )
    viewer["user"].active_patient_id = patient_id
    db.commit()
    return create_user_token_headers(viewer["user"].username)


def _post(client, headers, path, body):
    response = client.post(f"/api/v1{path}", json=body, headers=headers)
    assert response.status_code in (200, 201), response.text
    return response.json()


def _create(client, headers, patient_id, kind):
    body = {**{**OWNERS, **RECORDS}[kind], "patient_id": patient_id}
    return _post(client, headers, f"/{kind}/", body)["id"]


class Link:
    """One injury or symptom linked to one record, with the URLs that reach the link."""

    def __init__(self, client, db: Session, owner: str, kind: str):
        self.client, self.owner, self.kind = client, owner, kind
        self.headers, self.patient_id = _account(db)
        self.owner_id = _create(client, self.headers, self.patient_id, owner)
        self.record_id = _create(client, self.headers, self.patient_id, kind)
        body = {f"{_singular(kind)}_id": self.record_id, "relevance_note": "First"}
        if owner == "injuries":
            path = f"/injuries/{self.owner_id}/{kind}"
        else:
            path = f"/symptoms/{self.owner_id}/link-{_singular(kind)}"
            body["symptom_id"] = self.owner_id
        _post(client, self.headers, path, body)
        self.list_url = f"/api/v1/{owner}/{self.owner_id}/{kind}"
        self.url = f"{self.list_url}/{self.record_id}"
        self.record_url = f"/api/v1/{kind}/{self.record_id}/{owner}"

    def listed(self):
        (row,) = self.client.get(self.list_url, headers=self.headers).json()
        return row


@pytest.mark.parametrize("owner, kind", PAIRS)
class TestLinkNote:
    def test_the_note_is_changed_and_can_be_cleared(
        self, client: TestClient, db_session: Session, owner, kind
    ):
        link = Link(client, db_session, owner, kind)

        changed = client.put(
            link.url, json={"relevance_note": "Second"}, headers=link.headers
        )

        assert changed.status_code == 200, changed.text
        assert changed.json()["relevance_note"] == "Second"
        assert link.listed()["relevance_note"] == "Second"
        # The web app names each linked record from these keys
        record = link.listed()[_singular(kind)]
        assert record[_name_field(kind)] == RECORDS[kind][_name_field(kind)]

        # An empty body names no field, so nothing changes; null clears
        assert client.put(link.url, json={}, headers=link.headers).status_code == 200
        assert link.listed()["relevance_note"] == "Second"
        cleared = client.put(
            link.url, json={"relevance_note": None}, headers=link.headers
        )
        assert cleared.status_code == 200, cleared.text
        assert link.listed()["relevance_note"] is None

    def test_a_note_that_is_too_long_is_refused(
        self, client: TestClient, db_session: Session, owner, kind
    ):
        link = Link(client, db_session, owner, kind)

        response = client.put(
            link.url, json={"relevance_note": "x" * 501}, headers=link.headers
        )

        assert response.status_code == 422, response.text
        assert link.listed()["relevance_note"] == "First"

    def test_another_users_link_cannot_be_changed(
        self, client: TestClient, db_session: Session, owner, kind
    ):
        link = Link(client, db_session, owner, kind)
        stranger, _ = _account(db_session)

        response = client.put(
            link.url, json={"relevance_note": "Mine"}, headers=stranger
        )

        assert response.status_code == 404, response.text
        assert link.listed()["relevance_note"] == "First"

    def test_a_view_only_sharer_reads_but_cannot_change_the_note(
        self, client: TestClient, db_session: Session, owner, kind
    ):
        link = Link(client, db_session, owner, kind)
        sharer = _view_sharer(db_session, link.patient_id)

        assert client.get(link.list_url, headers=sharer).status_code == 200
        response = client.put(link.url, json={"relevance_note": "Mine"}, headers=sharer)

        assert response.status_code in (403, 404), response.text
        assert link.listed()["relevance_note"] == "First"

    def test_a_record_that_is_not_linked_is_not_found(
        self, client: TestClient, db_session: Session, owner, kind
    ):
        link = Link(client, db_session, owner, kind)

        response = client.put(
            f"{link.list_url}/999999",
            json={"relevance_note": "Second"},
            headers=link.headers,
        )

        assert response.status_code == 404, response.text


@pytest.mark.parametrize("owner, kind", PAIRS)
class TestOtherRecordsSide:
    def test_the_record_lists_its_injury_or_symptom(
        self, client: TestClient, db_session: Session, owner, kind
    ):
        link = Link(client, db_session, owner, kind)

        response = client.get(link.record_url, headers=link.headers)

        assert response.status_code == 200, response.text
        (row,) = response.json()
        assert row["id"] == link.listed()["id"]
        assert row[f"{_singular(owner)}_id"] == link.owner_id
        assert row["relevance_note"] == "First"
        name_field = _name_field(owner)
        assert row[_singular(owner)][name_field] == OWNERS[owner][name_field]

    def test_only_those_with_access_to_the_record_can_list(
        self, client: TestClient, db_session: Session, owner, kind
    ):
        link = Link(client, db_session, owner, kind)
        stranger, _ = _account(db_session)
        sharer = _view_sharer(db_session, link.patient_id)

        assert client.get(link.record_url, headers=stranger).status_code == 404
        assert client.get(link.record_url, headers=sharer).status_code == 200

    def test_a_row_that_crosses_patients_is_listed_on_neither_side(
        self, client: TestClient, db_session: Session, owner, kind
    ):
        # The routes refuse to make such a row, but an old database may hold one
        headers, patient_id = _account(db_session)
        record_id = _create(client, headers, patient_id, kind)
        other_headers, other_patient_id = _account(db_session)
        other_id = _create(client, other_headers, other_patient_id, owner)
        db_session.add(
            LINK_MODELS[(owner, kind)](
                **{
                    f"{_singular(owner)}_id": other_id,
                    f"{_singular(kind)}_id": record_id,
                }
            )
        )
        db_session.commit()

        from_record = client.get(f"/api/v1/{kind}/{record_id}/{owner}", headers=headers)
        from_owner = client.get(
            f"/api/v1/{owner}/{other_id}/{kind}", headers=other_headers
        )

        assert from_record.json() == [], from_record.text
        assert from_owner.json() == [], from_owner.text


class TestSymptomMedicationType:
    def test_the_type_is_changed_and_a_note_edit_keeps_it(
        self, client: TestClient, db_session: Session
    ):
        link = Link(client, db_session, "symptoms", "medications")

        client.put(
            link.url, json={"relationship_type": "side_effect"}, headers=link.headers
        )
        client.put(link.url, json={"relevance_note": "Second"}, headers=link.headers)

        assert link.listed()["relationship_type"] == "side_effect"
        (from_record,) = client.get(link.record_url, headers=link.headers).json()
        assert from_record["relationship_type"] == "side_effect"

    @pytest.mark.parametrize("value", [None, "", "cures", "x" * 500])
    def test_a_type_that_is_not_one_of_the_three_is_refused(
        self, client: TestClient, db_session: Session, value
    ):
        link = Link(client, db_session, "symptoms", "medications")

        response = client.put(
            link.url, json={"relationship_type": value}, headers=link.headers
        )

        assert response.status_code == 422, response.text
        assert link.listed()["relationship_type"] == "related_to"
