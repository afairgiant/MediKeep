"""
File Management Service for handling file operations including trash management.
"""

import json
import os
import shutil
import threading
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging.config import get_logger
from app.core.utils.datetime_utils import get_utc_now, to_utc
from app.core.logging.constants import LogFields
from app.core.utils.stored_files import resolve_storage_path
from app.models.models import EntityFile, User
from app.services.export_attachments import SOURCE_BY_ENTITY_TYPE

logger = get_logger(__name__, "app")

# Restores check, name and move an entry as one step so requests cannot interleave
_RESTORE_LOCK = threading.Lock()


# File row columns kept in the sidecar and copied back as-is on restore
_SAVED_ROW_FIELDS = (
    "entity_type",
    "entity_id",
    "file_name",
    "file_type",
    "file_size",
    "description",
    "category",
)


class TrashRecordGoneError(Exception):
    """The record a trashed file was attached to no longer exists."""


def _saved_row(file_row: EntityFile) -> Dict[str, Any]:
    saved = {field: getattr(file_row, field) for field in _SAVED_ROW_FIELDS}
    saved["uploaded_at"] = file_row.uploaded_at.isoformat()
    saved["uploaded_by_user_id"] = file_row.uploaded_by_user_id
    saved["file_path"] = file_row.file_path
    return saved


def _saved_rows(metadata: Dict) -> List[Dict[str, Any]]:
    saved_rows = metadata.get("entity_files")
    if not isinstance(saved_rows, list):
        return []
    return [saved for saved in saved_rows if isinstance(saved, dict)]


def _parent_exists(db: Session, saved: Dict[str, Any]) -> bool:
    source = SOURCE_BY_ENTITY_TYPE.get(saved.get("entity_type"))
    return (
        source is not None and db.get(source.model, saved.get("entity_id")) is not None
    )


def _record_gone(db: Session, saved_rows: List[Dict[str, Any]]) -> bool:
    """True when a record the saved rows belong to no longer exists."""
    return not all(_parent_exists(db, saved) for saved in saved_rows)


def _surviving_row(db: Session, saved: Dict[str, Any]) -> Optional[EntityFile]:
    """The saved row if it was never deleted (its delete failed to commit), else None."""
    stored = resolve_storage_path(saved.get("file_path"))
    if stored is None:
        return None
    rows = db.query(EntityFile).filter(
        EntityFile.entity_type == saved.get("entity_type"),
        EntityFile.entity_id == saved.get("entity_id"),
    )
    # Compared resolved, as paths_in_use does, so relative and absolute spellings match
    return next(
        (row for row in rows if resolve_storage_path(row.file_path) == stored), None
    )


def _rebuilt_row(db: Session, saved: Dict[str, Any], restored: Path) -> EntityFile:
    stored_path = saved.get("file_path")
    # Keep the path as originally stored unless the restore had to rename the file
    if resolve_storage_path(stored_path) != restored:
        stored_path = str(restored)
    uploader_id = saved.get("uploaded_by_user_id")
    # The uploader may have been deleted since; the column would have been nulled
    if uploader_id is not None and db.get(User, uploader_id) is None:
        uploader_id = None
    return EntityFile(
        **{field: saved.get(field) for field in _SAVED_ROW_FIELDS},
        uploaded_by_user_id=uploader_id,
        uploaded_at=datetime.fromisoformat(saved["uploaded_at"]),
        file_path=stored_path,
        storage_backend="local",
    )


def _reattach(
    db: Session,
    saved_rows: List[Dict[str, Any]],
    restored: Path,
    trash_file: Path,
) -> int:
    """Attach ``restored`` to its saved rows and return how many rows it is attached to.

    Rows that still exist count without being recreated. On failure the file is moved
    back to trash.
    """
    try:
        rows = []
        for saved in saved_rows:
            survivor = _surviving_row(db, saved)
            if survivor is None:
                rows.append(_rebuilt_row(db, saved, restored))
            elif resolve_storage_path(survivor.file_path) != restored:
                # The restore renamed the file, so the surviving row must follow it
                survivor.file_path = str(restored)
        db.add_all(rows)
        db.commit()
    except Exception as error:
        db.rollback()
        try:
            # A restored file with no row is unreachable, so keep it restorable instead
            shutil.move(str(restored), str(trash_file))
        except OSError as move_error:
            # Name where the file is, so it can be found without a trash entry
            raise RuntimeError(
                f"Could not reattach the restored file ({type(error).__name__}) or "
                f"move it back to trash ({type(move_error).__name__}); it is at "
                f"{restored}"
            ) from error
        raise RuntimeError(
            f"Could not reattach the restored file: {type(error).__name__}"
        ) from error
    if rows:
        logger.info(
            "Trashed file reattached to its record",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "trash_file_reattached",
                LogFields.RECORD_ID: [row.id for row in rows],
            },
        )
    return len(saved_rows)


def _metadata_path(trash_path: Path) -> Path:
    """Recovery metadata stored beside a trashed file or directory."""
    return trash_path.with_suffix(trash_path.suffix + ".meta")


def _read_metadata(trash_path: Path) -> Dict:
    metadata_path = _metadata_path(trash_path)
    if not metadata_path.exists():
        return {}
    try:
        with open(metadata_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _unused_restore_path(destination: Path, is_dir: bool) -> Path:
    """``destination``, or a ``_restored_N`` variant of it that does not exist yet."""
    if not destination.exists():
        return destination
    # Directory names (DICOM UIDs) contain dots that are not extensions
    name_parts = [destination.name] if is_dir else destination.name.rsplit(".", 1)
    suffix = f".{name_parts[1]}" if len(name_parts) == 2 else ""
    counter = 1
    while True:
        candidate = destination.parent / f"{name_parts[0]}_restored_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def _write_metadata(trash_path: Path, source: Path, reason: Optional[str], **extra):
    """Write the recovery metadata of a trashed entry and return it."""
    metadata = {
        "original_path": str(source),
        "deleted_at": get_utc_now().isoformat(),
        "reason": reason or "User deletion",
        "trash_path": str(trash_path),
        **extra,
    }
    with open(_metadata_path(trash_path), "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
    return metadata


def _undo_move_to_trash(trash_path: Path, source: Path) -> None:
    """Move an entry back out of trash after its metadata could not be written.

    Without its sidecar the entry could be neither listed nor restored, and its
    record would point to a missing path. The entry moves back first, so failing
    to remove a partial sidecar cannot leave it in trash.
    """
    shutil.move(str(trash_path), str(source))
    with suppress(OSError):
        _metadata_path(trash_path).unlink(missing_ok=True)


TRASH_DAY_FORMAT = "%Y-%m-%d"


def _is_day_folder_name(name: str) -> bool:
    try:
        datetime.strptime(name, TRASH_DAY_FORMAT)
    except ValueError:
        return False
    return True


def _tree_size(directory: Path) -> int:
    return sum(p.stat().st_size for p in directory.rglob("*") if p.is_file())


_NEVER = datetime.min.replace(tzinfo=timezone.utc)


def _deleted_at_instant(entry: dict) -> datetime:
    """When an entry was deleted. Older metadata files hold local time with no offset."""
    try:
        return to_utc(datetime.fromisoformat(entry["deleted_at"]))
    except (KeyError, TypeError, ValueError):
        return _NEVER


def _deleted_at_text(metadata: dict) -> str:
    """When it was deleted, always with a zone so a browser cannot misread it."""
    instant = _deleted_at_instant(metadata)
    return "Unknown" if instant == _NEVER else instant.isoformat()


def _trash_entry(
    path: Path, metadata: Dict, size_bytes: int, db: Session
) -> Dict[str, Any]:
    saved_rows = _saved_rows(metadata)
    return {
        "filename": path.name,
        "trash_path": str(path),
        "original_path": metadata.get("original_path", "Unknown"),
        "deleted_at": _deleted_at_text(metadata),
        "reason": metadata.get("reason", "Unknown"),
        "size_bytes": size_bytes,
        "entity_type": saved_rows[0].get("entity_type") if saved_rows else None,
        "record_deleted": _record_gone(db, saved_rows),
    }


class FileManagementService:
    """Service for managing file operations including trash functionality."""

    # Read on use so these always match what resolve_storage_path accepts
    @property
    def uploads_dir(self) -> Path:
        return Path(settings.UPLOAD_DIR)

    @property
    def trash_dir(self) -> Path:
        return Path(settings.TRASH_DIR)

    def _daily_trash_dir(self) -> Path:
        daily_trash_dir = self.trash_dir / datetime.now().strftime(TRASH_DAY_FORMAT)
        daily_trash_dir.mkdir(parents=True, exist_ok=True)
        return daily_trash_dir

    def resolve_trash_entry(self, trash_path: str) -> Path:
        """Resolved path of one trashed file or directory inside TRASH_DIR.

        Raises:
            ValueError: outside the trash, the trash root itself, or a directory that
                was not trashed as one entry (such as a day folder).
            FileNotFoundError: nothing exists at the path.
        """
        trash_root = os.path.realpath(self.trash_dir)
        try:
            real_path = os.path.realpath(trash_path)
        except (OSError, ValueError) as exc:
            raise ValueError(f"Invalid trash path: {trash_path}") from exc
        # The separator rejects the root itself and siblings such as trash_old
        if not real_path.startswith(trash_root + os.sep):
            raise ValueError(f"Invalid trash path: {trash_path}")
        resolved = Path(real_path)
        if not resolved.exists():
            raise FileNotFoundError(f"File not found in trash: {trash_path}")
        if resolved.is_dir() and not self.is_trashed_directory(resolved):
            raise ValueError(f"Invalid trash path: {trash_path}")
        return resolved

    def permanently_delete_from_trash(self, trash_path: str) -> None:
        """Delete one trashed file or directory and its metadata for good.

        Raises the same errors as resolve_trash_entry.
        """
        trash_entry = self.resolve_trash_entry(trash_path)
        if trash_entry.is_dir():
            shutil.rmtree(trash_entry)
        else:
            trash_entry.unlink()
        _metadata_path(trash_entry).unlink(missing_ok=True)

    def move_to_trash(
        self,
        file_path: str,
        reason: Optional[str] = None,
        entity_files: Sequence[EntityFile] = (),
    ) -> Dict[str, str]:
        """
        Move a file to trash directory instead of deleting it permanently.

        Args:
            file_path: Path to the file to be moved to trash
            reason: Optional reason for deletion
            entity_files: File rows being deleted with the file; restore recreates them

        Returns:
            Dictionary with trash operation details
        """
        try:
            source_path = resolve_storage_path(file_path)
            if source_path is None:
                raise ValueError("File is outside the storage directories")

            if not source_path.is_file():
                raise FileNotFoundError(f"File not found: {file_path}")

            daily_trash_dir = self._daily_trash_dir()

            # Generate unique filename in trash (handle duplicates)
            original_name = source_path.name
            trash_path = daily_trash_dir / original_name
            counter = 1

            while trash_path.exists():
                name_parts = original_name.rsplit(".", 1)
                if len(name_parts) == 2:
                    name, ext = name_parts
                    trash_path = daily_trash_dir / f"{name}_{counter}.{ext}"
                else:
                    trash_path = daily_trash_dir / f"{original_name}_{counter}"
                counter += 1

            # Move file to trash
            saved_rows = [_saved_row(file_row) for file_row in entity_files]
            shutil.move(str(source_path), str(trash_path))
            try:
                metadata = _write_metadata(
                    trash_path, source_path, reason, entity_files=saved_rows
                )
            except OSError:
                _undo_move_to_trash(trash_path, source_path)
                raise

            logger.info(f"File moved to trash: {file_path} -> {trash_path}")

            return {
                "status": "success",
                "original_path": str(source_path),
                "trash_path": str(trash_path),
                "deleted_at": metadata["deleted_at"],
            }

        except Exception as e:
            error_msg = f"Failed to move file to trash: {str(e)}"
            logger.error(error_msg)
            raise Exception(error_msg)

    def move_directory_to_trash(
        self, directory: str, trash_name: str, reason: Optional[str] = None
    ) -> Path:
        """Move a whole directory into today's trash folder as ``trash_name``.

        The trash keeps it as one entry: listed, restored and permanently deleted as a
        unit. ``trash_name`` must be a plain name, not a path.

        Raises:
            ValueError: the directory is outside storage, or the name is not plain.
            FileNotFoundError: the directory does not exist.
        """
        source = resolve_storage_path(directory)
        if source is None:
            raise ValueError("Directory is outside the storage directories")
        if not source.is_dir():
            raise FileNotFoundError("Directory not found")
        if Path(trash_name).name != trash_name or trash_name in ("", ".", ".."):
            raise ValueError("Trash name must be a plain name")

        daily_trash_dir = self._daily_trash_dir()
        trash_path = daily_trash_dir / trash_name
        counter = 1
        while trash_path.exists() or _metadata_path(trash_path).exists():
            trash_path = daily_trash_dir / f"{trash_name}_{counter}"
            counter += 1

        # Measured once here so listing the trash need not walk every file
        size_bytes = _tree_size(source)
        shutil.move(str(source), str(trash_path))
        try:
            _write_metadata(
                trash_path, source, reason, is_directory=True, size_bytes=size_bytes
            )
        except OSError:
            _undo_move_to_trash(trash_path, source)
            raise
        return trash_path

    def is_trashed_directory(self, path: Path) -> bool:
        """True for a directory that move_directory_to_trash put in the trash."""
        return path.is_dir() and bool(_read_metadata(path).get("is_directory"))

    def restore_from_trash(
        self, db: Session, trash_path: str, restore_path: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Restore a file from trash to its original location or specified path.

        File rows saved when the file was trashed are recreated, or repointed if they
        survived, at the restored path, and committed.

        Args:
            db: Session the recreated file rows are committed in
            trash_path: Path to the file in trash
            restore_path: Optional custom restore path

        Returns:
            status, trash_path, restored_path, and reattached (rows the file is
            attached to, recreated or surviving)

        Raises:
            ValueError: ``restore_path`` is outside storage or inside trash, or as
                resolve_trash_entry.
            FileNotFoundError: as resolve_trash_entry.
            TrashRecordGoneError: a record the file was attached to was deleted; the
                entry stays in trash.
            RuntimeError: the entry could not be moved out of trash, or its rows could
                not be saved (the entry is moved back).
        """
        # Resolving inside the lock makes a concurrent restore of one entry a 404
        with _RESTORE_LOCK:
            trash_file = self.resolve_trash_entry(trash_path)
            metadata = _read_metadata(trash_file)
            original_path = metadata.get("original_path")
            saved_rows = _saved_rows(metadata)
            if _record_gone(db, saved_rows):
                raise TrashRecordGoneError(
                    "The record this file was attached to has been deleted, so the "
                    "file cannot be reattached."
                )

            if restore_path:
                destination = self._restore_destination(restore_path)
                if destination is None:
                    raise ValueError(
                        f"Invalid restore path: {restore_path}. Files can only be "
                        "restored to the uploads directory, outside trash."
                    )
            else:
                destination = (
                    self._restore_destination(original_path)
                    or self.uploads_dir / trash_file.name
                )

            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination = _unused_restore_path(destination, trash_file.is_dir())
                shutil.move(str(trash_file), str(destination))
            except OSError as error:
                # A failed move is a server fault, not a missing or invalid trash entry
                raise RuntimeError(
                    f"Could not move the entry out of trash: {type(error).__name__} "
                    f"(errno {error.errno})"
                ) from error

            reattached = _reattach(db, saved_rows, destination, trash_file)

        try:
            _metadata_path(trash_file).unlink(missing_ok=True)
        except OSError as error:
            # The entry is already restored; a leftover sidecar is never listed
            logger.warning(
                "Trash sidecar left after restore",
                extra={
                    LogFields.CATEGORY: "app",
                    LogFields.EVENT: "trash_sidecar_cleanup_failed",
                    LogFields.ERROR: type(error).__name__,
                },
            )

        logger.info(
            "Trash entry restored",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "trash_entry_restored",
            },
        )

        return {
            "status": "success",
            "trash_path": str(trash_file),
            "restored_path": str(destination),
            "reattached": reattached,
        }

    def _restore_destination(self, path: Optional[str]) -> Optional[Path]:
        """``path`` resolved strictly inside UPLOAD_DIR and outside trash, else None."""
        if not path:
            return None
        try:
            real_path = os.path.realpath(path)
        except (OSError, ValueError):
            return None
        # realpath plus a separator-terminated prefix is the check CodeQL recognises
        upload_root = os.path.realpath(self.uploads_dir) + os.sep
        trash_root = os.path.realpath(self.trash_dir)
        if not real_path.startswith(upload_root):
            return None
        if real_path == trash_root or real_path.startswith(trash_root + os.sep):
            return None
        return Path(real_path)

    def cleanup_old_trash(self) -> Dict[str, int]:
        """
        Clean up old files from trash directory based on retention policy.

        Returns:
            Dictionary with cleanup statistics
        """
        try:
            if not self.trash_dir.exists():
                return {"deleted_files": 0, "deleted_dirs": 0}

            cutoff_date = datetime.now() - timedelta(days=settings.TRASH_RETENTION_DAYS)
            deleted_files = 0
            deleted_dirs = 0

            for entry in list(self.trash_dir.iterdir()):
                if not entry.is_dir() or not _is_day_folder_name(entry.name):
                    continue
                # The folder date is the trash date; moved files keep their old mtimes
                if datetime.strptime(entry.name, TRASH_DAY_FORMAT) < cutoff_date:
                    deleted_files += sum(1 for p in entry.rglob("*") if p.is_file())
                    shutil.rmtree(entry)
                    deleted_dirs += 1
                    logger.info(f"Deleted old trash directory: {entry}")

            # Files outside day folders have no trash date, so their own age decides
            for root, dirs, files in os.walk(self.trash_dir, topdown=True):
                root_path = Path(root)
                if root_path == self.trash_dir:
                    dirs[:] = [d for d in dirs if not _is_day_folder_name(d)]

                for file in files:
                    file_path = root_path / file
                    if file_path.stat().st_mtime < cutoff_date.timestamp():
                        file_path.unlink()
                        deleted_files += 1
                        logger.info(f"Deleted old trash file: {file_path}")

            logger.info(
                f"Trash cleanup completed: {deleted_files} files, {deleted_dirs} directories deleted"
            )

            return {"deleted_files": deleted_files, "deleted_dirs": deleted_dirs}

        except Exception as e:
            error_msg = f"Failed to cleanup trash: {str(e)}"
            logger.error(error_msg)
            raise Exception(error_msg)

    def list_trash_contents(self, db: Session) -> List[Dict[str, Any]]:
        """
        List all files currently in trash with their metadata.

        Args:
            db: Session used to check whether each file's record still exists

        Returns:
            List of dictionaries containing trash file information
        """
        try:
            if not self.trash_dir.exists():
                return []

            trash_contents = []

            for root, dirs, files in os.walk(self.trash_dir):
                root_path = Path(root)
                # A trashed directory is one entry; its contents are not listed
                for name in list(dirs):
                    dir_path = root_path / name
                    metadata = _read_metadata(dir_path)
                    if not metadata.get("is_directory"):
                        continue
                    dirs.remove(name)
                    size_bytes = metadata.get("size_bytes")
                    if size_bytes is None:
                        size_bytes = _tree_size(dir_path)
                    trash_contents.append(
                        _trash_entry(dir_path, metadata, size_bytes, db)
                    )

                for file in files:
                    if file.endswith(".meta"):
                        continue  # Skip metadata files

                    file_path = root_path / file
                    trash_contents.append(
                        _trash_entry(
                            file_path,
                            _read_metadata(file_path),
                            file_path.stat().st_size,
                            db,
                        )
                    )

            return sorted(trash_contents, key=_deleted_at_instant, reverse=True)

        except Exception as e:
            error_msg = f"Failed to list trash contents: {str(e)}"
            logger.error(error_msg)
            raise Exception(error_msg)


# Create instance of the service
file_management_service = FileManagementService()
