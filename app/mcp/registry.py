"""What an agent can read: one entry for each kind of record, with the fields it may see.

Every output is an allowlist written out by hand: a column that is not named here is
never returned, however the model changes. Names are checked against the real model
columns when this module loads, so a typo fails at startup, not silently in a tool.

A kind is what the tools call a category: "medications", "lab_results" and so on. A
kind belongs to one access scope (scopes.CATEGORIES); the three directory kinds all
belong to "directory", and "documents" has its own rules (see app.mcp.records).
"""

from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

from sqlalchemy import JSON, Boolean, Date, Float, Integer, Numeric, String, Text, Time
from sqlalchemy.orm import selectinload

from app.mcp.ids import PREFIXES
from app.mcp.scopes import CATEGORIES
from app.models.activity_log import EntityType
from app.models.clinical import (
    Allergy,
    BloodDonation,
    Condition,
    Encounter,
    Immunization,
    Medication,
    Symptom,
    SymptomOccurrence,
    Vitals,
)
from app.models.family import FamilyCondition, FamilyMember
from app.models.files import EntityFile
from app.models.imaging import ImagingStudy
from app.models.injuries import Injury
from app.models.labs import LabResult, LabTestComponent
from app.models.patient import EmergencyContact, Insurance
from app.models.practice import Pharmacy, Practice, Practitioner
from app.models.procedures import MedicalEquipment, Procedure, Treatment
from app.models.types import UtcDateTime


@dataclass(frozen=True)
class Ref:
    """A record this one points to, shown as {"id", "name"} to a token that can read it.

    Without read access to the target's scope the key is left out entirely, because
    null and present would reveal whether a link exists.
    """

    key: str
    column: str
    target: str


@dataclass(frozen=True)
class Child:
    """Rows that belong to one record and are shown inside it by get_record."""

    key: str
    model: type
    foreign_key: str
    fields: tuple[str, ...]
    order_by: tuple[str, ...]
    # Set for rows an agent can change: shown with an id of this kind and updated_at
    kind: Optional[str] = None


@dataclass(frozen=True)
class Category:
    """One kind of record: where it lives and exactly what may be shown of it."""

    kind: str
    scope: str
    model: type
    entity_type: str
    label: str
    fields: tuple[str, ...]
    default_sort: str
    descending: bool
    # Tried in order for the name shown when another record points here
    name_fields: tuple[str, ...]
    # A list column whose items, joined, are the name when no name field has text
    name_list: Optional[str] = None
    # Long text, shown by get_record only so a page stays small
    detail_fields: tuple[str, ...] = ()
    # Stand in for default_sort, in turn, where it is empty; default order only
    sort_fallbacks: tuple[str, ...] = ()
    refs: tuple[Ref, ...] = ()
    children: tuple[Child, ...] = ()
    # Values that are not columns, such as a name read from a lookup table
    computed: Optional[dict[str, Callable[[Any], Any]]] = None
    load: tuple[Any, ...] = ()
    # Directory kinds belong to nobody: they are not tied to a patient
    patient_scoped: bool = True

    @property
    def name_columns(self) -> tuple[str, ...]:
        """The columns a name is read from, in the order name_of takes their values."""
        return self.name_fields + ((self.name_list,) if self.name_list else ())

    def name_of(self, values: Sequence[Any]) -> Optional[str]:
        """The name a record is shown by when another record points to it, from the
        values of name_columns: the first name field with text, else the items of the
        list column joined."""
        count = len(self.name_fields)
        for value in values[:count]:
            if value:
                return str(value)
        items = values[count] if self.name_list and len(values) > count else None
        if isinstance(items, (list, tuple)):
            return ", ".join(str(item) for item in items if item) or None
        return None


PRACTICE_REF = Ref("linked_practice", "practice_id", "practices")
PRACTITIONER_REF = Ref("practitioner", "practitioner_id", "practitioners")
CONDITION_REF = Ref("condition", "condition_id", "conditions")
PHARMACY_REF = Ref("pharmacy", "pharmacy_id", "pharmacies")
MEDICATION_REF = Ref("medication", "medication_id", "medications")

REGISTRY: dict[str, Category] = {
    category.kind: category
    for category in (
        Category(
            kind="allergies",
            scope="allergies",
            model=Allergy,
            entity_type=EntityType.ALLERGY,
            label="Allergy",
            fields=(
                "allergen",
                "reaction",
                "severity",
                "onset_date",
                "status",
                "notes",
                "tags",
            ),
            default_sort="onset_date",
            descending=True,
            name_fields=("allergen",),
            refs=(MEDICATION_REF,),
        ),
        Category(
            kind="conditions",
            scope="conditions",
            model=Condition,
            entity_type=EntityType.CONDITION,
            label="Condition",
            fields=(
                "condition_name",
                "diagnosis",
                "status",
                "severity",
                "onset_date",
                "end_date",
                "icd10_code",
                "snomed_code",
                "code_description",
                "notes",
                "tags",
            ),
            default_sort="onset_date",
            descending=True,
            name_fields=("condition_name", "diagnosis"),
            refs=(PRACTITIONER_REF,),
        ),
        Category(
            kind="medications",
            scope="medications",
            model=Medication,
            entity_type=EntityType.MEDICATION,
            label="Medication",
            fields=(
                "medication_name",
                "alternative_name",
                "medication_type",
                "dosage",
                "frequency",
                "route",
                "indication",
                "status",
                "effective_period_start",
                "effective_period_end",
                "notes",
                "side_effects",
                "tags",
            ),
            default_sort="effective_period_start",
            descending=True,
            name_fields=("medication_name",),
            refs=(PRACTITIONER_REF, PHARMACY_REF),
        ),
        Category(
            kind="lab_results",
            scope="lab_results",
            model=LabResult,
            entity_type=EntityType.LAB_RESULT,
            label="Lab result",
            fields=(
                "test_name",
                "test_code",
                "test_category",
                "test_type",
                "facility",
                "status",
                "labs_result",
                "ordered_date",
                "completed_date",
                "value",
                "unit",
                "ref_range_min",
                "ref_range_max",
                "ref_range_text",
                "is_panel",
                "notes",
                "tags",
            ),
            default_sort="completed_date",
            # A test still pending has no completed date: place it by when it was ordered
            sort_fallbacks=("ordered_date",),
            descending=True,
            name_fields=("test_name",),
            refs=(PRACTITIONER_REF,),
            children=(
                Child(
                    key="components",
                    kind="lab_components",
                    model=LabTestComponent,
                    foreign_key="lab_result_id",
                    fields=(
                        "test_name",
                        "abbreviation",
                        "test_code",
                        "result_type",
                        "value",
                        "unit",
                        "qualitative_value",
                        "textual_value",
                        "ref_range_min",
                        "ref_range_max",
                        "ref_range_text",
                        "status",
                        "category",
                        "notes",
                    ),
                    order_by=("display_order", "id"),
                ),
            ),
        ),
        Category(
            kind="immunizations",
            scope="immunizations",
            model=Immunization,
            entity_type=EntityType.IMMUNIZATION,
            label="Immunization",
            fields=(
                "vaccine_name",
                "vaccine_trade_name",
                "date_administered",
                "dose_number",
                "ndc_number",
                "lot_number",
                "manufacturer",
                "site",
                "route",
                "expiration_date",
                "location",
                "notes",
                "tags",
            ),
            default_sort="date_administered",
            descending=True,
            name_fields=("vaccine_name",),
            refs=(PRACTITIONER_REF,),
        ),
        Category(
            kind="procedures",
            scope="procedures",
            model=Procedure,
            entity_type=EntityType.PROCEDURE,
            label="Procedure",
            fields=(
                "procedure_name",
                "procedure_type",
                "procedure_code",
                "date",
                "description",
                "status",
                "outcome",
                "notes",
                "facility",
                "procedure_setting",
                "procedure_complications",
                "procedure_duration",
                "anesthesia_type",
                "anesthesia_notes",
                "tags",
            ),
            default_sort="date",
            descending=True,
            name_fields=("procedure_name",),
            refs=(PRACTITIONER_REF, CONDITION_REF),
        ),
        Category(
            kind="injuries",
            scope="injuries",
            model=Injury,
            entity_type=EntityType.INJURY,
            label="Injury",
            fields=(
                "injury_name",
                "body_part",
                "laterality",
                "date_of_injury",
                "mechanism",
                "severity",
                "status",
                "treatment_received",
                "recovery_notes",
                "notes",
                "tags",
            ),
            default_sort="date_of_injury",
            descending=True,
            name_fields=("injury_name",),
            refs=(PRACTITIONER_REF,),
            # A shared lookup table of injury types, not patient data
            computed={
                "injury_type": lambda row: (
                    row.injury_type.name if row.injury_type else None
                )
            },
            load=(selectinload(Injury.injury_type),),
        ),
        Category(
            kind="symptoms",
            scope="symptoms",
            model=Symptom,
            entity_type=EntityType.SYMPTOM,
            label="Symptom",
            fields=(
                "symptom_name",
                "category",
                "status",
                "is_chronic",
                "first_occurrence_date",
                "last_occurrence_date",
                "resolved_date",
                "typical_triggers",
                "general_notes",
                "tags",
            ),
            default_sort="first_occurrence_date",
            descending=True,
            name_fields=("symptom_name",),
            children=(
                Child(
                    key="occurrences",
                    kind="symptom_occurrences",
                    model=SymptomOccurrence,
                    foreign_key="symptom_id",
                    fields=(
                        "occurrence_date",
                        "severity",
                        "pain_scale",
                        "duration",
                        "time_of_day",
                        "occurrence_time",
                        "location",
                        "triggers",
                        "relief_methods",
                        "associated_symptoms",
                        "impact_level",
                        "resolved_date",
                        "resolved_time",
                        "resolution_notes",
                        "notes",
                    ),
                    order_by=("occurrence_date", "id"),
                ),
            ),
        ),
        Category(
            kind="vitals",
            scope="vitals",
            model=Vitals,
            entity_type=EntityType.VITALS,
            label="Vitals",
            fields=(
                "recorded_date",
                "systolic_bp",
                "diastolic_bp",
                "heart_rate",
                "temperature",
                "weight",
                "height",
                "oxygen_saturation",
                "respiratory_rate",
                "blood_glucose",
                "a1c",
                "glucose_context",
                "bmi",
                "pain_scale",
                "notes",
                "location",
                "device_used",
            ),
            default_sort="recorded_date",
            descending=True,
            name_fields=(),
            refs=(PRACTITIONER_REF,),
        ),
        Category(
            kind="visits",
            scope="visits",
            model=Encounter,
            entity_type=EntityType.ENCOUNTER,
            label="Visit",
            fields=(
                "reason",
                "date",
                "visit_type",
                "chief_complaint",
                "diagnosis",
                "treatment_plan",
                "follow_up_instructions",
                "duration_minutes",
                "location",
                "priority",
                "visit_time",
                "notes",
                "tags",
            ),
            default_sort="date",
            descending=True,
            name_fields=("reason", "visit_type"),
            refs=(PRACTITIONER_REF,),
        ),
        Category(
            kind="treatments",
            scope="treatments",
            model=Treatment,
            entity_type=EntityType.TREATMENT,
            label="Treatment",
            fields=(
                "treatment_name",
                "treatment_type",
                "start_date",
                "end_date",
                "status",
                "treatment_category",
                "frequency",
                "outcome",
                "description",
                "location",
                "dosage",
                "mode",
                "notes",
                "tags",
            ),
            default_sort="start_date",
            descending=True,
            name_fields=("treatment_name",),
            refs=(PRACTITIONER_REF, CONDITION_REF),
        ),
        Category(
            kind="medical_equipment",
            scope="medical_equipment",
            model=MedicalEquipment,
            entity_type=EntityType.MEDICAL_EQUIPMENT,
            label="Medical equipment",
            fields=(
                "equipment_name",
                "equipment_type",
                "manufacturer",
                "model_number",
                "serial_number",
                "prescribed_date",
                "last_service_date",
                "next_service_date",
                "usage_instructions",
                "status",
                "supplier",
                "notes",
                "tags",
            ),
            default_sort="prescribed_date",
            descending=True,
            name_fields=("equipment_name",),
            refs=(PRACTITIONER_REF,),
        ),
        Category(
            kind="insurance",
            scope="insurance",
            model=Insurance,
            entity_type=EntityType.INSURANCE,
            label="Insurance",
            # member_id and group_number are the point of this scope: only a token
            # that can read insurance sees them
            fields=(
                "insurance_type",
                "company_name",
                "employer_group",
                "member_name",
                "member_id",
                "group_number",
                "plan_name",
                "policy_holder_name",
                "relationship_to_holder",
                "effective_date",
                "expiration_date",
                "status",
                "is_primary",
                "coverage_details",
                "contact_info",
                "notes",
                "tags",
            ),
            default_sort="effective_date",
            descending=True,
            name_fields=("company_name", "insurance_type"),
            refs=(PRACTITIONER_REF,),
        ),
        Category(
            kind="emergency_contacts",
            scope="emergency_contacts",
            model=EmergencyContact,
            entity_type=EntityType.EMERGENCY_CONTACT,
            label="Emergency contact",
            fields=(
                "name",
                "relationship",
                "phone_number",
                "secondary_phone",
                "email",
                "is_primary",
                "is_active",
                "address",
                "notes",
            ),
            default_sort="name",
            descending=False,
            name_fields=("name",),
        ),
        Category(
            kind="family_history",
            scope="family_history",
            model=FamilyMember,
            entity_type=EntityType.FAMILY_MEMBER,
            label="Family member",
            fields=(
                "name",
                "relationship",
                "gender",
                "birth_year",
                "death_year",
                "is_deceased",
                "notes",
            ),
            default_sort="name",
            descending=False,
            name_fields=("name",),
            children=(
                Child(
                    key="conditions",
                    kind="family_conditions",
                    model=FamilyCondition,
                    foreign_key="family_member_id",
                    fields=(
                        "condition_name",
                        "diagnosis_age",
                        "severity",
                        "status",
                        "condition_type",
                        "notes",
                        "icd10_code",
                    ),
                    order_by=("condition_name", "id"),
                ),
            ),
        ),
        Category(
            kind="imaging_studies",
            scope="imaging_studies",
            model=ImagingStudy,
            entity_type=EntityType.IMAGING_STUDY,
            label="Imaging study",
            fields=(
                "study_date",
                "modalities",
                "body_part",
                "study_description",
                "accession_number",
                "institution_name",
                "referring_physician",
                "title",
                "notes",
                "tags",
                "series_count",
                "instance_count",
            ),
            detail_fields=("report_text",),
            default_sort="study_date",
            descending=True,
            name_fields=("title", "study_description"),
            # An unnamed study is named by its modality codes, as ImagingStudy.display_name does
            name_list="modalities",
            refs=(PRACTITIONER_REF,),
        ),
        Category(
            kind="blood_donations",
            scope="blood_donations",
            model=BloodDonation,
            entity_type=EntityType.BLOOD_DONATION,
            label="Blood donation",
            fields=(
                "donation_date",
                "donation_type",
                "location",
                "systolic_bp",
                "diastolic_bp",
                "temperature",
                "hemoglobin",
                "notes",
                "tags",
            ),
            default_sort="donation_date",
            descending=True,
            name_fields=("donation_type",),
        ),
        Category(
            kind="practitioners",
            scope="directory",
            model=Practitioner,
            entity_type=EntityType.PRACTITIONER,
            label="Practitioner",
            fields=("name", "phone_number", "email", "website", "rating"),
            default_sort="name",
            descending=False,
            name_fields=("name",),
            refs=(PRACTICE_REF,),
            computed={
                "specialty": lambda row: (
                    row.specialty_rel.name if row.specialty_rel else None
                )
            },
            load=(selectinload(Practitioner.specialty_rel),),
            patient_scoped=False,
        ),
        Category(
            kind="pharmacies",
            scope="directory",
            model=Pharmacy,
            entity_type=EntityType.PHARMACY,
            label="Pharmacy",
            fields=(
                "name",
                "brand",
                "street_address",
                "city",
                "state",
                "zip_code",
                "country",
                "store_number",
                "phone_number",
                "fax_number",
                "email",
                "website",
                "hours",
                "drive_through",
                "twenty_four_hour",
                "specialty_services",
            ),
            default_sort="name",
            descending=False,
            name_fields=("name",),
            patient_scoped=False,
        ),
        Category(
            kind="practices",
            scope="directory",
            model=Practice,
            entity_type=EntityType.PRACTICE,
            label="Practice",
            fields=(
                "name",
                "phone_number",
                "fax_number",
                "website",
                "patient_portal_url",
                "notes",
                "locations",
            ),
            default_sort="name",
            descending=False,
            name_fields=("name",),
            patient_scoped=False,
        ),
    )
}

# What an agent may see of a document (an attached file): metadata only, never the
# file's content. storage_backend names the system that holds it (local, paperless or
# papra); the stored path, external ids and whose account it is in stay out.
DOCUMENT_KIND = "documents"
DOCUMENT_SCOPE = "documents"
DOCUMENT_FIELDS = (
    "file_name",
    "file_type",
    "file_size",
    "description",
    "category",
    "storage_backend",
)
DOCUMENT_LABEL = "Document"
DOCUMENT_MODEL = EntityFile

# Every kind a tool can be asked about, in display order
KINDS: tuple[str, ...] = tuple(REGISTRY) + (DOCUMENT_KIND,)

# A patient is not a kind (list_records does not take it): list_patients serves it, and
# get_record opens one by the id list_patients gave
PATIENT_KIND = "patients"
GET_KINDS: tuple[str, ...] = KINDS + (PATIENT_KIND,)

LABELS = {
    **{kind: spec.label for kind, spec in REGISTRY.items()},
    DOCUMENT_KIND: DOCUMENT_LABEL,
}


def scope_of(kind: str) -> str:
    return DOCUMENT_SCOPE if kind == DOCUMENT_KIND else REGISTRY[kind].scope


def column_kind(model: type, name: str) -> Optional[str]:
    """How a column filters and sorts: str, number, bool, date, datetime, time (filters
    only) or tags (filters only); None if not at all."""
    column_type = model.__table__.columns[name].type
    if isinstance(column_type, Boolean):
        return "bool"
    if isinstance(column_type, Time):
        return "time"
    # The tag lists only: other JSON holds nested data, which a filter cannot reach
    if isinstance(column_type, JSON) and name == "tags":
        return "tags"
    if isinstance(column_type, UtcDateTime):
        return "datetime"
    if isinstance(column_type, Date):
        return "date"
    if isinstance(column_type, (Integer, Float, Numeric)):
        return "number"
    if isinstance(column_type, (String, Text)):
        return "str"
    return None  # Other JSON and the like


def _check() -> None:
    """Fail at import if the registry names a column that is not there."""
    kinds = [kind for kind in REGISTRY] + [DOCUMENT_KIND]
    kinds += [
        child.kind
        for spec in REGISTRY.values()
        for child in spec.children
        if child.kind
    ]
    missing = [kind for kind in kinds if kind not in PREFIXES]
    if missing or len(set(PREFIXES.values())) != len(PREFIXES):
        raise RuntimeError(f"Opaque id prefixes are missing or repeated: {missing}")
    for spec in REGISTRY.values():
        if spec.scope not in CATEGORIES:
            raise RuntimeError(f"{spec.kind}: unknown scope {spec.scope}")
        columns = spec.model.__table__.columns
        if "updated_at" not in columns:
            raise RuntimeError(f"{spec.kind}: no updated_at column")
        named = (
            list(spec.fields)
            + list(spec.detail_fields)
            + list(spec.name_columns)
            + [spec.default_sort, *spec.sort_fallbacks]
            + [ref.column for ref in spec.refs]
        )
        for name in named:
            if name not in columns:
                raise RuntimeError(f"{spec.kind}: {name} is not a column")
        for ref in spec.refs:
            if ref.target not in REGISTRY:
                raise RuntimeError(
                    f"{spec.kind}: {ref.key} points to unknown {ref.target}"
                )
        for child in spec.children:
            child_columns = child.model.__table__.columns
            if child.kind and "updated_at" not in child_columns:
                raise RuntimeError(f"{spec.kind}.{child.key}: no updated_at column")
            for name in (*child.fields, child.foreign_key, *child.order_by):
                if name not in child_columns:
                    raise RuntimeError(
                        f"{spec.kind}.{child.key}: {name} is not a column"
                    )
        if spec.patient_scoped and "patient_id" not in columns:
            raise RuntimeError(f"{spec.kind}: not tied to a patient")
    for name in DOCUMENT_FIELDS:
        if name not in DOCUMENT_MODEL.__table__.columns:
            raise RuntimeError(f"documents: {name} is not a column")


_check()
