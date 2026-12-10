"""Export tests for the DICOM files of imaging studies (ZIP layout, limits, cleanup)."""

import io
import zipfile
from datetime import date

from fastapi.testclient import TestClient

from app.api.v1.endpoints import export as export_endpoints
from app.core.config import settings
from app.services.export_attachments import INDEX_NAME, LEFT_OUT_MANIFEST_NAME
from app.services.imaging_storage import import_staging_root
from tests.utils.imaging import DICOM_BYTES, add_stored_series, create_imaging_study
from tests.utils.user import create_test_user_with_patient

EXPORT_URL = "/api/v1/export/data"
BULK_URL = "/api/v1/export/bulk"


def _stored_study(db, patient_id, uid="1.2.3", series_specs=((1, 2),), **overrides):
    study = create_imaging_study(db, patient_id, uid, **overrides)
    add_stored_series(db, study, series_specs)
    db.commit()
    return study


def _export(client, headers, **params):
    params.setdefault("format", "json")
    params.setdefault("scope", "imaging_studies")
    params.setdefault("include_imaging_files", "true")
    return client.get(EXPORT_URL, params=params, headers=headers)


def _zip(response) -> zipfile.ZipFile:
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    return zipfile.ZipFile(io.BytesIO(response.content))


def _dicom_names(zip_file: zipfile.ZipFile):
    return sorted(n for n in zip_file.namelist() if n.endswith(".dcm"))


class TestImagingFilesExport:
    def test_files_are_stored_uncompressed_by_study_and_series(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _stored_study(
            db_session,
            user_with_patient["patient"].id,
            series_specs=((2, 1), (1, 2)),
            title="Chest scan",
        )

        zip_file = _zip(_export(client, authenticated_headers))

        assert _dicom_names(zip_file) == [
            "imaging/2026-05-01_Chest_scan/1_CT/00001.dcm",
            "imaging/2026-05-01_Chest_scan/1_CT/00002.dcm",
            "imaging/2026-05-01_Chest_scan/2_CT/00001.dcm",
        ]
        for name in _dicom_names(zip_file):
            assert zip_file.getinfo(name).compress_type == zipfile.ZIP_STORED
            assert zip_file.read(name) == DICOM_BYTES
        assert any(n.endswith(".json") for n in zip_file.namelist())
        index = zip_file.read(INDEX_NAME).decode("utf-8-sig")
        assert "imaging/2026-05-01_Chest_scan/1_CT/00001.dcm" in index
        assert "Chest scan" in index

    def test_same_named_studies_get_separate_folders(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        _stored_study(db_session, patient_id, "1.1", series_specs=((1, 1),))
        _stored_study(db_session, patient_id, "1.2", series_specs=((1, 1),))

        folders = {
            name.split("/")[1]
            for name in _dicom_names(_zip(_export(client, authenticated_headers)))
        }

        assert folders == {"2026-05-01_CT_CHEST", "2026-05-01_CT_CHEST_2"}

    def test_without_the_option_the_export_is_not_a_zip(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _stored_study(db_session, user_with_patient["patient"].id)

        response = _export(client, authenticated_headers, include_imaging_files="false")

        assert response.status_code == 200
        assert response.headers["content-type"] == "application/json"

    def test_scope_without_imaging_ignores_the_option(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _stored_study(db_session, user_with_patient["patient"].id)

        response = _export(client, authenticated_headers, scope="medications")

        assert response.status_code == 200
        assert response.headers["content-type"] == "application/json"

    def test_all_scope_includes_the_files(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _stored_study(db_session, user_with_patient["patient"].id)

        zip_file = _zip(_export(client, authenticated_headers, scope="all"))

        assert len(_dicom_names(zip_file)) == 2

    def test_date_range_filters_by_study_date(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        _stored_study(db_session, patient_id, "1.1", title="Old")
        _stored_study(db_session, patient_id, "1.2", title="Undated", study_date=None)
        _stored_study(
            db_session, patient_id, "1.3", title="New", study_date=date(2026, 9, 1)
        )

        zip_file = _zip(_export(client, authenticated_headers, start_date="2026-08-01"))

        assert {n.split("/")[1] for n in _dicom_names(zip_file)} == {"2026-09-01_New"}

    def test_other_patients_files_are_left_out(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        other = create_test_user_with_patient(db_session)
        _stored_study(db_session, other["patient"].id, "9.9")

        response = _export(client, authenticated_headers)

        assert response.headers["content-type"] == "application/json"

    def test_missing_file_is_listed_as_left_out(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        study = _stored_study(db_session, user_with_patient["patient"].id)
        study.series[0].instances[0].file_path = str(
            settings.UPLOAD_DIR / "imaging" / "gone.dcm"
        )
        db_session.commit()

        zip_file = _zip(_export(client, authenticated_headers))

        assert len(_dicom_names(zip_file)) == 1
        assert "00001.dcm" in zip_file.read(LEFT_OUT_MANIFEST_NAME).decode()

    def test_over_the_size_limit_is_refused(
        self,
        client: TestClient,
        db_session,
        user_with_patient,
        authenticated_headers,
        monkeypatch,
    ):
        _stored_study(db_session, user_with_patient["patient"].id)
        monkeypatch.setattr(settings, "IMAGING_EXPORT_MAX_SIZE", len(DICOM_BYTES))

        response = _export(client, authenticated_headers)

        assert response.status_code == 413
        assert "export limit" in response.json()["message"]

    def test_staging_directory_is_removed_after_the_download(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _stored_study(db_session, user_with_patient["patient"].id)

        _zip(_export(client, authenticated_headers))

        assert not any(import_staging_root().iterdir())

    def test_staging_directory_is_removed_when_the_range_is_refused(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _stored_study(db_session, user_with_patient["patient"].id)

        response = _export(
            client, {**authenticated_headers, "Range": "bytes=99999999999-"}
        )

        assert response.status_code == 416
        assert not any(import_staging_root().iterdir())

    def test_database_connection_is_released_before_the_zip_is_written(
        self,
        client: TestClient,
        db_session,
        user_with_patient,
        authenticated_headers,
        monkeypatch,
    ):
        _stored_study(db_session, user_with_patient["patient"].id)
        write_zip = export_endpoints._write_attachments_to_zip
        in_transaction = []

        async def recording_write(*args, **kwargs):
            in_transaction.append(db_session.in_transaction())
            return await write_zip(*args, **kwargs)

        monkeypatch.setattr(
            export_endpoints, "_write_attachments_to_zip", recording_write
        )

        _zip(_export(client, authenticated_headers))
        _zip(
            client.post(
                BULK_URL,
                json={"scopes": ["imaging_studies"], "include_imaging_files": True},
                headers=authenticated_headers,
            )
        )

        assert in_transaction == [False, False]

    def test_summary_reports_file_count_size_and_limit(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _stored_study(db_session, user_with_patient["patient"].id)

        response = client.get("/api/v1/export/summary", headers=authenticated_headers)

        assert response.json()["data"]["imaging_files"] == {
            "studies": 1,
            "total_bytes": 2 * len(DICOM_BYTES),
            "max_bytes": settings.IMAGING_EXPORT_MAX_SIZE,
        }


class TestBulkImagingFilesExport:
    def test_bulk_includes_files_only_when_asked(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _stored_study(db_session, user_with_patient["patient"].id)
        body = {"scopes": ["imaging_studies", "medications"], "format": "json"}

        without = _zip(client.post(BULK_URL, json=body, headers=authenticated_headers))
        with_files = _zip(
            client.post(
                BULK_URL,
                json={**body, "include_imaging_files": True},
                headers=authenticated_headers,
            )
        )

        assert _dicom_names(without) == []
        assert len(_dicom_names(with_files)) == 2

    def test_bulk_without_imaging_scope_ignores_the_option(
        self, client: TestClient, db_session, user_with_patient, authenticated_headers
    ):
        _stored_study(db_session, user_with_patient["patient"].id)

        zip_file = _zip(
            client.post(
                BULK_URL,
                json={"scopes": ["medications"], "include_imaging_files": True},
                headers=authenticated_headers,
            )
        )

        assert _dicom_names(zip_file) == []

    def test_bulk_over_the_size_limit_is_refused(
        self,
        client: TestClient,
        db_session,
        user_with_patient,
        authenticated_headers,
        monkeypatch,
    ):
        _stored_study(db_session, user_with_patient["patient"].id)
        monkeypatch.setattr(settings, "IMAGING_EXPORT_MAX_SIZE", len(DICOM_BYTES))

        response = client.post(
            BULK_URL,
            json={"scopes": ["all"], "include_imaging_files": True},
            headers=authenticated_headers,
        )

        assert response.status_code == 413
