from datetime import date, datetime, time
from typing import List, Optional

from sqlalchemy import Integer, and_, cast, desc, func
from sqlalchemy.orm import Session, joinedload

from app.crud.base import CRUDBase
from app.models.models import (
    Symptom,
    SymptomCondition,
    SymptomMedication,
    SymptomOccurrence,
    SymptomTreatment,
    get_utc_now,
)
from app.schemas.merged_rules import MergedRuleError, check_merged_rules
from app.schemas.symptom import (
    SymptomConditionCreate,
    SymptomConditionUpdate,
    SymptomCreate,
    SymptomMedicationCreate,
    SymptomMedicationUpdate,
    SymptomOccurrenceCreate,
    SymptomOccurrenceUpdate,
    SymptomTreatmentCreate,
    SymptomTreatmentUpdate,
    SymptomUpdate,
)

# ============================================================================
# NEW TWO-LEVEL HIERARCHY CRUD OPERATIONS
# ============================================================================


class CRUDSymptomParent(CRUDBase[Symptom, SymptomCreate, SymptomUpdate]):
    """
    CRUD operations for Symptom (parent definition) model.

    Manages symptom definitions/types (e.g., "Migraine", "Back Pain").
    Individual episodes are managed by CRUDSymptomOccurrence.
    """

    def __init__(self):
        # Note: first_occurrence_date and last_occurrence_date are Date fields, not DateTime
        # Date fields don't need timezone conversion (they're date-only)
        super().__init__(Symptom, timezone_fields=[])

    def update(self, db: Session, *, db_obj: Symptom, obj_in) -> Symptom:
        """
        Update a symptom definition.

        Raises:
            MergedRuleError: if the first occurrence date is moved to a day after a
                logged episode, or another rule over the record breaks.
        """
        day = self._normalize_input(obj_in, exclude_unset=True).get(
            "first_occurrence_date"
        )
        # Only a change is checked: the web form sends the stored date back
        if day is not None and day != db_obj.first_occurrence_date:
            earliest = (
                db.query(func.min(SymptomOccurrence.occurrence_date))
                .filter(SymptomOccurrence.symptom_id == db_obj.id)
                .scalar()
            )
            if earliest is not None and day > earliest:
                raise MergedRuleError(
                    "First occurrence date cannot be after a logged episode"
                )
        return super().update(db=db, db_obj=db_obj, obj_in=obj_in)

    def follow_occurrences(
        self,
        db: Session,
        *,
        symptom_id: int,
        saving: Optional[date] = None,
        replacing: Optional[int] = None,
    ) -> Optional[Symptom]:
        """
        Set a symptom's first and last occurrence dates from its episodes, without
        committing, so that they are saved together with the episode.

        The last date is the latest episode's, or none. The first date is what a
        person entered and is only ever moved earlier, to an earlier episode.

        Args:
            saving: the day of an episode about to be saved.
            replacing: the id of the stored episode that "saving" takes the place of.
        """
        # Locked so that two episodes saved at once cannot miss each other. "NO KEY"
        # so that this does not wait on those who only point at the symptom
        symptom = (
            db.query(self.model)
            .filter(self.model.id == symptom_id)
            .with_for_update(key_share=True)
            # The caller may hold an older copy, loaded before the lock was ours
            .populate_existing()
            .first()
        )
        if not symptom:
            return None

        query = db.query(
            func.min(SymptomOccurrence.occurrence_date),
            func.max(SymptomOccurrence.occurrence_date),
        ).filter(SymptomOccurrence.symptom_id == symptom_id)
        if replacing is not None:
            query = query.filter(SymptomOccurrence.id != replacing)
        days = [day for day in (*query.one(), saving) if day is not None]

        symptom.last_occurrence_date = max(days, default=None)
        if days:
            symptom.first_occurrence_date = min(symptom.first_occurrence_date, *days)
        return symptom

    def get_with_occurrences(
        self, db: Session, *, symptom_id: int
    ) -> Optional[Symptom]:
        """
        Get symptom with all its occurrences eagerly loaded.
        Useful for displaying full symptom history.
        """
        return (
            db.query(self.model)
            .options(joinedload(Symptom.occurrences))
            .filter(self.model.id == symptom_id)
            .first()
        )

    def get_occurrence_count(self, db: Session, *, symptom_id: int) -> int:
        """Get the count of occurrences for a specific symptom"""
        return (
            db.query(func.count(SymptomOccurrence.id))
            .filter(SymptomOccurrence.symptom_id == symptom_id)
            .scalar()
            or 0
        )

    def get_by_patient(
        self,
        db: Session,
        *,
        patient_id: int,
        skip: int = 0,
        limit: int = 100,
        status: Optional[str] = None,
    ) -> List[Symptom]:
        """
        Get all symptom definitions for a patient.
        Optionally filter by status (active, resolved, monitoring).
        Eagerly loads occurrences for accurate occurrence_count calculation.
        """
        query = db.query(self.model).filter(self.model.patient_id == patient_id)

        if status:
            query = query.filter(self.model.status == status)

        return (
            query.options(joinedload(Symptom.occurrences))
            .order_by(desc(self.model.last_occurrence_date))
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_active_symptoms(self, db: Session, *, patient_id: int) -> List[Symptom]:
        """Get all active symptom definitions for a patient"""
        return self.get_by_patient(db=db, patient_id=patient_id, status="active")

    def get_chronic_symptoms(self, db: Session, *, patient_id: int) -> List[Symptom]:
        """Get all chronic symptom definitions for a patient"""
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.patient_id == patient_id, self.model.is_chronic.is_(True)
                )
            )
            .order_by(desc(self.model.last_occurrence_date))
            .all()
        )

    def search_by_name(
        self,
        db: Session,
        *,
        patient_id: int,
        search_term: str,
        skip: int = 0,
        limit: int = 100,
    ) -> List[Symptom]:
        """Search symptom definitions by name (case-insensitive with LIKE injection protection)"""
        # Escape LIKE wildcards to prevent injection
        escaped_term = (
            search_term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        return (
            db.query(self.model)
            .filter(self.model.patient_id == patient_id)
            .filter(self.model.symptom_name.ilike(f"%{escaped_term}%", escape="\\"))
            .options(joinedload(Symptom.occurrences))
            .order_by(desc(self.model.last_occurrence_date))
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_symptom_stats(self, db: Session, *, patient_id: int) -> dict:
        """
        Get statistics for a patient's symptom definitions.
        Optimized to use only 2 queries instead of 7 (fixes N+1 problem).

        Returns:
            dict: Statistics including total count, active count, chronic count, etc.
        """
        # Query 1: Get all symptom counts grouped by status and chronic flag
        # This replaces 4 separate count queries
        symptom_stats = (
            db.query(
                func.count(self.model.id).label("total"),
                func.sum(cast(self.model.status == "active", Integer)).label("active"),
                func.sum(cast(self.model.status == "resolved", Integer)).label(
                    "resolved"
                ),
                func.sum(cast(self.model.is_chronic, Integer)).label("chronic"),
            )
            .filter(self.model.patient_id == patient_id)
            .first()
        )

        total_symptoms = symptom_stats.total or 0

        if total_symptoms == 0:
            return {
                "total_symptoms": 0,
                "active_symptoms": 0,
                "chronic_symptoms": 0,
                "resolved_symptoms": 0,
                "total_occurrences": 0,
                "most_frequent_symptom": None,
                "most_frequent_count": None,
            }

        # Query 2: Get total occurrence count for this patient
        total_occurrences = (
            db.query(func.count(SymptomOccurrence.id))
            .join(Symptom)
            .filter(Symptom.patient_id == patient_id)
            .scalar()
            or 0
        )

        # Query 3: Get most frequent symptom (only if there are occurrences)
        most_frequent_symptom = None
        most_frequent_count = None
        if total_occurrences > 0:
            most_frequent = (
                db.query(
                    Symptom.symptom_name,
                    func.count(SymptomOccurrence.id).label("occurrence_count"),
                )
                .join(SymptomOccurrence)
                .filter(Symptom.patient_id == patient_id)
                .group_by(Symptom.symptom_name)
                .order_by(desc("occurrence_count"))
                .first()
            )
            if most_frequent:
                most_frequent_symptom = most_frequent[0]
                most_frequent_count = most_frequent[1]

        return {
            "total_symptoms": total_symptoms,
            "active_symptoms": symptom_stats.active or 0,
            "chronic_symptoms": symptom_stats.chronic or 0,
            "resolved_symptoms": symptom_stats.resolved or 0,
            "total_occurrences": total_occurrences,
            "most_frequent_symptom": most_frequent_symptom,
            "most_frequent_count": most_frequent_count,
        }


class CRUDSymptomOccurrence(
    CRUDBase[SymptomOccurrence, SymptomOccurrenceCreate, SymptomOccurrenceUpdate]
):
    """
    CRUD operations for SymptomOccurrence (individual episode) model.

    Manages individual episodes of symptoms.
    Each occurrence is linked to a parent Symptom definition.
    """

    def __init__(self):
        # Note: occurrence_date and resolved_date are Date fields, not DateTime
        # Date fields don't need timezone conversion (they're date-only)
        super().__init__(SymptomOccurrence, timezone_fields=[])

    def create(
        self, db: Session, *, obj_in: SymptomOccurrenceCreate
    ) -> SymptomOccurrence:
        """
        Create a new symptom occurrence.
        The parent symptom's occurrence dates follow, in the same commit.
        """
        symptom = symptom_parent.follow_occurrences(
            db, symptom_id=obj_in.symptom_id, saving=obj_in.occurrence_date
        )
        if not symptom:
            raise ValueError(f"Parent Symptom with id {obj_in.symptom_id} not found.")
        # A logged episode counts as a change to the symptom, dates moved or not
        symptom.updated_at = get_utc_now()

        occurrence = self.model(**obj_in.model_dump())
        db.add(occurrence)
        db.commit()
        db.refresh(occurrence)
        return occurrence

    def update(
        self, db: Session, *, db_obj: SymptomOccurrence, obj_in: SymptomOccurrenceUpdate
    ) -> SymptomOccurrence:
        """
        Update a symptom occurrence.
        When the date is sent, the parent symptom's dates follow in the same commit,
        which also puts right dates that were saved wrong earlier.
        """
        day = self._normalize_input(obj_in, exclude_unset=True).get("occurrence_date")
        if day is not None:
            # Refuse before the symptom is touched, so nothing is left to commit
            check_merged_rules(obj_in, db_obj)
            # Episode before symptom, the order a delete takes them in, so that
            # an edit and a delete of one episode cannot deadlock
            db.query(self.model.id).filter(
                self.model.id == db_obj.id
            ).with_for_update().first()
            symptom_parent.follow_occurrences(
                db, symptom_id=db_obj.symptom_id, saving=day, replacing=db_obj.id
            )
        return super().update(db=db, db_obj=db_obj, obj_in=obj_in)

    def delete(self, db: Session, *, id: int) -> SymptomOccurrence:
        """
        Delete a symptom occurrence.
        The parent symptom's dates follow, in the same commit.
        """
        # Get occurrence first to know symptom_id
        occurrence = self.get(db=db, id=id)
        if not occurrence:
            raise ValueError(f"Occurrence with id {id} not found.")

        symptom_id = occurrence.symptom_id
        deleted_occurrence = super().delete(db=db, id=id, commit=False)
        symptom_parent.follow_occurrences(db, symptom_id=symptom_id)
        db.commit()
        return deleted_occurrence

    def get_by_symptom(
        self, db: Session, *, symptom_id: int, skip: int = 0, limit: int = 100
    ) -> List[SymptomOccurrence]:
        """Get all occurrences for a specific symptom definition"""
        return (
            db.query(self.model)
            .filter(self.model.symptom_id == symptom_id)
            .order_by(desc(self.model.occurrence_date))
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_date_range(
        self, db: Session, *, symptom_id: int, start_date: date, end_date: date
    ) -> List[SymptomOccurrence]:
        """Get occurrences for a symptom within a date range"""
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.symptom_id == symptom_id,
                    self.model.occurrence_date >= start_date,
                    self.model.occurrence_date <= end_date,
                )
            )
            .order_by(desc(self.model.occurrence_date))
            .all()
        )

    def get_by_patient_date_range(
        self,
        db: Session,
        *,
        patient_id: int,
        start_date: date,
        end_date: date,
        skip: int = 0,
        limit: int = 100,
    ) -> List[SymptomOccurrence]:
        """Get all symptom occurrences for a patient within a date range"""
        return (
            db.query(self.model)
            .join(Symptom)
            .filter(
                and_(
                    Symptom.patient_id == patient_id,
                    self.model.occurrence_date >= start_date,
                    self.model.occurrence_date <= end_date,
                )
            )
            .order_by(desc(self.model.occurrence_date))
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_severity(
        self, db: Session, *, symptom_id: int, severity: str
    ) -> List[SymptomOccurrence]:
        """Get occurrences for a symptom filtered by severity"""
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.symptom_id == symptom_id, self.model.severity == severity
                )
            )
            .order_by(desc(self.model.occurrence_date))
            .all()
        )

    def get_latest_by_symptom(
        self, db: Session, *, symptom_id: int
    ) -> Optional[SymptomOccurrence]:
        """Get the most recent occurrence for a symptom"""
        return (
            db.query(self.model)
            .filter(self.model.symptom_id == symptom_id)
            .order_by(desc(self.model.occurrence_date))
            .first()
        )

    def get_timeline_data(
        self,
        db: Session,
        *,
        patient_id: int,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> List[dict]:
        """
        Get individual symptom occurrence data formatted for timeline visualization.
        Returns all occurrences (not aggregated) so frontend can group/display as needed.
        """
        query = (
            db.query(
                self.model,
                Symptom.symptom_name,
                Symptom.status.label("symptom_status"),
            )
            .join(Symptom)
            .filter(Symptom.patient_id == patient_id)
        )

        if start_date:
            query = query.filter(self.model.occurrence_date >= start_date)
        if end_date:
            query = query.filter(self.model.occurrence_date <= end_date)

        results = query.order_by(desc(self.model.occurrence_date)).all()

        timeline_data = []
        for occurrence, symptom_name, symptom_status in results:
            # All columns, so a new occurrence field reaches the timeline unprompted
            row = {
                column.name: getattr(occurrence, column.name)
                for column in self.model.__table__.columns
            }
            row["occurrence_id"] = row.pop("id")
            row["date"] = row.pop("occurrence_date")
            for key, value in row.items():
                if isinstance(value, (date, time, datetime)):
                    row[key] = value.isoformat()
            row["symptom_name"] = symptom_name
            row["symptom_status"] = symptom_status
            timeline_data.append(row)

        return timeline_data

    def get_occurrence_stats(self, db: Session, *, symptom_id: int) -> dict:
        """
        Get statistics for a symptom's occurrences.

        Returns:
            dict: Stats including total count, severity distribution, avg pain scale, etc.
        """
        total_occurrences = (
            db.query(self.model).filter(self.model.symptom_id == symptom_id).count()
            or 0
        )

        if total_occurrences == 0:
            return {
                "total_occurrences": 0,
                "severity_distribution": {},
                "average_pain_scale": None,
                "most_recent_date": None,
            }

        severity_dist = (
            db.query(self.model.severity, func.count(self.model.id).label("count"))
            .filter(self.model.symptom_id == symptom_id)
            .group_by(self.model.severity)
            .all()
        )

        severity_distribution = {severity: count for severity, count in severity_dist}

        avg_pain = (
            db.query(func.avg(self.model.pain_scale))
            .filter(
                and_(
                    self.model.symptom_id == symptom_id,
                    self.model.pain_scale.isnot(None),
                )
            )
            .scalar()
        )

        most_recent = (
            db.query(func.max(self.model.occurrence_date))
            .filter(self.model.symptom_id == symptom_id)
            .scalar()
        )

        return {
            "total_occurrences": total_occurrences,
            "severity_distribution": severity_distribution,
            "average_pain_scale": round(float(avg_pain), 1) if avg_pain else None,
            "most_recent_date": most_recent,
        }


# ============================================================================
# Junction Table CRUD Operations
# ============================================================================


class CRUDSymptomCondition(
    CRUDBase[SymptomCondition, SymptomConditionCreate, SymptomConditionUpdate]
):
    """CRUD operations for SymptomCondition junction table"""

    def __init__(self):
        super().__init__(SymptomCondition)

    def get_by_symptom(self, db: Session, *, symptom_id: int) -> List[SymptomCondition]:
        """Get all condition relationships for a specific symptom"""
        return db.query(self.model).filter(self.model.symptom_id == symptom_id).all()

    def get_by_condition(
        self, db: Session, *, condition_id: int
    ) -> List[SymptomCondition]:
        """Get all symptom relationships for a specific condition"""
        return (
            db.query(self.model).filter(self.model.condition_id == condition_id).all()
        )

    def get_by_symptom_and_condition(
        self, db: Session, *, symptom_id: int, condition_id: int
    ) -> Optional[SymptomCondition]:
        """Get specific relationship between symptom and condition"""
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.symptom_id == symptom_id,
                    self.model.condition_id == condition_id,
                )
            )
            .first()
        )

    def delete_by_symptom_and_condition(
        self, db: Session, *, symptom_id: int, condition_id: int
    ) -> bool:
        """Delete specific relationship between symptom and condition"""
        relationship = self.get_by_symptom_and_condition(
            db, symptom_id=symptom_id, condition_id=condition_id
        )
        if relationship:
            db.delete(relationship)
            db.commit()
            return True
        return False


class CRUDSymptomMedication(
    CRUDBase[SymptomMedication, SymptomMedicationCreate, SymptomMedicationUpdate]
):
    """CRUD operations for SymptomMedication junction table"""

    def __init__(self):
        super().__init__(SymptomMedication)

    def get_by_symptom(
        self, db: Session, *, symptom_id: int
    ) -> List[SymptomMedication]:
        """Get all medication relationships for a specific symptom"""
        return db.query(self.model).filter(self.model.symptom_id == symptom_id).all()

    def get_by_medication(
        self, db: Session, *, medication_id: int
    ) -> List[SymptomMedication]:
        """Get all symptom relationships for a specific medication"""
        return (
            db.query(self.model).filter(self.model.medication_id == medication_id).all()
        )

    def get_by_symptom_and_medication(
        self, db: Session, *, symptom_id: int, medication_id: int
    ) -> Optional[SymptomMedication]:
        """Get specific relationship between symptom and medication"""
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.symptom_id == symptom_id,
                    self.model.medication_id == medication_id,
                )
            )
            .first()
        )

    def delete_by_symptom_and_medication(
        self, db: Session, *, symptom_id: int, medication_id: int
    ) -> bool:
        """Delete specific relationship between symptom and medication"""
        relationship = self.get_by_symptom_and_medication(
            db, symptom_id=symptom_id, medication_id=medication_id
        )
        if relationship:
            db.delete(relationship)
            db.commit()
            return True
        return False


class CRUDSymptomTreatment(
    CRUDBase[SymptomTreatment, SymptomTreatmentCreate, SymptomTreatmentUpdate]
):
    """CRUD operations for SymptomTreatment junction table"""

    def __init__(self):
        super().__init__(SymptomTreatment)

    def get_by_symptom(self, db: Session, *, symptom_id: int) -> List[SymptomTreatment]:
        """Get all treatment relationships for a specific symptom"""
        return db.query(self.model).filter(self.model.symptom_id == symptom_id).all()

    def get_by_treatment(
        self, db: Session, *, treatment_id: int
    ) -> List[SymptomTreatment]:
        """Get all symptom relationships for a specific treatment"""
        return (
            db.query(self.model).filter(self.model.treatment_id == treatment_id).all()
        )

    def get_by_symptom_and_treatment(
        self, db: Session, *, symptom_id: int, treatment_id: int
    ) -> Optional[SymptomTreatment]:
        """Get specific relationship between symptom and treatment"""
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.symptom_id == symptom_id,
                    self.model.treatment_id == treatment_id,
                )
            )
            .first()
        )

    def delete_by_symptom_and_treatment(
        self, db: Session, *, symptom_id: int, treatment_id: int
    ) -> bool:
        """Delete specific relationship between symptom and treatment"""
        relationship = self.get_by_symptom_and_treatment(
            db, symptom_id=symptom_id, treatment_id=treatment_id
        )
        if relationship:
            db.delete(relationship)
            db.commit()
            return True
        return False


# Create singleton instances
symptom_parent = CRUDSymptomParent()
symptom_occurrence = CRUDSymptomOccurrence()
symptom_condition = CRUDSymptomCondition()
symptom_medication = CRUDSymptomMedication()
symptom_treatment = CRUDSymptomTreatment()
