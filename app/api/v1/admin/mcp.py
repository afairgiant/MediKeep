"""Admin API for MCP: the instance-wide settings, and each user's MCP access and tokens.

Registered on api_router, not inside app.api.v1.admin.router: that router runs
get_current_admin_user before anything else, and the feature-flag check must come
first so callers cannot tell the route exists while the flag is off.
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import NotFoundException, get_current_admin_user, get_db
from app.core.config import MAX_MCP_TOKEN_DAYS, settings
from app.core.events import publish_from_thread
from app.core.logging.config import get_logger
from app.core.logging.helpers import log_endpoint_error, log_security_event
from app.events.security_events import (
    McpAccessResetEvent,
    McpAccessRevokedByAdminEvent,
)
from app.mcp.dependencies import require_mcp_feature
from app.mcp.instance import set_instance_enabled, set_token_max_days
from app.mcp.lifecycle import apply_pending_kill_switch
from app.mcp.revocation import utcnow
from app.models.activity_log import ActionType
from app.models.mcp import McpToken, McpUserAccess
from app.models.models import User
from app.schemas.mcp import (
    McpAdminStatus,
    McpAdminTokenOut,
    McpAdminUserDetail,
    McpAdminUserList,
    McpAdminUserRow,
    McpAllowedUpdate,
    McpBulkResult,
    McpBulkTarget,
    McpInstanceUpdate,
    McpTokenLifetimeUpdate,
)
from app.services import mcp_access_service, mcp_token_service
from app.services.auth_session import record_account_change
from app.services.mcp_access_service import BulkResult, Notice
from app.services.mcp_token_service import active_token_condition

logger = get_logger(__name__, "security")

router = APIRouter(dependencies=[Depends(require_mcp_feature)])


def _admin_status() -> McpAdminStatus:
    return McpAdminStatus(
        instance_enabled=settings.MCP_INSTANCE_ENABLED,
        token_max_days=settings.MCP_TOKEN_MAX_DAYS,
        token_max_days_limit=MAX_MCP_TOKEN_DAYS,
    )


@router.get(
    "",
    response_model=McpAdminStatus,
    dependencies=[Depends(get_current_admin_user)],
)
def get_mcp_admin_status() -> McpAdminStatus:
    """The instance switch and the longest token lifetime."""
    return _admin_status()


@router.put("/token-lifetime", response_model=McpAdminStatus)
def set_mcp_token_lifetime(
    update: McpTokenLifetimeUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
) -> McpAdminStatus:
    """Set the longest token lifetime in days.

    Existing tokens end at the new limit if that is sooner than their own expiry.
    """
    try:
        set_token_max_days(db, update.max_days)
    except Exception as exc:
        log_endpoint_error(
            logger,
            request,
            "Failed to update the MCP token lifetime",
            exc,
            user_id=current_user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update the MCP setting",
        ) from exc

    log_security_event(
        logger,
        "mcp_token_lifetime_changed",
        request,
        f"Longest MCP token lifetime set to {update.max_days} days",
        user_id=current_user.id,
        username=current_user.username,
        max_days=update.max_days,
    )
    return _admin_status()


@router.put("/instance", response_model=McpAdminStatus)
def set_mcp_instance(
    update: McpInstanceUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
) -> McpAdminStatus:
    """Turn MCP on or off for the whole instance. Takes effect immediately.

    Turning it on first applies a kill switch that a failed startup left pending, so
    tokens it should have revoked cannot come back.
    """
    revoked_for: tuple[int, ...] = ()
    try:
        if update.enabled:
            revoked_for = apply_pending_kill_switch(db)
        set_instance_enabled(db, update.enabled)
    except Exception as exc:
        log_endpoint_error(
            logger,
            request,
            "Failed to update the MCP instance switch",
            exc,
            user_id=current_user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update the MCP setting",
        ) from exc

    log_security_event(
        logger,
        "mcp_instance_toggled",
        request,
        f"MCP turned {'on' if update.enabled else 'off'} for this instance",
        user_id=current_user.id,
        username=current_user.username,
        enabled=update.enabled,
    )
    for user_id in revoked_for:
        publish_from_thread(
            McpAccessResetEvent(user_id=user_id, reason=Notice.FEATURE_DISABLED)
        )
    return _admin_status()


# ---------------------------------------------------------------------------
# Users' MCP access
# ---------------------------------------------------------------------------

StatusFilter = Literal["all", "allowed", "not_allowed", "with_tokens"]


def _active_token_count_subquery():
    return (
        select(McpToken.user_id, func.count(McpToken.id).label("active_tokens"))
        .where(active_token_condition(utcnow()))
        .group_by(McpToken.user_id)
        .subquery()
    )


@router.get("/users", response_model=McpAdminUserList)
def list_mcp_users(
    request: Request,
    search: Optional[str] = Query(None, max_length=100),
    status_filter: StatusFilter = Query("all", alias="status"),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
) -> McpAdminUserList:
    """Every user with an MCP status summary; searchable and filterable."""
    tokens = _active_token_count_subquery()
    allowed = func.coalesce(McpUserAccess.allowed, False)
    active_tokens = func.coalesce(tokens.c.active_tokens, 0)
    query = (
        select(
            User.id,
            User.username,
            User.full_name,
            allowed.label("allowed"),
            func.coalesce(McpUserAccess.enabled, False).label("enabled"),
            active_tokens.label("active_tokens"),
        )
        .outerjoin(McpUserAccess, McpUserAccess.user_id == User.id)
        .outerjoin(tokens, tokens.c.user_id == User.id)
    )
    if search and search.strip():
        pattern = f"%{search.strip().lower()}%"
        query = query.where(
            or_(
                func.lower(User.username).like(pattern),
                func.lower(func.coalesce(User.full_name, "")).like(pattern),
                func.lower(func.coalesce(User.email, "")).like(pattern),
            )
        )
    if status_filter == "allowed":
        query = query.where(allowed.is_(True))
    elif status_filter == "not_allowed":
        query = query.where(allowed.is_(False))
    elif status_filter == "with_tokens":
        query = query.where(active_tokens > 0)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(func.lower(User.username), User.id)
        .offset((page - 1) * per_page)
        .limit(per_page)
    ).all()
    log_security_event(
        logger,
        "mcp_admin_users_listed",
        request,
        "Administrator listed users' MCP access",
        user_id=admin.id,
        username=admin.username,
    )
    return McpAdminUserList(
        items=[
            McpAdminUserRow(
                id=row.id,
                username=row.username,
                full_name=row.full_name,
                allowed=bool(row.allowed),
                enabled=bool(row.enabled),
                active_tokens=row.active_tokens,
            )
            for row in rows
        ],
        total=total,
        page=page,
        per_page=per_page,
    )


def _get_user_or_404(request: Request, db: Session, user_id: int) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise NotFoundException(message="User not found", request=request)
    return target


def _detail(db: Session, target: User) -> McpAdminUserDetail:
    state = mcp_access_service.get_state(db, target.id)
    changed_by = (
        db.get(User, state.allowed_changed_by) if state.allowed_changed_by else None
    )
    return McpAdminUserDetail(
        id=target.id,
        username=target.username,
        full_name=target.full_name,
        allowed=state.allowed,
        allowed_changed_by=changed_by.username if changed_by else None,
        allowed_changed_at=state.allowed_changed_at,
        enabled=state.enabled,
        tokens=[
            McpAdminTokenOut(
                id=token.id,
                name=token.name,
                token_prefix=token.token_prefix,
                created_at=token.created_at,
                expires_at=mcp_token_service.effective_expiry(token),
                last_used_at=token.last_used_at,
                last_client_name=token.last_client_name,
            )
            for token in mcp_token_service.list_active(db, target.id)
        ],
    )


@router.get("/users/{user_id}", response_model=McpAdminUserDetail)
def get_mcp_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin_user),
) -> McpAdminUserDetail:
    """One user's MCP access and active tokens. Never their secrets, scopes or patients."""
    return _detail(db, _get_user_or_404(request, db, user_id))


def _record_changes(
    db: Session,
    request: Request,
    admin: User,
    result: BulkResult,
    *,
    event: str,
    message: str,
    disallowed: Optional[bool],
) -> McpBulkResult:
    """Audit each user whose access changed and, when access was taken away, notify them."""
    for user_id, tokens_revoked in result.changed.items():
        target = db.get(User, user_id)
        if target is None:
            continue
        record_account_change(
            db,
            request,
            target,
            action=ActionType.UPDATED,
            event=event,
            message=message,
            actor=admin,
            # Only when access was taken away. The key must not say "token": the
            # audit sanitizer would save the number as "[REDACTED]"
            metadata=(
                None if disallowed is None else {"revoked_count": tokens_revoked}
            ),
        )
        if disallowed is not None:
            publish_from_thread(
                McpAccessRevokedByAdminEvent(
                    user_id=user_id,
                    disallowed=disallowed,
                    tokens_revoked=tokens_revoked,
                )
            )
    return McpBulkResult(users=result.users, tokens_revoked=result.tokens_revoked)


def _set_allowed(
    request: Request, db: Session, admin: User, user_ids, allowed: bool
) -> McpBulkResult:
    result = mcp_access_service.set_allowed(db, user_ids, allowed, admin)
    return _record_changes(
        db,
        request,
        admin,
        result,
        event="mcp_user_allowed" if allowed else "mcp_user_disallowed",
        message=(
            "AI access (MCP) allowed by an administrator"
            if allowed
            else "AI access (MCP) disallowed by an administrator"
        ),
        disallowed=None if allowed else True,
    )


def _revoke_tokens(
    request: Request, db: Session, admin: User, user_ids
) -> McpBulkResult:
    result = mcp_access_service.revoke_tokens(db, user_ids)
    return _record_changes(
        db,
        request,
        admin,
        result,
        event="mcp_tokens_revoked_by_admin",
        message="MCP tokens revoked by an administrator",
        disallowed=False,
    )


def _unknown_users(request: Request) -> NotFoundException:
    return NotFoundException(
        message="One or more users could not be found", request=request
    )


@router.put("/users/{user_id}/allowed", response_model=McpAdminUserDetail)
def set_mcp_user_allowed(
    user_id: int,
    update: McpAllowedUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
) -> McpAdminUserDetail:
    """Allow or disallow MCP for one user. Disallowing revokes their tokens."""
    target = _get_user_or_404(request, db, user_id)
    _set_allowed(request, db, admin, [target.id], update.allowed)
    return _detail(db, target)


@router.post("/users/{user_id}/revoke-tokens", response_model=McpBulkResult)
def revoke_mcp_user_tokens(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
) -> McpBulkResult:
    """Revoke every token of one user; whether they are allowed is unchanged."""
    target = _get_user_or_404(request, db, user_id)
    return _revoke_tokens(request, db, admin, [target.id])


@router.post("/tokens/{token_id}/revoke", status_code=204)
def revoke_mcp_token(
    token_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
) -> Response:
    """Revoke one token. 404 if there is no such active token."""
    token = db.get(McpToken, token_id)
    if token is None or not mcp_access_service.revoke_one_token(db, token):
        raise NotFoundException(message="Token not found", request=request)
    _record_changes(
        db,
        request,
        admin,
        BulkResult(users=1, tokens_revoked=1, changed={token.user_id: 1}),
        event="mcp_tokens_revoked_by_admin",
        message=f"MCP token revoked by an administrator ({token.token_prefix})",
        disallowed=False,
    )
    return Response(status_code=204)


@router.post("/users/allow", response_model=McpBulkResult)
def allow_mcp_users(
    target: McpBulkTarget,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
) -> McpBulkResult:
    """Allow MCP for the given users, or all users that exist now. All or nothing."""
    try:
        return _set_allowed(request, db, admin, target.target, True)
    except LookupError as e:
        raise _unknown_users(request) from e


@router.post("/users/disallow", response_model=McpBulkResult)
def disallow_mcp_users(
    target: McpBulkTarget,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
) -> McpBulkResult:
    """Disallow MCP for the given users, or all users, revoking their tokens. All or nothing."""
    try:
        return _set_allowed(request, db, admin, target.target, False)
    except LookupError as e:
        raise _unknown_users(request) from e


@router.post("/users/revoke-tokens", response_model=McpBulkResult)
def revoke_mcp_users_tokens(
    target: McpBulkTarget,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
) -> McpBulkResult:
    """Revoke every token of the given users, or of all users. All or nothing."""
    try:
        return _revoke_tokens(request, db, admin, target.target)
    except LookupError as e:
        raise _unknown_users(request) from e
