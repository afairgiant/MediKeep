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
from app.schemas.text_fields import trim_name, trim_text

# Who the member is to the policy holder
HOLDER_RELATIONSHIPS = ("self", "spouse", "child", "dependent", "other")

check_expiration_after_effective = ordered_check(
    "Expiration date must be after effective date", strict=True
)


class _InsuranceFieldChecks(BaseModel):
    """Field rules shared by create and update, so the two cannot drift. Each schema
    declares the fields itself."""

    _trim_names = trim_name("company_name", "member_name", "member_id")
    _trim_texts = trim_text(
        "employer_group",
        "group_number",
        "plan_name",
        "policy_holder_name",
        "relationship_to_holder",
        "notes",
    )

    @field_validator("expiration_date", mode="before", check_fields=False)
    @classmethod
    def no_expiration_date(cls, v):
        """The web form sends an empty string for no date."""
        return None if v == "" else v

    @field_validator("insurance_type", check_fields=False)
    @classmethod
    def validate_insurance_type(cls, v):
        """Validate insurance type is one of the allowed values"""
        if v not in [t.value for t in InsuranceType]:
            raise ValueError(
                f"Invalid insurance type. Must be one of: {[t.value for t in InsuranceType]}"
            )
        return v

    @field_validator("status", check_fields=False)
    @classmethod
    def validate_status(cls, v):
        """Validate status is one of the allowed values"""
        if v not in [s.value for s in InsuranceStatus]:
            raise ValueError(
                f"Invalid status. Must be one of: {[s.value for s in InsuranceStatus]}"
            )
        return v

    @field_validator("company_name", check_fields=False)
    @classmethod
    def validate_company_name(cls, v):
        """Validate company name requirements"""
        if not v or not v.strip():
            raise ValueError("Company name is required")
        if len(v.strip()) > 255:
            raise ValueError("Company name must be 255 characters or less")
        return v.strip()

    @field_validator("member_name", check_fields=False)
    @classmethod
    def validate_member_name(cls, v):
        """Validate member name requirements"""
        if not v or not v.strip():
            raise ValueError("Member name is required")
        if len(v.strip()) > 255:
            raise ValueError("Member name must be 255 characters or less")
        return v.strip()

    @field_validator("member_id", check_fields=False)
    @classmethod
    def validate_member_id(cls, v):
        """Validate member ID requirements"""
        if not v or not v.strip():
            raise ValueError("Member ID is required")
        if len(v.strip()) > 100:
            raise ValueError("Member ID must be 100 characters or less")
        return v.strip()

    @field_validator("relationship_to_holder", check_fields=False)
    @classmethod
    def validate_relationship_to_holder(cls, v):
        """Validate relationship to holder"""
        if v is not None:
            if v not in HOLDER_RELATIONSHIPS:
                raise ValueError(
                    "Invalid relationship. Must be one of: "
                    f"{list(HOLDER_RELATIONSHIPS)}"
                )
        return v


class InsuranceBase(_InsuranceFieldChecks, TaggedEntityMixin):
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

    @field_validator("expiration_date")
    @classmethod
    def validate_expiration_date(cls, v, info: ValidationInfo):
        """Validate expiration date is after effective date"""
        check_expiration_after_effective(info.data.get("effective_date"), v)
        return v

    @model_validator(mode="after")
    def validate_coverage_details_by_type(self):
        """Validate coverage details based on insurance type"""
        insurance_type = self.insurance_type
        coverage_details = self.coverage_details or {}

        if insurance_type == "medical" and coverage_details:
            # Validate medical insurance specific fields
            for field in [
                "copay_pcp",
                "copay_specialist",
                "copay_er",
                "copay_urgent_care",
            ]:
                if field in coverage_details and coverage_details[field]:
                    try:
                        float(coverage_details[field])
                    except (ValueError, TypeError):
                        raise ValueError(f"Invalid {field}: must be a valid number")

        elif insurance_type == "dental" and coverage_details:
            # Validate dental insurance specific fields
            for field in ["preventive_coverage", "basic_coverage", "major_coverage"]:
                if field in coverage_details and coverage_details[field]:
                    try:
                        val = float(coverage_details[field])
                        if val < 0 or val > 100:
                            raise ValueError(
                                f"Invalid {field}: must be between 0 and 100"
                            )
                    except (ValueError, TypeError):
                        raise ValueError(f"Invalid {field}: must be a valid percentage")

        elif insurance_type == "prescription" and coverage_details:
            # Validate prescription insurance specific fields
            if "bin_number" in coverage_details and coverage_details["bin_number"]:
                if len(str(coverage_details["bin_number"])) > 10:
                    raise ValueError("BIN number must be 10 characters or less")

        return self


class InsuranceCreate(InsuranceBase):
    """Schema for creating insurance"""

    patient_id: int


class InsuranceUpdate(_InsuranceFieldChecks, TaggedEntityUpdateMixin):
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
    )

    @field_validator("effective_date", "is_primary")
    @classmethod
    def refuse_null(cls, v):
        """Left out means unchanged; null would clear a value every record has."""
        if v is None:
            raise ValueError("This field cannot be cleared")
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
