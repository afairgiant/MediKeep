from datetime import date, datetime
from typing import ClassVar, List, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from app.models.enums import get_all_condition_statuses, get_all_severity_levels
from app.schemas.base_tags import (
    TaggedEntityMixin,
    TaggedEntityResponseMixin,
    TaggedEntityUpdateMixin,
)
from app.schemas.merged_rules import MergedRule, ordered_check
from app.schemas.validators import validate_date_not_future, validate_text_field
from app.schemas.read_model import read_model
from app.schemas.text_fields import trim_name, trim_text


check_end_after_onset = ordered_check("End date cannot be before onset date")

# Pre-fetch valid values for reuse
VALID_CONDITION_STATUSES = get_all_condition_statuses()
VALID_SEVERITY_LEVELS = get_all_severity_levels()


def _validate_condition_status(
    v: Optional[str], required: bool = True
) -> Optional[str]:
    """Validate condition status value."""
    if v is None:
        if required:
            raise ValueError("Status is required")
        return None
    lower_v = v.lower()
    if lower_v not in VALID_CONDITION_STATUSES:
        raise ValueError(
            f"Status must be one of: {', '.join(VALID_CONDITION_STATUSES)}"
        )
    return lower_v


def _validate_severity(v: Optional[str]) -> Optional[str]:
    """Validate severity level value."""
    if v is None:
        return None
    lower_v = v.lower()
    if lower_v not in VALID_SEVERITY_LEVELS:
        raise ValueError(f"Severity must be one of: {', '.join(VALID_SEVERITY_LEVELS)}")
    return lower_v


def _validate_relevance_note(v: Optional[str]) -> Optional[str]:
    """Shared validation for relevance note fields."""
    return validate_text_field(v, max_length=500, field_name="Relevance note")


class _ConditionTextChecks(BaseModel):
    """Outer spaces are not kept, in create and in update."""

    _trim_name = trim_name("diagnosis")
    _trim_text = trim_text(
        "condition_name",
        "notes",
        "icd10_code",
        "snomed_code",
        "code_description",
    )


class ConditionBase(_ConditionTextChecks, TaggedEntityMixin):
    condition_name: Optional[str] = Field(
        None, max_length=500, description="Name of the condition"
    )
    diagnosis: str = Field(
        ..., min_length=2, max_length=500, description="Medical diagnosis"
    )
    notes: Optional[str] = Field(
        None, max_length=5000, description="Additional notes about the condition"
    )
    onset_date: Optional[date] = Field(
        None, description="Date when the condition was first diagnosed"
    )
    end_date: Optional[date] = Field(
        None, description="Date when the condition was resolved"
    )
    status: str = Field(..., description="Status of the condition")
    severity: Optional[str] = Field(None, description="Severity of the condition")
    icd10_code: Optional[str] = Field(
        None, max_length=10, description="ICD-10 diagnosis code"
    )
    snomed_code: Optional[str] = Field(
        None, max_length=20, description="SNOMED CT code"
    )
    code_description: Optional[str] = Field(
        None, max_length=500, description="Description of the medical code"
    )
    patient_id: int = Field(..., gt=0, description="ID of the patient")
    practitioner_id: Optional[int] = Field(
        None, gt=0, description="ID of the practitioner"
    )
    # Note: medication_id removed - use ConditionMedication junction table instead

    @field_validator("status")
    @classmethod
    def validate_status(cls, v):
        return _validate_condition_status(v)

    @field_validator("onset_date")
    @classmethod
    def validate_onset_date(cls, v):
        return validate_date_not_future(v, field_name="Onset date")

    @field_validator("end_date")
    @classmethod
    def validate_end_date(cls, v, info: ValidationInfo):
        if v is None:
            return None
        if v > date.today():
            raise ValueError("End date cannot be in the future")
        check_end_after_onset(info.data.get("onset_date"), v)
        return v

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, v):
        return _validate_severity(v)


class ConditionCreate(ConditionBase):
    pass


class ConditionUpdate(_ConditionTextChecks, TaggedEntityUpdateMixin):
    condition_name: Optional[str] = Field(None, max_length=500)
    diagnosis: Optional[str] = Field(None, min_length=2, max_length=500)
    notes: Optional[str] = Field(None, max_length=5000)
    onset_date: Optional[date] = None
    end_date: Optional[date] = None
    status: Optional[str] = None
    severity: Optional[str] = None
    icd10_code: Optional[str] = Field(None, max_length=10)
    snomed_code: Optional[str] = Field(None, max_length=20)
    code_description: Optional[str] = Field(None, max_length=500)
    practitioner_id: Optional[int] = Field(None, gt=0)
    # Note: medication_id removed - use ConditionMedication junction table instead

    MERGED_RULES: ClassVar[tuple[MergedRule, ...]] = (
        MergedRule(("onset_date", "end_date"), check_end_after_onset),
    )

    @field_validator("status")
    @classmethod
    def validate_status(cls, v):
        return _validate_condition_status(v, required=False)

    @field_validator("onset_date")
    @classmethod
    def validate_onset_date(cls, v):
        return validate_date_not_future(v, field_name="Onset date")

    @field_validator("end_date")
    @classmethod
    def validate_end_date(cls, v):
        if v is not None and v > date.today():
            raise ValueError("End date cannot be in the future")
        return v

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, v):
        return _validate_severity(v)


class ConditionResponse(TaggedEntityResponseMixin, read_model(ConditionBase)):
    id: int

    model_config = ConfigDict(from_attributes=True)


class ConditionWithRelations(ConditionResponse):
    patient: Optional[dict] = None
    practitioner: Optional[dict] = None
    treatments: Optional[list] = None

    model_config = ConfigDict(from_attributes=True)

    @field_validator("patient", mode="before")
    @classmethod
    def validate_patient(cls, v):
        """Convert SQLAlchemy Patient object to dict"""
        if v is None:
            return None
        if hasattr(v, "__dict__"):
            return {
                "id": getattr(v, "id", None),
                "first_name": getattr(v, "first_name", None),
                "last_name": getattr(v, "last_name", None),
                "birth_date": getattr(v, "birth_date", None),
                "user_id": getattr(v, "user_id", None),
            }
        return v

    @field_validator("practitioner", mode="before")
    @classmethod
    def validate_practitioner(cls, v):
        """Convert SQLAlchemy Practitioner object to dict"""
        if v is None:
            return None
        if hasattr(v, "__dict__"):
            return {
                "id": getattr(v, "id", None),
                "name": getattr(v, "name", None),
                "specialty": getattr(v, "specialty", None),
                "phone_number": getattr(v, "phone_number", None),
            }
        return v

    @field_validator("treatments", mode="before")
    @classmethod
    def validate_treatments(cls, v):
        """Convert SQLAlchemy Treatment objects to list of dicts"""
        if v is None:
            return []
        if isinstance(v, list):
            treatments = []
            for treatment in v:
                if hasattr(treatment, "__dict__"):
                    treatments.append(
                        {
                            "id": getattr(treatment, "id", None),
                            "treatment_name": getattr(
                                treatment, "treatment_name", None
                            ),
                            "status": getattr(treatment, "status", None),
                            "start_date": getattr(treatment, "start_date", None),
                            "end_date": getattr(treatment, "end_date", None),
                        }
                    )
                else:
                    treatments.append(treatment)
            return treatments
        return v


class ConditionSummary(BaseModel):
    id: int
    diagnosis: str
    status: str
    severity: Optional[str]
    onset_date: Optional[date]
    end_date: Optional[date]
    icd10_code: Optional[str]
    snomed_code: Optional[str]
    code_description: Optional[str]
    patient_name: Optional[str] = None
    practitioner_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class ConditionDropdownOption(BaseModel):
    """Minimal condition data for dropdown selections in forms."""

    id: int
    diagnosis: str
    status: str
    severity: Optional[str] = None
    onset_date: Optional[date] = None

    model_config = ConfigDict(from_attributes=True)


# Condition - Medication Relationship Schemas


class ConditionMedicationBase(BaseModel):
    """Base schema for condition medication relationship"""

    condition_id: int
    medication_id: int
    relevance_note: Optional[str] = None

    @field_validator("relevance_note")
    @classmethod
    def validate_relevance_note(cls, v):
        return _validate_relevance_note(v)


class ConditionMedicationCreate(BaseModel):
    """Schema for creating a condition medication relationship"""

    medication_id: int
    relevance_note: Optional[str] = None
    condition_id: Optional[int] = None  # Will be set from URL path parameter

    @field_validator("relevance_note")
    @classmethod
    def validate_relevance_note(cls, v):
        return _validate_relevance_note(v)


class ConditionMedicationUpdate(BaseModel):
    """Schema for updating a condition medication relationship"""

    relevance_note: Optional[str] = None

    @field_validator("relevance_note")
    @classmethod
    def validate_relevance_note(cls, v):
        return _validate_relevance_note(v)


class ConditionMedicationResponse(read_model(ConditionMedicationBase)):
    """Schema for condition medication relationship response"""

    id: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ConditionMedicationWithDetails(ConditionMedicationResponse):
    """Schema for condition medication relationship with medication details"""

    medication: Optional[dict] = None  # Will contain medication details

    model_config = {"from_attributes": True}


class MedicationConditionWithDetails(ConditionMedicationResponse):
    """Schema for a condition medication relationship seen from the medication,
    with the condition details"""

    condition: Optional[dict] = None  # Will contain condition details

    model_config = {"from_attributes": True}


class ConditionMedicationBulkCreate(BaseModel):
    """Schema for bulk creating condition medication relationships.

    Allows linking multiple medications to a condition at once,
    with an optional shared relevance note.
    """

    medication_ids: List[int] = Field(
        ..., min_length=1, description="List of medication IDs to link"
    )
    relevance_note: Optional[str] = Field(
        None, max_length=500, description="Optional note describing relevance"
    )

    @field_validator("medication_ids")
    @classmethod
    def validate_medication_ids(cls, v):
        if not v:
            raise ValueError("At least one medication ID is required")
        if len(v) != len(set(v)):
            raise ValueError("Duplicate medication IDs are not allowed")
        for med_id in v:
            if med_id <= 0:
                raise ValueError("Medication IDs must be positive integers")
        return v

    @field_validator("relevance_note")
    @classmethod
    def validate_relevance_note(cls, v):
        return _validate_relevance_note(v)
