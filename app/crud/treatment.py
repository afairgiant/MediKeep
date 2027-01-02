from typing import List, Optional, Tuple

from sqlalchemy import and_
from sqlalchemy.orm import Session, joinedload

from app.core.database.row_locks import add_in_id_order
from app.core.http.error_handling import ConflictException
from app.crud.base import CRUDBase
from app.crud.base_tags import TagFilterMixin
from app.models.models import (
    Medication,
    Practitioner,
    Treatment,
    TreatmentEncounter,
    TreatmentEquipment,
    TreatmentLabResult,
    TreatmentMedication,
)
from app.schemas.treatment import (
    TreatmentCreate,
    TreatmentEncounterBulkCreate,
    TreatmentEncounterCreate,
    TreatmentEncounterUpdate,
    TreatmentEquipmentBulkCreate,
    TreatmentEquipmentCreate,
    TreatmentEquipmentUpdate,
    TreatmentLabResultBulkCreate,
    TreatmentLabResultCreate,
    TreatmentLabResultUpdate,
    TreatmentMedicationBulkCreate,
    TreatmentMedicationCreate,
    TreatmentMedicationUpdate,
    TreatmentUpdate,
)


class CRUDTreatment(
    CRUDBase[Treatment, TreatmentCreate, TreatmentUpdate], TagFilterMixin
):
    """
    Treatment-specific CRUD operations for medical treatments.

    Handles patient treatments, therapy plans, and treatment schedules.
    """

    def update(self, db: Session, *, db_obj: Treatment, obj_in) -> Treatment:
        """Update a treatment, unless it moves a plan with linked medications to Simple.

        Raises:
            ConflictException: ``obj_in`` changes an advanced treatment to simple
                while medications are linked to it (409); nothing is written
        """
        sent = self._normalize_input(obj_in, exclude_unset=True)
        # Only the change of mode is refused, so a Simple record with links stays editable
        if (
            sent.get("mode") == "simple"
            and db_obj.mode == "advanced"
            and db.query(TreatmentMedication.id)
            .filter(TreatmentMedication.treatment_id == db_obj.id)
            .first()
            is not None
        ):
            raise ConflictException(
                message="A treatment plan with linked medications cannot switch to Simple mode",
                description="Unlink its medications first, then change the mode.",
            )
        return super().update(db, db_obj=db_obj, obj_in=obj_in)

    def get_by_condition(
        self,
        db: Session,
        *,
        condition_id: int,
        patient_id: Optional[int] = None,
        skip: int = 0,
        limit: int = 100,
        load_relations: Optional[List[str]] = None,
    ) -> List[Treatment]:
        """
        Retrieve all treatments for a specific condition.

        Args:
            db: SQLAlchemy database session
            condition_id: ID of the condition
            patient_id: Optional patient ID to filter by
            skip: Number of records to skip (for pagination)
            limit: Maximum number of records to return

        Returns:
            List of treatments for the condition
        """
        filters = {"condition_id": condition_id}
        if patient_id:
            filters["patient_id"] = patient_id

        return self.query(
            db=db,
            filters=filters,
            skip=skip,
            limit=limit,
            order_by="start_date",
            order_desc=True,
            load_relations=load_relations,
        )

    def get_active_treatments(self, db: Session, *, patient_id: int) -> List[Treatment]:
        """
        Get all active treatments for a patient.

        Args:
            db: SQLAlchemy database session
            patient_id: ID of the patient

        Returns:
            List of active treatments
        """
        return self.query(
            db=db,
            filters={"status": "active", "patient_id": patient_id},
            order_by="start_date",
            order_desc=True,
        )


# =============================================================================
# Treatment-Medication Relationship CRUD
# =============================================================================


_TREATMENT_MEDICATION_EAGER_OPTIONS = (
    joinedload(TreatmentMedication.medication)
    .joinedload(Medication.practitioner)
    .joinedload(Practitioner.specialty_rel),
    joinedload(TreatmentMedication.specific_prescriber).joinedload(
        Practitioner.specialty_rel
    ),
    joinedload(TreatmentMedication.specific_pharmacy),
)


class CRUDTreatmentMedication(
    CRUDBase[TreatmentMedication, TreatmentMedicationCreate, TreatmentMedicationUpdate]
):
    """CRUD operations for TreatmentMedication junction table."""

    def __init__(self):
        super().__init__(TreatmentMedication)

    def get_by_treatment(
        self, db: Session, *, treatment_id: int
    ) -> List[TreatmentMedication]:
        """Get all medication relationships for a specific treatment."""
        return (
            db.query(self.model)
            .options(*_TREATMENT_MEDICATION_EAGER_OPTIONS)
            .filter(self.model.treatment_id == treatment_id)
            .all()
        )

    def get_by_medication(
        self, db: Session, *, medication_id: int
    ) -> List[TreatmentMedication]:
        """Get all treatment relationships for a specific medication."""
        return (
            db.query(self.model)
            .options(*_TREATMENT_MEDICATION_EAGER_OPTIONS)
            .filter(self.model.medication_id == medication_id)
            .all()
        )

    def get_by_treatment_and_medication(
        self, db: Session, *, treatment_id: int, medication_id: int
    ) -> Optional[TreatmentMedication]:
        """Get specific relationship between treatment and medication."""
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.treatment_id == treatment_id,
                    self.model.medication_id == medication_id,
                )
            )
            .first()
        )

    def delete_by_treatment_and_medication(
        self, db: Session, *, treatment_id: int, medication_id: int
    ) -> bool:
        """Delete specific relationship between treatment and medication."""
        relationship = self.get_by_treatment_and_medication(
            db, treatment_id=treatment_id, medication_id=medication_id
        )
        if relationship:
            db.delete(relationship)
            db.commit()
            return True
        return False

    def create_bulk(
        self,
        db: Session,
        *,
        treatment_id: int,
        bulk_data: TreatmentMedicationBulkCreate,
    ) -> Tuple[List[TreatmentMedication], List[int]]:
        """Create multiple treatment-medication relationships at once."""
        created = []
        skipped = []

        for medication_id in dict.fromkeys(bulk_data.medication_ids):
            existing = self.get_by_treatment_and_medication(
                db, treatment_id=treatment_id, medication_id=medication_id
            )
            if existing:
                skipped.append(medication_id)
                continue

            relationship = TreatmentMedication(
                treatment_id=treatment_id,
                medication_id=medication_id,
                relevance_note=bulk_data.relevance_note,
            )
            created.append(relationship)

        if created:
            add_in_id_order(db, created, "medication_id")
            db.commit()
            for rel in created:
                db.refresh(rel)

        return created, skipped


# =============================================================================
# Treatment-Encounter Relationship CRUD
# =============================================================================


class CRUDTreatmentEncounter(
    CRUDBase[TreatmentEncounter, TreatmentEncounterCreate, TreatmentEncounterUpdate]
):
    """CRUD operations for TreatmentEncounter junction table."""

    def __init__(self):
        super().__init__(TreatmentEncounter)

    def get_by_treatment(
        self, db: Session, *, treatment_id: int
    ) -> List[TreatmentEncounter]:
        """Get all encounter relationships for a specific treatment."""
        return (
            db.query(self.model)
            .filter(self.model.treatment_id == treatment_id)
            .order_by(self.model.visit_sequence.asc().nulls_last())
            .all()
        )

    def get_by_encounter(
        self, db: Session, *, encounter_id: int
    ) -> List[TreatmentEncounter]:
        """Get all treatment relationships for a specific encounter."""
        return (
            db.query(self.model).filter(self.model.encounter_id == encounter_id).all()
        )

    def get_by_treatment_and_encounter(
        self, db: Session, *, treatment_id: int, encounter_id: int
    ) -> Optional[TreatmentEncounter]:
        """Get specific relationship between treatment and encounter."""
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.treatment_id == treatment_id,
                    self.model.encounter_id == encounter_id,
                )
            )
            .first()
        )

    def delete_by_treatment_and_encounter(
        self, db: Session, *, treatment_id: int, encounter_id: int
    ) -> bool:
        """Delete specific relationship between treatment and encounter."""
        relationship = self.get_by_treatment_and_encounter(
            db, treatment_id=treatment_id, encounter_id=encounter_id
        )
        if relationship:
            db.delete(relationship)
            db.commit()
            return True
        return False

    def create_bulk(
        self,
        db: Session,
        *,
        treatment_id: int,
        bulk_data: TreatmentEncounterBulkCreate,
    ) -> Tuple[List[TreatmentEncounter], List[int]]:
        """Create multiple treatment-encounter relationships at once."""
        created = []
        skipped = []

        for encounter_id in dict.fromkeys(bulk_data.encounter_ids):
            existing = self.get_by_treatment_and_encounter(
                db, treatment_id=treatment_id, encounter_id=encounter_id
            )
            if existing:
                skipped.append(encounter_id)
                continue

            relationship = TreatmentEncounter(
                treatment_id=treatment_id,
                encounter_id=encounter_id,
                relevance_note=bulk_data.relevance_note,
            )
            created.append(relationship)

        if created:
            add_in_id_order(db, created, "encounter_id")
            db.commit()
            for rel in created:
                db.refresh(rel)

        return created, skipped


# =============================================================================
# Treatment-LabResult Relationship CRUD
# =============================================================================


class CRUDTreatmentLabResult(
    CRUDBase[TreatmentLabResult, TreatmentLabResultCreate, TreatmentLabResultUpdate]
):
    """CRUD operations for TreatmentLabResult junction table."""

    def __init__(self):
        super().__init__(TreatmentLabResult)

    def get_by_treatment(
        self, db: Session, *, treatment_id: int
    ) -> List[TreatmentLabResult]:
        """Get all lab result relationships for a specific treatment."""
        return (
            db.query(self.model).filter(self.model.treatment_id == treatment_id).all()
        )

    def get_by_lab_result(
        self, db: Session, *, lab_result_id: int
    ) -> List[TreatmentLabResult]:
        """Get all treatment relationships for a specific lab result."""
        return (
            db.query(self.model).filter(self.model.lab_result_id == lab_result_id).all()
        )

    def get_by_lab_result_with_details(self, db: Session, *, lab_result_id: int) -> List:
        """Get all treatment relationships for a lab result with joined treatment data.

        Returns a list of (TreatmentLabResult, Treatment) tuples, eliminating
        the N+1 query pattern of fetching each treatment individually.
        """
        return (
            db.query(self.model, Treatment)
            .join(Treatment, self.model.treatment_id == Treatment.id)
            .filter(self.model.lab_result_id == lab_result_id)
            .all()
        )

    def get_by_treatment_and_lab_result(
        self, db: Session, *, treatment_id: int, lab_result_id: int
    ) -> Optional[TreatmentLabResult]:
        """Get specific relationship between treatment and lab result."""
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.treatment_id == treatment_id,
                    self.model.lab_result_id == lab_result_id,
                )
            )
            .first()
        )

    def delete_by_treatment_and_lab_result(
        self, db: Session, *, treatment_id: int, lab_result_id: int
    ) -> bool:
        """Delete specific relationship between treatment and lab result."""
        relationship = self.get_by_treatment_and_lab_result(
            db, treatment_id=treatment_id, lab_result_id=lab_result_id
        )
        if relationship:
            db.delete(relationship)
            db.commit()
            return True
        return False

    def create_bulk(
        self,
        db: Session,
        *,
        treatment_id: int,
        bulk_data: TreatmentLabResultBulkCreate,
    ) -> Tuple[List[TreatmentLabResult], List[int]]:
        """Create multiple treatment-lab result relationships at once."""
        created = []
        skipped = []

        for lab_result_id in dict.fromkeys(bulk_data.lab_result_ids):
            existing = self.get_by_treatment_and_lab_result(
                db, treatment_id=treatment_id, lab_result_id=lab_result_id
            )
            if existing:
                skipped.append(lab_result_id)
                continue

            relationship = TreatmentLabResult(
                treatment_id=treatment_id,
                lab_result_id=lab_result_id,
                purpose=bulk_data.purpose,
                relevance_note=bulk_data.relevance_note,
            )
            created.append(relationship)

        if created:
            add_in_id_order(db, created, "lab_result_id")
            db.commit()
            for rel in created:
                db.refresh(rel)

        return created, skipped


# =============================================================================
# Treatment-Equipment Relationship CRUD
# =============================================================================


class CRUDTreatmentEquipment(
    CRUDBase[TreatmentEquipment, TreatmentEquipmentCreate, TreatmentEquipmentUpdate]
):
    """CRUD operations for TreatmentEquipment junction table."""

    def __init__(self):
        super().__init__(TreatmentEquipment)

    def get_by_treatment(
        self, db: Session, *, treatment_id: int
    ) -> List[TreatmentEquipment]:
        """Get all equipment relationships for a specific treatment."""
        return (
            db.query(self.model).filter(self.model.treatment_id == treatment_id).all()
        )

    def get_by_equipment(
        self, db: Session, *, equipment_id: int
    ) -> List[TreatmentEquipment]:
        """Get all treatment relationships for a specific equipment."""
        return (
            db.query(self.model).filter(self.model.equipment_id == equipment_id).all()
        )

    def get_by_treatment_and_equipment(
        self, db: Session, *, treatment_id: int, equipment_id: int
    ) -> Optional[TreatmentEquipment]:
        """Get specific relationship between treatment and equipment."""
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.treatment_id == treatment_id,
                    self.model.equipment_id == equipment_id,
                )
            )
            .first()
        )

    def delete_by_treatment_and_equipment(
        self, db: Session, *, treatment_id: int, equipment_id: int
    ) -> bool:
        """Delete specific relationship between treatment and equipment."""
        relationship = self.get_by_treatment_and_equipment(
            db, treatment_id=treatment_id, equipment_id=equipment_id
        )
        if relationship:
            db.delete(relationship)
            db.commit()
            return True
        return False

    def create_bulk(
        self,
        db: Session,
        *,
        treatment_id: int,
        bulk_data: TreatmentEquipmentBulkCreate,
    ) -> Tuple[List[TreatmentEquipment], List[int]]:
        """Create multiple treatment-equipment relationships at once."""
        created = []
        skipped = []

        for equipment_id in dict.fromkeys(bulk_data.equipment_ids):
            existing = self.get_by_treatment_and_equipment(
                db, treatment_id=treatment_id, equipment_id=equipment_id
            )
            if existing:
                skipped.append(equipment_id)
                continue

            relationship = TreatmentEquipment(
                treatment_id=treatment_id,
                equipment_id=equipment_id,
                relevance_note=bulk_data.relevance_note,
            )
            created.append(relationship)

        if created:
            add_in_id_order(db, created, "equipment_id")
            db.commit()
            for rel in created:
                db.refresh(rel)

        return created, skipped


# Create the CRUD instances
treatment = CRUDTreatment(Treatment)
treatment_medication = CRUDTreatmentMedication()
treatment_encounter = CRUDTreatmentEncounter()
treatment_lab_result = CRUDTreatmentLabResult()
treatment_equipment = CRUDTreatmentEquipment()
