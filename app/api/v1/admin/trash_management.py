"""
Admin API endpoints for trash management.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin_user, get_db
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.models.models import User
from app.services.file_management_service import (
    TrashRecordGoneError,
    file_management_service,
)

router = APIRouter()
logger = get_logger(__name__, "app")


class TrashRestoreRequest(BaseModel):
    trash_path: str
    restore_path: Optional[str] = None


def _log_trash_failure(event: str, user: User, error: Exception) -> None:
    """Log a failed trash operation so the HTTP response can stay generic."""
    logger.error(
        "Trash operation failed",
        extra={
            LogFields.CATEGORY: "app",
            LogFields.EVENT: event,
            LogFields.USER_ID: user.id,
            LogFields.ERROR: str(error),
        },
    )


@router.get("/trash/", response_model=List[Dict])
def list_trash_contents(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
) -> List[Dict]:
    """
    List all files currently in trash.
    """
    try:
        return file_management_service.list_trash_contents(db)
    except Exception as e:
        _log_trash_failure("trash_list_failed", current_user, e)
        raise HTTPException(status_code=500, detail="Failed to list trash contents")


@router.post("/trash/cleanup")
async def cleanup_old_trash(
    current_user: User = Depends(get_current_admin_user),
) -> Dict[str, int]:
    """
    Clean up old files from trash based on retention policy.
    """
    try:
        return file_management_service.cleanup_old_trash()
    except Exception as e:
        _log_trash_failure("trash_cleanup_failed", current_user, e)
        raise HTTPException(status_code=500, detail="Failed to clean up trash")


@router.post("/trash/restore")
def restore_file_from_trash(
    request: TrashRestoreRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
) -> Dict[str, Any]:
    """
    Restore a file from trash to its original location or specified path, and
    reattach it to the record it was deleted from.
    """
    try:
        return file_management_service.restore_from_trash(
            db, request.trash_path, request.restore_path
        )
    except TrashRecordGoneError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="File not found in trash")
    except Exception as e:
        _log_trash_failure("trash_restore_failed", current_user, e)
        raise HTTPException(status_code=500, detail="Failed to restore file from trash")


@router.delete("/trash/permanently-delete")
def permanently_delete_from_trash(
    trash_path: str,
    current_user: User = Depends(get_current_admin_user),
) -> Dict[str, str]:
    """
    Permanently delete a file, or a directory trashed as one entry (cannot be recovered).
    """
    try:
        file_management_service.permanently_delete_from_trash(trash_path)
        return {
            "status": "success",
            "message": f"File permanently deleted: {trash_path}",
        }
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="File not found in trash")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        _log_trash_failure("trash_permanent_delete_failed", current_user, e)
        raise HTTPException(
            status_code=500, detail="Failed to permanently delete file from trash"
        )
