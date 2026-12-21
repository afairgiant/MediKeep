"""Linking an SSO identity to an existing account needs proof of that account.

Regression coverage for GHSA-wg5v-5jh3-xj22 / GHSA-2c29-mf49-vq87: an identity
provider user who could set an unverified email equal to a local account's email
got a conflict token, and resolve-conflict with action=link signed them in to that
account with no password and no second factor. These tests drive the real service
and endpoints against real User rows; only the provider's network calls are stubbed.
"""

from unittest.mock import patch

import pytest
from sqlalchemy import update

from app.api.v1.endpoints import sso as sso_endpoint
from app.auth.sso.base_provider import SSOUserInfo
from app.auth.sso.exceptions import SSOAuthenticationError
from app.auth.sso.providers import GitHubProvider, GoogleProvider, OIDCProvider
from app.core.config import settings
from app.core.http.auth_codes import AuthErrorCode
from app.crud.user import user as user_crud
from app.events.security_events import BackupCodeUsedEvent, TwoFactorFailuresEvent
from app.models.activity_log import ActionType, ActivityLog, LoginFailureReason
from app.models.models import User
from app.schemas.user import UserCreate
from app.services.login_throttle import login_throttle
from app.services import sso_service as sso_service_module
from app.services.sso_service import SSOService, _state_storage, _store_state_entry
from app.services import two_factor_service
from app.services.two_factor_service import mfa_verify_limiter
from tests.api.conftest import LOCAL_PASSWORD
from tests.utils.two_factor import code_at, enroll

ATTACKER_SUB = "idp-attacker-sub"
STATE = "state-link-proof"
RESOLVE_URL = "/api/v1/auth/sso/resolve-conflict"
CALLBACK_URL = "/api/v1/auth/sso/callback"


pytestmark = pytest.mark.usefixtures("clean_sso_state")

# Reached only when publish_from_thread runs in a worker thread of the app's loop
PUBLISHED = "app.core.events.bus._spawn_publish"


@pytest.fixture
def service():
    return SSOService()


@pytest.fixture
def local_user(make_sso_user) -> User:
    """A password account no provider identity has been linked to yet."""
    return make_sso_user(
        username="victim", auth_method="local", link_sso_identity=False
    )


def login_claiming(user: User, *, email_verified=False) -> SSOUserInfo:
    """A provider login by someone else that presents user's email."""
    return SSOUserInfo(
        sub=ATTACKER_SUB,
        email=user.email,
        name="Someone Else",
        email_verified=email_verified,
    )


def open_conflict(service, db_session, user: User, **kwargs) -> str:
    result = service._find_or_create_user(login_claiming(user, **kwargs), db_session)
    assert result["conflict"] is True
    return result["temp_token"]


def failed_sign_ins(db_session) -> list[ActivityLog]:
    db_session.expire_all()
    return (
        db_session.query(ActivityLog)
        .filter(ActivityLog.action == ActionType.LOGIN_FAILED)
        .order_by(ActivityLog.id)
        .all()
    )


def assert_unlinked(db_session, user: User) -> None:
    db_session.refresh(user)
    assert user.external_id is None
    assert user.auth_method == "local"
    assert user.sso_linking_preference in (None, "always_ask")


class TestConflictLinkNeedsThePassword:
    def test_link_without_a_password_is_refused(self, service, db_session, local_user):
        token = open_conflict(service, db_session, local_user)

        with pytest.raises(SSOAuthenticationError) as raised:
            service.resolve_account_conflict(token, "link", "auto_link", db_session)

        assert raised.value.error_code == AuthErrorCode.INVALID_CREDENTIALS
        assert_unlinked(db_session, local_user)

    def test_wrong_password_is_refused_and_keeps_the_token(
        self, service, db_session, local_user
    ):
        token = open_conflict(service, db_session, local_user)

        with pytest.raises(SSOAuthenticationError) as raised:
            service.resolve_account_conflict(
                token, "link", "auto_link", db_session, password="not-the-password"
            )

        assert raised.value.error_code == AuthErrorCode.INVALID_CREDENTIALS
        assert f"sso_conflict_{token}" in _state_storage
        assert_unlinked(db_session, local_user)

    def test_correct_password_links_and_saves_the_preference(
        self, service, db_session, local_user
    ):
        token = open_conflict(service, db_session, local_user)

        result = service.resolve_account_conflict(
            token, "link", "auto_link", db_session, password=LOCAL_PASSWORD
        )
        db_session.refresh(local_user)

        assert result["user"].id == local_user.id
        assert local_user.external_id == ATTACKER_SUB
        assert local_user.auth_method == "hybrid"
        assert local_user.sso_linking_preference == "auto_link"
        assert f"sso_conflict_{token}" not in _state_storage

    def test_create_separate_does_not_touch_the_existing_account(
        self, service, db_session, local_user
    ):
        token = open_conflict(service, db_session, local_user)

        with patch.object(
            service, "_create_new_separate_user", return_value={"user": None}
        ):
            service.resolve_account_conflict(
                token, "create_separate", "create_separate", db_session
            )

        assert_unlinked(db_session, local_user)

    def test_conflict_token_names_the_account_by_id(
        self, service, db_session, local_user
    ):
        token = open_conflict(service, db_session, local_user)

        assert service.conflict_account_id(token) == local_user.id
        assert service.conflict_account_id("never-issued") is None


class TestConflictLinkWithTwoFactor:
    def test_password_alone_asks_for_the_code(self, service, db_session, local_user):
        enroll(db_session, local_user)
        token = open_conflict(service, db_session, local_user)

        with pytest.raises(SSOAuthenticationError) as raised:
            service.resolve_account_conflict(
                token, "link", "auto_link", db_session, password=LOCAL_PASSWORD
            )

        assert raised.value.error_code == AuthErrorCode.SSO_LINK_CODE_REQUIRED
        assert f"sso_conflict_{token}" in _state_storage
        assert_unlinked(db_session, local_user)

    def test_password_and_code_link_the_account(self, service, db_session, local_user):
        secret, _ = enroll(db_session, local_user)
        token = open_conflict(service, db_session, local_user)

        result = service.resolve_account_conflict(
            token,
            "link",
            "auto_link",
            db_session,
            password=LOCAL_PASSWORD,
            code=code_at(secret),
        )

        assert result["user"].id == local_user.id

    def test_wrong_code_is_refused_and_counted(self, service, db_session, local_user):
        enroll(db_session, local_user)
        token = open_conflict(service, db_session, local_user)
        before = mfa_verify_limiter.get_remaining_requests(local_user.id)

        with pytest.raises(SSOAuthenticationError) as raised:
            service.resolve_account_conflict(
                token,
                "link",
                "auto_link",
                db_session,
                password=LOCAL_PASSWORD,
                code="000000",
            )

        assert raised.value.error_code == AuthErrorCode.MFA_CODE_INVALID
        assert mfa_verify_limiter.get_remaining_requests(local_user.id) == before - 1
        assert_unlinked(db_session, local_user)

    def test_backup_code_is_not_spent_when_the_link_write_fails(
        self, service, db_session, local_user
    ):
        _, backup_codes = enroll(db_session, local_user)
        token = open_conflict(service, db_session, local_user)
        before = two_factor_service.backup_codes_remaining(db_session, local_user)

        with patch.object(
            service, "_link_existing_user", side_effect=RuntimeError("write failed")
        ):
            with pytest.raises(RuntimeError):
                service.resolve_account_conflict(
                    token,
                    "link",
                    "auto_link",
                    db_session,
                    password=LOCAL_PASSWORD,
                    code=backup_codes[0],
                )
        db_session.rollback()

        assert (
            two_factor_service.backup_codes_remaining(db_session, local_user) == before
        )
        assert f"sso_conflict_{token}" in _state_storage

    def test_token_is_held_while_the_link_runs_and_a_sweep_cannot_fail_it(
        self, service, db_session, local_user
    ):
        token = open_conflict(service, db_session, local_user)
        key = f"sso_conflict_{token}"
        real_link = service._link_existing_user
        seen = []

        def link_during_a_sweep(*args):
            seen.append(key in _state_storage)
            _state_storage.pop(key, None)
            return real_link(*args)

        with patch.object(
            service, "_link_existing_user", side_effect=link_during_a_sweep
        ):
            result = service.resolve_account_conflict(
                token, "link", "auto_link", db_session, password=LOCAL_PASSWORD
            )

        assert seen == [False]
        assert result["user"].id == local_user.id
        assert key not in _state_storage

    def test_lock_sees_a_deactivation_the_session_has_not(
        self, service, db_session, local_user
    ):
        token = open_conflict(service, db_session, local_user)
        assert local_user.is_active is True
        # Written past the session, as another request's commit would be
        db_session.execute(
            update(User)
            .where(User.id == local_user.id)
            .values(is_active=False)
            .execution_options(synchronize_session=False)
        )

        with pytest.raises(SSOAuthenticationError) as raised:
            service.resolve_account_conflict(
                token, "link", "auto_link", db_session, password=LOCAL_PASSWORD
            )

        assert raised.value.error_code == AuthErrorCode.ACCOUNT_DEACTIVATED
        db_session.refresh(local_user)
        assert local_user.external_id is None

    def test_deactivated_account_is_refused_before_the_code(
        self, service, db_session, local_user
    ):
        _, backup_codes = enroll(db_session, local_user)
        token = open_conflict(service, db_session, local_user)
        local_user.is_active = False
        db_session.commit()
        before = two_factor_service.backup_codes_remaining(db_session, local_user)

        with pytest.raises(SSOAuthenticationError) as raised:
            service.resolve_account_conflict(
                token,
                "link",
                "auto_link",
                db_session,
                password=LOCAL_PASSWORD,
                code=backup_codes[0],
            )

        assert raised.value.error_code == AuthErrorCode.ACCOUNT_DEACTIVATED
        assert (
            two_factor_service.backup_codes_remaining(db_session, local_user) == before
        )
        db_session.refresh(local_user)
        assert local_user.external_id is None

    def test_wrong_password_does_not_reveal_two_factor(
        self, service, db_session, local_user
    ):
        enroll(db_session, local_user)
        token = open_conflict(service, db_session, local_user)

        with pytest.raises(SSOAuthenticationError) as raised:
            service.resolve_account_conflict(
                token, "link", "auto_link", db_session, password="wrong"
            )

        assert raised.value.error_code == AuthErrorCode.INVALID_CREDENTIALS


class TestProviderSwitchKeepsTheOldLink:
    """A changed SSO_PROVIDER_TYPE leaves old links in place until a new one is allowed."""

    @pytest.fixture(autouse=True)
    def switched_provider(self, monkeypatch):
        # make_sso_user links its accounts to "google"
        monkeypatch.setattr(settings, "SSO_PROVIDER_TYPE", "oidc")

    def test_sso_only_account_needs_an_admin_and_keeps_its_link(
        self, service, db_session, make_sso_user, monkeypatch
    ):
        user = make_sso_user(username="ssoonly", auth_method="sso")

        with pytest.raises(SSOAuthenticationError) as raised:
            service._find_or_create_user(login_claiming(user), db_session)

        assert raised.value.error_code == AuthErrorCode.SSO_LINK_NEEDS_ADMIN
        db_session.refresh(user)
        assert (user.external_id, user.sso_provider) == ("external-ssoonly", "google")
        assert user.auth_method == "sso"

        # Switching the provider back restores sign-in by subject
        monkeypatch.setattr(settings, "SSO_PROVIDER_TYPE", "google")
        back = SSOUserInfo(sub="external-ssoonly", email=user.email, name="Owner")
        assert service._find_or_create_user(back, db_session)["user"].id == user.id

    def test_verified_email_moves_an_sso_only_account_to_the_new_provider(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(username="ssomoved", auth_method="sso")

        result = service._find_or_create_user(
            login_claiming(user, email_verified=True), db_session
        )

        assert result["user"].id == user.id
        db_session.refresh(user)
        assert (user.external_id, user.sso_provider) == (ATTACKER_SUB, "oidc")
        assert user.auth_method == "sso"
        assert user.account_linked_at is not None

    def test_verified_email_leaves_a_deactivated_account_link_alone(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(
            username="ssosuspended", auth_method="sso", is_active=False
        )

        result = service._find_or_create_user(
            login_claiming(user, email_verified=True), db_session
        )

        assert result["user"].id == user.id
        db_session.refresh(user)
        assert (user.external_id, user.sso_provider) == (
            "external-ssosuspended",
            "google",
        )

    def test_callback_sees_a_deactivation_the_session_has_not(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(username="ssoraced", auth_method="sso")
        assert user.is_active is True
        # Written past the session, as another request's commit would be
        db_session.execute(
            update(User)
            .where(User.id == user.id)
            .values(is_active=False)
            .execution_options(synchronize_session=False)
        )

        service._find_or_create_user(
            login_claiming(user, email_verified=True), db_session
        )

        db_session.refresh(user)
        assert (user.external_id, user.sso_provider) == ("external-ssoraced", "google")

    def test_an_email_changed_after_the_lookup_does_not_link(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(username="emailmoved", auth_method="sso")
        login = login_claiming(user, email_verified=True)
        real_lock = sso_service_module._locked_user

        def change_email_then_lock(db, *criteria):
            # Committed by another request while this one waited for the lock
            db.execute(
                update(User)
                .where(User.id == user.id)
                .values(email="moved@example.com")
                .execution_options(synchronize_session=False)
            )
            return real_lock(db, *criteria)

        with patch.object(
            sso_service_module, "_locked_user", side_effect=change_email_then_lock
        ), patch.object(settings, "ALLOW_USER_REGISTRATION", True), patch.object(
            user_crud, "create_from_sso"
        ) as create_from_sso:
            service._find_or_create_user(login, db_session)

        create_from_sso.assert_called_once()
        db_session.refresh(user)
        assert (user.external_id, user.sso_provider) == (
            "external-emailmoved",
            "google",
        )

    def test_a_mixed_case_callback_email_finds_the_account(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(username="casedlink", auth_method="hybrid")
        assert user.email == user.email.lower()
        login = login_claiming(user)
        login.email = user.email.upper()

        result = service._find_or_create_user(login, db_session)

        assert result["conflict"] is True
        assert result["existing_user_info"]["username"] == "casedlink"

    def test_a_local_account_with_stray_link_fields_is_not_moved_by_a_verified_email(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(username="strayfields", auth_method="local")
        assert user.external_id and user.sso_provider

        result = service._find_or_create_user(
            login_claiming(user, email_verified=True), db_session
        )

        assert result["conflict"] is True
        db_session.refresh(user)
        assert user.auth_method == "local"
        assert user.external_id == "external-strayfields"

    def test_a_link_prompt_releases_the_row_lock(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(username="promptlock", auth_method="hybrid")

        result = service._find_or_create_user(login_claiming(user), db_session)

        assert result["conflict"] is True
        assert not db_session.in_transaction()

    def test_a_needs_admin_refusal_releases_the_row_lock(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(username="adminlock", auth_method="sso")

        with pytest.raises(SSOAuthenticationError) as refused:
            service._find_or_create_user(login_claiming(user), db_session)

        assert refused.value.error_code == AuthErrorCode.SSO_LINK_NEEDS_ADMIN
        assert not db_session.in_transaction()

    def test_an_inactive_match_releases_the_row_lock(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(
            username="inactivelock", auth_method="sso", is_active=False
        )

        result = service._find_or_create_user(
            login_claiming(user, email_verified=True), db_session
        )

        assert not db_session.in_transaction()
        # Reloaded after the rollback, without a lock
        assert result["user"].is_active is False

    def test_a_subject_without_a_provider_is_not_moved_by_a_verified_email(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(username="halflinked", auth_method="hybrid")
        user.sso_provider = None
        db_session.commit()

        result = service._find_or_create_user(
            login_claiming(user, email_verified=True), db_session
        )

        assert result["conflict"] is True
        db_session.refresh(user)
        assert user.external_id == "external-halflinked"

    def test_hybrid_account_keeps_its_link_until_the_password_proves_a_new_one(
        self, service, db_session, make_sso_user
    ):
        user = make_sso_user(username="hybridswitch", auth_method="hybrid")
        before = user.account_linked_at

        token = open_conflict(service, db_session, user)
        db_session.refresh(user)
        assert user.external_id == "external-hybridswitch"

        service.resolve_account_conflict(
            token, "link", "always_ask", db_session, password=LOCAL_PASSWORD
        )
        db_session.refresh(user)
        assert (user.external_id, user.sso_provider) == (ATTACKER_SUB, "oidc")
        assert user.auth_method == "hybrid"
        assert user.account_linked_at is not None
        assert user.account_linked_at != before


class TestAutoLinkNeedsAVerifiedEmail:
    @pytest.fixture
    def auto_link_user(self, db_session, local_user) -> User:
        local_user.sso_linking_preference = "auto_link"
        db_session.commit()
        return local_user

    def test_verified_email_links_without_a_prompt(
        self, service, db_session, auto_link_user
    ):
        result = service._find_or_create_user(
            login_claiming(auto_link_user, email_verified=True), db_session
        )

        assert result["user"].id == auto_link_user.id

    @pytest.mark.parametrize("email_verified", [False, None])
    def test_unverified_email_gets_the_password_prompt(
        self, service, db_session, auto_link_user, email_verified
    ):
        result = service._find_or_create_user(
            login_claiming(auto_link_user, email_verified=email_verified), db_session
        )
        db_session.refresh(auto_link_user)

        assert result["conflict"] is True
        assert auto_link_user.external_id is None


class TestAdvisoryReproduction:
    """GHSA-wg5v attack A end to end: callback, then resolve-conflict, over HTTP."""

    @pytest.fixture
    def attacker_at_the_provider(self, monkeypatch, local_user):
        claimed = login_claiming(local_user)

        class StubProvider:
            async def exchange_code_for_token(self, code):
                return {"access_token": "stub-access-token"}

            async def get_user_info(self, access_token):
                return claimed

        monkeypatch.setattr(
            "app.services.sso_service.create_sso_provider", lambda: StubProvider()
        )
        monkeypatch.setattr(settings, "SSO_ENABLED", True)
        _store_state_entry(STATE, {"return_url": None})

    def conflict_token(self, client) -> str:
        client.cookies.clear()
        response = client.post(CALLBACK_URL, json={"code": "any", "state": STATE})
        assert response.status_code == 200
        assert response.json()["conflict"] is True
        return response.json()["temp_token"]

    def test_link_without_the_password_gets_no_session(
        self, client, db_session, local_user, attacker_at_the_provider
    ):
        token = self.conflict_token(client)

        response = client.post(
            RESOLVE_URL,
            json={"temp_token": token, "action": "link", "preference": "auto_link"},
        )

        assert response.status_code == 400
        assert response.headers["X-Error-Code"] == AuthErrorCode.INVALID_CREDENTIALS
        assert "access_token" not in response.json()
        assert settings.AUTH_COOKIE_NAME not in response.cookies
        assert_unlinked(db_session, local_user)

    def test_two_factor_account_without_a_code_gets_no_session(
        self, client, db_session, local_user, attacker_at_the_provider
    ):
        enroll(db_session, local_user)
        token = self.conflict_token(client)

        response = client.post(
            RESOLVE_URL,
            json={
                "temp_token": token,
                "action": "link",
                "preference": "auto_link",
                "password": LOCAL_PASSWORD,
            },
        )

        assert response.status_code == 400
        assert response.headers["X-Error-Code"] == AuthErrorCode.SSO_LINK_CODE_REQUIRED
        assert settings.AUTH_COOKIE_NAME not in response.cookies
        assert_unlinked(db_session, local_user)

    def test_the_owner_with_the_password_signs_in(
        self, client, db_session, local_user, attacker_at_the_provider
    ):
        token = self.conflict_token(client)

        response = client.post(
            RESOLVE_URL,
            json={
                "temp_token": token,
                "action": "link",
                "preference": "auto_link",
                "password": LOCAL_PASSWORD,
            },
        )

        assert response.status_code == 200
        assert response.json()["user"]["id"] == local_user.id

    def test_wrong_passwords_are_throttled(
        self,
        client,
        db_session,
        local_user,
        attacker_at_the_provider,
        limiter_ceiling,
    ):
        limiter_ceiling(login_throttle.by_username, 1)
        token = self.conflict_token(client)
        body = {
            "temp_token": token,
            "action": "link",
            "preference": "auto_link",
            "password": "guess-one",
        }

        first = client.post(RESOLVE_URL, json=body)
        second = client.post(RESOLVE_URL, json={**body, "password": LOCAL_PASSWORD})

        assert first.status_code == 400
        assert second.status_code == 429
        assert_unlinked(db_session, local_user)

    def test_wrong_password_after_a_rename_charges_the_renamed_account(
        self,
        client,
        db_session,
        local_user,
        attacker_at_the_provider,
        limiter_ceiling,
    ):
        limiter_ceiling(login_throttle.by_username, 1)
        token = self.conflict_token(client)
        local_user.username = "victim2"
        db_session.commit()
        # Someone else now holds the name the token was issued under
        newcomer = user_crud.create(
            db_session,
            obj_in=UserCreate(
                username="victim",
                email="newcomer@example.com",
                password=LOCAL_PASSWORD,
                full_name="Newcomer",
                role="user",
            ),
        )

        response = client.post(
            RESOLVE_URL,
            json={
                "temp_token": token,
                "action": "link",
                "preference": "auto_link",
                "password": "guess",
            },
        )

        assert response.status_code == 400
        assert {row.user_id for row in failed_sign_ins(db_session)} == {local_user.id}
        client.cookies.clear()
        newcomer_login = client.post(
            "/api/v1/auth/login",
            data={"username": newcomer.username, "password": LOCAL_PASSWORD},
        )
        assert newcomer_login.status_code == 200

    def test_link_is_refused_when_the_token_lookup_misses(
        self, client, db_session, local_user, attacker_at_the_provider
    ):
        token = self.conflict_token(client)

        # The window where another request held the token, then put it back
        with patch.object(
            sso_endpoint.sso_service, "conflict_account_id", return_value=None
        ):
            response = client.post(
                RESOLVE_URL,
                json={
                    "temp_token": token,
                    "action": "link",
                    "preference": "auto_link",
                    "password": "guess",
                },
            )

        assert response.status_code == 400
        assert (
            response.headers["X-Error-Code"] == AuthErrorCode.SSO_CONFLICT_TOKEN_INVALID
        )
        assert failed_sign_ins(db_session) == []
        assert f"sso_conflict_{token}" in _state_storage

    def test_wrong_code_is_recorded_on_the_account_after_a_rename(
        self, client, db_session, local_user, attacker_at_the_provider
    ):
        enroll(db_session, local_user)
        token = self.conflict_token(client)
        local_user.username = "renamed"
        db_session.commit()

        response = client.post(
            RESOLVE_URL,
            json={
                "temp_token": token,
                "action": "link",
                "preference": "auto_link",
                "password": LOCAL_PASSWORD,
                "code": "000000",
            },
        )

        assert response.status_code == 400
        assert response.headers["X-Error-Code"] == AuthErrorCode.MFA_CODE_INVALID
        [row] = failed_sign_ins(db_session)
        assert row.user_id == local_user.id

    def test_unreadable_authenticator_secret_asks_for_a_backup_code(
        self, client, db_session, local_user, attacker_at_the_provider
    ):
        secret, backup_codes = enroll(db_session, local_user)
        token = self.conflict_token(client)
        before = mfa_verify_limiter.get_remaining_requests(local_user.id)
        body = {
            "temp_token": token,
            "action": "link",
            "preference": "auto_link",
            "password": LOCAL_PASSWORD,
        }

        with patch(
            "app.services.two_factor_service._decrypt_secret",
            side_effect=two_factor_service.TotpSecretUnavailable(),
        ):
            refused = client.post(RESOLVE_URL, json={**body, "code": code_at(secret)})
            linked = client.post(RESOLVE_URL, json={**body, "code": backup_codes[0]})

        assert refused.status_code == 400
        assert refused.headers["X-Error-Code"] == AuthErrorCode.MFA_SECRET_UNAVAILABLE
        assert failed_sign_ins(db_session) == []
        assert mfa_verify_limiter.get_remaining_requests(local_user.id) == before
        assert linked.status_code == 200

    def test_wrong_codes_are_recorded_and_a_lock_alerts_the_owner(
        self,
        client,
        db_session,
        local_user,
        attacker_at_the_provider,
        limiter_ceiling,
    ):
        enroll(db_session, local_user)
        limiter_ceiling(mfa_verify_limiter, 2)
        token = self.conflict_token(client)
        body = {
            "temp_token": token,
            "action": "link",
            "preference": "auto_link",
            "password": LOCAL_PASSWORD,
            "code": "000000",
        }

        with patch(PUBLISHED) as publish:
            for _ in range(2):
                assert client.post(RESOLVE_URL, json=body).status_code == 400

        rows = failed_sign_ins(db_session)
        assert [row.failure_reason for row in rows] == [
            LoginFailureReason.WRONG_CODE,
            LoginFailureReason.WRONG_CODE,
            LoginFailureReason.LOCKED,
        ]
        assert {row.user_id for row in rows} == {local_user.id}
        assert rows[0].event_metadata["method"] == "sso"
        [alert] = [call.args[0] for call in publish.call_args_list]
        assert isinstance(alert, TwoFactorFailuresEvent)
        assert alert.user_id == local_user.id
        assert_unlinked(db_session, local_user)

    def test_linking_with_a_backup_code_alerts_the_owner(
        self, client, db_session, local_user, attacker_at_the_provider
    ):
        _, backup_codes = enroll(db_session, local_user)
        token = self.conflict_token(client)

        with patch(PUBLISHED) as publish:
            response = client.post(
                RESOLVE_URL,
                json={
                    "temp_token": token,
                    "action": "link",
                    "preference": "auto_link",
                    "password": LOCAL_PASSWORD,
                    "code": backup_codes[0],
                },
            )

        assert response.status_code == 200
        [event] = [call.args[0] for call in publish.call_args_list]
        assert isinstance(event, BackupCodeUsedEvent)
        assert event.user_id == local_user.id
        assert event.codes_remaining == len(backup_codes) - 1


class TestProvidersReportEmailVerification:
    @pytest.fixture
    def oidc(self, monkeypatch):
        monkeypatch.setattr(OIDCProvider, "_discover_endpoints", lambda self: None)
        return OIDCProvider("id", "secret", "https://app/cb", "https://idp.example")

    @pytest.mark.parametrize(
        "claim,expected",
        [(True, True), ("true", True), (False, False), ("false", False), (None, False)],
    )
    def test_oidc_reads_email_verified(self, oidc, claim, expected):
        raw = {"sub": "s", "email": "a@example.com"}
        if claim is not None:
            raw["email_verified"] = claim

        assert oidc.format_user_info(raw).email_verified is expected

    def test_oidc_claim_does_not_vouch_for_a_fallback_field(self, oidc):
        info = oidc.format_user_info(
            {"sub": "s", "upn": "a@example.com", "email_verified": True}
        )

        assert info.email == "a@example.com"
        assert info.email_verified is False

    @pytest.mark.parametrize("claim,expected", [(True, True), (False, False)])
    def test_google_reads_verified_email(self, claim, expected):
        info = GoogleProvider("id", "secret", "https://app/cb").format_user_info(
            {"id": "1", "email": "a@example.com", "verified_email": claim}
        )

        assert info.email_verified is expected

    def test_github_email_counts_as_verified(self):
        info = GitHubProvider("id", "secret", "https://app/cb").format_user_info(
            {"id": 1, "login": "octo", "email": "octo@example.com"}
        )

        assert info.email_verified is True

    @staticmethod
    async def github_email_for(monkeypatch, emails) -> str:
        """The email GitHubProvider picks when /user/emails returns emails."""

        class Response:
            def __init__(self, payload):
                self.status_code = 200
                self._payload = payload

            def raise_for_status(self):
                return None

            def json(self):
                return self._payload

        class Client:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def get(self, url, headers=None):
                if url.endswith("/user/emails"):
                    return Response(emails)
                return Response({"id": 1, "login": "octo", "email": None})

        monkeypatch.setattr("httpx.AsyncClient", Client)
        info = await GitHubProvider("id", "secret", "https://app/cb").get_user_info(
            "token"
        )
        return info.email

    @pytest.mark.asyncio
    async def test_github_skips_an_unverified_primary_address(self, monkeypatch):
        email = await self.github_email_for(
            monkeypatch,
            [
                {"email": "taken@example.com", "primary": True},
                {"email": "mine@example.com", "verified": True},
            ],
        )

        assert email == "mine@example.com"

    @pytest.mark.asyncio
    async def test_github_prefers_the_verified_primary(self, monkeypatch):
        email = await self.github_email_for(
            monkeypatch,
            [
                {"email": "other@example.com", "verified": True},
                {"email": "main@example.com", "verified": True, "primary": True},
            ],
        )

        assert email == "main@example.com"

    @pytest.mark.asyncio
    async def test_github_picks_a_verified_address_the_allowlist_accepts(
        self, monkeypatch
    ):
        monkeypatch.setattr(settings, "SSO_ALLOWED_DOMAINS", ["Allowed.org"])

        email = await self.github_email_for(
            monkeypatch,
            [
                {"email": "unverified@allowed.org", "primary": True},
                {"email": "elsewhere@other.com", "verified": True},
                {"email": "work@allowed.org", "verified": True},
            ],
        )

        assert email == "work@allowed.org"
