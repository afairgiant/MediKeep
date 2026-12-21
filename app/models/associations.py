from sqlalchemy import (
    Column,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import declared_attr
from sqlalchemy.orm import relationship as orm_relationship

from .base import Base, get_utc_now
from .types import UtcDateTime


class LabResultCondition(Base):
    """
    Junction table for many-to-many relationship between lab results and conditions.
    Allows one lab result to be related to multiple conditions with optional context.
    """

    __tablename__ = "lab_result_conditions"

    id = Column(Integer, primary_key=True)
    lab_result_id = Column(Integer, ForeignKey("lab_results.id"), nullable=False)
    condition_id = Column(Integer, ForeignKey("conditions.id"), nullable=False)

    # Why this lab result is linked (LAB_RESULT_LINK_PURPOSES)
    purpose = Column(String(50), nullable=True)

    # Optional context about how this lab result relates to this condition
    relevance_note = Column(
        String, nullable=True
    )  # e.g., "Elevated glucose indicates poor control"

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    lab_result = orm_relationship("LabResult", back_populates="condition_relationships")
    condition = orm_relationship("Condition", back_populates="lab_result_relationships")


class ConditionMedication(Base):
    """
    Junction table for many-to-many relationship between conditions and medications.
    Allows one condition to be related to multiple medications with optional context.
    """

    __tablename__ = "condition_medications"

    id = Column(Integer, primary_key=True)
    condition_id = Column(Integer, ForeignKey("conditions.id"), nullable=False)
    medication_id = Column(Integer, ForeignKey("medications.id"), nullable=False)

    # Optional context about how this medication relates to this condition
    relevance_note = Column(
        String, nullable=True
    )  # e.g., "Primary treatment for hypertension"

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    condition = orm_relationship("Condition", back_populates="medication_relationships")
    medication = orm_relationship(
        "Medication", back_populates="condition_relationships"
    )


class SymptomCondition(Base):
    """
    Junction table for many-to-many relationship between symptoms and conditions.
    Allows one symptom to be related to multiple conditions with optional context.
    Links to parent Symptom (not individual occurrences).
    """

    __tablename__ = "symptom_conditions"

    id = Column(Integer, primary_key=True)
    symptom_id = Column(Integer, ForeignKey("symptoms.id"), nullable=False)
    condition_id = Column(Integer, ForeignKey("conditions.id"), nullable=False)

    # Optional context about how this symptom relates to this condition
    relevance_note = Column(
        String, nullable=True
    )  # e.g., "Symptom of diabetes complications"

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    symptom = orm_relationship("Symptom", back_populates="condition_relationships")
    condition = orm_relationship("Condition", back_populates="symptom_relationships")

    # Indexes for performance
    __table_args__ = (
        Index("idx_symptom_condition_symptom_id", "symptom_id"),
        Index("idx_symptom_condition_condition_id", "condition_id"),
        UniqueConstraint("symptom_id", "condition_id", name="uq_symptom_condition"),
    )


class SymptomMedication(Base):
    """
    Junction table for many-to-many relationship between symptoms and medications.
    Allows tracking whether medication helps, causes, or is related to a symptom.
    Links to parent Symptom (not individual occurrences).
    """

    __tablename__ = "symptom_medications"

    id = Column(Integer, primary_key=True)
    symptom_id = Column(Integer, ForeignKey("symptoms.id"), nullable=False)
    medication_id = Column(Integer, ForeignKey("medications.id"), nullable=False)

    # Relationship type: how medication relates to symptom
    relationship_type = Column(
        String, nullable=False, default="related_to"
    )  # side_effect, helped_by, related_to

    # Optional context about the relationship
    relevance_note = Column(
        String, nullable=True
    )  # e.g., "Headache started after beginning this medication"

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    symptom = orm_relationship("Symptom", back_populates="medication_relationships")
    medication = orm_relationship("Medication", back_populates="symptom_relationships")

    # Indexes for performance
    __table_args__ = (
        Index("idx_symptom_medication_symptom_id", "symptom_id"),
        Index("idx_symptom_medication_medication_id", "medication_id"),
        UniqueConstraint("symptom_id", "medication_id", name="uq_symptom_medication"),
    )


class SymptomTreatment(Base):
    """
    Junction table for many-to-many relationship between symptoms and treatments.
    Allows tracking which symptoms are addressed by which treatments.
    Links to parent Symptom (not individual occurrences).
    """

    __tablename__ = "symptom_treatments"

    id = Column(Integer, primary_key=True)
    symptom_id = Column(Integer, ForeignKey("symptoms.id"), nullable=False)
    treatment_id = Column(Integer, ForeignKey("treatments.id"), nullable=False)

    # Optional context about how this treatment relates to this symptom
    relevance_note = Column(
        String, nullable=True
    )  # e.g., "Physical therapy helps reduce back pain"

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    symptom = orm_relationship("Symptom", back_populates="treatment_relationships")
    treatment = orm_relationship("Treatment", back_populates="symptom_relationships")

    # Indexes and constraints
    __table_args__ = (
        Index("idx_symptom_treatment_symptom_id", "symptom_id"),
        Index("idx_symptom_treatment_treatment_id", "treatment_id"),
        UniqueConstraint("symptom_id", "treatment_id", name="uq_symptom_treatment"),
    )


class InjuryMedication(Base):
    """
    Junction table for many-to-many relationship between injuries and medications.
    Allows linking medications used to treat injuries.
    """

    __tablename__ = "injury_medications"

    id = Column(Integer, primary_key=True)
    injury_id = Column(Integer, ForeignKey("injuries.id"), nullable=False)
    medication_id = Column(Integer, ForeignKey("medications.id"), nullable=False)

    # Optional context about how this medication relates to this injury
    relevance_note = Column(String, nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    injury = orm_relationship("Injury", back_populates="medication_relationships")
    medication = orm_relationship("Medication", back_populates="injury_relationships")

    # Indexes and constraints
    __table_args__ = (
        Index("idx_injury_medication_injury_id", "injury_id"),
        Index("idx_injury_medication_medication_id", "medication_id"),
        UniqueConstraint("injury_id", "medication_id", name="uq_injury_medication"),
    )


class InjuryCondition(Base):
    """
    Junction table for many-to-many relationship between injuries and conditions.
    Allows linking conditions that resulted from or are related to injuries.
    """

    __tablename__ = "injury_conditions"

    id = Column(Integer, primary_key=True)
    injury_id = Column(Integer, ForeignKey("injuries.id"), nullable=False)
    condition_id = Column(Integer, ForeignKey("conditions.id"), nullable=False)

    # Optional context about how this condition relates to this injury
    relevance_note = Column(String, nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    injury = orm_relationship("Injury", back_populates="condition_relationships")
    condition = orm_relationship("Condition", back_populates="injury_relationships")

    # Indexes and constraints
    __table_args__ = (
        Index("idx_injury_condition_injury_id", "injury_id"),
        Index("idx_injury_condition_condition_id", "condition_id"),
        UniqueConstraint("injury_id", "condition_id", name="uq_injury_condition"),
    )


class InjuryTreatment(Base):
    """
    Junction table for many-to-many relationship between injuries and treatments.
    Allows linking treatments used for injury recovery.
    """

    __tablename__ = "injury_treatments"

    id = Column(Integer, primary_key=True)
    injury_id = Column(Integer, ForeignKey("injuries.id"), nullable=False)
    treatment_id = Column(Integer, ForeignKey("treatments.id"), nullable=False)

    # Optional context about how this treatment relates to this injury
    relevance_note = Column(String, nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    injury = orm_relationship("Injury", back_populates="treatment_relationships")
    treatment = orm_relationship("Treatment", back_populates="injury_relationships")

    # Indexes and constraints
    __table_args__ = (
        Index("idx_injury_treatment_injury_id", "injury_id"),
        Index("idx_injury_treatment_treatment_id", "treatment_id"),
        UniqueConstraint("injury_id", "treatment_id", name="uq_injury_treatment"),
    )


class InjuryProcedure(Base):
    """
    Junction table for many-to-many relationship between injuries and procedures.
    Allows linking procedures performed to treat injuries.
    """

    __tablename__ = "injury_procedures"

    id = Column(Integer, primary_key=True)
    injury_id = Column(Integer, ForeignKey("injuries.id"), nullable=False)
    procedure_id = Column(Integer, ForeignKey("procedures.id"), nullable=False)

    # Optional context about how this procedure relates to this injury
    relevance_note = Column(String, nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    injury = orm_relationship("Injury", back_populates="procedure_relationships")
    procedure = orm_relationship("Procedure", back_populates="injury_relationships")

    # Indexes and constraints
    __table_args__ = (
        Index("idx_injury_procedure_injury_id", "injury_id"),
        Index("idx_injury_procedure_procedure_id", "procedure_id"),
        UniqueConstraint("injury_id", "procedure_id", name="uq_injury_procedure"),
    )


# =============================================================================
# Treatment Plan Relationship Tables (Phase: Treatment Plans Expansion)
# =============================================================================


class TreatmentMedication(Base):
    """
    Junction table for many-to-many relationship between treatments and medications.
    Allows linking medications to treatment plans with specific dosing instructions.
    """

    __tablename__ = "treatment_medications"

    id = Column(Integer, primary_key=True)
    treatment_id = Column(
        Integer, ForeignKey("treatments.id", ondelete="CASCADE"), nullable=False
    )
    medication_id = Column(
        Integer, ForeignKey("medications.id", ondelete="CASCADE"), nullable=False
    )

    # Treatment-specific medication details (overrides)
    specific_dosage = Column(String, nullable=True)
    specific_frequency = Column(String, nullable=True)
    specific_duration = Column(String, nullable=True)
    timing_instructions = Column(String, nullable=True)
    relevance_note = Column(String, nullable=True)

    # Treatment-specific prescriber/pharmacy/dates (overrides for advanced mode)
    specific_prescriber_id = Column(
        Integer, ForeignKey("practitioners.id", ondelete="SET NULL"), nullable=True
    )
    specific_pharmacy_id = Column(
        Integer, ForeignKey("pharmacies.id", ondelete="SET NULL"), nullable=True
    )
    specific_start_date = Column(Date, nullable=True)
    specific_end_date = Column(Date, nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    treatment = orm_relationship("Treatment", back_populates="medication_relationships")
    medication = orm_relationship(
        "Medication", back_populates="treatment_relationships"
    )
    specific_prescriber = orm_relationship(
        "Practitioner", foreign_keys=[specific_prescriber_id]
    )
    specific_pharmacy = orm_relationship(
        "Pharmacy", foreign_keys=[specific_pharmacy_id]
    )

    # Indexes and constraints
    __table_args__ = (
        Index("idx_treatment_medication_treatment_id", "treatment_id"),
        Index("idx_treatment_medication_medication_id", "medication_id"),
        Index("idx_treatment_medication_prescriber_id", "specific_prescriber_id"),
        Index("idx_treatment_medication_pharmacy_id", "specific_pharmacy_id"),
        UniqueConstraint(
            "treatment_id", "medication_id", name="uq_treatment_medication"
        ),
    )


class TreatmentEncounter(Base):
    """
    Junction table for many-to-many relationship between treatments and encounters.
    Allows linking visits to treatment plans with labels (initial, follow-up, etc.).
    """

    __tablename__ = "treatment_encounters"

    id = Column(Integer, primary_key=True)
    treatment_id = Column(
        Integer, ForeignKey("treatments.id", ondelete="CASCADE"), nullable=False
    )
    encounter_id = Column(
        Integer, ForeignKey("encounters.id", ondelete="CASCADE"), nullable=False
    )

    # Encounter context within treatment
    visit_label = Column(String, nullable=True)  # initial, follow_up, review, final
    visit_sequence = Column(Integer, nullable=True)  # Order of visits: 1, 2, 3...
    relevance_note = Column(String, nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    treatment = orm_relationship("Treatment", back_populates="encounter_relationships")
    encounter = orm_relationship("Encounter", back_populates="treatment_relationships")

    # Indexes and constraints
    __table_args__ = (
        Index("idx_treatment_encounter_treatment_id", "treatment_id"),
        Index("idx_treatment_encounter_encounter_id", "encounter_id"),
        UniqueConstraint("treatment_id", "encounter_id", name="uq_treatment_encounter"),
    )


class TreatmentLabResult(Base):
    """
    Junction table for many-to-many relationship between treatments and lab results.
    Allows linking lab results to treatment plans with purpose labels.
    """

    __tablename__ = "treatment_lab_results"

    id = Column(Integer, primary_key=True)
    treatment_id = Column(
        Integer, ForeignKey("treatments.id", ondelete="CASCADE"), nullable=False
    )
    lab_result_id = Column(
        Integer, ForeignKey("lab_results.id", ondelete="CASCADE"), nullable=False
    )

    # Lab result context within treatment
    purpose = Column(String, nullable=True)  # baseline, monitoring, outcome, safety
    expected_frequency = Column(
        String, nullable=True
    )  # e.g., "Monthly", "Every 3 months"
    relevance_note = Column(String, nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    treatment = orm_relationship("Treatment", back_populates="lab_result_relationships")
    lab_result = orm_relationship("LabResult", back_populates="treatment_relationships")

    # Indexes and constraints
    __table_args__ = (
        Index("idx_treatment_lab_result_treatment_id", "treatment_id"),
        Index("idx_treatment_lab_result_lab_result_id", "lab_result_id"),
        UniqueConstraint(
            "treatment_id", "lab_result_id", name="uq_treatment_lab_result"
        ),
    )


class TreatmentEquipment(Base):
    """
    Junction table for many-to-many relationship between treatments and medical equipment.
    Allows linking equipment to treatment plans with usage details.
    """

    __tablename__ = "treatment_equipment"

    id = Column(Integer, primary_key=True)
    treatment_id = Column(
        Integer, ForeignKey("treatments.id", ondelete="CASCADE"), nullable=False
    )
    equipment_id = Column(
        Integer, ForeignKey("medical_equipment.id", ondelete="CASCADE"), nullable=False
    )

    # Equipment usage context within treatment
    usage_frequency = Column(String, nullable=True)  # e.g., "Nightly", "As needed"
    specific_settings = Column(String, nullable=True)  # e.g., "Pressure: 10 cmH2O"
    relevance_note = Column(String, nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    treatment = orm_relationship("Treatment", back_populates="equipment_relationships")
    equipment = orm_relationship(
        "MedicalEquipment", back_populates="treatment_relationships"
    )

    # Indexes and constraints
    __table_args__ = (
        Index("idx_treatment_equipment_treatment_id", "treatment_id"),
        Index("idx_treatment_equipment_equipment_id", "equipment_id"),
        UniqueConstraint("treatment_id", "equipment_id", name="uq_treatment_equipment"),
    )


# =============================================================================
# Encounter-Lab Result Relationship Table
# =============================================================================


class EncounterLabResult(Base):
    """
    Junction table for many-to-many relationship between encounters and lab results.
    Allows linking lab results to visits with a purpose label (ordered_during, results_reviewed, etc.).
    """

    __tablename__ = "encounter_lab_results"

    id = Column(Integer, primary_key=True)
    encounter_id = Column(
        Integer, ForeignKey("encounters.id", ondelete="CASCADE"), nullable=False
    )
    lab_result_id = Column(
        Integer, ForeignKey("lab_results.id", ondelete="CASCADE"), nullable=False
    )

    # Purpose of the link between encounter and lab result
    purpose = Column(
        String, nullable=True
    )  # ordered_during, results_reviewed, follow_up_for, reference, other
    relevance_note = Column(String, nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    encounter = orm_relationship("Encounter", back_populates="lab_result_relationships")
    lab_result = orm_relationship("LabResult", back_populates="encounter_relationships")

    # Indexes and constraints
    __table_args__ = (
        Index("idx_encounter_lab_result_encounter_id", "encounter_id"),
        Index("idx_encounter_lab_result_lab_result_id", "lab_result_id"),
        UniqueConstraint(
            "encounter_id", "lab_result_id", name="uq_encounter_lab_result"
        ),
    )


# =============================================================================
# Encounter - Procedure / Symptom / Injury / Medication / Condition Link Tables
# =============================================================================


class EncounterLinkMixin:
    """Columns shared by the note-only encounter link junction tables."""

    id = Column(Integer, primary_key=True)
    relevance_note = Column(String, nullable=True)
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    @declared_attr
    def encounter_id(cls):  # pylint: disable=no-self-argument
        return Column(
            Integer, ForeignKey("encounters.id", ondelete="CASCADE"), nullable=False
        )


class EncounterProcedure(EncounterLinkMixin, Base):
    """Junction table linking encounters (visits) to procedures."""

    __tablename__ = "encounter_procedures"

    procedure_id = Column(
        Integer, ForeignKey("procedures.id", ondelete="CASCADE"), nullable=False
    )

    encounter = orm_relationship("Encounter", back_populates="procedure_relationships")
    procedure = orm_relationship("Procedure", back_populates="encounter_relationships")

    __table_args__ = (
        Index("idx_encounter_procedure_encounter_id", "encounter_id"),
        Index("idx_encounter_procedure_procedure_id", "procedure_id"),
        UniqueConstraint("encounter_id", "procedure_id", name="uq_encounter_procedure"),
    )


class EncounterSymptom(EncounterLinkMixin, Base):
    """Junction table linking encounters (visits) to symptoms."""

    __tablename__ = "encounter_symptoms"

    symptom_id = Column(
        Integer, ForeignKey("symptoms.id", ondelete="CASCADE"), nullable=False
    )

    encounter = orm_relationship("Encounter", back_populates="symptom_relationships")
    symptom = orm_relationship("Symptom", back_populates="encounter_relationships")

    __table_args__ = (
        Index("idx_encounter_symptom_encounter_id", "encounter_id"),
        Index("idx_encounter_symptom_symptom_id", "symptom_id"),
        UniqueConstraint("encounter_id", "symptom_id", name="uq_encounter_symptom"),
    )


class EncounterInjury(EncounterLinkMixin, Base):
    """Junction table linking encounters (visits) to injuries."""

    __tablename__ = "encounter_injuries"

    injury_id = Column(
        Integer, ForeignKey("injuries.id", ondelete="CASCADE"), nullable=False
    )

    encounter = orm_relationship("Encounter", back_populates="injury_relationships")
    injury = orm_relationship("Injury", back_populates="encounter_relationships")

    __table_args__ = (
        Index("idx_encounter_injury_encounter_id", "encounter_id"),
        Index("idx_encounter_injury_injury_id", "injury_id"),
        UniqueConstraint("encounter_id", "injury_id", name="uq_encounter_injury"),
    )


class EncounterMedication(EncounterLinkMixin, Base):
    """Junction table linking encounters (visits) to medications."""

    __tablename__ = "encounter_medications"

    medication_id = Column(
        Integer, ForeignKey("medications.id", ondelete="CASCADE"), nullable=False
    )

    encounter = orm_relationship("Encounter", back_populates="medication_relationships")
    medication = orm_relationship(
        "Medication", back_populates="encounter_relationships"
    )

    __table_args__ = (
        Index("idx_encounter_medication_encounter_id", "encounter_id"),
        Index("idx_encounter_medication_medication_id", "medication_id"),
        UniqueConstraint(
            "encounter_id", "medication_id", name="uq_encounter_medication"
        ),
    )


class EncounterImagingStudy(EncounterLinkMixin, Base):
    """Junction table linking encounters (visits) to imaging studies."""

    __tablename__ = "encounter_imaging_studies"

    imaging_study_id = Column(
        Integer, ForeignKey("imaging_studies.id", ondelete="CASCADE"), nullable=False
    )

    encounter = orm_relationship(
        "Encounter", back_populates="imaging_study_relationships"
    )
    imaging_study = orm_relationship(
        "ImagingStudy", back_populates="encounter_relationships"
    )

    __table_args__ = (
        Index("idx_encounter_imaging_study_encounter_id", "encounter_id"),
        Index("idx_encounter_imaging_study_imaging_study_id", "imaging_study_id"),
        UniqueConstraint(
            "encounter_id", "imaging_study_id", name="uq_encounter_imaging_study"
        ),
    )


class EncounterCondition(EncounterLinkMixin, Base):
    """Junction table linking encounters (visits) to conditions."""

    __tablename__ = "encounter_conditions"

    condition_id = Column(
        Integer, ForeignKey("conditions.id", ondelete="CASCADE"), nullable=False
    )

    encounter = orm_relationship("Encounter", back_populates="condition_relationships")
    condition = orm_relationship("Condition", back_populates="encounter_relationships")

    __table_args__ = (
        Index("idx_encounter_condition_encounter_id", "encounter_id"),
        Index("idx_encounter_condition_condition_id", "condition_id"),
        UniqueConstraint("encounter_id", "condition_id", name="uq_encounter_condition"),
    )


# =============================================================================
# Lab Result - Medication / Procedure Relationship Tables
# =============================================================================


class LabResultMedication(Base):
    """
    Junction table for many-to-many relationship between lab results and medications.
    Allows one lab result to be related to multiple medications with optional context.
    """

    __tablename__ = "lab_result_medications"

    id = Column(Integer, primary_key=True)
    lab_result_id = Column(
        Integer, ForeignKey("lab_results.id", ondelete="CASCADE"), nullable=False
    )
    medication_id = Column(
        Integer, ForeignKey("medications.id", ondelete="CASCADE"), nullable=False
    )

    # Optional context about how this lab result relates to this medication
    relevance_note = Column(
        String, nullable=True
    )  # e.g., "Ordered to monitor liver function on this medication"

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    lab_result = orm_relationship(
        "LabResult", back_populates="medication_relationships"
    )
    medication = orm_relationship(
        "Medication", back_populates="lab_result_relationships"
    )

    # Indexes and constraints
    __table_args__ = (
        Index("idx_lab_result_medication_lab_result_id", "lab_result_id"),
        Index("idx_lab_result_medication_medication_id", "medication_id"),
        UniqueConstraint(
            "lab_result_id", "medication_id", name="uq_lab_result_medication"
        ),
    )


class LabResultProcedure(Base):
    """
    Junction table for many-to-many relationship between lab results and procedures.
    Allows one lab result to be related to multiple procedures with optional context.
    """

    __tablename__ = "lab_result_procedures"

    id = Column(Integer, primary_key=True)
    lab_result_id = Column(
        Integer, ForeignKey("lab_results.id", ondelete="CASCADE"), nullable=False
    )
    procedure_id = Column(
        Integer, ForeignKey("procedures.id", ondelete="CASCADE"), nullable=False
    )

    # Why this lab result is linked (LAB_RESULT_LINK_PURPOSES)
    purpose = Column(String(50), nullable=True)

    # Optional context about how this lab result relates to this procedure
    relevance_note = Column(
        String, nullable=True
    )  # e.g., "Pre-operative labs for this procedure"

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    lab_result = orm_relationship("LabResult", back_populates="procedure_relationships")
    procedure = orm_relationship("Procedure", back_populates="lab_result_relationships")

    # Indexes and constraints
    __table_args__ = (
        Index("idx_lab_result_procedure_lab_result_id", "lab_result_id"),
        Index("idx_lab_result_procedure_procedure_id", "procedure_id"),
        UniqueConstraint(
            "lab_result_id", "procedure_id", name="uq_lab_result_procedure"
        ),
    )


# =============================================================================
# Imaging Study - Procedure / Condition / Lab Result Link Tables
# =============================================================================


class ImagingStudyLinkMixin:
    """Columns shared by the note-only imaging study link junction tables."""

    id = Column(Integer, primary_key=True)
    relevance_note = Column(String, nullable=True)
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    @declared_attr
    def imaging_study_id(cls):  # pylint: disable=no-self-argument
        return Column(
            Integer,
            ForeignKey("imaging_studies.id", ondelete="CASCADE"),
            nullable=False,
        )


class ImagingStudyProcedure(ImagingStudyLinkMixin, Base):
    """Junction table linking imaging studies to procedures."""

    __tablename__ = "imaging_study_procedures"

    procedure_id = Column(
        Integer, ForeignKey("procedures.id", ondelete="CASCADE"), nullable=False
    )

    imaging_study = orm_relationship(
        "ImagingStudy", back_populates="procedure_relationships"
    )
    procedure = orm_relationship(
        "Procedure", back_populates="imaging_study_relationships"
    )

    __table_args__ = (
        Index("idx_imaging_study_procedure_imaging_study_id", "imaging_study_id"),
        Index("idx_imaging_study_procedure_procedure_id", "procedure_id"),
        UniqueConstraint(
            "imaging_study_id", "procedure_id", name="uq_imaging_study_procedure"
        ),
    )


class ImagingStudyCondition(ImagingStudyLinkMixin, Base):
    """Junction table linking imaging studies to conditions."""

    __tablename__ = "imaging_study_conditions"

    condition_id = Column(
        Integer, ForeignKey("conditions.id", ondelete="CASCADE"), nullable=False
    )

    imaging_study = orm_relationship(
        "ImagingStudy", back_populates="condition_relationships"
    )
    condition = orm_relationship(
        "Condition", back_populates="imaging_study_relationships"
    )

    __table_args__ = (
        Index("idx_imaging_study_condition_imaging_study_id", "imaging_study_id"),
        Index("idx_imaging_study_condition_condition_id", "condition_id"),
        UniqueConstraint(
            "imaging_study_id", "condition_id", name="uq_imaging_study_condition"
        ),
    )


class ImagingStudyLabResult(ImagingStudyLinkMixin, Base):
    """Junction table linking imaging studies to lab results."""

    __tablename__ = "imaging_study_lab_results"

    lab_result_id = Column(
        Integer, ForeignKey("lab_results.id", ondelete="CASCADE"), nullable=False
    )

    imaging_study = orm_relationship(
        "ImagingStudy", back_populates="lab_result_relationships"
    )
    lab_result = orm_relationship(
        "LabResult", back_populates="imaging_study_relationships"
    )

    __table_args__ = (
        Index("idx_imaging_study_lab_result_imaging_study_id", "imaging_study_id"),
        Index("idx_imaging_study_lab_result_lab_result_id", "lab_result_id"),
        UniqueConstraint(
            "imaging_study_id", "lab_result_id", name="uq_imaging_study_lab_result"
        ),
    )
