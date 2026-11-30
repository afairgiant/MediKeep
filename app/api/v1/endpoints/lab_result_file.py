# filepath: e:\Software\Projects\Medical Records-V2\app\api\v1\endpoints\lab_result_file.py
import os
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Collection, List, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy import false
from sqlalchemy.orm import Session

from app.api import deps
from app.api.activity_logging import log_create, log_delete
from app.core.config import settings
from app.core.http.error_handling import MedicalRecordsAPIException
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.core.logging.helpers import (
    log_endpoint_access,
    log_endpoint_error,
    log_validation_error,
)
from app.core.utils.stored_files import resolve_stored_file
from app.crud.lab_result import lab_result
from app.crud.lab_result_file import lab_result_file
from app.models.activity_log import EntityType
from app.models.models import LabResult, LabResultFile, User
from app.schemas.lab_result_file import (
    FileBatchOperation,
    LabResultFileCreate,
    LabResultFileResponse,
)
from app.services.shared_stored_files import trash_unshared_file

logger = get_logger(__name__)


def _record_file_failure(
    errors: list, message: str, error: Exception, user: User
) -> None:
    """Log a failed file operation and add a line without the cause to `errors`.

    `errors` is returned to the client; the cause (an OS or database error) is not.
    """
    logger.error(
        message,
        extra={
            LogFields.CATEGORY: "app",
            LogFields.EVENT: "lab_result_file_operation_failed",
            LogFields.USER_ID: user.id,
            LogFields.ERROR: str(error),
        },
    )
    errors.append(message)


router = APIRouter()


def get_upload_directory() -> str:
    """Get the lab result file upload directory path from settings."""
    return str(settings.UPLOAD_DIR / "lab_result_files")


MAX_FILE_SIZE = 1024 * 1024 * 1024  # 1GB (increased for archive support)
ALLOWED_EXTENSIONS = {
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".tiff",
    ".bmp",
    ".gif",
    ".txt",
    ".csv",
    ".xml",
    ".json",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".dcm",  # DICOM medical imaging
    ".zip",  # Archive format for medical imaging packages
    ".iso",  # CD/DVD image format
    ".7z",  # 7-Zip archive
    ".rar",  # RAR archive
    ".avi",  # Video - ultrasound recordings
    ".mp4",  # Video - procedures, endoscopy
    ".mov",  # Video - QuickTime format
    ".webm",  # Video - web format
    ".stl",  # 3D models - surgical planning
    ".nii",  # NIfTI - neuroimaging research
    ".nrrd",  # Nearly Raw Raster Data - 3D medical imaging
    ".mp3",  # Audio - voice notes, dictations
    ".wav",  # Audio - uncompressed
    ".m4a",  # Audio - compressed
}

# Archive validation is now handled by app.utils.archive_validator
# See archive_validator.py for ZIP/ISO security validation and limits


def _accessible_patient_ids(db: Session, current_user: User) -> set:
    """Return the set of patient IDs the current user can view (owned or shared)."""
    from app.services.patient_access import PatientAccessService

    access_service = PatientAccessService(db)
    return {
        patient.id
        for patient in access_service.get_accessible_patients(current_user, "view")
    }


def _verify_lab_result_access(
    db: Session,
    lab_result_id: int,
    current_user: User,
    permission: str = "view",
) -> LabResult:
    """Verify the current user can access the patient that owns a lab result.

    Resolves the lab result's owning patient and delegates the access decision
    to deps.verify_patient_access (which raises ForbiddenException on denial).

    Raises:
        HTTPException: 404 if the lab result does not exist.
        ForbiddenException: if the user lacks the required permission.
    """
    lab_result_obj = lab_result.get(db=db, id=lab_result_id)
    if not lab_result_obj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Lab result not found"
        )
    deps.verify_patient_access(
        lab_result_obj.patient_id, db, current_user, required_permission=permission
    )
    return lab_result_obj


def _get_file_or_404(db: Session, file_id: int) -> LabResultFile:
    """Fetch a lab result file by ID or raise a 404."""
    file_obj = lab_result_file.get(db=db, id=file_id)
    if not file_obj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Lab result file not found"
        )
    return file_obj


def _remove_physical_file(
    db: Session, file_obj: LabResultFile, deleted_ids: Collection[int]
) -> bool:
    """Move the record's file to trash; True when it moved.

    False when the file is missing, outside storage, or still used by a file row
    other than the ``deleted_ids`` LabResultFile rows of the same delete. Raises
    when the move fails.
    """
    return trash_unshared_file(
        db,
        file_obj,
        {LabResultFile: deleted_ids},
        reason=f"Lab result file {file_obj.id} deletion",
    )


def _accessible_files_query(db: Session, current_user: User):
    """Base query over lab result files scoped to the patients the current user
    can access, joined to LabResult and ordered newest-first.

    Callers add their own filters and pagination on top so that accessibility
    scoping happens in the database *before* skip/limit are applied - post
    filtering a fetched page would return fewer rows than requested and break
    pagination.
    """
    accessible = _accessible_patient_ids(db, current_user)
    query = (
        db.query(LabResultFile)
        .join(LabResult, LabResultFile.lab_result_id == LabResult.id)
        .order_by(LabResultFile.uploaded_at.desc())
    )
    if not accessible:
        return query.filter(false())
    return query.filter(LabResult.patient_id.in_(accessible))


@router.post(
    "/upload/{lab_result_id}",
    response_model=LabResultFileResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_file(
    *,
    db: Session = Depends(deps.get_db),
    lab_result_id: int,
    file: UploadFile = File(...),
    description: Optional[str] = Form(None),
    current_user_id: int = Depends(deps.get_current_user_id),
    current_user: User = Depends(deps.get_current_user),
    request: Request,
) -> LabResultFile:
    """
    Upload a file and create a lab result file entry.
    """
    log_endpoint_access(
        logger,
        request,
        current_user_id,
        "lab_result_file_upload_started",
        message=f"Starting file upload for lab result {lab_result_id}",
        lab_result_id=lab_result_id,
        uploaded_filename=file.filename,
    )

    # Verify the lab result exists and the user has EDIT access to its patient
    _verify_lab_result_access(db, lab_result_id, current_user, permission="edit")

    # Validate file
    if not file.filename:
        log_validation_error(
            logger,
            request,
            "No filename provided",
            user_id=current_user_id,
            lab_result_id=lab_result_id,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No file provided"
        )

    # Check file extension
    file_extension = Path(file.filename).suffix.lower()
    if file_extension not in ALLOWED_EXTENSIONS:
        log_validation_error(
            logger,
            request,
            f"Invalid file extension: {file_extension}",
            user_id=current_user_id,
            lab_result_id=lab_result_id,
            file_extension=file_extension,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File type not allowed. Allowed types: {', '.join(ALLOWED_EXTENSIONS)}",
        )

    # Check file size
    file_content = await file.read()
    if len(file_content) > MAX_FILE_SIZE:
        log_validation_error(
            logger,
            request,
            f"File too large: {len(file_content)} bytes",
            user_id=current_user_id,
            lab_result_id=lab_result_id,
            file_size=len(file_content),
            max_size=MAX_FILE_SIZE,
        )
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large. Maximum size: {MAX_FILE_SIZE // (1024 * 1024)}MB",
        )

    # Create upload directory if it doesn't exist
    upload_dir = get_upload_directory()
    os.makedirs(upload_dir, exist_ok=True)

    # Generate unique filename
    unique_filename = f"{uuid.uuid4()}{file_extension}"
    file_path = os.path.join(upload_dir, unique_filename)

    # Save file
    try:
        with open(file_path, "wb") as buffer:
            buffer.write(file_content)

        logger.info(
            f"File saved successfully: {unique_filename}",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "file_saved",
                LogFields.USER_ID: current_user_id,
                LogFields.FILE: file_path,
                "lab_result_id": lab_result_id,
                "file_size": len(file_content),
                "file_name": file.filename,
            },
        )
    except Exception as e:
        log_endpoint_error(
            logger,
            request,
            f"Error saving file: {file.filename}",
            e,
            user_id=current_user_id,
            lab_result_id=lab_result_id,
            file_path=file_path,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error saving file",
        )

    # Create file entry in database
    file_create = LabResultFileCreate(
        lab_result_id=lab_result_id,
        file_name=file.filename,
        file_path=file_path,
        file_type=file.content_type,
        file_size=len(file_content),
        description=description,
        uploaded_at=datetime.utcnow(),
    )

    file_obj = lab_result_file.create(db=db, obj_in=file_create)

    # Log the upload activity using centralized logging
    log_create(
        db=db,
        entity_type=EntityType.LAB_RESULT_FILE,
        entity_obj=file_obj,
        user_id=current_user_id,
    )

    log_endpoint_access(
        logger,
        request,
        current_user_id,
        "lab_result_file_uploaded",
        message=f"File uploaded successfully: {file.filename}",
        lab_result_id=lab_result_id,
        file_id=file_obj.id,
        file_size=len(file_content),
    )

    return file_obj


@router.get("/", response_model=List[LabResultFileResponse])
def read_lab_result_files(
    db: Session = Depends(deps.get_db),
    skip: int = 0,
    limit: int = 100,
    current_user: User = Depends(deps.get_current_user),
) -> List[LabResultFile]:
    """
    Retrieve lab result files.

    Results are scoped to files whose owning patient the current user can access.
    """
    return _accessible_files_query(db, current_user).offset(skip).limit(limit).all()


@router.get("/lab-result/{lab_result_id}", response_model=List[LabResultFileResponse])
def read_files_by_lab_result(
    *,
    db: Session = Depends(deps.get_db),
    lab_result_id: int,
    current_user: User = Depends(deps.get_current_user),
) -> List[LabResultFile]:
    """
    Get all files for a specific lab result.
    """
    # Verify the lab result exists and the user can view its patient
    _verify_lab_result_access(db, lab_result_id, current_user, permission="view")

    files = lab_result_file.get_by_lab_result(db=db, lab_result_id=lab_result_id)
    return files


@router.get("/patient/{patient_id}", response_model=List[LabResultFileResponse])
def read_files_by_patient(
    *,
    db: Session = Depends(deps.get_db),
    patient_id: int = Depends(deps.verify_patient_view_access),
    skip: int = 0,
    limit: int = 100,
) -> List[LabResultFile]:
    """
    Get all files for a specific patient.
    """
    files = lab_result_file.get_files_by_patient(
        db=db, patient_id=patient_id, skip=skip, limit=limit
    )
    return files


@router.get("/{file_id}", response_model=LabResultFileResponse)
def read_lab_result_file(
    *,
    db: Session = Depends(deps.get_db),
    file_id: int,
    current_user: User = Depends(deps.get_current_user),
) -> LabResultFile:
    """
    Get a specific lab result file by ID.
    """
    file_obj = _get_file_or_404(db, file_id)
    _verify_lab_result_access(
        db, file_obj.lab_result_id, current_user, permission="view"
    )
    return file_obj


@router.delete("/{file_id}")
def delete_lab_result_file(
    *,
    db: Session = Depends(deps.get_db),
    file_id: int,
    current_user_id: int = Depends(deps.get_current_user_id),
    current_user: User = Depends(deps.get_current_user),
    request: Request,
):
    """
    Delete a lab result file.
    """
    file_obj = _get_file_or_404(db, file_id)
    _verify_lab_result_access(
        db, file_obj.lab_result_id, current_user, permission="edit"
    )

    try:
        file_trashed = _remove_physical_file(db, file_obj, [file_obj.id])
    except Exception as e:
        # Keep the record, so its file is not left behind with nothing pointing to it
        logger.error(
            f"Error deleting physical file for lab result file {file_id}",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "file_deletion_error",
                LogFields.USER_ID: current_user_id,
                LogFields.ERROR: str(e),
                "file_id": file_id,
            },
        )
        raise HTTPException(status_code=500, detail="Failed to delete file") from e
    if file_trashed:
        logger.info(
            f"Physical file moved to trash for lab result file {file_id}",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "physical_file_deleted",
                LogFields.USER_ID: current_user_id,
                "file_id": file_id,
            },
        )

    # Log the deletion activity BEFORE deleting the record using centralized logging
    log_delete(
        db=db,
        entity_type=EntityType.LAB_RESULT_FILE,
        entity_obj=file_obj,
        user_id=current_user_id,
    )

    # Delete from database
    lab_result_file.delete(db=db, id=file_id)

    log_endpoint_access(
        logger,
        request,
        current_user_id,
        "lab_result_file_deleted",
        message=f"Lab result file {file_id} deleted successfully",
        file_id=file_id,
    )

    return {"message": "Lab result file deleted successfully"}


@router.get("/{file_id}/download")
async def download_file(
    *,
    db: Session = Depends(deps.get_db),
    file_id: int,
    current_user: User = Depends(deps.get_current_user),
):
    """
    Download a lab result file.
    """
    file_obj = _get_file_or_404(db, file_id)
    _verify_lab_result_access(
        db, file_obj.lab_result_id, current_user, permission="view"
    )

    file_path = resolve_stored_file(file_obj)
    if not file_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Physical file not found"
        )

    return FileResponse(
        path=str(file_path),
        filename=getattr(file_obj, "file_name", "file"),
        media_type=getattr(file_obj, "file_type", None) or "application/octet-stream",
    )


@router.get("/search/by-filename", response_model=List[LabResultFileResponse])
def search_files_by_filename(
    *,
    db: Session = Depends(deps.get_db),
    filename_pattern: str,
    skip: int = 0,
    limit: int = 100,
    current_user: User = Depends(deps.get_current_user),
) -> List[LabResultFile]:
    """
    Search files by filename pattern.
    """
    return (
        _accessible_files_query(db, current_user)
        .filter(LabResultFile.file_name.ilike(f"%{filename_pattern}%"))
        .offset(skip)
        .limit(limit)
        .all()
    )


@router.get("/filter/by-type", response_model=List[LabResultFileResponse])
def get_files_by_type(
    *,
    db: Session = Depends(deps.get_db),
    file_type: str,
    skip: int = 0,
    limit: int = 100,
    current_user: User = Depends(deps.get_current_user),
) -> List[LabResultFile]:
    """
    Get files by file type.
    """
    return (
        _accessible_files_query(db, current_user)
        .filter(LabResultFile.file_type == file_type)
        .offset(skip)
        .limit(limit)
        .all()
    )


@router.get("/filter/recent", response_model=List[LabResultFileResponse])
def get_recent_files(
    *,
    db: Session = Depends(deps.get_db),
    days: int = 7,
    skip: int = 0,
    limit: int = 100,
    current_user: User = Depends(deps.get_current_user),
) -> List[LabResultFile]:
    """
    Get recently uploaded files.
    """
    start_date = datetime.utcnow() - timedelta(days=days)
    return (
        _accessible_files_query(db, current_user)
        .filter(LabResultFile.uploaded_at >= start_date)
        .offset(skip)
        .limit(limit)
        .all()
    )


@router.get("/filter/date-range", response_model=List[LabResultFileResponse])
def get_files_by_date_range(
    *,
    db: Session = Depends(deps.get_db),
    start_date: datetime,
    end_date: datetime,
    skip: int = 0,
    limit: int = 100,
    current_user: User = Depends(deps.get_current_user),
) -> List[LabResultFile]:
    """
    Get files uploaded within a date range.
    """
    return (
        _accessible_files_query(db, current_user)
        .filter(
            LabResultFile.uploaded_at >= start_date,
            LabResultFile.uploaded_at <= end_date,
        )
        .offset(skip)
        .limit(limit)
        .all()
    )


@router.get("/stats/count-by-lab-result/{lab_result_id}")
def get_file_count_by_lab_result(
    *,
    db: Session = Depends(deps.get_db),
    lab_result_id: int,
    current_user: User = Depends(deps.get_current_user),
):
    """
    Get count of files for a specific lab result.
    """
    # Verify the lab result exists and the user can view its patient
    _verify_lab_result_access(db, lab_result_id, current_user, permission="view")

    count = lab_result_file.count_files_by_lab_result(
        db=db, lab_result_id=lab_result_id
    )
    return {"lab_result_id": lab_result_id, "file_count": count}


@router.post("/stats/batch-counts")
def get_batch_file_counts(
    *,
    db: Session = Depends(deps.get_db),
    lab_result_ids: List[int],
    current_user: User = Depends(deps.get_current_user),
):
    """
    Get file counts for multiple lab results in a single request.
    This is much more efficient than making N separate requests.

    Returns a dictionary mapping lab_result_id to file_count.
    """
    if not lab_result_ids:
        return {}

    # Limit to prevent abuse
    if len(lab_result_ids) > 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot request counts for more than 100 lab results at once",
        )

    # Restrict to lab results whose owning patient the current user can access
    accessible = _accessible_patient_ids(db, current_user)
    patient_by_lab_result = {
        lr.id: lr.patient_id
        for lr in db.query(LabResult).filter(LabResult.id.in_(lab_result_ids)).all()
    }
    authorized_ids = [
        lid for lid in lab_result_ids if patient_by_lab_result.get(lid) in accessible
    ]

    # Get counts for authorized lab results in a single query
    counts = lab_result_file.count_files_by_lab_results_batch(
        db=db, lab_result_ids=authorized_ids
    )

    return counts


@router.post("/batch-operation")
def batch_file_operation(
    *,
    db: Session = Depends(deps.get_db),
    operation: FileBatchOperation,
    current_user: User = Depends(deps.get_current_user),
):
    """
    Perform batch operations on multiple files.
    """
    results = []
    errors = []

    for file_id in operation.file_ids:
        try:
            file_obj = lab_result_file.get(db=db, id=file_id)
            if not file_obj:
                errors.append(f"File {file_id} not found")
                continue

            # Authorization: require EDIT access to the owning patient
            try:
                _verify_lab_result_access(
                    db, file_obj.lab_result_id, current_user, permission="edit"
                )
            except (HTTPException, MedicalRecordsAPIException):
                errors.append(f"Not authorized to modify file {file_id}")
                continue

            if operation.operation == "delete":
                try:
                    _remove_physical_file(db, file_obj, [file_obj.id])
                except Exception as e:
                    _record_file_failure(
                        errors,
                        f"Error deleting physical file {file_id}",
                        e,
                        current_user,
                    )
                    # Keep the record, so its file is not left behind
                    continue

                # Delete from database
                lab_result_file.delete(db=db, id=file_id)
                results.append(f"File {file_id} deleted successfully")

            elif operation.operation in ["move", "copy"]:
                # These operations would require more complex implementation
                # For now, just return not implemented
                errors.append(
                    f"Operation '{operation.operation}' not yet implemented for file {file_id}"
                )

        except Exception as e:
            _record_file_failure(
                errors, f"Error processing file {file_id}", e, current_user
            )

    return {
        "operation": operation.operation,
        "processed_files": len(results),
        "results": results,
        "errors": errors,
    }


@router.delete("/lab-result/{lab_result_id}/files")
def delete_all_files_for_lab_result(
    *,
    db: Session = Depends(deps.get_db),
    lab_result_id: int,
    current_user: User = Depends(deps.get_current_user),
):
    """
    Delete all files associated with a lab result.
    """
    # Verify the lab result exists and the user has EDIT access to its patient
    _verify_lab_result_access(db, lab_result_id, current_user, permission="edit")

    # Get all files for this lab result
    files = lab_result_file.get_by_lab_result(db=db, lab_result_id=lab_result_id)
    # Rows still to be removed; a row whose file fails to move keeps using it
    deleting = {file_obj.id for file_obj in files}

    deleted_count = 0
    deleted_files = 0
    errors = []

    # One pass: each file moves at most once, and only rows whose file moved (or
    # stays for another row) are deleted, so the counts match what happened
    for file_obj in files:
        try:
            if _remove_physical_file(db, file_obj, deleting):
                deleted_files += 1
        except Exception as e:
            deleting.discard(file_obj.id)
            file_name = getattr(file_obj, "file_name", "unknown")
            _record_file_failure(
                errors, f"Error deleting file {file_name}", e, current_user
            )
            # Keep the record, so its file is not left behind
            continue
        db.delete(file_obj)
        deleted_count += 1

    db.commit()

    return {
        "message": f"Deleted {deleted_count} file records and {deleted_files} physical files",
        "lab_result_id": lab_result_id,
        "deleted_records": deleted_count,
        "deleted_physical_files": deleted_files,
        "errors": errors,
    }


# Health check endpoint for file system
@router.get("/health/storage")
def check_storage_health(current_user: User = Depends(deps.get_current_user)):
    """
    Check storage system health.
    """
    try:
        upload_dir = get_upload_directory()
        # Check if upload directory exists and is writable
        os.makedirs(upload_dir, exist_ok=True)

        # Check available disk space
        import shutil

        total, used, free = shutil.disk_usage(upload_dir)

        # Test write permissions
        test_file = os.path.join(upload_dir, "health_check.tmp")
        try:
            with open(test_file, "w") as f:
                f.write("test")
            os.remove(test_file)
            write_permission = True
        except Exception:
            write_permission = False

        return {
            "status": "healthy" if write_permission else "unhealthy",
            "upload_directory": upload_dir,
            "write_permission": write_permission,
            "disk_space": {
                "total_gb": round(total / (1024**3), 2),
                "used_gb": round(used / (1024**3), 2),
                "free_gb": round(free / (1024**3), 2),
                "usage_percent": round((used / total) * 100, 1),
            },
        }

    except Exception as e:
        logger.error(
            "Storage health check failed",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "storage_health_check_failed",
                LogFields.USER_ID: current_user.id,
                LogFields.ERROR: str(e),
            },
        )
        return {"status": "error", "error": "Storage health check failed"}
