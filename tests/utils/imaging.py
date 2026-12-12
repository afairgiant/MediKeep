"""Imaging study factories for tests."""

from datetime import date
from typing import Iterable, Tuple

from sqlalchemy.orm import Session

from app.models.imaging import ImagingInstance, ImagingSeries, ImagingStudy
from app.services.imaging_storage import study_directory

DICOM_BYTES = b"\x00" * 128 + b"DICM" + b"\x01\x02\x03"


def create_imaging_study(
    db: Session, patient_id: int, uid: str = "1.2.3", **overrides
) -> ImagingStudy:
    """A committed CT chest study; keyword arguments override its columns."""
    fields = {
        "patient_id": patient_id,
        "study_instance_uid": uid,
        "study_date": date(2026, 5, 1),
        "modalities": ["CT", "SR"],
        "study_description": "CT CHEST",
        "body_part": "CHEST",
        "institution_name": "City Hospital",
        "series_count": 2,
        "instance_count": 40,
        "total_size": 0,
    }
    fields.update(overrides)
    study = ImagingStudy(**fields)
    db.add(study)
    db.commit()
    return study


def add_stored_series(
    db: Session,
    study: ImagingStudy,
    series_specs: Iterable[Tuple[int, int]],
    data: bytes = DICOM_BYTES,
) -> None:
    """Give a flushed study CT series with files on disk, and count them on the study.

    ``series_specs`` is (series_number, image_count) pairs; images are added in
    descending number. Does not commit.
    """
    directory = study_directory(study.patient_id, study.study_instance_uid)
    study.series_count = study.instance_count = study.total_size = 0
    for series_number, image_count in series_specs:
        series_uid = f"{study.study_instance_uid}.{series_number}"
        series = ImagingSeries(
            study_id=study.id,
            series_instance_uid=series_uid,
            modality="CT",
            series_number=series_number,
            instance_count=image_count,
        )
        db.add(series)
        db.flush()
        (directory / series_uid).mkdir(parents=True, exist_ok=True)
        for number in range(image_count, 0, -1):
            sop_uid = f"{series_uid}.{number}"
            path = directory / series_uid / f"{sop_uid}.dcm"
            path.write_bytes(data)
            db.add(
                ImagingInstance(
                    series_id=series.id,
                    sop_instance_uid=sop_uid,
                    instance_number=number,
                    file_path=str(path),
                    file_size=len(data),
                    rows=512,
                    cols=512,
                )
            )
        study.series_count += 1
        study.instance_count += image_count
        study.total_size += image_count * len(data)
