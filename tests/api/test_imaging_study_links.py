"""
Tests for note-only imaging study links to procedures, conditions and lab results.

Covers the study-side (/imaging-studies/{id}/<type>) and record-side
(/<type>/{id}/imaging-studies) endpoints. Visit links are covered with the other
encounter links in test_encounter_links.py.
"""

from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import update

from app.api.v1.endpoints.imaging_study_links import IMAGING_STUDY_LINK_CONFIGS
from app.crud.imaging_study import CRUDImagingStudy
from app.models.models import (
    Condition,
    Encounter,
    EncounterImagingStudy,
    ImagingStudy,
    ImagingStudyCondition,
    ImagingStudyLabResult,
    ImagingStudyProcedure,
    LabResult,
    Patient,
    PatientShare,
    Procedure,
)
from tests.utils.user import (
    create_random_user,
    create_test_user_with_patient,
    create_user_token_headers,
)

TODAY = date.today()


def _make_procedure(patient_id):
    return Procedure(
        procedure_name="CT-guided biopsy",
        date=TODAY - timedelta(days=10),
        status="completed",
        patient_id=patient_id,
    )


def _make_condition(patient_id):
    return Condition(
        diagnosis="Lung nodule",
        onset_date=TODAY - timedelta(days=90),
        status="active",
        patient_id=patient_id,
    )


def _make_lab_result(patient_id):
    return LabResult(
        test_name="Creatinine",
        completed_date=TODAY - timedelta(days=5),
        status="completed",
        patient_id=patient_id,
    )


# path -> (factory, link model, record model, display name)
LINK_TYPES = {
    "procedures": (
        _make_procedure,
        ImagingStudyProcedure,
        Procedure,
        "CT-guided biopsy",
    ),
    "conditions": (_make_condition, ImagingStudyCondition, Condition, "Lung nodule"),
    "lab-results": (_make_lab_result, ImagingStudyLabResult, LabResult, "Creatinine"),
}


@pytest.fixture
def patient_id(user_with_patient):
    return user_with_patient["patient"].id


def _new_study(db_session, patient_id, **fields):
    study = ImagingStudy(
        patient_id=patient_id,
        study_instance_uid=f"1.2.840.{uuid4().int}",
        study_date=TODAY - timedelta(days=3),
        modalities=["CT"],
        study_description="CT CHEST",
        **fields,
    )
    db_session.add(study)
    db_session.commit()
    return study.id


@pytest.fixture
def study_id(db_session, patient_id):
    return _new_study(db_session, patient_id)


@pytest.fixture
def make_record(db_session, patient_id):
    def _make(link_type, for_patient_id=None):
        record = LINK_TYPES[link_type][0](for_patient_id or patient_id)
        db_session.add(record)
        db_session.commit()
        return record.id

    return _make


@pytest.fixture
def other_patient_id(db_session):
    return create_test_user_with_patient(db_session)["patient"].id


def _url(study_id, link_type, suffix=""):
    return f"/api/v1/imaging-studies/{study_id}/{link_type}{suffix}"


def _record_url(link_type, record_id, suffix=""):
    return f"/api/v1/{link_type}/{record_id}/imaging-studies{suffix}"


def _link(client, headers, study_id, link_type, record_id, note=None):
    response = client.post(
        _url(study_id, link_type),
        json={"entity_id": record_id, "relevance_note": note},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("link_type", list(LINK_TYPES))
class TestStudySide:
    def test_list_empty(self, client, authenticated_headers, study_id, link_type):
        response = client.get(_url(study_id, link_type), headers=authenticated_headers)
        assert response.status_code == 200
        assert response.json() == []

    def test_create_and_list_returns_display_fields(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        record_id = make_record(link_type)

        created = _link(
            client, authenticated_headers, study_id, link_type, record_id, "  why  "
        )

        assert created["imaging_study_id"] == study_id
        assert created["entity_id"] == record_id
        assert created["relevance_note"] == "why"
        assert created["entity_name"] == LINK_TYPES[link_type][3]
        assert created["entity_date"] is not None
        assert created["entity_status"] is not None
        assert created["imaging_study_name"] == "CT CHEST"
        listed = client.get(
            _url(study_id, link_type), headers=authenticated_headers
        ).json()
        assert [row["id"] for row in listed] == [created["id"]]

    def test_duplicate_rejected(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        record_id = make_record(link_type)
        _link(client, authenticated_headers, study_id, link_type, record_id)

        response = client.post(
            _url(study_id, link_type),
            json={"entity_id": record_id},
            headers=authenticated_headers,
        )

        assert response.status_code == 400

    def test_missing_study_and_record_404(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        record_id = make_record(link_type)
        assert (
            client.post(
                _url(999999, link_type),
                json={"entity_id": record_id},
                headers=authenticated_headers,
            ).status_code
            == 404
        )
        assert (
            client.post(
                _url(study_id, link_type),
                json={"entity_id": 999999},
                headers=authenticated_headers,
            ).status_code
            == 404
        )

    def test_invalid_payloads_rejected(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        record_id = make_record(link_type)
        for body in (
            {},
            {"entity_id": 0},
            {"entity_id": record_id, "relevance_note": "x" * 501},
        ):
            response = client.post(
                _url(study_id, link_type), json=body, headers=authenticated_headers
            )
            assert response.status_code == 422, body

    def test_other_patients_record_rejected(
        self,
        client,
        authenticated_headers,
        study_id,
        make_record,
        other_patient_id,
        link_type,
    ):
        record_id = make_record(link_type, for_patient_id=other_patient_id)

        response = client.post(
            _url(study_id, link_type),
            json={"entity_id": record_id},
            headers=authenticated_headers,
        )

        assert response.status_code in (403, 404)

    def test_bulk_skips_existing_and_duplicates(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        first, second = make_record(link_type), make_record(link_type)
        _link(client, authenticated_headers, study_id, link_type, first)

        response = client.post(
            _url(study_id, link_type, "/bulk"),
            json={"entity_ids": [first, second, second], "relevance_note": "n"},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        assert [row["entity_id"] for row in response.json()] == [second]
        assert (
            client.post(
                _url(study_id, link_type, "/bulk"),
                json={"entity_ids": []},
                headers=authenticated_headers,
            ).status_code
            == 422
        )

    def test_update_and_delete(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        record_id = make_record(link_type)
        link = _link(client, authenticated_headers, study_id, link_type, record_id)

        updated = client.put(
            _url(study_id, link_type, f"/{link['id']}"),
            json={"relevance_note": "new"},
            headers=authenticated_headers,
        )
        assert updated.status_code == 200
        assert updated.json()["relevance_note"] == "new"

        deleted = client.delete(
            _url(study_id, link_type, f"/{link['id']}"), headers=authenticated_headers
        )
        assert deleted.status_code == 200
        assert (
            client.get(_url(study_id, link_type), headers=authenticated_headers).json()
            == []
        )

    def test_link_of_another_study_rejected(
        self,
        client,
        db_session,
        authenticated_headers,
        patient_id,
        study_id,
        make_record,
        link_type,
    ):
        other_study_id = _new_study(db_session, patient_id)
        link = _link(
            client, authenticated_headers, study_id, link_type, make_record(link_type)
        )

        for response in (
            client.put(
                _url(other_study_id, link_type, f"/{link['id']}"),
                json={"relevance_note": "x"},
                headers=authenticated_headers,
            ),
            client.delete(
                _url(other_study_id, link_type, f"/{link['id']}"),
                headers=authenticated_headers,
            ),
        ):
            assert response.status_code == 400

    def test_other_user_cannot_access(
        self, client, db_session, study_id, make_record, link_type
    ):
        record_id = make_record(link_type)
        # With a patient of their own, so the request reaches the access check
        stranger = create_test_user_with_patient(db_session)
        headers = create_user_token_headers(stranger["user"].username)

        assert client.get(_url(study_id, link_type), headers=headers).status_code in (
            403,
            404,
        )
        assert client.post(
            _url(study_id, link_type), json={"entity_id": record_id}, headers=headers
        ).status_code in (403, 404)


@pytest.mark.parametrize("link_type", list(LINK_TYPES))
class TestRecordSide:
    def test_list_shows_study(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        record_id = make_record(link_type)
        _link(client, authenticated_headers, study_id, link_type, record_id, "n")

        rows = client.get(
            _record_url(link_type, record_id), headers=authenticated_headers
        ).json()

        assert len(rows) == 1
        assert rows[0]["imaging_study_id"] == study_id
        assert rows[0]["imaging_study_name"] == "CT CHEST"
        assert rows[0]["imaging_study_date"] is not None
        assert rows[0]["relevance_note"] == "n"

    def test_name_falls_back_from_title_to_modalities(
        self,
        client,
        db_session,
        authenticated_headers,
        patient_id,
        make_record,
        link_type,
    ):
        record_id = make_record(link_type)
        titled = _new_study(db_session, patient_id, title="My scan")
        bare = _new_study(db_session, patient_id)
        db_session.get(ImagingStudy, bare).study_description = None
        db_session.commit()
        for study in (titled, bare):
            _link(client, authenticated_headers, study, link_type, record_id)

        names = {
            row["imaging_study_id"]: row["imaging_study_name"]
            for row in client.get(
                _record_url(link_type, record_id), headers=authenticated_headers
            ).json()
        }

        assert names == {titled: "My scan", bare: "CT"}

    def test_create_from_record_is_seen_from_study(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        record_id = make_record(link_type)

        response = client.post(
            _record_url(link_type, record_id),
            json={"imaging_study_id": study_id, "relevance_note": "r"},
            headers=authenticated_headers,
        )

        assert response.status_code == 200, response.text
        listed = client.get(
            _url(study_id, link_type), headers=authenticated_headers
        ).json()
        assert [row["entity_id"] for row in listed] == [record_id]

    def test_duplicate_rejected_across_sides(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        record_id = make_record(link_type)
        _link(client, authenticated_headers, study_id, link_type, record_id)

        response = client.post(
            _record_url(link_type, record_id),
            json={"imaging_study_id": study_id},
            headers=authenticated_headers,
        )

        assert response.status_code == 400

    def test_other_patients_study_rejected(
        self,
        client,
        db_session,
        authenticated_headers,
        make_record,
        other_patient_id,
        link_type,
    ):
        record_id = make_record(link_type)
        foreign_study = _new_study(db_session, other_patient_id)

        response = client.post(
            _record_url(link_type, record_id),
            json={"imaging_study_id": foreign_study},
            headers=authenticated_headers,
        )

        assert response.status_code in (403, 404)

    def test_bulk_skips_existing_and_dedupes(
        self,
        client,
        db_session,
        authenticated_headers,
        patient_id,
        study_id,
        make_record,
        link_type,
    ):
        record_id = make_record(link_type)
        second = _new_study(db_session, patient_id)
        _link(client, authenticated_headers, study_id, link_type, record_id)

        response = client.post(
            _record_url(link_type, record_id, "/bulk"),
            json={"imaging_study_ids": [study_id, second, second]},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        assert [row["imaging_study_id"] for row in response.json()] == [second]

    def test_update_and_delete_reflect_on_study(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        record_id = make_record(link_type)
        link = _link(client, authenticated_headers, study_id, link_type, record_id)

        client.put(
            _record_url(link_type, record_id, f"/{link['id']}"),
            json={"relevance_note": "edited"},
            headers=authenticated_headers,
        )
        assert (
            client.get(_url(study_id, link_type), headers=authenticated_headers).json()[
                0
            ]["relevance_note"]
            == "edited"
        )

        client.delete(
            _record_url(link_type, record_id, f"/{link['id']}"),
            headers=authenticated_headers,
        )
        assert (
            client.get(_url(study_id, link_type), headers=authenticated_headers).json()
            == []
        )

    def test_link_of_another_record_rejected(
        self, client, authenticated_headers, study_id, make_record, link_type
    ):
        link = _link(
            client, authenticated_headers, study_id, link_type, make_record(link_type)
        )
        other_record = make_record(link_type)

        response = client.delete(
            _record_url(link_type, other_record, f"/{link['id']}"),
            headers=authenticated_headers,
        )

        assert response.status_code == 400


@pytest.mark.parametrize("link_type", list(LINK_TYPES))
def test_view_share_reads_but_cannot_write(
    client, db_session, user_with_patient, patient_id, study_id, make_record, link_type
):
    owner_headers = create_user_token_headers(user_with_patient["user"].username)
    record_id = make_record(link_type)
    link = _link(client, owner_headers, study_id, link_type, record_id)
    viewer = create_random_user(db_session)
    db_session.add(
        PatientShare(
            patient_id=patient_id,
            shared_by_user_id=user_with_patient["user"].id,
            shared_with_user_id=viewer["user"].id,
            permission_level="view",
            is_active=True,
        )
    )
    viewer["user"].active_patient_id = patient_id
    db_session.commit()
    headers = create_user_token_headers(viewer["user"].username)

    assert client.get(_url(study_id, link_type), headers=headers).status_code == 200
    assert (
        client.get(_record_url(link_type, record_id), headers=headers).status_code
        == 200
    )
    writes = [
        client.post(
            _url(study_id, link_type), json={"entity_id": record_id}, headers=headers
        ),
        client.post(
            _record_url(link_type, record_id),
            json={"imaging_study_id": study_id},
            headers=headers,
        ),
        client.put(
            _url(study_id, link_type, f"/{link['id']}"),
            json={"relevance_note": "x"},
            headers=headers,
        ),
        client.delete(
            _record_url(link_type, record_id, f"/{link['id']}"), headers=headers
        ),
    ]
    assert all(w.status_code in (403, 404) for w in writes)


@pytest.mark.parametrize("link_type", list(LINK_TYPES))
def test_deleting_record_removes_links_but_keeps_study(
    client, db_session, authenticated_headers, study_id, make_record, link_type
):
    record_id = make_record(link_type)
    _link(client, authenticated_headers, study_id, link_type, record_id)
    link_model = LINK_TYPES[link_type][1]

    response = client.delete(
        f"/api/v1/{link_type}/{record_id}", headers=authenticated_headers
    )

    assert response.status_code == 200
    db_session.expire_all()
    assert db_session.query(link_model).count() == 0
    assert db_session.get(ImagingStudy, study_id) is not None


@pytest.mark.parametrize("link_type", list(LINK_TYPES))
def test_deleting_study_removes_links_but_keeps_record(
    client, db_session, authenticated_headers, study_id, make_record, link_type
):
    record_id = make_record(link_type)
    _link(client, authenticated_headers, study_id, link_type, record_id)
    _, link_model, record_model, _ = LINK_TYPES[link_type]

    response = client.delete(
        f"/api/v1/imaging-studies/{study_id}", headers=authenticated_headers
    )

    assert response.status_code == 200
    db_session.expire_all()
    assert db_session.query(link_model).count() == 0
    assert db_session.get(record_model, record_id) is not None


@pytest.fixture
def own_second_patient_id(db_session, user_with_patient):
    """A second patient the authenticated user owns, so a move there is allowed."""
    holder = create_random_user(db_session)
    second = Patient(
        user_id=holder["user"].id,
        owner_user_id=user_with_patient["user"].id,
        first_name="Second",
        last_name="Patient",
        birth_date=date(1990, 1, 1),
        gender="M",
        address="1 Second St",
    )
    db_session.add(second)
    db_session.commit()
    return second.id


@pytest.fixture
def moved_while_waiting_for_lock(monkeypatch, own_second_patient_id):
    """Each study lock is granted only after the study was moved to another patient."""
    locked = []
    original = CRUDImagingStudy.lock_for_update

    def lock_after_move(self, db, study_id):
        locked.append(study_id)
        db.execute(
            update(ImagingStudy)
            .where(ImagingStudy.id == study_id)
            .values(patient_id=own_second_patient_id)
        )
        return original(self, db, study_id)

    monkeypatch.setattr(CRUDImagingStudy, "lock_for_update", lock_after_move)
    return locked


def _create_routes(study_id, procedure_id, encounter_id):
    """(url, body) for every route that creates a link to the study."""
    return {
        "study side": (
            f"/api/v1/imaging-studies/{study_id}/procedures",
            {"entity_id": procedure_id},
        ),
        "study side bulk": (
            f"/api/v1/imaging-studies/{study_id}/procedures/bulk",
            {"entity_ids": [procedure_id]},
        ),
        "record side": (
            f"/api/v1/procedures/{procedure_id}/imaging-studies",
            {"imaging_study_id": study_id},
        ),
        "record side bulk": (
            f"/api/v1/procedures/{procedure_id}/imaging-studies/bulk",
            {"imaging_study_ids": [study_id]},
        ),
        "visit side": (
            f"/api/v1/encounters/{encounter_id}/imaging-studies",
            {"entity_id": study_id},
        ),
        "visit side bulk": (
            f"/api/v1/encounters/{encounter_id}/imaging-studies/bulk",
            {"entity_ids": [study_id]},
        ),
        "study's visits": (
            f"/api/v1/imaging-studies/{study_id}/encounters",
            {"encounter_id": encounter_id},
        ),
        "study's visits bulk": (
            f"/api/v1/imaging-studies/{study_id}/encounters/bulk",
            {"encounter_ids": [encounter_id]},
        ),
    }


@pytest.mark.parametrize(
    "route", list(_create_routes(0, 0, 0)), ids=list(_create_routes(0, 0, 0))
)
def test_a_study_moved_before_its_lock_is_granted_is_not_linked(
    client,
    db_session,
    authenticated_headers,
    patient_id,
    study_id,
    make_record,
    moved_while_waiting_for_lock,
    route,
):
    procedure_id = make_record("procedures")
    encounter = Encounter(reason="Checkup", date=TODAY, patient_id=patient_id)
    db_session.add(encounter)
    db_session.commit()
    url, body = _create_routes(study_id, procedure_id, encounter.id)[route]

    response = client.post(url, json=body, headers=authenticated_headers)

    assert moved_while_waiting_for_lock == [study_id]
    assert response.status_code == 400, response.text
    db_session.expire_all()
    for link_model in (
        ImagingStudyProcedure,
        ImagingStudyCondition,
        EncounterImagingStudy,
    ):
        assert db_session.query(link_model).count() == 0


@pytest.fixture
def lock_order(monkeypatch):
    """The study ids locked, in the order the locks were taken."""
    locked = []
    original = CRUDImagingStudy.lock_for_update

    def recording_lock(self, db, study_id):
        locked.append(study_id)
        return original(self, db, study_id)

    monkeypatch.setattr(CRUDImagingStudy, "lock_for_update", recording_lock)
    return locked


def test_bulk_links_lock_studies_in_id_order_and_keep_the_request_order(
    client, db_session, authenticated_headers, patient_id, make_record, lock_order
):
    first, second = _new_study(db_session, patient_id), _new_study(
        db_session, patient_id
    )
    procedure_id = make_record("procedures")
    encounter = Encounter(reason="Checkup", date=TODAY, patient_id=patient_id)
    db_session.add(encounter)
    db_session.commit()

    record_side = client.post(
        _record_url("procedures", procedure_id, "/bulk"),
        json={"imaging_study_ids": [second, first]},
        headers=authenticated_headers,
    )
    visit_side = client.post(
        f"/api/v1/encounters/{encounter.id}/imaging-studies/bulk",
        json={"entity_ids": [second, first]},
        headers=authenticated_headers,
    )

    assert lock_order == [first, second, first, second]
    assert [r["imaging_study_id"] for r in record_side.json()] == [second, first]
    assert [r["entity_id"] for r in visit_side.json()] == [second, first]


def test_update_locks_the_study(client, authenticated_headers, study_id, lock_order):
    response = client.put(
        f"/api/v1/imaging-studies/{study_id}",
        json={"title": "Renamed"},
        headers=authenticated_headers,
    )

    assert response.status_code == 200, response.text
    assert lock_order == [study_id]


@pytest.mark.parametrize("link_type", list(LINK_TYPES))
def test_lists_leave_out_links_to_another_patients_records(
    client,
    db_session,
    authenticated_headers,
    study_id,
    make_record,
    other_patient_id,
    link_type,
):
    _, link_model, _, _ = LINK_TYPES[link_type]
    own = make_record(link_type)
    foreign = make_record(link_type, for_patient_id=other_patient_id)
    entity_fk = IMAGING_STUDY_LINK_CONFIGS[link_type].crud.entity_fk
    # As left by a move that lands between a list's access check and its read
    for record_id in (own, foreign):
        db_session.add(link_model(imaging_study_id=study_id, **{entity_fk: record_id}))
    db_session.commit()

    listed = client.get(_url(study_id, link_type), headers=authenticated_headers)

    assert [row["entity_id"] for row in listed.json()] == [own]
