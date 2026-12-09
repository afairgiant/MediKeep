"""The signed-in user's MCP switch and access matrix (/users/me/mcp)."""

# pylint: disable=redefined-outer-name,unused-argument

import time
from datetime import datetime

import pytest

from app.core.config import settings
from app.core.utils.security import create_access_token
from app.models.mcp import McpUserAccess
from tests.mcp.conftest import grant_access, make_patient
from tests.utils.two_factor import code_at, enroll

BASE = "/api/v1/users/me/mcp"
PASSWORD = "testpassword123"  # test_user's


@pytest.fixture
def mcp_on(client, monkeypatch):
    """Set after the app started, because startup re-reads the instance switch."""
    monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", True)
    monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", True)


def _enroll(client, db_session, user):
    """Turn on two-factor, which ends every session, and give client a fresh one."""
    secret, _ = enroll(db_session, user)
    db_session.refresh(user)
    token = create_access_token(data={"sub": user.username, "sv": user.session_version})
    client.headers["Authorization"] = f"Bearer {token}"
    return secret


def _row(db_session, user):
    db_session.expire_all()
    return (
        db_session.query(McpUserAccess).filter(McpUserAccess.user_id == user.id).first()
    )


class TestFlagOff:
    def test_every_route_is_the_same_404_for_every_caller(
        self, client, user_token_headers, monkeypatch
    ):
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", False)
        for headers in ({}, user_token_headers):
            responses = [
                client.get(BASE, headers=headers),
                client.put(f"{BASE}/enabled", json={"enabled": True}, headers=headers),
                client.put(f"{BASE}/access", json={"access": {}}, headers=headers),
                client.get(f"{BASE}/tokens", headers=headers),
                client.post(f"{BASE}/tokens", json={}, headers=headers),
                client.delete(f"{BASE}/tokens/1", headers=headers),
            ]
            assert {r.status_code for r in responses} == {404}
            assert len({r.text for r in responses}) == 1


@pytest.mark.usefixtures("mcp_on")
class TestStatus:
    def test_every_route_requires_a_session(self, client):
        responses = [
            client.get(BASE),
            client.put(f"{BASE}/enabled", json={"enabled": True}),
            client.put(f"{BASE}/access", json={"access": {}}),
            client.get(f"{BASE}/tokens"),
            client.post(f"{BASE}/tokens", json={}),
            client.delete(f"{BASE}/tokens/1"),
        ]
        assert [r.status_code for r in responses] == [401] * 6

    def test_a_new_user_has_the_defaults(self, authenticated_client):
        body = authenticated_client.get(BASE).json()
        assert body["instance_enabled"] is True
        assert body["allowed"] is False
        assert body["enabled"] is False
        assert body["access"] == {}
        assert body["reauth"] == {"method": "password", "code_required": False}
        assert body["max_token_days"] == settings.MCP_TOKEN_MAX_DAYS
        patient = next(c for c in body["catalog"] if c["category"] == "patient")
        assert patient["levels"] == ["none", "read", "write"]

    def test_two_factor_users_are_asked_for_a_code(
        self, authenticated_client, db_session, test_user
    ):
        _enroll(authenticated_client, db_session, test_user)
        assert authenticated_client.get(BASE).json()["reauth"] == {
            "method": "password",
            "code_required": True,
        }

    def test_sso_only_mode_asks_for_a_recent_sign_in(
        self, authenticated_client, monkeypatch
    ):
        monkeypatch.setattr(settings, "SSO_ONLY_MODE", True)
        assert authenticated_client.get(BASE).json()["reauth"]["method"] == (
            "recent_sign_in"
        )


@pytest.mark.usefixtures("mcp_on")
class TestEnabled:
    def test_cannot_turn_on_until_an_administrator_allows_it(
        self, authenticated_client, db_session, test_user
    ):
        response = authenticated_client.put(f"{BASE}/enabled", json={"enabled": True})
        assert response.status_code == 403
        assert response.json()["error_code"] == "mcp_not_allowed"
        assert _row(db_session, test_user) is None

    def test_turns_on_and_off_once_allowed(
        self, authenticated_client, db_session, test_user
    ):
        grant_access(db_session, test_user, {}, enabled=False)
        assert (
            authenticated_client.put(f"{BASE}/enabled", json={"enabled": True}).json()[
                "enabled"
            ]
            is True
        )
        assert (
            authenticated_client.put(f"{BASE}/enabled", json={"enabled": False}).json()[
                "enabled"
            ]
            is False
        )

    def test_cannot_turn_on_while_the_instance_is_off(
        self, authenticated_client, db_session, test_user, monkeypatch
    ):
        grant_access(db_session, test_user, {}, enabled=False)
        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", False)
        response = authenticated_client.put(f"{BASE}/enabled", json={"enabled": True})
        assert response.status_code == 409
        assert response.json()["error_code"] == "mcp_instance_off"

    @pytest.mark.parametrize("body", [{"enabled": "yes"}, {"enabled": 1}, {}, {"x": 1}])
    def test_invalid_bodies(self, authenticated_client, body):
        assert authenticated_client.put(f"{BASE}/enabled", json=body).status_code == 422


@pytest.mark.usefixtures("mcp_on")
class TestAccessMatrix:
    def test_widening_needs_the_password(
        self, authenticated_client, db_session, test_user
    ):
        response = authenticated_client.put(
            f"{BASE}/access", json={"access": {"patient": "read"}}
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "reauth_required"
        assert response.json()["data"] == {"method": "password", "code_required": False}

        wrong = authenticated_client.put(
            f"{BASE}/access",
            json={"access": {"patient": "read"}, "current_password": "nope"},
        )
        assert wrong.status_code == 400
        assert wrong.json()["error_code"] == "current_password_incorrect"
        assert _row(db_session, test_user) is None

        right = authenticated_client.put(
            f"{BASE}/access",
            json={"access": {"patient": "read"}, "current_password": PASSWORD},
        )
        assert right.status_code == 200
        assert right.json()["access"] == {"patient": "read"}

    def test_narrowing_needs_no_password(
        self, authenticated_client, db_session, test_user
    ):
        grant_access(db_session, test_user, {"patient": "read"})
        response = authenticated_client.put(
            f"{BASE}/access", json={"access": {"patient": "none"}}
        )
        assert response.status_code == 200
        assert response.json()["access"] == {}
        assert _row(db_session, test_user).scopes == {}

    def test_two_factor_users_also_need_a_code(
        self, authenticated_client, db_session, test_user
    ):
        secret = _enroll(authenticated_client, db_session, test_user)
        body = {"access": {"patient": "read"}, "current_password": PASSWORD}
        missing = authenticated_client.put(f"{BASE}/access", json=body)
        assert missing.json()["error_code"] == "reauth_required"
        wrong = authenticated_client.put(
            f"{BASE}/access", json={**body, "code": "000000"}
        )
        assert wrong.status_code == 400
        assert wrong.json()["error_code"] in {"mfa_code_invalid", "mfa_code_reused"}
        right = authenticated_client.put(
            f"{BASE}/access", json={**body, "code": code_at(secret)}
        )
        assert right.status_code == 200

    def test_repeated_wrong_passwords_are_limited(self, authenticated_client):
        body = {"access": {"patient": "read"}, "current_password": "nope"}
        statuses = [
            authenticated_client.put(f"{BASE}/access", json=body).status_code
            for _ in range(12)
        ]
        assert statuses[0] == 400
        assert 429 in statuses

    @pytest.mark.parametrize(
        "access",
        [
            {"patient": "delete"},  # never offered for patient details
            {"directory": "write"},  # read only
            {"documents": "delete"},  # read only
            {"vitals": "delete"},  # not offered yet
            {"allergies": "delete"},  # not offered yet
            {"unknown": "read"},
            {"patient": "everything"},
        ],
    )
    def test_levels_not_offered_are_refused(self, authenticated_client, access):
        response = authenticated_client.put(
            f"{BASE}/access", json={"access": access, "current_password": PASSWORD}
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "invalid_scopes"

    def test_while_the_instance_is_off_access_can_only_be_narrowed(
        self, authenticated_client, db_session, test_user, monkeypatch
    ):
        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", False)
        widen = authenticated_client.put(
            f"{BASE}/access",
            json={"access": {"patient": "read"}, "current_password": PASSWORD},
        )
        assert widen.status_code == 409
        grant_access(db_session, test_user, {"patient": "read"})
        narrow = authenticated_client.put(f"{BASE}/access", json={"access": {}})
        assert narrow.status_code == 200


@pytest.mark.usefixtures("mcp_on")
class TestRecentSignIn:
    """Accounts without a usable password prove themselves with a recent sign-in."""

    @pytest.fixture
    def sso_only(self, client, monkeypatch):
        # After startup, which refuses SSO-only mode without a configured provider
        monkeypatch.setattr(settings, "SSO_ONLY_MODE", True)

    def _headers(self, user, auth_time=None):
        data = {"sub": user.username}
        if auth_time is not None:
            data["auth_time"] = auth_time
        return {"Authorization": f"Bearer {create_access_token(data=data)}"}

    @pytest.mark.usefixtures("sso_only")
    @pytest.mark.parametrize("age_seconds", [None, 11 * 60])
    def test_an_old_or_unknown_sign_in_is_refused(self, client, test_user, age_seconds):
        auth_time = None if age_seconds is None else int(time.time()) - age_seconds
        response = client.put(
            f"{BASE}/access",
            json={"access": {"patient": "read"}},
            headers=self._headers(test_user, auth_time),
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "reauth_required"
        assert response.json()["data"]["method"] == "recent_sign_in"

    @pytest.mark.usefixtures("sso_only")
    def test_a_recent_sign_in_is_enough(self, client, test_user):
        response = client.put(
            f"{BASE}/access",
            json={"access": {"patient": "read"}},
            headers=self._headers(test_user, int(time.time()) - 60),
        )
        assert response.status_code == 200

    def test_signing_in_stamps_auth_time_but_a_reissued_session_does_not(
        self, client, test_user
    ):
        from app.core.utils.security import decode_access_token

        login = client.post(
            "/api/v1/auth/login",
            data={"username": test_user.username, "password": PASSWORD},
        )
        claims = decode_access_token(login.json()["access_token"])
        assert abs(claims["auth_time"] - time.time()) < 60

        revoked = client.post("/api/v1/users/me/sessions/revoke-others")
        reissued = decode_access_token(revoked.cookies.get(settings.AUTH_COOKIE_NAME))
        assert "auth_time" not in reissued


@pytest.mark.usefixtures("mcp_on")
class TestNoticeAndTimes:
    def _with_notice(self, db_session, user, enabled=False):
        row = grant_access(db_session, user, enabled=enabled)
        row.notice, row.notice_at = "restore", datetime(2026, 11, 20, 10, 0)
        db_session.commit()

    def test_times_carry_a_utc_offset(
        self, authenticated_client, db_session, test_user
    ):
        self._with_notice(db_session, test_user)
        notice_at = authenticated_client.get(BASE).json()["notice_at"]
        assert notice_at == "2026-11-20T10:00:00Z"

    def test_turning_mcp_on_clears_the_notice(
        self, authenticated_client, db_session, test_user
    ):
        self._with_notice(db_session, test_user)
        body = authenticated_client.put(
            f"{BASE}/enabled", json={"enabled": True}
        ).json()
        assert (body["notice"], body["notice_at"]) == (None, None)

    def test_turning_mcp_off_keeps_the_notice(
        self, authenticated_client, db_session, test_user
    ):
        self._with_notice(db_session, test_user, enabled=True)
        body = authenticated_client.put(
            f"{BASE}/enabled", json={"enabled": False}
        ).json()
        assert body["notice"] == "restore"

    def test_creating_a_token_clears_the_notice(
        self, authenticated_client, db_session, test_user
    ):
        self._with_notice(db_session, test_user, enabled=True)
        patient = make_patient(db_session, test_user)
        created = authenticated_client.post(
            f"{BASE}/tokens",
            json={
                "name": "Laptop",
                "patient_ids": [patient.id],
                "current_password": PASSWORD,
            },
        )
        assert created.status_code == 201
        token = created.json()["token"]
        assert token["created_at"].endswith("Z")
        assert token["expires_at"].endswith("Z")
        assert authenticated_client.get(BASE).json()["notice"] is None
