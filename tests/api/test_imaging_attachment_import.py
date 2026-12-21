"""Importing a stored attachment as an imaging study."""

from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints import imaging_study as imaging_endpoints
from app.core.config import settings
from app.core.utils.rate_limit import SlidingWindowRateLimiter
from app.crud import imaging_study as imaging_study_crud
from app.models.associations import (
    EncounterImagingStudy,
    ImagingStudyCondition,
    ImagingStudyLabResult,
    ImagingStudyProcedure,
)
from app.models.clinical import Condition, Encounter, Medication
from app.models.imaging import ImagingStudy
from app.models.labs import LabResult
from app.models.models import EntityFile
from app.models.procedures import Procedure
from app.services import imaging_import_jobs, imaging_import_runs
from app.services.generic_entity_file_service import GenericEntityFileService
from app.services.imaging_import_service import ARCHIVE_PROBE_LIMIT
from app.services.imaging_storage import import_staging_root
from tests.utils.dicom import dicom_bytes, zip_bytes
from tests.utils.user import (
    create_family_member,
    create_random_user,
    create_test_user_with_patient,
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
    monkeypatch.setattr(
        imaging_endpoints, "import_runs", imaging_import_runs.ImportRunRegistry()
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
        "medication": lambda: Medication(
            patient_id=patient_id, medication_name="Contrast"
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


def _convert(client, headers, file_id, run_id=None):
    params = {"run_id": run_id} if run_id else None
    return client.post(f"{URL}/{file_id}", headers=headers, params=params)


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
            ("lab-result", "lab-result", ImagingStudyLabResult, "lab_result_id"),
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
        record = _record(db_session, "medication", patient.id)
        attachment = _attachment(db_session, record, "medication", dicom_bytes())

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
        link = imaging_endpoints._record_linker("procedure", record.id, patient.id + 1)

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


class TestSourceMark:
    def test_converted_study_records_its_attachment(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())

        _convert(client, authenticated_headers, attachment.id)

        study = db_session.query(ImagingStudy).one()
        db_session.refresh(study)
        assert study.source_file_id == attachment.id

    def test_a_study_keeps_the_attachment_it_first_came_from(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "lab-result", patient.id)
        first = _attachment(db_session, record, "lab-result", dicom_bytes())
        second = _attachment(
            db_session,
            record,
            "lab-result",
            dicom_bytes(instance_number=2),
            file_name="more.dcm",
        )

        _convert(client, authenticated_headers, first.id)
        _convert(client, authenticated_headers, second.id)

        study = db_session.query(ImagingStudy).one()
        db_session.refresh(study)
        assert study.source_file_id == first.id

    def test_deleting_the_attachment_clears_the_mark(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())
        _convert(client, authenticated_headers, attachment.id)

        db_session.delete(attachment)
        db_session.commit()

        study = db_session.query(ImagingStudy).one()
        db_session.refresh(study)
        assert study.source_file_id is None

    def test_a_deleted_attachment_still_links_the_study_to_its_record(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())
        _convert(client, authenticated_headers, attachment.id)
        study = db_session.query(ImagingStudy).one()
        db_session.query(ImagingStudyProcedure).delete()
        study.source_file_id = None
        db_session.commit()
        gone = SimpleNamespace(
            id=attachment.id + 1000, entity_type="procedure", entity_id=record.id
        )

        job = SimpleNamespace(
            id="job",
            user_id=1,
            patient_id=patient.id,
            summary=SimpleNamespace(studies=[SimpleNamespace(study_id=study.id)]),
        )

        for step in imaging_endpoints._attachment_links(gone, patient.id):
            imaging_import_jobs.ImportJobRegistry._link(db_session, job, step)

        db_session.refresh(study)
        assert study.source_file_id is None
        assert db_session.query(ImagingStudyProcedure).count() == 1

    def test_moving_the_study_clears_the_mark(
        self, client, db_session, user_with_patient, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())
        _convert(client, authenticated_headers, attachment.id)
        study = db_session.query(ImagingStudy).one()
        sibling = create_family_member(db_session, user_with_patient["user"])

        response = client.post(
            f"/api/v1/imaging-studies/{study.id}/move",
            json={"target_patient_id": sibling.id},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        db_session.refresh(study)
        assert study.source_file_id is None


CANDIDATES_URL = "/api/v1/imaging-studies/attachment-candidates"


def _first_entry_unreadable(data: bytes) -> bytes:
    """The archive with its first entry in a compression method zipfile cannot read."""
    patched = bytearray(data)
    unknown_method = (99).to_bytes(2, "little")
    patched[8:10] = unknown_method
    central = patched.index(b"PK")
    patched[central + 10 : central + 12] = unknown_method
    return bytes(patched)


def _candidates(client, headers, patient_id=None):
    params = {"patient_id": patient_id} if patient_id else None
    return client.get(CANDIDATES_URL, headers=headers, params=params)


class TestCandidates:
    def test_lists_dicom_files_and_imaging_archives_with_their_records(
        self, client, db_session, patient, authenticated_headers
    ):
        procedure = _record(db_session, "procedure", patient.id)
        visit = _record(db_session, "visit", patient.id)
        dcm = _attachment(db_session, procedure, "procedure", dicom_bytes())
        archive = _attachment(
            db_session,
            visit,
            "visit",
            zip_bytes({"IMAGES/IM0001": dicom_bytes()}),
            file_name="cd.ZIP",
        )

        response = _candidates(client, authenticated_headers)

        assert response.status_code == 200
        by_id = {item["file_id"]: item for item in response.json()}
        assert set(by_id) == {dcm.id, archive.id}
        assert by_id[dcm.id]["entity_type"] == "procedure"
        assert by_id[dcm.id]["record_type"] == "procedures"
        assert by_id[archive.id]["record_type"] == "encounters"
        assert by_id[dcm.id]["record_id"] == procedure.id
        assert by_id[dcm.id]["record_name"] == "CT"
        assert by_id[dcm.id]["record_date"] == "2026-01-15"
        assert by_id[archive.id]["record_name"] == "Visit"
        assert not by_id[dcm.id]["imported"]

    def test_leaves_out_other_files_and_archives_without_dicom(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        _attachment(db_session, record, "procedure", b"%PDF", file_name="a.pdf")
        _attachment(
            db_session,
            record,
            "procedure",
            zip_bytes({"letter.pdf": b"%PDF-1.4"}),
            file_name="letters.zip",
        )
        _attachment(db_session, record, "procedure", b"not a zip", file_name="b.zip")

        assert _candidates(client, authenticated_headers).json() == []

    def test_finds_an_archive_by_its_dicom_names_or_index(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        named = _attachment(
            db_session,
            record,
            "procedure",
            zip_bytes({"a/b.dcm": b"x"}),
            file_name="named.zip",
        )
        indexed = _attachment(
            db_session,
            record,
            "procedure",
            zip_bytes({"DICOMDIR": b"x"}),
            file_name="indexed.zip",
        )

        ids = {
            item["file_id"]
            for item in _candidates(client, authenticated_headers).json()
        }

        assert ids == {named.id, indexed.id}

    def test_an_unreadable_entry_does_not_hide_the_rest(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        archive = _attachment(
            db_session,
            record,
            "procedure",
            _first_entry_unreadable(
                zip_bytes({"viewer.exe": b"MZ", "IMAGES/IM0001": dicom_bytes()})
            ),
            file_name="cd.zip",
        )

        ids = [
            item["file_id"]
            for item in _candidates(client, authenticated_headers).json()
        ]

        assert ids == [archive.id]

    def test_keeps_an_archive_with_files_past_the_probe_limit(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        files = {f"viewer/{n:02}.bin": b"x" for n in range(ARCHIVE_PROBE_LIMIT + 1)}
        archive = _attachment(
            db_session, record, "procedure", zip_bytes(files), file_name="cd.zip"
        )

        ids = [
            item["file_id"]
            for item in _candidates(client, authenticated_headers).json()
        ]

        assert ids == [archive.id]

    def test_lists_remote_archives_by_name(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        remote = _attachment(
            db_session,
            record,
            "procedure",
            file_name="cd.zip",
            storage_backend="paperless",
            file_path="paperless://1",
            paperless_document_id="1",
        )

        ids = [
            item["file_id"]
            for item in _candidates(client, authenticated_headers).json()
        ]

        assert ids == [remote.id]

    def test_marks_attachments_already_imported(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())
        _convert(client, authenticated_headers, attachment.id)

        [item] = _candidates(client, authenticated_headers).json()

        assert item["imported"] is True

    def test_only_the_patients_own_attachments(
        self, client, db_session, patient, authenticated_headers
    ):
        other = create_test_user_with_patient(db_session)
        other_record = _record(db_session, "procedure", other["patient"].id)
        _attachment(db_session, other_record, "procedure", dicom_bytes())

        assert _candidates(client, authenticated_headers).json() == []

    def test_view_only_share_is_refused(
        self, client, db_session, patient, user_with_patient
    ):
        _, headers = share_patient(
            db_session, user_with_patient["user"], patient.id, "view"
        )

        assert _candidates(client, headers, patient.id).status_code == 403

    def test_edit_share_lists_the_shared_patients_attachments(
        self, client, db_session, patient, user_with_patient
    ):
        _, headers = share_patient(
            db_session, user_with_patient["user"], patient.id, "edit"
        )
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())

        response = _candidates(client, headers, patient.id)

        assert [item["file_id"] for item in response.json()] == [attachment.id]


RUNS_URL = "/api/v1/imaging-studies/attachment-runs"


def _start_run(client, headers, file_ids):
    return client.post(RUNS_URL, headers=headers, json={"file_ids": file_ids})


class TestRuns:
    @pytest.fixture(autouse=True)
    def one_import_allowed(self, monkeypatch):
        monkeypatch.setattr(
            imaging_endpoints,
            "_import_limiter",
            SlidingWindowRateLimiter(max_requests=1, window_seconds=3600),
        )

    def test_a_run_counts_once_against_the_limit(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "lab-result", patient.id)
        files = [
            _attachment(
                db_session,
                record,
                "lab-result",
                dicom_bytes(instance_number=number),
                file_name=f"{number}.dcm",
            )
            for number in (1, 2, 3)
        ]
        run = _start_run(client, authenticated_headers, [f.id for f in files])
        assert run.status_code == 201
        run_id = run.json()["run_id"]

        codes = [
            _convert(client, authenticated_headers, f.id, run_id).status_code
            for f in files
        ]

        assert codes == [202, 202, 202]
        assert (
            _start_run(client, authenticated_headers, [files[0].id]).status_code == 429
        )

    def test_each_file_imports_once_under_a_run(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())
        run_id = _start_run(client, authenticated_headers, [attachment.id]).json()[
            "run_id"
        ]

        assert (
            _convert(client, authenticated_headers, attachment.id, run_id).status_code
            == 202
        )
        assert (
            _convert(client, authenticated_headers, attachment.id, run_id).status_code
            == 429
        )

    def test_a_file_outside_the_run_counts_as_usual(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        listed = _attachment(db_session, record, "procedure", dicom_bytes())
        other = _attachment(
            db_session, record, "procedure", dicom_bytes(), file_name="other.dcm"
        )
        run_id = _start_run(client, authenticated_headers, [listed.id]).json()["run_id"]

        assert (
            _convert(client, authenticated_headers, other.id, run_id).status_code == 429
        )

    def test_another_users_run_does_not_apply(
        self, client, db_session, patient, user_with_patient, authenticated_headers
    ):
        _, headers = share_patient(
            db_session, user_with_patient["user"], patient.id, "edit"
        )
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", dicom_bytes())
        run_id = _start_run(client, authenticated_headers, [attachment.id]).json()[
            "run_id"
        ]
        # The sharer's own single allowance is spent, so only the run could let it in
        assert _convert(client, headers, attachment.id).status_code == 202

        assert _convert(client, headers, attachment.id, run_id).status_code == 429

    def test_a_refused_file_stays_in_the_run(
        self, client, db_session, patient, authenticated_headers
    ):
        record = _record(db_session, "procedure", patient.id)
        attachment = _attachment(db_session, record, "procedure", b"nope", "bad.dcm")
        run_id = _start_run(client, authenticated_headers, [attachment.id]).json()[
            "run_id"
        ]

        assert (
            _convert(client, authenticated_headers, attachment.id, run_id).status_code
            == 400
        )

        assert imaging_endpoints.import_runs.claim(
            run_id, patient.user_id, attachment.id
        )

    @pytest.mark.parametrize("file_ids", [[], [0], [1, 1], list(range(1, 52))])
    def test_bad_file_lists_are_422(self, client, authenticated_headers, file_ids):
        assert _start_run(client, authenticated_headers, file_ids).status_code == 422
