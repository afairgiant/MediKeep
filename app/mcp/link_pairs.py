"""Links between records: which kinds can be linked, and how a record shows its links.

A link joins two records of one patient (a visit and a lab result, a lab result and a
condition, and so on). The web app keeps each kind of link in its own table; this
module lists the ones agents can use, one table for each pair of kinds, and shows a
record's links in get_record. app.mcp.link_writes changes them.

Not offered yet (see "Deferred" in plans/mcp.md): the five tables that carry more
than a note and a purpose (a treatment's links to medications, visits, lab results
and equipment, and a symptom's links to medications), and visit with condition,
which waits for the upstream decision on a visit's single condition. A record shows
no links of those kinds either.

A link is the pair of records: the web app allows one link between two records, and
so does MCP. Two tables have no database rule for it, so an old duplicate can exist;
reads show the oldest row of the pair.
"""

from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import LAB_RESULT_LINK_PURPOSES
from app.mcp.ids import encode_id
from app.mcp.principal import McpPrincipal
from app.mcp.registry import REGISTRY, Category
from app.mcp.scopes import AccessLevel, level_of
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
    SymptomTreatment,
)
from app.schemas.encounter import ENCOUNTER_LAB_RESULT_PURPOSES

# The most links a record shows for one kind; more are counted in links_truncated
MAX_LINKS_PER_CATEGORY = 25
# The web app's limit for a link's note
MAX_NOTE_LENGTH = 500


@dataclass(frozen=True)
class LinkAttribute:
    """A value a link carries besides its note, set from a fixed list."""

    name: str
    description: str
    choices: tuple[str, ...]


@dataclass(frozen=True)
class LinkTable:
    """The table that links one kind of record to another, and the columns it uses."""

    model: type
    first: str
    first_column: str
    second: str
    second_column: str
    attributes: tuple[LinkAttribute, ...] = ()
    # Shown to agents but not changed by them: the web app cannot show or remove
    # these links yet
    read_only: bool = False

    @property
    def kinds(self) -> frozenset[str]:
        return frozenset((self.first, self.second))

    def column_of(self, kind: str) -> str:
        return self.first_column if kind == self.first else self.second_column

    def other_kind(self, kind: str) -> str:
        return self.second if kind == self.first else self.first


_LAB_RESULT_PURPOSE = LinkAttribute(
    "purpose",
    "Why the lab result is linked",
    tuple(LAB_RESULT_LINK_PURPOSES),
)
_VISIT_LAB_RESULT_PURPOSE = LinkAttribute(
    "purpose",
    "Why the lab result is linked to the visit",
    tuple(ENCOUNTER_LAB_RESULT_PURPOSES),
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
        for attribute in table.attributes:
            if attribute.name not in columns:
                raise RuntimeError(f"links {name}: {attribute.name} is not a column")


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
    """Every attribute of the table's links, with null for one that is not set."""
    return {
        attribute.name: getattr(link, attribute.name) for attribute in table.attributes
    }


def _visible_rows(table: LinkTable, kind: str, row: Any) -> tuple:
    """What picks a record's links of one table: the oldest row for each record
    linked to, and only to a record of the same patient."""
    other = table.other_kind(kind)
    model = table.model
    mine = getattr(model, table.column_of(kind))
    theirs = getattr(model, table.column_of(other))
    oldest = select(func.min(model.id)).where(mine == row.id).group_by(theirs)
    return (model.id.in_(oldest), REGISTRY[other].model.patient_id == row.patient_id)


def _links_through(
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
    entries = [
        {
            "category": other,
            "id": encode_id(
                principal.token_id, other, getattr(link, table.column_of(other))
            ),
            "name": next((str(value) for value in values if value), None),
            "note": link.relevance_note,
            "attributes": attributes_of(table, link),
            "updated_at": stamp(link.updated_at),
        }
        for link, *values in found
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
