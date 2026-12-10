"""A visit's conditions are its condition links, wherever a visit is read or written."""

# pylint: disable=redefined-outer-name

import asyncio
from datetime import date

import pytest

from app.models.models import Condition, Encounter, EncounterCondition
from app.services.custom_report_service import CustomReportService
from app.services.export_service import ExportService


def _condition(db, patient_id, **values):
    condition = Condition(
        patient_id=patient_id,
        diagnosis=values.pop("diagnosis", "Asthma"),
        status="active",
        **values,
    )
    db.add(condition)
    db.commit()
    return condition


def _visit(db, patient_id, *conditions, notes=None):
    visit = Encounter(
        patient_id=patient_id, reason="Checkup", date=date(2025, 1, 10), notes=notes
    )
    db.add(visit)
    db.flush()
    for condition, note in conditions:
        db.add(
            EncounterCondition(
                encounter_id=visit.id,
                condition_id=condition.id,
                relevance_note=note,
            )
        )
    db.commit()
    return visit


@pytest.fixture
def patient_id(user_with_patient):
    return user_with_patient["patient"].id


@pytest.fixture
def body(patient_id):
    return {"reason": "Checkup", "date": "2025-01-10", "patient_id": patient_id}


class TestWritingACondition:
    def test_a_condition_id_is_refused_when_creating(
        self, client, authenticated_headers, db_session, patient_id, body
    ):
        condition = _condition(db_session, patient_id)

        response = client.post(
            "/api/v1/encounters/",
            json={**body, "condition_id": condition.id},
            headers=authenticated_headers,
        )

        assert response.status_code == 422
        assert "condition_id" in response.text and "links" in response.text
        assert db_session.query(Encounter).count() == 0

    def test_a_condition_id_is_refused_when_updating(
        self, client, authenticated_headers, db_session, patient_id
    ):
        condition = _condition(db_session, patient_id)
        visit = _visit(db_session, patient_id, notes="before")

        response = client.put(
            f"/api/v1/encounters/{visit.id}",
            json={"notes": "after", "condition_id": condition.id},
            headers=authenticated_headers,
        )

        assert response.status_code == 422
        db_session.refresh(visit)
        assert visit.notes == "before"
        assert db_session.query(EncounterCondition).count() == 0

    @pytest.mark.parametrize("empty", [None, "missing"])
    def test_an_empty_condition_id_is_let_through_and_not_returned(
        self, client, authenticated_headers, db_session, patient_id, body, empty
    ):
        """A page opened before the field was retired still sends it empty."""
        sent = body if empty == "missing" else {**body, "condition_id": None}

        created = client.post(
            "/api/v1/encounters/", json=sent, headers=authenticated_headers
        )
        assert created.status_code == 200, created.text
        visit_id = created.json()["id"]
        update = {"notes": "after"}
        if empty is None:
            update["condition_id"] = None
        updated = client.put(
            f"/api/v1/encounters/{visit_id}",
            json=update,
            headers=authenticated_headers,
        )
        fetched = client.get(
            f"/api/v1/encounters/{visit_id}", headers=authenticated_headers
        )

        assert updated.status_code == fetched.status_code == 200
        for data in (created.json(), updated.json(), fetched.json()):
            assert "condition_id" not in data
        assert fetched.json()["notes"] == "after"


class TestExport:
    def test_a_visit_exports_the_conditions_linked_to_it_oldest_first(
        self, db_session, user_with_patient, patient_id
    ):
        named = _condition(db_session, patient_id, condition_name="Hypertension")
        plain = _condition(db_session, patient_id, diagnosis="Asthma")
        _visit(db_session, patient_id, (plain, "seasonal"), (named, None))
        _visit(db_session, patient_id)

        exported = ExportService(db_session)._export_encounters(
            user_with_patient["patient"], None, None
        )

        by_links = sorted(exported, key=lambda row: len(row["associated_conditions"]))
        assert all("condition" not in row for row in exported)
        assert by_links[0]["associated_conditions"] == []
        assert by_links[1]["associated_conditions"] == [
            {
                "condition_id": plain.id,
                "condition_name": "Asthma",
                "relevance_note": "seasonal",
            },
            {
                "condition_id": named.id,
                "condition_name": "Hypertension",
                "relevance_note": None,
            },
        ]


class TestCustomReport:
    @staticmethod
    def _records(db_session, patient_id, visit):
        return asyncio.run(
            CustomReportService(db_session)._get_selected_records(
                patient_id, "encounters", [visit.id]
            )
        )

    def test_a_visit_shows_the_names_of_its_linked_conditions(
        self, db_session, patient_id
    ):
        named = _condition(db_session, patient_id, condition_name="Hypertension")
        plain = _condition(db_session, patient_id, diagnosis="Asthma")
        visit = _visit(db_session, patient_id, (plain, None), (named, None))

        records = self._records(db_session, patient_id, visit)

        assert records[0]["condition_name"] == "Asthma, Hypertension"

    def test_a_visit_without_a_linked_condition_shows_none(
        self, db_session, patient_id
    ):
        visit = _visit(db_session, patient_id)

        records = self._records(db_session, patient_id, visit)

        assert "condition_name" not in records[0]
