"""Vitals readings that come from blood donations, through the API."""

from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.utils.datetime_utils import get_facility_timezone
from app.crud.activity_log import activity_log as activity_log_crud
from app.crud.patient import patient as patient_crud
from app.models.activity_log import EntityType
from app.models.models import BloodDonation, Vitals
from app.schemas.patient import PatientCreate
from tests.utils.user import create_random_user, create_user_token_headers

DONATIONS = "/api/v1/blood-donations/"
VITALS = "/api/v1/vitals/"


def _noon(day: str) -> str:
    """A donation's reading time as the API sends it: noon in the facility zone."""
    moment = datetime.fromisoformat(f"{day}T12:00:00").replace(
        tzinfo=get_facility_timezone()
    )
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _donation(client: TestClient, headers, patient_id: int, **overrides) -> dict:
    payload = {
        "donation_date": "2026-09-01",
        "donation_type": "whole_blood",
        "patient_id": patient_id,
        "systolic_bp": 125,
        "diastolic_bp": 80,
        "temperature": 98.4,
    }
    payload.update(overrides)
    response = client.post(DONATIONS, json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _readings(client: TestClient, headers) -> list:
    response = client.get(VITALS, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _by_hand(client: TestClient, headers, patient_id: int, **overrides) -> dict:
    payload = {
        "recorded_date": "2026-09-02T10:00:00Z",
        "heart_rate": 64,
        "patient_id": patient_id,
    }
    payload.update(overrides)
    response = client.post(VITALS, json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _someone_else(db_session: Session):
    owner = create_random_user(db_session)
    patient = patient_crud.create_for_user(
        db_session,
        user_id=owner["user"].id,
        patient_data=PatientCreate(
            first_name="Other",
            last_name="Person",
            birth_date=date(1990, 1, 1),
            gender="F",
        ),
    )
    owner["user"].active_patient_id = patient.id
    db_session.commit()
    return create_user_token_headers(owner["user"].username)


class TestDonationReadingInVitals:
    def test_a_saved_donation_shows_up_in_vitals(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        donation = _donation(client, authenticated_headers, patient_id)

        readings = _readings(client, authenticated_headers)

        assert len(readings) == 1
        reading = readings[0]
        assert reading["blood_donation_id"] == donation["id"]
        assert reading["systolic_bp"] == 125
        assert reading["diastolic_bp"] == 80
        assert reading["temperature"] == 98.4
        assert reading["recorded_date"] == _noon("2026-09-01")
        assert reading["patient_id"] == patient_id

    def test_vitals_statistics_include_the_reading(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        _donation(client, authenticated_headers, user_with_patient["patient"].id)

        stats = client.get(VITALS + "stats", headers=authenticated_headers).json()

        assert stats["total_readings"] == 1
        assert stats["current_temperature"] == 98.4
        assert stats["avg_systolic_bp"] == 125

    def test_updating_and_deleting_the_donation_follow_through(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        donation = _donation(
            client, authenticated_headers, user_with_patient["patient"].id
        )

        updated = client.put(
            f"{DONATIONS}{donation['id']}",
            json={"donation_date": "2026-09-03", "temperature": 99.5},
            headers=authenticated_headers,
        )
        assert updated.status_code == 200, updated.text
        reading = _readings(client, authenticated_headers)[0]
        assert reading["temperature"] == 99.5
        assert reading["systolic_bp"] == 125
        assert reading["recorded_date"] == _noon("2026-09-03")

        deleted = client.delete(
            f"{DONATIONS}{donation['id']}", headers=authenticated_headers
        )
        assert deleted.status_code == 200, deleted.text
        assert _readings(client, authenticated_headers) == []

    def test_a_hand_entered_reading_has_no_donation(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        reading = _by_hand(
            client, authenticated_headers, user_with_patient["patient"].id
        )

        assert reading["blood_donation_id"] is None

    def test_a_donation_matching_a_hand_entered_reading_is_left_out(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        by_hand = _by_hand(
            client,
            authenticated_headers,
            patient_id,
            recorded_date="2026-09-01T07:30:00Z",
            systolic_bp=125,
            diastolic_bp=80,
        )
        donation = _donation(client, authenticated_headers, patient_id)

        readings = {r["id"]: r for r in _readings(client, authenticated_headers)}

        assert len(readings) == 2
        linked = next(r for r in readings.values() if r["blood_donation_id"])
        assert linked["blood_donation_id"] == donation["id"]
        assert linked["systolic_bp"] is None and linked["temperature"] == 98.4
        assert readings[by_hand["id"]]["systolic_bp"] == 125


class TestDonationNamesItsReading:
    def test_create_get_list_and_update_name_the_reading(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        created = _donation(client, authenticated_headers, patient_id)
        reading_id = _readings(client, authenticated_headers)[0]["id"]

        assert created["vitals_reading_id"] == reading_id
        fetched = client.get(
            f"{DONATIONS}{created['id']}", headers=authenticated_headers
        ).json()
        assert fetched["vitals_reading_id"] == reading_id
        listed = client.get(DONATIONS, headers=authenticated_headers).json()
        assert [d["vitals_reading_id"] for d in listed] == [reading_id]
        updated = client.put(
            f"{DONATIONS}{created['id']}",
            json={"temperature": 99.0},
            headers=authenticated_headers,
        ).json()
        assert updated["vitals_reading_id"] == reading_id

    def test_a_donation_without_a_reading_names_none(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        created = _donation(
            client,
            authenticated_headers,
            patient_id,
            systolic_bp=None,
            diastolic_bp=None,
            temperature=None,
        )

        assert created["vitals_reading_id"] is None
        listed = client.get(DONATIONS, headers=authenticated_headers).json()
        assert [d["vitals_reading_id"] for d in listed] == [None]

    def test_each_listed_donation_names_its_own_reading(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        first = _donation(client, authenticated_headers, patient_id)
        _donation(
            client,
            authenticated_headers,
            patient_id,
            donation_date="2026-09-02",
            systolic_bp=None,
            diastolic_bp=None,
            temperature=None,
        )
        third = _donation(
            client, authenticated_headers, patient_id, donation_date="2026-09-03"
        )
        readings = {
            r["blood_donation_id"]: r["id"]
            for r in _readings(client, authenticated_headers)
        }

        listed = client.get(DONATIONS, headers=authenticated_headers).json()

        assert {d["id"]: d["vitals_reading_id"] for d in listed} == {
            first["id"]: readings[first["id"]],
            third["id"]: readings[third["id"]],
            listed[1]["id"]: None,
        }

    def test_clearing_the_values_makes_it_name_none(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        created = _donation(
            client, authenticated_headers, user_with_patient["patient"].id
        )

        cleared = client.put(
            f"{DONATIONS}{created['id']}",
            json={"systolic_bp": None, "diastolic_bp": None, "temperature": None},
            headers=authenticated_headers,
        ).json()

        assert cleared["vitals_reading_id"] is None


class TestDeletingThePatient:
    def test_deleting_a_patient_with_a_donation_and_its_reading_works(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        patient_id = user_with_patient["patient"].id
        _donation(client, authenticated_headers, patient_id)
        _by_hand(client, authenticated_headers, patient_id)

        response = client.delete(
            f"/api/v1/patient-management/{patient_id}", headers=authenticated_headers
        )

        assert response.status_code == 200, response.text
        assert db_session.query(Vitals).filter_by(patient_id=patient_id).count() == 0
        assert db_session.query(BloodDonation).count() == 0


class TestLinkedReadingIsRefused:
    def _linked(self, client, headers, user_with_patient) -> dict:
        _donation(client, headers, user_with_patient["patient"].id)
        return _readings(client, headers)[0]

    def test_update_is_refused(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        reading = self._linked(client, authenticated_headers, user_with_patient)

        response = client.put(
            f"{VITALS}{reading['id']}",
            json={"temperature": 101.0},
            headers=authenticated_headers,
        )

        assert response.status_code == 409, response.text
        assert _readings(client, authenticated_headers)[0]["temperature"] == 98.4

    def test_delete_is_refused_and_not_logged(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        reading = self._linked(client, authenticated_headers, user_with_patient)

        response = client.delete(
            f"{VITALS}{reading['id']}", headers=authenticated_headers
        )

        assert response.status_code == 409, response.text
        assert len(_readings(client, authenticated_headers)) == 1
        # Nothing was deleted, so the activity log must not say it was
        assert (
            activity_log_crud.get_by_entity(
                db_session, entity_type=EntityType.VITALS, entity_id=reading["id"]
            )
            == []
        )

    def test_someone_without_access_gets_not_found_not_conflict(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        reading = self._linked(client, authenticated_headers, user_with_patient)
        stranger = _someone_else(db_session)

        update = client.put(
            f"{VITALS}{reading['id']}", json={"temperature": 101.0}, headers=stranger
        )
        delete = client.delete(f"{VITALS}{reading['id']}", headers=stranger)

        assert update.status_code == 404
        assert delete.status_code == 404

    def test_hand_entered_readings_can_still_be_changed_and_deleted(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        reading = _by_hand(
            client, authenticated_headers, user_with_patient["patient"].id
        )

        updated = client.put(
            f"{VITALS}{reading['id']}",
            json={"heart_rate": 70},
            headers=authenticated_headers,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["heart_rate"] == 70

        deleted = client.delete(
            f"{VITALS}{reading['id']}", headers=authenticated_headers
        )
        assert deleted.status_code == 200, deleted.text

    def test_a_missing_reading_is_still_not_found(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        update = client.put(
            f"{VITALS}99999", json={"heart_rate": 70}, headers=authenticated_headers
        )
        delete = client.delete(f"{VITALS}99999", headers=authenticated_headers)

        assert update.status_code == 404
        assert delete.status_code == 404

    def test_the_link_cannot_be_set_through_vitals(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        patient_id = user_with_patient["patient"].id
        donation = _donation(
            client, authenticated_headers, patient_id, temperature=None
        )

        created = _by_hand(
            client, authenticated_headers, patient_id, blood_donation_id=donation["id"]
        )
        assert created["blood_donation_id"] is None

        updated = client.put(
            f"{VITALS}{created['id']}",
            json={"blood_donation_id": donation["id"], "heart_rate": 66},
            headers=authenticated_headers,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["blood_donation_id"] is None
        stored = db_session.get(Vitals, created["id"])
        assert stored.blood_donation_id is None
