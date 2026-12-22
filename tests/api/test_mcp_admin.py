"""Admin MCP API, the features endpoint and the startup sync."""

import pytest

from app.api.v1.admin import mcp as admin_mcp
from app.core.config import settings
from app.crud.system_setting import system_setting
from app.mcp.instance import (
    INSTANCE_SETTING_KEY,
    TOKEN_MAX_DAYS_SETTING_KEY,
    load_instance_state,
)
from app.mcp.lifecycle import KILL_SWITCH_PENDING_KEY
from app.models.activity_log import ActivityLog
from app.models.mcp import McpToken, McpUserAccess
from app.models.models import Patient
from app.services import mcp_access_service
from tests.mcp.conftest import grant_access, issue_token, make_patient
from tests.utils.two_factor import make_user

STATUS_URL = "/api/v1/admin/mcp"
INSTANCE_URL = "/api/v1/admin/mcp/instance"


@pytest.fixture
def feature_on(monkeypatch):
    monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", True)
    monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", False)


class TestFlagOff:
    def test_every_caller_gets_the_same_404(
        self, client, user_token_headers, admin_token_headers, monkeypatch
    ):
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", False)
        for headers in ({}, user_token_headers, admin_token_headers):
            get = client.get(STATUS_URL, headers=headers)
            put = client.put(INSTANCE_URL, json={"enabled": True}, headers=headers)
            assert get.status_code == put.status_code == 404
            assert get.json() == put.json()
        assert settings.MCP_INSTANCE_ENABLED is False


@pytest.mark.usefixtures("feature_on")
class TestAccess:
    def test_unauthenticated_is_401(self, client):
        assert client.get(STATUS_URL).status_code == 401
        assert client.put(INSTANCE_URL, json={"enabled": True}).status_code == 401

    def test_regular_user_is_403(self, authenticated_client):
        assert authenticated_client.get(STATUS_URL).status_code == 403
        response = authenticated_client.put(INSTANCE_URL, json={"enabled": True})
        assert response.status_code == 403
        assert settings.MCP_INSTANCE_ENABLED is False


@pytest.mark.usefixtures("feature_on")
class TestInstanceSwitch:
    def test_status_defaults_to_off(self, admin_client):
        response = admin_client.get(STATUS_URL)
        assert response.status_code == 200
        assert response.json() == {
            "instance_enabled": False,
            "token_max_days": 365,
            "token_max_days_limit": 9125,
        }

    def test_toggle_persists_and_applies_immediately(
        self,
        admin_client,
        db_session,
        monkeypatch,
    ):
        events = []
        monkeypatch.setattr(
            admin_mcp, "log_security_event", lambda *a, **kw: events.append((a[1], kw))
        )

        on = admin_client.put(INSTANCE_URL, json={"enabled": True})
        assert on.status_code == 200
        assert on.json()["instance_enabled"] is True
        assert settings.MCP_INSTANCE_ENABLED is True
        assert system_setting.get_setting(db_session, INSTANCE_SETTING_KEY) == "true"

        off = admin_client.put(INSTANCE_URL, json={"enabled": False})
        assert off.json()["instance_enabled"] is False
        assert system_setting.get_setting(db_session, INSTANCE_SETTING_KEY) == "false"

        assert [name for name, _ in events] == ["mcp_instance_toggled"] * 2
        assert [kw["enabled"] for _, kw in events] == [True, False]

    def test_turning_on_first_applies_a_pending_kill_switch(
        self, admin_client, db_session, holder, admin_events, monkeypatch
    ):
        # A startup with the flag off could not finish revoking; the flag is on again
        user, _ = holder
        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", False)
        system_setting.set_setting(db_session, KILL_SWITCH_PENDING_KEY, "true")

        assert admin_client.put(INSTANCE_URL, json={"enabled": True}).status_code == 200

        assert _token_reasons(db_session, user) == ["feature_disabled"]
        assert system_setting.get_setting(db_session, KILL_SWITCH_PENDING_KEY) is None
        assert settings.MCP_INSTANCE_ENABLED is True
        assert [(e.user_id, e.reason) for e in admin_events] == [
            (user.id, "feature_disabled")
        ]

    def test_turning_on_stays_off_if_the_pending_kill_switch_fails(
        self, admin_client, db_session, holder, monkeypatch
    ):
        def broken(_db):
            raise RuntimeError("database went away")

        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", False)
        monkeypatch.setattr(admin_mcp, "apply_pending_kill_switch", broken)
        system_setting.set_setting(db_session, KILL_SWITCH_PENDING_KEY, "true")

        assert admin_client.put(INSTANCE_URL, json={"enabled": True}).status_code == 500

        assert settings.MCP_INSTANCE_ENABLED is False
        assert system_setting.get_setting(db_session, INSTANCE_SETTING_KEY) != "true"
        assert system_setting.get_setting(db_session, KILL_SWITCH_PENDING_KEY) == "true"

    @pytest.mark.parametrize(
        "body",
        [{"enabled": "true"}, {"enabled": 1}, {}, {"enabled": True, "extra": 1}, []],
    )
    def test_invalid_body_is_rejected(self, admin_client, body):
        response = admin_client.put(INSTANCE_URL, json=body)
        assert response.status_code == 422
        assert settings.MCP_INSTANCE_ENABLED is False

    def test_not_exposed_by_generic_admin_settings(self, admin_client):
        listed = admin_client.get("/api/v1/admin/settings").json()["settings"]
        assert INSTANCE_SETTING_KEY not in listed
        response = admin_client.patch(
            "/api/v1/admin/settings", json={"changes": {INSTANCE_SETTING_KEY: True}}
        )
        assert response.status_code == 400
        assert settings.MCP_INSTANCE_ENABLED is False


class TestFeatureFlagsEndpoint:
    def test_requires_authentication(self, client):
        assert client.get("/api/v1/features").status_code == 401

    @pytest.mark.parametrize("flag", [True, False])
    def test_reports_the_flag(self, authenticated_client, monkeypatch, flag):
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", flag)
        response = authenticated_client.get("/api/v1/features")
        assert response.status_code == 200
        assert response.json() == {"mcp": flag}


class TestStartupSync:
    @pytest.mark.parametrize(
        "flag, stored, expected_setting, expected_stored",
        [
            # Flag off: off in this process, the stored value untouched (the kill
            # switch turns it off at startup, and a restore keeps the backup's)
            (False, "true", False, "true"),
            (False, "false", False, "false"),
            (False, None, False, None),  # nothing stored: nothing written
            (True, "true", True, "true"),
            (True, "false", False, "false"),
            (True, None, False, None),
            (True, "garbage", False, "garbage"),
        ],
    )
    def test_sync(
        self, db_session, monkeypatch, flag, stored, expected_setting, expected_stored
    ):
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", flag)
        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", not expected_setting)
        if stored is not None:
            system_setting.set_setting(db_session, INSTANCE_SETTING_KEY, stored)

        load_instance_state(db_session)

        assert settings.MCP_INSTANCE_ENABLED is expected_setting
        assert (
            system_setting.get_setting(db_session, INSTANCE_SETTING_KEY)
            == expected_stored
        )


# ---------------------------------------------------------------------------
# Phase 2: users' MCP access
# ---------------------------------------------------------------------------

USERS_URL = "/api/v1/admin/mcp/users"


@pytest.fixture
def mcp_running(client, monkeypatch):
    """Flag and instance on, set after the app started."""
    monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", True)
    monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", True)


@pytest.fixture
def admin_events(monkeypatch):
    published = []
    monkeypatch.setattr(admin_mcp, "publish_from_thread", published.append)
    return published


@pytest.fixture
def holder(db_session, test_user, mcp_running):
    """test_user, allowed and on, holding one active token."""
    grant_access(db_session, test_user)
    token, _ = issue_token(db_session, test_user, [make_patient(db_session, test_user)])
    return test_user, token


def _access(db_session, user):
    db_session.expire_all()
    return (
        db_session.query(McpUserAccess).filter(McpUserAccess.user_id == user.id).first()
    )


def _token_reasons(db_session, user):
    db_session.expire_all()
    return sorted(
        t.revoked_reason or "active"
        for t in db_session.query(McpToken).filter(McpToken.user_id == user.id)
    )


class TestUserRoutesAccess:
    ROUTES = [
        ("put", "/api/v1/admin/mcp/token-lifetime", {"max_days": 30}),
        ("get", USERS_URL, None),
        ("get", f"{USERS_URL}/1", None),
        ("put", f"{USERS_URL}/1/allowed", {"allowed": True}),
        ("post", f"{USERS_URL}/1/revoke-tokens", None),
        ("post", "/api/v1/admin/mcp/tokens/1/revoke", None),
        ("post", f"{USERS_URL}/allow", {"all": True}),
        ("post", f"{USERS_URL}/disallow", {"all": True}),
        ("post", f"{USERS_URL}/revoke-tokens", {"all": True}),
    ]

    @pytest.mark.usefixtures("mcp_running")
    def test_regular_users_are_refused_everywhere(self, client, user_token_headers):
        for method, url, body in self.ROUTES:
            response = client.request(
                method, url, json=body, headers=user_token_headers
            )
            assert response.status_code == 403, url

    def test_flag_off_is_404_for_admins_too(
        self, client, admin_token_headers, monkeypatch
    ):
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", False)
        for method, url, body in self.ROUTES:
            response = client.request(
                method, url, json=body, headers=admin_token_headers
            )
            assert response.status_code == 404, url


@pytest.mark.usefixtures("mcp_running")
class TestAllow:
    def test_allow_then_disallow_one_user(
        self, admin_client, db_session, test_user, test_admin_user, admin_events
    ):
        response = admin_client.put(
            f"{USERS_URL}/{test_user.id}/allowed", json={"allowed": True}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["allowed"] is True
        assert body["allowed_changed_by"] == test_admin_user.username
        assert admin_events == []  # allowing takes nothing away

        response = admin_client.put(
            f"{USERS_URL}/{test_user.id}/allowed", json={"allowed": False}
        )
        assert response.json()["allowed"] is False
        assert [type(e).__name__ for e in admin_events] == [
            "McpAccessRevokedByAdminEvent"
        ]

    def test_disallow_revokes_tokens_switches_off_and_keeps_the_matrix(
        self, admin_client, client, db_session, holder, admin_events
    ):
        user, _ = holder
        admin_client.put(f"{USERS_URL}/{user.id}/allowed", json={"allowed": False})

        access = _access(db_session, user)
        assert (access.allowed, access.enabled) == (False, False)
        assert access.scopes == {"patient": "read"}
        assert access.notice == "admin_disallowed"
        assert _token_reasons(db_session, user) == ["admin_revoked"]
        (event,) = admin_events
        assert (event.user_id, event.disallowed, event.tokens_revoked) == (
            user.id,
            True,
            1,
        )

    def test_a_disallowed_user_cannot_turn_mcp_back_on(
        self, admin_client, db_session, holder, user_token_headers
    ):
        user, _ = holder
        admin_client.put(f"{USERS_URL}/{user.id}/allowed", json={"allowed": False})
        admin_client.headers.pop("Authorization")
        response = admin_client.put(
            "/api/v1/users/me/mcp/enabled",
            json={"enabled": True},
            headers=user_token_headers,
        )
        assert response.status_code == 403

    def test_bulk_allow_some_and_all(
        self, admin_client, db_session, test_user, test_admin_user
    ):
        other = make_user(db_session, "bulkother")
        response = admin_client.post(
            f"{USERS_URL}/allow", json={"user_ids": [other.id]}
        )
        assert response.json() == {"users": 1, "tokens_revoked": 0}
        assert _access(db_session, other).allowed is True
        assert _access(db_session, test_user) is None

        response = admin_client.post(f"{USERS_URL}/allow", json={"all": True})
        assert response.json()["users"] == 3
        assert _access(db_session, test_user).allowed is True

        later = make_user(db_session, "lateruser")
        assert _access(db_session, later) is None  # new users start not allowed

    def test_bulk_disallow_all_revokes_everyones_tokens(
        self, admin_client, db_session, holder
    ):
        user, _ = holder
        response = admin_client.post(f"{USERS_URL}/disallow", json={"all": True})
        assert response.json()["tokens_revoked"] == 1
        assert _token_reasons(db_session, user) == ["admin_revoked"]

    def test_an_unknown_user_in_a_bulk_request_changes_nothing(
        self, admin_client, db_session, holder
    ):
        user, _ = holder
        response = admin_client.post(
            f"{USERS_URL}/disallow", json={"user_ids": [user.id, 999999]}
        )
        assert response.status_code == 404
        assert _access(db_session, user).allowed is True
        assert _token_reasons(db_session, user) == ["active"]

    def test_a_failure_part_way_rolls_everything_back(
        self, admin_client, db_session, holder, monkeypatch
    ):
        user, _ = holder
        other = make_user(db_session, "secondholder")
        grant_access(db_session, other)

        calls = []

        def fail_on_second(db, user_id, reason):
            calls.append(user_id)
            if len(calls) == 2:
                raise RuntimeError("boom")
            return original(db, user_id, reason)

        original = mcp_access_service.revoke_all_for_user
        monkeypatch.setattr(mcp_access_service, "revoke_all_for_user", fail_on_second)
        with pytest.raises(RuntimeError):
            admin_client.post(
                f"{USERS_URL}/disallow", json={"user_ids": [user.id, other.id]}
            )
        assert _access(db_session, user).allowed is True
        assert _access(db_session, other).allowed is True
        assert _token_reasons(db_session, user) == ["active"]

    @pytest.mark.parametrize(
        "body",
        [
            {},
            {"all": False},
            {"all": True, "user_ids": [1]},
            {"user_ids": []},
            {"user_ids": ["1"]},
        ],
    )
    def test_bulk_body_must_name_exactly_one_target(self, admin_client, body):
        assert admin_client.post(f"{USERS_URL}/allow", json=body).status_code == 422

    def test_unknown_user_is_404(self, admin_client):
        assert admin_client.get(f"{USERS_URL}/999999").status_code == 404
        assert (
            admin_client.put(
                f"{USERS_URL}/999999/allowed", json={"allowed": True}
            ).status_code
            == 404
        )


@pytest.mark.usefixtures("mcp_running")
class TestRevokeByAdmin:
    def test_revoking_a_users_tokens_leaves_them_allowed(
        self, admin_client, db_session, holder, admin_events
    ):
        user, _ = holder
        response = admin_client.post(f"{USERS_URL}/{user.id}/revoke-tokens")
        assert response.json() == {"users": 1, "tokens_revoked": 1}
        access = _access(db_session, user)
        assert (access.allowed, access.enabled, access.notice) == (
            True,
            True,
            "admin_revoked",
        )
        assert _token_reasons(db_session, user) == ["admin_revoked"]
        (event,) = admin_events
        assert (event.disallowed, event.tokens_revoked) == (False, 1)

    def test_revoking_one_token_leaves_the_others(
        self, admin_client, db_session, holder, admin_events
    ):
        user, token = holder
        patient = db_session.get(Patient, token.patients[0].patient_id)
        issue_token(db_session, user, [patient], name="other")
        assert (
            admin_client.post(f"/api/v1/admin/mcp/tokens/{token.id}/revoke").status_code
            == 204
        )
        assert _token_reasons(db_session, user) == ["active", "admin_revoked"]
        # The user is told why, as for revoking all of their tokens
        assert _access(db_session, user).notice == "admin_revoked"
        assert len(admin_events) == 1
        assert (
            admin_client.post(f"/api/v1/admin/mcp/tokens/{token.id}/revoke").status_code
            == 404
        )
        assert (
            admin_client.post("/api/v1/admin/mcp/tokens/999999/revoke").status_code
            == 404
        )

    def test_revoke_all_users_tokens(self, admin_client, db_session, holder):
        user, _ = holder
        response = admin_client.post(f"{USERS_URL}/revoke-tokens", json={"all": True})
        assert response.json()["tokens_revoked"] == 1
        assert _access(db_session, user).allowed is True

    def test_admin_actions_are_audited(
        self, admin_client, db_session, holder, test_admin_user
    ):
        user, _ = holder
        admin_client.post(f"{USERS_URL}/{user.id}/revoke-tokens")
        db_session.expire_all()
        entry = (
            db_session.query(ActivityLog)
            .filter(
                ActivityLog.entity_id == user.id,
                ActivityLog.user_id == test_admin_user.id,
            )
            .order_by(ActivityLog.id.desc())
            .first()
        )
        assert "MCP tokens revoked by an administrator" in entry.description
        # The dialog picks the entries that hold a count by these two values
        assert (entry.action, entry.entity_type) == ("updated", "user")
        # The number, not "[REDACTED]"
        assert entry.event_metadata == {"revoked_count": "1"}

    def test_allowing_a_user_records_no_revoked_count(
        self, admin_client, db_session, test_user
    ):
        admin_client.put(f"{USERS_URL}/{test_user.id}/allowed", json={"allowed": True})

        db_session.expire_all()
        entry = (
            db_session.query(ActivityLog)
            .filter(ActivityLog.description.like("AI access (MCP) allowed%"))
            .one()
        )
        assert entry.event_metadata is None


@pytest.mark.usefixtures("mcp_running")
class TestUserList:
    def test_rows_hold_only_the_summary(self, admin_client, db_session, holder):
        user, token = holder
        body = admin_client.get(USERS_URL).json()
        row = next(r for r in body["items"] if r["id"] == user.id)
        assert row == {
            "id": user.id,
            "username": user.username,
            "full_name": user.full_name,
            "allowed": True,
            "enabled": True,
            "active_tokens": 1,
        }
        assert body["total"] == 2

    def test_search_filter_and_pagination(self, admin_client, db_session, holder):
        user, _ = holder
        for n in range(3):
            make_user(db_session, f"pageuser{n}")

        names = lambda r: [i["username"] for i in r.json()["items"]]  # noqa: E731
        assert names(admin_client.get(USERS_URL, params={"search": "PAGEUSER1"})) == [
            "pageuser1"
        ]
        assert names(admin_client.get(USERS_URL, params={"status": "allowed"})) == [
            user.username
        ]
        assert names(admin_client.get(USERS_URL, params={"status": "with_tokens"})) == [
            user.username
        ]
        assert user.username not in names(
            admin_client.get(USERS_URL, params={"status": "not_allowed"})
        )
        page = admin_client.get(USERS_URL, params={"per_page": 2, "page": 2}).json()
        assert (page["total"], len(page["items"]), page["page"]) == (5, 2, 2)

    @pytest.mark.parametrize(
        "params",
        [{"status": "bogus"}, {"page": 0}, {"per_page": 101}, {"search": "x" * 101}],
    )
    def test_invalid_queries(self, admin_client, params):
        assert admin_client.get(USERS_URL, params=params).status_code == 422

    def test_detail_never_shows_secrets_scopes_or_patients(
        self, admin_client, db_session, holder
    ):
        user, token = holder
        body = admin_client.get(f"{USERS_URL}/{user.id}").json()
        (listed,) = body["tokens"]
        assert listed["id"] == token.id
        assert set(listed) == {
            "id",
            "name",
            "token_prefix",
            "created_at",
            "expires_at",
            "last_used_at",
            "last_client_name",
        }
        assert token.token_hash not in str(body)
        assert "scopes" not in str(body) and "patient" not in str(body)


LIFETIME_URL = "/api/v1/admin/mcp/token-lifetime"


@pytest.fixture
def default_lifetime(monkeypatch):
    """Restores the in-memory lifetime limit a test changes."""
    monkeypatch.setattr(settings, "MCP_TOKEN_MAX_DAYS", 365)


@pytest.mark.usefixtures("mcp_running", "default_lifetime")
class TestTokenLifetime:
    def test_saves_applies_and_logs(self, admin_client, db_session, monkeypatch):
        events = []
        monkeypatch.setattr(
            admin_mcp, "log_security_event", lambda *a, **kw: events.append((a[1], kw))
        )
        response = admin_client.put(LIFETIME_URL, json={"max_days": 9125})
        assert response.status_code == 200
        assert response.json()["token_max_days"] == 9125
        assert settings.MCP_TOKEN_MAX_DAYS == 9125
        assert (
            system_setting.get_setting(db_session, TOKEN_MAX_DAYS_SETTING_KEY) == "9125"
        )
        assert events[-1][0] == "mcp_token_lifetime_changed"
        assert events[-1][1]["max_days"] == 9125
        # Not part of the generic admin settings
        assert (
            "mcp_token_max_days" not in admin_client.get("/api/v1/admin/settings").text
        )

    @pytest.mark.parametrize(
        "body",
        [
            {"max_days": 0},
            {"max_days": 9126},
            {"max_days": -1},
            {"max_days": "30"},
            {"max_days": 1.5},
            {"max_days": True},
            {},
            {"max_days": 30, "extra": 1},
        ],
    )
    def test_invalid_values_change_nothing(self, admin_client, body):
        assert admin_client.put(LIFETIME_URL, json=body).status_code == 422
        assert settings.MCP_TOKEN_MAX_DAYS == 365

    @pytest.mark.parametrize(
        "stored, expected",
        [
            (None, 365),
            ("30", 30),
            ("9125", 9125),
            ("0", 365),
            ("9999999", 365),
            ("x", 365),
        ],
    )
    def test_startup_loads_the_stored_limit(self, db_session, stored, expected):
        if stored is not None:
            system_setting.set_setting(db_session, TOKEN_MAX_DAYS_SETTING_KEY, stored)
        load_instance_state(db_session)
        assert settings.MCP_TOKEN_MAX_DAYS == expected
