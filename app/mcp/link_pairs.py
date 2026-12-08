"""Links between records: which kinds can be linked, and how a record shows its links.

A link joins two records of one patient (a visit and a lab result, a lab result and a
condition, and so on). The web app keeps each kind of link in its own table; this
module lists the ones agents can use, one table for each pair of kinds, and shows a
record's links in get_record. app.mcp.link_writes changes them.

Not offered yet (see "Deferred" in plans/mcp.md): visit with condition, which waits
for the upstream decision on a visit's single condition. A record shows no links of
that kind either.

A link is the pair of records: the web app allows one link between two records, and
so does MCP. Two tables have no database rule for it, so an old duplicate can exist;
reads show the oldest row of the pair.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import LAB_RESULT_LINK_PURPOSES
from app.mcp.ids import encode_id
from app.mcp.principal import McpPrincipal
from app.mcp.registry import REGISTRY, Category, Ref
from app.mcp.scopes import AccessLevel, level_of
from app.mcp.writables import Field
from app.models.associations import (
    ConditionMedication,
    EncounterImagingStudy,
    EncounterInjury,
    EncounterLabResult,
    EncounterMedication,
    EncounterProcedure,
    EncounterSymptom,
    ImagingStudyCondition,
    ImagingStudyProcedure,
    InjuryCondition,
    InjuryMedication,
    InjuryProcedure,
    InjuryTreatment,
    LabResultCondition,
    LabResultMedication,
    LabResultProcedure,
    SymptomCondition,
    SymptomMedication,
    SymptomTreatment,
    TreatmentEncounter,
    TreatmentEquipment,
    TreatmentLabResult,
    TreatmentMedication,
)
from app.schemas.encounter import ENCOUNTER_LAB_RESULT_PURPOSES
from app.schemas.symptom import VALID_RELATIONSHIP_TYPES
from app.schemas.treatment import (
    MAX_VISIT_SEQUENCE,
    VALID_VISIT_LABELS,
    TreatmentEncounterCreate,
    TreatmentEncounterUpdate,
    TreatmentEquipmentCreate,
    TreatmentEquipmentUpdate,
    TreatmentLabResultCreate,
    TreatmentLabResultUpdate,
    TreatmentMedicationCreate,
    TreatmentMedicationUpdate,
)

# The most links a record shows for one kind; more are counted in links_truncated
MAX_LINKS_PER_CATEGORY = 25
# The web app's limit for a link's note
MAX_NOTE_LENGTH = 500


@dataclass(frozen=True)
# pylint: disable-next=too-many-instance-attributes
class LinkTable:
    """The table that links one kind of record to another, and the columns it uses."""

    model: type
    first: str
    first_column: str
    second: str
    second_column: str
    # The values a link carries besides its note, named after their columns
    attributes: tuple[Field, ...] = ()
    # Shown to agents but not changed by them: the web app cannot show or remove
    # these links yet
    read_only: bool = False
    # Shared records a link points to besides the two it joins, set and shown by id
    refs: tuple[Ref, ...] = ()
    # The web API's schemas for the link, whose rules agents meet too; needed for
    # anything but a choice from a list
    create_schema: Optional[type[BaseModel]] = None
    update_schema: Optional[type[BaseModel]] = None

    @property
    def kinds(self) -> frozenset[str]:
        return frozenset((self.first, self.second))

    def column_of(self, kind: str) -> str:
        return self.first_column if kind == self.first else self.second_column

    def other_kind(self, kind: str) -> str:
        return self.second if kind == self.first else self.first


_LAB_RESULT_PURPOSE = Field(
    "purpose",
    "choice",
    "Why the lab result is linked.",
    choices=tuple(LAB_RESULT_LINK_PURPOSES),
)
_VISIT_LAB_RESULT_PURPOSE = Field(
    "purpose",
    "choice",
    "Why the lab result is linked to the visit.",
    choices=tuple(ENCOUNTER_LAB_RESULT_PURPOSES),
)

# What a treatment's links carry. A medication link's empty values mean that the
# medication's own apply, as the web app shows them
_TREATMENT_MEDICATION = (
    Field(
        "specific_dosage",
        "text",
        "The dose within this treatment; empty means the medication's own.",
        max_length=200,
    ),
    Field(
        "specific_frequency",
        "text",
        "How often it is taken within this treatment; empty means the medication's "
        "own.",
        max_length=100,
    ),
    Field(
        "specific_duration",
        "text",
        "How long it is taken in this treatment, such as 6 weeks.",
        max_length=100,
    ),
    Field(
        "timing_instructions",
        "text",
        "When or how to take it, such as with food.",
        max_length=300,
    ),
    Field(
        "specific_start_date",
        "date",
        "The day it starts in this treatment, as YYYY-MM-DD; empty means the "
        "medication's own.",
    ),
    Field(
        "specific_end_date",
        "date",
        "The day it ends in this treatment, as YYYY-MM-DD, not before "
        "specific_start_date; empty means the medication's own.",
    ),
)
# Who prescribed it and who fills it within the treatment, if not the medication's own
_TREATMENT_MEDICATION_REFS = (
    Ref("prescriber", "specific_prescriber_id", "practitioners"),
    Ref("pharmacy", "specific_pharmacy_id", "pharmacies"),
)
_TREATMENT_VISIT = (
    Field(
        "visit_label",
        "choice",
        "The visit's part in the treatment.",
        choices=VALID_VISIT_LABELS,
    ),
    Field(
        "visit_sequence",
        "integer",
        "The visit's number in the treatment's series, from 1.",
        minimum=1,
        maximum=MAX_VISIT_SEQUENCE,
    ),
)
_TREATMENT_LAB_RESULT = (
    _LAB_RESULT_PURPOSE,
    Field(
        "expected_frequency",
        "text",
        "How often the test is expected, such as every 3 months.",
        max_length=100,
    ),
)
_TREATMENT_EQUIPMENT = (
    Field(
        "usage_frequency",
        "text",
        "How often the equipment is used, such as nightly.",
        max_length=100,
    ),
    Field(
        "specific_settings",
        "text",
        "The settings used for this treatment, such as pressure 10 cmH2O.",
        max_length=300,
    ),
)
_SYMPTOM_MEDICATION = (
    Field(
        "relationship_type",
        "choice",
        "How the medication relates to the symptom.",
        choices=tuple(VALID_RELATIONSHIP_TYPES),
    ),
)

LINKS: tuple[LinkTable, ...] = (
    LinkTable(
        LabResultCondition,
        "lab_results",
        "lab_result_id",
        "conditions",
        "condition_id",
        (_LAB_RESULT_PURPOSE,),
    ),
    LinkTable(
        LabResultMedication,
        "lab_results",
        "lab_result_id",
        "medications",
        "medication_id",
    ),
    LinkTable(
        LabResultProcedure,
        "lab_results",
        "lab_result_id",
        "procedures",
        "procedure_id",
        (_LAB_RESULT_PURPOSE,),
    ),
    LinkTable(
        EncounterLabResult,
        "visits",
        "encounter_id",
        "lab_results",
        "lab_result_id",
        (_VISIT_LAB_RESULT_PURPOSE,),
    ),
    LinkTable(
        EncounterProcedure, "visits", "encounter_id", "procedures", "procedure_id"
    ),
    LinkTable(EncounterSymptom, "visits", "encounter_id", "symptoms", "symptom_id"),
    LinkTable(EncounterInjury, "visits", "encounter_id", "injuries", "injury_id"),
    LinkTable(
        EncounterMedication, "visits", "encounter_id", "medications", "medication_id"
    ),
    LinkTable(
        EncounterImagingStudy,
        "visits",
        "encounter_id",
        "imaging_studies",
        "imaging_study_id",
    ),
    LinkTable(
        ConditionMedication,
        "conditions",
        "condition_id",
        "medications",
        "medication_id",
    ),
    LinkTable(
        SymptomCondition,
        "symptoms",
        "symptom_id",
        "conditions",
        "condition_id",
        read_only=True,
    ),
    LinkTable(
        SymptomTreatment,
        "symptoms",
        "symptom_id",
        "treatments",
        "treatment_id",
        read_only=True,
    ),
    LinkTable(
        InjuryMedication,
        "injuries",
        "injury_id",
        "medications",
        "medication_id",
        read_only=True,
    ),
    LinkTable(
        InjuryCondition,
        "injuries",
        "injury_id",
        "conditions",
        "condition_id",
        read_only=True,
    ),
    LinkTable(
        InjuryTreatment,
        "injuries",
        "injury_id",
        "treatments",
        "treatment_id",
        read_only=True,
    ),
    LinkTable(
        InjuryProcedure,
        "injuries",
        "injury_id",
        "procedures",
        "procedure_id",
        read_only=True,
    ),
    LinkTable(
        TreatmentMedication,
        "treatments",
        "treatment_id",
        "medications",
        "medication_id",
        _TREATMENT_MEDICATION,
        refs=_TREATMENT_MEDICATION_REFS,
        create_schema=TreatmentMedicationCreate,
        update_schema=TreatmentMedicationUpdate,
    ),
    LinkTable(
        TreatmentEncounter,
        "visits",
        "encounter_id",
        "treatments",
        "treatment_id",
        _TREATMENT_VISIT,
        create_schema=TreatmentEncounterCreate,
        update_schema=TreatmentEncounterUpdate,
    ),
    LinkTable(
        TreatmentLabResult,
        "lab_results",
        "lab_result_id",
        "treatments",
        "treatment_id",
        _TREATMENT_LAB_RESULT,
        create_schema=TreatmentLabResultCreate,
        update_schema=TreatmentLabResultUpdate,
    ),
    LinkTable(
        TreatmentEquipment,
        "treatments",
        "treatment_id",
        "medical_equipment",
        "equipment_id",
        _TREATMENT_EQUIPMENT,
        create_schema=TreatmentEquipmentCreate,
        update_schema=TreatmentEquipmentUpdate,
    ),
    LinkTable(
        SymptomMedication,
        "symptoms",
        "symptom_id",
        "medications",
        "medication_id",
        _SYMPTOM_MEDICATION,
        read_only=True,
    ),
    LinkTable(
        ImagingStudyProcedure,
        "imaging_studies",
        "imaging_study_id",
        "procedures",
        "procedure_id",
    ),
    LinkTable(
        ImagingStudyCondition,
        "imaging_studies",
        "imaging_study_id",
        "conditions",
        "condition_id",
    ),
)

_BY_PAIR: dict[frozenset[str], LinkTable] = {table.kinds: table for table in LINKS}


def _check() -> None:
    """Fail at import if a table is not what the list says it is."""
    if len(_BY_PAIR) != len(LINKS):
        raise RuntimeError("links: a pair of kinds has two tables")
    for table in LINKS:
        name = table.model.__tablename__
        columns = table.model.__table__.columns
        for kind, column in (
            (table.first, table.first_column),
            (table.second, table.second_column),
        ):
            spec = REGISTRY.get(kind)
            if spec is None or not spec.patient_scoped:
                raise RuntimeError(f"links {name}: {kind} is not a patient record")
            if column not in columns:
                raise RuntimeError(f"links {name}: {column} is not a column")
            targets = {key.column.table.name for key in columns[column].foreign_keys}
            if targets != {spec.model.__tablename__}:
                raise RuntimeError(f"links {name}: {column} does not point to {kind}")
        if table.first == table.second:
            raise RuntimeError(f"links {name}: a kind cannot link to itself")
        for column in ("id", "relevance_note", "updated_at"):
            if column not in columns:
                raise RuntimeError(f"links {name}: no {column} column")
        if columns["updated_at"].nullable:
            raise RuntimeError(f"links {name}: updated_at can be null")
        _check_values(table)


def _check_values(table: LinkTable) -> None:
    """Fail at import if what a link carries is not what its table and schemas hold."""
    name = table.model.__tablename__
    columns = table.model.__table__.columns
    for attribute in table.attributes:
        if attribute.name not in columns:
            raise RuntimeError(f"links {name}: {attribute.name} is not a column")
    for ref in table.refs:
        target = REGISTRY[ref.target]
        # A patient's record would need its patient checked, which reads do not do
        if target.patient_scoped:
            raise RuntimeError(f"links {name}: {ref.key} is not a shared record")
        targets = {key.column.table.name for key in columns[ref.column].foreign_keys}
        if targets != {target.model.__tablename__}:
            raise RuntimeError(
                f"links {name}: {ref.column} does not point to {ref.key}"
            )
    schemas = (table.create_schema, table.update_schema)
    if None in schemas:
        plain = not table.refs and all(a.kind == "choice" for a in table.attributes)
        if schemas != (None, None) or not (plain or table.read_only):
            raise RuntimeError(f"links {name}: its values need the web API's schemas")
        return
    sent = [a.name for a in table.attributes] + [ref.column for ref in table.refs]
    for schema in schemas:
        if any(field not in schema.model_fields for field in sent):
            raise RuntimeError(f"links {name}: {schema.__name__} lacks a value")


_check()


def table_for(first: str, second: str) -> Optional[LinkTable]:
    """The table that links these two kinds, in either order, or None."""
    return _BY_PAIR.get(frozenset((first, second)))


def tables_of(kind: str) -> list[LinkTable]:
    """The tables that link a kind to others, in the order of the other kinds."""
    order = list(REGISTRY)
    found = [table for table in LINKS if kind in table.kinds]
    return sorted(found, key=lambda table: order.index(table.other_kind(kind)))


def partners(kind: str) -> list[str]:
    """The kinds agents can link a kind to."""
    return [table.other_kind(kind) for table in tables_of(kind) if not table.read_only]


def can_link(principal: McpPrincipal, table: LinkTable) -> bool:
    """Whether the token may change links of this table: write on both kinds, for
    a table agents can change at all."""
    return not table.read_only and all(
        level_of(principal.scopes, REGISTRY[kind].scope) >= AccessLevel.WRITE
        for kind in table.kinds
    )


def can_link_anything(principal: McpPrincipal) -> bool:
    return any(can_link(principal, table) for table in LINKS)


def record_name(spec: Category, row: Any) -> Optional[str]:
    """The name a record is shown by when another record points to it."""
    for field in spec.name_fields:
        value = getattr(row, field, None)
        if value:
            return str(value)
    return None


def stamp(value: Any) -> Optional[str]:
    """A stored time as agents see it, marked with the Z as get_record marks any
    record's updated_at.

    The row must have been read from the database, after a write too (refresh it):
    the time a row was given is not the time stored when the database's own time zone
    differs from UTC, and what get_record shows, and a write checks, is the stored one.
    """
    if value is None:
        return None
    return value.isoformat() + ("Z" if value.tzinfo is None else "")


def attributes_of(table: LinkTable, link: Any) -> dict[str, Any]:
    """Every attribute of the table's links, with null for one that is not set. Not
    its references, which only shown_attributes and referenced_names give."""
    values = {}
    for attribute in table.attributes:
        value = getattr(link, attribute.name)
        values[attribute.name] = value.isoformat() if isinstance(value, date) else value
    return values


def referenced_names(db: Session, ref: Ref, links: list) -> dict[int, Optional[str]]:
    """The names of the records these links point to through ref, by database id."""
    wanted = {getattr(link, ref.column) for link in links} - {None}
    if not wanted:
        return {}
    target = REGISTRY[ref.target]
    rows = db.scalars(select(target.model).where(target.model.id.in_(wanted)))
    return {row.id: record_name(target, row) for row in rows}


def shown_attributes(
    db: Session, principal: McpPrincipal, table: LinkTable, links: list
) -> list[dict[str, Any]]:
    """What each of these links carries, as agents see it.

    A reference is {"id", "name"}, and is left out for a token that cannot read what
    it points to, as a record's own references are.
    """
    shown = [attributes_of(table, link) for link in links]
    for ref in table.refs:
        target = REGISTRY[ref.target]
        if level_of(principal.scopes, target.scope) < AccessLevel.READ:
            continue
        names = referenced_names(db, ref, links)
        for values, link in zip(shown, links):
            record_id = getattr(link, ref.column)
            values[ref.key] = (
                {
                    "id": encode_id(principal.token_id, target.kind, record_id),
                    "name": names[record_id],
                }
                if record_id in names
                else None
            )
    return shown


def _visible_rows(table: LinkTable, kind: str, row: Any) -> tuple:
    """What picks a record's links of one table: the oldest row for each record
    linked to, and only to a record of the same patient."""
    other = table.other_kind(kind)
    model = table.model
    mine = getattr(model, table.column_of(kind))
    theirs = getattr(model, table.column_of(other))
    oldest = select(func.min(model.id)).where(mine == row.id).group_by(theirs)
    return (model.id.in_(oldest), REGISTRY[other].model.patient_id == row.patient_id)


def _links_through(  # pylint: disable=too-many-locals
    db: Session, principal: McpPrincipal, spec: Category, row: Any, table: LinkTable
) -> tuple[list[dict[str, Any]], Optional[dict[str, Any]]]:
    """A record's links of one table: entries, and the count if some were cut."""
    other = table.other_kind(spec.kind)
    target = REGISTRY[other]
    theirs = getattr(table.model, table.column_of(other))
    where = _visible_rows(table, spec.kind, row)
    names = [getattr(target.model, name) for name in target.name_fields]
    found = db.execute(
        select(table.model, *names)
        .join(target.model, target.model.id == theirs)
        .where(*where)
        .order_by(table.model.id)
        .limit(MAX_LINKS_PER_CATEGORY + 1)
    ).all()
    cut = None
    if len(found) > MAX_LINKS_PER_CATEGORY:
        # pylint: disable-next=not-callable
        count = func.count()
        total = db.scalar(
            select(count)
            .select_from(table.model)
            .join(target.model, target.model.id == theirs)
            .where(*where)
        )
        cut = {"category": other, "total": total}
        found = found[:MAX_LINKS_PER_CATEGORY]
    carried = shown_attributes(db, principal, table, [link for link, *_ in found])
    entries = [
        {
            "category": other,
            "id": encode_id(
                principal.token_id, other, getattr(link, table.column_of(other))
            ),
            "name": next((str(value) for value in values if value), None),
            "note": link.relevance_note,
            "attributes": attributes,
            "updated_at": stamp(link.updated_at),
        }
        for (link, *values), attributes in zip(found, carried)
    ]
    return entries, cut


def render_links(
    db: Session, principal: McpPrincipal, spec: Category, row: Any
) -> dict[str, Any]:
    """The links of a record, for get_record: {"links": [...]} and, where a kind has
    more than MAX_LINKS_PER_CATEGORY, {"links_truncated": [{category, total}]}.

    A link is shown only when the token can read both kinds, and to a record of the
    same patient. With no readable kind to link to, the keys are left out entirely,
    because null or an empty list would show that the record can have links.
    """
    shown = [
        table
        for table in tables_of(spec.kind)
        if level_of(principal.scopes, REGISTRY[table.other_kind(spec.kind)].scope)
        >= AccessLevel.READ
    ]
    if not shown:
        return {}
    entries: list[dict[str, Any]] = []
    truncated: list[dict[str, Any]] = []
    for table in shown:
        found, cut = _links_through(db, principal, spec, row, table)
        entries.extend(found)
        if cut is not None:
            truncated.append(cut)
    links: dict[str, Any] = {"links": entries}
    if truncated:
        links["links_truncated"] = truncated
    return links
