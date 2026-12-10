"""DICOM files of exported imaging studies: which go into an export ZIP, and where.

A file lands at ``imaging/{study date}_{study name}/{series}/{image number}.dcm``.
Entries hold the keys the export ZIP writer reads for a local attachment.
"""

import zipfile
from typing import Any, Dict, List, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Query, selectinload

from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.core.utils.stored_files import resolve_stored_file
from app.models.imaging import ImagingSeries, ImagingStudy
from app.services.export_zip_paths import ZipPathAllocator

logger = get_logger(__name__, "app")

IMAGING_ROOT = "imaging"
IMAGING_SCOPE = "imaging_studies"


class ImagingExportTooLarge(Exception):
    """The imaging files of an export are over the size limit (both in bytes)."""

    def __init__(self, total_bytes: int, max_bytes: int):
        super().__init__("Imaging files are over the export size limit")
        self.total_bytes = total_bytes
        self.max_bytes = max_bytes


def exports_imaging(scopes: List[str]) -> bool:
    """Whether an export of ``scopes`` lists imaging studies."""
    return "all" in scopes or IMAGING_SCOPE in scopes


def imaging_files_size(studies: Query) -> Tuple[int, int]:
    """(studies with files, their total bytes) among the rows ``studies`` selects."""
    count, size = (
        studies.filter(ImagingStudy.instance_count > 0)
        .with_entities(
            func.count(ImagingStudy.id),
            func.coalesce(func.sum(ImagingStudy.total_size), 0),
        )
        .one()
    )
    return int(count), int(size)


def collect_imaging_files(studies: Query) -> List[Dict[str, Any]]:
    """Stored DICOM files of the ImagingStudy rows ``studies`` selects, newest study first.

    A file missing on disk is still returned, with ``file_path`` None, so the export
    can report it. Entries are stored uncompressed.
    """
    studies = (
        studies.options(
            selectinload(ImagingStudy.series).selectinload(ImagingSeries.instances)
        )
        .order_by(ImagingStudy.study_date.desc().nulls_last(), ImagingStudy.id.desc())
        .all()
    )
    study_paths = ZipPathAllocator(root=IMAGING_ROOT)
    files: List[Dict[str, Any]] = []
    for study in studies:
        label = study.display_name or ""
        study_date = study.study_date.isoformat() if study.study_date else None
        study_folder = study_paths.folder(
            f"{study_date or 'undated'}_{label or IMAGING_SCOPE}"
        )
        series_paths = ZipPathAllocator(root=study_folder)
        for series in study.series:
            series_folder = series_paths.folder(
                "_".join(
                    str(part)
                    for part in (
                        series.series_number,
                        series.modality,
                        series.series_description,
                    )
                    if part not in (None, "")
                )
                or "series"
            )
            for instance in series.instances:
                resolved = resolve_stored_file(instance)
                if not resolved:
                    logger.warning(
                        f"Imaging file not found for instance {instance.id}",
                        extra={
                            LogFields.CATEGORY: "app",
                            LogFields.EVENT: "export_imaging_file_missing",
                            LogFields.RECORD_ID: instance.id,
                        },
                    )
                zip_path = series_paths.file(
                    series_folder, f"{instance.instance_number or instance.id:05d}.dcm"
                )
                files.append(
                    {
                        "scope": IMAGING_SCOPE,
                        "record_label": label,
                        "record_date": study_date,
                        "zip_path": zip_path,
                        "file_path": str(resolved) if resolved else None,
                        "file_name": zip_path.rsplit("/", 1)[-1],
                        "storage_backend": "local",
                        "compress_type": zipfile.ZIP_STORED,
                    }
                )
    return files
