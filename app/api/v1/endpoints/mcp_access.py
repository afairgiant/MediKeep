"""The signed-in user's own MCP settings: the switch, access matrix and tokens.

Mounted at /users/me/mcp. Answers 404 to every caller, before authentication, while
the MCP preview feature is off.
"""

import time
from typing import List

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api import deps
from app.api.deps import BusinessLogicException, NotFoundException
from app.api.v1.endpoints.two_factor import reauthenticate
from app.core.config import settings
from app.core.events import publish_from_thread
from app.core.http.error_handling import MedicalRecordsAPIException
from app.core.logging.config import get_logger
from app.core.logging.helpers import log_security_event
from app.events.security_events import McpTokenCreatedEvent
from app.mcp.dependencies import require_mcp_feature
from app.mcp.instance import is_instance_enabled
from app.mcp.revocation import RevokeReason
from app.mcp.scopes import ScopeError, catalog, dump_scopes, parse_scopes, widens
from app.models.activity_log import ActionType
from app.models.mcp import McpToken
from app.models.models import User
from app.schemas.mcp import (
    McpAccessUpdate,
    McpEnabledUpdate,
    McpReauth,
    McpReauthRequirement,
    McpTokenCreate,
    McpTokenCreated,
    McpTokenOut,
    McpUserStatus,
)
from app.services import mcp_access_service, mcp_token_service, two_factor_service
from app.services.auth_session import record_account_change
from app.services.mcp_token_service import McpRefusal

logger = get_logger(__name__, "security")

router = APIRouter(dependencies=[Depends(require_mcp_feature)])

# Accounts without a usable password prove themselves by having signed in this recently
RECENT_SIGN_IN_SECONDS = 10 * 60
REAUTH_REQUIRED = "reauth_required"


def _refused(request: Request, refusal: McpRefusal) -> MedicalRecordsAPIException:
    return MedicalRecordsAPIException(
        error_code=refusal.code,
        http_status_code=refusal.status_code,
        message=refusal.message,
        request=request,
    )


def _reauth_requirement(db: Session, user: User) -> McpReauthRequirement:
    if user.has_usable_password and not settings.SSO_ONLY_MODE:
        return McpReauthRequirement(
            method="password",
            code_required=two_factor_service.is_totp_enabled(db, user),
        )
    return McpReauthRequirement(method="recent_sign_in", code_required=False)


def _require_reauth(
    request: Request, db: Session, user: User, body: McpReauth, purpose: str
) -> None:
    """Re-authenticate before widening access; wrong passwords count toward a limit."""
    requirement = _reauth_requirement(db, user)
    if requirement.method == "password":
        if body.current_password is None or (
            requirement.code_required and body.code is None
        ):
            raise BusinessLogicException(
                message=(
                    "Enter your current password and a two-factor code."
                    if requirement.code_required
                    else "Enter your current password."
                ),
                error_code=REAUTH_REQUIRED,
                request=request,
                data=requirement.model_dump(),
            )
        reauthenticate(
            request,
            db,
            user,
            body.current_password,
            body.code if requirement.code_required else None,
            purpose=purpose,
        )
        return

    claims = getattr(request.state, "session_claims", None) or {}
    auth_time = claims.get("auth_time")
    if (
        not isinstance(auth_time, (int, float))
        or time.time() - auth_time > RECENT_SIGN_IN_SECONDS
    ):
        log_security_event(
            logger,
            "mcp_reauth_required",
            request,
            f"Recent sign-in required for {purpose}: {user.username}",
            user_id=user.id,
            username=user.username,
        )
        # Not 401: the session is still valid, and clients end the session on a 401
        raise BusinessLogicException(
            message="Sign in again to continue.",
            error_code=REAUTH_REQUIRED,
            request=request,
            data=requirement.model_dump(),
        )


def _status(db: Session, user: User) -> McpUserStatus:
    state = mcp_access_service.get_state(db, user.id)
    return McpUserStatus(
        instance_enabled=is_instance_enabled(),
        allowed=state.allowed,
        enabled=state.enabled,
        access=dump_scopes(state.scopes),
        catalog=catalog(),
        reauth=_reauth_requirement(db, user),
        notice=state.notice,
        notice_at=state.notice_at,
        default_token_days=mcp_token_service.DEFAULT_TOKEN_DAYS,
        max_token_days=settings.MCP_TOKEN_MAX_DAYS,
    )


def _token_out(token: McpToken) -> McpTokenOut:
    return McpTokenOut(
        id=token.id,
        name=token.name,
        token_prefix=token.token_prefix,
        scopes=dict(token.scopes or {}),
        patient_ids=[p.patient_id for p in token.patients],
        created_at=token.created_at,
        expires_at=mcp_token_service.effective_expiry(token),
        last_used_at=token.last_used_at,
        last_client_name=token.last_client_name,
    )


@router.get("", response_model=McpUserStatus)
def get_mcp_status(
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """The user's MCP switch, access matrix, what can be granted, and how to re-authenticate."""
    return _status(db, current_user)


@router.put("/enabled", response_model=McpUserStatus)
def set_mcp_enabled(
    body: McpEnabledUpdate,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Turn MCP on or off for yourself. Off blocks every token at once."""
    try:
        mcp_access_service.set_enabled(db, current_user, body.enabled)
    except McpRefusal as e:
        raise _refused(request, e) from e
    record_account_change(
        db,
        request,
        current_user,
        action=ActionType.UPDATED,
        event="mcp_user_enabled" if body.enabled else "mcp_user_disabled",
        message=(
            "AI access (MCP) turned on"
            if body.enabled
            else "AI access (MCP) turned off"
        ),
    )
    return _status(db, current_user)


@router.put("/access", response_model=McpUserStatus)
def set_mcp_access(
    body: McpAccessUpdate,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Replace your access matrix. Widening it needs re-authentication; narrowing does not."""
    try:
        requested = parse_scopes(body.access)
    except ScopeError as e:
        raise BusinessLogicException(
            message=str(e), error_code="invalid_scopes", request=request
        ) from e

    widening = widens(
        requested, mcp_access_service.get_state(db, current_user.id).scopes
    )
    if widening:
        if not is_instance_enabled():
            raise _refused(
                request,
                McpRefusal(
                    "mcp_instance_off",
                    "MCP is turned off on this server, so access can only be narrowed.",
                    status_code=409,
                ),
            )
        _require_reauth(request, db, current_user, body, "MCP access")
    try:
        mcp_access_service.set_matrix(db, current_user, requested)
    except McpRefusal as e:
        raise _refused(request, e) from e
    record_account_change(
        db,
        request,
        current_user,
        action=ActionType.UPDATED,
        event="mcp_access_widened" if widening else "mcp_access_changed",
        message="AI access (MCP) settings changed",
    )
    return _status(db, current_user)


@router.get("/tokens", response_model=List[McpTokenOut])
def list_mcp_tokens(
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Your tokens that are not revoked or expired, newest first."""
    return [_token_out(t) for t in mcp_token_service.list_active(db, current_user.id)]


@router.post("/tokens", status_code=201, response_model=McpTokenCreated)
def create_mcp_token(
    body: McpTokenCreate,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Create a token. The secret is in this response only; it is never shown again."""
    # Refuse what can be refused without a password before asking for one
    state = mcp_access_service.get_state(db, current_user.id)
    if is_instance_enabled() and state.allowed and state.enabled:
        _require_reauth(request, db, current_user, body, "MCP token creation")
    try:
        token, secret = mcp_token_service.create_token(
            db,
            current_user,
            name=body.name,
            expires_in_days=body.expires_in_days,
            patient_ids=body.patient_ids,
            scopes=body.scopes,
        )
    except McpRefusal as e:
        raise _refused(request, e) from e

    record_account_change(
        db,
        request,
        current_user,
        action=ActionType.CREATED,
        event="mcp_token_created",
        message=f"MCP token created ({token.token_prefix})",
    )
    publish_from_thread(
        McpTokenCreatedEvent(
            user_id=current_user.id,
            token_name=token.name,
            expires_at=token.expires_at.strftime("%Y-%m-%d"),
        )
    )
    created = McpTokenCreated(token=_token_out(token), secret=secret)
    return JSONResponse(
        status_code=201,
        content=created.model_dump(mode="json"),
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@router.delete("/tokens/{token_id}", status_code=204)
def revoke_mcp_token(
    token_id: int,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Revoke one of your tokens. 404 if it is not yours or already revoked."""
    if not mcp_token_service.revoke_token(
        db, current_user.id, token_id, RevokeReason.USER
    ):
        raise NotFoundException(message="Token not found", request=request)
    record_account_change(
        db,
        request,
        current_user,
        action=ActionType.UPDATED,
        event="mcp_token_revoked",
        message="MCP token revoked",
    )
    return Response(status_code=204)
