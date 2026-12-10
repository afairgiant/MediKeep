"""Imaging study factories for tests."""

from datetime import date

from sqlalchemy.orm import Session

from app.models.imaging import ImagingStudy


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
