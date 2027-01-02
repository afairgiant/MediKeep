import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.api import deps
from app.api.v1.endpoints.imaging_study_links import (
    register_record_imaging_study_routes,
)
from app.api.v1.endpoints.utils import (
    ensure_directory_with_permissions,
    handle_create_with_logging,
    handle_not_found,
    handle_update_with_logging,
    verify_patient_ownership,
)
from app.core.config import settings
from app.core.database.database import get_db
from app.core.database.row_locks import add_in_id_order
from app.core.http.error_handling import (
    BusinessLogicException,
    DatabaseException,
    ForbiddenException,
    NotFoundException,
    handle_database_errors,
)
from app.core.logging.config import get_logger
from app.core.logging.helpers import (
    log_endpoint_access,
    log_endpoint_error,
)
from app.core.utils.client_ip import request_audit_fields
from app.crud.condition import condition as condition_crud
from app.crud.encounter import encounter as encounter_crud
from app.crud.encounter import encounter_lab_result
from app.crud.lab_result import (
    lab_result,
    lab_result_condition,
    lab_result_medication,
    lab_result_procedure,
)
from app.crud.lab_result_file import lab_result_file
from app.crud.medication import medication as medication_crud
from app.crud.procedure import procedure as procedure_crud
from app.crud.treatment import treatment as treatment_crud
from app.crud.treatment import treatment_lab_result
from app.models.activity_log import EntityType
from app.models.models import User
from app.schemas.encounter import (
    EncounterLabResultResponse,
    EncounterLabResultUpdate,
    EncounterLabResultWithDetails,
    LabResultEncounterBulkCreate,
    LabResultEncounterCreate,
)
from app.schemas.lab_result import (
    LabResultConditionCreate,
    LabResultConditionResponse,
    LabResultConditionUpdate,
    LabResultConditionWithDetails,
    LabResultCreate,
    LabResultMedicationCreate,
    LabResultMedicationResponse,
    LabResultMedicationUpdate,
    LabResultMedicationWithDetails,
    LabResultProcedureCreate,
    LabResultProcedureResponse,
    LabResultProcedureUpdate,
    LabResultProcedureWithDetails,
    LabResultResponse,
    LabResultUpdate,
    LabResultWithRelations,
    PDFExtractionMetadata,
    PDFExtractionResponse,
)
from app.schemas.lab_result_file import LabResultFileCreate, LabResultFileResponse
from app.schemas.treatment import (
    LabResultTreatmentCreate,
    LabResultTreatmentWithDetails,
    TreatmentLabResultResponse,
    TreatmentLabResultUpdate,
)
from app.services.generic_entity_file_service import GenericEntityFileService

router = APIRouter()
logger = get_logger(__name__, "app")


# Lab Result Endpoints
@router.get("/", response_model=List[LabResultWithRelations])
def get_lab_results(
    *,
    request: Request,
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(100, ge=1, le=1000, description="Number of records to return"),
    tags: Optional[List[str]] = Query(None, description="Filter by tags"),
    tag_match_all: bool = Query(
        False, description="Match all tags (AND) vs any tag (OR)"
    ),
    db: Session = Depends(get_db),
    target_patient_id: int = Depends(deps.get_accessible_patient_id),
):
    """Get lab results for the current user or accessible patient."""

    with handle_database_errors(request=request):
        # Filter lab results by the target patient_id with practitioner relationship loaded
        if tags:
            # Use tag filtering with patient constraint
            results = lab_result.get_multi_with_tag_filters(
                db,
                tags=tags,
                tag_match_all=tag_match_all,
                patient_id=target_patient_id,
                skip=skip,
                limit=limit,
            )
            # Load relationships manually for tag-filtered results
            for result in results:
                if hasattr(result, "practitioner_id") and result.practitioner_id:
                    db.refresh(result, ["practitioner"])
                if hasattr(result, "patient_id") and result.patient_id:
                    db.refresh(result, ["patient"])
        else:
            # Use regular patient filtering
            results = lab_result.get_by_patient(
                db,
                patient_id=target_patient_id,
                skip=skip,
                limit=limit,
                load_relations=["practitioner", "patient"],
            )

    # Convert to response format with practitioner names
    # NOTE: Manual dictionary building is required here because LabResultWithRelations
    # expects computed string fields (practitioner_name, patient_name) that aren't
    # actual database columns. Other endpoints avoid this by returning nested objects.
    response_results = []
    for result in results:
        result_dict = {
            "id": result.id,
            "patient_id": result.patient_id,
            "practitioner_id": result.practitioner_id,
            "test_name": result.test_name,
            "test_code": result.test_code,
            "test_category": result.test_category,
            "test_type": result.test_type,
            "facility": result.facility,
            "status": result.status,
            "labs_result": result.labs_result,
            "ordered_date": result.ordered_date,
            "completed_date": result.completed_date,
            "notes": result.notes,
            "tags": result.tags or [],
            "value": result.value,
            "unit": result.unit,
            "ref_range_min": result.ref_range_min,
            "ref_range_max": result.ref_range_max,
            "ref_range_text": result.ref_range_text,
            "is_panel": result.is_panel,
            "created_at": result.created_at,
            "updated_at": result.updated_at,
            "practitioner_name": (
                result.practitioner.name if result.practitioner else None
            ),
            "patient_name": (
                f"{result.patient.first_name} {result.patient.last_name}"
                if result.patient
                else None
            ),
            "files": [],  # Files will be loaded separately if needed
        }
        response_results.append(result_dict)

    return response_results


@router.get("/{lab_result_id}", response_model=LabResultWithRelations)
def get_lab_result(
    *,
    request: Request,
    lab_result_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Get a specific lab result by ID with related data."""
    from app.services.patient_access import PatientAccessService

    with handle_database_errors(request=request):
        db_lab_result = lab_result.get_with_relations(
            db=db, record_id=lab_result_id, relations=["patient", "practitioner"]
        )
        handle_not_found(db_lab_result, "Lab result", request)
    assert (
        db_lab_result is not None
    )  # Type checker hint - handle_not_found raises if None

    # SECURITY FIX: Verify user has access to this lab result's patient
    # Use already-loaded patient relation to avoid redundant DB query
    patient_record = db_lab_result.patient
    if not patient_record:
        raise NotFoundException(
            resource="Lab result", message="Lab result not found", request=request
        )

    access_service = PatientAccessService(db)
    if not access_service.can_access_patient(current_user, patient_record, "view"):
        # Return 404 to avoid leaking information about existence of records
        raise NotFoundException(
            resource="Lab result", message="Lab result not found", request=request
        )

    # Convert to response format with practitioner name
    result_dict = {
        "id": db_lab_result.id,
        "patient_id": db_lab_result.patient_id,
        "practitioner_id": db_lab_result.practitioner_id,
        "test_name": db_lab_result.test_name,
        "test_code": db_lab_result.test_code,
        "test_category": db_lab_result.test_category,
        "test_type": db_lab_result.test_type,
        "facility": db_lab_result.facility,
        "status": db_lab_result.status,
        "labs_result": db_lab_result.labs_result,
        "ordered_date": db_lab_result.ordered_date,
        "completed_date": db_lab_result.completed_date,
        "notes": db_lab_result.notes,
        "tags": db_lab_result.tags or [],
        "value": db_lab_result.value,
        "unit": db_lab_result.unit,
        "ref_range_min": db_lab_result.ref_range_min,
        "ref_range_max": db_lab_result.ref_range_max,
        "ref_range_text": db_lab_result.ref_range_text,
        "is_panel": db_lab_result.is_panel,
        "created_at": db_lab_result.created_at,
        "updated_at": db_lab_result.updated_at,
        "practitioner_name": (
            db_lab_result.practitioner.name if db_lab_result.practitioner else None
        ),
        "patient_name": (
            f"{db_lab_result.patient.first_name} {db_lab_result.patient.last_name}"
            if db_lab_result.patient
            else None
        ),
        "files": db_lab_result.files or [],
    }

    return result_dict


@router.post("/", response_model=LabResultResponse, status_code=status.HTTP_201_CREATED)
def create_lab_result(
    *,
    lab_result_in: LabResultCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user_id: int = Depends(deps.get_current_user_id),
    current_user: User = Depends(deps.get_current_user),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
):
    """Create a new lab result."""
    return handle_create_with_logging(
        db=db,
        crud_obj=lab_result,
        obj_in=lab_result_in,
        entity_type=EntityType.LAB_RESULT,
        user_id=current_user_id,
        entity_name="Lab result",
        request=request,
        current_user_patient_id=current_user_patient_id,
        current_user=current_user,
    )


@router.put("/{lab_result_id}", response_model=LabResultResponse)
def update_lab_result(
    *,
    lab_result_id: int,
    lab_result_in: LabResultUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user_id: int = Depends(deps.get_current_user_id),
    current_user: User = Depends(deps.get_current_user),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
):
    """Update an existing lab result."""
    return handle_update_with_logging(
        db=db,
        crud_obj=lab_result,
        entity_id=lab_result_id,
        obj_in=lab_result_in,
        entity_type=EntityType.LAB_RESULT,
        user_id=current_user_id,
        entity_name="Lab result",
        request=request,
        current_user=current_user,
        current_user_patient_id=current_user_patient_id,
    )


@router.delete("/{lab_result_id}")
def delete_lab_result(
    *,
    lab_result_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user_id: int = Depends(deps.get_current_user_id),
    current_user: User = Depends(deps.get_current_user),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
):
    """Delete a lab result and associated files."""
    with handle_database_errors(request=request):
        # Custom deletion logic to handle associated files
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        # SECURITY FIX: Verify user has permission to delete this record
        from app.api.v1.endpoints.utils import verify_patient_ownership

        verify_patient_ownership(
            obj=db_lab_result,
            current_user_patient_id=current_user_patient_id,
            entity_name="Lab result",
            db=db,
            current_user=current_user,
            permission="edit",
        )
        # Log the deletion activity BEFORE deleting
        from app.api.activity_logging import log_delete
        from app.core.logging.config import get_logger

        logger = get_logger(__name__)

        log_delete(
            db=db,
            entity_type=EntityType.LAB_RESULT,
            entity_obj=db_lab_result,
            user_id=current_user_id,
            request=request,
        )

        # Delete associated files from both old and new systems
        # 1. Delete old system files (LabResultFile table)
        lab_result_file.delete_by_lab_result(db, lab_result_id=lab_result_id)

        # 2. Delete new system files (EntityFile table) with selective deletion
        entity_file_service = GenericEntityFileService()
        file_cleanup_stats = entity_file_service.cleanup_entity_files_on_deletion(
            db=db,
            entity_type="lab-result",
            entity_id=lab_result_id,
            preserve_paperless=True,
        )

        deleted_local_files = file_cleanup_stats.get("files_deleted", 0)
        preserved_paperless_files = file_cleanup_stats.get("files_preserved", 0)

        log_endpoint_access(
            logger,
            request,
            current_user_id,
            "lab_result_file_cleanup",
            message=f"EntityFile cleanup completed: {deleted_local_files} local files deleted, {preserved_paperless_files} Paperless files preserved",
            lab_result_id=lab_result_id,
            files_deleted=deleted_local_files,
            files_preserved=preserved_paperless_files,
        )

        # Delete the lab result
        lab_result.delete(db, id=lab_result_id)

        return {
            "message": "Lab result and associated files deleted successfully",
            "files_deleted": deleted_local_files,
            "files_preserved": preserved_paperless_files,
        }


# Patient-specific endpoints
@router.get("/patient/{patient_id}", response_model=List[LabResultResponse])
def get_lab_results_by_patient(
    *,
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    tags: Optional[List[str]] = Query(None, description="Filter by tags"),
    tag_match_all: bool = Query(
        False, description="Match all tags (AND) vs any tag (OR)"
    ),
    db: Session = Depends(get_db),
    patient_id: int = Depends(deps.verify_patient_view_access),
):
    """Get all lab results for a specific patient."""
    with handle_database_errors(request=request):
        if tags:
            # Use tag filtering with patient constraint
            results = lab_result.get_multi_with_tag_filters(
                db,
                tags=tags,
                tag_match_all=tag_match_all,
                patient_id=patient_id,
                skip=skip,
                limit=limit,
            )
        else:
            # Use regular patient filtering
            results = lab_result.get_by_patient(
                db, patient_id=patient_id, skip=skip, limit=limit
            )
        return results


@router.get("/patient/{patient_id}/code/{code}", response_model=List[LabResultResponse])
def get_lab_results_by_patient_and_code(
    *,
    request: Request,
    code: str,
    db: Session = Depends(get_db),
    patient_id: int = Depends(deps.verify_patient_view_access),
):
    """Get lab results for a specific patient and test code."""
    with handle_database_errors(request=request):
        # Get all results for the patient first, then filter by code
        patient_results = lab_result.get_by_patient(db, patient_id=patient_id)
        results = [result for result in patient_results if result.test_code == code]
        return results


# Practitioner-specific endpoints
@router.get("/practitioner/{practitioner_id}", response_model=List[LabResultResponse])
def get_lab_results_by_practitioner(
    *,
    request: Request,
    practitioner_id: int,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Get lab results ordered by a specific practitioner (filtered to accessible patients)."""
    from app.services.patient_access import PatientAccessService

    with handle_database_errors(request=request):
        # SECURITY FIX: Get accessible patient IDs for the current user
        access_service = PatientAccessService(db)
        accessible_patients = access_service.get_accessible_patients(
            current_user, "view"
        )
        accessible_patient_ids = {p.id for p in accessible_patients}

        # Get all results for the practitioner
        all_results = lab_result.get_by_practitioner(
            db, practitioner_id=practitioner_id, skip=0, limit=10000
        )

        # Filter to only accessible patients
        filtered_results = [
            r for r in all_results if r.patient_id in accessible_patient_ids
        ]

        # Apply pagination
        paginated_results = filtered_results[skip : skip + limit]
        return paginated_results


# Search endpoints
@router.get("/search/code/{code}", response_model=List[LabResultResponse])
def search_lab_results_by_code(
    *,
    request: Request,
    code: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Search lab results by test code (filtered to accessible patients)."""
    from app.services.patient_access import PatientAccessService

    with handle_database_errors(request=request):
        # SECURITY FIX: Get accessible patient IDs for the current user
        access_service = PatientAccessService(db)
        accessible_patients = access_service.get_accessible_patients(
            current_user, "view"
        )
        accessible_patient_ids = {p.id for p in accessible_patients}

        # Get all results and filter by code and accessible patients
        all_results = lab_result.get_multi(db, skip=0, limit=10000)
        filtered_results = [
            result
            for result in all_results
            if result.test_code == code and result.patient_id in accessible_patient_ids
        ]
        # Apply pagination
        paginated_results = (
            filtered_results[skip : skip + limit] if limit else filtered_results[skip:]
        )
        return paginated_results


@router.get(
    "/search/code-pattern/{code_pattern}", response_model=List[LabResultResponse]
)
def search_lab_results_by_code_pattern(
    *,
    request: Request,
    code_pattern: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Search lab results by code pattern (partial match, filtered to accessible patients)."""
    from app.services.patient_access import PatientAccessService

    with handle_database_errors(request=request):
        # SECURITY FIX: Get accessible patient IDs for the current user
        access_service = PatientAccessService(db)
        accessible_patients = access_service.get_accessible_patients(
            current_user, "view"
        )
        accessible_patient_ids = {p.id for p in accessible_patients}

        # Get all results and filter by code pattern and accessible patients
        all_results = lab_result.get_multi(db, skip=0, limit=10000)
        filtered_results = [
            result
            for result in all_results
            if result.test_code
            and code_pattern.lower() in result.test_code.lower()
            and result.patient_id in accessible_patient_ids
        ]
        # Apply pagination
        paginated_results = (
            filtered_results[skip : skip + limit] if limit else filtered_results[skip:]
        )
        return paginated_results


# File Management Endpoints
@router.get("/{lab_result_id}/files", response_model=List[LabResultFileResponse])
def get_lab_result_files(
    *,
    request: Request,
    lab_result_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Get all files for a specific lab result."""
    from app.models.models import Patient
    from app.services.patient_access import PatientAccessService

    with handle_database_errors(request=request):
        # Verify lab result exists
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        # SECURITY FIX: Verify user has access to this lab result's patient
        patient_record = (
            db.query(Patient).filter(Patient.id == db_lab_result.patient_id).first()
        )
        if not patient_record:
            raise NotFoundException(
                resource="Lab result", message="Lab result not found", request=request
            )

        access_service = PatientAccessService(db)
        if not access_service.can_access_patient(current_user, patient_record, "view"):
            raise NotFoundException(
                resource="Lab result", message="Lab result not found", request=request
            )

        files = lab_result_file.get_by_lab_result(db, lab_result_id=lab_result_id)
        return files


@router.post("/{lab_result_id}/files", response_model=LabResultFileResponse)
async def upload_lab_result_file(
    *,
    request: Request,
    lab_result_id: int,
    file: UploadFile = File(...),
    description: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Upload a new file for a lab result."""
    from app.models.models import Patient
    from app.services.patient_access import PatientAccessService

    # Verify lab result exists
    db_lab_result = lab_result.get(db, id=lab_result_id)
    handle_not_found(db_lab_result, "Lab result", request)

    # SECURITY FIX: Verify user has access to this lab result's patient (edit permission for upload)
    patient_record = (
        db.query(Patient).filter(Patient.id == db_lab_result.patient_id).first()
    )
    if not patient_record:
        raise NotFoundException(
            resource="Lab result", message="Lab result not found", request=request
        )

    access_service = PatientAccessService(db)
    if not access_service.can_access_patient(current_user, patient_record, "edit"):
        raise NotFoundException(
            resource="Lab result", message="Lab result not found", request=request
        )

    # Validate file
    if not file.filename:
        raise BusinessLogicException(message="No file provided", request=request)

    # Configuration
    UPLOAD_DIRECTORY = settings.UPLOAD_DIR / "lab_result_files"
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

    # Check file extension
    file_extension = Path(file.filename).suffix.lower()
    if file_extension not in ALLOWED_EXTENSIONS:
        raise BusinessLogicException(
            message=f"File type not allowed. Allowed types: {', '.join(ALLOWED_EXTENSIONS)}",
            request=request,
        )

    # Check file size
    file_content = await file.read()
    if len(file_content) > MAX_FILE_SIZE:
        raise BusinessLogicException(
            message=f"File too large. Maximum size: {MAX_FILE_SIZE // (1024 * 1024)}MB",
            request=request,
        )

    # Create upload directory if it doesn't exist with proper error handling
    ensure_directory_with_permissions(UPLOAD_DIRECTORY, "lab result file upload")

    # Generate unique filename
    unique_filename = f"{uuid.uuid4()}{file_extension}"
    file_path = UPLOAD_DIRECTORY / unique_filename

    # Save file with proper error handling
    with handle_database_errors(request=request):
        try:
            with open(file_path, "wb") as buffer:
                buffer.write(file_content)
        except PermissionError as e:
            log_endpoint_error(
                logger,
                request,
                "Permission denied writing file. This may be a Docker bind mount permission issue. Please ensure the container has write permissions to the upload directory.",
                e,
                user_id=current_user.id,
            )
            raise DatabaseException(
                message="Permission denied writing file. This may be a Docker bind mount permission issue. Please ensure the container has write permissions to the upload directory.",
                request=request,
                original_error=e,
            )
        except OSError as e:
            log_endpoint_error(
                logger,
                request,
                "Failed to save file",
                e,
                user_id=current_user.id,
            )
            raise DatabaseException(
                message="Failed to save file",
                request=request,
                original_error=e,
            )
        except Exception as e:
            log_endpoint_error(
                logger,
                request,
                "Error saving file",
                e,
                user_id=current_user.id,
            )
            raise DatabaseException(
                message="Error saving file",
                request=request,
                original_error=e,
            )

    # Create file entry in database
    file_create = LabResultFileCreate(
        lab_result_id=lab_result_id,
        file_name=file.filename,
        file_path=str(file_path),
        file_type=file.content_type,
        file_size=len(file_content),
        description=description,
        uploaded_at=datetime.utcnow(),
    )

    # Create file entry in database
    with handle_database_errors(request=request):
        try:
            db_file = lab_result_file.create(db, obj_in=file_create)
            return db_file
        except Exception as e:
            # Clean up the uploaded file if database operation fails
            log_endpoint_error(
                logger,
                request,
                "Error creating file record",
                e,
                user_id=current_user.id,
            )
            try:
                if os.path.exists(file_path):
                    os.remove(file_path)
            except Exception:
                pass
            raise DatabaseException(
                message="Error creating file record",
                request=request,
                original_error=e,
            )


@router.delete("/{lab_result_id}/files/{file_id}")
def delete_lab_result_file(
    *,
    request: Request,
    lab_result_id: int,
    file_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Delete a specific file from a lab result."""
    from app.models.models import Patient
    from app.services.patient_access import PatientAccessService

    with handle_database_errors(request=request):
        # Verify lab result exists
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        # SECURITY FIX: Verify user has access to this lab result's patient (edit permission for delete)
        patient_record = (
            db.query(Patient).filter(Patient.id == db_lab_result.patient_id).first()
        )
        if not patient_record:
            raise NotFoundException(
                resource="Lab result", message="Lab result not found", request=request
            )

        access_service = PatientAccessService(db)
        if not access_service.can_access_patient(current_user, patient_record, "edit"):
            raise NotFoundException(
                resource="Lab result", message="Lab result not found", request=request
            )

        # Verify file exists and belongs to this lab result
        db_file = lab_result_file.get(db, id=file_id)
        handle_not_found(db_file, "File", request)

        if getattr(db_file, "lab_result_id") != lab_result_id:
            raise BusinessLogicException(
                message="File does not belong to this lab result", request=request
            )

        try:
            # Moves the stored file to trash too, unless another file row uses it
            lab_result_file.remove(db, id=file_id)
            return {"message": "File deleted successfully"}
        except Exception as e:
            log_endpoint_error(
                logger,
                request,
                "Error deleting file",
                e,
                user_id=current_user.id,
            )
            raise DatabaseException(
                message="Error deleting file",
                request=request,
                original_error=e,
            )


# Statistics endpoints
@router.get("/stats/patient/{patient_id}/count")
def get_patient_lab_result_count(
    *,
    request: Request,
    db: Session = Depends(get_db),
    patient_id: int = Depends(deps.verify_patient_view_access),
):
    """Get count of lab results for a patient."""
    with handle_database_errors(request=request):
        results = lab_result.get_by_patient(db, patient_id=patient_id)
        return {"patient_id": patient_id, "lab_result_count": len(results)}


@router.get("/stats/practitioner/{practitioner_id}/count")
def get_practitioner_lab_result_count(
    *,
    request: Request,
    practitioner_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Get count of lab results ordered by a practitioner (filtered to accessible patients)."""
    from app.services.patient_access import PatientAccessService

    with handle_database_errors(request=request):
        # SECURITY FIX: Get accessible patient IDs for the current user
        access_service = PatientAccessService(db)
        accessible_patients = access_service.get_accessible_patients(
            current_user, "view"
        )
        accessible_patient_ids = {p.id for p in accessible_patients}

        # Get all results for the practitioner and filter to accessible patients
        all_results = lab_result.get_by_practitioner(
            db, practitioner_id=practitioner_id
        )
        filtered_results = [
            r for r in all_results if r.patient_id in accessible_patient_ids
        ]
        return {
            "practitioner_id": practitioner_id,
            "lab_result_count": len(filtered_results),
        }


@router.get("/stats/code/{code}/count")
def get_code_usage_count(
    *,
    request: Request,
    code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Get count of how many times a specific test code has been used (filtered to accessible patients)."""
    from app.services.patient_access import PatientAccessService

    with handle_database_errors(request=request):
        # SECURITY FIX: Get accessible patient IDs for the current user
        access_service = PatientAccessService(db)
        accessible_patients = access_service.get_accessible_patients(
            current_user, "view"
        )
        accessible_patient_ids = {p.id for p in accessible_patients}

        # Get all results and filter by code and accessible patients
        all_results = lab_result.get_multi(db, skip=0, limit=10000)
        results = [
            result
            for result in all_results
            if result.test_code == code and result.patient_id in accessible_patient_ids
        ]
        return {"code": code, "usage_count": len(results)}


# Lab Result - Condition Relationship Endpoints


@router.get(
    "/{lab_result_id}/conditions", response_model=List[LabResultConditionWithDetails]
)
def get_lab_result_conditions(
    *,
    request: Request,
    lab_result_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Get all condition relationships for a specific lab result."""
    with handle_database_errors(request=request):
        # Verify lab result exists
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        # Verify user has access to this lab result's patient
        from app.models.models import Patient
        from app.services.patient_access import PatientAccessService

        patient_record = (
            db.query(Patient).filter(Patient.id == db_lab_result.patient_id).first()
        )
        if not patient_record:
            raise NotFoundException(
                resource="Patient",
                message="Patient record not found for this lab result",
                request=request,
            )

        access_service = PatientAccessService(db)
        if not access_service.can_access_patient(current_user, patient_record, "view"):
            raise ForbiddenException(
                message="Access denied to this lab result", request=request
            )

        # Get condition relationships, with the conditions, in one query
        relationships = lab_result_condition.get_by_lab_result_with_details(
            db, lab_result_id=lab_result_id
        )

        enhanced_relationships = []
        for rel, condition_obj in relationships:
            rel_dict = {
                "id": rel.id,
                "lab_result_id": rel.lab_result_id,
                "condition_id": rel.condition_id,
                "purpose": rel.purpose,
                "relevance_note": rel.relevance_note,
                "created_at": rel.created_at,
                "updated_at": rel.updated_at,
                "condition": (
                    {
                        "id": condition_obj.id,
                        "diagnosis": condition_obj.diagnosis,
                        "status": condition_obj.status,
                        "severity": condition_obj.severity,
                    }
                    if condition_obj
                    else None
                ),
            }
            enhanced_relationships.append(rel_dict)

        return enhanced_relationships


@router.post("/{lab_result_id}/conditions", response_model=LabResultConditionResponse)
def create_lab_result_condition(
    *,
    request: Request,
    lab_result_id: int,
    condition_in: LabResultConditionCreate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Create a new lab result condition relationship."""
    with handle_database_errors(request=request):
        # Verify lab result exists and belongs to user
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        # Verify condition exists and belongs to the same patient
        db_condition = condition_crud.get(db, id=condition_in.condition_id)
        handle_not_found(db_condition, "Condition", request)

        # Ensure condition belongs to the same patient as the lab result
        if db_condition.patient_id != db_lab_result.patient_id:
            raise BusinessLogicException(
                message="Cannot link condition that doesn't belong to the same patient",
                request=request,
            )

        # Check if relationship already exists
        existing = lab_result_condition.get_by_lab_result_and_condition(
            db, lab_result_id=lab_result_id, condition_id=condition_in.condition_id
        )
        if existing:
            raise BusinessLogicException(
                message="Relationship between this lab result and condition already exists",
                request=request,
            )

        # Override lab_result_id to ensure consistency
        condition_in.lab_result_id = lab_result_id

        # Create relationship
        relationship = lab_result_condition.create(db, obj_in=condition_in)
        return relationship


@router.put(
    "/{lab_result_id}/conditions/{relationship_id}",
    response_model=LabResultConditionResponse,
)
def update_lab_result_condition(
    *,
    request: Request,
    lab_result_id: int,
    relationship_id: int,
    condition_in: LabResultConditionUpdate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Update a lab result condition relationship."""
    with handle_database_errors(request=request):
        # Verify lab result exists and belongs to user
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        # Verify relationship exists
        relationship = lab_result_condition.get(db, id=relationship_id)
        handle_not_found(relationship, "Lab result condition relationship", request)

        if relationship.lab_result_id != lab_result_id:
            raise BusinessLogicException(
                message="Relationship does not belong to this lab result",
                request=request,
            )

        # Update relationship
        updated_relationship = lab_result_condition.update(
            db, db_obj=relationship, obj_in=condition_in
        )
        return updated_relationship


@router.delete("/{lab_result_id}/conditions/{relationship_id}")
def delete_lab_result_condition(
    *,
    request: Request,
    lab_result_id: int,
    relationship_id: int,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Delete a lab result condition relationship."""
    with handle_database_errors(request=request):
        # Verify lab result exists and belongs to user
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        # Verify relationship exists
        relationship = lab_result_condition.get(db, id=relationship_id)
        handle_not_found(relationship, "Lab result condition relationship", request)

        if relationship.lab_result_id != lab_result_id:
            raise BusinessLogicException(
                message="Relationship does not belong to this lab result",
                request=request,
            )

        # Delete relationship
        lab_result_condition.delete(db, id=relationship_id)
        return {"message": "Lab result condition relationship deleted successfully"}


# Lab Result - Encounter Relationship Endpoints


@router.get(
    "/{lab_result_id}/encounters",
    response_model=List[EncounterLabResultWithDetails],
)
def get_lab_result_encounters(
    *,
    request: Request,
    lab_result_id: int,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Get all encounter relationships for a specific lab result."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
        )

        results = encounter_lab_result.get_by_lab_result_with_details(
            db, lab_result_id=lab_result_id
        )

        enhanced = []
        for rel, enc in results:
            enhanced.append(
                {
                    "id": rel.id,
                    "encounter_id": rel.encounter_id,
                    "lab_result_id": rel.lab_result_id,
                    "purpose": rel.purpose,
                    "relevance_note": rel.relevance_note,
                    "created_at": rel.created_at,
                    "updated_at": rel.updated_at,
                    "lab_result_name": db_lab_result.test_name,
                    "lab_result_date": db_lab_result.ordered_date,
                    "lab_result_status": db_lab_result.status,
                    "encounter_reason": enc.reason,
                    "encounter_date": enc.date,
                }
            )
        return enhanced


@router.post(
    "/{lab_result_id}/encounters",
    response_model=EncounterLabResultResponse,
)
def create_lab_result_encounter(
    *,
    request: Request,
    lab_result_id: int,
    link_in: LabResultEncounterCreate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Link an encounter to a lab result."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        encounter_id = link_in.encounter_id
        db_enc = encounter_crud.get(db, id=encounter_id)
        handle_not_found(db_enc, "Encounter", request)

        if db_enc.patient_id != db_lab_result.patient_id:
            raise BusinessLogicException(
                message="Cannot link encounter that doesn't belong to the same patient",
                request=request,
            )

        existing = encounter_lab_result.get_by_encounter_and_lab_result(
            db, encounter_id=encounter_id, lab_result_id=lab_result_id
        )
        if existing:
            raise BusinessLogicException(
                message="This encounter is already linked to this lab result",
                request=request,
            )

        from app.models.models import EncounterLabResult as ELRModel

        obj = ELRModel(
            encounter_id=encounter_id,
            lab_result_id=lab_result_id,
            purpose=link_in.purpose,
            relevance_note=link_in.relevance_note,
        )
        db.add(obj)
        db.commit()
        db.refresh(obj)
        return obj


@router.post(
    "/{lab_result_id}/encounters/bulk",
    response_model=List[EncounterLabResultResponse],
)
def bulk_create_lab_result_encounters(
    *,
    request: Request,
    lab_result_id: int,
    bulk_in: LabResultEncounterBulkCreate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Bulk link encounters to a lab result."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        encounter_ids = bulk_in.encounter_ids
        for enc_id in encounter_ids:
            db_enc = encounter_crud.get(db, id=enc_id)
            handle_not_found(db_enc, "Encounter", request)
            if db_enc.patient_id != db_lab_result.patient_id:
                raise BusinessLogicException(
                    message=f"Encounter {enc_id} doesn't belong to the same patient",
                    request=request,
                )

        created = []
        from app.models.models import EncounterLabResult as ELRModel

        for enc_id in dict.fromkeys(encounter_ids):
            existing = encounter_lab_result.get_by_encounter_and_lab_result(
                db, encounter_id=enc_id, lab_result_id=lab_result_id
            )
            if not existing:
                obj = ELRModel(
                    encounter_id=enc_id,
                    lab_result_id=lab_result_id,
                    purpose=bulk_in.purpose,
                    relevance_note=bulk_in.relevance_note,
                )
                created.append(obj)
        if created:
            add_in_id_order(db, created, "encounter_id")
            db.commit()
            for obj in created:
                db.refresh(obj)
        return created


@router.put(
    "/{lab_result_id}/encounters/{relationship_id}",
    response_model=EncounterLabResultResponse,
)
def update_lab_result_encounter(
    *,
    request: Request,
    lab_result_id: int,
    relationship_id: int,
    link_in: EncounterLabResultUpdate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Update a lab result-encounter relationship."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        relationship = encounter_lab_result.get(db, id=relationship_id)
        handle_not_found(relationship, "Lab result encounter relationship", request)

        if relationship.lab_result_id != lab_result_id:
            raise BusinessLogicException(
                message="Relationship does not belong to this lab result",
                request=request,
            )

        updated = encounter_lab_result.update(db, db_obj=relationship, obj_in=link_in)
        return updated


@router.delete("/{lab_result_id}/encounters/{relationship_id}")
def delete_lab_result_encounter(
    *,
    request: Request,
    lab_result_id: int,
    relationship_id: int,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Unlink an encounter from a lab result."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        relationship = encounter_lab_result.get(db, id=relationship_id)
        handle_not_found(relationship, "Lab result encounter relationship", request)

        if relationship.lab_result_id != lab_result_id:
            raise BusinessLogicException(
                message="Relationship does not belong to this lab result",
                request=request,
            )

        encounter_lab_result.delete(db, id=relationship_id)
        return {"message": "Lab result encounter relationship deleted successfully"}


# Lab Result - Medication Relationship Endpoints


@router.get(
    "/{lab_result_id}/medications",
    response_model=List[LabResultMedicationWithDetails],
)
def get_lab_result_medications(
    *,
    request: Request,
    lab_result_id: int,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Get all medication relationships for a specific lab result."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
        )

        results = lab_result_medication.get_by_lab_result_with_details(
            db, lab_result_id=lab_result_id
        )

        enhanced_relationships = []
        for rel, medication_obj in results:
            rel_dict = {
                "id": rel.id,
                "lab_result_id": rel.lab_result_id,
                "medication_id": rel.medication_id,
                "relevance_note": rel.relevance_note,
                "created_at": rel.created_at,
                "updated_at": rel.updated_at,
                "medication": {
                    "id": medication_obj.id,
                    "medication_name": medication_obj.medication_name,
                    "dosage": medication_obj.dosage,
                    "status": medication_obj.status,
                },
            }
            enhanced_relationships.append(rel_dict)

        return enhanced_relationships


@router.post(
    "/{lab_result_id}/medications", response_model=LabResultMedicationResponse
)
def create_lab_result_medication(
    *,
    request: Request,
    lab_result_id: int,
    medication_in: LabResultMedicationCreate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Create a new lab result medication relationship."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        db_medication = medication_crud.get(db, id=medication_in.medication_id)
        handle_not_found(db_medication, "Medication", request)

        if db_medication.patient_id != db_lab_result.patient_id:
            raise BusinessLogicException(
                message="Cannot link medication that doesn't belong to the same patient",
                request=request,
            )

        existing = lab_result_medication.get_by_lab_result_and_medication(
            db, lab_result_id=lab_result_id, medication_id=medication_in.medication_id
        )
        if existing:
            raise BusinessLogicException(
                message="Relationship between this lab result and medication already exists",
                request=request,
            )

        medication_in.lab_result_id = lab_result_id

        relationship = lab_result_medication.create(db, obj_in=medication_in)
        return relationship


@router.put(
    "/{lab_result_id}/medications/{relationship_id}",
    response_model=LabResultMedicationResponse,
)
def update_lab_result_medication(
    *,
    request: Request,
    lab_result_id: int,
    relationship_id: int,
    medication_in: LabResultMedicationUpdate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Update a lab result medication relationship."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        relationship = lab_result_medication.get(db, id=relationship_id)
        handle_not_found(relationship, "Lab result medication relationship", request)

        if relationship.lab_result_id != lab_result_id:
            raise BusinessLogicException(
                message="Relationship does not belong to this lab result",
                request=request,
            )

        updated_relationship = lab_result_medication.update(
            db, db_obj=relationship, obj_in=medication_in
        )
        return updated_relationship


@router.delete("/{lab_result_id}/medications/{relationship_id}")
def delete_lab_result_medication(
    *,
    request: Request,
    lab_result_id: int,
    relationship_id: int,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Delete a lab result medication relationship."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        relationship = lab_result_medication.get(db, id=relationship_id)
        handle_not_found(relationship, "Lab result medication relationship", request)

        if relationship.lab_result_id != lab_result_id:
            raise BusinessLogicException(
                message="Relationship does not belong to this lab result",
                request=request,
            )

        lab_result_medication.delete(db, id=relationship_id)
        return {"message": "Lab result medication relationship deleted successfully"}


# Lab Result - Procedure Relationship Endpoints


@router.get(
    "/{lab_result_id}/procedures",
    response_model=List[LabResultProcedureWithDetails],
)
def get_lab_result_procedures(
    *,
    request: Request,
    lab_result_id: int,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Get all procedure relationships for a specific lab result."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
        )

        results = lab_result_procedure.get_by_lab_result_with_details(
            db, lab_result_id=lab_result_id
        )

        enhanced_relationships = []
        for rel, procedure_obj in results:
            rel_dict = {
                "id": rel.id,
                "lab_result_id": rel.lab_result_id,
                "procedure_id": rel.procedure_id,
                "purpose": rel.purpose,
                "relevance_note": rel.relevance_note,
                "created_at": rel.created_at,
                "updated_at": rel.updated_at,
                "procedure": {
                    "id": procedure_obj.id,
                    "procedure_name": procedure_obj.procedure_name,
                    "procedure_type": procedure_obj.procedure_type,
                    "status": procedure_obj.status,
                    "date": procedure_obj.date,
                },
            }
            enhanced_relationships.append(rel_dict)

        return enhanced_relationships


@router.post(
    "/{lab_result_id}/procedures", response_model=LabResultProcedureResponse
)
def create_lab_result_procedure(
    *,
    request: Request,
    lab_result_id: int,
    procedure_in: LabResultProcedureCreate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Create a new lab result procedure relationship."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        db_procedure = procedure_crud.get(db, id=procedure_in.procedure_id)
        handle_not_found(db_procedure, "Procedure", request)

        if db_procedure.patient_id != db_lab_result.patient_id:
            raise BusinessLogicException(
                message="Cannot link procedure that doesn't belong to the same patient",
                request=request,
            )

        existing = lab_result_procedure.get_by_lab_result_and_procedure(
            db, lab_result_id=lab_result_id, procedure_id=procedure_in.procedure_id
        )
        if existing:
            raise BusinessLogicException(
                message="Relationship between this lab result and procedure already exists",
                request=request,
            )

        procedure_in.lab_result_id = lab_result_id

        relationship = lab_result_procedure.create(db, obj_in=procedure_in)
        return relationship


@router.put(
    "/{lab_result_id}/procedures/{relationship_id}",
    response_model=LabResultProcedureResponse,
)
def update_lab_result_procedure(
    *,
    request: Request,
    lab_result_id: int,
    relationship_id: int,
    procedure_in: LabResultProcedureUpdate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Update a lab result procedure relationship."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        relationship = lab_result_procedure.get(db, id=relationship_id)
        handle_not_found(relationship, "Lab result procedure relationship", request)

        if relationship.lab_result_id != lab_result_id:
            raise BusinessLogicException(
                message="Relationship does not belong to this lab result",
                request=request,
            )

        updated_relationship = lab_result_procedure.update(
            db, db_obj=relationship, obj_in=procedure_in
        )
        return updated_relationship


@router.delete("/{lab_result_id}/procedures/{relationship_id}")
def delete_lab_result_procedure(
    *,
    request: Request,
    lab_result_id: int,
    relationship_id: int,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Delete a lab result procedure relationship."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        relationship = lab_result_procedure.get(db, id=relationship_id)
        handle_not_found(relationship, "Lab result procedure relationship", request)

        if relationship.lab_result_id != lab_result_id:
            raise BusinessLogicException(
                message="Relationship does not belong to this lab result",
                request=request,
            )

        lab_result_procedure.delete(db, id=relationship_id)
        return {"message": "Lab result procedure relationship deleted successfully"}


# Lab Result - Treatment Relationship Endpoints


@router.get(
    "/{lab_result_id}/treatments",
    response_model=List[LabResultTreatmentWithDetails],
)
def get_lab_result_treatments(
    *,
    request: Request,
    lab_result_id: int,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Get all treatment relationships for a specific lab result."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
        )

        results = treatment_lab_result.get_by_lab_result_with_details(
            db, lab_result_id=lab_result_id
        )

        enhanced_relationships = []
        for rel, treatment_obj in results:
            rel_dict = {
                "id": rel.id,
                "treatment_id": rel.treatment_id,
                "lab_result_id": rel.lab_result_id,
                "purpose": rel.purpose,
                "expected_frequency": rel.expected_frequency,
                "relevance_note": rel.relevance_note,
                "created_at": rel.created_at,
                "updated_at": rel.updated_at,
                "treatment": {
                    "id": treatment_obj.id,
                    "treatment_name": treatment_obj.treatment_name,
                    "treatment_type": treatment_obj.treatment_type,
                    "status": treatment_obj.status,
                },
            }
            enhanced_relationships.append(rel_dict)

        return enhanced_relationships


@router.post(
    "/{lab_result_id}/treatments", response_model=TreatmentLabResultResponse
)
def create_lab_result_treatment(
    *,
    request: Request,
    lab_result_id: int,
    treatment_in: LabResultTreatmentCreate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Create a new lab result treatment relationship."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        db_treatment = treatment_crud.get(db, id=treatment_in.treatment_id)
        handle_not_found(db_treatment, "Treatment", request)

        if db_treatment.patient_id != db_lab_result.patient_id:
            raise BusinessLogicException(
                message="Cannot link treatment that doesn't belong to the same patient",
                request=request,
            )

        existing = treatment_lab_result.get_by_treatment_and_lab_result(
            db, treatment_id=treatment_in.treatment_id, lab_result_id=lab_result_id
        )
        if existing:
            raise BusinessLogicException(
                message="Relationship between this lab result and treatment already exists",
                request=request,
            )

        treatment_in.lab_result_id = lab_result_id

        relationship = treatment_lab_result.create(db, obj_in=treatment_in)
        return relationship


@router.put(
    "/{lab_result_id}/treatments/{relationship_id}",
    response_model=TreatmentLabResultResponse,
)
def update_lab_result_treatment(
    *,
    request: Request,
    lab_result_id: int,
    relationship_id: int,
    treatment_in: TreatmentLabResultUpdate,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Update a lab result treatment relationship."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        relationship = treatment_lab_result.get(db, id=relationship_id)
        handle_not_found(relationship, "Lab result treatment relationship", request)

        if relationship.lab_result_id != lab_result_id:
            raise BusinessLogicException(
                message="Relationship does not belong to this lab result",
                request=request,
            )

        updated_relationship = treatment_lab_result.update(
            db, db_obj=relationship, obj_in=treatment_in
        )
        return updated_relationship


@router.delete("/{lab_result_id}/treatments/{relationship_id}")
def delete_lab_result_treatment(
    *,
    request: Request,
    lab_result_id: int,
    relationship_id: int,
    db: Session = Depends(get_db),
    current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
    current_user: User = Depends(deps.get_current_user),
):
    """Delete a lab result treatment relationship."""
    with handle_database_errors(request=request):
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        verify_patient_ownership(
            db_lab_result,
            current_user_patient_id,
            "lab_result",
            db=db,
            current_user=current_user,
            permission="edit",
        )

        relationship = treatment_lab_result.get(db, id=relationship_id)
        handle_not_found(relationship, "Lab result treatment relationship", request)

        if relationship.lab_result_id != lab_result_id:
            raise BusinessLogicException(
                message="Relationship does not belong to this lab result",
                request=request,
            )

        treatment_lab_result.delete(db, id=relationship_id)
        return {"message": "Lab result treatment relationship deleted successfully"}


# OCR PDF Parsing Endpoint
@router.post("/{lab_result_id}/ocr-parse", response_model=PDFExtractionResponse)
async def parse_lab_pdf_with_ocr(
    *,
    request: Request,
    lab_result_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
) -> PDFExtractionResponse:
    """
    Extract text from lab PDF using hybrid OCR approach.
    Returns raw text for client-side parsing.
    Does NOT save to database - client reviews and submits separately.

    Args:
        lab_result_id: ID of the lab result to associate with
        file: PDF file to process

    Returns:
        PDFExtractionResponse with extracted text and metadata
    """
    with handle_database_errors(request=request):
        # 1. Verify lab result exists and user has access
        db_lab_result = lab_result.get(db, id=lab_result_id)
        handle_not_found(db_lab_result, "Lab result", request)

        # Verify patient access through the lab result
        deps.verify_patient_view_access(db_lab_result.patient_id, db, current_user)

        # 2. Validate file type (multiple checks to prevent spoofing)
        if not file.filename.lower().endswith(".pdf"):
            raise BusinessLogicException(
                message="Only PDF files are supported for OCR extraction",
                request=request,
            )

        # Check MIME type
        if file.content_type != "application/pdf":
            raise BusinessLogicException(
                message="Invalid file type. Only PDF files are supported.",
                request=request,
            )

        # 3. Check file size
        # 15MB limit - Tested with 95th percentile lab PDFs (5-10MB typical)
        # Quest Diagnostics: 2-5MB, LabCorp: 3-8MB
        # Allows headroom for multi-page comprehensive panels
        MAX_SIZE = 15 * 1024 * 1024

        # First, try to check size from Content-Length header (more efficient)
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                size = int(content_length)
                if size > MAX_SIZE:
                    raise BusinessLogicException(
                        message=f"File size ({size // (1024*1024)}MB) exceeds {MAX_SIZE // (1024*1024)}MB limit. Please use a smaller file or compress the PDF.",
                        request=request,
                    )
            except ValueError:
                pass  # Invalid content-length, will check after reading

        # Read file with size validation (stream to avoid loading huge files into memory)
        file_bytes = bytearray()
        # 1MB chunks - Balances memory usage (max 1MB in memory) with read performance
        # Optimized for 4-core containers to prevent memory exhaustion
        chunk_size = 1024 * 1024

        while True:
            chunk = await file.read(chunk_size)
            if not chunk:
                break

            file_bytes.extend(chunk)

            # Check size as we read to fail fast
            if len(file_bytes) > MAX_SIZE:
                raise BusinessLogicException(
                    message=f"File size exceeds {MAX_SIZE // (1024*1024)}MB limit. Please use a smaller file or compress the PDF.",
                    request=request,
                )

        # Convert to bytes for consistency with rest of code
        file_bytes = bytes(file_bytes)

        # Validate PDF magic number to prevent file type spoofing
        if len(file_bytes) < 4 or not file_bytes[:4] == b"%PDF":
            raise BusinessLogicException(
                message="Invalid PDF file format. File appears to be corrupted or not a valid PDF.",
                request=request,
            )

        # 4. Extract text using hybrid service
        # Hash filename to avoid logging PHI (filenames may contain patient names)
        import hashlib

        from app.services.pdf_text_extraction_service import (
            EXTRACTION_FAILED_CODE,
            pdf_extraction_service,
        )

        filename_hash = hashlib.sha256(file.filename.encode()).hexdigest()[:16]

        log_endpoint_access(
            logger,
            request,
            current_user.id,
            "lab_result_pdf_ocr_extraction_started",
            message="Starting PDF OCR extraction",
            patient_id=db_lab_result.patient_id,
            lab_result_id=lab_result_id,
            filename_hash=filename_hash,
            file_size=len(file_bytes),
        )

        # OCR can take seconds per page; keep it off the event loop
        result = await run_in_threadpool(
            pdf_extraction_service.extract_text,
            pdf_bytes=file_bytes,
            filename_hash=filename_hash,
        )

        # 5. Log activity for audit trail
        from app.crud.activity_log import activity_log

        ip_address, user_agent = request_audit_fields(request)
        activity_log.log_activity(
            db=db,
            action="pdf_ocr_extraction",
            entity_type=EntityType.LAB_RESULT,
            entity_id=lab_result_id,
            description=f"PDF OCR extraction ({result['method']})",
            user_id=current_user.id,
            patient_id=db_lab_result.patient_id,
            metadata={
                "filename_hash": filename_hash,  # Hashed to protect PHI
                "method": result["method"],
                "page_count": result["page_count"],
                "char_count": result["char_count"],
                "confidence": result["confidence"],
                "success": result["error"] is None,
            },
            ip_address=ip_address,
            user_agent=user_agent,
        )

        if result["error"] is not None:
            raise BusinessLogicException(
                message=result["error"],
                error_code=EXTRACTION_FAILED_CODE,
                request=request,
            )

        # 6. Return result for client-side parsing using standardized schema
        return PDFExtractionResponse(
            status="success",
            extracted_text=result["text"],
            metadata=PDFExtractionMetadata.model_validate(
                {**result, "filename": file.filename}
            ),
        )


register_record_imaging_study_routes(router, "lab-results")
