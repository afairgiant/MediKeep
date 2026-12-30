"""Export tests for imaging studies (JSON, CSV, PDF, summary, links)."""

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.associations import (
    EncounterImagingStudy,
    ImagingStudyCondition,
    ImagingStudyLabResult,
    ImagingStudyProcedure,
)
from app.models.clinical import Condition, Encounter
from app.models.imaging import ImagingStudy
from app.models.labs import LabResult
from app.models.procedures import Procedure
from app.services.export_service import ExportService
from tests.utils.report_story import export_card_rows
from tests.utils.imaging import create_imaging_study
from tests.utils.user import create_test_user_with_patient

EXPORT_URL = "/api/v1/export/data"


def _export(client, headers, **params):
    params.setdefault("format", "json")
    params.setdefault("scope", "imaging_studies")
    return client.get(EXPORT_URL, params=params, headers=headers)


def _rows(client, headers, **params):
    response = _export(client, headers, **params)
    assert response.status_code == 200, response.text
    return response.json()["imaging_studies"]


class TestImagingStudyExport:
    def test_scope_is_listed_in_formats(
        self, client: TestClient, authenticated_headers
    ):
        response = client.get("/api/v1/export/formats", headers=authenticated_headers)
        scopes = {s["value"]: s for s in response.json()["scopes"]}
        assert scopes["imaging_studies"]["label"]

    def test_json_export_has_the_study_details(
        self,
        client: TestClient,
        db_session,
        user_with_patient,
        authenticated_headers,
        test_practitioner,
    ):
        create_imaging_study(
            db_session,
            user_with_patient["patient"].id,
            title="Chest scan",
            accession_number="ACC1",
            referring_physician="Dr Ref",
            practitioner_id=test_practitioner.id,
            report_text="No acute findings.",
            notes="Follow up in a year",
            tags=["lungs"],
        )

        row = _rows(client, authenticated_headers)[0]

        assert row["name"] == "Chest scan"
        assert row["description"] == "CT CHEST"
        assert row["study_date"] == "2026-05-01"
        assert row["modalities"] == ["CT", "SR"]
        assert row["body_part"] == "CHEST"
        assert row["institution"] == "City Hospital"
        assert row["referring_physician"] == "Dr Ref"
        assert row["accession_number"] == "ACC1"
        assert row["practitioner"] == test_practitioner.name
        assert row["series"] == 2
        assert row["images"] == 40
        assert row["report"] == "No acute findings."
        assert row["notes"] == "Follow up in a year"
        assert row["tags"] == ["lungs"]
        assert row["study_instance_uid"] == "1.2.3"

    def test_lists_linked_records(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        study = create_imaging_study(db_session, patient_id)
        visit = Encounter(patient_id=patient_id, reason="Cough", date=date(2026, 5, 1))
        procedure = Procedure(
            patient_id=patient_id, procedure_name="Biopsy", date=date(2026, 5, 2)
        )
        named = Condition(
            patient_id=patient_id,
            condition_name="Pneumonia",
            diagnosis="J18",
            status="active",
        )
        unnamed = Condition(patient_id=patient_id, diagnosis="Asthma", status="active")
        lab_result = LabResult(
            patient_id=patient_id, test_name="Creatinine", status="completed"
        )
        db_session.add_all([visit, procedure, named, unnamed, lab_result])
        db_session.flush()
        db_session.add_all(
            [
                EncounterImagingStudy(encounter_id=visit.id, imaging_study_id=study.id),
                ImagingStudyProcedure(
                    imaging_study_id=study.id, procedure_id=procedure.id
                ),
                ImagingStudyCondition(imaging_study_id=study.id, condition_id=named.id),
                ImagingStudyCondition(
                    imaging_study_id=study.id, condition_id=unnamed.id
                ),
                ImagingStudyLabResult(
                    imaging_study_id=study.id, lab_result_id=lab_result.id
                ),
            ]
        )
        db_session.commit()

        row = _rows(client, authenticated_headers)[0]

        assert row["linked_visits"] == ["Cough (2026-05-01)"]
        assert row["linked_procedures"] == ["Biopsy"]
        assert row["linked_conditions"] == ["Asthma", "Pneumonia"]
        assert row["linked_lab_results"] == ["Creatinine"]

    def test_untitled_study_is_named_from_its_description(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        create_imaging_study(db_session, user_with_patient["patient"].id)

        row = _rows(client, authenticated_headers)[0]

        assert row["name"] == "CT CHEST"

    def test_newest_first_with_undated_last(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        create_imaging_study(
            db_session, patient_id, "1.1", study_date=date(2026, 1, 10)
        )
        create_imaging_study(db_session, patient_id, "1.2", study_date=None)
        create_imaging_study(
            db_session, patient_id, "1.3", study_date=date(2026, 3, 10)
        )

        rows = _rows(client, authenticated_headers)

        assert [r["study_date"] for r in rows] == ["2026-03-10", "2026-01-10", None]

    def test_date_range_filters_by_study_date(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        create_imaging_study(
            db_session, patient_id, "1.1", study_date=date(2026, 1, 10)
        )
        create_imaging_study(
            db_session, patient_id, "1.2", study_date=date(2026, 6, 10)
        )

        rows = _rows(
            client,
            authenticated_headers,
            start_date="2026-05-01",
            end_date="2026-07-01",
        )

        assert [r["study_date"] for r in rows] == ["2026-06-10"]

    def test_other_patients_studies_are_left_out(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        other = create_test_user_with_patient(db_session)
        create_imaging_study(db_session, other["patient"].id, "9.9")
        create_imaging_study(db_session, user_with_patient["patient"].id, "1.1")

        rows = _rows(client, authenticated_headers)

        assert [r["study_instance_uid"] for r in rows] == ["1.1"]

    def test_all_scope_includes_studies(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        create_imaging_study(db_session, user_with_patient["patient"].id)

        data = _export(client, authenticated_headers, scope="all").json()

        assert len(data["imaging_studies"]) == 1

    def test_csv_export_joins_lists_and_translates_headers(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        create_imaging_study(
            db_session, user_with_patient["patient"].id, tags=["lungs"]
        )

        response = _export(client, authenticated_headers, format="csv")

        assert response.status_code == 200
        text = response.content.decode("utf-8")
        assert "IMAGING STUDIES" in text
        assert "Study Date" in text
        assert "Linked Visits" in text
        assert "CT; SR" in text
        assert "[" not in text

    def test_pdf_export_renders(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        create_imaging_study(
            db_session,
            user_with_patient["patient"].id,
            report_text="Line one\nLine two\n" * 200,
            notes="**Important**",
        )

        response = _export(client, authenticated_headers, format="pdf")

        assert response.status_code == 200
        assert response.content.startswith(b"%PDF")

    def test_summary_counts_studies(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        create_imaging_study(db_session, patient_id, "1.1")
        create_imaging_study(db_session, patient_id, "1.2")

        response = client.get("/api/v1/export/summary", headers=authenticated_headers)

        assert response.json()["data"]["counts"]["imaging_studies"] == 2


class TestImagingStudyPdfCard:
    def test_lists_are_joined_and_empty_links_hidden(self):
        rows = dict(
            export_card_rows(
                "imaging_studies",
                {
                    "id": 1,
                    "study_date": "2026-05-01",
                    "modalities": ["CT", "SR"],
                    "linked_visits": ["Cough"],
                    "linked_procedures": [],
                    "linked_conditions": ["Asthma", "Pneumonia"],
                    "linked_lab_results": ["Creatinine"],
                    "series": 2,
                },
                "de",
            )
        )

        assert rows["Untersuchungsdatum:"] == "05/01/2026"
        assert rows["Modalitäten:"] == "CT; SR"
        assert rows["Verknüpfte Besuche:"] == "Cough"
        assert rows["Verknüpfte Erkrankungen:"] == "Asthma; Pneumonia"
        assert rows["Verknüpfte Laborergebnisse:"] == "Creatinine"
        assert "Verknüpfte Eingriffe:" not in rows
        assert rows["Serien:"] == "2"


class TestPlainNameLists:
    def test_symptom_triggers_with_commas_stay_distinct_in_csv(self):
        text = ExportService.__new__(ExportService)._format_csv_value(
            "typical_triggers", ["cold, damp weather", "stress"]
        )

        assert text == "cold, damp weather; stress"

    def test_symptom_triggers_are_joined_in_the_pdf(self):
        rows = dict(
            export_card_rows(
                "symptoms",
                {"id": 1, "typical_triggers": ["cold, damp weather", "stress"]},
                "en",
            )
        )

        assert rows["Typical triggers:"] == "cold, damp weather; stress"
