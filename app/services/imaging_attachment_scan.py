"""Finds a patient's attachments that look like DICOM files or imaging archives."""

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.utils.stored_files import resolve_stored_file
from app.models.models import EntityFile, ImagingStudy
from app.services.export_attachments import SOURCE_BY_ENTITY_TYPE
from app.services.generic_entity_file_service import (
    FILE_ENTITY_SOURCES,
    entity_files_of_records,
)
from app.services.imaging_import_service import (
    ARCHIVE_EXTENSION,
    IMPORT_FILE_EXTENSIONS,
    archive_may_hold_dicom,
)


@dataclass
class AttachmentCandidate:
    file_id: int
    file_name: str
    file_size: Optional[int]
    uploaded_at: datetime
    entity_type: str
    record_type: str
    record_id: int
    record_name: str
    record_date: Optional[date]
    imported: bool


def find_attachment_candidates(
    db: Session, patient_id: int
) -> List[AttachmentCandidate]:
    """The patient's .dcm, .dicom and .zip attachments, newest first.

    Archives stored locally are opened and left out unless they seem to hold DICOM
    files; those in Paperless or Papra are listed by name alone. ``imported`` marks
    attachments a study was already imported from.
    """
    name = func.lower(EntityFile.file_name)
    files = entity_files_of_records(
        db,
        FILE_ENTITY_SOURCES,
        lambda model: model.patient_id == patient_id,
        or_(*(name.like(f"%{extension}") for extension in IMPORT_FILE_EXTENSIONS)),
    )
    files = [file_record for file_record in files if _may_hold_dicom(file_record)]
    if not files:
        return []

    imported = _imported_file_ids(db, [file_record.id for file_record in files])
    records = _records(db, files)
    candidates = []
    for file_record in files:
        source = SOURCE_BY_ENTITY_TYPE[file_record.entity_type]
        record = records.get((file_record.entity_type, file_record.entity_id))
        candidates.append(
            AttachmentCandidate(
                file_id=file_record.id,
                file_name=file_record.file_name,
                file_size=file_record.file_size,
                uploaded_at=file_record.uploaded_at,
                entity_type=file_record.entity_type,
                record_type=source.scope,
                record_id=file_record.entity_id,
                record_name=source.record_label(record) if record else "",
                record_date=source.record_date(record) if record else None,
                imported=file_record.id in imported,
            )
        )
    candidates.sort(key=lambda candidate: candidate.uploaded_at, reverse=True)
    return candidates


def _may_hold_dicom(file_record: EntityFile) -> bool:
    if Path(file_record.file_name).suffix.lower() != ARCHIVE_EXTENSION:
        return True
    if file_record.storage_backend != "local":
        return True
    stored = resolve_stored_file(file_record)
    # A missing file is still listed, so its import can say what went wrong
    return stored is None or archive_may_hold_dicom(stored)


def _imported_file_ids(db: Session, file_ids: List[int]) -> Set[int]:
    return {
        file_id
        for (file_id,) in db.query(ImagingStudy.source_file_id)
        .filter(ImagingStudy.source_file_id.in_(file_ids))
        .distinct()
    }


def _records(db: Session, files: List[EntityFile]) -> Dict[Tuple[str, int], object]:
    """Each file's record, keyed by (entity type, record id)."""
    ids_by_type: Dict[str, Set[int]] = {}
    for file_record in files:
        ids_by_type.setdefault(file_record.entity_type, set()).add(
            file_record.entity_id
        )
    records: Dict[Tuple[str, int], object] = {}
    for entity_type, record_ids in ids_by_type.items():
        source = SOURCE_BY_ENTITY_TYPE[entity_type]
        for record in db.query(source.model).filter(source.model.id.in_(record_ids)):
            records[(entity_type, record.id)] = record
    return records
