from bisect import bisect_right
from datetime import datetime, timedelta
from typing import List, Optional, Sequence, Set, Tuple

from dateutil.relativedelta import relativedelta
from sqlalchemy import asc, desc, func, inspect
from sqlalchemy.orm import Query, Session, joinedload

from app.core.http.error_handling import ConflictException
from app.core.utils.datetime_utils import (
    facility_date,
    facility_day_start_utc,
    facility_next_day_start_utc,
    get_utc_now,
)
from app.crud.base import CRUDBase
from app.models.models import Patient, Vitals
from app.schemas.vitals import (
    BMI_MAX,
    BMI_MIN,
    HEIGHT_MAX,
    HEIGHT_MIN,
    VitalsCreate,
    VitalsUpdate,
)

# A younger patient is still growing, so another day's height says little
BMI_HEIGHT_ESTIMATE_MIN_AGE = 18

# Valid vital types for filtering
VALID_VITAL_TYPES = {
    "blood_pressure",
    "heart_rate",
    "temperature",
    "weight",
    "oxygen_saturation",
    "blood_glucose",
    "a1c",
}

# Mapping of vital type to the column(s) that must be non-null
VITAL_TYPE_COLUMNS = {
    "blood_pressure": [Vitals.systolic_bp, Vitals.diastolic_bp],
    "heart_rate": [Vitals.heart_rate],
    "temperature": [Vitals.temperature],
    "weight": [Vitals.weight],
    "oxygen_saturation": [Vitals.oxygen_saturation],
    "blood_glucose": [Vitals.blood_glucose],
    "a1c": [Vitals.a1c],
}


def _validate_vital_type(vital_type: str) -> None:
    """Validate that vital_type is a known type."""
    if vital_type not in VALID_VITAL_TYPES:
        raise ValueError(
            f"Invalid vital_type '{vital_type}'. "
            f"Must be one of: {', '.join(sorted(VALID_VITAL_TYPES))}"
        )


def _apply_vital_type_filter(query: Query, vital_type: str) -> Query:
    """
    Apply column filters for a specific vital type.

    Assumes vital_type has already been validated by _validate_vital_type().
    """
    columns = VITAL_TYPE_COLUMNS.get(vital_type)
    if columns is None:
        raise ValueError(
            f"Unknown vital_type '{vital_type}' - call _validate_vital_type first"
        )
    for column in columns:
        query = query.filter(column.isnot(None))
    return query


def derive_bmi(
    weight_lbs: Optional[float], height_inches: Optional[float]
) -> Optional[float]:
    """BMI from weight in pounds and height in inches, rounded to one decimal.

    Returns None when either value is missing or not positive, or when the
    result falls outside the BMI range the vitals schema accepts.
    """
    if weight_lbs is None or height_inches is None:
        return None
    if weight_lbs <= 0 or height_inches <= 0:
        return None
    try:
        bmi = round((weight_lbs / (height_inches**2)) * 703, 1)
    except (ZeroDivisionError, OverflowError):
        return None
    return bmi if BMI_MIN <= bmi <= BMI_MAX else None


def ensure_not_donation_reading(reading: Vitals) -> None:
    """Refuse a change to a reading that belongs to a blood donation.

    Such a reading is changed only through its donation, so the two cannot disagree.

    Raises:
        ConflictException: the reading is linked to a blood donation (409)
    """
    if reading.blood_donation_id is not None:
        raise ConflictException(
            message="This reading comes from a blood donation",
            description=(
                "Change or delete it by editing the blood donation it comes from."
            ),
        )


class CRUDVitals(CRUDBase[Vitals, VitalsCreate, VitalsUpdate]):
    """
    CRUD operations for Vitals model.

    Provides specialized methods for vitals management including
    patient-specific queries, date range filtering, and statistics.
    """

    def __init__(self):
        # Store recorded_date in UTC for consistency.
        # Frontend sends UTC via toISOString(), backend stores as UTC,
        # frontend converts back to local for display.
        super().__init__(Vitals, timezone_fields=["recorded_date"])

    def update(self, db: Session, *, db_obj: Vitals, obj_in) -> Vitals:
        """Update a reading, unless it belongs to a blood donation.

        Any ``bmi`` in ``obj_in`` is ignored.
        """
        # Concurrent edits to different measurements must not leave BMI stale
        db.refresh(db_obj, with_for_update=True)
        ensure_not_donation_reading(db_obj)
        if isinstance(obj_in, dict):
            obj_in = {key: value for key, value in obj_in.items() if key != "bmi"}
        return super().update(db, db_obj=db_obj, obj_in=obj_in)

    def _before_commit(self, db: Session, db_obj: Vitals) -> None:
        state = inspect(db_obj)
        measurements_changed = any(
            state.attrs[field].history.has_changes() for field in ("weight", "height")
        )
        # A legacy BMI saved without both measurements is kept until they change
        if measurements_changed or (
            db_obj.weight is not None and db_obj.height is not None
        ):
            db_obj.bmi = derive_bmi(db_obj.weight, db_obj.height)

    def attach_bmi_heights(self, db: Session, readings: Sequence[Vitals]) -> None:
        """Set ``bmi_height`` on each reading: the height in inches its BMI uses.

        That is the reading's own height, else the latest plausible one recorded up
        to the end of its day, else the profile height, else None. It is never saved.
        Until the patient is an adult, only a height from the same day is used, and
        those heights are not carried into adult readings.

        All readings must belong to the same patient.
        """
        missing = []
        for reading in readings:
            has_height = reading.height is not None and reading.height > 0
            reading.bmi_height = reading.height if has_height else None
            if not has_height:
                missing.append(reading)
        if not missing:
            return

        patient_id = missing[0].patient_id
        last_day = max(facility_date(r.recorded_date) for r in missing)
        recorded = (
            db.query(Vitals.id, Vitals.recorded_date, Vitals.height)
            .filter(
                Vitals.patient_id == patient_id,
                Vitals.height.between(HEIGHT_MIN, HEIGHT_MAX),
                Vitals.recorded_date < facility_next_day_start_utc(last_day),
            )
            .order_by(asc(Vitals.recorded_date), asc(Vitals.id))
            .all()
        )
        # A height just added to one of these readings may come with a new weight
        missing_ids = {reading.id for reading in missing}
        recorded = [row for row in recorded if row.id not in missing_ids]
        days = [facility_date(row.recorded_date) for row in recorded]
        birth_date, profile_height = (
            db.query(Patient.birth_date, Patient.height)
            .filter(Patient.id == patient_id)
            .one()
        )
        adult_from = birth_date + relativedelta(years=BMI_HEIGHT_ESTIMATE_MIN_AGE)
        if profile_height is not None and profile_height <= 0:
            profile_height = None

        for reading in missing:
            day = facility_date(reading.recorded_date)
            latest = bisect_right(days, day) - 1
            is_adult = day >= adult_from
            if latest >= 0 and (
                days[latest] == day or (is_adult and days[latest] >= adult_from)
            ):
                reading.bmi_height = recorded[latest].height
            elif is_adult:
                reading.bmi_height = profile_height

    def get_bmis(
        self, db: Session, readings: Sequence[Vitals]
    ) -> List[Optional[float]]:
        """The BMI to show for each reading, in order: the saved one, else derived.

        All readings must belong to the same patient. Nothing is saved.
        """
        to_derive = [r for r in readings if r.bmi is None and r.weight is not None]
        self.attach_bmi_heights(db, to_derive)
        derived = {r.id: derive_bmi(r.weight, r.bmi_height) for r in to_derive}
        return [derived.get(r.id, r.bmi) for r in readings]

    def delete(self, db: Session, *, id: int, commit: bool = True) -> Vitals:
        """Delete a reading, unless it belongs to a blood donation."""
        reading = self.get(db, id=id)
        if reading is not None:
            ensure_not_donation_reading(reading)
        return super().delete(db, id=id, commit=commit)

    def count_by_patient(
        self,
        db: Session,
        *,
        patient_id: int,
        vital_type: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        glucose_context: Optional[str] = None,
    ) -> int:
        """Get total count of vitals records for a patient with optional filters.

        Args:
            patient_id: The patient ID to count records for.
            vital_type: Optional filter by vital type.
            start_date: Optional start date filter.
            end_date: Optional end date filter.
            glucose_context: Optional filter by glucose context (fasting, before_meal, after_meal, random).

        Returns:
            Total count of matching records.
        """
        query = db.query(func.count(self.model.id)).filter(
            Vitals.patient_id == patient_id
        )

        if vital_type:
            _validate_vital_type(vital_type)
            query = _apply_vital_type_filter(query, vital_type)

        if start_date:
            query = query.filter(Vitals.recorded_date >= start_date)
        if end_date:
            query = query.filter(Vitals.recorded_date <= end_date)

        if glucose_context:
            query = query.filter(Vitals.glucose_context == glucose_context)

        return query.scalar() or 0

    def get_by_patient_date_range(
        self,
        db: Session,
        *,
        patient_id: int,
        start_date: datetime,
        end_date: datetime,
        skip: int = 0,
        limit: int = 10000,
        vital_type: Optional[str] = None,
        glucose_context: Optional[str] = None,
    ) -> List[Vitals]:
        """Get vitals readings for a patient within a date range, optionally filtered by vital type.

        Args:
            vital_type: One of: blood_pressure, heart_rate, temperature, weight,
                       oxygen_saturation, blood_glucose, a1c. Invalid values raise ValueError.
            glucose_context: Optional filter by glucose context (fasting, before_meal, after_meal, random).
        """
        query = db.query(self.model).filter(
            Vitals.patient_id == patient_id,
            Vitals.recorded_date >= start_date,
            Vitals.recorded_date <= end_date,
        )

        if vital_type:
            _validate_vital_type(vital_type)
            query = _apply_vital_type_filter(query, vital_type)

        if glucose_context:
            query = query.filter(Vitals.glucose_context == glucose_context)

        return (
            query.order_by(desc(Vitals.recorded_date)).offset(skip).limit(limit).all()
        )

    def get_latest_by_patient(
        self, db: Session, *, patient_id: int
    ) -> Optional[Vitals]:
        """Get the most recent vitals reading for a patient"""
        readings = super().get_by_patient(
            db=db,
            patient_id=patient_id,
            limit=1,
            order_by="recorded_date",
            order_desc=True,
        )
        return readings[0] if readings else None

    def get_by_vital_type(
        self,
        db: Session,
        *,
        patient_id: int,
        vital_type: str,
        skip: int = 0,
        limit: int = 10000,
        glucose_context: Optional[str] = None,
    ) -> List[Vitals]:
        """Get vitals readings for a specific vital type (e.g., only blood pressure).

        Args:
            vital_type: One of: blood_pressure, heart_rate, temperature, weight,
                       oxygen_saturation, blood_glucose, a1c. Invalid values raise ValueError.
            glucose_context: Optional filter by glucose context (fasting, before_meal, after_meal, random).
        """
        _validate_vital_type(vital_type)

        query = db.query(self.model).filter(Vitals.patient_id == patient_id)
        query = _apply_vital_type_filter(query, vital_type)

        if glucose_context:
            query = query.filter(Vitals.glucose_context == glucose_context)

        return (
            query.order_by(desc(Vitals.recorded_date)).offset(skip).limit(limit).all()
        )

    def get_vitals_stats(self, db: Session, *, patient_id: int) -> dict:
        """Get statistics for a patient's vitals"""
        # Get basic count and date info
        total_readings = (
            db.query(Vitals).filter(Vitals.patient_id == patient_id).count() or 0
        )

        if total_readings == 0:
            return {
                "total_readings": 0,
                "latest_reading_date": None,
                "avg_systolic_bp": None,
                "avg_diastolic_bp": None,
                "avg_heart_rate": None,
                "avg_temperature": None,
                "current_temperature": None,
                "current_weight": None,
                "current_bmi": None,
                "weight_change": None,
                "current_blood_glucose": None,
                "current_a1c": None,
            }

        # Get latest reading date
        latest_date = (
            db.query(func.max(Vitals.recorded_date))
            .filter(Vitals.patient_id == patient_id)
            .scalar()
        )

        latest_weight_reading = (
            db.query(self.model)
            .filter(Vitals.patient_id == patient_id, Vitals.weight.isnot(None))
            .order_by(desc(Vitals.recorded_date))
            .first()
        )
        current_weight = None
        current_bmi = None
        if latest_weight_reading:
            current_weight = latest_weight_reading.weight
            [current_bmi] = self.get_bmis(db, [latest_weight_reading])

        # Get latest temperature (from latest reading with temperature data)
        latest_temperature_reading = (
            db.query(self.model)
            .filter(Vitals.patient_id == patient_id, Vitals.temperature.isnot(None))
            .order_by(desc(Vitals.recorded_date))
            .first()
        )
        current_temperature = (
            latest_temperature_reading.temperature
            if latest_temperature_reading
            else None
        )

        # Calculate averages
        systolic_avg = (
            db.query(func.avg(Vitals.systolic_bp))
            .filter(Vitals.patient_id == patient_id, Vitals.systolic_bp.isnot(None))
            .scalar()
        )

        diastolic_avg = (
            db.query(func.avg(Vitals.diastolic_bp))
            .filter(Vitals.patient_id == patient_id, Vitals.diastolic_bp.isnot(None))
            .scalar()
        )

        heart_rate_avg = (
            db.query(func.avg(Vitals.heart_rate))
            .filter(Vitals.patient_id == patient_id, Vitals.heart_rate.isnot(None))
            .scalar()
        )
        temperature_avg = (
            db.query(func.avg(Vitals.temperature))
            .filter(Vitals.patient_id == patient_id, Vitals.temperature.isnot(None))
            .scalar()
        )

        # Calculate weight change (latest weight vs first weight)
        weight_change = None
        if current_weight is not None:
            first_weight_reading = (
                db.query(self.model)
                .filter(Vitals.patient_id == patient_id, Vitals.weight.isnot(None))
                .order_by(asc(Vitals.recorded_date))
                .first()
            )
            if first_weight_reading and first_weight_reading.weight is not None:
                weight_change = current_weight - first_weight_reading.weight

        # Get latest blood glucose (from latest reading with blood_glucose data)
        latest_blood_glucose_reading = (
            db.query(self.model)
            .filter(Vitals.patient_id == patient_id, Vitals.blood_glucose.isnot(None))
            .order_by(desc(Vitals.recorded_date))
            .first()
        )
        current_blood_glucose = (
            latest_blood_glucose_reading.blood_glucose
            if latest_blood_glucose_reading
            else None
        )

        # Get latest A1C (from latest reading with a1c data)
        latest_a1c_reading = (
            db.query(self.model)
            .filter(Vitals.patient_id == patient_id, Vitals.a1c.isnot(None))
            .order_by(desc(Vitals.recorded_date))
            .first()
        )
        current_a1c = latest_a1c_reading.a1c if latest_a1c_reading else None

        # Helper function to safely round values
        def safe_round(value, digits=1):
            try:
                return round(float(value), digits) if value is not None else None
            except (TypeError, ValueError):
                return None

        return {
            "total_readings": total_readings,
            "latest_reading_date": latest_date,
            "avg_systolic_bp": safe_round(systolic_avg),
            "avg_diastolic_bp": safe_round(diastolic_avg),
            "avg_heart_rate": safe_round(heart_rate_avg),
            "avg_temperature": safe_round(temperature_avg),
            "current_temperature": safe_round(current_temperature),
            "current_weight": current_weight,
            "current_bmi": current_bmi,
            "weight_change": safe_round(weight_change),
            "current_blood_glucose": safe_round(current_blood_glucose),
            "current_a1c": safe_round(current_a1c),
        }

    def get_recent_readings(
        self, db: Session, *, patient_id: int, days: int = 30
    ) -> List[Vitals]:
        """Get recent vitals readings for a patient"""
        start_date = get_utc_now() - timedelta(days=days)
        return self.query(
            db=db,
            filters={"patient_id": patient_id},
            date_range={
                "field": "recorded_date",
                "start": start_date,
                "end": get_utc_now(),
            },
        )

    def get_with_relationships(
        self, db: Session, *, skip: int = 0, limit: int = 10000
    ) -> List[Vitals]:
        """Get vitals with relationships loaded"""
        return (
            db.query(self.model)
            .options(joinedload(Vitals.patient), joinedload(Vitals.practitioner))
            .offset(skip)
            .limit(limit)
            .all()
        )

    def find_duplicates(
        self,
        db: Session,
        *,
        patient_id: int,
        readings: list,
    ) -> Set[int]:
        """Find indices of readings that already exist for this patient.

        Duplicates are matched on (recorded_date, blood_glucose) within the
        date range of the provided readings. Returns a set of indices into
        the readings list.
        """
        if not readings:
            return set()

        dates = [r.recorded_date for r in readings]
        min_date = min(dates)
        max_date = max(dates)

        existing = (
            db.query(Vitals.recorded_date, Vitals.blood_glucose)
            .filter(
                Vitals.patient_id == patient_id,
                Vitals.recorded_date >= min_date,
                Vitals.recorded_date <= max_date,
            )
            .all()
        )

        existing_set: Set[Tuple] = {
            (row.recorded_date, row.blood_glucose) for row in existing
        }

        duplicates: Set[int] = set()
        for idx, reading in enumerate(readings):
            key = (reading.recorded_date, reading.blood_glucose)
            if key in existing_set:
                duplicates.add(idx)

        return duplicates

    def bulk_create(
        self,
        db: Session,
        *,
        readings: list,
        patient_id: int,
        skip_indices: Optional[Set[int]] = None,
        batch_size: int = 100,
    ) -> int:
        """Bulk insert vitals readings for a patient.

        Args:
            readings: List of VitalsReading dataclass instances.
            patient_id: The patient to create records for.
            skip_indices: Set of reading indices to skip (e.g., duplicates).
            batch_size: Number of records per commit batch.

        Returns:
            Number of records actually inserted.
        """
        skip = skip_indices or set()
        objects = []

        for idx, reading in enumerate(readings):
            if idx in skip:
                continue
            obj = Vitals(
                patient_id=patient_id,
                recorded_date=reading.recorded_date,
                blood_glucose=reading.blood_glucose,
                heart_rate=reading.heart_rate,
                systolic_bp=reading.systolic_bp,
                diastolic_bp=reading.diastolic_bp,
                oxygen_saturation=reading.oxygen_saturation,
                temperature=reading.temperature,
                device_used=reading.device_used,
                import_source=reading.import_source,
                notes=reading.notes,
            )
            objects.append(obj)

        inserted = 0
        for i in range(0, len(objects), batch_size):
            batch = objects[i : i + batch_size]
            db.bulk_save_objects(batch)
            db.flush()
            inserted += len(batch)

        db.commit()
        return inserted

    def bulk_delete_by_import(
        self,
        db: Session,
        *,
        patient_id: int,
        import_source: str,
        date_str: str,
    ) -> int:
        """Delete all imported vitals for a patient on a specific date.

        Args:
            patient_id: Patient ID.
            import_source: The import source key (e.g., "dexcom_clarity").
            date_str: Date string in YYYY-MM-DD format.

        Returns:
            Number of records deleted.
        """
        # The endpoint validates with strptime, which also accepts "2026-1-5"
        day = datetime.strptime(date_str, "%Y-%m-%d").date()
        date_start = facility_day_start_utc(day)
        date_end = facility_next_day_start_utc(day)

        count = (
            db.query(Vitals)
            .filter(
                Vitals.patient_id == patient_id,
                Vitals.import_source == import_source,
                Vitals.recorded_date >= date_start,
                Vitals.recorded_date < date_end,
            )
            .delete(synchronize_session="fetch")
        )
        db.commit()
        return count


# Create instance of the CRUD class
vitals = CRUDVitals()
