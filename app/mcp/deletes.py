"""Deleting records for agents.

A delete tool does what the web app's delete does for the same kind, inside one
transaction with its activity entry (app.mcp.db.mcp_write_session). What a delete
takes with it follows from the database, as in the web app: a record's links go, and a
few direct references to it (a procedure's condition, an allergy's medication) are
cleared while the records that held them stay. That is the same kind of change as
removing a link, so a delete needs no access to anything else.

What a call is checked for, in order:
- its shape: unknown names are refused, and id and updated_at are both required;
- the record: it must be in one of the token's patients, or the answer is the one
  every missing, foreign and forbidden record gets;
- that it is unchanged since the agent read it, so what is deleted is what was seen.
  This comes after the record is found, so the answer can never say that a record the
  token cannot see exists.

A record's local attachments move to the trash, as the web app does, and only after
the delete has committed, so a failed delete leaves them in place; Paperless and Papra
documents stay in those services. The admin can recover the files from the trash.

Deletes cannot be undone, so each token has its own, stricter limit (60 an hour), on
top of the limit on every change. A delete counts against both.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, ContextManager, Iterator, Mapping, Optional

import mcp_types
from sqlalchemy.orm import Session

from app.api.activity_logging import get_entity_description
from app.core.database.advisory_lock import UPLOADS_RESTORE_LOCK_KEY, try_advisory_lock
from app.core.database.row_locks import lock_for_delete
from app.core.utils.rate_limit import SlidingWindowRateLimiter
from app.mcp.db import mcp_engine, mcp_write_session
from app.mcp.ids import decode_id
from app.mcp.link_pairs import LINKS
from app.mcp.principal import McpPrincipal
from app.mcp.record_args import MAX_ID_LENGTH, check_text, reject_unknown
from app.mcp.registry import REGISTRY
from app.mcp.result import ToolError, ToolResult
from app.mcp.scopes import DELETABLE_CATEGORIES, WRITABLE_CATEGORIES
from app.mcp.writables import WRITABLES, Writable
from app.mcp.writes import (
    _activity,
    _lock_owner,
    _record_query,
    _row_as_read,
    _updated_at,
)
from app.models.activity_log import ActionType
from app.services.attachment_cleanup import (
    PendingAttachments,
    cleanup_attachments,
    find_record_attachments,
)
from app.services.imaging_import_service import IMAGING_WRITE_LOCK

# Deletes of one token, counted before checking like every change
DELETES_PER_HOUR = 60
delete_limiter = SlidingWindowRateLimiter(
    max_requests=DELETES_PER_HOUR, window_seconds=3600
)

DELETE_ARGUMENTS = frozenset({"id", "updated_at"})

DELETE_ANNOTATIONS = mcp_types.ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=False,
)

# The kinds with a delete tool: those whose category is in DELETABLE_CATEGORIES
DELETABLES: dict[str, Writable] = {
    kind: spec for kind, spec in WRITABLES.items() if spec.scope in DELETABLE_CATEGORIES
}


@contextmanager
def _imaging_guard() -> Iterator[None]:
    """What the web app's delete of a study holds from before it looks the study up
    until its files are in the trash: no import may be adding to the study's folder
    and no restore may be replacing the uploads while the folder is moved."""
    if not IMAGING_WRITE_LOCK.acquire(blocking=False):
        raise ToolError("An imaging import is running. Try again when it finishes.")
    try:
        with try_advisory_lock(
            mcp_engine(),
            UPLOADS_RESTORE_LOCK_KEY,
            shared=True,
            release_failed_event="imaging_uploads_lock_release_failed",
        ) as acquired:
            if not acquired:
                raise ToolError(
                    "A backup restore is running. Try again when it finishes."
                )
            yield
    finally:
        IMAGING_WRITE_LOCK.release()


# Kinds whose delete must hold something while it runs, as the web app's does
GUARDS: dict[str, Callable[[], ContextManager[None]]] = {
    "imaging_studies": _imaging_guard,
}
NEEDS_GUARD = frozenset({"imaging_studies"})


def delete_guard(spec: Writable) -> Optional[Callable[[], ContextManager[None]]]:
    return GUARDS.get(spec.kind)


@dataclass(frozen=True)
class _Deleted:
    """What the activity entry reads from a record once it is gone."""

    id: int
    patient_id: Optional[int]


def _trash_attachments(
    pending: PendingAttachments, reason: str
) -> Optional[Callable[[], None]]:
    """The step that moves the files to the trash after the delete has committed, or
    None when the record had no attachments."""
    if not (pending.entity_file_ids or pending.local_paths or pending.imaging_studies):
        return None

    def run() -> None:
        with mcp_write_session() as db:
            cleanup_attachments(db, pending, reason)

    return run


def _lock(db: Session, principal: McpPrincipal, spec: Writable, opaque: str) -> None:
    """Take the delete's locks before the record is read, in the order the web app's
    delete takes them (app.core.database.row_locks). Nothing is locked for a record
    the token cannot use; the caller refuses it.
    """
    record_id = decode_id(principal.token_id, spec.id_kind, opaque)
    if record_id is None:
        return
    # Ids only: a record loaded here would not be refreshed by the locking read
    query = _record_query(principal, spec, record_id)
    if db.scalar(query.with_only_columns(spec.model.id)) is None:
        return
    _lock_owner(db, principal, spec, record_id)
    lock_for_delete(db, spec.model, record_id)


def delete_record(
    spec: Writable, db: Session, principal: McpPrincipal, arguments: Mapping[str, Any]
) -> ToolResult:
    """delete_<kind>: delete a record the agent has read.

    Raises:
        ToolError: a bad argument, or the record changed since it was read.
        NotFound: the record cannot be used.
    """
    reject_unknown(arguments, DELETE_ARGUMENTS)
    for name in ("id", "updated_at"):
        if name not in arguments:
            raise ToolError(f"{name} is required.")
    opaque = check_text(arguments["id"], "id", MAX_ID_LENGTH)
    seen = _updated_at(arguments["updated_at"], spec.reading)

    _lock(db, principal, spec, opaque)
    row = _row_as_read(db, principal, spec, opaque, seen, "deleted")
    if spec.check_existing is not None:
        spec.check_existing(principal, row, "deleted")
    # Everything the entry and the cleanup need is taken while the record can still be
    # read: once it is deleted, reading it can fail
    activity = _activity(db, spec, row, ActionType.DELETED)
    description = activity.get("description") or get_entity_description(
        row, activity["entity_type"], ActionType.DELETED
    )
    logged = activity["entity"]
    if logged is row:
        logged = _Deleted(row.id, activity["patient_id"])
    pending = find_record_attachments(db, spec.model, [row.id])
    record_id = row.id

    spec.crud.delete(db, id=record_id)
    db.flush()
    return ToolResult(
        {"deleted": {"category": spec.kind, "id": opaque}},
        **{**activity, "entity": logged, "description": description},
        after_commit=_trash_attachments(
            pending, f"{spec.entity_type} {record_id} deletion"
        ),
    )


def _has_links(spec: Writable) -> bool:
    """Whether the kind can be linked to other records, so that a delete removes links."""
    return any(spec.kind in link.kinds for link in LINKS)


def _named_by(spec: Writable) -> list[str]:
    """The kinds whose records can name this kind's records as their own (a procedure's
    condition, an allergy's medication): they stay, without that reference."""
    return [
        kind
        for kind, other in REGISTRY.items()
        if any(ref.target == spec.kind for ref in other.refs)
    ]


def _inner_rows(spec: Writable) -> list[str]:
    """What the kind keeps inside itself, which goes with it: a symptom's episodes."""
    if spec.kind not in REGISTRY:
        return []
    return [
        f"{WRITABLES[child.kind].label.lower()}s"
        for child in REGISTRY[spec.kind].children
    ]


# What else a delete does that the model's relationships here do not say
OTHER_EFFECTS = {
    "blood_donations": "The vitals reading of its blood pressure and temperature "
    "is deleted with it.",
    "family_history": "Sharing it with other users ends with it.",
}


def _description(spec: Writable) -> str:
    label = spec.label.lower()
    article = "an" if label[0] in "aeiou" else "a"
    links = (
        " The record's links to other records go with it." if _has_links(spec) else ""
    )
    inner = _inner_rows(spec)
    if inner:
        links += f" Its {', '.join(inner)} go with it."
    if spec.kind in OTHER_EFFECTS:
        links += f" {OTHER_EFFECTS[spec.kind]}"
    named_by = _named_by(spec)
    if named_by:
        links += (
            f" {', '.join(named_by).capitalize()} that name it are kept, "
            "without that reference."
        )
    return (
        f"Delete {article} {label} record for good. This cannot be undone.{links} "
        f"Read the record first with {spec.reading}, and send its updated_at exactly "
        "as read: if it changed since, nothing is deleted. Each token may delete "
        f"{DELETES_PER_HOUR} records an hour."
    )


def delete_definition(spec: Writable) -> mcp_types.Tool:
    return mcp_types.Tool(
        name=f"delete_{spec.kind}",
        title=f"Delete {spec.label.lower()}",
        description=_description(spec),
        input_schema={
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "maxLength": MAX_ID_LENGTH,
                    "description": "The record's id from list_records or get_record.",
                },
                "updated_at": {
                    "type": ["string", "null"],
                    "maxLength": 40,
                    "description": (
                        "The record's updated_at, exactly as last read: every "
                        "digit, and its time zone (Z)."
                    ),
                },
            },
            "required": ["id", "updated_at"],
            "additionalProperties": False,
        },
        annotations=DELETE_ANNOTATIONS,
    )


def _check() -> None:
    """Fail at import if the kinds with delete tools are not what the deletable
    categories say, or one is not a record this module can delete."""
    if not DELETABLE_CATEGORIES <= WRITABLE_CATEGORIES:
        raise RuntimeError("deletes: a category that cannot be written can be deleted")
    for spec in DELETABLES.values():
        if spec.standalone is not None:
            raise RuntimeError(f"deletes: {spec.kind} cannot be deleted")
    if {spec.scope for spec in DELETABLES.values()} != DELETABLE_CATEGORIES:
        raise RuntimeError("deletes: a deletable category has no kind to delete")
    for kind in NEEDS_GUARD & DELETABLES.keys():
        if kind not in GUARDS:
            raise RuntimeError(f"deletes: {kind} cannot be deleted without its guard")


_check()
