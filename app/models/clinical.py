from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import relationship as orm_relationship

from .base import Base, get_utc_now
from .types import UtcDateTime


class Medication(Base):
    """
    Represents a medication
    """

    __tablename__ = "medications"
    id = Column(Integer, primary_key=True)

    medication_name = Column(String, nullable=False)
    alternative_name = Column(String, nullable=True)
    medication_type = Column(
        String(20), nullable=False, default="prescription"
    )  # Use MedicationType enum: prescription, otc, supplement, herbal
    dosage = Column(String, nullable=True)
    frequency = Column(String, nullable=True)
    route = Column(
        String, nullable=True
    )  # How it is administered (e.g., oral, injection, etc.)
    indication = Column(String, nullable=True)  # What the medication is prescribed for
    effective_period_start = Column(Date, nullable=True)  # Start date of the medication
    effective_period_end = Column(Date, nullable=True)  # End date of the medication
    status = Column(
        String, nullable=True
    )  # Use MedicationStatus enum: active, inactive, on_hold, completed, cancelled
    pharmacy_id = Column(Integer, ForeignKey("pharmacies.id"), nullable=True)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=False)
    practitioner_id = Column(Integer, ForeignKey("practitioners.id"), nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Tagging system
    tags = Column(JSON, nullable=True, default=list)

    # Notes and side effects
    notes = Column(String, nullable=True)
    side_effects = Column(String, nullable=True)

    # Reminder configuration — list of "HH:MM" strings in facility-local time
    reminder_enabled = Column(Boolean, nullable=False, default=False)
    reminder_times = Column(JSON, nullable=True, default=list)
    # Optional note shown in the notification body (e.g. "Take with food")
    reminder_message = Column(Text, nullable=True)
    # Weekday filter: list of 0-6 (Mon=0, Sun=6); null/empty = every day
    reminder_days = Column(JSON, nullable=True)

    # Table Relationships
    # Many-to-Many relationship with encounters (visits) through junction table
    encounter_relationships = orm_relationship(
        "EncounterMedication", back_populates="medication", cascade="all, delete-orphan"
    )

    patient = orm_relationship("Patient", back_populates="medications")
    practitioner = orm_relationship("Practitioner", back_populates="medications")
    pharmacy = orm_relationship("Pharmacy", back_populates="medications")
    allergies = orm_relationship("Allergy", back_populates="medication")

    # Many-to-Many relationship with conditions through junction table
    condition_relationships = orm_relationship(
        "ConditionMedication", back_populates="medication", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with symptoms through junction table
    symptom_relationships = orm_relationship(
        "SymptomMedication", back_populates="medication", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with injuries through junction table
    injury_relationships = orm_relationship(
        "InjuryMedication", back_populates="medication", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with treatments through junction table
    treatment_relationships = orm_relationship(
        "TreatmentMedication", back_populates="medication", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with lab results through junction table
    lab_result_relationships = orm_relationship(
        "LabResultMedication", back_populates="medication", cascade="all, delete-orphan"
    )

    # Indexes for performance
    __table_args__ = (
        Index("idx_medications_patient_id", "patient_id"),
        Index("idx_medications_patient_status", "patient_id", "status"),
        Index("idx_medications_patient_type", "patient_id", "medication_type"),
        Index(
            "idx_medications_reminder_enabled_status",
            "reminder_enabled",
            "status",
        ),
    )


class Encounter(Base):
    """
    Represents a medical encounter between a patient and a practitioner.
    """

    __tablename__ = "encounters"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"))
    practitioner_id = Column(Integer, ForeignKey("practitioners.id"))

    # Basic encounter information
    reason = Column(String, nullable=False)  # Reason for the encounter
    date = Column(Date, nullable=False)  # Date of the encounter
    notes = Column(String, nullable=True)  # Additional notes from the encounter

    # Enhanced encounter details (all optional)
    visit_type = Column(
        String, nullable=True
    )  # e.g., 'annual checkup', 'follow-up', 'consultation', 'emergency'
    chief_complaint = Column(
        String, nullable=True
    )  # Primary concern or symptom reported by patient
    diagnosis = Column(
        String, nullable=True
    )  # Clinical assessment or diagnosis from the visit
    treatment_plan = Column(
        String, nullable=True
    )  # Recommended treatment or next steps
    follow_up_instructions = Column(
        String, nullable=True
    )  # Follow-up care instructions
    duration_minutes = Column(
        Integer, nullable=True
    )  # Duration of the visit in minutes
    location = Column(
        String, nullable=True
    )  # Where visit occurred (office, hospital, telehealth, etc.)
    priority = Column(
        String, nullable=True
    )  # Use EncounterPriority enum: routine, urgent, emergency

    # Facility-local wall-clock start; null means an all-day visit
    visit_time = Column(Time, nullable=True)

    # Reminder offsets are minutes before the visit start
    reminder_enabled = Column(Boolean, nullable=False, default=False)
    reminder_offsets = Column(JSON, nullable=True)
    reminder_include_details = Column(Boolean, nullable=False, default=False)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Tagging system
    tags = Column(JSON, nullable=True, default=list)

    # Table Relationships
    patient = orm_relationship("Patient", back_populates="encounters")
    practitioner = orm_relationship("Practitioner", back_populates="encounters")

    # Many-to-Many relationship with treatments through junction table
    treatment_relationships = orm_relationship(
        "TreatmentEncounter", back_populates="encounter", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with lab results through junction table
    lab_result_relationships = orm_relationship(
        "EncounterLabResult", back_populates="encounter", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with procedures through junction table
    procedure_relationships = orm_relationship(
        "EncounterProcedure", back_populates="encounter", cascade="all, delete-orphan"
    )
    imaging_study_relationships = orm_relationship(
        "EncounterImagingStudy",
        back_populates="encounter",
        cascade="all, delete-orphan",
    )

    # Many-to-Many relationship with symptoms through junction table
    symptom_relationships = orm_relationship(
        "EncounterSymptom", back_populates="encounter", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with injurys through junction table
    injury_relationships = orm_relationship(
        "EncounterInjury", back_populates="encounter", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with medications through junction table
    medication_relationships = orm_relationship(
        "EncounterMedication", back_populates="encounter", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with conditions through junction table
    condition_relationships = orm_relationship(
        "EncounterCondition", back_populates="encounter", cascade="all, delete-orphan"
    )

    # Indexes for performance
    __table_args__ = (
        Index("idx_encounters_patient_id", "patient_id"),
        Index("idx_encounters_reminder_enabled_date", "reminder_enabled", "date"),
    )


class Condition(Base):
    """Represents a medical condition or diagnosis for a patient."""

    __tablename__ = "conditions"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=False)
    practitioner_id = Column(Integer, ForeignKey("practitioners.id"), nullable=True)
    # Note: medication_id removed - use medication_relationships (ConditionMedication) instead

    # Condition details
    condition_name = Column(String, nullable=True)  # Name of the condition
    diagnosis = Column(String, nullable=False)
    notes = Column(String, nullable=True)
    onset_date = Column(
        Date, nullable=True
    )  # Date when the condition was first diagnosed
    status = Column(
        String, nullable=False
    )  # Use ConditionStatus enum: active, inactive, resolved, chronic, recurrence, relapse
    end_date = Column(Date, nullable=True)  # Date when the condition was resolved

    # Severity and medical codes
    severity = Column(
        String, nullable=True
    )  # Use SeverityLevel enum: mild, moderate, severe, critical
    icd10_code = Column(String, nullable=True)  # ICD-10 diagnosis code
    snomed_code = Column(String, nullable=True)  # SNOMED CT code
    code_description = Column(String, nullable=True)  # Description of the medical code

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Tagging system
    tags = Column(JSON, nullable=True, default=list)

    # Table Relationships
    # Many-to-Many relationship with encounters (visits) through junction table
    encounter_relationships = orm_relationship(
        "EncounterCondition", back_populates="condition", cascade="all, delete-orphan"
    )
    imaging_study_relationships = orm_relationship(
        "ImagingStudyCondition",
        back_populates="condition",
        cascade="all, delete-orphan",
    )

    patient = orm_relationship("Patient", back_populates="conditions")
    practitioner = orm_relationship("Practitioner", back_populates="conditions")
    # Note: medication relationship removed - use medication_relationships instead
    treatments = orm_relationship("Treatment", back_populates="condition")
    # encounters relationship removed - use queries instead due to potential high volume
    procedures = orm_relationship("Procedure", back_populates="condition")

    # Many-to-Many relationship with lab results through junction table
    lab_result_relationships = orm_relationship(
        "LabResultCondition", back_populates="condition", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with medications through junction table
    medication_relationships = orm_relationship(
        "ConditionMedication", back_populates="condition", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with symptoms through junction table
    symptom_relationships = orm_relationship(
        "SymptomCondition", back_populates="condition", cascade="all, delete-orphan"
    )

    # Many-to-Many relationship with injuries through junction table
    injury_relationships = orm_relationship(
        "InjuryCondition", back_populates="condition", cascade="all, delete-orphan"
    )

    @property
    def display_name(self):
        """Name to show, else diagnosis, code description, ICD-10 code or id."""
        return (
            self.condition_name
            or self.diagnosis
            or self.code_description
            or self.icd10_code
            or f"Condition #{self.id}"
        )

    # Indexes for performance
    __table_args__ = (
        Index("idx_conditions_patient_id", "patient_id"),
        Index("idx_conditions_patient_status", "patient_id", "status"),
    )


class Immunization(Base):
    """Represents a vaccine or immunization administered to a patient."""

    __tablename__ = "immunizations"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"))
    practitioner_id = Column(Integer, ForeignKey("practitioners.id"), nullable=True)

    # Primary vaccine information
    vaccine_name = Column(String, nullable=False)  # Name of the vaccine
    vaccine_trade_name = Column(
        String, nullable=True
    )  # Formal/trade name (e.g., "Flublok TRIV 2025-2026 PFS")
    date_administered = Column(Date, nullable=False)  # Date when administered
    dose_number = Column(Integer, nullable=True)  # Dose number in series
    ndc_number = Column(String, nullable=True)  # NDC number of the vaccine

    # Vaccine details
    lot_number = Column(String, nullable=True)  # Vaccine lot number
    manufacturer = Column(String, nullable=True)  # Vaccine manufacturer
    site = Column(String, nullable=True)  # Injection site
    route = Column(String, nullable=True)  # Route of administration
    expiration_date = Column(Date, nullable=True)  # Vaccine expiration date
    location = Column(
        String, nullable=True
    )  # Where vaccine was administered (clinic, hospital, pharmacy, etc.)
    notes = Column(Text, nullable=True)  # Additional notes

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Tagging system
    tags = Column(JSON, nullable=True, default=list)

    # Optional link to standardized vaccine library entry. Captured when the
    # user picks from the Immunization form's autocomplete. Free-text entries
    # leave this null; the history view falls back to name-based matching.
    standardized_vaccine_id = Column(
        Integer,
        ForeignKey("standardized_vaccines.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Table Relationships
    patient = orm_relationship("Patient", back_populates="immunizations")
    practitioner = orm_relationship("Practitioner", back_populates="immunizations")
    standardized_vaccine = orm_relationship(
        "StandardizedVaccine",
        foreign_keys=[standardized_vaccine_id],
    )

    # Indexes for performance
    __table_args__ = (
        Index("idx_immunizations_patient_id", "patient_id"),
        Index("idx_immunizations_standardized_vaccine_id", "standardized_vaccine_id"),
    )


class StandardizedVaccine(Base):
    """
    Standardized vaccine definitions sourced from WHO PreQualVaccineType plus
    curated additions for common Western vaccines (Tdap booster, Shingles, MMRV,
    Twinrix, etc.). Used for autocomplete suggestions and consistent vaccine
    naming on the Immunization form. Free-text vaccine_name on Immunization is
    still accepted for entries not in this catalog.
    """

    __tablename__ = "standardized_vaccines"

    # All indexes (including the UNIQUE on who_code) are declared in
    # __table_args__ below — single source of truth, matches the migration.
    id = Column(Integer, primary_key=True)
    who_code = Column(String(100), nullable=True)
    vaccine_name = Column(String(255), nullable=False)
    short_name = Column(String(100), nullable=True)
    category = Column(String(50), nullable=True)
    common_names = Column(JSON, nullable=True)
    is_combined = Column(Boolean, default=False, nullable=False)
    components = Column(JSON, nullable=True)
    # Canonical disease names this vaccine covers (e.g. ["Polio"], ["Diphtheria",
    # "Tetanus", "Pertussis"]). Used by the immunization-history "By Disease"
    # view as the grouping key. Distinct from `components`, which carries raw
    # antigen labels for display ("Diphtheria toxoid", "Polio (Inactivated)").
    disease_keys = Column(JSON, nullable=True)
    default_manufacturer = Column(String(100), nullable=True)
    is_common = Column(Boolean, default=False, nullable=False)
    display_order = Column(Integer, nullable=True)
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    __table_args__ = (
        Index("idx_standardized_vaccines_who_code", "who_code", unique=True),
        Index("idx_standardized_vaccines_vaccine_name", "vaccine_name"),
        Index("idx_standardized_vaccines_short_name", "short_name"),
        Index("idx_standardized_vaccines_category", "category"),
        Index("idx_standardized_vaccines_is_common", "is_common"),
        Index("idx_standardized_vaccines_is_combined", "is_combined"),
    )


class Allergy(Base):
    """Represents a patient allergy with reaction details and severity."""

    __tablename__ = "allergies"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=False)
    medication_id = Column(Integer, ForeignKey("medications.id"), nullable=True)

    allergen = Column(String, nullable=False)  # Allergen name
    reaction = Column(String, nullable=False)  # Reaction to the allergen
    severity = Column(
        String, nullable=True
    )  # Use SeverityLevel enum: mild, moderate, severe, critical
    onset_date = Column(Date, nullable=True)  # Date when the allergy was first noted
    status = Column(
        String, nullable=True
    )  # Use AllergyStatus enum: active, inactive, resolved
    notes = Column(String, nullable=True)  # Additional notes about the allergy

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Tagging system
    tags = Column(JSON, nullable=True, default=list)

    # Table Relationships
    patient = orm_relationship("Patient", back_populates="allergies")
    medication = orm_relationship("Medication", back_populates="allergies")

    # Indexes for performance
    __table_args__ = (Index("idx_allergies_patient_id", "patient_id"),)


class Vitals(Base):
    """Represents a set of vital sign measurements recorded for a patient."""

    __tablename__ = "vitals"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=False)
    practitioner_id = Column(Integer, ForeignKey("practitioners.id"), nullable=True)

    # Date and time when vitals were recorded
    recorded_date = Column(UtcDateTime, nullable=False)

    # Vital sign measurements
    systolic_bp = Column(Integer, nullable=True)  # Systolic blood pressure (mmHg)
    diastolic_bp = Column(Integer, nullable=True)  # Diastolic blood pressure (mmHg)
    heart_rate = Column(Integer, nullable=True)  # Heart rate (bpm)
    temperature = Column(Float, nullable=True)  # Body temperature (Fahrenheit)
    weight = Column(Float, nullable=True)  # Weight (lbs)
    height = Column(Float, nullable=True)  # Height (inches)
    oxygen_saturation = Column(Float, nullable=True)  # SpO2 percentage
    respiratory_rate = Column(Integer, nullable=True)  # Breaths per minute
    blood_glucose = Column(Float, nullable=True)  # Blood glucose (mg/dL)
    a1c = Column(Float, nullable=True)  # Hemoglobin A1C (%)
    glucose_context = Column(
        String, nullable=True
    )  # fasting, before_meal, after_meal, random

    # Additional measurements
    bmi = Column(Float, nullable=True)  # Body Mass Index (calculated)
    pain_scale = Column(Integer, nullable=True)  # Pain scale 0-10

    # Optional notes and metadata
    notes = Column(Text, nullable=True)  # Additional notes about the readings
    location = Column(
        String, nullable=True
    )  # Where readings were taken (home, clinic, etc.)
    device_used = Column(String, nullable=True)  # Device used for measurement
    import_source = Column(
        String, nullable=True, index=True
    )  # e.g., "dexcom_clarity"; NULL for manual entries

    # Set only on the reading kept in step with a blood donation; NULL for readings
    # entered by hand. The reading is deleted with its donation.
    blood_donation_id = Column(
        Integer, ForeignKey("blood_donations.id", ondelete="CASCADE"), nullable=True
    )

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    patient = orm_relationship("Patient", back_populates="vitals")
    practitioner = orm_relationship("Practitioner", back_populates="vitals")

    # Indexes for performance; a donation has at most one linked reading
    __table_args__ = (
        Index("idx_vitals_patient_id", "patient_id"),
        Index("idx_vitals_blood_donation_id", "blood_donation_id", unique=True),
    )


class Symptom(Base):
    """
    Parent symptom definition/type (e.g., "Migraine", "Back Pain").
    Stores general information about the symptom.
    Individual episodes are tracked in SymptomOccurrence table.
    """

    __tablename__ = "symptoms"

    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=False)

    # Core symptom definition
    symptom_name = Column(String(200), nullable=False)
    category = Column(
        String(100), nullable=True
    )  # e.g., "Neurological", "Gastrointestinal"

    # Overall status
    status = Column(
        String(50), nullable=False, default="active"
    )  # active, resolved, chronic
    is_chronic = Column(Boolean, default=False, nullable=False)

    # Occurrence tracking
    first_occurrence_date = Column(Date, nullable=False)
    last_occurrence_date = Column(Date, nullable=True)
    resolved_date = Column(Date, nullable=True)  # Date when symptom was resolved

    # General information
    typical_triggers = Column(JSON, nullable=True, default=list)  # Common triggers
    general_notes = Column(Text, nullable=True)
    tags = Column(JSON, nullable=True, default=list)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    # Many-to-Many relationship with encounters (visits) through junction table
    encounter_relationships = orm_relationship(
        "EncounterSymptom", back_populates="symptom", cascade="all, delete-orphan"
    )

    patient = orm_relationship("Patient", back_populates="symptoms")

    # One-to-Many relationship with occurrences
    occurrences = orm_relationship(
        "SymptomOccurrence",
        back_populates="symptom",
        cascade="all, delete-orphan",
        order_by=(
            "SymptomOccurrence.occurrence_date.desc(), "
            "SymptomOccurrence.occurrence_time.desc().nulls_last()"
        ),
    )

    # Many-to-Many relationships through junction tables
    condition_relationships = orm_relationship(
        "SymptomCondition", back_populates="symptom", cascade="all, delete-orphan"
    )
    medication_relationships = orm_relationship(
        "SymptomMedication", back_populates="symptom", cascade="all, delete-orphan"
    )
    treatment_relationships = orm_relationship(
        "SymptomTreatment", back_populates="symptom", cascade="all, delete-orphan"
    )

    @hybrid_property
    def occurrence_count(self):
        """Calculate the count of occurrences for this symptom"""
        return len(self.occurrences)

    # Indexes for performance
    __table_args__ = (
        Index("idx_symptoms_patient_id", "patient_id"),
        Index("idx_symptoms_patient_name", "patient_id", "symptom_name"),
        Index("idx_symptoms_status", "status"),
        Index("idx_symptoms_is_chronic", "is_chronic"),
    )


class SymptomOccurrence(Base):
    """
    Individual episode/occurrence of a symptom.
    Tracks when the symptom happened and specific details about that episode.
    """

    __tablename__ = "symptom_occurrences"

    id = Column(Integer, primary_key=True)
    symptom_id = Column(Integer, ForeignKey("symptoms.id"), nullable=False)

    # Occurrence details
    occurrence_date = Column(Date, nullable=False)
    severity = Column(String(50), nullable=False)  # mild, moderate, severe, critical
    pain_scale = Column(Integer, nullable=True)  # 0-10 scale

    # Duration and timing
    duration = Column(String(100), nullable=True)  # "30 minutes", "2 hours", "all day"
    time_of_day = Column(
        String(50), nullable=True
    )  # morning, afternoon, evening, night (legacy)
    occurrence_time = Column(Time, nullable=True)  # Precise time when episode started

    # Context
    location = Column(String(200), nullable=True)  # Body part/area affected
    triggers = Column(
        JSON, nullable=True, default=list
    )  # Specific triggers for this occurrence
    relief_methods = Column(JSON, nullable=True, default=list)  # What helped
    associated_symptoms = Column(
        JSON, nullable=True, default=list
    )  # Other symptoms present

    # Impact
    impact_level = Column(
        String(50), nullable=True
    )  # no_impact, mild, moderate, severe, debilitating

    # Resolution
    resolved_date = Column(Date, nullable=True)
    resolved_time = Column(Time, nullable=True)
    resolution_notes = Column(Text, nullable=True)

    # Notes for this specific occurrence
    notes = Column(Text, nullable=True)

    # Audit fields
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    # Table Relationships
    symptom = orm_relationship("Symptom", back_populates="occurrences")

    # Indexes for performance
    __table_args__ = (
        Index("idx_symptom_occ_symptom_id", "symptom_id"),
        Index("idx_symptom_occ_date", "occurrence_date"),
        Index("idx_symptom_occ_severity", "severity"),
        Index("idx_symptom_occ_symptom_date", "symptom_id", "occurrence_date"),
    )


class BloodDonation(Base):
    """
    A single blood donation by a patient (whole blood, plasma, platelets, ...).
    Optional screening values mirror what donation services record before a
    donation. Temperature is stored in Fahrenheit like Vitals.
    """

    __tablename__ = "blood_donations"

    id = Column(Integer, primary_key=True)
    patient_id = Column(
        Integer, ForeignKey("patients.id", ondelete="CASCADE"), nullable=False
    )

    donation_date = Column(Date, nullable=False)
    donation_type = Column(String(50), nullable=False)  # DonationType enum values
    location = Column(String, nullable=True)

    # Pre-donation screening (all optional)
    systolic_bp = Column(Integer, nullable=True)  # mmHg
    diastolic_bp = Column(Integer, nullable=True)  # mmHg
    temperature = Column(Float, nullable=True)  # Fahrenheit
    hemoglobin = Column(Float, nullable=True)  # g/dL

    notes = Column(Text, nullable=True)
    tags = Column(JSON, nullable=True, default=list)

    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    updated_at = Column(
        UtcDateTime, default=get_utc_now, onupdate=get_utc_now, nullable=False
    )

    patient = orm_relationship("Patient", back_populates="blood_donations")

    # The Vitals reading holding this donation's blood pressure and temperature.
    # Not delete-orphan: readings without a donation are the normal case.
    vitals_reading = orm_relationship(
        "Vitals", uselist=False, cascade="all", passive_deletes=True
    )

    @property
    def vitals_reading_id(self):
        """Id of the linked Vitals reading, None when the donation has none."""
        return self.vitals_reading.id if self.vitals_reading else None

    __table_args__ = (
        Index("idx_blood_donations_patient_date", "patient_id", "donation_date"),
    )
