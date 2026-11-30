"""Admin MCP API, the features endpoint and the startup sync (phase 1)."""

import pytest

from app.api.v1.admin import mcp as admin_mcp
from app.core.config import settings
from app.crud.system_setting import system_setting
from app.mcp.instance import INSTANCE_SETTING_KEY, sync_instance_state_at_startup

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
        assert response.json() == {"instance_enabled": False}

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
        assert on.json() == {"instance_enabled": True}
        assert settings.MCP_INSTANCE_ENABLED is True
        assert system_setting.get_setting(db_session, INSTANCE_SETTING_KEY) == "true"

        off = admin_client.put(INSTANCE_URL, json={"enabled": False})
        assert off.json() == {"instance_enabled": False}
        assert system_setting.get_setting(db_session, INSTANCE_SETTING_KEY) == "false"

        assert [name for name, _ in events] == ["mcp_instance_toggled"] * 2
        assert [kw["enabled"] for _, kw in events] == [True, False]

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
            (False, "true", False, "false"),  # flag off: fail closed, overwrite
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

        sync_instance_state_at_startup(db_session)

        assert settings.MCP_INSTANCE_ENABLED is expected_setting
        assert (
            system_setting.get_setting(db_session, INSTANCE_SETTING_KEY)
            == expected_stored
        )
