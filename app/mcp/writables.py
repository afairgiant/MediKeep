"""What agents can create and update: for each writable kind, exactly the fields.

Each list is written by hand, with types, units and ranges: the fields the web form
offers, and nothing the server or the form works out itself. app.mcp.writes does the
checking and the writing.
"""

from dataclasses import dataclass
from typing import Any, Callable, Optional

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crud.encounter import encounter as encounter_crud
from app.crud.vitals import vitals as vitals_crud
from app.mcp.registry import CONDITION_REF, PRACTITIONER_REF, REGISTRY, Ref
from app.mcp.scopes import WRITABLE_CATEGORIES
from app.models.patient import Patient
from app.schemas.encounter import EncounterCreate, EncounterUpdate
from app.schemas.vitals import VALID_GLUCOSE_CONTEXTS, VitalsCreate, VitalsUpdate

TIME_HELP = "an ISO 8601 date and time with a time zone, such as 2026-12-05T08:30:00Z"


@dataclass(frozen=True)
class Field:
    """A value an agent sets.

    kind is integer, number, text, choice, tags, date (a calendar day), time (a
    wall-clock time without a zone) or datetime (an instant, with a zone).
    """

    name: str
    kind: str
    description: str
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    max_length: Optional[int] = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Writable:  # pylint: disable=too-many-instance-attributes
    """A kind of record agents can create and update, and exactly what they may set."""

    kind: str
    crud: Any
    create_schema: type[BaseModel]
    update_schema: type[BaseModel]
    fields: tuple[Field, ...]
    required: tuple[str, ...]
    create_title: str
    update_title: str
    create_description: str
    update_description: str
    # References set by opaque id; read output shows them under the same key
    links: tuple[Ref, ...] = ()
    # Values the web form adds to a new record without asking the person
    fill_on_create: Optional[Callable[[Session, int], dict[str, Any]]] = None

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields) + tuple(
            link.key for link in self.links
        )


def _profile_height(db: Session, patient_id: int) -> dict[str, Any]:
    """The web form copies the patient's height (inches) into every new reading."""
    height = db.scalar(select(Patient.height).where(Patient.id == patient_id))
    return {} if height is None else {"height": height}


_VITALS_UNITS = (
    "Values are in the stored units: temperature in degrees Fahrenheit, weight in "
    "pounds, blood glucose in mg/dL. Convert other units first."
)

_CHANGES_ONLY = "Only the fields in changes are written; null clears one."
_AS_READ = (
    "Send the record's updated_at exactly as get_record or the last write gave it, "
    "every digit and the Z: if the record changed since, nothing is written. "
    "Returns the updated record."
)

# The visit form's own lists; the backend takes any text, agents only these
_VISIT_TYPES = (
    "annual checkup",
    "follow-up",
    "consultation",
    "emergency",
    "preventive care",
    "routine visit",
    "specialist referral",
)
_VISIT_PRIORITIES = ("routine", "urgent")
_VISIT_LOCATIONS = (
    "office",
    "hospital",
    "clinic",
    "telehealth",
    "urgent care",
    "emergency room",
    "home",
)

WRITABLES: dict[str, Writable] = {
    spec.kind: spec
    for spec in (
        Writable(
            kind="vitals",
            crud=vitals_crud,
            create_schema=VitalsCreate,
            update_schema=VitalsUpdate,
            fields=(
                Field(
                    "recorded_date",
                    "datetime",
                    f"When the reading was taken, not in the future: {TIME_HELP}.",
                ),
                Field(
                    "systolic_bp",
                    "integer",
                    "Systolic blood pressure, mmHg.",
                    minimum=60,
                    maximum=250,
                ),
                Field(
                    "diastolic_bp",
                    "integer",
                    "Diastolic blood pressure, mmHg.",
                    minimum=30,
                    maximum=150,
                ),
                Field(
                    "heart_rate",
                    "integer",
                    "Heart rate, beats per minute.",
                    minimum=30,
                    maximum=250,
                ),
                Field(
                    "temperature",
                    "number",
                    "Body temperature in degrees Fahrenheit (°F = °C × 9/5 + 32).",
                    minimum=80,
                    maximum=115,
                ),
                Field(
                    "weight",
                    "number",
                    "Weight in pounds (lb = kg × 2.20462).",
                    minimum=1,
                    maximum=992,
                ),
                Field(
                    "oxygen_saturation",
                    "number",
                    "Oxygen saturation (SpO2), percent.",
                    minimum=70,
                    maximum=100,
                ),
                Field(
                    "respiratory_rate",
                    "integer",
                    "Breaths per minute.",
                    minimum=8,
                    maximum=50,
                ),
                Field(
                    "blood_glucose",
                    "number",
                    "Blood glucose in mg/dL (mg/dL = mmol/L × 18.016).",
                    minimum=20,
                    maximum=800,
                ),
                Field(
                    "a1c",
                    "number",
                    "Hemoglobin A1C, percent.",
                    minimum=0,
                    maximum=20,
                ),
                Field(
                    "glucose_context",
                    "choice",
                    "When the blood glucose was measured.",
                    choices=tuple(sorted(VALID_GLUCOSE_CONTEXTS)),
                ),
                Field(
                    "pain_scale",
                    "integer",
                    "Pain from 0 (none) to 10 (worst).",
                    minimum=0,
                    maximum=10,
                ),
                Field(
                    "location",
                    "text",
                    "Where the reading was taken.",
                    max_length=100,
                ),
                Field(
                    "device_used",
                    "text",
                    "The device that took the reading.",
                    max_length=100,
                ),
                Field("notes", "text", "Notes about the reading.", max_length=5000),
            ),
            required=("recorded_date",),
            links=(PRACTITIONER_REF,),
            fill_on_create=_profile_height,
            create_title="Record vitals",
            update_title="Update vitals",
            create_description=(
                "Record a vitals reading for a patient. "
                f"{_VITALS_UNITS} Height is copied from the patient's profile, as in "
                "the web app; height and BMI are not sent. Returns the new record."
            ),
            update_description=(
                f"Change fields of a vitals record. {_CHANGES_ONLY} {_VITALS_UNITS} "
                f"{_AS_READ}"
            ),
        ),
        Writable(
            kind="visits",
            crud=encounter_crud,
            create_schema=EncounterCreate,
            update_schema=EncounterUpdate,
            fields=(
                Field("reason", "text", "Why the visit happened.", max_length=200),
                Field(
                    "date",
                    "date",
                    "The day of the visit, as YYYY-MM-DD. A future day is an "
                    "upcoming visit.",
                ),
                Field(
                    "visit_time",
                    "time",
                    "Start time as MediKeep shows it, HH:MM with no time zone; "
                    "without one the visit lasts all day.",
                ),
                Field("visit_type", "choice", "Kind of visit.", choices=_VISIT_TYPES),
                Field("priority", "choice", "How urgent.", choices=_VISIT_PRIORITIES),
                Field(
                    "location",
                    "choice",
                    "Where the visit happens.",
                    choices=_VISIT_LOCATIONS,
                ),
                Field(
                    "chief_complaint",
                    "text",
                    "The main complaint or symptom.",
                    max_length=500,
                ),
                Field(
                    "duration_minutes",
                    "integer",
                    "Length of the visit in minutes.",
                    minimum=1,
                    maximum=600,
                ),
                Field(
                    "diagnosis",
                    "text",
                    "Diagnosis or assessment; Markdown.",
                    max_length=5000,
                ),
                Field(
                    "treatment_plan",
                    "text",
                    "Treatment plan; Markdown.",
                    max_length=5000,
                ),
                Field(
                    "follow_up_instructions",
                    "text",
                    "Follow-up instructions; Markdown.",
                    max_length=5000,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
                Field(
                    "tags",
                    "tags",
                    "The visit's labels, replacing any it has. Stored in lower case "
                    "with spaces as hyphens; letters, numbers and . - : only.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("reason", "date"),
            links=(PRACTITIONER_REF, CONDITION_REF),
            create_title="Record visit",
            update_title="Update visit",
            create_description=(
                "Record a visit for a patient, past or upcoming. "
                "Reminders cannot be set here; they are set in MediKeep. Returns the "
                "new record."
            ),
            update_description=(
                f"Change fields of a visit. {_CHANGES_ONLY} Reminders are changed "
                "only in MediKeep, but reminders the person has turned on stay on: "
                "changing the date, start time or reason changes when they are sent "
                "and what they say, and a visit with reminders in hours or minutes "
                f"must keep a start time. {_AS_READ}"
            ),
        ),
    )
}


def _check() -> None:
    """Fail at import if a writable kind names a field its model or schema lacks, or
    has a cross-field rule that its update schema does not repeat in MERGED_RULES.

    An update of a record with an old fault checks only the sent fields, so such a
    rule then rests on MERGED_RULES, which the CRUD layer runs.
    """
    if set(WRITABLES) != WRITABLE_CATEGORIES:
        raise RuntimeError("Writable kinds and WRITABLE_CATEGORIES differ")
    for spec in WRITABLES.values():
        category = REGISTRY.get(spec.kind)
        if category is None or category.scope != spec.kind:
            raise RuntimeError(f"{spec.kind}: not a kind with its own scope")
        validators = spec.create_schema.__pydantic_decorators__.model_validators
        if any(v.info.mode == "after" for v in validators.values()) and not getattr(
            spec.update_schema, "MERGED_RULES", None
        ):
            raise RuntimeError(f"{spec.kind}: updates would skip a cross-field rule")
        columns = category.model.__table__.columns
        names = [f.name for f in spec.fields] + [link.column for link in spec.links]
        for name in names:
            if (
                name not in columns
                or name not in spec.create_schema.model_fields
                or name not in spec.update_schema.model_fields
            ):
                raise RuntimeError(f"{spec.kind}: {name} is not a writable column")
        for name in spec.required:
            if name not in {f.name for f in spec.fields}:
                raise RuntimeError(f"{spec.kind}: required {name} is not a field")


_check()
