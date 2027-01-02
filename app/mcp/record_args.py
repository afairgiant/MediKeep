"""Checking the arguments of list_records and get_record.

Everything an agent sends is untrusted: types, lengths, field names and values are
all checked here, before any query. Errors name the argument and the rule and never
repeat what the agent sent.
"""

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any, Mapping, Optional

from app.mcp.registry import (
    DOCUMENT_FIELDS,
    DOCUMENT_KIND,
    DOCUMENT_MODEL,
    GET_KINDS,
    KINDS,
    REGISTRY,
    column_kind,
)
from app.mcp.result import ToolError
from app.schemas.base_tags import normalize_and_validate_tag

DEFAULT_LIMIT = 20
MAX_LIMIT = 50
MAX_FILTERS = 5
MAX_TEXT = 200
MAX_ID_LENGTH = 80
MAX_CURSOR_LENGTH = 128
# The largest integer every supported database stores
MAX_INTEGER = 2**63 - 1

LIST_ARGUMENTS = frozenset(
    {"category", "patient_id", "limit", "cursor", "filters", "sort"}
)
GET_ARGUMENTS = frozenset({"category", "id"})

OPERATORS = ("eq", "contains", "gte", "lte")
# Which operators each kind of column takes
_OPERATORS_BY_KIND = {
    "str": ("eq", "contains"),
    "number": ("eq", "gte", "lte"),
    "date": ("eq", "gte", "lte"),
    "datetime": ("eq", "gte", "lte"),
    "bool": ("eq",),
    # A wall-clock time of day, as a visit's start time
    "time": ("eq", "gte", "lte"),
    # A record has a tag; the one operator that reads as that
    "tags": ("contains",),
}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^\d{2}:\d{2}(:\d{2})?$")


@dataclass(frozen=True)
class Filter:
    """A checked filter: the value is already a date, number, bool or text to match."""

    field: str
    op: str
    value: Any
    # A date given for a datetime column covers the whole day
    whole_day: bool = False


@dataclass(frozen=True)
class ListArgs:
    kind: str
    patient_id: Optional[str]
    limit: int
    cursor: Optional[str]
    filters: tuple[Filter, ...]
    # Columns to order by, each standing in when the ones before it are empty
    order: tuple[str, ...]
    descending: bool


@dataclass(frozen=True)
class GetArgs:
    kind: str
    record_id: str


def filter_fields(kind: str) -> dict[str, str]:
    """The fields a kind can be filtered on, with how each compares; long text is left out."""
    if kind == DOCUMENT_KIND:
        names = (*DOCUMENT_FIELDS, "uploaded_at")
        model = DOCUMENT_MODEL
    else:
        names = REGISTRY[kind].fields
        model = REGISTRY[kind].model
    fields = {name: column_kind(model, name) for name in names}
    return {name: how for name, how in fields.items() if how is not None}


def default_sort(kind: str) -> tuple[str, bool]:
    """The field a kind is ordered by when the agent does not say, and whether descending."""
    if kind == DOCUMENT_KIND:
        return "uploaded_at", True
    spec = REGISTRY[kind]
    return spec.default_sort, spec.descending


def sort_fields(kind: str) -> tuple[str, ...]:
    """The fields a kind can be sorted by: numbers, dates, flags and the record's name."""
    names = [
        name
        for name, how in filter_fields(kind).items()
        if how in ("number", "date", "datetime", "bool")
    ]
    if kind == DOCUMENT_KIND:
        names.append("file_name")
    else:
        names.extend(REGISTRY[kind].name_fields)
    names.append(default_sort(kind)[0])
    return tuple(dict.fromkeys(names))


def check_text(value: Any, name: str, limit: int) -> str:
    if not isinstance(value, str):
        raise ToolError(f"{name} must be text.")
    if len(value) > limit:
        raise ToolError(f"{name} must be at most {limit} characters.")
    # PostgreSQL cannot compare text holding one
    if "\x00" in value:
        raise ToolError(f"{name} must not contain a null character.")
    return value


def reject_unknown(arguments: Mapping[str, Any], allowed: frozenset) -> None:
    if any(name not in allowed for name in arguments):
        raise ToolError(f"Unknown argument. Allowed: {', '.join(sorted(allowed))}.")


def _kind(arguments: Mapping[str, Any], kinds: tuple[str, ...] = KINDS) -> str:
    if "category" not in arguments:
        raise ToolError("category is required.")
    value = check_text(arguments["category"], "category", MAX_ID_LENGTH)
    if value not in kinds:
        raise ToolError(f"category must be one of: {', '.join(kinds)}.")
    return value


def _typed_value(raw: Any, how: str) -> tuple[Any, bool]:
    """A filter value of the right type for the column, and whether it is a whole day."""
    if how == "str":
        return check_text(raw, "A filter value", MAX_TEXT), False
    if how == "bool":
        if not isinstance(raw, bool):
            raise ToolError(
                "A filter value for a true/false field must be true or false."
            )
        return raw, False
    if how == "number":
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ToolError("A filter value for a number field must be a number.")
        # Integers beyond the database's own range would fail on binding, and
        # float() of a huge one overflows
        if isinstance(raw, int):
            if abs(raw) > MAX_INTEGER:
                raise ToolError("A filter value is out of range.")
        elif not math.isfinite(raw):
            raise ToolError("A filter value must be a finite number.")
        return raw, False
    if how == "tags":
        # Tags are stored normalized, so the value is too; one that could not be a
        # tag matches nothing, and is said so rather than quietly finding no records
        text = check_text(raw, "A filter value", MAX_TEXT)
        try:
            return normalize_and_validate_tag(text), False
        except ValueError as e:
            raise ToolError(
                "A filter value for tags must be one tag: letters, numbers and "
                ". - : only, up to 50 characters."
            ) from e
    text = check_text(raw, "A filter value", 40)
    if how == "time":
        try:
            if not _TIME.match(text):
                raise ValueError
            return time.fromisoformat(text), False
        except ValueError as e:
            raise ToolError(
                "A filter value for a time field must be a time such as 14:30, "
                "without a time zone."
            ) from e
    try:
        if _DATE.match(text):
            day = date.fromisoformat(text)
            return (day, True) if how == "datetime" else (day, False)
        if how == "date":
            raise ValueError
        moment = datetime.fromisoformat(text)
        if moment.tzinfo is not None:
            moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    except ValueError as e:
        shape = "YYYY-MM-DD" if how == "date" else "YYYY-MM-DD or an ISO date and time"
        raise ToolError(f"A filter value for a date field must be {shape}.") from e
    except OverflowError as e:
        # The offset moves it before the first or after the last year there is
        raise ToolError("A filter value is out of range.") from e
    return moment, False


def _filters(kind: str, raw: Any) -> tuple[Filter, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list) or len(raw) > MAX_FILTERS:
        raise ToolError(f"filters must be a list of at most {MAX_FILTERS} filters.")
    allowed = filter_fields(kind)
    checked = []
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"field", "op", "value"}:
            raise ToolError("Each filter must have exactly field, op and value.")
        field = check_text(item["field"], "A filter field", MAX_ID_LENGTH)
        if field not in allowed:
            raise ToolError(
                f"Cannot filter {kind} by that field. Fields: {', '.join(allowed)}."
            )
        op = check_text(item["op"], "A filter op", MAX_ID_LENGTH)
        if op not in _OPERATORS_BY_KIND[allowed[field]]:
            raise ToolError(
                f"That operator does not apply to {field}. "
                f"Use one of: {', '.join(_OPERATORS_BY_KIND[allowed[field]])}."
            )
        value, whole_day = _typed_value(item["value"], allowed[field])
        checked.append(Filter(field, op, value, whole_day))
    return tuple(checked)


def _sort(kind: str, raw: Any) -> tuple[tuple[str, ...], bool]:
    if raw is None:
        field, descending = default_sort(kind)
        fallbacks = () if kind == DOCUMENT_KIND else REGISTRY[kind].sort_fallbacks
        return (field, *fallbacks), descending
    text = check_text(raw, "sort", MAX_ID_LENGTH)
    descending = text.startswith("-")
    field = text[1:] if descending else text
    if field not in sort_fields(kind):
        raise ToolError(
            f"Cannot sort {kind} by that field. Fields: {', '.join(sort_fields(kind))}. "
            "Prefix a field with - for descending order."
        )
    return (field,), descending


def _limit(raw: Any) -> int:
    if raw is None:
        return DEFAULT_LIMIT
    if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= MAX_LIMIT:
        raise ToolError(f"limit must be a whole number from 1 to {MAX_LIMIT}.")
    return raw


def parse_list_args(arguments: Mapping[str, Any]) -> ListArgs:
    """Check list_records arguments.

    Raises:
        ToolError: an argument has the wrong type, size or value.
    """
    reject_unknown(arguments, LIST_ARGUMENTS)
    kind = _kind(arguments)
    patient_id = arguments.get("patient_id")
    if patient_id is not None:
        patient_id = check_text(patient_id, "patient_id", MAX_ID_LENGTH)
    cursor = arguments.get("cursor")
    if cursor is not None:
        cursor = check_text(cursor, "cursor", MAX_CURSOR_LENGTH)
    order, descending = _sort(kind, arguments.get("sort"))
    return ListArgs(
        kind=kind,
        patient_id=patient_id,
        limit=_limit(arguments.get("limit")),
        cursor=cursor,
        filters=_filters(kind, arguments.get("filters")),
        order=order,
        descending=descending,
    )


def parse_get_args(arguments: Mapping[str, Any]) -> GetArgs:
    """Check get_record arguments.

    Raises:
        ToolError: an argument is missing, or has the wrong type or size.
    """
    reject_unknown(arguments, GET_ARGUMENTS)
    kind = _kind(arguments, GET_KINDS)
    if "id" not in arguments:
        raise ToolError("id is required.")
    return GetArgs(
        kind=kind, record_id=check_text(arguments["id"], "id", MAX_ID_LENGTH)
    )
