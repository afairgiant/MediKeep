"""Each user's MCP access: the administrator's allow, the user's switch and access matrix.

A user without an McpUserAccess row has the defaults: not allowed, switched off and
an all-None matrix. The row is created on first change.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Mapping, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.mcp.instance import is_instance_enabled
from app.mcp.scopes import AccessLevel, dump_scopes, load_scopes, widens
from app.models.mcp import McpToken, McpUserAccess
from app.models.user import User
from app.mcp.revocation import (
    RevokeReason,
    revoke_all_for_user,
    revoke_all_for_users,
    utcnow,
)
from app.services.mcp_token_service import (
    McpRefusal,
    count_active_by_user,
    revoke_token,
)


class Notice:
    """Why MCP access was last taken away without the user doing it."""

    ADMIN_DISALLOWED = "admin_disallowed"
    ADMIN_REVOKED = "admin_revoked"
    FEATURE_DISABLED = "feature_disabled"
    RESTORE = "restore"


@dataclass(frozen=True)
class AccessState:
    """A user's MCP access, with the defaults when they have no row."""

    allowed: bool = False
    enabled: bool = False
    scopes: Mapping[str, AccessLevel] = field(default_factory=dict)
    allowed_changed_by: Optional[int] = None
    allowed_changed_at: Optional[datetime] = None
    notice: Optional[str] = None
    notice_at: Optional[datetime] = None


@dataclass(frozen=True)
class BulkResult:
    users: int
    tokens_revoked: int
    # Users whose access changed, with the active tokens each lost, for the audit
    # trail and for notifying them after the commit
    changed: Mapping[int, int] = field(default_factory=dict)

    @property
    def affected_user_ids(self) -> tuple[int, ...]:
        return tuple(sorted(self.changed))


def get_state(db: Session, user_id: int) -> AccessState:
    row = db.query(McpUserAccess).filter(McpUserAccess.user_id == user_id).first()
    if row is None:
        return AccessState()
    return AccessState(
        allowed=row.allowed,
        enabled=row.enabled,
        scopes=load_scopes(row.scopes),
        allowed_changed_by=row.allowed_changed_by,
        allowed_changed_at=row.allowed_changed_at,
        notice=row.notice,
        notice_at=row.notice_at,
    )


def _get_or_create(db: Session, user_id: int) -> McpUserAccess:
    """The user's row, created with the defaults if missing; safe when two requests race."""
    row = db.query(McpUserAccess).filter(McpUserAccess.user_id == user_id).first()
    if row is not None:
        return row
    try:
        with db.begin_nested():
            row = McpUserAccess(user_id=user_id, scopes={})
            db.add(row)
    except IntegrityError:
        row = db.query(McpUserAccess).filter(McpUserAccess.user_id == user_id).one()
    return row


def set_enabled(db: Session, user: User, enabled: bool) -> AccessState:
    """Turn the user's own MCP switch on or off; off blocks every token at once.

    Raises:
        McpRefusal: turning on while the instance is off or the user is not allowed.
    """
    if enabled:
        if not is_instance_enabled():
            raise McpRefusal(
                "mcp_instance_off", "MCP is turned off on this server.", status_code=409
            )
        if not get_state(db, user.id).allowed:
            raise McpRefusal(
                "mcp_not_allowed",
                "An administrator has not allowed MCP for your account.",
                status_code=403,
            )
    row = _get_or_create(db, user.id)
    row.enabled = enabled
    if enabled:
        # The user has seen why access was taken away and turned it back on
        row.notice = None
        row.notice_at = None
    db.commit()
    return get_state(db, user.id)


def set_matrix(
    db: Session, user: User, scopes: Mapping[str, AccessLevel]
) -> AccessState:
    """Replace the user's access matrix. Narrowing applies to every token at once.

    The caller decides whether the change widens access and so needs re-authentication.

    Raises:
        McpRefusal: widening while the instance is off.
    """
    if widens(scopes, get_state(db, user.id).scopes):
        if not is_instance_enabled():
            raise McpRefusal(
                "mcp_instance_off",
                "MCP is turned off on this server, so access can only be narrowed.",
                status_code=409,
            )
    row = _get_or_create(db, user.id)
    row.scopes = dump_scopes(scopes)
    db.commit()
    return get_state(db, user.id)


def _existing_user_ids(db: Session, user_ids: Optional[Sequence[int]]) -> list[int]:
    """user_ids, or every user's id when None.

    Raises LookupError if any of user_ids does not exist.
    """
    query = select(User.id)
    if user_ids is not None:
        query = query.where(User.id.in_(list(user_ids)))
    ids = list(db.scalars(query.order_by(User.id)).all())
    if user_ids is not None and len(ids) != len(set(user_ids)):
        raise LookupError("user not found")
    return ids


def set_allowed(
    db: Session, user_ids: Optional[Sequence[int]], allowed: bool, admin: User
) -> BulkResult:
    """Allow or disallow users (None: every user that exists now), all or nothing.

    Disallowing also revokes the users' tokens and turns their switch off; their
    matrix is kept. Raises LookupError, changing nothing, if a user id does not exist.
    """
    ids = _existing_user_ids(db, user_ids)
    now = utcnow()
    active = count_active_by_user(db, ids)
    tokens_revoked = 0
    changed: dict[int, int] = {}
    try:
        for user_id in ids:
            row = _get_or_create(db, user_id)
            if row.allowed == allowed:
                continue
            row.allowed = allowed
            row.allowed_changed_by = admin.id
            row.allowed_changed_at = now
            changed[user_id] = 0
            if not allowed:
                tokens_revoked += revoke_all_for_user(db, user_id, RevokeReason.ADMIN)
                changed[user_id] = active.get(user_id, 0)
                row.enabled = False
                row.notice = Notice.ADMIN_DISALLOWED
                row.notice_at = now
        db.commit()
    except Exception:
        db.rollback()
        raise
    return BulkResult(len(ids), tokens_revoked, changed)


def revoke_tokens(db: Session, user_ids: Optional[Sequence[int]]) -> BulkResult:
    """Revoke the tokens of users (None: every user), leaving their allow state alone.

    Raises LookupError, changing nothing, if a user id does not exist.
    """
    ids = _existing_user_ids(db, user_ids)
    now = utcnow()
    active = count_active_by_user(db, ids)
    try:
        revoked = revoke_all_for_users(db, ids, RevokeReason.ADMIN)
        for user_id in active:
            row = _get_or_create(db, user_id)
            row.notice = Notice.ADMIN_REVOKED
            row.notice_at = now
        db.commit()
    except Exception:
        db.rollback()
        raise
    return BulkResult(len(ids), revoked, active)


def revoke_one_token(db: Session, token: McpToken) -> bool:
    """Revoke one token for an administrator, with the notice its owner sees.

    False, changing nothing, if the token is already revoked.
    """
    try:
        if not revoke_token(
            db, token.user_id, token.id, RevokeReason.ADMIN, commit=False
        ):
            db.rollback()
            return False
        row = _get_or_create(db, token.user_id)
        row.notice = Notice.ADMIN_REVOKED
        row.notice_at = utcnow()
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def reset_all(db: Session, reason: str, notice: str) -> BulkResult:
    """Revoke every token and put every user's MCP access back to the defaults.

    Used when the feature flag is off at startup and after a backup restore. Returns
    the users who had MCP on or held an active token, for notifying them.
    """
    now = utcnow()
    try:
        all_ids = list(db.scalars(select(McpToken.user_id).distinct()).all())
        holders = count_active_by_user(db, all_ids)
        switched_on = set(
            db.scalars(select(McpUserAccess.user_id).where(McpUserAccess.enabled)).all()
        )
        revoked = revoke_all_for_users(db, None, reason)
        changed = {
            user_id: holders.get(user_id, 0) for user_id in holders.keys() | switched_on
        }
        # Few rows (one per user who ever touched MCP), and JSON cannot be compared in SQL
        for row in db.query(McpUserAccess).all():
            if row.allowed or row.enabled or row.scopes:
                row.allowed = False
                row.enabled = False
                row.scopes = {}
            if row.user_id in changed:
                row.notice = notice
                row.notice_at = now
        db.commit()
    except Exception:
        db.rollback()
        raise
    return BulkResult(0, revoked, changed)
