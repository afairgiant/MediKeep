"""The kill switch (flag off at startup), tokens after a restore, retention, notifications."""

# pylint: disable=redefined-outer-name,unused-argument

from datetime import timedelta

import pytest

from app.core.config import settings
from app.crud.system_setting import system_setting
from app.events.security_events import MCP_EVENT_TYPES
from app.mcp import lifecycle
from app.mcp.instance import INSTANCE_SETTING_KEY, TOKEN_MAX_DAYS_SETTING_KEY
from app.models.mcp import McpToken, McpUserAccess
from app.services import data_retention_service
from app.services.mcp_token_service import utcnow
from app.services.notification_templates import NOTIFICATION_TEMPLATES
from app.services.restore_service import RestoreService
from tests.mcp.conftest import MCP_HEADERS, grant_access, issue_token, make_patient
from tests.utils.two_factor import make_user


@pytest.fixture
def notified(monkeypatch):
    events = []
    monkeypatch.setattr(lifecycle, "publish_in_background", events.append)
    return events


@pytest.fixture
def household(db_session, mcp_enabled):
    """A user with MCP on and a token, one allowed but off, one never touched."""
    holder = make_user(db_session, "holder")
    grant_access(db_session, holder)
    token, secret = issue_token(db_session, holder, [make_patient(db_session, holder)])
    idle = make_user(db_session, "idle")
    grant_access(db_session, idle, {"patient": "read"}, enabled=False)
    make_user(db_session, "untouched")
    return holder, token, secret, idle


def _access_rows(db_session):
    db_session.expire_all()
    return {
        row.user_id: (row.allowed, row.enabled, row.scopes, row.notice)
        for row in db_session.query(McpUserAccess)
    }


class TestStartupWithTheFlagOff:
    def test_revokes_every_token_and_keeps_every_users_settings(
        self, db_session, household, monkeypatch
    ):
        holder, token, _, _ = household
        before = _access_rows(db_session)
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", False)
        system_setting.set_setting(db_session, INSTANCE_SETTING_KEY, "true")

        affected = lifecycle.sync_at_startup(db_session)

        assert affected == (holder.id,)
        db_session.expire_all()
        assert db_session.get(McpToken, token.id).revoked_reason == "feature_disabled"
        # Only the token holder is told why; nobody's allow, switch or matrix changes
        assert _access_rows(db_session) == {
            **before,
            holder.id: (*before[holder.id][:3], "feature_disabled"),
        }
        assert settings.MCP_INSTANCE_ENABLED is False
        assert system_setting.get_setting(db_session, INSTANCE_SETTING_KEY) == "false"
        assert not lifecycle.is_kill_switch_pending(db_session)

    def test_an_already_revoked_token_keeps_its_reason_and_a_rerun_changes_nothing(
        self, db_session, household, monkeypatch
    ):
        holder, token, _, _ = household
        token.revoked_at, token.revoked_reason = utcnow(), "user_revoked"
        db_session.commit()
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", False)

        lifecycle.sync_at_startup(db_session)
        first = _access_rows(db_session)
        assert lifecycle.sync_at_startup(db_session) == ()

        db_session.expire_all()
        assert db_session.get(McpToken, token.id).revoked_reason == "user_revoked"
        assert _access_rows(db_session) == first

    def test_with_the_flag_on_nothing_is_revoked(self, db_session, household):
        holder, token, _, _ = household
        assert lifecycle.sync_at_startup(db_session) == ()
        db_session.expire_all()
        assert db_session.get(McpToken, token.id).revoked_at is None

    def test_a_failed_kill_switch_is_applied_at_the_next_startup_whatever_the_flag(
        self, db_session, household, monkeypatch
    ):
        holder, token, _, _ = household
        real = lifecycle.revoke_every_token

        def broken(*_args):
            raise RuntimeError("database went away")

        monkeypatch.setattr(lifecycle, "revoke_every_token", broken)
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", False)
        with pytest.raises(RuntimeError):
            lifecycle.sync_at_startup(db_session)
        db_session.expire_all()
        assert db_session.get(McpToken, token.id).revoked_at is None
        assert lifecycle.is_kill_switch_pending(db_session)

        monkeypatch.setattr(lifecycle, "revoke_every_token", real)
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", True)
        assert lifecycle.sync_at_startup(db_session) == (holder.id,)
        db_session.expire_all()
        assert db_session.get(McpToken, token.id).revoked_reason == "feature_disabled"
        assert settings.MCP_INSTANCE_ENABLED is False
        assert not lifecycle.is_kill_switch_pending(db_session)

    def test_affected_users_are_notified_once(self, household, notified):
        holder, _, _, _ = household
        lifecycle.notify_reset((holder.id,), "feature_disabled")
        assert [(e.user_id, e.reason) for e in notified] == [
            (holder.id, "feature_disabled")
        ]

    def test_turning_the_flag_back_on_needs_only_new_tokens(
        self, db_session, household, mcp_client, monkeypatch
    ):
        holder, _, secret, _ = household
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", False)
        lifecycle.sync_at_startup(db_session)
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", True)
        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", True)

        # No access granted again: the user's allow, switch and matrix were kept
        old = mcp_client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            headers={**MCP_HEADERS, "Authorization": f"Bearer {secret}"},
        )
        assert old.status_code == 401

        patient = make_patient(db_session, holder, "Again")
        _, fresh = issue_token(db_session, holder, [patient], name="fresh")
        new = mcp_client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            headers={
                **MCP_HEADERS,
                "MCP-Protocol-Version": "2025-11-25",
                "Authorization": f"Bearer {fresh}",
            },
        )
        assert new.status_code == 200


class TestAfterARestore:
    @pytest.mark.parametrize("flag, instance_on", [(True, True), (False, False)])
    def test_revokes_every_token_and_keeps_the_restored_settings(
        self,
        db_session,
        household,
        mcp_db_sessions,
        notified,
        monkeypatch,
        flag,
        instance_on,
    ):
        holder, token, _, _ = household
        before = _access_rows(db_session)
        system_setting.set_setting(db_session, INSTANCE_SETTING_KEY, "true")
        system_setting.set_setting(
            db_session, lifecycle.KILL_SWITCH_PENDING_KEY, "true"
        )
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", flag)

        RestoreService._revoke_mcp_tokens()

        db_session.expire_all()
        assert db_session.get(McpToken, token.id).revoked_reason == "restore"
        assert _access_rows(db_session) == {
            **before,
            holder.id: (*before[holder.id][:3], "restore"),
        }
        # The backup's switch is kept; the feature flag still applies in this process
        assert system_setting.get_setting(db_session, INSTANCE_SETTING_KEY) == "true"
        assert settings.MCP_INSTANCE_ENABLED is instance_on
        assert not lifecycle.is_kill_switch_pending(db_session)
        assert [(e.user_id, e.reason) for e in notified] == [(holder.id, "restore")]

    def test_a_failed_revocation_leaves_mcp_off_without_failing_the_restore(
        self, mcp_enabled, monkeypatch, notified
    ):
        def broken(_db):
            raise RuntimeError("no such table: mcp_tokens")

        monkeypatch.setattr("app.services.restore_service.revoke_after_restore", broken)
        RestoreService._revoke_mcp_tokens()
        assert settings.MCP_INSTANCE_ENABLED is False
        assert notified == []


class TestRestoredLifetimeLimit:
    def test_a_restore_reloads_the_restored_limit(
        self, db_session, mcp_db_sessions, mcp_enabled, notified, monkeypatch
    ):
        monkeypatch.setattr(settings, "MCP_TOKEN_MAX_DAYS", 9125)
        system_setting.set_setting(db_session, TOKEN_MAX_DAYS_SETTING_KEY, "30")
        RestoreService._revoke_mcp_tokens()
        assert settings.MCP_TOKEN_MAX_DAYS == 30


class TestRetention:
    def test_tokens_that_ended_long_ago_are_purged(self, db_session, mcp_user):
        user, patient = mcp_user
        kept_active = issue_token(db_session, user, [patient], name="active")[0]
        kept_recent = issue_token(db_session, user, [patient], name="recent")[0]
        old_revoked = issue_token(db_session, user, [patient], name="revoked")[0]
        old_expired = issue_token(db_session, user, [patient], name="expired")[0]
        now = utcnow()
        kept_recent.revoked_at = now - timedelta(days=89)
        old_revoked.revoked_at = now - timedelta(days=91)
        old_expired.expires_at = now - timedelta(days=91)
        db_session.commit()

        assert data_retention_service.purge_ended_mcp_tokens(db_session) == 2
        db_session.expire_all()
        remaining = {t.name for t in db_session.query(McpToken)}
        assert remaining == {kept_active.name, kept_recent.name}


class TestNotificationSettings:
    def test_mcp_events_are_listed_only_with_the_flag_on(
        self, authenticated_client, monkeypatch
    ):
        def listed():
            types = authenticated_client.get("/api/v1/notifications/event-types").json()
            return {e["value"] for e in types["event_types"]}

        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", False)
        assert not MCP_EVENT_TYPES & listed()
        matrix = authenticated_client.get("/api/v1/notifications/preferences/matrix")
        assert not MCP_EVENT_TYPES & set(matrix.json()["events"])

        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", True)
        assert MCP_EVENT_TYPES <= listed()

    def test_every_mcp_event_has_a_template(self):
        for event_type in MCP_EVENT_TYPES:
            title, body = NOTIFICATION_TEMPLATES[event_type](
                {"token_name": "Laptop", "tokens_revoked": 2, "reason": "restore"}
            )
            assert title and body
