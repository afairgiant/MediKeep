import heapq
import secrets
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Dict, Optional

import httpx
from sqlalchemy.orm import Session

from app.core.http.auth_codes import AuthErrorCode
from app.auth.sso.exceptions import *
from app.auth.sso.providers import create_sso_provider, email_domain_allowed
from app.core.config import settings
from app.core.logging.config import get_logger
from app.core.utils.security import verify_password
from app.crud.user import user as user_crud
from app.models.models import User
from app.services import two_factor_service

logger = get_logger(__name__, "sso")

# Lifetime of every entry in _state_storage. Shared by the CSRF state tokens, the
# account-conflict tokens, and the GitHub manual-link tokens so the sweep and the
# three expiry checks cannot drift apart.
_STATE_TTL = timedelta(minutes=10)

# Defensive ceiling on the state store. Sweep-on-write bounds the store to what is
# minted inside one TTL window, which the per-IP rate limit on /auth/sso/initiate
# caps per source - but a distributed source can still grow it linearly. Roughly
# 1 MB of entries: far above any legitimate self-hosted load, far below anything
# that threatens the process.
_STATE_STORE_MAX_ENTRIES = 10000

# In-memory state storage for temporary SSO tokens.
#
# This dict is per-process, so it requires the server to run with a single worker:
# a callback handled by a different worker than the one that minted the state would
# fail validation. docker/entrypoint.sh pins --workers 1 on every startup path
# (lines 180, 187, 191). Anyone raising the worker count must move this store to
# shared storage (database or Redis) first, or SSO will fail intermittently.
#
# Three unrelated flows share this dict, keyed as:
#   <state>                        - CSRF state for the authorization redirect
#   sso_conflict_<token>           - pending account-conflict resolution
#   github_manual_link_<token>     - pending GitHub manual account link
# Write through _store_state_entry, which stamps the timestamps every entry must
# carry and keeps the store swept and bounded on every write path.
_state_storage = {}
# Every read and write of _state_storage holds this: the link endpoints run in
# worker threads while callbacks sweep the store on the event loop. Re-entrant
# because a write also sweeps and enforces the cap.
_state_lock = threading.RLock()


def _sweep_expired_states() -> int:
    """Drop expired entries of every kind. Returns the number reclaimed."""
    now = datetime.utcnow()
    with _state_lock:
        expired = [
            key for key, value in _state_storage.items() if value["expires_at"] <= now
        ]
        for key in expired:
            del _state_storage[key]
        remaining = len(_state_storage)

    if expired:
        # debug, not info: under SSO_AUTO_REDIRECT this runs on every unauthenticated
        # page load.
        logger.debug(
            f"Swept {len(expired)} expired SSO state entries",
            extra={
                "category": "sso",
                "event": "sso_state_store_swept",
                "reclaimed": len(expired),
                "remaining": remaining,
            },
        )
    return len(expired)


def _enforce_state_store_cap() -> int:
    """Evict oldest entries until the store fits under the cap. Returns evictions.

    Only reached if a sweep left the store above the ceiling, which means either an
    attack or a wildly misconfigured deployment. Eviction is safe: an evicted entry
    fails its callback with the same "invalid or expired" error as a natural expiry,
    so a legitimate caught-in-the-crossfire user just retries.
    """
    with _state_lock:
        overflow = len(_state_storage) - _STATE_STORE_MAX_ENTRIES
        if overflow <= 0:
            return 0

        # nsmallest, not a full sort: the cap runs on every write, so overflow is 1
        # in practice and sorting all 10,000 entries to find one minimum would make
        # the defense cost more than the memory it protects.
        oldest = heapq.nsmallest(
            overflow, _state_storage.items(), key=lambda item: item[1]["created_at"]
        )
        for key, _ in oldest:
            del _state_storage[key]

    logger.warning(
        "SSO state store exceeded capacity - evicted oldest entries",
        extra={
            "category": "security",
            "event": "sso_state_store_capacity_exceeded",
            "evicted": overflow,
            "capacity": _STATE_STORE_MAX_ENTRIES,
        },
    )
    return overflow


@contextmanager
def _claimed_state_entry(key: str, invalid: tuple[str, str], expired: tuple[str, str]):
    """Take the entry for key out of the store while the block handles it.

    invalid and expired are (message, error_code) for the SSOAuthenticationError
    raised when the entry is missing or past its expiry. The entry is put back if
    the block raises, so the user can retry; a sweep or a second request meanwhile
    finds nothing to remove or reuse.
    """
    with _state_lock:
        entry = _state_storage.pop(key, None)
    if entry is None:
        raise SSOAuthenticationError(invalid[0], error_code=invalid[1])
    if datetime.utcnow() > entry["expires_at"]:
        raise SSOAuthenticationError(expired[0], error_code=expired[1])
    try:
        yield entry
    except BaseException:
        with _state_lock:
            _state_storage[key] = entry
        raise


def _locked_user(db: Session, *criteria) -> Optional[User]:
    """The matching user, row-locked until the transaction ends.

    A concurrent password reset or deactivation waits for the link, so the proof
    still holds when the link is committed.
    """
    # populate_existing: an instance already in the session would keep stale values
    return (
        db.query(User).filter(*criteria).with_for_update().populate_existing().first()
    )


def _serialize_user_info(user_info) -> Dict:
    """Reduce a provider user-info object to a plain dict for storage."""
    if hasattr(user_info, "model_dump"):
        return user_info.model_dump()
    if hasattr(user_info, "__dict__"):
        return user_info.__dict__
    return user_info


def _store_state_entry(key: str, payload: Dict) -> None:
    """Stamp and store a state entry, keeping the store swept and under its cap.

    The single write path for all three token kinds. Sweeping here means conflict and
    github-link entries are reclaimed by any subsequent SSO activity rather than by
    an action of their own - so a wholly idle instance retains them until the next
    sign-in attempt. The cap is enforced after the insert, so the store never exceeds
    the ceiling; the entry just written is the newest, so oldest-first eviction never
    discards it.
    """
    with _state_lock:
        _sweep_expired_states()

        now = datetime.utcnow()
        _state_storage[key] = {
            **payload,
            "created_at": now,
            "expires_at": now + _STATE_TTL,
        }

        _enforce_state_store_cap()


class SSOService:
    """Simple SSO service - clean and maintainable.

    Construction has no side effects, deliberately. This class is instantiated at
    module import (endpoints/sso.py), and the config validation that used to live in
    __init__ therefore surfaced an invalid SSO config as an import traceback, before
    the lifespan hook existed to report it properly. startup_event() ->
    settings.validate_auth_mode_config() is the single authority now, and it still
    fails the boot whenever SSO_ENABLED is true and the provider config is
    incomplete.
    """

    async def get_authorization_url(
        self, return_url: Optional[str] = None
    ) -> Dict[str, str]:
        """Generate OAuth authorization URL"""
        if not settings.SSO_ENABLED:
            raise SSOConfigurationError(
                "SSO is not enabled", error_code=AuthErrorCode.SSO_NOT_ENABLED
            )

        # Generate CSRF state token
        state = secrets.token_urlsafe(32)

        # Build the authorization URL before storing anything. A state entry has no
        # value until the user is actually sent to the IdP, and storing it first would
        # orphan an entry on every misconfigured-provider attempt - nothing would ever
        # consume or delete it.
        try:
            provider = create_sso_provider()
            auth_url = provider.get_auth_url(state)
        except Exception as e:
            logger.error(f"Failed to generate SSO auth URL: {str(e)}")
            raise SSOAuthenticationError(
                "Failed to start SSO authentication",
                error_code=AuthErrorCode.SSO_INITIATE_FAILED,
            )

        _store_state_entry(state, {"return_url": return_url})

        logger.info(
            f"SSO authorization initiated for provider: {settings.SSO_PROVIDER_TYPE}",
            extra={"category": "sso", "event": "auth_initiated"},
        )

        return {
            "auth_url": auth_url,
            "state": state,
            "provider": settings.SSO_PROVIDER_TYPE,
        }

    async def complete_authentication(self, code: str, state: str, db: Session) -> Dict:
        """Complete SSO authentication - no retry for OAuth codes (they're single-use)"""
        # Validate state and consume it (single-use)
        state_data = self._validate_and_consume_state(state)

        try:
            provider = create_sso_provider()
        except Exception as e:
            logger.error(
                "Failed to create SSO provider",
                extra={
                    "category": "sso",
                    "event": "provider_creation_failed",
                    "error": str(e),
                },
            )
            raise SSOAuthenticationError(
                "SSO provider configuration error",
                error_code=AuthErrorCode.SSO_CONFIGURATION_ERROR,
            )

        # Exchange code for token (OAuth codes are single-use, no retry!)
        try:
            token_data = await provider.exchange_code_for_token(code)
        except Exception as e:
            error_detail = self._extract_oauth_error(e)
            logger.error(
                f"SSO token exchange failed: {error_detail}",
                extra={
                    "category": "sso",
                    "event": "token_exchange_failed",
                    "error": error_detail,
                },
            )
            raise SSOAuthenticationError(
                "Token exchange with the identity provider failed",
                error_code=AuthErrorCode.SSO_TOKEN_EXCHANGE_FAILED,
            )

        # Get user information from provider
        try:
            user_info = await provider.get_user_info(token_data["access_token"])
        except Exception as e:
            logger.error(
                f"Failed to retrieve user info from SSO provider: {str(e)}",
                extra={"category": "sso", "event": "user_info_failed", "error": str(e)},
            )
            raise SSOAuthenticationError(
                "Failed to retrieve user info from SSO provider",
                error_code=AuthErrorCode.SSO_USERINFO_FAILED,
            )

        # Validate email domain if configured
        if not self._validate_email_domain(user_info.email):
            if not user_info.email:
                raise SSOAuthenticationError(
                    "This provider account does not share an email address, and "
                    "this instance only accepts specific email domains.",
                    error_code=AuthErrorCode.SSO_NO_EMAIL_DOMAIN_RESTRICTED,
                )
            raise SSOAuthenticationError(
                f"Email domain not allowed: {user_info.email.split('@')[1]}",
                error_code=AuthErrorCode.EMAIL_DOMAIN_NOT_ALLOWED,
            )

        # Find or create user
        try:
            result = self._find_or_create_user(user_info, db)
        except (SSOAuthenticationError, SSORegistrationBlockedError):
            raise
        except Exception as e:
            logger.error(
                f"Failed to find or create SSO user: {str(e)}",
                extra={
                    "category": "sso",
                    "event": "user_creation_failed",
                    "error": str(e),
                },
            )
            raise SSOAuthenticationError(
                "Failed to create or link user account",
                error_code=AuthErrorCode.SSO_ACCOUNT_LINK_FAILED,
            )

        # Log success (handle regular, conflict and manual-link responses)
        if result.get("conflict"):
            logger.info(
                f"SSO authentication detected conflict for {user_info.email}",
                extra={"category": "sso", "event": "auth_conflict"},
            )
        elif result.get("github_manual_link"):
            # No account has been identified yet, so there is no authentication to
            # report and no is_new_user to report it with - reading one here raised
            # KeyError, which the endpoint's broad except turned into a 500. The
            # prompt this response exists to render never reached the user.
            logger.info(
                "SSO authentication needs a manual GitHub account link",
                extra={"category": "sso", "event": "github_manual_link_required"},
            )
        else:
            logger.info(
                f"SSO authentication successful for {user_info.email}",
                extra={
                    "category": "sso",
                    "event": "auth_success",
                    "is_new_user": result["is_new_user"],
                },
            )

        # Carry the deep link the flow started from back to the caller. Ships inert -
        # no frontend reads it yet (deep links currently survive via sessionStorage,
        # which fails in private browsing).
        result["return_url"] = state_data.get("return_url")

        return result

    def _validate_and_consume_state(self, state: str) -> Dict:
        """Validate and consume CSRF state token (single-use).

        Returns the consumed entry so callers can read the ``return_url`` that
        ``/auth/sso/initiate`` was given.
        """
        with _state_lock:
            state_data = _state_storage.pop(state, None)
        if state_data is None:
            raise SSOAuthenticationError(
                "Invalid or expired state parameter",
                error_code=AuthErrorCode.SSO_STATE_INVALID,
            )
        if datetime.utcnow() > state_data["expires_at"]:
            raise SSOAuthenticationError(
                "State parameter expired", error_code=AuthErrorCode.SSO_STATE_EXPIRED
            )
        return state_data

    @staticmethod
    def _extract_oauth_error(exc: Exception) -> str:
        """Extract a meaningful error message from an OAuth-related exception."""
        if isinstance(exc, httpx.HTTPStatusError):
            try:
                body = exc.response.json()
                error = body.get("error", "")
                description = body.get("error_description", "")
                if error and description:
                    return f"{error} - {description}"
                if error:
                    return error
            except (ValueError, KeyError):
                pass
            return f"HTTP {exc.response.status_code} from provider"

        if isinstance(exc, httpx.TimeoutException):
            return "SSO provider request timed out"

        if isinstance(exc, httpx.ConnectError):
            return "Could not connect to SSO provider"

        # For ValueError (raised by GitHub provider with parsed error)
        if isinstance(exc, ValueError):
            return str(exc)

        return str(exc)

    def _validate_email_domain(self, email: Optional[str]) -> bool:
        """Check if email domain is allowed"""
        if not settings.SSO_ALLOWED_DOMAINS:
            return True  # No restrictions

        # GitHub exposes no email for accounts with a private email setting, so
        # there is no domain to check. Refuse rather than skip: skipping would let
        # any GitHub user bypass the allowlist by making their email private,
        # which is the control failing open. Reading .split() off None here also
        # raised AttributeError outside any try, surfacing as a 500.
        if not email:
            return False

        return email_domain_allowed(email)

    def _validate_sso_linking(self, existing_user, _sso_user_info) -> bool:
        """Detect corrupted SSO linking data"""

        # Check for partial corruption - has external_id but missing sso_provider
        if existing_user.external_id and not existing_user.sso_provider:
            logger.warning(
                f"Corrupted SSO data for user {existing_user.id}: has external_id but no sso_provider",
                extra={
                    "category": "sso_corruption",
                    "user_id": existing_user.id,
                    "corruption_type": "missing_provider",
                },
            )
            return False

        # Check for provider mismatch
        if (
            existing_user.sso_provider
            and existing_user.sso_provider != settings.SSO_PROVIDER_TYPE
        ):
            logger.warning(
                f"Provider mismatch for user {existing_user.id}: expected {settings.SSO_PROVIDER_TYPE}, got {existing_user.sso_provider}",
                extra={
                    "category": "sso_corruption",
                    "user_id": existing_user.id,
                    "corruption_type": "provider_mismatch",
                },
            )
            return False

        # Check for auth_method inconsistency
        has_sso_data = bool(existing_user.external_id and existing_user.sso_provider)
        is_hybrid_or_sso = existing_user.auth_method in ["hybrid", "sso"]

        if has_sso_data and not is_hybrid_or_sso:
            logger.warning(
                f"Auth method inconsistency for user {existing_user.id}: has SSO data but auth_method is {existing_user.auth_method}",
                extra={
                    "category": "sso_corruption",
                    "user_id": existing_user.id,
                    "corruption_type": "auth_method_mismatch",
                },
            )
            return False

        return True

    def _find_or_create_user(self, user_info, db: Session) -> Dict:
        """Resolve an SSO identity to a user: by provider subject, then by email, else create.

        Returns a conflict or GitHub manual-link payload, with no "user" key, when
        the match needs the user's confirmation first.
        """
        # The provider's subject survives an email change on either side
        linked_user = user_crud.get_by_external_id(
            db,
            external_id=user_info.sub,
            sso_provider=settings.SSO_PROVIDER_TYPE,
        )
        if linked_user:
            logger.info(
                "SSO login matched by external_id",
                extra={
                    "category": "sso",
                    "event": "sso_external_id_login",
                    "user_id": linked_user.id,
                },
            )
            return self._link_existing_user(linked_user, user_info, db)

        # A private-email GitHub account gives no email to match on
        if settings.SSO_PROVIDER_TYPE == "github" and not user_info.email:
            return self._return_github_manual_linking(user_info)

        # One locked read, so the account still holds this email and its activity
        # check is current when the link commits; lowercased as get_by_email does
        email = (user_info.email or "").lower()
        existing_user = _locked_user(db, User.email == email) if email else None
        if existing_user:
            try:
                return self._resolve_email_match(existing_user, user_info, db)
            finally:
                # Prompts and refusals never commit; the callback runs on the event
                # loop, so a held row lock would stall a second callback for it
                db.rollback()
        # Check if registration is allowed (integration with existing system)
        if not settings.ALLOW_USER_REGISTRATION:
            logger.warning(
                f"SSO registration blocked for {user_info.email} - registration disabled",
                extra={
                    "category": "security",
                    "event": "sso_registration_blocked",
                    "email": user_info.email,
                },
            )
            raise SSORegistrationBlockedError(
                "New user registration is currently disabled. "
                "Please contact an administrator to create an account.",
                error_code=AuthErrorCode.REGISTRATION_DISABLED,
            )

        # Create new user from SSO
        new_user = user_crud.create_from_sso(
            db,
            email=user_info.email,
            username=user_info.email.split("@")[0],
            full_name=user_info.name or "",
            external_id=user_info.sub,
            sso_provider=settings.SSO_PROVIDER_TYPE,
        )

        logger.info(
            f"New user created via SSO: {user_info.email}",
            extra={"category": "sso", "event": "user_created"},
        )

        return {"user": new_user, "is_new_user": True, "auth_method": "sso"}

    def _resolve_email_match(self, existing_user, user_info, db: Session) -> Dict:
        """Link, prompt for or refuse an account matched by email; existing_user is
        row-locked, and only a link commits."""
        # A stale or broken link is not trusted, but it stays in place until a
        # replacement is authorized, so switching the provider back restores it
        linked_cleanly = (
            self._validate_sso_linking(existing_user, user_info)
            and existing_user.external_id
            and existing_user.sso_provider
        )
        if linked_cleanly and existing_user.external_id == user_info.sub:
            return self._link_existing_user(existing_user, user_info, db)
        # Any complete link, including one left by another provider, moves only on
        # a verified email; otherwise whoever can set that address would take it.
        # A subject with no provider, or on a local-only account, is not a link,
        # so it follows the preference.
        has_link = bool(
            existing_user.external_id
            and existing_user.sso_provider
            and existing_user.auth_method in ("hybrid", "sso")
        )
        if has_link and user_info.email_verified is True:
            logger.warning(
                "SSO subject replaced on an already linked account",
                extra={
                    "category": "security",
                    "event": "sso_subject_replaced",
                    "user_id": existing_user.id,
                },
            )
            return self._link_existing_user(existing_user, user_info, db)
        if linked_cleanly:
            logger.warning(
                "Unverified email matched an account linked to another SSO subject",
                extra={
                    "category": "security",
                    "event": "sso_subject_replace_needs_proof",
                    "user_id": existing_user.id,
                },
            )
            return self._prompt_for_link(existing_user, user_info)

        # STEP 3: Account not linked - check user preference
        preference = existing_user.sso_linking_preference or "always_ask"

        if preference == "auto_link" and user_info.email_verified is True:
            return self._link_existing_user(existing_user, user_info, db)
        if preference == "create_separate":
            # User preference is to always create separate accounts
            return self._create_new_separate_user(user_info, db)
        return self._prompt_for_link(existing_user, user_info)

    def _create_new_separate_user(self, user_info, db: Session) -> Dict:
        """Create a new separate user account even when email matches existing user"""
        # Create new user from SSO (allowing duplicate email)
        new_user = user_crud.create_from_sso(
            db,
            email=user_info.email,
            username=f"{user_info.email.split('@')[0]}_{user_info.sub.replace('-', '')[:8]}",  # Make username unique
            full_name=user_info.name or "",
            external_id=user_info.sub,
            sso_provider=settings.SSO_PROVIDER_TYPE,
        )

        logger.info(
            f"New separate SSO user created: {user_info.email} (username: {new_user.username})",
            extra={
                "category": "sso",
                "event": "separate_user_created",
                "user_id": new_user.id,
            },
        )

        return {"user": new_user, "is_new_user": True, "auth_method": "sso"}

    def _link_existing_user(self, existing_user, user_info, db: Session) -> Dict:
        """Link SSO to existing user account.

        Leaves a deactivated account's link unchanged; the caller's activity check
        then refuses the sign-in.
        """
        new_identity = (existing_user.external_id, existing_user.sso_provider) != (
            user_info.sub,
            settings.SSO_PROVIDER_TYPE,
        )
        # A refused sign-in must not leave a new sign-in route behind for reactivation
        if new_identity and not existing_user.is_active:
            return {"user": existing_user, "is_new_user": False, "auth_method": "sso"}
        # A new identity is a new link, which administrators audit by account_linked_at
        if new_identity:
            existing_user.account_linked_at = datetime.utcnow()
            existing_user.sso_metadata = None
        existing_user.external_id = user_info.sub
        existing_user.sso_provider = settings.SSO_PROVIDER_TYPE
        existing_user.last_sso_login = datetime.utcnow()

        # Link account if it was previously local-only
        if existing_user.auth_method == "local":
            existing_user.auth_method = "hybrid"

        db.commit()

        return {"user": existing_user, "is_new_user": False, "auth_method": "sso"}

    def _prompt_for_link(self, existing_user, user_info) -> Dict:
        """The conflict prompt, whose link needs the account's password.

        Raises SSOAuthenticationError for an account with no usable password, which
        nobody can prove they own here; an administrator must set a password first.
        """
        if not existing_user.has_usable_password:
            logger.warning(
                "SSO email matched an account that has no password to prove ownership",
                extra={
                    "category": "security",
                    "event": "sso_link_needs_admin",
                    "user_id": existing_user.id,
                },
            )
            raise SSOAuthenticationError(
                "This account cannot be linked here because it has no password. "
                "Ask an administrator to set a password on it, then sign in again.",
                error_code=AuthErrorCode.SSO_LINK_NEEDS_ADMIN,
            )
        return self._return_account_conflict(existing_user, user_info)

    def _return_account_conflict(self, existing_user, user_info) -> Dict:
        """Return account conflict data for frontend to handle"""
        # Create a temporary token for the conflict resolution process
        temp_token = secrets.token_urlsafe(32)

        # Store conflict data temporarily
        conflict_key = f"sso_conflict_{temp_token}"
        _store_state_entry(
            conflict_key,
            {
                "existing_user_id": existing_user.id,
                "sso_user_info": _serialize_user_info(user_info),
            },
        )

        return {
            "conflict": True,
            "existing_user_info": {
                "email": existing_user.email,
                "username": existing_user.username,
                "full_name": existing_user.full_name,
                "created_at": (
                    existing_user.created_at.isoformat()
                    if existing_user.created_at
                    else None
                ),
                "auth_method": existing_user.auth_method,
            },
            "sso_user_info": {
                "email": user_info.email,
                "name": user_info.name or "",
                "provider": settings.SSO_PROVIDER_TYPE,
            },
            "temp_token": temp_token,
        }

    def _return_github_manual_linking(self, user_info) -> Dict:
        """Return GitHub manual linking data for users without accessible email"""
        # Create a temporary token for the manual linking process
        temp_token = secrets.token_urlsafe(32)

        # Store GitHub user info temporarily
        github_key = f"github_manual_link_{temp_token}"
        _store_state_entry(
            github_key, {"sso_user_info": _serialize_user_info(user_info)}
        )

        return {
            "github_manual_link": True,
            "github_user_info": {
                "github_id": user_info.sub,
                "github_username": user_info.username or "GitHub User",
                "name": user_info.name or "",
                "provider": settings.SSO_PROVIDER_TYPE,
            },
            "temp_token": temp_token,
        }

    def conflict_account_id(self, temp_token: str) -> Optional[int]:
        """Id of the account a live conflict token points at, else None."""
        with _state_lock:
            conflict_data = _state_storage.get(f"sso_conflict_{temp_token}")
        if conflict_data is None:
            return None
        return conflict_data["existing_user_id"]

    def _prove_account_ownership(
        self, db: Session, user, password: Optional[str], code: Optional[str]
    ) -> Optional[int]:
        """Raise unless password is the account's, the account is active and, when it
        has two-factor enrolled, code is a valid authenticator or backup code.

        Returns the backup codes left after a backup code, else None. The code's
        claim is left uncommitted, for the link write to commit with it. Raises
        SSOAuthenticationError, or HTTPException 429 while the account's sign-in
        code limits are spent.
        """
        if not password or not verify_password(password, str(user.password_hash)):
            raise SSOAuthenticationError(
                "Invalid username or password",
                error_code=AuthErrorCode.INVALID_CREDENTIALS,
            )
        # A link is a lasting sign-in route, so a deactivated account gets none
        if not user.is_active:
            raise SSOAccountProofError(
                "This account has been deactivated. Please contact an administrator.",
                AuthErrorCode.ACCOUNT_DEACTIVATED,
                user.id,
            )
        # Enrollment, not the operator's switch: a link outlives a switched-off period
        if not two_factor_service.is_totp_enabled(db, user):
            return None
        if not code:
            raise SSOAuthenticationError(
                "Enter the code from your authenticator app, or a backup code, "
                "to link this account.",
                error_code=AuthErrorCode.SSO_LINK_CODE_REQUIRED,
            )
        try:
            return two_factor_service.verify_code_within_sign_in_limits(db, user, code)
        except two_factor_service.CodeRejected as rejected:
            logger.warning(
                "Second-factor code rejected while linking an SSO identity",
                extra={
                    "category": "security",
                    "event": "sso_link_code_rejected",
                    "user_id": user.id,
                },
            )
            message, error_code = two_factor_service.code_refusal(rejected)
            raise SSOAccountProofError(message, error_code, user.id) from rejected
        except two_factor_service.TotpSecretUnavailable as e:
            logger.warning(
                "Stored authenticator secret could not be decrypted while linking",
                extra={
                    "category": "security",
                    "event": "mfa_secret_unavailable",
                    "user_id": user.id,
                },
            )
            # Not the user's mistake, so not a failed attempt: same answer as sign-in
            raise SSOAuthenticationError(
                "Authenticator codes cannot be checked on this server right now. "
                "Use one of your backup codes.",
                error_code=AuthErrorCode.MFA_SECRET_UNAVAILABLE,
            ) from e

    def resolve_account_conflict(
        self,
        temp_token: str,
        action: str,
        preference: str,
        db: Session,
        password: Optional[str] = None,
        code: Optional[str] = None,
    ) -> Dict:
        """Resolve account conflict based on user's choice.

        A link needs the account's password, and a code when it has two-factor enrolled.
        The preference is saved only after a successful link, and the token survives
        a failed attempt.
        """
        with _claimed_state_entry(
            f"sso_conflict_{temp_token}",
            invalid=(
                "Invalid or expired conflict resolution token",
                AuthErrorCode.SSO_CONFLICT_TOKEN_INVALID,
            ),
            expired=(
                "Conflict resolution token expired",
                AuthErrorCode.SSO_CONFLICT_TOKEN_EXPIRED,
            ),
        ) as conflict_data:
            return self._apply_conflict_choice(
                conflict_data, action, preference, db, password, code
            )

    def _apply_conflict_choice(
        self,
        conflict_data: Dict,
        action: str,
        preference: str,
        db: Session,
        password: Optional[str],
        code: Optional[str],
    ) -> Dict:
        existing_user = _locked_user(db, User.id == conflict_data["existing_user_id"])
        if not existing_user:
            raise SSOAuthenticationError(
                "Existing user not found",
                error_code=AuthErrorCode.SSO_CONFLICT_USER_NOT_FOUND,
            )

        # Execute user's choice
        if action == "link":
            remaining = self._prove_account_ownership(db, existing_user, password, code)
            existing_user.sso_linking_preference = preference

            sso_info = conflict_data["sso_user_info"]

            # Reconstruct user_info object for linking
            class UserInfo:
                def __init__(self, data):
                    self.sub = data.get("sub")
                    self.email = data.get("email")
                    self.name = data.get("name")

            user_info = UserInfo(sso_info)
            result = self._link_existing_user(existing_user, user_info, db)
            result["backup_codes_remaining"] = remaining
            return result

        if action == "create_separate":
            # Create new separate user account
            sso_info = conflict_data["sso_user_info"]

            # Reconstruct user_info object for the helper method
            class UserInfo:
                def __init__(self, data):
                    self.sub = data.get("sub")
                    self.email = data.get("email")
                    self.name = data.get("name")

            user_info = UserInfo(sso_info)
            return self._create_new_separate_user(user_info, db)

        raise SSOAuthenticationError(
            "Invalid action. Must be 'link' or 'create_separate'",
            error_code=AuthErrorCode.SSO_CONFLICT_INVALID_ACTION,
        )

    def resolve_github_manual_link(
        self,
        temp_token: str,
        username: str,
        password: str,
        db: Session,
        code: Optional[str] = None,
    ) -> Dict:
        """Link the GitHub identity to username's account, proven by its password and,
        when it has two-factor enrolled, a second-factor code."""
        with _claimed_state_entry(
            f"github_manual_link_{temp_token}",
            invalid=(
                "Invalid or expired GitHub linking token",
                AuthErrorCode.SSO_GITHUB_TOKEN_INVALID,
            ),
            expired=(
                "GitHub linking token expired",
                AuthErrorCode.SSO_GITHUB_TOKEN_EXPIRED,
            ),
        ) as github_data:
            return self._link_github_identity(github_data, username, password, db, code)

    def _link_github_identity(
        self,
        github_data: Dict,
        username: str,
        password: str,
        db: Session,
        code: Optional[str],
    ) -> Dict:
        existing_user = _locked_user(db, User.username == username.lower())
        if not existing_user:
            raise SSOAuthenticationError(
                "Invalid username or password",
                error_code=AuthErrorCode.INVALID_CREDENTIALS,
            )

        # A link is a lasting sign-in route that never asks for the second factor,
        # so creating one takes everything a sign-in would
        remaining = self._prove_account_ownership(db, existing_user, password, code)

        # Link the GitHub account to the existing user
        sso_info = github_data["sso_user_info"]

        # Reconstruct user_info object for linking
        class UserInfo:
            def __init__(self, data):
                self.sub = data.get("sub")
                self.email = data.get("email")
                self.name = data.get("name")

        user_info = UserInfo(sso_info)
        # Read before the commit: a refresh after it could fail a link that is saved
        linked_username, linked_id = existing_user.username, existing_user.id
        result = self._link_existing_user(existing_user, user_info, db)
        result["backup_codes_remaining"] = remaining

        logger.info(
            f"GitHub account manually linked to user {linked_username}",
            extra={
                "category": "sso",
                "event": "github_manual_link",
                "user_id": linked_id,
            },
        )

        return result

    async def test_connection(self) -> Dict:
        """Test SSO provider connection by validating credentials with the provider.

        Sends a dummy token exchange to detect misconfigurations:
        - invalid_client -> wrong client ID or secret
        - redirect_uri_mismatch -> redirect URI not registered with provider
        - invalid_grant -> credentials and redirect URI are valid (dummy code rejected as expected)
        """
        if not settings.SSO_ENABLED:
            return {"success": False, "message": "SSO is not enabled"}

        try:
            provider = create_sso_provider()
        except Exception as e:
            return {
                "success": False,
                "message": f"Provider configuration error: {str(e)}",
            }

        # Verify we can build an auth URL (basic config check)
        try:
            provider.get_auth_url("test_" + secrets.token_urlsafe(16))
        except Exception as e:
            return {"success": False, "message": f"Failed to build auth URL: {str(e)}"}

        # Send a dummy token exchange to validate client credentials and redirect URI
        log_extra = {
            "category": "sso",
            "event": "sso_test_connection",
            "provider": settings.SSO_PROVIDER_TYPE,
            "redirect_uri": provider.redirect_uri,
            "token_url": provider.get_token_url(),
        }

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(
                    provider.get_token_url(),
                    data={
                        "grant_type": "authorization_code",
                        "code": "dummy_validation_code",
                        "client_id": provider.client_id,
                        "client_secret": provider.client_secret,
                        "redirect_uri": provider.redirect_uri,
                    },
                )

            # Parse the provider's error response
            try:
                body = response.json()
            except (ValueError, KeyError):
                body = {}

            error = body.get("error", "")
            error_description = body.get("error_description", "")

            logger.info(
                f"SSO test connection response: HTTP {response.status_code}, "
                f"error={error}, description={error_description}",
                extra={
                    **log_extra,
                    "status_code": response.status_code,
                    "oauth_error": error,
                    "oauth_error_description": error_description,
                },
            )

            if error == "invalid_grant":
                return {
                    "success": True,
                    "message": "SSO configuration is valid. Client credentials and redirect URI verified.",
                }
            if error == "invalid_client":
                return {
                    "success": False,
                    "message": "Invalid client credentials. Check SSO_CLIENT_ID and SSO_CLIENT_SECRET.",
                }
            if error == "redirect_uri_mismatch":
                return {
                    "success": False,
                    "message": f"Redirect URI mismatch. The URI '{provider.redirect_uri}' is not registered with your OAuth provider.",
                }
            if error:
                detail = f"{error}: {error_description}" if error_description else error
                return {"success": False, "message": f"Provider error: {detail}"}
            return {
                "success": False,
                "message": f"Unexpected response (HTTP {response.status_code})",
            }

        except httpx.TimeoutException:
            logger.error("SSO test connection timed out", extra=log_extra)
            return {
                "success": False,
                "message": "Connection timed out reaching SSO provider",
            }
        except httpx.ConnectError as e:
            logger.error(f"SSO test connection failed: {str(e)}", extra=log_extra)
            return {
                "success": False,
                "message": "Could not connect to SSO provider. Check network access.",
            }
        except Exception as e:
            logger.error(f"SSO test connection error: {str(e)}", extra=log_extra)
            return {"success": False, "message": f"Connection test failed: {str(e)}"}
