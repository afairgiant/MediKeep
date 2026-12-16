"""MCP personal API tokens: creation, lookup and revocation.

A token is "mkp_" plus 32 random bytes, shown once; only its SHA-256 is stored, which
is enough because the secret is high-entropy. A token reaches only patients its user
owns, and acts with its scopes intersected with the user's access matrix.
"""

import hashlib
import secrets
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.mcp.instance import is_instance_enabled
from app.mcp.principal import McpPrincipal
from app.mcp.revocation import utcnow
from app.mcp.scopes import (
    AccessLevel,
    ScopeError,
    dump_scopes,
    intersect,
    level_of,
    load_scopes,
    parse_scopes,
    widens,
)
from app.models.mcp import McpToken, McpTokenPatient, McpUserAccess
from app.models.patient import Patient
from app.models.user import User

SECRET_PREFIX = "mkp_"
# The secret's random part is 43 characters; anything far longer is not a token
_MAX_SECRET_LENGTH = 100
_DISPLAY_PREFIX_LENGTH = 6
MAX_ACTIVE_TOKENS = 20
# Deliberately short, so that a longer life is something the user chooses
DEFAULT_TOKEN_DAYS = 1
NAME_MAX_LENGTH = 100
# Writing last_used_* on every request would put a database write on each call
LAST_USED_WRITE_INTERVAL = timedelta(minutes=1)


class McpRefusal(Exception):
    """A request the MCP access rules do not allow; message is safe to show the user."""

    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class AuthResult:
    """The principal for a valid token, else None and why (for the security log only)."""

    principal: Optional[McpPrincipal]
    reason: Optional[str] = None
    user_id: Optional[int] = None


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def clean_name(value: Any, max_length: int = NAME_MAX_LENGTH) -> str:
    """value without control characters and surrounding space, cut to max_length."""
    text = "".join(
        ch for ch in str(value or "") if not unicodedata.category(ch).startswith("C")
    )
    return text.strip()[:max_length]


def effective_expiry(token: McpToken) -> datetime:
    """When token stops working: its own expiry, or sooner if the admin's lifetime
    limit has since been lowered below it. Until then, raising the limit again gives
    the later date back; once expired it stays so (see revocation.make_expiry_final).
    """
    limit = token.created_at + timedelta(days=settings.MCP_TOKEN_MAX_DAYS)
    return min(token.expires_at, limit)


def active_token_condition(now: datetime):
    """SQL condition for a token that is neither revoked nor past effective_expiry."""
    return (
        (McpToken.revoked_at.is_(None))
        & (McpToken.expires_at > now)
        & (McpToken.created_at > now - timedelta(days=settings.MCP_TOKEN_MAX_DAYS))
    )


def list_active(db: Session, user_id: int) -> list[McpToken]:
    """The user's unrevoked, unexpired tokens, newest first."""
    return (
        db.query(McpToken)
        .filter(McpToken.user_id == user_id, active_token_condition(utcnow()))
        .order_by(McpToken.created_at.desc(), McpToken.id.desc())
        .all()
    )


def count_active_by_user(db: Session, user_ids: Iterable[int]) -> dict[int, int]:
    ids = list(user_ids)
    if not ids:
        return {}
    rows = db.execute(
        select(McpToken.user_id, func.count(McpToken.id))
        .where(McpToken.user_id.in_(ids), active_token_condition(utcnow()))
        .group_by(McpToken.user_id)
    ).all()
    return dict(rows)


def _owned_patient_ids(
    db: Session, user_id: int, patient_ids: Iterable[int]
) -> set[int]:
    ids = list(patient_ids)
    if not ids:
        return set()
    return set(
        db.scalars(
            select(Patient.id).where(
                Patient.id.in_(ids), Patient.owner_user_id == user_id
            )
        ).all()
    )


def _require_can_create(db: Session, user: User) -> McpUserAccess:
    if not is_instance_enabled():
        raise McpRefusal(
            "mcp_instance_off", "MCP is turned off on this server.", status_code=409
        )
    access = db.query(McpUserAccess).filter(McpUserAccess.user_id == user.id).first()
    if access is None or not access.allowed or not access.enabled:
        raise McpRefusal(
            "mcp_off", "Turn on MCP access before creating a token.", status_code=409
        )
    if count_active_by_user(db, [user.id]).get(user.id, 0) >= MAX_ACTIVE_TOKENS:
        raise McpRefusal(
            "token_limit",
            f"You can have at most {MAX_ACTIVE_TOKENS} active tokens. "
            "Revoke one you no longer use.",
            status_code=409,
        )
    return access


def _granted_scopes(
    access: McpUserAccess, requested: Optional[dict[str, str]]
) -> dict[str, AccessLevel]:
    """The token's scopes: the whole matrix by default, else a narrower selection."""
    matrix = load_scopes(access.scopes)
    if requested is None:
        granted = dict(matrix)
    else:
        try:
            granted = parse_scopes(requested)
        except ScopeError as e:
            raise McpRefusal("invalid_scopes", str(e)) from e
        if widens(granted, matrix):
            raise McpRefusal(
                "scopes_exceed_access",
                "A token cannot have more access than your MCP access settings.",
            )
    if not granted:
        raise McpRefusal(
            "no_access",
            "Set your MCP access first: a token needs access to at least one "
            "kind of record.",
        )
    return granted


def _token_patients(
    db: Session, user: User, patient_ids: list[int], granted: dict[str, AccessLevel]
) -> list[int]:
    wanted = list(dict.fromkeys(patient_ids))
    if not wanted:
        raise McpRefusal("no_patients", "Choose at least one patient.")
    # One message for a missing patient and another user's, so ids reveal nothing
    if _owned_patient_ids(db, user.id, wanted) != set(wanted):
        raise McpRefusal(
            "patient_not_found",
            "One or more patients could not be found or do not exist.",
        )
    if len(wanted) > 1 and level_of(granted, "patient") < AccessLevel.READ:
        raise McpRefusal(
            "patient_read_required",
            "A token for more than one patient needs read access to patient details, "
            "so the agent can tell the patients apart.",
        )
    return sorted(wanted)


def create_token(
    db: Session,
    user: User,
    *,
    name: str,
    expires_in_days: Optional[int],
    patient_ids: list[int],
    scopes: Optional[dict[str, str]],
) -> tuple[McpToken, str]:
    """Create a token for user and return it with its secret, which is never stored.

    scopes default to the user's whole access matrix and may be narrower, never wider.
    The caller must already have re-authenticated the user.

    Raises:
        McpRefusal: the instance or the user's MCP is off, or the request breaks a rule.
    """
    access = _require_can_create(db, user)
    if expires_in_days is None:
        expires_in_days = DEFAULT_TOKEN_DAYS
    clean = clean_name(name)
    if not clean:
        raise McpRefusal("invalid_token_name", "Enter a name for the token.")
    if not 1 <= expires_in_days <= settings.MCP_TOKEN_MAX_DAYS:
        raise McpRefusal(
            "invalid_expiry",
            f"A token must expire within 1 to {settings.MCP_TOKEN_MAX_DAYS} days.",
        )
    granted = _granted_scopes(access, scopes)
    patients = _token_patients(db, user, patient_ids, granted)

    # One clock for both, so the lifetime limit measures from the same instant
    now = utcnow()
    secret = SECRET_PREFIX + secrets.token_urlsafe(32)
    random_part = secret[len(SECRET_PREFIX) :]
    token = McpToken(
        user_id=user.id,
        name=clean,
        token_hash=hash_secret(secret),
        token_prefix=random_part[:_DISPLAY_PREFIX_LENGTH],
        scopes=dump_scopes(granted),
        created_at=now,
        expires_at=now + timedelta(days=expires_in_days),
        patients=[McpTokenPatient(patient_id=pid) for pid in patients],
    )
    db.add(token)
    # A new token answers "your tokens were revoked"
    access.notice = None
    access.notice_at = None
    db.commit()
    db.refresh(token)
    return token, secret


def revoke_token(
    db: Session, user_id: int, token_id: int, reason: str, *, commit: bool = True
) -> bool:
    """Revoke one of user_id's active tokens; False if there is no such token.

    With commit false the caller commits, with its own changes.
    """
    revoked = db.execute(
        update(McpToken)
        .where(
            McpToken.id == token_id,
            McpToken.user_id == user_id,
            McpToken.revoked_at.is_(None),
        )
        .values(revoked_at=utcnow(), revoked_reason=reason)
        .execution_options(synchronize_session=False)
    ).rowcount
    if commit:
        db.commit()
    return revoked == 1


def authenticate(db: Session, secret: str, client_ip: Optional[str]) -> AuthResult:
    """Check every gate for a presented secret and build the request's principal.

    The reason for a refusal is for the security log only; the caller answers every
    refusal with the same 401.
    """
    if not secret.startswith(SECRET_PREFIX) or len(secret) > _MAX_SECRET_LENGTH:
        return AuthResult(None, "malformed_token")
    token = (
        db.query(McpToken).filter(McpToken.token_hash == hash_secret(secret)).first()
    )
    if token is None:
        return AuthResult(None, "unknown_token")

    refusal = _token_refusal(db, token)
    if refusal is not None:
        return AuthResult(None, refusal, token.user_id)

    access = (
        db.query(McpUserAccess).filter(McpUserAccess.user_id == token.user_id).first()
    )
    patient_ids = tuple(
        sorted(
            _owned_patient_ids(
                db, token.user_id, (p.patient_id for p in token.patients)
            )
        )
    )
    if not patient_ids:
        return AuthResult(None, "no_patients", token.user_id)

    _record_use(db, token, client_ip)
    return AuthResult(
        McpPrincipal(
            user_id=token.user_id,
            token_id=token.id,
            token_name=token.name,
            token_prefix=token.token_prefix,
            expires_at=effective_expiry(token),
            scopes=intersect(load_scopes(token.scopes), load_scopes(access.scopes)),
            patient_ids=patient_ids,
        ),
        user_id=token.user_id,
    )


def _token_refusal(db: Session, token: McpToken) -> Optional[str]:
    """Why the token may not be used now, or None if every gate passes."""
    user = db.get(User, token.user_id)
    access = (
        db.query(McpUserAccess).filter(McpUserAccess.user_id == token.user_id).first()
    )
    gates = (
        (token.revoked_at is not None, "revoked_token"),
        (effective_expiry(token) <= utcnow(), "expired_token"),
        (user is None or not user.is_active, "user_inactive"),
        (user is not None and user.must_change_password, "password_change_required"),
        (access is None or not access.allowed, "user_not_allowed"),
        (access is not None and not access.enabled, "user_mcp_off"),
    )
    return next((reason for failed, reason in gates if failed), None)


def _record_use(db: Session, token: McpToken, client_ip: Optional[str]) -> None:
    now = utcnow()
    if (
        token.last_used_at is not None
        and now - token.last_used_at < LAST_USED_WRITE_INTERVAL
        and token.last_used_ip == client_ip
    ):
        return
    token.last_used_at = now
    token.last_used_ip = client_ip[:45] if client_ip else None
    db.commit()


def record_client_name(db: Session, token_id: int, client_name: Any) -> None:
    """Remember the client name an agent reported (self-reported: shown, never trusted)."""
    clean = clean_name(client_name)
    if not clean:
        return
    db.execute(
        update(McpToken)
        .where(
            McpToken.id == token_id, McpToken.last_client_name.is_distinct_from(clean)
        )
        .values(last_client_name=clean)
        .execution_options(synchronize_session=False)
    )
    db.commit()
