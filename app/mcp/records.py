"""Reading records for agents: scoped queries, allowlisted output, opaque ids.

Every lookup puts the access rules in the query itself: the token's patients, the
user's ownership of them, the category's access level. A record that is missing and
one that is not allowed therefore take the same path and give the same answer. A
denial is reported to the agent as "nothing there" (an empty page, or "could not be
found") and to the security log with its real reason. Output is built only from the
allowlists in app.mcp.registry.
"""

import hashlib
import json
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Optional, Sequence

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from app.core.utils.datetime_utils import (
    facility_day_start_utc,
    facility_next_day_start_utc,
    utc_isoformat,
)
from app.crud.base_tags import tag_condition
from app.mcp.ids import decode_cursor, decode_id, encode_cursor, encode_id
from app.mcp.link_pairs import render_links
from app.mcp.principal import McpPrincipal
from app.mcp.record_args import (
    Filter,
    GetArgs,
    ListArgs,
    filter_fields,
    parse_list_args,
)
from app.mcp.registry import (
    DOCUMENT_FIELDS,
    DOCUMENT_KIND,
    DOCUMENT_MODEL,
    LABELS,
    REGISTRY,
    Category,
    Child,
    Ref,
    column_kind,
    scope_of,
)
from app.mcp.result import NotFound, ToolError, ToolResult
from app.mcp.scopes import AccessLevel, level_of
from app.models.activity_log import EntityType
from app.models.patient import Patient
from app.services.export_attachments import ATTACHMENT_SOURCES, SOURCE_BY_ENTITY_TYPE

# List fields that can be empty in the database: an agent still gets a list
_LISTS = frozenset(
    {
        "tags",
        "typical_triggers",
        "triggers",
        "relief_methods",
        "associated_symptoms",
        "modalities",
        "locations",
    }
)

# The export calls the visit scope "encounters"; agents are only ever told "visits"
_KIND_OF_EXPORT_SCOPE = {"encounters": "visits"}


def _parent_kind(source) -> str:
    """The kind an agent knows a document's parent record by."""
    return _KIND_OF_EXPORT_SCOPE.get(source.scope, source.scope)


_Resolved = dict[str, dict[int, tuple[Optional[int], Optional[str]]]]


def _check_document_parents() -> None:
    for source in ATTACHMENT_SOURCES:
        if _parent_kind(source) not in REGISTRY:
            raise RuntimeError(f"documents: parent {source.scope} is not a kind")


_check_document_parents()


def read_value(name: str, value: Any) -> Any:
    """A stored value as an agent reads it: dates as text, moments marked UTC."""
    if value is None:
        return [] if name in _LISTS else None
    if isinstance(value, datetime):
        return utc_isoformat(value)
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _readable(principal: McpPrincipal, scope: str) -> bool:
    return level_of(principal.scopes, scope) >= AccessLevel.READ


def _visible_patients(principal: McpPrincipal, patient_id: Optional[int] = None):
    """The token's patients, still owned by its user: the one source of patient scope."""
    visible = select(Patient.id).where(
        Patient.id.in_(principal.patient_ids),
        Patient.owner_user_id == principal.user_id,
    )
    return (
        visible.where(Patient.id == patient_id) if patient_id is not None else visible
    )


def _named_patient(principal: McpPrincipal, kind: str, raw: str) -> int:
    """The patient a call names.

    Raises:
        NotFound: the id is forged, another token's, outside the token, no longer the
            user's, or the token may not read patient details. All read the same.
    """
    patient_id = decode_id(principal.token_id, "patient", raw)
    if (
        patient_id is None
        or patient_id not in principal.patient_ids
        or not _readable(principal, "patient")
    ):
        raise NotFound("Patient", kind, "patient_not_in_token")
    return patient_id


def _implicit_patient(
    principal: McpPrincipal,
) -> tuple[Optional[int], Optional[str]]:
    """The patient of a call that names none, or why there is none (the answer is then empty).

    Raises:
        ToolError: a token for several patients was not told which one.
    """
    if len(principal.patient_ids) == 1:
        return principal.patient_ids[0], None
    if not _readable(principal, "patient"):
        # Cannot name a patient without patient details: fail closed
        return None, "patient_not_named"
    raise ToolError(
        "patient_id is required: this token covers more than one patient. "
        "Use list_patients to get their ids."
    )


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _filter_clause(column: Any, how: str, item: Filter) -> ColumnElement:
    if how == "tags":
        return tag_condition(column, item.value)
    if item.op == "contains":
        return column.ilike(_like(item.value), escape="\\")
    if how == "datetime" and item.whole_day:
        # A day is the facility's, as everywhere in the app
        start = facility_day_start_utc(item.value)
        end = facility_next_day_start_utc(item.value)
        # The last day there is has no next, and its range ends on the last instant
        before_end = column <= end if item.value == date.max else column < end
        if item.op == "eq":
            return and_(column >= start, before_end)
        return column >= start if item.op == "gte" else before_end
    if how == "str" and item.op == "eq":
        return func.lower(column) == item.value.lower()
    if item.op == "eq":
        return column == item.value
    return column >= item.value if item.op == "gte" else column <= item.value


def _filter_clauses(kind: str, model: type, filters: tuple[Filter, ...]) -> list:
    kinds = filter_fields(kind)
    return [
        _filter_clause(getattr(model, item.field), kinds[item.field], item)
        for item in filters
    ]


def _document_scope(
    principal: McpPrincipal, patient_id: Optional[int]
) -> Optional[ColumnElement]:
    """Files attached to readable records of the token's patients; None if nothing is readable."""
    visible = _visible_patients(principal, patient_id)
    clauses = [
        and_(
            DOCUMENT_MODEL.entity_type.in_(source.entity_types),
            DOCUMENT_MODEL.entity_id.in_(
                select(source.model.id).where(source.model.patient_id.in_(visible))
            ),
        )
        for source in ATTACHMENT_SOURCES
        if _readable(principal, scope_of(_parent_kind(source)))
    ]
    return or_(*clauses) if clauses else None


def record_statement(principal: McpPrincipal, spec: Category, record_id: int):
    """One record of a kind, only if it belongs to one of the token's patients.

    Missing and not allowed are the same empty result: the scope is in the query.
    """
    statement = select(spec.model).where(spec.model.id == record_id)
    if spec.patient_scoped:
        statement = statement.where(
            spec.model.patient_id.in_(_visible_patients(principal))
        )
    if spec.load:
        statement = statement.options(*spec.load)
    return statement


def patient_statement(principal: McpPrincipal, patient_id: int):
    """One patient, only if it is one of the token's, still owned by its user.

    Missing and not allowed are the same empty result: the scope is in the query.
    """
    return select(Patient).where(
        Patient.id == patient_id, Patient.id.in_(_visible_patients(principal))
    )


def child_statement(
    principal: McpPrincipal, owner: Category, child: Child, row_id: int
):
    """One inner row, only if its record belongs to one of the token's patients.

    Missing and not allowed are the same empty result, as for a record.
    """
    return (
        select(child.model)
        .join(owner.model, owner.model.id == getattr(child.model, child.foreign_key))
        .where(
            child.model.id == row_id,
            owner.model.patient_id.in_(_visible_patients(principal)),
        )
    )


def lock_patient(
    db: Session, principal: McpPrincipal, patient_id: int, kind: str
) -> None:
    """Keep a patient from being deleted or handed over before the write lands.

    Taken before any record of the patient is locked, the order a patient delete
    takes them in.

    Raises:
        NotFound: the patient is no longer the user's own.
    """
    visible = _visible_patients(principal, patient_id).with_for_update(
        read=True, key_share=True
    )
    if db.scalar(visible) is None:
        raise NotFound("Patient", kind, "patient_not_owned")


def record_to_write(
    db: Session, principal: McpPrincipal, category: Category, raw: str
) -> Any:
    """The record an inner row is added to: locked, and still in the user's own patient.

    Raises:
        NotFound: the id is forged, another token's, missing or outside the token;
            all read the same.
    """
    subject = f"{category.label} record"
    record_id = decode_id(principal.token_id, category.kind, raw)
    if record_id is None:
        raise NotFound(subject, category.kind, "invalid_id")
    statement = record_statement(principal, category, record_id)
    found = db.execute(
        statement.with_only_columns(category.model.id, category.model.patient_id)
    ).first()
    if found is None:
        raise NotFound(subject, category.kind, "not_found_or_not_allowed")
    lock_patient(db, principal, found.patient_id, category.kind)
    row = db.scalars(statement.with_for_update(of=category.model)).first()
    if row is None:
        raise NotFound(subject, category.kind, "not_found_or_not_allowed")
    return row


def linked_record(
    db: Session,
    principal: McpPrincipal,
    category: Category,
    record_id: int,
    subject: str,
    *,
    lock: bool,
) -> Any:
    """A record of the token's patients that a link names; with lock, one a link is
    made to, kept from deletion.

    Only a key-share lock, which two callers can hold together, so calls that link the
    same records in opposite order cannot wait for each other. The caller locks the
    record's patient first (lock_patient).

    Raises:
        NotFound: the record is missing or outside the token; both read the same.
    """
    statement = record_statement(principal, category, record_id)
    if lock:
        statement = statement.with_for_update(
            read=True, key_share=True, of=category.model
        ).execution_options(populate_existing=True)
    row = db.scalars(statement).first()
    if row is None:
        raise NotFound(subject, category.kind, "not_found_or_not_allowed")
    return row


def patient_to_write(
    db: Session, principal: McpPrincipal, kind: str, raw: Optional[str]
) -> int:
    """The patient a write names, or the token's only patient, still the user's own.

    Raises:
        NotFound: the patient cannot be used, for whatever reason; all read the same.
        ToolError: a token for several patients was not told which one.
    """
    if raw is not None:
        patient_id = _named_patient(principal, kind, raw)
    else:
        patient_id, denial = _implicit_patient(principal)
        if denial:
            raise NotFound("Patient", kind, denial)
    lock_patient(db, principal, patient_id, kind)
    return patient_id


def render_record(
    db: Session, principal: McpPrincipal, spec: Category, row: Any
) -> dict[str, Any]:
    """A record in full, as get_record shows it."""
    return _render(db, principal, spec, [row], detail=True)[0]


def _fingerprint(args: ListArgs, patient_id: Optional[int]) -> str:
    """Identifies a query, so a cursor from another one is refused."""
    query = [
        args.kind,
        patient_id,
        [[f.field, f.op, str(f.value), f.whole_day] for f in args.filters],
        list(args.order),
        args.descending,
    ]
    return hashlib.sha256(json.dumps(query).encode()).hexdigest()[:12]


def _empty(kind: str, reason: str) -> ToolResult:
    """The answer for a kind the token cannot reach: exactly an empty page."""
    return ToolResult(
        {"category": kind, "items": [], "total": 0, "next_cursor": None}, denied=reason
    )


def resolve_refs(
    db: Session, principal: McpPrincipal, refs: Sequence[Ref], rows: list
) -> _Resolved:
    """The records these rows point to, for each reference the token may show."""
    resolved: _Resolved = {}
    for ref in refs:
        target = REGISTRY[ref.target]
        if not _readable(principal, target.scope):
            continue  # the key is left out, not set to null
        wanted = {getattr(row, ref.column) for row in rows} - {None}
        found: dict[int, tuple[Optional[int], Optional[str]]] = {}
        if wanted:
            names = [getattr(target.model, name) for name in target.name_columns]
            owner = [target.model.patient_id] if target.patient_scoped else []
            statement = select(target.model.id, *owner, *names).where(
                target.model.id.in_(wanted)
            )
            if target.patient_scoped:
                statement = statement.where(
                    target.model.patient_id.in_(_visible_patients(principal))
                )
            for record in db.execute(statement):
                patient = record[1] if target.patient_scoped else None
                found[record[0]] = (
                    patient,
                    target.name_of(record[1 + len(owner) :]),
                )
        resolved[ref.key] = found
    return resolved


def render_ref(
    principal: McpPrincipal, ref: Ref, resolved: _Resolved, row: Any
) -> Optional[dict[str, Any]]:
    """What a row's reference shows: the target's id and name, or null when the row
    points to nothing the token may see. Call it only for a key in resolved.

    A record of a patient is followed only to a record of the same patient.
    """
    target = REGISTRY[ref.target]
    linked = getattr(row, ref.column)
    entry = resolved[ref.key].get(linked) if linked is not None else None
    if entry is not None and (not target.patient_scoped or entry[0] == row.patient_id):
        return {
            "id": encode_id(principal.token_id, target.kind, linked),
            "name": entry[1],
        }
    return None


def _render(
    db: Session,
    principal: McpPrincipal,
    spec: Category,
    rows: list,
    detail: bool,
) -> list[dict[str, Any]]:
    resolved = resolve_refs(db, principal, spec.refs, rows)
    fields = (*spec.fields, *spec.detail_fields) if detail else spec.fields
    items = []
    for row in rows:
        item: dict[str, Any] = {"id": encode_id(principal.token_id, spec.kind, row.id)}
        if detail and spec.patient_scoped and _readable(principal, "patient"):
            item["patient_id"] = encode_id(
                principal.token_id, "patient", row.patient_id
            )
        for name in fields:
            item[name] = read_value(name, getattr(row, name))
        for name, compute in (spec.computed or {}).items():
            item[name] = compute(row)
        for ref in spec.refs:
            if ref.key in resolved:
                item[ref.key] = render_ref(principal, ref, resolved, row)
        item["updated_at"] = read_value("updated_at", row.updated_at)
        if detail:
            for child in spec.children:
                children = db.scalars(
                    select(child.model)
                    .where(getattr(child.model, child.foreign_key) == row.id)
                    .order_by(
                        *(
                            getattr(child.model, name).asc().nulls_last()
                            for name in child.order_by
                        )
                    )
                ).all()
                item[child.key] = [render_child(principal, child, c) for c in children]
            item.update(render_links(db, principal, spec, row))
        items.append(item)
    return items


def render_child(principal: McpPrincipal, child: Child, row: Any) -> dict[str, Any]:
    """An inner row as get_record shows it; with an id and updated_at if it can be changed."""
    item: dict[str, Any] = {}
    if child.kind:
        item["id"] = encode_id(principal.token_id, child.kind, row.id)
    for name in child.fields:
        item[name] = read_value(name, getattr(row, name))
    if child.kind:
        item["updated_at"] = read_value("updated_at", row.updated_at)
    return item


def _render_documents(principal: McpPrincipal, rows: list) -> list[dict[str, Any]]:
    items = []
    for row in rows:
        # A document is visible only through a parent record the token can read
        parent = SOURCE_BY_ENTITY_TYPE.get(row.entity_type)
        item: dict[str, Any] = {
            "id": encode_id(principal.token_id, DOCUMENT_KIND, row.id)
        }
        for name in DOCUMENT_FIELDS:
            item[name] = read_value(name, getattr(row, name))
        item["uploaded_at"] = read_value("uploaded_at", row.uploaded_at)
        if parent is not None:
            kind = _parent_kind(parent)
            item["attached_to"] = {
                "category": kind,
                "id": encode_id(principal.token_id, kind, row.entity_id),
            }
        items.append(item)
    return items


def _order(model: type, names: tuple[str, ...], descending: bool) -> ColumnElement:
    """Order by the first of these columns that has a value; text ignores case."""
    columns = [getattr(model, name) for name in names]
    value = columns[0] if len(columns) == 1 else func.coalesce(*columns)
    if len(names) == 1 and column_kind(model, names[0]) == "str":
        value = func.lower(value)
    return value.desc().nulls_last() if descending else value.asc().nulls_last()


def list_records(
    db: Session, principal: McpPrincipal, arguments: dict[str, Any]
) -> ToolResult:
    """One page of a kind of record, for one patient (or the whole directory).

    Raises:
        ToolError: a bad argument.
        NotFound: patient_id names a patient the token cannot use.
    """
    args = parse_list_args(arguments)
    kind = args.kind
    documents = kind == DOCUMENT_KIND
    spec = None if documents else REGISTRY[kind]
    model = DOCUMENT_MODEL if documents else spec.model
    patient_scoped = documents or spec.patient_scoped
    patient_id = None
    # Checked before the category, so a bad patient id reads the same for every token
    if patient_scoped and args.patient_id is not None:
        patient_id = _named_patient(principal, kind, args.patient_id)
    if not _readable(principal, scope_of(kind)):
        return _empty(kind, "category_not_readable")

    if patient_scoped and patient_id is None:
        patient_id, denial = _implicit_patient(principal)
        if denial:
            return _empty(kind, denial)

    conditions = _filter_clauses(kind, model, args.filters)
    if documents:
        scope = _document_scope(principal, patient_id)
        if scope is None:
            return _empty(kind, "documents_parents_not_readable")
        conditions.append(scope)
    elif spec.patient_scoped:
        conditions.append(
            model.patient_id.in_(_visible_patients(principal, patient_id))
        )

    fingerprint = _fingerprint(args, patient_id)
    offset = 0
    if args.cursor is not None:
        decoded = decode_cursor(principal.token_id, args.cursor)
        if decoded is None or decoded[0] != fingerprint:
            raise ToolError(
                "The cursor does not match this request. Start again without a cursor."
            )
        offset = decoded[1]

    # pylint: disable-next=not-callable
    count = select(func.count()).select_from(model).where(*conditions)
    total = db.scalar(count) or 0
    statement = select(model).where(*conditions)
    if spec is not None and spec.load:
        statement = statement.options(*spec.load)
    rows = db.scalars(
        statement.order_by(_order(model, args.order, args.descending), model.id.asc())
        .offset(offset)
        .limit(args.limit)
    ).all()

    items = (
        _render_documents(principal, list(rows))
        if documents
        else _render(db, principal, spec, list(rows), detail=False)
    )
    reached = offset + len(items)
    return ToolResult(
        {
            "category": kind,
            "items": items,
            "total": total,
            "next_cursor": (
                encode_cursor(principal.token_id, fingerprint, reached)
                if reached < total
                else None
            ),
        },
        patient_id=patient_id,
        entity_type=EntityType.ENTITY_FILE if documents else spec.entity_type,
        description=f"Agent listed {kind.replace('_', ' ')}",
        details={"category": kind, "returned": len(items)},
    )


def read_record(db: Session, principal: McpPrincipal, args: GetArgs) -> ToolResult:
    """One record by its opaque id, in full. args name a kind in KINDS (not a patient).

    Raises:
        NotFound: for every record the token may not see, and for ones that do not exist.
    """
    kind = args.kind
    documents = kind == DOCUMENT_KIND
    spec = None if documents else REGISTRY[kind]
    label = LABELS[kind]
    subject = f"{label} record"

    if not _readable(principal, scope_of(kind)):
        raise NotFound(subject, kind, "category_not_readable")
    record_id = decode_id(principal.token_id, kind, args.record_id)
    if record_id is None:
        raise NotFound(subject, kind, "invalid_id")

    if documents:
        scope = _document_scope(principal, None)
        if scope is None:
            raise NotFound(subject, kind, "documents_parents_not_readable")
        statement = select(DOCUMENT_MODEL).where(DOCUMENT_MODEL.id == record_id, scope)
    else:
        statement = record_statement(principal, spec, record_id)
    row = db.scalars(statement).first()
    if row is None:
        raise NotFound(subject, kind, "not_found_or_not_allowed")

    record = (
        _render_documents(principal, [row])[0]
        if documents
        else render_record(db, principal, spec, row)
    )
    return ToolResult(
        {"category": kind, "record": record},
        patient_id=None if documents or not spec.patient_scoped else row.patient_id,
        entity_id=row.id,
        entity_type=EntityType.ENTITY_FILE if documents else spec.entity_type,
        # A document's details and where it is attached; the file is never served
        description=(
            "Agent viewed document metadata"
            if documents
            else f"Agent viewed {label.lower()} record"
        ),
        details={"category": kind},
    )
