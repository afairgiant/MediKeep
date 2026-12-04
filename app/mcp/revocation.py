"""Ending MCP tokens: revocation, and expiry that has to stay.

Kept free of other application imports so the user CRUD module can revoke tokens
when an account is deactivated without an import cycle.
"""

from datetime import datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.base import get_utc_now
from app.models.mcp import McpToken, McpTokenPatient


class RevokeReason:
    """Why a token was revoked, stored on it for the audit trail."""

    USER = "user_revoked"
    SESSIONS_REVOKED = "sessions_revoked"
    PASSWORD_CHANGED = "password_changed"
    ADMIN = "admin_revoked"
    USER_DEACTIVATED = "user_deactivated"
    ADMIN_PASSWORD_RESET = "admin_password_reset"
    TWO_FACTOR_RESET = "two_factor_reset"
    FEATURE_DISABLED = "feature_disabled"
    RESTORE = "restore"
    PATIENT_DELETED = "patient_deleted"
    PATIENT_TRANSFERRED = "patient_transferred"


def utcnow() -> datetime:
    """Now in UTC, naive like the values the timestamp columns return."""
    return get_utc_now().replace(tzinfo=None)


def revoke_all_for_users(
    db: Session, user_ids: Optional[Iterable[int]], reason: str
) -> int:
    """Revoke every unrevoked token of user_ids (None: of everyone). Does not commit.

    Returns the number of tokens revoked. A token already revoked keeps its reason.
    """
    statement = update(McpToken).where(McpToken.revoked_at.is_(None))
    if user_ids is not None:
        ids = list(user_ids)
        if not ids:
            return 0
        statement = statement.where(McpToken.user_id.in_(ids))
    return db.execute(
        statement.values(revoked_at=utcnow(), revoked_reason=reason).execution_options(
            synchronize_session=False
        )
    ).rowcount


def revoke_all_for_user(db: Session, user_id: int, reason: str) -> int:
    """Revoke every unrevoked token of user_id. Does not commit."""
    return revoke_all_for_users(db, [user_id], reason)


def revoke_tokens_left_without(db: Session, patient_id: int, reason: str) -> int:
    """Revoke the tokens whose only patient is patient_id. Does not commit.

    Call before the patient leaves its tokens: a token left with no patient could
    never be used again.
    """
    others = (
        select(McpTokenPatient.token_id)
        .where(McpTokenPatient.patient_id != patient_id)
        .scalar_subquery()
    )
    only_this = select(McpTokenPatient.token_id).where(
        McpTokenPatient.patient_id == patient_id,
        McpTokenPatient.token_id.not_in(others),
    )
    return db.execute(
        update(McpToken)
        .where(
            McpToken.id.in_(only_this.scalar_subquery()), McpToken.revoked_at.is_(None)
        )
        .values(revoked_at=utcnow(), revoked_reason=reason)
        .execution_options(synchronize_session=False)
    ).rowcount


def take_patient_off_tokens(db: Session, patient_id: int, reason: str) -> int:
    """Remove patient_id from every token, revoking those left with none. Does not commit.

    For a patient that changes owner: tokens reach only their owner's patients, so
    left in place it would come back to the token if the patient ever returned.
    Returns the number of tokens revoked.
    """
    revoked = revoke_tokens_left_without(db, patient_id, reason)
    db.execute(
        delete(McpTokenPatient)
        .where(McpTokenPatient.patient_id == patient_id)
        .execution_options(synchronize_session=False)
    )
    return revoked


def make_expiry_final(db: Session, old_days: int, new_days: int) -> None:
    """Write into tokens the end that the lifetime limit has given them. Does not commit.

    Call it when the limit changes from old_days to new_days: a token that either
    limit has ended is expired for good, and no later change brings it back.
    """
    now = utcnow()
    ended = db.query(McpToken).filter(
        McpToken.revoked_at.is_(None),
        McpToken.expires_at > now,
        McpToken.created_at <= now - timedelta(days=min(old_days, new_days)),
    )
    for token in ended:
        # When it stopped working: earlier under the old limit, otherwise now
        token.expires_at = min(token.created_at + timedelta(days=old_days), now)
