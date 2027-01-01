"""What agents can create and update: for each writable kind, exactly the fields.

Each list is written by hand, with types, units and ranges: the fields the web form
offers, and nothing the server or the form works out itself. app.mcp.writes does the
checking and the writing.
"""

from dataclasses import dataclass, replace
from typing import Any, Callable, ClassVar, Mapping, Optional

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.utils.datetime_utils import facility_date, get_facility_today
from app.crud.allergy import allergy as allergy_crud
from app.crud.blood_donation import blood_donation as blood_donation_crud
from app.crud.condition import condition as condition_crud
from app.crud.emergency_contact import emergency_contact as emergency_contact_crud
from app.crud.encounter import encounter as encounter_crud
from app.crud.family_condition import family_condition as family_condition_crud
from app.crud.family_member import family_member as family_member_crud
from app.crud.imaging_study import imaging_study as imaging_study_crud
from app.crud.immunization import immunization as immunization_crud
from app.crud.injury import injury as injury_crud
from app.crud.insurance import insurance as insurance_crud
from app.core.constants import (
    LAB_TEST_COMPONENT_CATEGORIES,
    LAB_TEST_COMPONENT_LIMITS,
    LAB_TEST_COMPONENT_QUALITATIVE_VALUES,
    LAB_TEST_COMPONENT_RESULT_TYPES,
    LAB_TEST_COMPONENT_STATUSES,
)
from app.core.http.error_handling import ConflictException
from app.crud.lab_result import lab_result as lab_result_crud
from app.crud.lab_test_component import lab_test_component as component_crud
from app.crud.medical_equipment import medical_equipment as equipment_crud
from app.crud.medication import medication as medication_crud
from app.crud.patient import patient as patient_crud
from app.crud.pharmacy import pharmacy as pharmacy_crud
from app.crud.practice import practice as practice_crud
from app.crud.practitioner import practitioner as practitioner_crud
from app.crud.procedure import procedure as procedure_crud
from app.crud.symptom import symptom_occurrence as occurrence_crud
from app.crud.symptom import symptom_parent as symptom_crud
from app.crud.treatment import treatment as treatment_crud
from app.crud.vitals import ensure_not_donation_reading
from app.crud.vitals import vitals as vitals_crud
from app.mcp.fields import Field
from app.mcp.ids import PREFIXES
from app.mcp.patients import PHYSICIAN_REF, patient_profiles
from app.mcp.principal import McpPrincipal
from app.mcp.records import patient_statement
from app.mcp.registry import (
    CONDITION_REF,
    MEDICATION_REF,
    PHARMACY_REF,
    PRACTICE_REF,
    PRACTITIONER_REF,
    REGISTRY,
    Ref,
)
from app.mcp.result import ToolError
from app.mcp.scopes import WRITABLE_CATEGORIES, AccessLevel, level_of
from app.models.activity_log import EntityType
from app.models.clinical import SymptomOccurrence
from app.models.enums import (
    get_all_allergy_statuses,
    get_all_condition_statuses,
    get_all_condition_types,
    get_all_donation_types,
    get_all_family_relationships,
    get_all_injury_statuses,
    get_all_laterality_values,
    get_all_medication_statuses,
    get_all_medication_types,
    get_all_procedure_outcomes,
    get_all_procedure_statuses,
    get_all_relationship_to_self,
    get_all_severity_levels,
    InsuranceStatus,
    InsuranceType,
    TreatmentStatus,
)
from app.models.family import FamilyCondition
from app.models.injuries import InjuryType
from app.models.labs import LabTestComponent
from app.models.patient import Patient
from app.models.practice import MedicalSpecialty
from app.api.v1.endpoints.patient_management import (
    PatientCreateRequest,
    PatientUpdateRequest,
)
from app.schemas.allergy import AllergyCreate, AllergyUpdate
from app.schemas.blood_donation import BloodDonationCreate, BloodDonationUpdate
from app.schemas.condition import ConditionCreate, ConditionUpdate
from app.schemas.emergency_contact import (
    CONTACT_RELATIONSHIPS,
    EmergencyContactCreate,
    EmergencyContactUpdate,
)
from app.schemas.encounter import EncounterCreate, EncounterUpdate
from app.schemas.family_condition import (
    VALID_FAMILY_CONDITION_STATUSES,
    FamilyConditionCreate,
    FamilyConditionUpdate,
)
from app.schemas.family_member import FamilyMemberCreate, FamilyMemberUpdate
from app.schemas.imaging_study import (
    NOTES_MAX_LENGTH,
    REPORT_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    ImagingStudyUpdate,
)
from app.schemas.immunization import (
    MAX_DOSE_NUMBER,
    VALID_ROUTES as IMMUNIZATION_ROUTES,
    ImmunizationCreate,
    ImmunizationUpdate,
)
from app.schemas.injury import InjuryCreate, InjuryUpdate
from app.schemas.symptom import (
    VALID_IMPACT_LEVELS,
    VALID_SYMPTOM_SEVERITIES,
    VALID_SYMPTOM_STATUSES,
    SymptomCreate,
    SymptomOccurrenceCreate,
    SymptomOccurrenceUpdate,
    SymptomUpdate,
)
from app.schemas.insurance import (
    HOLDER_RELATIONSHIPS,
    InsuranceCreate,
    InsuranceUpdate,
    check_coverage_details,
)
from app.schemas.lab_result import LabResultCreate, LabResultUpdate
from app.schemas.lab_test_component import (
    LabTestComponentCreate,
    LabTestComponentUpdate,
)
from app.services.lab_component_status import calculate_component_status
from app.schemas.medical_equipment import (
    EQUIPMENT_STATUSES,
    EQUIPMENT_TYPES,
    MedicalEquipmentCreate,
    MedicalEquipmentUpdate,
)
from app.schemas.medication import VALID_ROUTES, MedicationCreate, MedicationUpdate
from app.schemas.pharmacy import PharmacyCreate, PharmacyUpdate
from app.schemas.practice import PracticeCreate, PracticeUpdate
from app.schemas.practitioner import PractitionerCreate, PractitionerUpdate
from app.schemas.procedure import (
    MAX_DURATION_MINUTES,
    ProcedureCreate,
    ProcedureUpdate,
)
from app.schemas.treatment import (
    VALID_TREATMENT_MODES,
    TreatmentCreate,
    TreatmentUpdate,
)
from app.schemas.vitals import VALID_GLUCOSE_CONTEXTS, VitalsCreate, VitalsUpdate

TIME_HELP = "an ISO 8601 date and time with a time zone, such as 2026-12-05T08:30:00Z"
# The day a date that may not be in the future is meant to be held to: the person's,
# not the server's
_TODAY = "today in the person's own time zone"


@dataclass(frozen=True)
class Lookup:
    """A value picked by name from a shared list that agents cannot add to."""

    # What the agent sends, as read output shows it, and the column that holds the
    # entry's id
    key: str
    column: str
    # The list's model, with an id and a name
    model: type
    description: str
    # Only entries marked is_active are offered; a record may keep the one it has
    active_only: bool = False


@dataclass(frozen=True)
class Standalone:  # pylint: disable=too-many-instance-attributes
    """A writable that is not one of the registry's kinds, such as the patient profile:
    it says for itself what a registry entry says of a kind, and how its row is found.
    """

    scope: str
    model: type
    entity_type: str
    label: str
    # The kind its opaque ids are made with, how an update's id is described, and the
    # tool that reads it (which gives the updated_at an update needs)
    id_kind: str
    id_description: str
    reading: str
    # The row an id names, if it is in the token's scope (select statement)
    statement: Callable[[McpPrincipal, int], Any]
    # The patient the row belongs to, and the answer a write gives
    patient_of: Callable[[Any], int]
    render: Callable[[Session, McpPrincipal, Any], dict[str, Any]]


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
    """A kind of record agents can change and, unless creatable is false, create, and
    exactly what they may set."""

    kind: str
    crud: Any
    create_schema: type[BaseModel]
    update_schema: type[BaseModel]
    fields: tuple[Field, ...]
    required: tuple[str, ...]
    update_title: str
    update_description: str
    # No create tool is offered when false: such records are made another way, and
    # create_schema is then whatever checks the stored record on an update
    creatable: bool = True
    create_title: str = ""
    create_description: str = ""
    # References set by opaque id; read output shows them under the same key
    links: tuple[Ref, ...] = ()
    lookups: tuple[Lookup, ...] = ()
    # Values the web form adds to a new record without asking the person
    # Called with the patient and the values sent
    fill_on_create: Optional[
        Callable[[Session, int, dict[str, Any]], dict[str, Any]]
    ] = None
    # Refuses an update the web form would not offer, given the stored record (locked)
    # and the fields sent; raises ToolError
    check_update: Optional[Callable[[Session, Any, dict[str, Any]], None]] = None
    # Refuses a new record the web form would not save, given the fields sent;
    # raises ToolError
    check_create: Optional[Callable[[dict[str, Any]], None]] = None
    # Refuses an update or delete of a stored record that the CRUD layer would refuse
    # in words meant for a web user. The word says what did not happen
    check_existing: Optional[Callable[[McpPrincipal, Any, str], None]] = None
    # Saves a new record, for a kind whose CRUD takes the patient apart from it
    save_new: Optional[Callable[[Session, int, BaseModel], Any]] = None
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
    # Set for a writable with no registry entry: it says what the entry would
    standalone: Optional[Standalone] = None
    # What a name another record of the kind already has (ignoring case) does:
    # "refuse", or "confirm" to allow it when the agent says it is a different one
    same_name: str = ""

    @property
    def shared(self) -> bool:
        """Whether the records belong to no patient: every user shares them."""
        if self.standalone or self.parent:
            return False
        return not REGISTRY[self.kind].patient_scoped

    @property
    def scope(self) -> str:
        """The access scope that grants the tools."""
        if self.standalone:
            return self.standalone.scope
        return REGISTRY[self.parent.kind if self.parent else self.kind].scope

    @property
    def model(self) -> type:
        if self.standalone:
            return self.standalone.model
        return self.parent.model if self.parent else REGISTRY[self.kind].model

    @property
    def entity_type(self) -> str:
        if self.standalone:
            return self.standalone.entity_type
        return (
            self.parent.entity_type if self.parent else REGISTRY[self.kind].entity_type
        )

    @property
    def label(self) -> str:
        if self.standalone:
            return self.standalone.label
        return self.parent.label if self.parent else REGISTRY[self.kind].label

    @property
    def reading(self) -> str:
        """The tool that reads the record, and so gives the updated_at an update needs."""
        return self.standalone.reading if self.standalone else "get_record"

    @property
    def id_kind(self) -> str:
        """The kind the record's opaque ids are made with."""
        return self.standalone.id_kind if self.standalone else self.kind

    def patient_of(self, row: Any) -> Optional[int]:
        """The patient a stored row belongs to (none for an inner or shared row)."""
        if self.standalone:
            return self.standalone.patient_of(row)
        return None if self.parent or self.shared else row.patient_id

    @property
    def names(self) -> tuple[str, ...]:
        return (
            tuple(f.name for f in self.fields)
            + tuple(link.key for link in self.links)
            + tuple(lookup.key for lookup in self.lookups)
        )

    @property
    def never_null(self) -> tuple[str, ...]:
        """The fields an update cannot clear. A group is cleared key by key."""
        return self.required + tuple(
            f.name for f in self.fields if f.non_nullable or f.kind == "object"
        )


def _profile_height(
    db: Session, patient_id: int, values: dict[str, Any]
) -> dict[str, Any]:
    """The web form copies the patient's height (inches) into a new reading dated
    today. The profile says nothing about the height on an earlier day."""
    recorded = values.get("recorded_date")
    if recorded is None or facility_date(recorded) != get_facility_today():
        return {}
    height = db.scalar(select(Patient.height).where(Patient.id == patient_id))
    return {} if height is None else {"height": height}


def _new_record_is_active(
    _db: Session, _patient_id: int, _values: dict[str, Any]
) -> dict[str, Any]:
    """The web form starts a new medication or condition as active, and never saves it
    without a status."""
    return {"status": "active"}


def _new_treatment_is_planned(
    _db: Session, _patient_id: int, _values: dict[str, Any]
) -> dict[str, Any]:
    """The web form starts a new treatment as planned (the schema alone would make it
    active)."""
    return {"status": "planned"}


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

# Said of every directory tool
_SHARED = (
    "The directory is shared by all users of this MediKeep, so a change shows on "
    "everyone's records: look with list_records before adding."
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

# The immunization form's own list of injection sites; the backend takes any text
_IMMUNIZATION_SITES = (
    "left_arm",
    "right_arm",
    "left_thigh",
    "right_thigh",
    "left_deltoid",
    "right_deltoid",
    "oral",
    "nasal",
)

_DONATION_UNITS = (
    "Values are in the stored units: temperature in degrees Fahrenheit, hemoglobin "
    "in g/dL, blood pressure in mmHg. Convert other units first."
)

_INSURANCE_TYPES = tuple(t.value for t in InsuranceType)


def _amount(name: str, what: str) -> Field:
    return Field(name, "number", f"{what}, in US dollars.", minimum=0)


def _share(name: str, what: str) -> Field:
    return Field(
        name,
        "number",
        f"Percent of {what} care covered, 0 to 100.",
        minimum=0,
        maximum=100,
    )


def _plan_type(name: str, *choices: str) -> Field:
    return Field(name, "choice", "The kind of plan.", choices=choices)


# What a policy covers: the keys the web form shows for each insurance type
_COVERAGE: dict[str, tuple[Field, ...]] = {
    "medical": (
        _plan_type(
            "plan_type", "ppo", "hmo", "epo", "pos", "hdhp", "indemnity", "other"
        ),
        _amount("deductible_individual", "Deductible for one person"),
        _amount("deductible_family", "Deductible for the family"),
        _amount("copay_primary_care", "Copay for primary care"),
        _amount("copay_specialist", "Copay for a specialist"),
        _amount("copay_emergency_room", "Copay for the emergency room"),
        _amount("copay_urgent_care", "Copay for urgent care"),
    ),
    "dental": (
        _plan_type(
            "dental_plan_type", "dppo", "dhmo", "indemnity", "discount", "other"
        ),
        _amount("annual_maximum", "The most paid in a year"),
        _share("preventive_coverage", "preventive"),
        _share("basic_coverage", "basic"),
        _share("major_coverage", "major"),
    ),
    "vision": (
        _plan_type(
            "vision_plan_type",
            "vision_ppo",
            "vision_hmo",
            "vision_discount",
            "other",
        ),
        _amount("exam_copay", "Copay for an eye exam"),
        _amount("frame_allowance", "Allowance for frames"),
        Field("lens_coverage", "text", "How lenses are covered.", max_length=500),
        _amount("contact_allowance", "Allowance for contact lenses"),
    ),
    "prescription": (
        _plan_type(
            "prescription_plan_type",
            "formulary",
            "tiered_copay",
            "medicare_part_d",
            "integrated",
            "other",
        ),
        Field("bin_number", "text", "The card's BIN.", max_length=10),
        Field("pcn_number", "text", "The card's PCN.", max_length=10),
        Field("rxgroup", "text", "The card's Rx group.", max_length=15),
        _amount("copay_generic", "Copay for a generic drug"),
        _amount("copay_brand", "Copay for a brand-name drug"),
        _amount("copay_specialty", "Copay for a specialty drug"),
        Field(
            "pharmacy_network_info",
            "text",
            "Which pharmacies are in the network.",
            max_length=1000,
        ),
    ),
}

# How to reach the insurer: each key, with the insurance types whose form shows it
_INSURER_CONTACT: tuple[tuple[Field, tuple[str, ...]], ...] = (
    (
        Field("customer_service_phone", "phone", "Customer service.", max_length=20),
        _INSURANCE_TYPES,
    ),
    (
        Field("preauth_phone", "phone", "Prior authorization.", max_length=20),
        ("medical",),
    ),
    (
        Field("provider_services_phone", "phone", "For providers.", max_length=20),
        ("medical", "dental"),
    ),
    (
        Field("website_url", "url", "The insurer's web address.", max_length=500),
        _INSURANCE_TYPES,
    ),
    (
        Field("claims_address", "text", "Where claims are sent.", max_length=500),
        ("medical", "dental", "vision"),
    ),
)

_SHOWN_FOR: dict[str, tuple[str, ...]] = {
    **{f.name: (kind,) for kind, keys in _COVERAGE.items() for f in keys},
    **{f.name: kinds for f, kinds in _INSURER_CONTACT},
}


def _for_types(field: Field) -> Field:
    """The key, saying which insurance types have it."""
    kinds = _SHOWN_FOR[field.name]
    only = "" if kinds == _INSURANCE_TYPES else f" Only {', '.join(kinds)}."
    return replace(field, description=f"{field.description}{only}")


# The form will not save prescription insurance without these
_PRESCRIPTION_NUMBERS = ("bin_number", "pcn_number")


def _check_detail_keys(kind: str, sent: Mapping[str, Any]) -> None:
    """Refuse a value for a key the form does not show for this type."""
    for group in ("coverage_details", "contact_info"):
        for name, value in (sent.get(group) or {}).items():
            if value is not None and kind not in _SHOWN_FOR[name]:
                raise ToolError(f"{group}.{name} is not a field of {kind} insurance.")


def _check_insurance(kind: str, sent: Mapping[str, Any]) -> None:
    """Refuse what the web form would not offer for the insurance type."""
    _check_detail_keys(kind, sent)
    if kind != "medical" and sent.get("practitioner"):
        raise ToolError("practitioner can only be set on medical insurance.")


def _check_insurance_change(_db: Session, row: Any, sent: dict[str, Any]) -> None:
    """For an update, which cannot change the type. Clearing is allowed except
    where the form requires a value, and what is already stored is left alone."""
    _check_insurance(row.insurance_type, sent)
    if row.insurance_type != "prescription":
        return
    details = sent.get("coverage_details") or {}
    for name in _PRESCRIPTION_NUMBERS:
        if name in details and details[name] is None:
            raise ToolError(
                f"coverage_details.{name} cannot be cleared on prescription insurance."
            )


def _check_new_insurance(sent: dict[str, Any]) -> None:
    """Refuse a new record the web form would not save."""
    kind = sent.get("insurance_type")
    if kind is None:
        return  # Its schema says so
    _check_insurance(kind, sent)
    details = sent.get("coverage_details") or {}
    if kind == "prescription" and not all(
        details.get(name) for name in _PRESCRIPTION_NUMBERS
    ):
        raise ToolError(
            "Prescription insurance needs coverage_details.bin_number and "
            "coverage_details.pcn_number."
        )


class _AgentInsuranceUpdate(InsuranceUpdate):
    """InsuranceUpdate without the coverage check over the stored row.

    An agent sends single coverage keys, which are laid over the stored ones, so that
    check would refuse a change for a stored value the agent did not send. Each key
    sent is checked by its Field instead.
    """

    MERGED_RULES: ClassVar = tuple(
        rule
        for rule in InsuranceUpdate.MERGED_RULES
        if rule.check is not check_coverage_details
    )


def _check_donation_reading(principal: McpPrincipal, row: Any, outcome: str) -> None:
    """Refuse what the CRUD layer refuses for a reading, saying why to an agent.

    Only a token that can read blood donations is told that there is one.
    """
    try:
        ensure_not_donation_reading(row)
    except ConflictException as e:
        donations = REGISTRY["blood_donations"].scope
        sees_donations = level_of(principal.scopes, donations) >= AccessLevel.READ
        if row.blood_donation_id is None or not sees_donations:
            raise ToolError(f"This reading is locked, so nothing was {outcome}.") from e
        how = (
            "It is removed when the donation is deleted, or when the donation's blood "
            "pressure and temperature are cleared."
            if outcome == "deleted"
            else "Its blood pressure and temperature are changed on the donation."
        )
        raise ToolError(
            f"This reading comes from a blood donation, so nothing was {outcome}. {how}"
        ) from e


def _save_contact(db: Session, patient_id: int, record: BaseModel) -> Any:
    return emergency_contact_crud.create_for_patient(
        db, patient_id=patient_id, obj_in=record
    )


def _patient_profile(
    db: Session, principal: McpPrincipal, row: Patient
) -> dict[str, Any]:
    """The answer to an update of a patient: the profile as list_patients shows it."""
    return {"patient": patient_profiles(db, principal, [row])[0]}


PATIENT_BLOOD_TYPES = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")

WRITABLES: dict[str, Writable] = {
    spec.kind: spec
    for spec in (
        Writable(
            kind="patients",
            crud=patient_crud,
            create_schema=PatientCreateRequest,
            update_schema=PatientUpdateRequest,
            creatable=False,
            standalone=Standalone(
                scope="patient",
                model=Patient,
                entity_type=EntityType.PATIENT,
                label="Patient",
                id_kind="patient",
                id_description="The patient's id from list_patients.",
                reading="get_record or list_patients",
                statement=patient_statement,
                patient_of=lambda row: row.id,
                render=_patient_profile,
            ),
            fields=(
                Field("first_name", "text", "First name.", max_length=100),
                Field("last_name", "text", "Last name.", max_length=100),
                Field(
                    "birth_date",
                    "date",
                    "Birth date, YYYY-MM-DD: not after "
                    f"{_TODAY} and not more than 150 years ago.",
                ),
                Field(
                    "gender",
                    "choice",
                    "M (male), F (female), OTHER, or U (prefer not to say).",
                    choices=("M", "F", "OTHER", "U"),
                ),
                Field(
                    "relationship_to_self",
                    "choice",
                    "How the patient relates to the account owner, such as self or "
                    "spouse.",
                    choices=tuple(get_all_relationship_to_self()),
                ),
                Field(
                    "address",
                    "text",
                    "Home address, at least 5 characters.",
                    max_length=500,
                ),
                Field(
                    "blood_type",
                    "choice",
                    "Blood type, with its Rh factor.",
                    choices=PATIENT_BLOOD_TYPES,
                ),
                Field(
                    "height",
                    "number",
                    "Height as a positive number of inches (in = cm ÷ 2.54).",
                ),
                Field(
                    "weight",
                    "number",
                    "Weight as a positive number of pounds (lb = kg × 2.20462).",
                ),
            ),
            required=("first_name", "last_name", "birth_date"),
            links=(PHYSICIAN_REF,),
            update_title="Update patient profile",
            update_description=(
                "Change a patient's profile: name, birth date, gender, relationship "
                "to the account owner, address, blood type, height, weight and "
                "primary care physician (physician, a practitioner's id). Send the "
                "patient's id and updated_at from list_patients or get_record, and in "
                "changes only the fields to change; null clears an optional field. "
                "Name and birth date cannot be cleared. Not the patient's sharing, ownership or "
                "photo, and a patient cannot be created or deleted here. Returns the "
                "patient as list_patients shows it."
            ),
        ),
        Writable(
            kind="vitals",
            crud=vitals_crud,
            create_schema=VitalsCreate,
            update_schema=VitalsUpdate,
            check_existing=_check_donation_reading,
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
                f"{_VITALS_UNITS} Height and BMI are not sent: as in the web app, a "
                "reading dated today takes its height from the patient's profile, "
                "and BMI is worked out by the server. Returns the new record."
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
            fill_on_create=_new_record_is_active,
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
            kind="treatments",
            crud=treatment_crud,
            create_schema=TreatmentCreate,
            update_schema=TreatmentUpdate,
            fields=(
                Field(
                    "treatment_name",
                    "text",
                    "The treatment, such as Physical therapy for the left knee; 2 to "
                    "300 characters.",
                    max_length=300,
                ),
                Field(
                    "treatment_type",
                    "text",
                    "The kind of treatment. MediKeep offers medication_therapy, "
                    "physical_therapy, surgery_procedure, lifestyle_dietary, "
                    "monitoring, mental_health, rehabilitation, alternative, "
                    "combination and other; other text is accepted.",
                    max_length=300,
                ),
                Field(
                    "status",
                    "choice",
                    "Where the treatment stands; a new one is planned unless this is "
                    "set. It cannot be cleared.",
                    choices=tuple(status.value for status in TreatmentStatus),
                    non_nullable=True,
                ),
                Field(
                    "mode",
                    "choice",
                    "How MediKeep lays the treatment out. simple (the default) shows "
                    "its dosage and frequency; advanced, called Treatment Plan in "
                    "MediKeep, shows the medications linked to it instead. It cannot "
                    "be cleared.",
                    choices=VALID_TREATMENT_MODES,
                    non_nullable=True,
                ),
                Field(
                    "start_date",
                    "date",
                    "The day it started or is to start, as YYYY-MM-DD. A day after "
                    f"{_TODAY} is accepted only for a planned, on_hold or cancelled "
                    "treatment, and then at most 10 years ahead.",
                ),
                Field(
                    "end_date",
                    "date",
                    "The day it ends or ended, as YYYY-MM-DD; not before the start.",
                ),
                Field(
                    "dosage",
                    "text",
                    "The amount each time, such as 10 mg or 1 session; shown for a "
                    "simple treatment.",
                    max_length=200,
                ),
                Field(
                    "frequency",
                    "text",
                    "How often, such as twice weekly; shown for a simple treatment.",
                    max_length=100,
                ),
                Field(
                    "description",
                    "text",
                    "What the treatment involves; Markdown.",
                    max_length=5000,
                ),
                Field(
                    "treatment_category",
                    "text",
                    "The care setting, such as inpatient or outpatient.",
                    max_length=200,
                ),
                Field(
                    "location",
                    "text",
                    "Where the treatment is given.",
                    max_length=200,
                ),
                Field(
                    "outcome",
                    "text",
                    "The expected outcome.",
                    max_length=200,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("treatment_name",),
            links=(PRACTITIONER_REF, CONDITION_REF),
            fill_on_create=_new_treatment_is_planned,
            create_title="Record treatment",
            update_title="Update treatment",
            create_description=(
                "Record a treatment or treatment plan for a patient. A new treatment "
                "is planned unless its status says otherwise. Returns the new record."
            ),
            update_description=f"Change fields of a treatment. {_CHANGES_ONLY} {_AS_READ}",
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
                    f"{_TODAY} is accepted only for a scheduled, "
                    "postponed or cancelled procedure, and then at most 10 years ahead.",
                ),
                Field(
                    "status",
                    "choice",
                    "Where the procedure stands. A completed or in-progress "
                    f"procedure cannot be dated after {_TODAY}. It cannot be cleared.",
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
                f"not after {_TODAY}. {_AS_READ}"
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
            links=(PRACTITIONER_REF,),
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
        Writable(
            kind="allergies",
            crud=allergy_crud,
            create_schema=AllergyCreate,
            update_schema=AllergyUpdate,
            fields=(
                Field(
                    "allergen",
                    "text",
                    "What the person is allergic to, such as Penicillin; 2 to 200 "
                    "characters.",
                    max_length=200,
                ),
                Field(
                    "reaction",
                    "text",
                    "What happens, such as hives or swelling. Null or empty clears "
                    "it: MediKeep stores no reaction as empty text.",
                    max_length=500,
                    stored_empty=True,
                ),
                Field(
                    "severity",
                    "choice",
                    "How serious the allergy is.",
                    choices=tuple(get_all_severity_levels()),
                ),
                Field(
                    "onset_date",
                    "date",
                    f"The day it was first noticed, as YYYY-MM-DD; not after {_TODAY}.",
                ),
                Field(
                    "status",
                    "choice",
                    "Whether it still applies; a new allergy is active unless this "
                    "is set. It cannot be cleared.",
                    choices=tuple(get_all_allergy_statuses()),
                    non_nullable=True,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("allergen", "severity"),
            links=(MEDICATION_REF,),
            create_title="Record allergy",
            update_title="Update allergy",
            create_description=(
                "Record an allergy for a patient. The allergen and severity are "
                "required; a new allergy is active unless its status says "
                "otherwise. The medication it is a reaction to can be linked. "
                "Returns the new record."
            ),
            update_description=(
                f"Change fields of an allergy. {_CHANGES_ONLY} {_AS_READ}"
            ),
        ),
        Writable(
            kind="injuries",
            crud=injury_crud,
            create_schema=InjuryCreate,
            update_schema=InjuryUpdate,
            fields=(
                Field(
                    "injury_name",
                    "text",
                    "The injury, such as Sprained ankle; 2 to 300 characters.",
                    max_length=300,
                ),
                Field(
                    "body_part",
                    "text",
                    "The part of the body injured, such as Left ankle or Head.",
                    max_length=100,
                ),
                Field(
                    "laterality",
                    "choice",
                    "The side of the body.",
                    choices=tuple(get_all_laterality_values()),
                ),
                Field(
                    "date_of_injury",
                    "date",
                    f"The day it happened, as YYYY-MM-DD; not after {_TODAY}.",
                ),
                Field(
                    "mechanism", "text", "How it happened; Markdown.", max_length=500
                ),
                Field(
                    "severity",
                    "choice",
                    "How severe it is.",
                    choices=tuple(get_all_severity_levels()),
                ),
                Field(
                    "status",
                    "choice",
                    "Where it stands; a new injury is active unless this is set. It "
                    "cannot be cleared.",
                    choices=tuple(get_all_injury_statuses()),
                    non_nullable=True,
                ),
                Field(
                    "treatment_received",
                    "text",
                    "The treatment it has had; Markdown.",
                    max_length=2000,
                ),
                Field(
                    "recovery_notes",
                    "text",
                    "How recovery is going; Markdown.",
                    max_length=2000,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=2000),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("injury_name", "body_part"),
            links=(PRACTITIONER_REF,),
            lookups=(
                Lookup(
                    key="injury_type",
                    column="injury_type_id",
                    model=InjuryType,
                    description=(
                        "The type of injury by its name, such as Fracture, Burn or "
                        "Sprain/Strain. Only a type MediKeep already lists can be "
                        "used: another name is refused with the names there are."
                    ),
                ),
            ),
            create_title="Record injury",
            update_title="Update injury",
            create_description=(
                "Record an injury for a patient. The injury's name and the body part "
                "are required. Returns the new record."
            ),
            update_description=f"Change fields of an injury. {_CHANGES_ONLY} {_AS_READ}",
        ),
        Writable(
            kind="symptoms",
            crud=symptom_crud,
            create_schema=SymptomCreate,
            update_schema=SymptomUpdate,
            fields=(
                Field(
                    "symptom_name",
                    "text",
                    "The symptom, such as Migraine or Back pain.",
                    max_length=200,
                ),
                Field(
                    "category",
                    "text",
                    "A grouping of your choosing, such as Neurological.",
                    max_length=100,
                ),
                Field(
                    "status",
                    "choice",
                    "Where it stands; a new symptom is active unless this is set. It "
                    "cannot be cleared. Setting resolved does not fill in "
                    "resolved_date, so send that too.",
                    choices=tuple(VALID_SYMPTOM_STATUSES),
                    non_nullable=True,
                ),
                Field(
                    "is_chronic",
                    "boolean",
                    "Whether it is long-term; false unless set.",
                    non_nullable=True,
                ),
                Field(
                    "first_occurrence_date",
                    "date",
                    f"The day it first happened, as YYYY-MM-DD; not after {_TODAY}, "
                    "nor after any episode already logged. Logging an earlier episode "
                    "moves it back.",
                ),
                Field(
                    "resolved_date",
                    "date",
                    f"The day it stopped for good, as YYYY-MM-DD; not after {_TODAY} "
                    "nor before the first occurrence.",
                ),
                Field(
                    "typical_triggers",
                    "list",
                    "What usually brings it on, one short entry each.",
                    maximum=20,
                    max_length=100,
                ),
                Field("general_notes", "text", "Notes; Markdown.", max_length=2000),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("symptom_name", "first_occurrence_date"),
            create_title="Record symptom",
            update_title="Update symptom",
            create_description=(
                "Record a symptom a patient has, such as Migraine; each time it "
                "happens is an episode, added with create_symptom_occurrences. The "
                "name and the day it first happened are required. The last occurrence "
                "date comes from the episodes. Returns the new record."
            ),
            update_description=(
                f"Change fields of a symptom. {_CHANGES_ONLY} The last occurrence "
                "date comes from the episodes and cannot be set. Logging an episode, or "
                "moving one to another day, can change the symptom, so read it again "
                "first. "
                f"{_AS_READ}"
            ),
        ),
        Writable(
            kind="symptom_occurrences",
            crud=occurrence_crud,
            create_schema=SymptomOccurrenceCreate,
            update_schema=SymptomOccurrenceUpdate,
            fields=(
                Field(
                    "occurrence_date",
                    "date",
                    f"The day it happened, as YYYY-MM-DD; not after {_TODAY}.",
                ),
                Field(
                    "occurrence_time",
                    "time",
                    "The time it started, as HH:MM, with no time zone.",
                ),
                Field(
                    "severity",
                    "choice",
                    "How severe it was.",
                    choices=tuple(VALID_SYMPTOM_SEVERITIES),
                ),
                Field(
                    "pain_scale",
                    "integer",
                    "Pain from 0 (none) to 10.",
                    minimum=0,
                    maximum=10,
                ),
                Field(
                    "duration",
                    "text",
                    "How long it lasted, such as 30 minutes or all day.",
                    max_length=100,
                ),
                Field(
                    "location",
                    "text",
                    "Where on the body.",
                    max_length=200,
                ),
                Field(
                    "impact_level",
                    "choice",
                    "How much it got in the way of daily life.",
                    choices=tuple(VALID_IMPACT_LEVELS),
                ),
                Field(
                    "triggers",
                    "list",
                    "What brought it on, one short entry each.",
                    maximum=20,
                    max_length=100,
                ),
                Field(
                    "relief_methods",
                    "list",
                    "What helped, one short entry each.",
                    maximum=20,
                    max_length=100,
                ),
                Field(
                    "associated_symptoms",
                    "list",
                    "Other symptoms that came with it, one short entry each.",
                    maximum=20,
                    max_length=100,
                ),
                Field(
                    "resolved_date",
                    "date",
                    f"The day it ended, as YYYY-MM-DD; not after {_TODAY} nor before "
                    "the day it happened.",
                ),
                Field(
                    "resolved_time",
                    "time",
                    "The time it ended, as HH:MM, with no time zone.",
                ),
                Field(
                    "resolution_notes",
                    "text",
                    "How it ended; Markdown.",
                    max_length=2000,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=2000),
            ),
            required=("occurrence_date", "severity"),
            create_title="Log symptom episodes",
            update_title="Update symptom episode",
            create_description=(
                "Log episodes (times it happened) of a symptom. Send the symptom's id "
                f"and 1 to {_MAX_COMPONENTS} records; all are saved or none. Each needs "
                "its day and severity. The symptom's last occurrence date becomes that "
                "of its latest episode, and an episode before its first occurrence "
                "date moves that date back; the symptom then counts as changed. "
                "Returns the new episodes with their ids."
            ),
            update_description=(
                "Change fields of a symptom episode; its id and updated_at are in the "
                f"symptom's occurrences from get_record. {_CHANGES_ONLY} A change of "
                "the day can move the symptom's first and last occurrence dates, by "
                f"the same rules as logging an episode. {_AS_READ}"
            ),
            parent=Parent(
                key="symptom",
                kind="symptoms",
                foreign_key="symptom_id",
                model=SymptomOccurrence,
                entity_type=EntityType.SYMPTOM,
                label="Symptom episode",
            ),
        ),
        Writable(
            kind="family_history",
            crud=family_member_crud,
            create_schema=FamilyMemberCreate,
            update_schema=FamilyMemberUpdate,
            fields=(
                Field("name", "text", "The relative's name.", max_length=100),
                Field(
                    "relationship",
                    "choice",
                    "What the relative is to the patient.",
                    choices=tuple(get_all_family_relationships()),
                ),
                Field(
                    "gender",
                    "choice",
                    "The relative's gender.",
                    choices=("male", "female", "other"),
                ),
                Field(
                    "birth_year",
                    "integer",
                    "The year they were born: 1900 or later, and not after this year.",
                    minimum=1900,
                ),
                Field(
                    "death_year",
                    "integer",
                    "The year they died: 1900 or later, not after this year nor "
                    "before birth_year. Only for someone with is_deceased true.",
                    minimum=1900,
                ),
                Field(
                    "is_deceased",
                    "boolean",
                    "Whether they have died. In a new record, false unless set or a "
                    "death_year is given.",
                    non_nullable=True,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
            ),
            required=("name", "relationship"),
            create_title="Add family member",
            update_title="Update family member",
            create_description=(
                "Add a relative to a patient's family history, such as their father; "
                "what the relative has or had is added with create_family_conditions. "
                "The name and relationship are required. Returns the new record."
            ),
            update_description=(
                "Change fields of a relative in a patient's family history. "
                f"{_CHANGES_ONLY} A death year needs is_deceased true, so send both "
                "to record a death, and clear death_year to set is_deceased false. "
                f"{_AS_READ}"
            ),
        ),
        Writable(
            kind="family_conditions",
            crud=family_condition_crud,
            create_schema=FamilyConditionCreate,
            update_schema=FamilyConditionUpdate,
            fields=(
                Field(
                    "condition_name",
                    "text",
                    "The condition, such as Type 2 diabetes; at least 2 characters.",
                    max_length=200,
                ),
                Field(
                    "condition_type",
                    "choice",
                    "The kind of condition.",
                    choices=tuple(get_all_condition_types()),
                ),
                Field(
                    "severity",
                    "choice",
                    "How severe it is or was.",
                    choices=tuple(get_all_severity_levels()),
                ),
                Field(
                    "status",
                    "choice",
                    "Where it stands.",
                    choices=VALID_FAMILY_CONDITION_STATUSES,
                ),
                Field(
                    "diagnosis_age",
                    "integer",
                    "The relative's age in years when it was diagnosed.",
                    minimum=0,
                    maximum=120,
                ),
                Field("icd10_code", "text", "ICD-10 code.", max_length=10),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
            ),
            required=("condition_name",),
            create_title="Add family conditions",
            update_title="Update family condition",
            create_description=(
                "Add conditions a relative has or had to their entry in a patient's "
                "family history. These are the relative's conditions, not the "
                "patient's own, which create_conditions records. Send the family "
                "member's id and 1 to 100 records; all are saved or none. Each needs "
                "the condition's name. Returns the new conditions with their ids."
            ),
            update_description=(
                "Change fields of a relative's condition (not one of the patient's "
                "own); its id and updated_at are in the family member's conditions "
                f"from get_record (category family_history). {_CHANGES_ONLY} "
                f"{_AS_READ}"
            ),
            parent=Parent(
                key="family_member",
                kind="family_history",
                foreign_key="family_member_id",
                model=FamilyCondition,
                entity_type=EntityType.FAMILY_CONDITION,
                label="Family condition",
            ),
        ),
        Writable(
            kind="immunizations",
            crud=immunization_crud,
            create_schema=ImmunizationCreate,
            update_schema=ImmunizationUpdate,
            fields=(
                Field(
                    "vaccine_name",
                    "text",
                    "The vaccine, such as Tdap; 2 to 200 characters. MediKeep "
                    "links the record to its vaccine library when the name matches "
                    "an entry.",
                    max_length=200,
                ),
                Field(
                    "vaccine_trade_name",
                    "text",
                    "The formal or trade name, such as Flublok.",
                    max_length=200,
                ),
                Field(
                    "date_administered",
                    "date",
                    f"The day it was given, as YYYY-MM-DD; not after {_TODAY}.",
                ),
                Field(
                    "dose_number",
                    "integer",
                    "Which dose in the series, 1 or more.",
                    minimum=1,
                    maximum=MAX_DOSE_NUMBER,
                ),
                Field("lot_number", "text", "The vaccine's lot number.", max_length=50),
                Field("ndc_number", "text", "The vaccine's NDC number.", max_length=50),
                Field(
                    "manufacturer",
                    "text",
                    "Who made the vaccine.",
                    max_length=200,
                ),
                Field(
                    "site",
                    "choice",
                    "Where on the body it was given.",
                    choices=_IMMUNIZATION_SITES,
                ),
                Field(
                    "route",
                    "choice",
                    "How it was given.",
                    choices=IMMUNIZATION_ROUTES,
                ),
                Field(
                    "expiration_date",
                    "date",
                    "The day the vaccine expires, as YYYY-MM-DD; not before the day "
                    "it was given.",
                ),
                Field(
                    "location",
                    "text",
                    "Where it was given, such as a pharmacy or clinic.",
                    max_length=200,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("vaccine_name", "date_administered"),
            links=(PRACTITIONER_REF,),
            create_title="Record immunization",
            update_title="Update immunization",
            create_description=(
                "Record an immunization for a patient. The vaccine name and the "
                "day it was given are required. The practitioner is whoever gave "
                "it. Returns the new record."
            ),
            update_description=(
                f"Change fields of an immunization. {_CHANGES_ONLY} Changing the "
                "vaccine name matches it to MediKeep's vaccine library again. "
                f"{_AS_READ}"
            ),
        ),
        Writable(
            kind="medical_equipment",
            crud=equipment_crud,
            create_schema=MedicalEquipmentCreate,
            update_schema=MedicalEquipmentUpdate,
            fields=(
                Field(
                    "equipment_name",
                    "text",
                    "The item, such as ResMed AirSense 11; 2 to 200 characters.",
                    max_length=200,
                ),
                Field(
                    "equipment_type",
                    "choice",
                    "The kind of equipment; other if none fits.",
                    choices=tuple(EQUIPMENT_TYPES),
                ),
                Field("manufacturer", "text", "Who made it.", max_length=200),
                Field("model_number", "text", "Its model number.", max_length=100),
                Field("serial_number", "text", "Its serial number.", max_length=100),
                Field(
                    "prescribed_date",
                    "date",
                    "The day it was prescribed, as YYYY-MM-DD.",
                ),
                Field(
                    "last_service_date",
                    "date",
                    "The day it was last serviced, as YYYY-MM-DD.",
                ),
                Field(
                    "next_service_date",
                    "date",
                    "The day it is next due for service, as YYYY-MM-DD; not before "
                    "the last service.",
                ),
                Field(
                    "usage_instructions",
                    "text",
                    "How to use it; Markdown.",
                    max_length=5000,
                ),
                Field(
                    "status",
                    "choice",
                    "Whether it is in use; a new item is active unless this is set. "
                    "It cannot be cleared.",
                    choices=tuple(EQUIPMENT_STATUSES),
                    non_nullable=True,
                ),
                Field(
                    "supplier",
                    "text",
                    "Who supplied it, such as a medical supply company.",
                    max_length=200,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("equipment_name", "equipment_type"),
            links=(PRACTITIONER_REF,),
            create_title="Record medical equipment",
            update_title="Update medical equipment",
            create_description=(
                "Record a piece of medical equipment for a patient. The name and "
                "type are required; a new item is active unless its status says "
                "otherwise. The practitioner is whoever prescribed it. Returns the "
                "new record."
            ),
            update_description=(
                f"Change fields of a piece of medical equipment. {_CHANGES_ONLY} "
                f"{_AS_READ}"
            ),
        ),
        Writable(
            kind="blood_donations",
            crud=blood_donation_crud,
            create_schema=BloodDonationCreate,
            update_schema=BloodDonationUpdate,
            fields=(
                Field(
                    "donation_date",
                    "date",
                    f"The day of the donation, as YYYY-MM-DD; not after {_TODAY}.",
                ),
                Field(
                    "donation_type",
                    "choice",
                    "What was donated.",
                    choices=tuple(get_all_donation_types()),
                ),
                Field(
                    "location",
                    "text",
                    "Where it was done, such as a donation center.",
                    max_length=200,
                ),
                Field(
                    "systolic_bp",
                    "integer",
                    "Blood pressure at screening, the upper number, in mmHg; "
                    "greater than the diastolic.",
                    minimum=60,
                    maximum=250,
                ),
                Field(
                    "diastolic_bp",
                    "integer",
                    "Blood pressure at screening, the lower number, in mmHg.",
                    minimum=30,
                    maximum=150,
                ),
                Field(
                    "temperature",
                    "number",
                    "Body temperature at screening, in degrees Fahrenheit.",
                    minimum=80,
                    maximum=115,
                ),
                Field(
                    "hemoglobin",
                    "number",
                    "Hemoglobin at screening, in g/dL.",
                    minimum=3,
                    maximum=25,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("donation_date", "donation_type"),
            create_title="Record blood donation",
            update_title="Update blood donation",
            create_description=(
                "Record a blood donation for a patient. The day and the type are "
                f"required. {_DONATION_UNITS} Blood pressure and temperature are also "
                "saved as a vitals reading of that day, so do not record them in vitals "
                "as well. Returns the new record."
            ),
            update_description=(
                f"Change fields of a blood donation. {_CHANGES_ONLY} "
                f"{_DONATION_UNITS} A blood pressure change is checked against "
                "the other number as stored. The donation's vitals reading follows its "
                "blood pressure and temperature, and is removed when all of them are "
                f"cleared, so do not record them in vitals as well. {_AS_READ}"
            ),
        ),
        Writable(
            kind="conditions",
            crud=condition_crud,
            create_schema=ConditionCreate,
            update_schema=ConditionUpdate,
            fields=(
                Field(
                    "diagnosis",
                    "text",
                    "The diagnosis, such as Type 2 diabetes; 2 to 500 characters.",
                    max_length=500,
                ),
                Field(
                    "condition_name",
                    "text",
                    "An alternative name for the condition.",
                    max_length=500,
                ),
                Field(
                    "status",
                    "choice",
                    "Where the condition stands; a new condition is active unless "
                    "this is set. It cannot be cleared.",
                    choices=tuple(get_all_condition_statuses()),
                    non_nullable=True,
                ),
                Field(
                    "severity",
                    "choice",
                    "How serious the condition is.",
                    choices=tuple(get_all_severity_levels()),
                ),
                Field(
                    "onset_date",
                    "date",
                    f"The day it was first diagnosed, as YYYY-MM-DD; not after {_TODAY}.",
                ),
                Field(
                    "end_date",
                    "date",
                    "The day it resolved, as YYYY-MM-DD; not before the onset and "
                    f"not after {_TODAY}.",
                ),
                Field("icd10_code", "text", "Its ICD-10 code.", max_length=10),
                Field("snomed_code", "text", "Its SNOMED CT code.", max_length=20),
                Field(
                    "code_description",
                    "text",
                    "What the code stands for.",
                    max_length=500,
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=("diagnosis",),
            links=(PRACTITIONER_REF,),
            fill_on_create=_new_record_is_active,
            create_title="Record condition",
            update_title="Update condition",
            create_description=(
                "Record a condition for a patient. The diagnosis is required; a "
                "new condition is active unless its status says otherwise. "
                "Medications and lab results are linked with the link tools. "
                "Returns the new record."
            ),
            update_description=(
                f"Change fields of a condition. {_CHANGES_ONLY} A change of the "
                f"onset or end date is checked against the other as stored. {_AS_READ}"
            ),
        ),
        Writable(
            kind="insurance",
            crud=insurance_crud,
            create_schema=InsuranceCreate,
            update_schema=_AgentInsuranceUpdate,
            fields=(
                Field(
                    "insurance_type",
                    "choice",
                    "What the policy is for. It cannot be changed later.",
                    choices=_INSURANCE_TYPES,
                    create_only=True,
                ),
                Field("company_name", "text", "The insurer.", max_length=255),
                Field(
                    "employer_group",
                    "text",
                    "The employer or organization providing it.",
                    max_length=255,
                ),
                Field(
                    "member_name",
                    "text",
                    "The covered person's name, as on the card.",
                    max_length=255,
                ),
                Field("member_id", "text", "The member id.", max_length=100),
                Field("group_number", "text", "The group number.", max_length=100),
                Field("plan_name", "text", "The plan's name.", max_length=255),
                Field(
                    "policy_holder_name",
                    "text",
                    "Who holds the policy, if not the member.",
                    max_length=255,
                ),
                Field(
                    "relationship_to_holder",
                    "choice",
                    "Who the member is to the policy holder.",
                    choices=HOLDER_RELATIONSHIPS,
                ),
                Field(
                    "effective_date",
                    "date",
                    "The day coverage starts, as YYYY-MM-DD.",
                ),
                Field(
                    "expiration_date",
                    "date",
                    "The day coverage ends, as YYYY-MM-DD; after the effective date.",
                ),
                Field(
                    "status",
                    "choice",
                    "Whether the policy is in force; a new one is active unless this "
                    "is set. It cannot be cleared.",
                    choices=tuple(s.value for s in InsuranceStatus),
                    non_nullable=True,
                ),
                Field(
                    "is_primary",
                    "boolean",
                    "Whether this is the primary insurance of its type. A patient has "
                    "one of each type: true clears the mark from their other insurance "
                    "of the same type.",
                    non_nullable=True,
                ),
                Field(
                    "coverage_details",
                    "object",
                    "What the policy covers; the keys depend on the insurance type.",
                    fields=tuple(
                        _for_types(f) for keys in _COVERAGE.values() for f in keys
                    ),
                ),
                Field(
                    "contact_info",
                    "object",
                    "How to reach the insurer.",
                    fields=tuple(_for_types(f) for f, _ in _INSURER_CONTACT),
                ),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=(
                "insurance_type",
                "company_name",
                "member_name",
                "member_id",
                "effective_date",
            ),
            links=(PRACTITIONER_REF,),
            check_create=_check_new_insurance,
            check_update=_check_insurance_change,
            create_title="Record insurance",
            update_title="Update insurance",
            create_description=(
                "Record an insurance policy for a patient. The type, company, member "
                "name, member id and effective date are required; a new policy is "
                "active unless its status says otherwise. coverage_details and "
                "contact_info hold what depends on the type. Prescription insurance "
                "also needs coverage_details.bin_number and pcn_number. The "
                "practitioner is the primary care physician, for medical insurance "
                "only. A patient has one primary insurance of each type. Returns the "
                "new record."
            ),
            update_description=(
                f"Change fields of an insurance policy. {_CHANGES_ONLY} In "
                "coverage_details and contact_info only the keys sent change, and "
                "null clears one. The type cannot be changed. A change of either "
                f"date is checked against the other as stored. {_AS_READ}"
            ),
        ),
        Writable(
            kind="emergency_contacts",
            crud=emergency_contact_crud,
            create_schema=EmergencyContactCreate,
            update_schema=EmergencyContactUpdate,
            fields=(
                Field(
                    "name",
                    "text",
                    "The contact's full name; 2 to 100 characters.",
                    max_length=100,
                ),
                Field(
                    "relationship",
                    "choice",
                    "Who the contact is to the patient; other if none fits.",
                    choices=CONTACT_RELATIONSHIPS,
                ),
                Field(
                    "phone_number",
                    "text",
                    "The main phone number: digits, spaces and + - . ( ).",
                    max_length=20,
                ),
                Field(
                    "secondary_phone",
                    "text",
                    "Another phone number.",
                    max_length=20,
                ),
                Field("email", "text", "Email address.", max_length=100),
                Field(
                    "is_primary",
                    "boolean",
                    "Whether this is the primary emergency contact, the one reached "
                    "first. A patient has one: true clears the mark from the others.",
                    non_nullable=True,
                ),
                Field(
                    "is_active",
                    "boolean",
                    "Whether the contact is current; a new one is unless this is false.",
                    non_nullable=True,
                ),
                Field("address", "text", "Postal address.", max_length=500),
                Field("notes", "text", "Notes; Markdown.", max_length=5000),
            ),
            required=("name", "relationship", "phone_number"),
            save_new=_save_contact,
            create_title="Add emergency contact",
            update_title="Update emergency contact",
            create_description=(
                "Add an emergency contact for a patient. The name, relationship and "
                "phone number are required; a new contact is active, and is not the "
                "primary one unless is_primary is true. Returns the new record."
            ),
            update_description=(
                f"Change fields of an emergency contact. {_CHANGES_ONLY} {_AS_READ}"
            ),
        ),
        Writable(
            kind="imaging_studies",
            crud=imaging_study_crud,
            # Studies are made by importing files, never from fields
            creatable=False,
            create_schema=ImagingStudyUpdate,
            update_schema=ImagingStudyUpdate,
            fields=(
                Field(
                    "title",
                    "text",
                    "The study's name. Cleared, MediKeep shows the name from the "
                    "imported files.",
                    max_length=TITLE_MAX_LENGTH,
                ),
                Field(
                    "report_text",
                    "text",
                    "The radiology report, as plain text; it replaces the whole "
                    "report, which get_record shows.",
                    max_length=REPORT_MAX_LENGTH,
                ),
                Field(
                    "notes",
                    "text",
                    "Notes about the study; Markdown.",
                    max_length=NOTES_MAX_LENGTH,
                ),
                Field(
                    "tags",
                    "tags",
                    "Short labels for finding the record later.",
                    maximum=15,
                    max_length=50,
                ),
            ),
            required=(),
            links=(PRACTITIONER_REF,),
            update_title="Update imaging study",
            update_description=(
                "Change an imaging study's name, report, notes, tags or "
                "practitioner. Studies are added by importing their files in "
                "MediKeep, and the other details come from those files, so neither "
                f"can be done here. {_CHANGES_ONLY} {_AS_READ}"
            ),
        ),
        Writable(
            kind="practitioners",
            crud=practitioner_crud,
            create_schema=PractitionerCreate,
            update_schema=PractitionerUpdate,
            fields=(
                Field(
                    "name",
                    "text",
                    "The practitioner's full name; 2 to 100 characters.",
                    max_length=100,
                ),
                Field(
                    "phone_number",
                    "text",
                    "Phone number: digits, spaces and + - . ( ).",
                    max_length=20,
                ),
                Field("email", "text", "Email address."),
                Field(
                    "website", "text", "Website address; https is added if left out."
                ),
                Field(
                    "rating",
                    "number",
                    "The person's rating of the practitioner, from 0 to 5. Every user "
                    "sees it.",
                    minimum=0,
                    maximum=5,
                ),
            ),
            required=("name", "specialty"),
            lookups=(
                Lookup(
                    key="specialty",
                    column="specialty_id",
                    model=MedicalSpecialty,
                    description=(
                        "The name of one of MediKeep's specialties, such as "
                        "Cardiology; a name that is not one is refused with the list. "
                        "New specialties are added in MediKeep itself."
                    ),
                    active_only=True,
                ),
            ),
            links=(PRACTICE_REF,),
            same_name="confirm",
            create_title="Add practitioner",
            update_title="Update practitioner",
            create_description=(
                "Add a doctor or other practitioner to the shared directory. The name "
                f"and specialty are required. {_SHARED} Returns the new record."
            ),
            update_description=(
                f"Change a practitioner's details. {_SHARED} When a patient changes "
                "doctor, do not rename the old one: find or add the new practitioner "
                "and set it on the records concerned. "
                f"{_CHANGES_ONLY} {_AS_READ}"
            ),
        ),
        Writable(
            kind="practices",
            crud=practice_crud,
            create_schema=PracticeCreate,
            update_schema=PracticeUpdate,
            fields=(
                Field(
                    "name",
                    "text",
                    "The practice's name; 2 to 150 characters. No two may share one.",
                    max_length=150,
                ),
                Field(
                    "phone_number",
                    "text",
                    "Phone number: digits, spaces and + - . ( ).",
                    max_length=20,
                ),
                Field("fax_number", "text", "Fax number.", max_length=20),
                Field(
                    "website", "text", "Website address; https is added if left out."
                ),
                Field(
                    "patient_portal_url",
                    "text",
                    "Address of the patient portal, which every user can open as a link.",
                ),
                Field("notes", "text", "Notes; every user sees them.", max_length=2000),
                Field(
                    "locations",
                    "objects",
                    "The practice's locations. The list sent replaces the whole one: "
                    "to change or add one, send back every location that is to be kept, "
                    "as get_record shows them. null or an empty list removes all.",
                    maximum=50,
                    fields=(
                        Field("label", "text", "Such as Main office.", max_length=100),
                        Field("address", "text", "Street address.", max_length=200),
                        Field("city", "text", "City.", max_length=100),
                        Field("state", "text", "State or region.", max_length=50),
                        Field("zip", "text", "Postal code.", max_length=20),
                        Field("phone", "phone", "Phone number.", max_length=20),
                    ),
                ),
            ),
            required=("name",),
            same_name="refuse",
            create_title="Add practice",
            update_title="Update practice",
            create_description=(
                "Add a medical practice or clinic to the shared directory. Only the "
                f"name is required. {_SHARED} Returns the new record."
            ),
            update_description=(
                f"Change a practice's details. {_SHARED} {_CHANGES_ONLY} {_AS_READ}"
            ),
        ),
        Writable(
            kind="pharmacies",
            crud=pharmacy_crud,
            create_schema=PharmacyCreate,
            update_schema=PharmacyUpdate,
            fields=(
                Field(
                    "name",
                    "text",
                    "The pharmacy's name, often with its place, such as CVS - Main "
                    "Street; 3 to 150 characters.",
                    max_length=150,
                ),
                Field("brand", "text", "The chain, or Independent.", max_length=50),
                Field("street_address", "text", "Street address.", max_length=200),
                Field("city", "text", "City.", max_length=100),
                Field("state", "text", "State or region.", max_length=50),
                Field("zip_code", "text", "Postal code.", max_length=10),
                Field("country", "text", "Country.", max_length=50),
                Field(
                    "store_number", "text", "The chain's store number.", max_length=20
                ),
                Field("phone_number", "text", "Phone number.", max_length=20),
                Field("fax_number", "text", "Fax number.", max_length=20),
                Field("email", "text", "Email address."),
                Field(
                    "website", "text", "Website address; https is added if left out."
                ),
                Field("hours", "text", "Opening hours, as text.", max_length=200),
                Field(
                    "drive_through",
                    "boolean",
                    "Whether it has a drive-through.",
                    non_nullable=True,
                ),
                Field(
                    "twenty_four_hour",
                    "boolean",
                    "Whether it is open 24 hours.",
                    non_nullable=True,
                ),
                Field(
                    "specialty_services",
                    "text",
                    "Other services, such as vaccinations.",
                    max_length=500,
                ),
            ),
            required=("name",),
            same_name="confirm",
            create_title="Add pharmacy",
            update_title="Update pharmacy",
            create_description=(
                "Add a pharmacy to the shared directory. Only the name is required. "
                f"{_SHARED} Returns the new record."
            ),
            update_description=(
                f"Change a pharmacy's details. {_SHARED} {_CHANGES_ONLY} {_AS_READ}"
            ),
        ),
    )
}


def _check_owner(spec: Writable) -> None:
    """A kind is its own scope, or an inner row of a record that is shown with its id."""
    if spec.standalone is not None:
        if spec.kind in REGISTRY or spec.standalone.id_kind not in PREFIXES:
            raise RuntimeError(f"{spec.kind}: not a standalone writable")
        return
    if spec.parent is None:
        category = REGISTRY.get(spec.kind)
        if category is None or (category.scope != spec.kind and not spec.shared):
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

    Also fail if one of those rules covers a group of keys: an agent sends single
    keys, so the rule would refuse a change for a stored value it did not send.
    """
    if {spec.scope for spec in WRITABLES.values()} != WRITABLE_CATEGORIES:
        raise RuntimeError("Writable kinds and WRITABLE_CATEGORIES differ")
    for spec in WRITABLES.values():
        _check_owner(spec)
        if spec.creatable != bool(spec.create_title and spec.create_description):
            raise RuntimeError(f"{spec.kind}: its create tool is half described")
        validators = spec.create_schema.__pydantic_decorators__.model_validators
        if any(v.info.mode == "after" for v in validators.values()) and not getattr(
            spec.update_schema, "MERGED_RULES", None
        ):
            raise RuntimeError(f"{spec.kind}: updates would skip a cross-field rule")
        groups = {f.name for f in spec.fields if f.kind == "object"}
        rules = getattr(spec.update_schema, "MERGED_RULES", ())
        if any(groups.intersection(rule.fields) for rule in rules):
            raise RuntimeError(f"{spec.kind}: a merged rule covers a group of keys")
        columns = spec.model.__table__.columns
        names = [f.name for f in spec.fields] + [link.column for link in spec.links]
        names += [lookup.column for lookup in spec.lookups]
        for name in names:
            if (
                name not in columns
                or name not in spec.create_schema.model_fields
                or name not in spec.update_schema.model_fields
            ):
                raise RuntimeError(f"{spec.kind}: {name} is not a writable column")
        for name in spec.required:
            if name not in {f.name for f in spec.fields} | {
                lookup.key for lookup in spec.lookups
            }:
                raise RuntimeError(f"{spec.kind}: required {name} is not a field")
        for lookup in spec.lookups:
            if not columns[lookup.column].nullable and lookup.key not in spec.required:
                raise RuntimeError(f"{spec.kind}: {lookup.key} cannot be null")
        if spec.same_name not in ("", "refuse", "confirm"):
            raise RuntimeError(f"{spec.kind}: unknown same-name rule")
        for field in spec.fields:
            if (field.kind in ("object", "objects")) != bool(field.fields):
                raise RuntimeError(f"{spec.kind}: {field.name} has the wrong keys")
            if field.stored_empty and field.kind != "text":
                raise RuntimeError(f"{spec.kind}: {field.name} is not text")
            if (
                not columns[field.name].nullable
                and field.name not in spec.never_null
                and not field.stored_empty
            ):
                raise RuntimeError(
                    f"{spec.kind}: {field.name} cannot be null, so it must be "
                    "required or non_nullable"
                )


_check()
