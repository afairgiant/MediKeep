"""Importing a stored attachment as an imaging study."""

from datetime import date, datetime

import pytest
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints import imaging_study as imaging_endpoints
from app.core.config import settings
from app.core.utils.rate_limit import SlidingWindowRateLimiter
from app.crud import imaging_study as imaging_study_crud
from app.models.associations import (
    EncounterImagingStudy,
    ImagingStudyCondition,
    ImagingStudyProcedure,
)
from app.models.clinical import Condition, Encounter
from app.models.imaging import ImagingStudy
from app.models.labs import LabResult
from app.models.models import EntityFile
from app.models.procedures import Procedure
from app.services import imaging_import_jobs
from app.services.generic_entity_file_service import GenericEntityFileService
from app.services.imaging_storage import import_staging_root
from tests.utils.dicom import dicom_bytes, zip_bytes
from tests.utils.user import (
    create_random_user,
    create_user_token_headers,
    share_patient,
)

URL = "/api/v1/imaging-studies/from-attachment"

pytestmark = pytest.mark.usefixtures("isolated_uploads")


class _InlineExecutor:
    def submit(self, fn, *args):
        fn(*args)


@pytest.fixture(autouse=True)
def inline_jobs(db_session, monkeypatch):
    registry = imaging_import_jobs.ImportJobRegistry(
        session_factory=sessionmaker(bind=db_session.get_bind()),
        executor=_InlineExecutor(),
    )
    monkeypatch.setattr(imaging_endpoints, "import_jobs", registry)
    monkeypatch.setattr(
        imaging_endpoints,
        "_import_limiter",
        SlidingWindowRateLimiter(max_requests=10, window_seconds=3600),
    )
    return registry


@pytest.fixture
def patient(user_with_patient):
    return user_with_patient["patient"]


def _record(db, kind, patient_id):
    build = {
        "procedure": lambda: Procedure(
            patient_id=patient_id, procedure_name="CT", date=date(2026, 1, 15)
        ),
        "visit": lambda: Encounter(
            patient_id=patient_id, reason="Visit", date=date(2026, 1, 15)
        ),
        "condition": lambda: Condition(
            patient_id=patient_id, diagnosis="Nodule", status="active"
        ),
        "lab-result": lambda: LabResult(
            patient_id=patient_id, test_name="Panel", status="completed"
        ),
    }[kind]
    record = build()
    db.add(record)
    db.commit()
    return record


def _attachment(db, record, entity_type, data=None, file_name="scan.dcm", **fields):
    """A stored attachment; a local one gets data written under the uploads directory."""
    if data is not None:
        stored = settings.UPLOAD_DIR / "files" / f"{record.id}_{file_name}"
        stored.parent.mkdir(parents=True, exist_ok=True)
        stored.write_bytes(data)
        fields.setdefault("file_path", str(stored))
    entity_file = EntityFile(
        entity_type=entity_type,
        entity_id=record.id,
        file_name=file_name,
        file_type="application/octet-stream",
        uploaded_at=datetime.now(),
        **{"storage_backend": "local", **fields},
    )
    db.add(entity_file)
    db.commit()
    return entity_file


def _convert(client, headers, file_id):
    return client.post(f"{URL}/{file_id}", headers=headers)


def _no_staging_left() -> bool:
    root = import_staging_root()
    return not root.exists() or not any(root.iterdir())


class TestConvert:
    def test_local_attachment_becomes_a_study_and_is_kept(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        data = zip_bytes({"1": dicom_bytes(), "2": dicom_bytes(instance_number=2)})
        attachment = _attachment(
            db_session, record, "procedure", data, file_name="cd.zip"
        )

        response = _convert(client, authenticated_headers, attachment.id)

        assert response.status_code == 202
        job = response.json()
        assert job["status"] == "completed"
        assert job["patient_id"] == patient.id
        assert job["summary"]["instances_added"] == 2
        db_session.expire_all()
        kept = db_session.get(EntityFile, attachment.id)
        assert kept is not None
        assert open(kept.file_path, "rb").read() == data
        assert _no_staging_left()

    @pytest.mark.parametrize(
        "kind, entity_type, link_model, column",
        [
            ("procedure", "procedure", ImagingStudyProcedure, "procedure_id"),
            ("visit", "visit", EncounterImagingStudy, "encounter_id"),
            ("visit", "encounter", EncounterImagingStudy, "encounter_id"),
            ("condition", "condition", ImagingStudyCondition, "condition_id"),
        ],
    )
    def test_study_is_linked_to_the_attachments_record(
        self,
        client,
        db_session,
        patient,
        authenticated_headers,
        kind,
        entity_type,
        link_model,
        column,
    ):
        record = _record(db_session, kind, patient.id)
        attachment = _attachment(db_session, record, entity_type, dicom_bytes())

        job = _convert(client, authenticated_headers, attachment.id).json()

        study_id = job["summary"]["studies"][0]["study_id"]
        links = db_session.query(link_model).all()
        assert [(link.imaging_study_id, getattr(link, column)) for link in links] == [
            (study_id, record.id)
        ]

    def test_converting_twice_links_once(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())

        _convert(client, authenticated_headers, attachment.id)
        second = _convert(client, authenticated_headers, attachment.id).json()

        assert second["status"] == "completed"
        assert second["summary"]["duplicates_skipped"] == 1
        assert db_session.query(ImagingStudyProcedure).count() == 1

    def test_other_record_types_are_converted_without_a_link(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "lab-result", patient.id)
        attachment = _attachment(db_session, record, "lab-result", dicom_bytes())

        job = _convert(client, authenticated_headers, attachment.id).json()

        assert job["status"] == "completed"
        assert db_session.query(ImagingStudy).count() == 1

    def test_failed_link_still_completes_the_import(
        self, client, db_session, patient, authenticated_headers, monkeypatch
    ):
        def _boom(*args, **kwargs):
            raise RuntimeError("link failed")

        monkeypatch.setattr(
            imaging_study_crud.imaging_study_procedure,
            "create_bulk_for_entity",
            _boom,
        )
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())

        job = _convert(client, authenticated_headers, attachment.id).json()

        assert job["status"] == "completed"
        assert db_session.query(ImagingStudy).count() == 1

    def test_no_link_once_the_record_belongs_to_another_patient(
        self, db_session, patient
    ):
        record = _record(db_session, "procedure", patient.id)
        link = imaging_endpoints._attachment_linker(
            "procedure", record.id, patient.id + 1
        )

        with pytest.raises(LookupError):
            link(db_session, [1])

        assert db_session.query(ImagingStudyProcedure).count() == 0

    def test_remote_attachment_is_downloaded(
        self,
        client,
        db_session,
        patient,
        user_with_patient,
        authenticated_headers,
        monkeypatch,
    ):
        async def _download(self, db, file_record, current_user_id=None):
            return dicom_bytes(), file_record.file_name, "application/dicom"

        monkeypatch.setattr(
            GenericEntityFileService, "_get_papra_download_info", _download
        )
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(
            db_session,
            record,
            "procedure",
            storage_backend="papra",
            papra_document_id="doc-1",
            file_path="papra://document/doc-1",
            uploaded_by_user_id=user_with_patient["user"].id,
        )

        job = _convert(client, authenticated_headers, attachment.id).json()

        assert job["status"] == "completed"
        assert job["summary"]["instances_added"] == 1

    def test_remote_attachment_another_user_stored_is_409(
        self, client, db_session, patient, user_with_patient
    ):
        _, headers = share_patient(
            db_session, user_with_patient["user"], patient.id, "edit"
        )
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(
            db_session,
            record,
            "procedure",
            storage_backend="papra",
            papra_document_id="doc-1",
            file_path="papra://document/doc-1",
            uploaded_by_user_id=user_with_patient["user"].id,
        )

        response = _convert(client, headers, attachment.id)

        assert response.status_code == 409
        assert _no_staging_left()

    @pytest.mark.parametrize(
        "file_name, data",
        [("notes.pdf", b"%PDF"), ("scan.dcm", b"not dicom at all"), ("a.dcm", b"")],
    )
    def test_unusable_attachments_are_400(
        self, client, db_session, patient, authenticated_headers, file_name, data
    ):
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", data, file_name)

        response = _convert(client, authenticated_headers, attachment.id)

        assert response.status_code == 400
        assert db_session.query(ImagingStudy).count() == 0
        assert _no_staging_left()

    def test_attachment_over_the_limit_is_413(
        self, client, db_session, patient, authenticated_headers, monkeypatch
    ):
        monkeypatch.setattr(settings, "IMAGING_MAX_UPLOAD_SIZE", 100)
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())

        response = _convert(client, authenticated_headers, attachment.id)

        assert response.status_code == 413
        assert _no_staging_left()

    def test_missing_file_on_disk_is_404(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(
            db_session,
            record,
            "procedure",
            file_path=str(settings.UPLOAD_DIR / "files" / "gone.dcm"),
        )

        response = _convert(client, authenticated_headers, attachment.id)

        assert response.status_code == 404
        assert _no_staging_left()


class TestConvertAccess:
    def test_unknown_attachment_is_404(self, client, authenticated_headers):
        assert _convert(client, authenticated_headers, 999999).status_code == 404

    def test_view_only_share_cannot_convert(
        self, client, db_session, patient, user_with_patient
    ):
        _, headers = share_patient(
            db_session, user_with_patient["user"], patient.id, "view"
        )
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())

        response = _convert(client, headers, attachment.id)

        assert response.status_code == 403
        assert db_session.query(ImagingStudy).count() == 0

    def test_edit_share_converts_into_the_records_patient(
        self, client, db_session, patient, user_with_patient
    ):
        _, headers = share_patient(
            db_session, user_with_patient["user"], patient.id, "edit"
        )
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())

        response = _convert(client, headers, attachment.id)

        assert response.status_code == 202
        assert response.json()["patient_id"] == patient.id

    def test_unrelated_user_is_refused(self, client, db_session, patient):
        stranger = create_random_user(db_session)
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())

        response = _convert(
            client,
            create_user_token_headers(stranger["user"].username),
            attachment.id,
        )

        assert response.status_code == 403
        assert db_session.query(ImagingStudy).count() == 0

    def test_refused_conversion_does_not_use_up_the_limit(
        self, client, db_session, patient, authenticated_headers, monkeypatch
    ):
        monkeypatch.setattr(
            imaging_endpoints,
            "_import_limiter",
            SlidingWindowRateLimiter(max_requests=1, window_seconds=3600),
        )
        record = _record(db_session, "procedure", patient.id)
        bad = _attachment(db_session, record, "procedure", b"nope", "bad.dcm")
        good = _attachment(db_session, record, "procedure", dicom_bytes())

        assert _convert(client, authenticated_headers, bad.id).status_code == 400
        assert _convert(client, authenticated_headers, good.id).status_code == 202
        assert _convert(client, authenticated_headers, good.id).status_code == 429
