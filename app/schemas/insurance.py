import math
from datetime import date, datetime
from typing import Any, ClassVar, Dict, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.models.enums import InsuranceStatus, InsuranceType
from app.schemas.base_tags import (
    TaggedEntityMixin,
    TaggedEntityResponseMixin,
    TaggedEntityUpdateMixin,
)
from app.schemas.merged_rules import MergedRule, ordered_check
from app.schemas.read_model import read_model


check_expiration_after_effective = ordered_check(
    "Expiration date must be after effective date", strict=True
)


# Coverage detail keys checked per insurance type; they match the web form's field names
MEDICAL_COPAY_FIELDS = (
    "copay_primary_care",
    "copay_specialist",
    "copay_emergency_room",
    "copay_urgent_care",
)
DENTAL_PERCENTAGE_FIELDS = ("preventive_coverage", "basic_coverage", "major_coverage")
MAX_BIN_NUMBER_LENGTH = 10


def _finite_number(value: Any) -> Optional[float]:
    """``value`` as a float, or ``None`` when it is not a finite number.

    A boolean, ``nan``, an infinity and an integer too large for a float are not
    numbers here, though ``float()`` accepts or raises on them.
    """
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _is_blank(value: Any) -> bool:
    """Whether ``value`` is an empty one that is not checked: ``None``, ``""``, ``0``.

    A boolean is never blank, so ``false`` is refused like ``true``.
    """
    return not value and not isinstance(value, bool)


def check_coverage_details(insurance_type: Any, coverage_details: Any) -> None:
    """Raise ``ValueError`` when ``coverage_details`` break the rules for ``insurance_type``.

    Empty values pass, as the web form sends them for number fields left blank.
    """
    if not coverage_details or not isinstance(coverage_details, dict):
        return

    if insurance_type == "medical":
        for field in MEDICAL_COPAY_FIELDS:
            value = coverage_details.get(field)
            if not _is_blank(value) and _finite_number(value) is None:
                raise ValueError(f"Invalid {field}: must be a valid number")

    elif insurance_type == "dental":
        for field in DENTAL_PERCENTAGE_FIELDS:
            value = coverage_details.get(field)
            if _is_blank(value):
                continue
            percentage = _finite_number(value)
            if percentage is None:
                raise ValueError(f"Invalid {field}: must be a valid percentage")
            if percentage < 0 or percentage > 100:
                raise ValueError(f"Invalid {field}: must be between 0 and 100")

    elif insurance_type == "prescription":
        bin_number = coverage_details.get("bin_number")
        if bin_number and len(str(bin_number)) > MAX_BIN_NUMBER_LENGTH:
            raise ValueError(
                f"BIN number must be {MAX_BIN_NUMBER_LENGTH} characters or less"
            )


class InsuranceBase(TaggedEntityMixin):
    """Base schema for Insurance"""

    insurance_type: str
    company_name: str
    employer_group: Optional[str] = None
    member_name: str
    member_id: str
    group_number: Optional[str] = None
    plan_name: Optional[str] = None
    policy_holder_name: Optional[str] = None
    relationship_to_holder: Optional[str] = None
    practitioner_id: Optional[int] = None
    effective_date: date
    expiration_date: Optional[date] = None
    status: str = "active"
    is_primary: bool = False
    coverage_details: Optional[Dict[str, Any]] = None
    contact_info: Optional[Dict[str, Any]] = None
    notes: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def clean_empty_strings(cls, values):
        """Convert empty strings to None for optional fields"""
        if isinstance(values, dict):
            for field in [
                "employer_group",
                "group_number",
                "plan_name",
                "policy_holder_name",
                "relationship_to_holder",
                "expiration_date",
                "notes",
            ]:
                if field in values and values[field] == "":
                    values[field] = None
        return values

    @field_validator("insurance_type")
    @classmethod
    def validate_insurance_type(cls, v):
        """Validate insurance type is one of the allowed values"""
        if v not in [t.value for t in InsuranceType]:
            raise ValueError(
                f"Invalid insurance type. Must be one of: {[t.value for t in InsuranceType]}"
            )
        return v

    @field_validator("status")
    @classmethod
    def validate_status(cls, v):
        """Validate status is one of the allowed values"""
        if v not in [s.value for s in InsuranceStatus]:
            raise ValueError(
                f"Invalid status. Must be one of: {[s.value for s in InsuranceStatus]}"
            )
        return v

    @field_validator("company_name")
    @classmethod
    def validate_company_name(cls, v):
        """Validate company name requirements"""
        if not v or not v.strip():
            raise ValueError("Company name is required")
        if len(v.strip()) > 255:
            raise ValueError("Company name must be 255 characters or less")
        return v.strip()

    @field_validator("member_name")
    @classmethod
    def validate_member_name(cls, v):
        """Validate member name requirements"""
        if not v or not v.strip():
            raise ValueError("Member name is required")
        if len(v.strip()) > 255:
            raise ValueError("Member name must be 255 characters or less")
        return v.strip()

    @field_validator("member_id")
    @classmethod
    def validate_member_id(cls, v):
        """Validate member ID requirements"""
        if not v or not v.strip():
            raise ValueError("Member ID is required")
        if len(v.strip()) > 100:
            raise ValueError("Member ID must be 100 characters or less")
        return v.strip()

    @field_validator("relationship_to_holder")
    @classmethod
    def validate_relationship_to_holder(cls, v):
        """Validate relationship to holder"""
        if v is not None:
            allowed_relationships = ["self", "spouse", "child", "dependent", "other"]
            if v not in allowed_relationships:
                raise ValueError(
                    f"Invalid relationship. Must be one of: {allowed_relationships}"
                )
        return v

    @field_validator("expiration_date")
    @classmethod
    def validate_expiration_date(cls, v, info: ValidationInfo):
        """Validate expiration date is after effective date"""
        check_expiration_after_effective(info.data.get("effective_date"), v)
        return v

    @model_validator(mode="after")
    def validate_coverage_details_by_type(self):
        """Validate coverage details based on insurance type"""
        check_coverage_details(self.insurance_type, self.coverage_details)
        return self


class InsuranceCreate(InsuranceBase):
    """Schema for creating insurance"""

    patient_id: int


class InsuranceUpdate(TaggedEntityUpdateMixin):
    """Schema for updating insurance"""

    insurance_type: Optional[str] = None
    company_name: Optional[str] = None
    employer_group: Optional[str] = None
    member_name: Optional[str] = None
    member_id: Optional[str] = None
    group_number: Optional[str] = None
    plan_name: Optional[str] = None
    policy_holder_name: Optional[str] = None
    relationship_to_holder: Optional[str] = None
    practitioner_id: Optional[int] = None
    effective_date: Optional[date] = None
    expiration_date: Optional[date] = None
    status: Optional[str] = None
    is_primary: Optional[bool] = None
    coverage_details: Optional[Dict[str, Any]] = None
    contact_info: Optional[Dict[str, Any]] = None
    notes: Optional[str] = None

    MERGED_RULES: ClassVar[tuple[MergedRule, ...]] = (
        MergedRule(
            ("effective_date", "expiration_date"), check_expiration_after_effective
        ),
        MergedRule(("insurance_type", "coverage_details"), check_coverage_details),
    )

    @model_validator(mode="before")
    @classmethod
    def clean_empty_strings(cls, values):
        """Convert empty strings to None for optional fields"""
        if isinstance(values, dict):
            for field in [
                "employer_group",
                "group_number",
                "plan_name",
                "policy_holder_name",
                "relationship_to_holder",
                "expiration_date",
                "notes",
            ]:
                if field in values and values[field] == "":
                    values[field] = None
        return values

    @field_validator("insurance_type")
    @classmethod
    def validate_insurance_type(cls, v):
        """Validate insurance type is one of the allowed values"""
        if v is not None and v not in [t.value for t in InsuranceType]:
            raise ValueError(
                f"Invalid insurance type. Must be one of: {[t.value for t in InsuranceType]}"
            )
        return v

    @field_validator("status")
    @classmethod
    def validate_status(cls, v):
        """Validate status is one of the allowed values"""
        if v is not None and v not in [s.value for s in InsuranceStatus]:
            raise ValueError(
                f"Invalid status. Must be one of: {[s.value for s in InsuranceStatus]}"
            )
        return v


class Insurance(TaggedEntityResponseMixin, read_model(InsuranceBase)):
    """Schema for reading insurance (includes database fields)"""

    id: int
    patient_id: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class InsuranceStatusUpdate(BaseModel):
    """Schema for updating only insurance status"""

    status: str

    @field_validator("status")
    @classmethod
    def validate_status(cls, v):
        """Validate status is one of the allowed values"""
        if v not in [s.value for s in InsuranceStatus]:
            raise ValueError(
                f"Invalid status. Must be one of: {[s.value for s in InsuranceStatus]}"
            )
        return v
