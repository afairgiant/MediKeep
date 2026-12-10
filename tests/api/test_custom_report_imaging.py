"""Custom report tests for imaging studies (record picker, filters, ownership, PDF)."""

import io
from datetime import date

from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.models.imaging import ImagingStudy
from app.services.custom_report_pdf_generator import (
    CustomReportPDFGenerator,
    escape_report_data,
)
from tests.utils.report_story import story_texts
from tests.utils.user import create_test_user_with_patient

SUMMARY_URL = "/api/v1/custom-reports/data-summary"
GENERATE_URL = "/api/v1/custom-reports/generate"


def _study(db: Session, patient_id: int, uid: str = "1.2.3", **overrides):
    fields = {
        "patient_id": patient_id,
        "study_instance_uid": uid,
        "study_date": date(2026, 5, 1),
        "modalities": ["CT", "SR"],
        "study_description": "CT CHEST",
        "body_part": "CHEST",
        "institution_name": "City Hospital",
        "series_count": 2,
        "instance_count": 40,
        "total_size": 0,
    }
    fields.update(overrides)
    study = ImagingStudy(**fields)
    db.add(study)
    db.commit()
    return study


def _summary(client, headers, **params):
    response = client.get(SUMMARY_URL, params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["categories"]["imaging_studies"]


def _generate(client, headers, record_ids):
    return client.post(
        GENERATE_URL,
        json={
            "selected_records": [
                {"category": "imaging_studies", "record_ids": record_ids}
            ]
        },
        headers=headers,
    )


class TestImagingRecordPicker:
    def test_listed_by_display_name_with_details(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _study(db_session, user_with_patient["patient"].id, title="Chest scan")

        category = _summary(client, authenticated_headers)

        assert category["count"] == 1
        record = category["records"][0]
        assert record["title"] == "Chest scan"
        assert record["date"].startswith("2026-05-01")
        assert "CT, SR" in record["key_info"]
        assert "CHEST" in record["key_info"]
        assert "City Hospital" in record["key_info"]

    def test_shows_the_studys_practitioner(
        self,
        client: TestClient,
        db_session,
        user_with_patient,
        authenticated_headers,
        test_practitioner,
    ):
        _study(
            db_session,
            user_with_patient["patient"].id,
            practitioner_id=test_practitioner.id,
        )

        record = _summary(client, authenticated_headers)["records"][0]

        assert record["practitioner"] == test_practitioner.name

    def test_practitioners_are_not_loaded_per_record(
        self,
        client: TestClient,
        db_session,
        user_with_patient,
        authenticated_headers,
        test_practitioner,
    ):
        patient_id = user_with_patient["patient"].id
        for uid in ("1.1", "1.2", "1.3"):
            _study(db_session, patient_id, uid, practitioner_id=test_practitioner.id)
        db_session.expunge_all()
        statements = []

        def record(conn, cursor, statement, *args):
            statements.append(statement)

        engine = db_session.get_bind()
        event.listen(engine, "before_cursor_execute", record)
        try:
            _summary(client, authenticated_headers)
        finally:
            event.remove(engine, "before_cursor_execute", record)

        per_row = [s for s in statements if "WHERE practitioners.id = " in s]
        assert per_row == []

    def test_untitled_study_uses_its_description(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _study(db_session, user_with_patient["patient"].id)

        record = _summary(client, authenticated_headers)["records"][0]

        assert record["title"] == "CT CHEST"

    def test_date_range_uses_study_date(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        _study(db_session, patient_id, "1.1", study_date=date(2026, 1, 10))
        kept = _study(db_session, patient_id, "1.2", study_date=date(2026, 6, 10))

        category = _summary(
            client,
            authenticated_headers,
            start_date="2026-05-01",
            end_date="2026-07-01",
        )

        assert [r["id"] for r in category["records"]] == [kept.id]

    def test_tag_filter_matches_study_tags(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        tagged = _study(db_session, patient_id, "1.1", tags=["knee"])
        _study(db_session, patient_id, "1.2")

        category = _summary(client, authenticated_headers, tags="knee")

        assert [r["id"] for r in category["records"]] == [tagged.id]


class TestImagingReportGeneration:
    def test_generates_pdf_with_selected_study(
        self,
        client: TestClient,
        db_session,
        user_with_patient,
        authenticated_headers,
        test_practitioner,
    ):
        study = _study(
            db_session,
            user_with_patient["patient"].id,
            practitioner_id=test_practitioner.id,
            report_text="No acute findings",
        )

        response = _generate(client, authenticated_headers, [study.id])

        assert response.status_code == 200, response.text
        assert response.headers.get("content-type") == "application/pdf"

    def test_rejects_another_patients_study(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        stranger = create_test_user_with_patient(db_session)["patient"]
        foreign = _study(db_session, stranger.id)

        response = _generate(client, authenticated_headers, [foreign.id])

        assert response.status_code == 403


class TestImagingPdfFormatter:
    RECORD = {
        "display_name": "Chest scan",
        "title": "Chest scan",
        "study_description": "CT CHEST",
        "study_date": "2026-05-01",
        "modalities": ["CT"],
        "body_part": "CHEST",
        "institution_name": "City Hospital",
        "referring_physician": "Dr Grey",
        "practitioner_name": "Dr House",
        "accession_number": "A100",
        "series_count": 2,
        "instance_count": 40,
        "report_text": "No acute findings\r\nLungs clear",
        "notes": "Follow up in a year",
        "tags": ["lungs"],
    }

    def _lines(self, records):
        generator = CustomReportPDFGenerator()
        return story_texts(generator._format_imaging_studies(records))

    def test_lists_the_study_details_without_images(self):
        lines = self._lines([self.RECORD])

        assert "<b>Chest scan</b> - " in lines[0]
        for expected in (
            "Modality: CT",
            "Description: CT CHEST",
            "Body part: CHEST",
            "Institution: City Hospital",
            "Referring Physician: Dr Grey",
            "Practitioner: Dr House",
            "Accession Number: A100",
            "Series: 2",
            "Images: 40",
            "Report: No acute findings<br/>Lungs clear",
            "Notes: Follow up in a year",
            "Tags: lungs",
        ):
            assert expected in lines

    def test_untitled_study_does_not_repeat_its_description(self):
        lines = self._lines(
            [{**self.RECORD, "title": None, "display_name": "CT CHEST"}]
        )

        assert lines[0].startswith("<b>CT CHEST</b>")
        assert "Description: CT CHEST" not in lines

    def test_nameless_study_is_named_by_its_category(self):
        lines = self._lines([{**self.RECORD, "display_name": None}])

        assert lines[0].startswith("<b>Imaging Studies</b>")

    def test_a_report_longer_than_a_page_still_builds(self):
        generator = CustomReportPDFGenerator()
        long_report = "\n".join(f"Finding line {n}" for n in range(120))
        story = generator._format_imaging_studies(
            [{**self.RECORD, "report_text": long_report}]
        )

        SimpleDocTemplate(io.BytesIO(), pagesize=letter).build(story)

    def test_notes_are_rendered_as_markdown(self):
        escaped = escape_report_data(
            {"data": {"imaging_studies": [{**self.RECORD, "notes": "**Follow up**"}]}}
        )

        lines = self._lines(escaped["data"]["imaging_studies"])

        assert any("<b>Follow up</b>" in line for line in lines)
        assert not any("**Follow up**" in line for line in lines)

    def test_studies_on_the_same_day_are_ordered_by_name(self):
        later_name = {**self.RECORD, "display_name": "Zeta"}
        earlier_name = {**self.RECORD, "display_name": "Alpha"}

        text = "\n".join(self._lines([later_name, earlier_name]))

        assert text.index("Alpha") < text.index("Zeta")

    def test_newest_study_first(self):
        older = {**self.RECORD, "study_date": "2026-01-10", "display_name": "Older"}
        newer = {**self.RECORD, "study_date": "2026-06-10", "display_name": "Newer"}

        text = "\n".join(self._lines([older, newer]))

        assert text.index("Newer") < text.index("Older")
