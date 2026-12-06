"""What agents can create and update: for each writable kind, exactly the fields.

Each list is written by hand, with types, units and ranges: the fields the web form
offers, and nothing the server or the form works out itself. app.mcp.writes does the
checking and the writing.
"""

from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.crud.encounter import encounter as encounter_crud
from app.core.constants import (
    LAB_TEST_COMPONENT_CATEGORIES,
    LAB_TEST_COMPONENT_LIMITS,
    LAB_TEST_COMPONENT_QUALITATIVE_VALUES,
    LAB_TEST_COMPONENT_RESULT_TYPES,
    LAB_TEST_COMPONENT_STATUSES,
)
from app.crud.lab_result import lab_result as lab_result_crud
from app.crud.lab_test_component import lab_test_component as component_crud
from app.crud.medication import medication as medication_crud
from app.crud.procedure import procedure as procedure_crud
from app.crud.vitals import vitals as vitals_crud
from app.mcp.registry import (
    CONDITION_REF,
    PHARMACY_REF,
    PRACTITIONER_REF,
    REGISTRY,
    Ref,
)
from app.mcp.result import ToolError
from app.mcp.scopes import WRITABLE_CATEGORIES
from app.models.activity_log import EntityType
from app.models.enums import (
    get_all_medication_statuses,
    get_all_medication_types,
    get_all_procedure_outcomes,
    get_all_procedure_statuses,
)
from app.models.labs import LabTestComponent
from app.models.patient import Patient
from app.schemas.encounter import EncounterCreate, EncounterUpdate
from app.schemas.lab_result import LabResultCreate, LabResultUpdate
from app.schemas.lab_test_component import (
    LabTestComponentCreate,
    LabTestComponentUpdate,
)
from app.services.lab_component_status import calculate_component_status
from app.schemas.medication import VALID_ROUTES, MedicationCreate, MedicationUpdate
from app.schemas.procedure import (
    MAX_DURATION_MINUTES,
    ProcedureCreate,
    ProcedureUpdate,
)
from app.schemas.vitals import VALID_GLUCOSE_CONTEXTS, VitalsCreate, VitalsUpdate

TIME_HELP = "an ISO 8601 date and time with a time zone, such as 2026-12-05T08:30:00Z"


@dataclass(frozen=True)
class Field:  # pylint: disable=too-many-instance-attributes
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
    # The column cannot be null and the field is not required: left out of a new
    # record it gets its default, and an update cannot clear it
    non_nullable: bool = False


@dataclass(frozen=True)
class Parent:
    """The record an inner row belongs to: its tools are scoped through it."""

    # The create tool's argument that names the parent
    key: str
    kind: str
    foreign_key: str
    # The inner row's own model, activity type and name
    model: type
    entity_type: str
    label: str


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
    # Refuses an update the web form would not offer, given the stored record (locked)
    # and the fields sent; raises ToolError
    check_update: Optional[Callable[[Session, Any, dict[str, Any]], None]] = None
    # An inner row: set, and its tools take the parent's id and are granted by the
    # parent's scope. Refuses a parent the form would not add rows to (the parent
    # is locked); raises ToolError
    parent: Optional[Parent] = None
    check_parent: Optional[Callable[[Session, Any], None]] = None
    # What a write sets besides what was sent: a value worked out from the stored
    # values (empty for a new record) and the fields sent
    follow_on_change: Optional[
        Callable[[Mapping[str, Any], dict[str, Any]], dict[str, Any]]
    ] = None

    @property
    def scope(self) -> str:
        """The access scope that grants the tools."""
        return REGISTRY[self.parent.kind].scope if self.parent else self.kind

    @property
    def model(self) -> type:
        return self.parent.model if self.parent else REGISTRY[self.kind].model

    @property
    def entity_type(self) -> str:
        return (
            self.parent.entity_type if self.parent else REGISTRY[self.kind].entity_type
        )

    @property
    def label(self) -> str:
        return self.parent.label if self.parent else REGISTRY[self.kind].label

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields) + tuple(
            link.key for link in self.links
        )

    @property
    def never_null(self) -> tuple[str, ...]:
        """The fields an update cannot clear."""
        return self.required + tuple(f.name for f in self.fields if f.non_nullable)


def _profile_height(db: Session, patient_id: int) -> dict[str, Any]:
    """The web form copies the patient's height (inches) into every new reading."""
    height = db.scalar(select(Patient.height).where(Patient.id == patient_id))
    return {} if height is None else {"height": height}


def _new_medication_is_active(_db: Session, _patient_id: int) -> dict[str, Any]:
    """The web form starts a new medication as active, and never saves it without one."""
    return {"status": "active"}


# A lab result with components (or flagged as a panel) keeps its results in them: the
# web form hides these fields for it, so a value saved here could not be seen or edited
_PANEL_HIDDEN = (
    "labs_result",
    "value",
    "unit",
    "ref_range_min",
    "ref_range_max",
    "ref_range_text",
)


def _results_belong_to_components(db: Session, row: Any, sent: dict[str, Any]) -> None:
    """Refuse a value for a field of a lab result's own single result, if it has
    components. Clearing one is allowed: it only removes what the form hides."""
    named = [name for name in _PANEL_HIDDEN if sent.get(name) is not None]
    if not named:
        return
    components = db.scalar(
        select(func.count())  # pylint: disable=not-callable
        .select_from(LabTestComponent)
        .where(LabTestComponent.lab_result_id == row.id)
    )
    if row.is_panel or components:
        raise ToolError(
            f"{', '.join(named)} cannot be set on a lab result that has components: "
            "its results belong to the components, and MediKeep does not show these."
        )


def _single_result_has_no_components(db: Session, lab: Any) -> None:
    """Refuse components for a lab result that holds one result of its own.

    The form hides its components editor for such a result (no components, not a
    panel, a value or interpretation set), so what an agent added would not show.
    """
    if lab.is_panel or not (lab.value is not None or (lab.labs_result or "").strip()):
        return
    # pylint: disable-next=not-callable
    count = func.count(LabTestComponent.id)
    if not db.scalar(select(count).where(LabTestComponent.lab_result_id == lab.id)):
        raise ToolError(
            "This lab result holds a single result of its own (a value or "
            "interpretation), and MediKeep does not add components to such a result. "
            "Clear its value and interpretation first, or record a new lab result."
        )


# What a component's status is worked out from; the web form recalculates it whenever
# one of these changes, and shows it read-only
_STATUS_INPUTS = (
    "result_type",
    "value",
    "qualitative_value",
    "ref_range_min",
    "ref_range_max",
    "ref_range_text",
)


def status_of(values: dict[str, Any]) -> Optional[str]:
    """The status a component with these values has, as the form works it out."""
    return calculate_component_status(
        use_range_text=True, **{name: values.get(name) for name in _STATUS_INPUTS}
    )


def _status_follows_inputs(
    stored: Mapping[str, Any], sent: dict[str, Any]
) -> dict[str, Any]:
    """The status to save beside what was sent, if any.

    A status the agent sent stands, whatever else it changed. Null asks for it to be
    worked out again: from the result if it can be, else cleared. With no status sent,
    it is worked out again when anything it follows was sent and it can be; where
    nothing can be compared the stored status is left alone, as the agent named no
    status.
    """
    if sent.get("status") is not None:
        return {}
    asked = "status" in sent
    if not asked and not any(name in sent for name in _STATUS_INPUTS):
        return {}
    status = status_of({**stored, **sent})
    return {} if status is None and not asked else {"status": status}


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

# The lab result form's own lists; the backend also takes "stat" as a test type
_LAB_CATEGORIES = (
    "blood work",
    "hematology",
    "imaging",
    "pathology",
    "microbiology",
    "chemistry",
    "hepatology",
    "immunology",
    "genetics",
    "cardiology",
    "pulmonology",
    "hearing",
    "stomatology",
    "other",
)
_LAB_TEST_TYPES = ("routine", "urgent", "emergency", "follow-up", "screening")
_LAB_STATUSES = ("ordered", "in-progress", "completed", "cancelled")
_LAB_INTERPRETATIONS = (
    "normal",
    "abnormal",
    "critical",
    "high",
    "low",
    "borderline",
    "inconclusive",
)
_LAB_VALUE_LIMIT = 1e15
_MAX_COMPONENTS = LAB_TEST_COMPONENT_LIMITS["MAX_BULK_COMPONENTS"]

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
            kind="lab_results",
            crud=lab_result_crud,
            create_schema=LabResultCreate,
            update_schema=LabResultUpdate,
            fields=(
                Field(
                    "test_name",
                    "text",
                    "The test or panel, such as Complete Blood Count.",
                    max_length=200,
                ),
                Field(
                    "test_code",
                    "text",
                    "An optional code for the test, such as a LOINC code; stored in "
                    "capitals.",
                    max_length=50,
                ),
                Field(
                    "test_category",
                    "choice",
                    "The kind of test.",
                    choices=_LAB_CATEGORIES,
                ),
                Field(
                    "test_type",
                    "choice",
                    "How the test was ordered.",
                    choices=_LAB_TEST_TYPES,
                ),
                Field(
                    "facility",
                    "text",
                    "The laboratory or facility.",
                    max_length=300,
                ),
                Field(
                    "status",
                    "choice",
                    "Where the order stands; a new result is ordered unless this is "
                    "set. It cannot be cleared.",
                    choices=_LAB_STATUSES,
                    non_nullable=True,
                ),
                Field(
                    "labs_result",
                    "choice",
                    "The overall interpretation of the result.",
                    choices=_LAB_INTERPRETATIONS,
                ),
                Field(
                    "ordered_date",
                    "date",
                    "The day the test was ordered, as YYYY-MM-DD.",
                ),
                Field(
                    "completed_date",
                    "date",
                    "The day the result came back, as YYYY-MM-DD; not before the "
                    "ordered date.",
                ),
                Field(
                    "value",
                    "number",
                    "A single numeric result, stored as entered in the unit given. "
                    "The separate results of a panel cannot be written yet.",
                    minimum=-_LAB_VALUE_LIMIT,
                    maximum=_LAB_VALUE_LIMIT,
                ),
                Field("unit", "text", "The unit of value, as printed.", max_length=50),
                Field(
                    "ref_range_min",
                    "number",
                    "The low end of the reference range, in the unit of value.",
                ),
                Field(
                    "ref_range_max",
                    "number",
                    "The high end of the reference range, in the unit of value; "
                    "above the low end.",
                ),
                Field(
                    "ref_range_text",
                    "text",
                    "The reference range as printed, such as < 200.",
                    max_length=500,
                ),
                Field("notes", "text", "Free-text notes.", max_length=5000),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("test_name",),
            links=(PRACTITIONER_REF,),
            create_title="Record lab result",
            update_title="Update lab result",
            create_description=(
                "Record a lab test order or result for a patient. Numbers are stored "
                "as entered, in the unit given, so send the unit printed on the "
                "report. Returns the new record."
            ),
            update_description=(
                f"Change fields of a lab result. {_CHANGES_ONLY} A result with "
                "components keeps its results in them, so its own value, unit, "
                "reference range and interpretation cannot be set. "
                f"{_AS_READ}"
            ),
            check_update=_results_belong_to_components,
        ),
        Writable(
            kind="lab_components",
            crud=component_crud,
            create_schema=LabTestComponentCreate,
            update_schema=LabTestComponentUpdate,
            fields=(
                Field(
                    "test_name",
                    "text",
                    "The test, such as Glucose or LDL Cholesterol.",
                    max_length=LAB_TEST_COMPONENT_LIMITS["MAX_TEST_NAME_LENGTH"],
                ),
                Field(
                    "abbreviation",
                    "text",
                    "A short name such as WBC; stored in capitals.",
                    max_length=LAB_TEST_COMPONENT_LIMITS["MAX_ABBREVIATION_LENGTH"],
                ),
                Field(
                    "test_code",
                    "text",
                    "An optional code for the test, such as a LOINC code; stored in "
                    "capitals.",
                    max_length=LAB_TEST_COMPONENT_LIMITS["MAX_TEST_CODE_LENGTH"],
                ),
                Field(
                    "result_type",
                    "choice",
                    "quantitative (a number, the default), qualitative (positive, "
                    "negative and so on) or textual (free text, as in an imaging "
                    "report).",
                    choices=tuple(LAB_TEST_COMPONENT_RESULT_TYPES),
                ),
                Field(
                    "value",
                    "number",
                    "The numeric result, stored as entered in the unit given; for a "
                    "quantitative result only.",
                    minimum=-_LAB_VALUE_LIMIT,
                    maximum=_LAB_VALUE_LIMIT,
                ),
                Field(
                    "unit",
                    "text",
                    "The unit of value, as printed.",
                    max_length=LAB_TEST_COMPONENT_LIMITS["MAX_UNIT_LENGTH"],
                ),
                Field(
                    "qualitative_value",
                    "choice",
                    "The result of a qualitative test.",
                    choices=tuple(LAB_TEST_COMPONENT_QUALITATIVE_VALUES),
                ),
                Field(
                    "textual_value",
                    "text",
                    "The result of a textual test.",
                    # The schemas' own limit, written inline in both of them
                    max_length=5000,
                ),
                Field(
                    "ref_range_min",
                    "number",
                    "The low end of the reference range, in the unit of value.",
                    minimum=-_LAB_VALUE_LIMIT,
                    maximum=_LAB_VALUE_LIMIT,
                ),
                Field(
                    "ref_range_max",
                    "number",
                    "The high end of the reference range, in the unit of value; "
                    "above the low end.",
                    minimum=-_LAB_VALUE_LIMIT,
                    maximum=_LAB_VALUE_LIMIT,
                ),
                Field(
                    "ref_range_text",
                    "text",
                    "The reference range as printed, such as 70-99 or < 200. The "
                    "status is worked out from it when the low and high ends are "
                    "empty.",
                    max_length=LAB_TEST_COMPONENT_LIMITS["MAX_REF_RANGE_TEXT_LENGTH"],
                ),
                Field(
                    "status",
                    "choice",
                    "How the result reads against its reference range: normal, "
                    "abnormal, critical, high, low or borderline. Left out, it is "
                    "worked out from the value and reference range, as MediKeep "
                    "does; send it to record a flag the report gives. Null works it "
                    "out again.",
                    choices=tuple(LAB_TEST_COMPONENT_STATUSES),
                ),
                Field(
                    "canonical_test_name",
                    "text",
                    "The standard name MediKeep groups this test under to chart it "
                    "across lab results, such as Glucose; the same name for the same "
                    "test everywhere. The web form offers its own list of names; "
                    "other text is accepted.",
                    max_length=LAB_TEST_COMPONENT_LIMITS["MAX_TEST_NAME_LENGTH"],
                ),
                Field(
                    "category",
                    "choice",
                    "The kind of test.",
                    choices=tuple(LAB_TEST_COMPONENT_CATEGORIES),
                ),
                Field(
                    "notes",
                    "text",
                    "Free-text notes.",
                    max_length=LAB_TEST_COMPONENT_LIMITS["MAX_NOTES_LENGTH"],
                ),
            ),
            required=("test_name",),
            create_title="Add lab test components",
            update_title="Update lab test component",
            create_description=(
                "Add test components (the separate results of a panel, such as each "
                "count in a blood count) to a lab result. Send the lab result's id "
                f"and 1 to {_MAX_COMPONENTS} records; all are saved or none. Each "
                "status is worked out from its value and reference range, as MediKeep "
                "does, unless the record sends one. Numbers are stored as entered, in "
                "the unit given. A lab result that holds a "
                "single result of its own (a value or interpretation, with no "
                "components) cannot be given components. Returns the new components "
                "with their ids."
            ),
            update_description=(
                f"Change fields of a lab test component; its id and updated_at are in "
                f"the lab result's components from get_record. {_CHANGES_ONLY} The "
                "status follows the result unless sent: when the value, qualitative "
                "value, result type or reference range is changed it is worked out "
                "again, as MediKeep does, and left as it is if there is nothing to "
                "compare. A status sent with the change stands. Changing the result "
                "type needs the new type's result sent with it (value, "
                "qualitative_value or textual_value) and the old type's fields set to "
                "null. A quantitative value cannot be cleared. "
                f"{_AS_READ}"
            ),
            parent=Parent(
                key="lab_result",
                kind="lab_results",
                foreign_key="lab_result_id",
                model=LabTestComponent,
                entity_type=EntityType.LAB_TEST_COMPONENT,
                label="Test component",
            ),
            check_parent=_single_result_has_no_components,
            follow_on_change=_status_follows_inputs,
        ),
        Writable(
            kind="medications",
            crud=medication_crud,
            create_schema=MedicationCreate,
            update_schema=MedicationUpdate,
            fields=(
                Field(
                    "medication_name",
                    "text",
                    "The medication, such as Lisinopril; 2 to 100 characters.",
                    max_length=100,
                ),
                Field(
                    "alternative_name",
                    "text",
                    "Another name for it, such as the brand or generic name; 2 to 100 "
                    "characters.",
                    max_length=100,
                ),
                Field(
                    "medication_type",
                    "choice",
                    "The kind of medication; a new one is a prescription unless this "
                    "is set. It cannot be cleared.",
                    choices=tuple(get_all_medication_types()),
                    non_nullable=True,
                ),
                Field(
                    "dosage",
                    "text",
                    "The dose, as written on the label, such as 10 mg.",
                    max_length=50,
                ),
                Field(
                    "frequency",
                    "text",
                    "How often it is taken, such as twice daily.",
                    max_length=50,
                ),
                Field("route", "choice", "How it is taken.", choices=VALID_ROUTES),
                Field(
                    "indication",
                    "text",
                    "What it is taken for, such as high blood pressure.",
                    max_length=500,
                ),
                Field(
                    "status",
                    "choice",
                    "Whether it is being taken; a new medication is active unless "
                    "this is set. Reminders are sent only for an active medication.",
                    choices=tuple(get_all_medication_statuses()),
                ),
                Field(
                    "effective_period_start",
                    "date",
                    "The day it was started, as YYYY-MM-DD.",
                ),
                Field(
                    "effective_period_end",
                    "date",
                    "The day it ends or ended, as YYYY-MM-DD; not before the start.",
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=1000),
                Field(
                    "side_effects",
                    "text",
                    "Side effects the person has had; Markdown.",
                    max_length=1000,
                ),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("medication_name",),
            links=(PRACTITIONER_REF, PHARMACY_REF),
            fill_on_create=_new_medication_is_active,
            create_title="Record medication",
            update_title="Update medication",
            create_description=(
                "Record a medication for a patient. A new medication is active unless "
                "its status says otherwise. Reminders cannot be set here; they are "
                "set in MediKeep. Returns the new record."
            ),
            update_description=(
                f"Change fields of a medication. {_CHANGES_ONLY} Reminders are "
                "changed only in MediKeep, but reminders the person has turned on "
                "stay on: they are sent only for an active medication between its "
                "start and end dates, so changing the status or either date can stop "
                "or restart them, and changing the name or dosage changes what they "
                f"say. {_AS_READ}"
            ),
        ),
        Writable(
            kind="procedures",
            crud=procedure_crud,
            create_schema=ProcedureCreate,
            update_schema=ProcedureUpdate,
            fields=(
                Field(
                    "procedure_name",
                    "text",
                    "The procedure, such as Appendectomy; 2 to 300 characters.",
                    max_length=300,
                ),
                Field(
                    "procedure_type",
                    "text",
                    "The kind of procedure, such as surgical or diagnostic.",
                    max_length=50,
                ),
                Field(
                    "procedure_code",
                    "text",
                    "A code for the procedure, such as its CPT code.",
                    max_length=50,
                ),
                Field(
                    "date",
                    "date",
                    "The day it was or will be done, as YYYY-MM-DD. A day after "
                    "today is accepted only for a scheduled, postponed or cancelled "
                    "procedure, and then at most 10 years ahead.",
                ),
                Field(
                    "status",
                    "choice",
                    "Where the procedure stands. A completed or in-progress "
                    "procedure cannot be dated after today. It cannot be cleared.",
                    choices=tuple(get_all_procedure_statuses()),
                ),
                Field(
                    "outcome",
                    "choice",
                    "How it went.",
                    choices=tuple(get_all_procedure_outcomes()),
                ),
                Field(
                    "description",
                    "text",
                    "What the procedure involved; Markdown.",
                    max_length=5000,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
                Field(
                    "facility",
                    "text",
                    "Where it was done, such as the hospital's name.",
                    max_length=300,
                ),
                Field(
                    "procedure_setting",
                    "text",
                    "The setting, such as outpatient or inpatient.",
                    max_length=100,
                ),
                Field(
                    "procedure_complications",
                    "text",
                    "Complications that came up; Markdown.",
                    max_length=500,
                ),
                Field(
                    "procedure_duration",
                    "integer",
                    "How long it took, in minutes.",
                    minimum=1,
                    maximum=MAX_DURATION_MINUTES,
                ),
                Field(
                    "anesthesia_type",
                    "text",
                    "The anesthesia used, such as general or local.",
                    max_length=100,
                ),
                Field(
                    "anesthesia_notes",
                    "text",
                    "Notes about the anesthesia; Markdown.",
                    max_length=5000,
                ),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("procedure_name", "date", "status"),
            links=(PRACTITIONER_REF,),
            create_title="Record procedure",
            update_title="Update procedure",
            create_description=(
                "Record a procedure for a patient, past or scheduled. The name, "
                "date and status are required: a new procedure is not given a "
                "status for you. Returns the new record."
            ),
            update_description=(
                f"Change fields of a procedure. {_CHANGES_ONLY} A change of the "
                "date or status is checked against the other as stored: moving a "
                "scheduled procedure's status to completed needs a date that is "
                f"not after today. {_AS_READ}"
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


def _check_owner(spec: Writable) -> None:
    """A kind is its own scope, or an inner row of a record that is shown with its id."""
    if spec.parent is None:
        category = REGISTRY.get(spec.kind)
        if category is None or category.scope != spec.kind:
            raise RuntimeError(f"{spec.kind}: not a kind with its own scope")
        return
    owner = REGISTRY.get(spec.parent.kind)
    child = next(
        (c for c in owner.children if c.kind == spec.kind) if owner else iter(()),
        None,
    )
    if child is None or child.model is not spec.parent.model:
        raise RuntimeError(f"{spec.kind}: not an inner row of {spec.parent.kind}")
    if child.foreign_key != spec.parent.foreign_key or owner.scope not in (
        WRITABLE_CATEGORIES
    ):
        raise RuntimeError(f"{spec.kind}: not tied to {spec.parent.kind}")


def _check() -> None:
    """Fail at import if a writable kind names a field its model or schema lacks, or
    has a cross-field rule that its update schema does not repeat in MERGED_RULES.

    An update of a record with an old fault checks only the sent fields, so such a
    rule then rests on MERGED_RULES, which the CRUD layer runs.
    """
    if {spec.scope for spec in WRITABLES.values()} != WRITABLE_CATEGORIES:
        raise RuntimeError("Writable kinds and WRITABLE_CATEGORIES differ")
    for spec in WRITABLES.values():
        _check_owner(spec)
        validators = spec.create_schema.__pydantic_decorators__.model_validators
        if any(v.info.mode == "after" for v in validators.values()) and not getattr(
            spec.update_schema, "MERGED_RULES", None
        ):
            raise RuntimeError(f"{spec.kind}: updates would skip a cross-field rule")
        columns = spec.model.__table__.columns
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
        for field in spec.fields:
            if not columns[field.name].nullable and field.name not in spec.never_null:
                raise RuntimeError(
                    f"{spec.kind}: {field.name} cannot be null, so it must be "
                    "required or non_nullable"
                )


_check()
