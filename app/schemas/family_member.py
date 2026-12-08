from datetime import datetime
from typing import ClassVar, List, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.schemas.read_model import read_model
from app.schemas.text_fields import trim_name, trim_text
from app.schemas.validators import latest_today, refuse_null

# Import enums for validation
from ..models.enums import get_all_family_relationships
from .merged_rules import MergedRule, ordered_check

check_death_after_birth = ordered_check("Death year cannot be before birth year")


def check_death_year_needs_deceased(
    death_year: Optional[int], is_deceased: Optional[bool]
) -> None:
    """Raise ``ValueError`` if a death year is set on someone not marked deceased."""
    if death_year and is_deceased is False:
        raise ValueError(
            "If death year is provided, family member must be marked as deceased"
        )


class _FamilyMemberFieldChecks(BaseModel):
    """Field rules shared by create and update, so the two cannot drift. Each schema
    declares the fields itself, and says whether one may be absent."""

    _trim_names = trim_name("name", "relationship")
    _trim_text = trim_text("gender", "notes")

    @field_validator("relationship", check_fields=False)
    @classmethod
    def validate_relationship(cls, v):
        if v is None:
            return None
        valid_relationships = get_all_family_relationships()
        if v.lower() not in valid_relationships:
            raise ValueError(
                f"Relationship must be one of: {', '.join(valid_relationships)}"
            )
        return v.lower()

    @field_validator("gender", check_fields=False)
    @classmethod
    def validate_gender(cls, v):
        if v is None:
            return None
        # Accept both full names and single letter abbreviations
        gender_mapping = {
            "m": "male",
            "f": "female",
            "male": "male",
            "female": "female",
            "other": "other",
        }
        normalized = v.lower()
        if normalized not in gender_mapping:
            raise ValueError("Gender must be one of: male, female, other (or M, F)")
        return gender_mapping[normalized]

    @field_validator("birth_year", "death_year", check_fields=False)
    @classmethod
    def validate_year_not_future(cls, v, info: ValidationInfo):
        if v is not None and v > latest_today().year:
            label = info.field_name.replace("_", " ").capitalize()
            raise ValueError(f"{label} cannot be in the future")
        return v


class FamilyMemberBase(_FamilyMemberFieldChecks):
    name: str = Field(
        ..., min_length=1, max_length=100, description="Full name of family member"
    )
    relationship: str = Field(..., description="Relationship to patient")
    gender: Optional[str] = Field(
        None, max_length=20, description="Gender of family member"
    )
    birth_year: Optional[int] = Field(
        None, ge=1900, description="Birth year of family member"
    )
    death_year: Optional[int] = Field(
        None, ge=1900, description="Death year of family member"
    )
    is_deceased: bool = Field(False, description="Whether family member is deceased")
    notes: Optional[str] = Field(
        None, max_length=5000, description="Additional notes about family member"
    )
    patient_id: int = Field(..., gt=0, description="ID of the patient")

    @field_validator("death_year")
    @classmethod
    def validate_death_year(cls, v, info: ValidationInfo):
        check_death_after_birth(info.data.get("birth_year"), v)
        return v

    @field_validator("is_deceased")
    @classmethod
    def validate_is_deceased(cls, v, info: ValidationInfo):
        check_death_year_needs_deceased(info.data.get("death_year"), v)
        return v


class FamilyMemberCreate(FamilyMemberBase):
    @model_validator(mode="before")
    @classmethod
    def death_year_marks_deceased(cls, data):
        """A new member with a death year is deceased unless the caller said
        otherwise, which validate_is_deceased refuses."""
        if (
            isinstance(data, dict)
            and data.get("death_year")
            and "is_deceased" not in data
        ):
            return {**data, "is_deceased": True}
        return data


class FamilyMemberUpdate(_FamilyMemberFieldChecks):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    relationship: Optional[str] = None
    gender: Optional[str] = Field(None, max_length=20)
    birth_year: Optional[int] = Field(None, ge=1900)
    death_year: Optional[int] = Field(None, ge=1900)
    is_deceased: Optional[bool] = None
    notes: Optional[str] = Field(None, max_length=5000)

    MERGED_RULES: ClassVar[tuple[MergedRule, ...]] = (
        MergedRule(("birth_year", "death_year"), check_death_after_birth),
        MergedRule(("death_year", "is_deceased"), check_death_year_needs_deceased),
    )

    _refuse_null = refuse_null("name", "relationship", "is_deceased")


class FamilyMemberResponse(read_model(FamilyMemberBase)):
    id: int
    created_at: datetime
    updated_at: datetime
    family_conditions: List["FamilyConditionResponse"] = []

    @model_validator(mode="after")
    def auto_correct_deceased_status(self):
        """Auto-correct is_deceased if death_year is present but is_deceased is False."""
        # If death_year exists but is_deceased is False, auto-correct it
        if self.death_year and not self.is_deceased:
            self.is_deceased = True
        return self

    model_config = ConfigDict(from_attributes=True)


class FamilyMemberSummary(BaseModel):
    id: int
    name: str
    relationship: str
    gender: Optional[str]
    birth_year: Optional[int]
    death_year: Optional[int]
    is_deceased: bool
    condition_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class FamilyMemberDropdownOption(BaseModel):
    """Minimal family member data for dropdown selections in forms."""

    id: int
    name: str
    relationship: str

    model_config = ConfigDict(from_attributes=True)


# Import this here to avoid circular imports
# pylint: disable-next=wrong-import-position
from .family_condition import FamilyConditionResponse

FamilyMemberResponse.model_rebuild()
