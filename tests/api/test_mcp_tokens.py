"""Creating, listing and revoking MCP tokens, and everything else that revokes them."""

# pylint: disable=redefined-outer-name,unused-argument

from datetime import datetime, timedelta

import pytest

from app.api.v1.endpoints import mcp_access
from app.core.config import settings
from app.core.utils.security import create_access_token
from app.mcp.instance import set_token_max_days
from app.crud.user import user as user_crud
from app.models.mcp import McpToken
from app.models.models import PatientShare
from app.services import mcp_token_service
from app.services.patient_management import PatientManagementService
from app.services.user_deletion_service import UserDeletionService
from tests.mcp.conftest import grant_access, issue_token, make_patient
from tests.utils.two_factor import enroll, make_user

TOKENS = "/api/v1/users/me/mcp/tokens"
PASSWORD = "testpassword123"  # test_user's


@pytest.fixture
def mcp_on(client, monkeypatch):
    monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", True)
    monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", True)


@pytest.fixture
def ready(mcp_on, db_session, test_user):
    """test_user allowed, MCP on, patient:read, with one patient."""
    grant_access(db_session, test_user)
    return make_patient(db_session, test_user)


@pytest.fixture
def events(monkeypatch):
    published = []
    monkeypatch.setattr(mcp_access, "publish_from_thread", published.append)
    return published


def _create(client, patient_ids, **extra):
    body = {
        "name": "Laptop",
        "patient_ids": patient_ids,
        "current_password": PASSWORD,
        **extra,
    }
    return client.post(TOKENS, json=body)


def _tokens(db_session, user):
    db_session.expire_all()
    return db_session.query(McpToken).filter(McpToken.user_id == user.id).all()


def _reasons(db_session, user):
    return sorted(t.revoked_reason or "active" for t in _tokens(db_session, user))


class TestCreate:
    def test_the_secret_is_shown_once_and_only_its_hash_stored(
        self, authenticated_client, db_session, test_user, ready, events
    ):
        response = _create(authenticated_client, [ready.id])
        assert response.status_code == 201
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        secret = body["secret"]
        assert secret.startswith("mkp_") and len(secret) > 40
        assert body["token"]["scopes"] == {"patient": "read"}
        assert body["token"]["patient_ids"] == [ready.id]
        assert body["token"]["token_prefix"] == secret[4:10]

        (token,) = _tokens(db_session, test_user)
        assert token.token_hash == mcp_token_service.hash_secret(secret)
        assert secret not in repr(token.__dict__)
        listed = authenticated_client.get(TOKENS).json()
        assert [t["id"] for t in listed] == [token.id]
        assert "secret" not in listed[0]
        assert [type(e).__name__ for e in events] == ["McpTokenCreatedEvent"]
        assert events[0].user_id == test_user.id

    @pytest.mark.parametrize(
        "extra",
        [{"current_password": None}, {"current_password": "wrong"}],
    )
    def test_needs_the_password(
        self, authenticated_client, db_session, test_user, ready, extra
    ):
        response = _create(authenticated_client, [ready.id], **extra)
        assert response.status_code == 400
        assert _tokens(db_session, test_user) == []

    def test_two_factor_users_also_need_a_code(
        self, authenticated_client, db_session, test_user, ready
    ):
        enroll(db_session, test_user)
        db_session.refresh(test_user)
        token = create_access_token(
            data={"sub": test_user.username, "sv": test_user.session_version}
        )
        authenticated_client.headers["Authorization"] = f"Bearer {token}"
        response = _create(authenticated_client, [ready.id])
        assert response.json()["error_code"] == "reauth_required"
        assert _tokens(db_session, test_user) == []

    def test_repeated_wrong_passwords_are_limited(self, authenticated_client, ready):
        statuses = [
            _create(authenticated_client, [ready.id], current_password="x").status_code
            for _ in range(12)
        ]
        assert 429 in statuses

    @pytest.mark.parametrize(
        "allowed, enabled", [(False, False), (True, False), (False, True)]
    )
    def test_refused_unless_allowed_and_switched_on(
        self, authenticated_client, db_session, test_user, ready, allowed, enabled
    ):
        grant_access(db_session, test_user, allowed=allowed, enabled=enabled)
        response = _create(authenticated_client, [ready.id])
        assert response.status_code == 409
        assert response.json()["error_code"] == "mcp_off"

    def test_refused_while_the_instance_is_off(
        self, authenticated_client, ready, monkeypatch
    ):
        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", False)
        response = _create(authenticated_client, [ready.id])
        assert response.status_code == 409
        assert response.json()["error_code"] == "mcp_instance_off"

    def test_a_token_must_grant_something(
        self, authenticated_client, db_session, test_user, ready
    ):
        grant_access(db_session, test_user, {})
        response = _create(authenticated_client, [ready.id])
        assert response.status_code == 400
        assert response.json()["error_code"] == "no_access"

    def test_scopes_wider_than_the_matrix_are_refused(
        self, authenticated_client, db_session, test_user, ready
    ):
        grant_access(db_session, test_user, {})
        response = _create(authenticated_client, [ready.id], scopes={"patient": "read"})
        assert response.json()["error_code"] == "scopes_exceed_access"

    def test_a_missing_and_another_users_patient_get_the_same_answer(
        self, authenticated_client, db_session, ready
    ):
        other = make_user(db_session, "someoneelse")
        theirs = make_patient(db_session, other, "Other")
        missing = _create(authenticated_client, [ready.id, 999999])
        foreign = _create(authenticated_client, [ready.id, theirs.id])
        assert missing.status_code == foreign.status_code == 400
        assert missing.json()["message"] == foreign.json()["message"]
        assert missing.json()["error_code"] == foreign.json()["error_code"]

    @pytest.mark.parametrize("level", ["view", "edit", "full"])
    def test_a_patient_shared_with_the_user_cannot_be_added(
        self, authenticated_client, db_session, test_user, ready, level
    ):
        owner = make_user(db_session, "owner")
        shared = make_patient(db_session, owner, "Shared")
        db_session.add(
            PatientShare(
                patient_id=shared.id,
                shared_by_user_id=owner.id,
                shared_with_user_id=test_user.id,
                permission_level=level,
            )
        )
        db_session.commit()
        response = _create(authenticated_client, [shared.id])
        assert response.json()["error_code"] == "patient_not_found"

    def test_several_patients_need_patient_read(
        self, authenticated_client, db_session, test_user, ready
    ):
        # A token can leave patient details out
        grant_access(db_session, test_user, {"patient": "read", "vitals": "read"})
        second = make_patient(db_session, test_user, "Second")

        without = _create(
            authenticated_client, [ready.id, second.id], scopes={"vitals": "read"}
        )
        assert without.status_code == 400
        assert without.json()["error_code"] == "patient_read_required"
        single = _create(authenticated_client, [ready.id], scopes={"vitals": "read"})
        assert single.status_code == 201
        assert _create(authenticated_client, [ready.id, second.id]).status_code == 201

    @pytest.mark.parametrize(
        "extra",
        [
            {"name": "x" * 101},
            {"name": "bad\x00name"},
            {"name": "bad\nname"},
            {"name": "   "},
            {"expires_in_days": 0},
            {"expires_in_days": "30"},
            {"patient_ids": []},
            {"patient_ids": ["1"]},
            {"unknown": True},
        ],
    )
    def test_invalid_requests(
        self, authenticated_client, db_session, test_user, ready, extra
    ):
        body = {
            "name": "Laptop",
            "patient_ids": [ready.id],
            "current_password": PASSWORD,
        }
        response = authenticated_client.post(TOKENS, json={**body, **extra})
        assert response.status_code == 422
        assert _tokens(db_session, test_user) == []

    def test_expiry_is_capped(self, authenticated_client, ready):
        response = _create(
            authenticated_client,
            [ready.id],
            expires_in_days=settings.MCP_TOKEN_MAX_DAYS + 1,
        )
        assert response.json()["error_code"] == "invalid_expiry"

    def test_a_token_lasts_one_day_unless_a_lifetime_is_chosen(
        self, authenticated_client, ready
    ):
        status = authenticated_client.get("/api/v1/users/me/mcp").json()
        assert status["default_token_days"] == 1

        response = _create(authenticated_client, [ready.id])
        assert response.status_code == 201
        created = response.json()["token"]
        lifetime = datetime.fromisoformat(
            created["expires_at"]
        ) - datetime.fromisoformat(created["created_at"])
        assert lifetime == timedelta(days=1)

    def test_at_most_twenty_active_tokens(
        self, authenticated_client, db_session, test_user, ready
    ):
        for n in range(mcp_token_service.MAX_ACTIVE_TOKENS):
            issue_token(db_session, test_user, [ready], name=f"t{n}")
        response = _create(authenticated_client, [ready.id])
        assert response.status_code == 409
        assert response.json()["error_code"] == "token_limit"


class TestRevoke:
    def test_revoke_own_token(self, authenticated_client, db_session, test_user, ready):
        token, _ = issue_token(db_session, test_user, [ready])
        assert authenticated_client.delete(f"{TOKENS}/{token.id}").status_code == 204
        assert _reasons(db_session, test_user) == ["user_revoked"]
        assert authenticated_client.get(TOKENS).json() == []
        assert authenticated_client.delete(f"{TOKENS}/{token.id}").status_code == 404

    def test_cannot_revoke_another_users_token(
        self, authenticated_client, db_session, ready
    ):
        other = make_user(db_session, "other")
        grant_access(db_session, other)
        theirs, _ = issue_token(db_session, other, [make_patient(db_session, other)])
        assert authenticated_client.delete(f"{TOKENS}/{theirs.id}").status_code == 404
        assert _reasons(db_session, other) == ["active"]


@pytest.mark.usefixtures("mcp_on")
class TestOtherRevocations:
    @pytest.fixture
    def token(self, db_session, test_user, ready):
        return issue_token(db_session, test_user, [ready])[0]

    def test_signing_out_other_devices_revokes_every_token(
        self, authenticated_client, db_session, test_user, token
    ):
        assert (
            authenticated_client.post(
                "/api/v1/users/me/sessions/revoke-others"
            ).status_code
            == 200
        )
        assert _reasons(db_session, test_user) == ["sessions_revoked"]

    @pytest.mark.parametrize(
        "flag, expected",
        [(None, "password_changed"), (True, "password_changed"), (False, "active")],
    )
    def test_change_password_honours_its_checkbox(
        self, authenticated_client, db_session, test_user, token, flag, expected
    ):
        body = {"currentPassword": PASSWORD, "newPassword": "newpassword123"}
        if flag is not None:
            body["revokeMcpTokens"] = flag
        response = authenticated_client.post("/api/v1/auth/change-password", json=body)
        assert response.status_code == 200
        assert _reasons(db_session, test_user) == [expected]

    def test_deactivation_revokes_and_reactivation_does_not_restore(
        self, db_session, test_user, token
    ):
        user_crud.update(db_session, db_obj=test_user, obj_in={"is_active": False})
        user_crud.update(db_session, db_obj=test_user, obj_in={"is_active": True})
        assert _reasons(db_session, test_user) == ["user_deactivated"]

    def test_deactivation_through_the_admin_editor_revokes(
        self, client, admin_token_headers, db_session, test_user, token
    ):
        response = client.put(
            f"/api/v1/admin/models/user/{test_user.id}",
            json={"is_active": False},
            headers=admin_token_headers,
        )
        assert response.status_code == 200
        assert _reasons(db_session, test_user) == ["user_deactivated"]

    def test_admin_password_reset_revokes(
        self, client, admin_token_headers, db_session, test_user, token
    ):
        response = client.post(
            f"/api/v1/admin/models/users/{test_user.id}/reset-password",
            json={"new_password": "newpassword123"},
            headers=admin_token_headers,
        )
        assert response.status_code == 200
        assert _reasons(db_session, test_user) == ["admin_password_reset"]

    @pytest.mark.parametrize(
        "query, expected",
        [("", "two_factor_reset"), ("?revoke_mcp_tokens=false", "active")],
    )
    def test_admin_two_factor_reset_revokes_unless_unticked(
        self, client, admin_token_headers, db_session, test_user, token, query, expected
    ):
        enroll(db_session, test_user)
        response = client.delete(
            f"/api/v1/admin/user-management/users/{test_user.id}/two-factor{query}",
            headers=admin_token_headers,
        )
        assert response.status_code == 204
        assert _reasons(db_session, test_user) == [expected]

    def test_deleting_a_tokens_last_patient_revokes_it(
        self, db_session, test_user, ready, token
    ):
        second = make_patient(db_session, test_user, "Second")
        both, _ = issue_token(db_session, test_user, [ready, second], name="both")
        PatientManagementService(db_session).delete_patient(test_user, ready.id)
        db_session.expire_all()
        assert db_session.get(McpToken, token.id).revoked_reason == "patient_deleted"
        survivor = db_session.get(McpToken, both.id)
        assert survivor.revoked_at is None
        assert [p.patient_id for p in survivor.patients] == [second.id]

    def test_transferring_a_patient_takes_it_off_the_old_owners_tokens(
        self, db_session, test_user, test_admin_user, ready, token
    ):
        second = make_patient(db_session, test_user, "Second")
        both, _ = issue_token(db_session, test_user, [ready, second], name="both")
        new_owner = make_user(db_session, "newowner")
        PatientManagementService(db_session).transfer_patient_ownership(
            patient_id=ready.id, new_owner=new_owner, admin_user=test_admin_user
        )
        db_session.expire_all()
        only = db_session.get(McpToken, token.id)
        assert only.revoked_reason == "patient_transferred"
        assert only.patients == []
        survivor = db_session.get(McpToken, both.id)
        assert survivor.revoked_at is None
        # Gone from the token, so the patient coming back would not return it
        assert [p.patient_id for p in survivor.patients] == [second.id]

    def test_deleting_the_account_deletes_its_mcp_rows(
        self, db_session, test_user, token, test_admin_user
    ):
        stats = UserDeletionService().delete_user_account(db_session, test_user.id)
        assert stats["deleted_records"]["mcp_tokens"] == 1
        assert stats["deleted_records"]["mcp_access"] == 1
        assert db_session.query(McpToken).count() == 0


@pytest.mark.usefixtures("mcp_on")
class TestAdminLifetimeLimit:
    @pytest.fixture(autouse=True)
    def limit(self, monkeypatch):
        """Call to set the admin's limit; restored after the test."""

        def set_limit(days):
            monkeypatch.setattr(settings, "MCP_TOKEN_MAX_DAYS", days)

        set_limit(365)
        return set_limit

    @pytest.fixture
    def old_token(self, db_session, test_user, ready):
        """Created 40 days ago with a 90-day lifetime: (token, secret)."""
        token, secret = issue_token(db_session, test_user, [ready])
        token.created_at = mcp_token_service.utcnow() - timedelta(days=40)
        token.expires_at = token.created_at + timedelta(days=90)
        db_session.commit()
        return token, secret

    def test_a_raised_limit_allows_lifetimes_over_a_year(
        self, authenticated_client, ready, limit
    ):
        limit(9125)
        response = _create(authenticated_client, [ready.id], expires_in_days=9125)
        assert response.status_code == 201
        assert response.json()["token"]["expires_at"].startswith("20")
        refused = _create(authenticated_client, [ready.id], expires_in_days=9126)
        assert refused.json()["error_code"] == "invalid_expiry"

    @staticmethod
    def _state(db_session, user, secret):
        """(why the token is refused, how many tokens count as active)"""
        reason = mcp_token_service.authenticate(db_session, secret, None).reason
        active = mcp_token_service.count_active_by_user(db_session, [user.id])
        return reason, active.get(user.id, 0)

    def test_a_token_expired_by_a_lower_limit_never_comes_back(
        self, authenticated_client, db_session, test_user, old_token
    ):
        token, secret = old_token
        assert self._state(db_session, test_user, secret) == (None, 1)

        set_token_max_days(db_session, 30)  # the token is 40 days old
        assert self._state(db_session, test_user, secret) == ("expired_token", 0)
        assert authenticated_client.get(TOKENS).json() == []

        set_token_max_days(db_session, 9125)
        assert self._state(db_session, test_user, secret) == ("expired_token", 0)
        assert authenticated_client.get(TOKENS).json() == []
        db_session.refresh(token)
        # It records when it stopped working, not a date 10 days before that
        assert token.expires_at.date() == mcp_token_service.utcnow().date()
        assert token.revoked_at is None

    def test_expiry_reached_under_a_lower_limit_survives_raising_it(
        self, authenticated_client, db_session, test_user, old_token
    ):
        token, secret = old_token
        set_token_max_days(db_session, 60)  # not expired yet
        # 25 days pass: 65 days old, past the limit but not its own 90 days
        token.created_at -= timedelta(days=25)
        token.expires_at -= timedelta(days=25)
        db_session.commit()
        ended = token.created_at + timedelta(days=60)

        set_token_max_days(db_session, 365)

        assert self._state(db_session, test_user, secret) == ("expired_token", 0)
        db_session.refresh(token)
        assert token.expires_at == ended

    def test_an_unexpired_token_follows_the_limit_both_ways(
        self, authenticated_client, db_session, old_token
    ):
        token, _ = old_token
        created = token.created_at

        def listed_expiry():
            (listed,) = authenticated_client.get(TOKENS).json()
            return datetime.fromisoformat(listed["expires_at"]).date()

        set_token_max_days(db_session, 60)
        assert listed_expiry() == (created + timedelta(days=60)).date()
        set_token_max_days(db_session, 9125)  # never past the token's own expiry
        assert listed_expiry() == (created + timedelta(days=90)).date()

    def test_ended_tokens_do_not_count_toward_the_twenty(
        self, authenticated_client, db_session, test_user, ready, limit
    ):
        for n in range(mcp_token_service.MAX_ACTIVE_TOKENS):
            token, _ = issue_token(db_session, test_user, [ready], name=f"t{n}")
            token.created_at = mcp_token_service.utcnow() - timedelta(days=40)
        db_session.commit()
        limit(30)
        assert _create(authenticated_client, [ready.id]).status_code == 201
