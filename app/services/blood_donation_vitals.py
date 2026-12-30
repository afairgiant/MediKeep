"""Keep a blood donation's blood pressure and temperature in Vitals.

A donation holds at most one linked Vitals reading (``Vitals.blood_donation_id``),
changed only through the donation. Readings entered by hand are never linked,
changed or overwritten: a measurement that one of them already records for the
donation's day is left out of the linked reading instead.
"""

from datetime import date, datetime, time, timedelta
from typing import Optional, Tuple

from sqlalchemy.orm import Query, Session

from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.core.utils.datetime_utils import (
    facility_day_start_utc,
    get_facility_timezone,
)
from app.models.models import BloodDonation, Vitals

logger = get_logger(__name__, "app")

# The limits of VitalsCreate; a donation's own limits are the same. Values stored
# before the donation limits existed may fall outside them.
SYSTOLIC_RANGE = (60, 250)
DIASTOLIC_RANGE = (30, 150)
TEMPERATURE_RANGE = (80.0, 115.0)

# A donation has a date but no time of day. Noon is on that day in every zone.
READING_TIME = time(12, 0)


def reading_time(donation_date: date) -> datetime:
    """When a donation's reading is recorded: noon on its date in the facility zone."""
    return datetime.combine(donation_date, READING_TIME, tzinfo=get_facility_timezone())


def _within(value: Optional[float], limits: Tuple[float, float]) -> Optional[float]:
    """The value, or None when it is empty or outside the limits."""
    if value is None or not limits[0] <= value <= limits[1]:
        return None
    return value


def _hand_entered_that_day(db: Session, patient_id: int, day: date) -> Query:
    """Readings of the patient that are not linked to a donation, on a facility day."""
    return db.query(Vitals.id).filter(
        Vitals.patient_id == patient_id,
        Vitals.blood_donation_id.is_(None),
        Vitals.recorded_date >= facility_day_start_utc(day),
        Vitals.recorded_date < facility_day_start_utc(day + timedelta(days=1)),
    )


def _blood_pressure_recorded(
    db: Session,
    patient_id: int,
    day: date,
    systolic: Optional[int],
    diastolic: Optional[int],
) -> bool:
    """Whether a reading entered by hand holds this blood pressure on the day.

    ``== None`` compares as IS NULL, so an empty value matches only an empty one.
    """
    query = _hand_entered_that_day(db, patient_id, day).filter(
        Vitals.systolic_bp == systolic,
        Vitals.diastolic_bp == diastolic,
    )
    return db.query(query.exists()).scalar()


def _temperature_recorded(
    db: Session, patient_id: int, day: date, temperature: float
) -> bool:
    """Whether a reading entered by hand holds this temperature on the day."""
    query = _hand_entered_that_day(db, patient_id, day).filter(
        Vitals.temperature == temperature
    )
    return db.query(query.exists()).scalar()


def sync_donation_reading(db: Session, donation: BloodDonation) -> Optional[Vitals]:
    """Bring the donation's linked reading in step with the donation.

    Flushes but never commits, so the caller saves the donation and its reading
    together. Returns the linked reading, or None when the donation has none.
    """
    # A new donation has no id until it is flushed
    db.flush()
    # Another request may have saved the donation after it was loaded. Read its
    # current values, and hold its row so that request finishes first.
    db.refresh(donation, with_for_update=True)

    systolic = _within(donation.systolic_bp, SYSTOLIC_RANGE)
    diastolic = _within(donation.diastolic_bp, DIASTOLIC_RANGE)
    temperature = _within(donation.temperature, TEMPERATURE_RANGE)
    has_blood_pressure = systolic is not None or diastolic is not None

    linked = (
        db.query(Vitals).filter(Vitals.blood_donation_id == donation.id).one_or_none()
    )
    reading = linked or Vitals(
        patient_id=donation.patient_id, blood_donation_id=donation.id
    )

    # A measurement the reading holds already is kept in step; one it does not hold
    # is added unless a reading entered by hand records it that day.
    holds_blood_pressure = (
        reading.systolic_bp is not None or reading.diastolic_bp is not None
    )
    if holds_blood_pressure or (
        has_blood_pressure
        and not _blood_pressure_recorded(
            db, donation.patient_id, donation.donation_date, systolic, diastolic
        )
    ):
        reading.systolic_bp = systolic
        reading.diastolic_bp = diastolic

    if reading.temperature is not None or (
        temperature is not None
        and not _temperature_recorded(
            db, donation.patient_id, donation.donation_date, temperature
        )
    ):
        reading.temperature = temperature

    holds_anything = any(
        value is not None
        for value in (reading.systolic_bp, reading.diastolic_bp, reading.temperature)
    )

    if not holds_anything:
        if linked is not None:
            db.delete(linked)
            db.flush()
            _log(donation, "blood_donation_vitals_removed")
        return None

    reading.patient_id = donation.patient_id
    reading.recorded_date = reading_time(donation.donation_date)
    if linked is None:
        db.add(reading)
    db.flush()
    _log(
        donation,
        "blood_donation_vitals_synced" if linked else "blood_donation_vitals_added",
    )
    return reading


def _log(donation: BloodDonation, event: str) -> None:
    """Log what happened to the donation's reading; ids only, never the values."""
    logger.info(
        event,
        extra={
            LogFields.CATEGORY: "app",
            LogFields.EVENT: event,
            LogFields.MODEL: "BloodDonation",
            LogFields.RECORD_ID: donation.id,
            LogFields.PATIENT_ID: donation.patient_id,
        },
    )
