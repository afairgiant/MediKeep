"""Routes that act on another user's records by id: invitations, file task status, cleanups, stats, writes."""

from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.utils.datetime_utils import get_utc_now
from app.api.v1.endpoints.paperless import _update_entity_file_from_task_result
from app.crud.practitioner import practitioner as practitioner_crud
from app.main import app
from app.models.activity_log import ActivityLog, EntityType
from app.models.models import (
    EntityFile,
    Invitation,
    Medication,
    PatientShare,
    Practitioner,
    Symptom,
    Vitals,
)
from tests.utils.data import create_sample_practitioner
from tests.utils.user import (
    create_test_user_with_patient,
    create_user_token_headers,
    share_patient,
)


def _user_with_patient(db_session: Session):
    created = create_test_user_with_patient(db_session)
    return created["user"], created["patient"]


@pytest.fixture
def owner(db_session: Session):
    return _user_with_patient(db_session)


@pytest.fixture
def other_user(db_session: Session):
    return _user_with_patient(db_session)[0]


class TestBulkInvitationAccept:
    @pytest.fixture
    def recipient(self, db_session: Session):
        return _user_with_patient(db_session)[0]

    @pytest.fixture
    def invitation(self, db_session: Session, owner, recipient):
        owner_user, owner_patient = owner
        invitation = Invitation(
            sent_by_user_id=owner_user.id,
            sent_to_user_id=recipient.id,
            invitation_type="patient_share",
            status="pending",
            title="Patient Records Share",
            context_data={
                "patients": [{"patient_id": owner_patient.id}],
                "permission_level": "view",
                "is_bulk_invite": True,
                "patient_count": 1,
            },
        )
        db_session.add(invitation)
        db_session.commit()
        return invitation

    def _accept(self, client: TestClient, invitation_id: int, user):
        return client.post(
            f"/api/v1/invitations/{invitation_id}/respond",
            json={"response": "accepted"},
            headers=create_user_token_headers(user.username),
        )

    def _shares_for(self, db_session: Session, user) -> int:
        return (
            db_session.query(PatientShare)
            .filter(PatientShare.shared_with_user_id == user.id)
            .count()
        )

    def test_another_user_cannot_accept(
        self, client: TestClient, db_session: Session, invitation, other_user
    ):
        response = self._accept(client, invitation.id, other_user)

        assert response.status_code == 404
        assert self._shares_for(db_session, other_user) == 0
        db_session.refresh(invitation)
        assert invitation.status == "pending"

    def test_recipient_can_accept(
        self, client: TestClient, db_session: Session, invitation, recipient
    ):
        response = self._accept(client, invitation.id, recipient)

        assert response.status_code == 200
        assert self._shares_for(db_session, recipient) == 1

    def test_accepted_invitation_cannot_be_reused(
        self, client: TestClient, db_session: Session, invitation, recipient
    ):
        invitation.status = "accepted"
        db_session.commit()

        assert self._accept(client, invitation.id, recipient).status_code == 404
        assert self._shares_for(db_session, recipient) == 0

    def test_expired_invitation_is_refused(
        self, client: TestClient, db_session: Session, invitation, recipient
    ):
        invitation.expires_at = get_utc_now() - timedelta(days=1)
        db_session.commit()

        assert self._accept(client, invitation.id, recipient).status_code == 400
        assert self._shares_for(db_session, recipient) == 0


class TestRemovedRoutes:
    @pytest.mark.parametrize(
        "path",
        [
            "/api/v1/procedures/scheduled",
            "/api/v1/treatments/ongoing",
            "/api/v1/entity-files/{entity_type}/{entity_id}/cleanup",
        ],
    )
    def test_route_is_not_registered(self, path):
        assert path not in app.openapi()["paths"]


def _medication_file(db_session: Session, patient, **fields) -> EntityFile:
    medication = Medication(
        patient_id=patient.id, medication_name="Med", status="active"
    )
    db_session.add(medication)
    db_session.flush()
    entity_file = EntityFile(
        entity_type="medication",
        entity_id=medication.id,
        file_name="scan.pdf",
        file_path="uploads/scan.pdf",
        file_type="application/pdf",
        uploaded_at=get_utc_now(),
        **fields,
    )
    db_session.add(entity_file)
    db_session.commit()
    return entity_file


class TestPaperlessBackgroundTask:
    URL = "/api/v1/paperless/entity-files/set-background-task"

    @pytest.fixture
    def entity_file(self, db_session: Session, owner):
        return _medication_file(db_session, owner[1])

    def _set_task(self, client: TestClient, entity_file, user):
        return client.post(
            self.URL,
            json={
                "entity_type": "medication",
                "entity_id": entity_file.entity_id,
                "file_name": entity_file.file_name,
                "task_uuid": "task-123",
            },
            headers=create_user_token_headers(user.username),
        )

    def test_another_user_cannot_change_the_file(
        self, client: TestClient, db_session: Session, entity_file, other_user
    ):
        response = self._set_task(client, entity_file, other_user)

        assert response.status_code == 404
        db_session.refresh(entity_file)
        assert entity_file.paperless_task_uuid is None

    def test_owner_can_set_the_task(
        self, client: TestClient, db_session: Session, entity_file, owner
    ):
        response = self._set_task(client, entity_file, owner[0])

        assert response.status_code == 200
        db_session.refresh(entity_file)
        assert entity_file.paperless_task_uuid == "task-123"


class TestPaperlessFilesOfOtherUsers:
    def test_cleanup_only_removes_the_callers_files(
        self, client: TestClient, db_session: Session, owner
    ):
        other, other_patient = _user_with_patient(db_session)
        owners_file = _medication_file(db_session, owner[1], sync_status="failed")
        others_file = _medication_file(db_session, other_patient, sync_status="failed")
        owners_file_id, others_file_id = owners_file.id, others_file.id

        response = client.post(
            "/api/v1/paperless/cleanup",
            headers=create_user_token_headers(other.username),
        )

        assert response.status_code == 200
        assert response.json()["files_deleted"] == 1
        db_session.expire_all()
        assert db_session.get(EntityFile, owners_file_id) is not None
        assert db_session.get(EntityFile, others_file_id) is None

    def test_task_result_from_another_user_is_ignored(
        self, db_session: Session, owner, other_user
    ):
        entity_file = _medication_file(
            db_session, owner[1], paperless_task_uuid="task-9", sync_status="processing"
        )

        _update_entity_file_from_task_result(
            db_session, other_user, "task-9", {"status": "SUCCESS", "document_id": 5}
        )

        db_session.refresh(entity_file)
        assert entity_file.sync_status == "processing"
        assert entity_file.paperless_document_id is None

    def test_task_result_from_the_owner_is_applied(self, db_session: Session, owner):
        entity_file = _medication_file(
            db_session, owner[1], paperless_task_uuid="task-9", sync_status="processing"
        )

        _update_entity_file_from_task_result(
            db_session, owner[0], "task-9", {"status": "SUCCESS", "document_id": 5}
        )

        db_session.refresh(entity_file)
        assert entity_file.sync_status == "synced"


class TestInvitationCleanupIsAdminOnly:
    def test_regular_user_is_forbidden(self, authenticated_client: TestClient):
        response = authenticated_client.post("/api/v1/invitations/cleanup")

        assert response.status_code == 403

    def test_admin_can_run_it(self, admin_client: TestClient):
        response = admin_client.post("/api/v1/invitations/cleanup")

        assert response.status_code == 200


class TestPractitionerDeleteWhileInUse:
    @pytest.fixture
    def practitioner(self, db_session: Session):
        return create_sample_practitioner(db_session)

    def test_linked_practitioner_is_refused(
        self,
        authenticated_client: TestClient,
        db_session: Session,
        practitioner,
        owner,
    ):
        db_session.add(
            Medication(
                patient_id=owner[1].id,
                medication_name="Med",
                status="active",
                practitioner_id=practitioner.id,
            )
        )
        db_session.commit()

        response = authenticated_client.delete(
            f"/api/v1/practitioners/{practitioner.id}"
        )

        assert response.status_code == 409
        assert db_session.get(Practitioner, practitioner.id) is not None

    def test_link_added_after_the_check_is_kept(
        self,
        authenticated_client: TestClient,
        db_session: Session,
        practitioner,
        owner,
        monkeypatch,
    ):
        medication = Medication(
            patient_id=owner[1].id,
            medication_name="Med",
            status="active",
            practitioner_id=practitioner.id,
        )
        db_session.add(medication)
        db_session.commit()
        monkeypatch.setattr(
            practitioner_crud, "is_referenced", lambda *args, **kwargs: False
        )

        response = authenticated_client.delete(
            f"/api/v1/practitioners/{practitioner.id}"
        )

        assert response.status_code == 409
        db_session.expire_all()
        assert db_session.get(Medication, medication.id).practitioner_id == (
            practitioner.id
        )

    def test_unlinked_practitioner_is_deleted(
        self, authenticated_client: TestClient, practitioner
    ):
        response = authenticated_client.delete(
            f"/api/v1/practitioners/{practitioner.id}"
        )

        assert response.status_code == 200


class TestPatientStatsAccess:
    STATS_ROUTES = {
        "vitals": ("/api/v1/vitals/stats", "total_readings"),
        "symptoms": ("/api/v1/symptoms/stats", "total_symptoms"),
    }

    @pytest.fixture(autouse=True)
    def owner_records(self, db_session: Session, owner):
        _, owner_patient = owner
        db_session.add_all(
            [
                Vitals(
                    patient_id=owner_patient.id,
                    recorded_date=get_utc_now(),
                    systolic_bp=120,
                    diastolic_bp=80,
                ),
                Symptom(
                    patient_id=owner_patient.id,
                    symptom_name="Headache",
                    status="active",
                    first_occurrence_date=date.today(),
                ),
            ]
        )
        db_session.commit()

    def _stats(self, client: TestClient, route: str, user, patient_id=None):
        path, _ = self.STATS_ROUTES[route]
        params = {} if patient_id is None else {"patient_id": patient_id}
        return client.get(
            path, params=params, headers=create_user_token_headers(user.username)
        )

    @pytest.mark.parametrize("route", STATS_ROUTES)
    def test_another_users_patient_is_refused(
        self, client: TestClient, route, owner, other_user
    ):
        _, owner_patient = owner
        response = self._stats(client, route, other_user, owner_patient.id)

        assert response.status_code == 403
        assert self.STATS_ROUTES[route][1] not in response.text

    @pytest.mark.parametrize("route", STATS_ROUTES)
    def test_unknown_patient_is_not_found(self, client: TestClient, route, other_user):
        assert self._stats(client, route, other_user, 999999).status_code == 404

    @pytest.mark.parametrize("route", STATS_ROUTES)
    def test_patient_shared_for_viewing_is_allowed(
        self, client: TestClient, db_session: Session, route, owner, other_user
    ):
        owner_user, owner_patient = owner
        db_session.add(
            PatientShare(
                patient_id=owner_patient.id,
                shared_by_user_id=owner_user.id,
                shared_with_user_id=other_user.id,
                permission_level="view",
                is_active=True,
            )
        )
        db_session.commit()

        response = self._stats(client, route, other_user, owner_patient.id)

        assert response.status_code == 200
        assert response.json()[self.STATS_ROUTES[route][1]] == 1

    @pytest.mark.parametrize("route", STATS_ROUTES)
    def test_no_patient_id_uses_the_callers_own_patient(
        self, client: TestClient, route, owner, other_user
    ):
        owner_user, _ = owner
        key = self.STATS_ROUTES[route][1]

        assert self._stats(client, route, owner_user).json()[key] == 1
        assert self._stats(client, route, other_user).json()[key] == 0


DEXCOM_CSV = (
    "Index,Timestamp (YYYY-MM-DDThh:mm:ss),Event Type,Glucose Value (mg/dL)\n"
    "1,2025-02-23T00:04:27,EGV,120\n"
)


def _create_medication(client, patient_id, headers):
    return client.post(
        f"/api/v1/patients/{patient_id}/medications/",
        json={"medication_name": "Med", "patient_id": patient_id},
        headers=headers,
    )


def _create_vitals(client, patient_id, headers):
    return client.post(
        f"/api/v1/vitals/patient/{patient_id}/vitals/",
        json={
            "patient_id": patient_id,
            "recorded_date": "2025-03-01T09:00:00",
            "heart_rate": 70,
        },
        headers=headers,
    )


def _vitals_csv_upload(client, patient_id, headers, step, **form):
    return client.post(
        f"/api/v1/vitals/patient/{patient_id}/import/{step}",
        data={"device_key": "dexcom_clarity", **form},
        files={"file": ("clarity.csv", DEXCOM_CSV, "text/csv")},
        headers=headers,
    )


def _preview_import(client, patient_id, headers):
    return _vitals_csv_upload(client, patient_id, headers, "preview")


def _execute_import(client, patient_id, headers):
    return _vitals_csv_upload(
        client, patient_id, headers, "execute", skip_duplicates="false"
    )


def _delete_imported_day(client, patient_id, headers):
    return client.delete(
        f"/api/v1/vitals/patient/{patient_id}/import/dexcom_clarity/date/2025-02-23",
        headers=headers,
    )


# route -> (call, model it writes, row count after a successful call)
WRITE_ROUTES = {
    "create_medication": (_create_medication, Medication, 1),
    "create_vitals": (_create_vitals, Vitals, 2),
    "preview_import": (_preview_import, Vitals, 1),
    "execute_import": (_execute_import, Vitals, 2),
    "delete_imported_day": (_delete_imported_day, Vitals, 0),
}


class TestPatientWriteRoutesNeedEdit:
    @pytest.fixture(autouse=True)
    def imported_reading(self, db_session: Session, owner):
        db_session.add(
            Vitals(
                patient_id=owner[1].id,
                recorded_date=datetime(2025, 2, 23, 8, 0),
                blood_glucose=110,
                import_source="dexcom_clarity",
            )
        )
        db_session.commit()

    def _count(self, db_session: Session, model, patient) -> int:
        db_session.expire_all()
        return db_session.query(model).filter(model.patient_id == patient.id).count()

    def _headers(self, db_session: Session, owner, level):
        owner_user, owner_patient = owner
        if level is None:
            return create_user_token_headers(owner_user.username)
        return share_patient(db_session, owner_user, owner_patient.id, level)[1]

    @pytest.mark.parametrize("route", WRITE_ROUTES)
    def test_view_share_is_refused(
        self, client: TestClient, db_session: Session, owner, route
    ):
        call, model, _ = WRITE_ROUTES[route]
        owner_patient = owner[1]
        before = self._count(db_session, model, owner_patient)

        response = call(
            client, owner_patient.id, self._headers(db_session, owner, "view")
        )

        assert response.status_code == 403
        assert self._count(db_session, model, owner_patient) == before

    @pytest.mark.parametrize("level", [None, "edit"], ids=["owner", "edit_share"])
    @pytest.mark.parametrize("route", WRITE_ROUTES)
    def test_writers_succeed(
        self, client: TestClient, db_session: Session, owner, route, level
    ):
        call, model, expected = WRITE_ROUTES[route]
        owner_patient = owner[1]

        response = call(
            client, owner_patient.id, self._headers(db_session, owner, level)
        )

        assert response.status_code == 200
        assert self._count(db_session, model, owner_patient) == expected

    def test_medication_create_is_activity_logged(
        self, client: TestClient, db_session: Session, owner
    ):
        response = _create_medication(
            client, owner[1].id, self._headers(db_session, owner, "edit")
        )

        logged = (
            db_session.query(ActivityLog)
            .filter(
                ActivityLog.entity_type == EntityType.MEDICATION,
                ActivityLog.entity_id == response.json()["id"],
            )
            .count()
        )
        assert logged == 1


def test_no_route_takes_a_permission_level_from_the_client():
    exposed = [
        f"{method.upper()} {path}"
        for path, operations in app.openapi()["paths"].items()
        for method, operation in operations.items()
        for param in operation.get("parameters", [])
        if param["name"] == "required_permission"
    ]
    assert exposed == []
