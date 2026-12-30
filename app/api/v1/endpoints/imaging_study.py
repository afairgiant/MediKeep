"""API endpoints for Imaging Studies."""

import shutil
import threading
import time
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import aiofiles
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api import deps
from app.api.activity_logging import log_update
from app.api.v1.endpoints.entity_file import get_entity_by_type_and_id
from app.api.v1.endpoints.encounter_links import register_record_encounter_routes
from app.api.v1.endpoints.imaging_study_links import (
    register_imaging_study_link_routes,
)
from app.api.v1.endpoints.utils import (
    handle_delete_with_logging,
    handle_not_found,
    handle_update_with_logging,
    verify_patient_ownership,
)
from app.core.config import settings
from app.core.database.advisory_lock import UPLOADS_RESTORE_LOCK_KEY, try_advisory_lock
from app.core.http.error_handling import (
    BusinessLogicException,
    ConflictException,
    handle_database_errors,
)
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.core.logging.helpers import log_data_access, log_endpoint_access
from app.core.utils.rate_limit import SlidingWindowRateLimiter
from app.core.utils.stored_files import resolve_stored_file
from app.crud.encounter import encounter_imaging_study
from app.crud.imaging_study import (
    imaging_study,
    imaging_study_condition,
    imaging_study_lab_result,
    imaging_study_procedure,
)
from app.models.activity_log import EntityType
from app.models.imaging import ImagingStudy
from app.models.models import EntityFile, User
from app.schemas.imaging_study import (
    ImagingAttachmentCandidate,
    ImagingAttachmentRunCreate,
    ImagingAttachmentRunResponse,
    ImagingImportJobResponse,
    ImagingImportSummary,
    ImagingInstanceTagsResponse,
    ImagingSeriesResponse,
    ImagingStudyMove,
    ImagingStudyResponse,
    ImagingStudyUpdate,
)
from app.services.attachment_cleanup import cleanup_attachments, find_record_attachments
from app.services.generic_entity_file_service import GenericEntityFileService
from app.services.imaging_attachment_scan import find_attachment_candidates
from app.services.imaging_import_jobs import ImportJob, StudyLinker, import_jobs
from app.services.imaging_import_runs import import_runs
from app.services.imaging_import_service import (
    IMAGING_WRITE_LOCK,
    IMPORT_FILE_EXTENSIONS,
    ImagingImportError,
    StudyConflictError,
    move_study,
    validate_upload,
)
from app.services.imaging_storage import create_import_staging_dir
from app.services.imaging_tags import read_dicom_tags

router = APIRouter()

logger = get_logger(__name__, "app")

DICOM_MEDIA_TYPE = "application/dicom"
# Network chunks are small; batching them keeps thread hops per upload low
_UPLOAD_WRITE_SIZE = 4 * 1024 * 1024
_import_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=3600)

# The viewer fetches every image of a study, so image reads are logged once per window
FILE_ACCESS_LOG_WINDOW_SECONDS = 15 * 60
_FILE_ACCESS_LOG_MAX_ENTRIES = 10_000
_file_access_logged_at: Dict[Tuple[int, int, str], float] = {}
_file_access_log_lock = threading.Lock()


def _should_log_file_access(user_id: int, study_id: int, model: str) -> bool:
    """True for the first read of a study's images, as model, by a user within the window.

    Per process: with several workers each logs its own first read.
    """
    now = time.monotonic()
    key = (user_id, study_id, model)
    # Sync endpoints run on threadpool threads; pruning must not race inserts
    with _file_access_log_lock:
        last = _file_access_logged_at.get(key)
        if last is not None and now - last < FILE_ACCESS_LOG_WINDOW_SECONDS:
            return False
        if len(_file_access_logged_at) >= _FILE_ACCESS_LOG_MAX_ENTRIES:
            cutoff = now - FILE_ACCESS_LOG_WINDOW_SECONDS
            for stale in [k for k, t in _file_access_logged_at.items() if t < cutoff]:
                del _file_access_logged_at[stale]
            if len(_file_access_logged_at) >= _FILE_ACCESS_LOG_MAX_ENTRIES:
                _file_access_logged_at.clear()
        _file_access_logged_at[key] = now
        return True


def _get_accessible_study(
    db: Session,
    study_id: int,
    current_user_patient_id: int,
    current_user: User,
    request: Request,
    permission: str = "view",
):
    study = imaging_study.get(db, id=study_id)
    handle_not_found(study, "ImagingStudy", request)
    verify_patient_ownership(
        study,
        current_user_patient_id,
        "imaging study",
        db=db,
        current_user=current_user,
        permission=permission,
    )
    return study


def _job_response(job: ImportJob) -> ImagingImportJobResponse:
    return ImagingImportJobResponse(
        job_id=job.id,
        status=job.status,
        patient_id=job.patient_id,
        total_files=job.total_files,
        processed_files=job.processed_files,
        summary=(
            ImagingImportSummary.model_validate(job.summary) if job.summary else None
        ),
        error=job.error,
    )


@contextmanager
def _imaging_write_lock_or_409(request: Request) -> Iterator[None]:
    """Hold IMAGING_WRITE_LOCK for the block; 409 if an import holds it."""
    if not IMAGING_WRITE_LOCK.acquire(blocking=False):
        raise ConflictException(
            message="An imaging import is running. Try again when it finishes.",
            request=request,
        )
    try:
        yield
    finally:
        IMAGING_WRITE_LOCK.release()


@contextmanager
def _no_restore_or_409(db: Session, request: Request) -> Iterator[None]:
    """Hold the uploads lock shared for the block; 409 while a restore holds it."""
    with try_advisory_lock(
        db.get_bind(),
        UPLOADS_RESTORE_LOCK_KEY,
        shared=True,
        release_failed_event="imaging_uploads_lock_release_failed",
    ) as acquired:
        if not acquired:
            raise ConflictException(
                message="A backup restore is running. Try again when it finishes.",
                request=request,
            )
        yield


def _upload_too_large() -> HTTPException:
    limit_mb = settings.IMAGING_MAX_UPLOAD_SIZE // (1024 * 1024)
    return HTTPException(
        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
        detail=f"The upload exceeds the {limit_mb} MB imaging upload limit",
    )


async def _receive_upload(request: Request, target: Path, max_bytes: int) -> int:
    """Stream the request body to target; raises 413 as soon as it passes max_bytes."""
    received = 0
    buffer = bytearray()
    async with aiofiles.open(target, "wb") as out:
        async for chunk in request.stream():
            received += len(chunk)
            if received > max_bytes:
                raise _upload_too_large()
            buffer += chunk
            if len(buffer) >= _UPLOAD_WRITE_SIZE:
                await out.write(bytes(buffer))
                buffer.clear()
        if buffer:
            await out.write(bytes(buffer))
    return received


@router.post(
    "/import",
    response_model=ImagingImportJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def import_imaging_files(
    *,
    request: Request,
    filename: str = Query(..., min_length=1, max_length=255),
    patient_id: Optional[int] = Query(None, gt=0),
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Start importing a .dcm file or a ZIP sent as the raw request body.

    Returns the queued job; poll GET /import/{job_id} for progress and the summary.
    """
    with _import_permit(current_user.id):
        return await _queue_import(request, filename, patient_id, db, current_user)


@contextmanager
def _import_permit(
    user_id: int, run_id: Optional[str] = None, file_id: Optional[int] = None
) -> Iterator[None]:
    """Counts one import against the user's run when it covers file_id, else their limit.

    Raises the 429 once the limit is reached. The count is given back if the body
    raises, so only queued imports count and a rejected one can be retried.
    """
    if (
        run_id is not None
        and file_id is not None
        and import_runs.claim(run_id, user_id, file_id)
    ):
        give_back = partial(import_runs.release, run_id, user_id, file_id)
    elif _import_limiter.is_allowed(user_id):
        give_back = partial(_import_limiter.release, user_id)
    else:
        raise _import_limiter.too_many_requests(
            user_id, "Too many imaging imports.", "imaging_import_rate_limited"
        )
    try:
        yield
    except BaseException:
        give_back()
        raise


async def _queue_import(
    request: Request,
    filename: str,
    patient_id: Optional[int],
    db: Session,
    current_user: User,
) -> ImagingImportJobResponse:
    if Path(filename).suffix.lower() not in IMPORT_FILE_EXTENSIONS:
        raise BusinessLogicException(
            message="Upload a .dcm file or a .zip archive", request=request
        )
    max_bytes = settings.IMAGING_MAX_UPLOAD_SIZE
    try:
        declared = int(request.headers.get("content-length", "0"))
    except ValueError:
        declared = 0
    if declared > max_bytes:
        raise _upload_too_large()

    target_patient_id = await run_in_threadpool(
        _resolve_import_patient, db, current_user, patient_id
    )
    user_id = current_user.id
    # Ending the transaction frees the pooled connection for the length of the upload
    await run_in_threadpool(db.commit)

    work_dir = await run_in_threadpool(create_import_staging_dir)
    try:
        upload_path = work_dir / "upload"
        size = await _receive_upload(request, upload_path, max_bytes)
        if size == 0:
            raise BusinessLogicException(message="The upload is empty", request=request)
        try:
            await run_in_threadpool(validate_upload, upload_path)
        except ImagingImportError as exc:
            raise BusinessLogicException(message=str(exc), request=request) from exc
        job = import_jobs.submit(
            user_id=user_id,
            patient_id=target_patient_id,
            upload_path=upload_path,
            original_name=filename,
            work_dir=work_dir,
        )
    except BaseException:
        await run_in_threadpool(shutil.rmtree, work_dir, ignore_errors=True)
        raise

    log_endpoint_access(
        logger,
        request,
        user_id,
        "imaging_import_queued",
        patient_id=target_patient_id,
        message="Imaging import queued",
        job_id=job.id,
        size_bytes=size,
    )
    return _job_response(job)


def _attachment_links(file_record: EntityFile, patient_id: int) -> List[StudyLinker]:
    """Marks imported studies as coming from the attachment, then links them to its record.

    Studies already marked from another attachment keep their mark. Each step fails on
    its own: the mark once the attachment is gone, the link once the record no longer
    belongs to patient_id.
    """
    link_record = _record_linker(
        file_record.entity_type, file_record.entity_id, patient_id
    )
    links = [_source_marker(file_record.id)]
    return links if link_record is None else [*links, link_record]


def _source_marker(file_id: int) -> StudyLinker:
    def mark_source(db: Session, study_ids: List[int]) -> None:
        db.query(ImagingStudy).filter(
            ImagingStudy.id.in_(study_ids), ImagingStudy.source_file_id.is_(None)
        ).update({ImagingStudy.source_file_id: file_id}, synchronize_session=False)
        db.commit()

    return mark_source


_STUDY_LINK_CRUD_BY_ENTITY_TYPE = {
    "procedure": imaging_study_procedure,
    "condition": imaging_study_condition,
    "lab-result": imaging_study_lab_result,
}


def _record_linker(
    entity_type: str, record_id: int, patient_id: int
) -> Optional[StudyLinker]:
    """Links imported studies to a record; None for record types without links."""
    study_link_crud = _STUDY_LINK_CRUD_BY_ENTITY_TYPE.get(entity_type)
    if study_link_crud is None and entity_type not in ("visit", "encounter"):
        return None

    def link_record(db: Session, study_ids: List[int]) -> None:
        record = get_entity_by_type_and_id(db, entity_type, record_id)
        if getattr(record, "patient_id", None) != patient_id:
            raise LookupError("The record no longer belongs to the import's patient")
        if study_link_crud is not None:
            study_link_crud.create_bulk_for_entity(
                db, entity_id=record_id, imaging_study_ids=study_ids
            )
        else:
            encounter_imaging_study.create_bulk(
                db, encounter_id=record_id, entity_ids=study_ids
            )

    return link_record


@router.post(
    "/from-attachment/{file_id}",
    response_model=ImagingImportJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def import_imaging_attachment(
    *,
    file_id: int,
    request: Request,
    run_id: Optional[str] = Query(None, min_length=1, max_length=64),
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Start importing a stored .dcm or ZIP attachment into its record's patient.

    The attachment is copied and left in place; on procedures, visits and conditions the
    new studies are linked to the record. Poll GET /import/{job_id} as for uploads.
    An attachment of the user's run (POST /attachment-runs) does not count against the
    import limit again; otherwise, an unknown or used run_id is ignored.
    """
    with _import_permit(current_user.id, run_id, file_id):
        return await _queue_attachment_import(request, file_id, db, current_user)


@router.post(
    "/attachment-runs",
    response_model=ImagingAttachmentRunResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_imaging_attachment_run(
    *,
    run_in: ImagingAttachmentRunCreate,
    request: Request,
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Open a run that imports these attachments, counted once against the import limit.

    Pass its run_id to POST /from-attachment/{file_id} for each; each file can be
    imported once under the run, which expires after a few hours.
    """
    with _import_permit(current_user.id):
        run_id = import_runs.start(current_user.id, run_in.file_ids)
    log_endpoint_access(
        logger,
        request,
        current_user.id,
        "imaging_attachment_run_started",
        message="Imaging import run over attachments started",
        files=len(run_in.file_ids),
    )
    return ImagingAttachmentRunResponse(run_id=run_id)


@router.get("/attachment-candidates", response_model=List[ImagingAttachmentCandidate])
def read_imaging_attachment_candidates(
    *,
    request: Request,
    patient_id: Optional[int] = Query(None, gt=0),
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """The patient's attachments that look like DICOM files or imaging archives.

    Needs edit access, as importing them does; defaults to the user's active patient.
    """
    target_patient_id = _resolve_import_patient(db, current_user, patient_id)
    with handle_database_errors(request=request):
        candidates = find_attachment_candidates(db, target_patient_id)
    log_data_access(
        logger,
        request,
        current_user.id,
        "read",
        "ImagingAttachmentCandidate",
        patient_id=target_patient_id,
        count=len(candidates),
    )
    return candidates


def _editable_attachment(
    db: Session, current_user: User, file_id: int, request: Request
) -> Tuple[EntityFile, int]:
    """The attachment and its record's patient, which the user must be able to edit."""
    file_record = db.get(EntityFile, file_id)
    handle_not_found(file_record, "File", request)
    record = get_entity_by_type_and_id(
        db, file_record.entity_type, file_record.entity_id
    )
    patient_id = getattr(record, "patient_id", None)
    handle_not_found(patient_id, file_record.entity_type, request)
    deps.verify_patient_access(patient_id, db, current_user, required_permission="edit")
    if Path(file_record.file_name).suffix.lower() not in IMPORT_FILE_EXTENSIONS:
        raise BusinessLogicException(
            message="Only .dcm files and .zip archives can become imaging studies",
            request=request,
        )
    return file_record, patient_id


async def _stage_attachment(
    db: Session, file_id: int, user_id: int, target: Path, request: Request
) -> int:
    """Copy the attachment's bytes to target; raises 413 past the imaging limit."""
    max_bytes = settings.IMAGING_MAX_UPLOAD_SIZE
    content, _, _ = await GenericEntityFileService().get_file_download_info(
        db, file_id, user_id
    )
    if isinstance(content, bytes):
        size = len(content)
        if size > max_bytes:
            raise _upload_too_large()
        await run_in_threadpool(target.write_bytes, content)
    else:
        size = await run_in_threadpool(lambda: Path(content).stat().st_size)
        if size > max_bytes:
            raise _upload_too_large()
        await run_in_threadpool(shutil.copyfile, content, target)
    if size == 0:
        raise BusinessLogicException(message="The attachment is empty", request=request)
    return size


async def _queue_attachment_import(
    request: Request, file_id: int, db: Session, current_user: User
) -> ImagingImportJobResponse:
    file_record, patient_id = await run_in_threadpool(
        _editable_attachment, db, current_user, file_id, request
    )
    file_name = file_record.file_name
    links = _attachment_links(file_record, patient_id)
    user_id = current_user.id

    work_dir = await run_in_threadpool(create_import_staging_dir)
    try:
        upload_path = work_dir / "upload"
        size = await _stage_attachment(db, file_id, user_id, upload_path, request)
        # Ending the transaction frees the pooled connection while the file is checked
        await run_in_threadpool(db.commit)
        try:
            await run_in_threadpool(validate_upload, upload_path)
        except ImagingImportError as exc:
            raise BusinessLogicException(message=str(exc), request=request) from exc
        job = import_jobs.submit(
            user_id=user_id,
            patient_id=patient_id,
            upload_path=upload_path,
            original_name=file_name,
            work_dir=work_dir,
            links=links,
        )
    except BaseException:
        await run_in_threadpool(shutil.rmtree, work_dir, ignore_errors=True)
        raise

    log_endpoint_access(
        logger,
        request,
        user_id,
        "imaging_attachment_import_queued",
        patient_id=patient_id,
        message="Imaging import from an attachment queued",
        job_id=job.id,
        file_id=file_id,
        size_bytes=size,
    )
    return _job_response(job)


def _resolve_import_patient(
    db: Session, current_user: User, patient_id: Optional[int]
) -> int:
    """The patient to import into, which the user must be able to edit."""
    if patient_id is None:
        patient_id = deps.get_current_user_patient_id(db, current_user.id)
    return deps.verify_patient_access(
        patient_id, db, current_user, required_permission="edit"
    )


@router.get("/import/{job_id}", response_model=ImagingImportJobResponse)
def read_import_job(
    *,
    job_id: str,
    request: Request,
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Progress and, once finished, the summary or error of an import job."""
    job = import_jobs.get(job_id, current_user.id)
    handle_not_found(job, "ImagingImportJob", request)
    return _job_response(job)


@router.get("/", response_model=List[ImagingStudyResponse])
def read_imaging_studies(
    *,
    request: Request,
    db: Session = Depends(deps.get_db),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=10000, ge=1, le=10000),
    tags: Optional[List[str]] = Query(None, description="Filter by tags"),
    tag_match_all: bool = Query(
        False, description="Match all tags (AND) vs any tag (OR)"
    ),
    target_patient_id: int = Depends(deps.get_accessible_patient_id),
    current_user_id: int = Depends(deps.get_current_user_id),
) -> Any:
    """Imaging studies for the current or an accessible patient, newest first."""
    with handle_database_errors(request=request):
        studies = imaging_study.get_by_patient(
            db,
            patient_id=target_patient_id,
            skip=skip,
            limit=limit,
            tags=tags,
            tag_match_all=tag_match_all,
        )
        log_data_access(
            logger,
            request,
            current_user_id,
            "read",
            "ImagingStudy",
            patient_id=target_patient_id,
            count=len(studies),
        )
        return studies


@router.get("/{study_id}", response_model=ImagingStudyResponse)
def read_imaging_study(
    *,
    study_id: int,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Get an imaging study by ID."""
    with handle_database_errors(request=request):
        study = _get_accessible_study(
            db, study_id, current_user_patient_id, current_user, request
        )
        log_data_access(
            logger,
            request,
            current_user.id,
            "read",
            "ImagingStudy",
            record_id=study_id,
            patient_id=study.patient_id,
        )
        return study


@router.get("/{study_id}/series", response_model=List[ImagingSeriesResponse])
def read_imaging_study_series(
    *,
    study_id: int,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Series of a study with their image IDs, for the viewer."""
    with handle_database_errors(request=request):
        study = _get_accessible_study(
            db, study_id, current_user_patient_id, current_user, request
        )
        series = imaging_study.get_series_with_instances(db, study_id=study.id)
        log_data_access(
            logger,
            request,
            current_user.id,
            "read",
            "ImagingSeries",
            record_id=study_id,
            patient_id=study.patient_id,
            count=len(series),
        )
        return series


def _read_instance_path(
    db: Session,
    request: Request,
    current_user: User,
    study_id: int,
    instance_id: int,
    model: str,
) -> Path:
    """The stored file of an image the user can view, access-logged once per window as model."""
    row = imaging_study.get_instance_with_patient(
        db, study_id=study_id, instance_id=instance_id
    )
    handle_not_found(row, "ImagingInstance", request)
    instance, patient_id = row
    deps.verify_patient_record_access(
        record_patient_id=patient_id,
        current_user_patient_id=None,
        record_type="imaging study",
        db=db,
        current_user=current_user,
    )
    path = resolve_stored_file(instance)
    handle_not_found(path, "ImagingInstance", request)
    if _should_log_file_access(current_user.id, study_id, model):
        log_data_access(
            logger,
            request,
            current_user.id,
            "read",
            model,
            record_id=study_id,
            patient_id=patient_id,
        )
    return path


@router.get("/{study_id}/instances/{instance_id}/file")
def read_imaging_instance_file(
    *,
    study_id: int,
    instance_id: int,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Raw DICOM bytes of one image."""
    with handle_database_errors(request=request):
        path = _read_instance_path(
            db, request, current_user, study_id, instance_id, "ImagingInstanceFile"
        )

    return FileResponse(
        path=path,
        media_type=DICOM_MEDIA_TYPE,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get(
    "/{study_id}/instances/{instance_id}/tags",
    response_model=ImagingInstanceTagsResponse,
)
def read_imaging_instance_tags(
    *,
    study_id: int,
    instance_id: int,
    request: Request,
    response: Response,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Header tags of one image, for the viewer's tag panel."""
    with handle_database_errors(request=request):
        path = _read_instance_path(
            db, request, current_user, study_id, instance_id, "ImagingInstanceTags"
        )
    try:
        tags = read_dicom_tags(path)
    except Exception as exc:  # pydicom raises many types for a damaged file
        logger.warning(
            "Could not read the tags of a stored DICOM file",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "imaging_tags_read_failed",
                LogFields.USER_ID: current_user.id,
                LogFields.RECORD_ID: study_id,
                LogFields.ERROR: type(exc).__name__,
            },
        )
        raise BusinessLogicException(
            message="This image's tags couldn't be read.", request=request
        ) from exc
    response.headers["Cache-Control"] = "private, no-store"
    return tags


@router.put("/{study_id}", response_model=ImagingStudyResponse)
def update_imaging_study(
    *,
    study_id: int,
    study_in: ImagingStudyUpdate,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user_id: int = Depends(deps.get_current_user_id),
    current_user: User = Depends(deps.get_current_user),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
) -> Any:
    """Update the user-editable fields of an imaging study."""
    # Held until the update commits, so a move can't change the owner after the access check
    with handle_database_errors(request=request):
        imaging_study.lock_for_update(db, study_id)
    return handle_update_with_logging(
        db=db,
        crud_obj=imaging_study,
        entity_id=study_id,
        obj_in=study_in,
        entity_type=EntityType.IMAGING_STUDY,
        user_id=current_user_id,
        entity_name="ImagingStudy",
        request=request,
        current_user=current_user,
        current_user_patient_id=current_user_patient_id,
    )


@router.delete("/{study_id}")
def delete_imaging_study(
    *,
    study_id: int,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user_id: int = Depends(deps.get_current_user_id),
    current_user: User = Depends(deps.get_current_user),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
) -> Any:
    """Delete an imaging study and move its files to trash."""
    with _imaging_write_lock_or_409(request), _no_restore_or_409(db, request):
        # Found before the delete, while the row still names the study's folder
        pending = find_record_attachments(db, ImagingStudy, [study_id])
        result = handle_delete_with_logging(
            db=db,
            crud_obj=imaging_study,
            entity_id=study_id,
            entity_type=EntityType.IMAGING_STUDY,
            user_id=current_user_id,
            entity_name="ImagingStudy",
            request=request,
            current_user=current_user,
            current_user_patient_id=current_user_patient_id,
        )
        cleanup_attachments(db, pending, reason=f"imaging study {study_id} deletion")
    return result


@router.post("/{study_id}/move", response_model=ImagingStudyResponse)
def move_imaging_study(
    *,
    study_id: int,
    move_in: ImagingStudyMove,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Move a study to another patient the user can edit, clearing its links."""
    # Locked before the study is read, so access is checked against its current owner
    with handle_database_errors(request=request), _imaging_write_lock_or_409(
        request
    ), _no_restore_or_409(db, request):
        imaging_study.lock_for_update(db, study_id)
        study = _get_accessible_study(
            db,
            study_id,
            current_user_patient_id,
            current_user,
            request,
            permission="edit",
        )
        target_patient_id = move_in.target_patient_id
        if target_patient_id == study.patient_id:
            raise BusinessLogicException(
                message="The study already belongs to this patient", request=request
            )
        deps.verify_patient_access(
            target_patient_id, db, current_user, required_permission="edit"
        )
        try:
            move_study(db, study, target_patient_id)
        except StudyConflictError as exc:
            raise ConflictException(message=str(exc), request=request) from exc

        db.refresh(study)
        log_update(db, EntityType.IMAGING_STUDY, study, current_user.id, request)
        log_endpoint_access(
            logger,
            request,
            current_user.id,
            "imaging_study_moved",
            patient_id=target_patient_id,
            message="Imaging study moved to another patient",
            record_id=study_id,
        )
        return study


register_imaging_study_link_routes(router)
register_record_encounter_routes(router, "imaging-studies")
