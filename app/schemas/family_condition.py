from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.read_model import read_model
from app.schemas.text_fields import trim_name, trim_text
from app.schemas.validators import refuse_null

# Import enums for validation
from ..models.enums import get_all_condition_types, get_all_severity_levels

VALID_FAMILY_CONDITION_STATUSES = ("active", "resolved", "chronic")


def _one_of(value: Optional[str], allowed, label: str) -> Optional[str]:
    if value is None:
        return None
    if value.lower() not in allowed:
        raise ValueError(f"{label} must be one of: {', '.join(allowed)}")
    return value.lower()


class _FamilyConditionFieldChecks(BaseModel):
    """Field rules shared by create and update, so the two cannot drift."""

    _trim_name = trim_name("condition_name")
    _trim_text = trim_text(
        "severity", "status", "condition_type", "notes", "icd10_code"
    )

    @field_validator("severity", check_fields=False)
    @classmethod
    def validate_severity(cls, v):
        return _one_of(v, get_all_severity_levels(), "Severity")

    @field_validator("status", check_fields=False)
    @classmethod
    def validate_status(cls, v):
        return _one_of(v, VALID_FAMILY_CONDITION_STATUSES, "Status")

    @field_validator("condition_type", check_fields=False)
    @classmethod
    def validate_condition_type(cls, v):
        return _one_of(v, get_all_condition_types(), "Condition type")


class FamilyConditionBase(_FamilyConditionFieldChecks):
    condition_name: str = Field(
        ..., min_length=2, max_length=200, description="Name of the medical condition"
    )
    diagnosis_age: Optional[int] = Field(
        None, ge=0, le=120, description="Age when condition was diagnosed"
    )
    severity: Optional[str] = Field(None, description="Severity of the condition")
    status: Optional[str] = Field(None, description="Status of the condition")
    condition_type: Optional[str] = Field(
        None, description="Type/category of condition"
    )
    notes: Optional[str] = Field(
        None, max_length=5000, description="Additional notes about the condition"
    )
    icd10_code: Optional[str] = Field(
        None, max_length=10, description="ICD-10 diagnosis code"
    )
    family_member_id: Optional[int] = Field(
        None, gt=0, description="ID of the family member"
    )


class FamilyConditionCreate(FamilyConditionBase):
    pass


class FamilyConditionUpdate(_FamilyConditionFieldChecks):
    condition_name: Optional[str] = Field(None, min_length=2, max_length=200)
    diagnosis_age: Optional[int] = Field(None, ge=0, le=120)
    severity: Optional[str] = None
    status: Optional[str] = None
    condition_type: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=5000)
    icd10_code: Optional[str] = Field(None, max_length=10)

    _refuse_null = refuse_null("condition_name")


class FamilyConditionResponse(read_model(FamilyConditionBase)):
    id: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FamilyConditionWithMember(FamilyConditionResponse):
    family_member: Optional[dict] = None

    model_config = ConfigDict(from_attributes=True)


class FamilyConditionSummary(BaseModel):
    id: int
    condition_name: str
    severity: Optional[str]
    condition_type: Optional[str]
    diagnosis_age: Optional[int]
    family_member_name: Optional[str] = None
    family_member_relationship: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class FamilyConditionDropdownOption(BaseModel):
    """Minimal family condition data for dropdown selections in forms."""

    id: int
    condition_name: str
    severity: Optional[str]
    condition_type: Optional[str]

    model_config = ConfigDict(from_attributes=True)
