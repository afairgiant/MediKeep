from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import get_all_severity_levels
from app.schemas.base_tags import (
    TaggedEntityMixin,
    TaggedEntityResponseMixin,
    TaggedEntityUpdateMixin,
)
from app.schemas.read_model import read_model
from app.schemas.text_fields import trim_name, trim_stored_text, trim_text

VALID_SEVERITY_LEVELS = get_all_severity_levels()


class _AllergyTextChecks(BaseModel):
    """Outer spaces are not kept, in create and in update. The reaction column cannot
    be null, so no reaction is the empty string, as the web form saves it."""

    _trim_name = trim_name("allergen")
    _trim_reaction = trim_stored_text("reaction")
    _trim_text = trim_text("notes")


class AllergyBase(_AllergyTextChecks, TaggedEntityMixin):
    allergen: str = Field(
        ..., min_length=2, max_length=200, description="Name of the allergen"
    )
    reaction: Optional[str] = Field(
        "", max_length=500, description="Description of the allergic reaction"
    )
    severity: str = Field(..., description="Severity of the allergy")
    onset_date: Optional[date] = Field(
        None, description="Date when the allergy was first identified"
    )
    notes: Optional[str] = Field(
        None, max_length=5000, description="Additional notes about the allergy"
    )
    status: str = Field(default="active", description="Status of the allergy")
    patient_id: int = Field(..., gt=0, description="ID of the patient")
    medication_id: Optional[int] = Field(
        None, gt=0, description="ID of the medication causing this allergy"
    )

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, v):
        if v.lower() not in VALID_SEVERITY_LEVELS:
            raise ValueError(
                f"Severity must be one of: {', '.join(VALID_SEVERITY_LEVELS)}"
            )
        return v.lower()

    @field_validator("status")
    @classmethod
    def validate_status(cls, v):
        valid_statuses = ["active", "inactive", "resolved", "unconfirmed"]
        if v.lower() not in valid_statuses:
            raise ValueError(f"Status must be one of: {', '.join(valid_statuses)}")
        return v.lower()

    @field_validator("onset_date")
    @classmethod
    def validate_onset_date(cls, v):
        if v and v > date.today():
            raise ValueError("Onset date cannot be in the future")
        return v


class AllergyCreate(AllergyBase):
    pass


class AllergyUpdate(_AllergyTextChecks, TaggedEntityUpdateMixin):
    allergen: Optional[str] = Field(None, min_length=2, max_length=200)
    reaction: Optional[str] = Field(None, max_length=500)
    severity: Optional[str] = None
    onset_date: Optional[date] = None
    notes: Optional[str] = Field(None, max_length=5000)
    status: Optional[str] = None
    medication_id: Optional[int] = Field(None, gt=0)

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, v):
        if v is not None:
            if v.lower() not in VALID_SEVERITY_LEVELS:
                raise ValueError(
                    f"Severity must be one of: {', '.join(VALID_SEVERITY_LEVELS)}"
                )
            return v.lower()
        return v

    @field_validator("status")
    @classmethod
    def validate_status(cls, v):
        if v is not None:
            valid_statuses = ["active", "inactive", "resolved", "unconfirmed"]
            if v.lower() not in valid_statuses:
                raise ValueError(f"Status must be one of: {', '.join(valid_statuses)}")
            return v.lower()
        return v

    @field_validator("onset_date")
    @classmethod
    def validate_onset_date(cls, v):
        if v and v > date.today():
            raise ValueError("Onset date cannot be in the future")
        return v


class AllergyResponse(TaggedEntityResponseMixin, read_model(AllergyBase)):
    id: int

    model_config = ConfigDict(from_attributes=True)


class AllergyWithRelations(AllergyResponse):
    patient: Optional["PatientResponse"] = None
    medication: Optional["MedicationResponse"] = None

    model_config = ConfigDict(from_attributes=True)


class AllergySummary(BaseModel):
    id: int
    allergen: str
    severity: str
    status: str
    onset_date: Optional[date]
    patient_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# Late imports to avoid circular dependencies; must come after all class definitions.
# pylint: disable=wrong-import-position
from app.schemas.medication import MedicationResponse  # noqa: E402
from app.schemas.patient import PatientResponse  # noqa: E402

# pylint: enable=wrong-import-position

AllergyWithRelations.model_rebuild()
