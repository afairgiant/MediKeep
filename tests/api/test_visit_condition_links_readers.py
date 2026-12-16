"""A visit's conditions are its condition links, wherever a visit is read or written."""

# pylint: disable=redefined-outer-name

import asyncio
import io
from datetime import date

import pdfplumber
import pytest
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate

from app.models.models import (
    Condition,
    Encounter,
    EncounterCondition,
    Patient,
)
from app.services.custom_report_pdf_generator import CustomReportPDFGenerator
from app.services.custom_report_service import CustomReportService
from app.services.export_service import ExportService
from app.services.report_translations import get_translator
from tests.utils.report_story import export_card_rows, story_texts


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


def _visit(db, patient_id, *conditions, notes=None, reason="Checkup", day=10):
    visit = Encounter(
        patient_id=patient_id, reason=reason, date=date(2025, 1, day), notes=notes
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


class TestExportOfAConditionListsItsVisits:
    """The other end of the link, as `associated_medications` is for medications."""

    @staticmethod
    def _exported(db_session, user_with_patient):
        return ExportService(db_session)._export_conditions(
            user_with_patient["patient"], None, None
        )

    def test_a_condition_lists_its_linked_visits_newest_first(
        self, db_session, user_with_patient, patient_id
    ):
        condition = _condition(db_session, patient_id)
        older = _visit(
            db_session, patient_id, (condition, "first look"), reason="Older", day=2
        )
        newer = _visit(
            db_session, patient_id, (condition, None), reason="Newer", day=20
        )
        _visit(db_session, patient_id, reason="Not linked", day=25)

        exported = self._exported(db_session, user_with_patient)

        assert exported[0]["associated_visits"] == [
            {
                "visit_id": newer.id,
                "reason": "Newer",
                "date": "2025-01-20",
                "relevance_note": None,
            },
            {
                "visit_id": older.id,
                "reason": "Older",
                "date": "2025-01-02",
                "relevance_note": "first look",
            },
        ]

    def test_a_condition_without_visits_exports_an_empty_list(
        self, db_session, user_with_patient, patient_id
    ):
        _condition(db_session, patient_id)

        exported = self._exported(db_session, user_with_patient)

        assert exported[0]["associated_visits"] == []

    def test_a_visit_of_another_patient_is_never_listed(
        self, db_session, user_with_patient, patient_id
    ):
        condition = _condition(db_session, patient_id)
        other = Patient(
            user_id=user_with_patient["user"].id,
            owner_user_id=user_with_patient["user"].id,
            first_name="Other",
            last_name="Patient",
            birth_date=date(1990, 1, 1),
        )
        db_session.add(other)
        db_session.commit()
        _visit(db_session, other.id, (condition, None), reason="Someone else's visit")

        exported = self._exported(db_session, user_with_patient)

        assert exported[0]["associated_visits"] == []

    @pytest.mark.parametrize(
        "language, label",
        [("en", "Associated visits"), ("de", "Zugehörige Arztbesuche")],
    )
    def test_the_pdf_card_lists_them_under_a_translated_label(self, language, label):
        record = {
            "condition_name": "Asthma",
            "diagnosis": "Asthma",
            "associated_visits": [
                {"reason": "Newer", "date": "2025-01-20", "relevance_note": None},
                {"reason": "Older", "date": "2025-01-02", "relevance_note": "first"},
            ],
        }

        rows = dict(export_card_rows("conditions", record, language))

        value = rows[f"{label}:"]
        assert value.index("Newer, 01/20/2025") < value.index("Older, 01/02/2025")
        assert value.endswith("(first)")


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


class TestCustomReportConditionShowsItsVisits:
    """The other end of the link: a condition lists the visits linked to it."""

    @staticmethod
    def _records(db_session, condition):
        return asyncio.run(
            CustomReportService(db_session)._get_selected_records(
                condition.patient_id, "conditions", [condition.id]
            )
        )

    def test_a_condition_lists_its_linked_visits_newest_first(
        self, db_session, patient_id
    ):
        condition = _condition(db_session, patient_id)
        _visit(db_session, patient_id, (condition, "first look"), reason="Older", day=2)
        _visit(db_session, patient_id, (condition, None), reason="Newer", day=20)
        _visit(db_session, patient_id, reason="Not linked", day=25)

        records = self._records(db_session, condition)

        assert records[0]["associated_visits"] == [
            {"reason": "Newer", "date": "2025-01-20"},
            {"reason": "Older", "date": "2025-01-02", "relevance_note": "first look"},
        ]

    def test_a_condition_without_visits_has_no_entry(self, db_session, patient_id):
        condition = _condition(db_session, patient_id)

        assert "associated_visits" not in self._records(db_session, condition)[0]

    def test_a_visit_of_another_patient_is_never_listed(
        self, db_session, user_with_patient, patient_id
    ):
        condition = _condition(db_session, patient_id)
        other = Patient(
            user_id=user_with_patient["user"].id,
            owner_user_id=user_with_patient["user"].id,
            first_name="Other",
            last_name="Patient",
            birth_date=date(1990, 1, 1),
        )
        db_session.add(other)
        db_session.commit()
        # Not possible through the API; written directly to see that a report holds
        _visit(db_session, other.id, (condition, None), reason="Someone else's visit")

        assert "associated_visits" not in self._records(db_session, condition)[0]

    def test_the_card_draws_the_visits_under_the_translated_visits_label(self):
        generator = CustomReportPDFGenerator()
        generator.translator = get_translator("en", "mdy")
        record = {
            "condition_name": "Asthma",
            "associated_visits": [
                {"reason": "Newer", "date": "2025-01-20"},
                {"reason": "Older", "date": "2025-01-02", "relevance_note": "first"},
            ],
        }

        lines = story_texts(generator._format_single_condition(record))

        assert "Medical Visits: Newer, 01/20/2025; Older, 01/02/2025 (first)" in lines

    def test_a_condition_with_very_many_visits_still_renders_every_one(self):
        generator = CustomReportPDFGenerator()
        generator.translator = get_translator("en", "mdy")
        record = {
            "condition_name": "Asthma",
            "associated_visits": [
                {"reason": f"Consultation {number:03d}", "date": "2025-01-20"}
                for number in range(200)
            ],
        }
        output = io.BytesIO()

        SimpleDocTemplate(output, pagesize=letter).build(
            generator._format_single_condition(record)
        )

        with pdfplumber.open(io.BytesIO(output.getvalue())) as pdf:
            text = "".join(page.extract_text() or "" for page in pdf.pages)
        squeezed = text.replace("\n", "").replace(" ", "")
        assert len(pdf.pages) > 1
        assert all(f"Consultation{number:03d}," in squeezed for number in range(200))

    def test_a_card_without_visits_has_no_visits_row(self):
        generator = CustomReportPDFGenerator()
        generator.translator = get_translator("en", "mdy")

        lines = story_texts(generator._format_single_condition({"condition_name": "A"}))

        assert not any(line.startswith("Medical Visits") for line in lines)
