"""The gateway with real tokens: every gate, one uniform 401, and per-token limits."""

# pylint: disable=redefined-outer-name,unused-argument

import pytest
from sqlalchemy import text

from app.mcp import auth as mcp_auth
from app.mcp.auth import token_request_limiter
from app.models.mcp import McpToken, McpUserAccess
from tests.mcp.conftest import INITIALIZE, MCP_HEADERS, expire, grant_access
from tests.utils.two_factor import make_user

TOOLS_LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
PROTOCOL = {"MCP-Protocol-Version": "2025-11-25"}


def _post(client, secret, body=None):
    # gateway_client serves the gateway at /, mcp_client mounts it at /mcp
    path = "/" if isinstance(client.app, mcp_auth.McpGateway) else "/mcp"
    return client.post(
        path,
        json=body or INITIALIZE,
        headers={**MCP_HEADERS, **PROTOCOL, "Authorization": f"Bearer {secret}"},
    )


def _assert_uniform_401(response):
    assert response.status_code == 401
    assert response.json() == {"error": "invalid_token"}
    assert response.headers["www-authenticate"] == 'Bearer error="invalid_token"'


class TestValidToken:
    def test_a_valid_token_reaches_the_tools(self, mcp_client, issued_token):
        _, secret, _, _ = issued_token
        response = _post(mcp_client, secret, TOOLS_LIST)
        assert response.status_code == 200, response.text
        names = {tool["name"] for tool in response.json()["result"]["tools"]}
        assert names == {
            "get_my_access",
            "list_patients",
            "list_records",
            "get_record",
        }

    def test_use_is_recorded_on_the_token(self, mcp_client, issued_token, db_session):
        token, secret, _, _ = issued_token
        _post(mcp_client, secret, TOOLS_LIST)
        db_session.expire_all()
        used = db_session.get(McpToken, token.id)
        assert used.last_used_at is not None
        assert used.last_used_ip == "testclient"

    def test_a_token_is_limited_per_minute(self, mcp_client, issued_token, monkeypatch):
        _, secret, _, _ = issued_token
        monkeypatch.setattr(token_request_limiter, "max_requests", 2)
        statuses = [_post(mcp_client, secret, TOOLS_LIST).status_code for _ in range(3)]
        assert statuses == [200, 200, 429]


class TestEveryRefusalLooksTheSame:
    """Each gate's refusal is the same 401; only the security log knows why."""

    @pytest.fixture
    def reasons(self, monkeypatch):
        logged = []
        monkeypatch.setattr(
            mcp_auth,
            "log_security_event",
            lambda *a, **kw: (
                logged.append(kw.get("reason")) if a[1] == "mcp_auth_failed" else None
            ),
        )
        return logged

    def _refuse(self, gateway_client, secret, reasons, expected_reason):
        _assert_uniform_401(_post(gateway_client, secret))
        assert reasons[-1] == expected_reason

    def test_unknown_and_malformed(self, gateway_client, reasons):
        self._refuse(gateway_client, "mkp_" + "A" * 43, reasons, "unknown_token")
        self._refuse(gateway_client, "not-a-token", reasons, "malformed_token")
        self._refuse(gateway_client, "mkp_" + "A" * 200, reasons, "malformed_token")

    def test_revoked(self, gateway_client, issued_token, db_session, reasons):
        token, secret, _, _ = issued_token
        token.revoked_at = token.created_at
        db_session.commit()
        self._refuse(gateway_client, secret, reasons, "revoked_token")

    def test_expired(self, gateway_client, issued_token, db_session, reasons):
        token, secret, _, _ = issued_token
        expire(db_session, token)
        self._refuse(gateway_client, secret, reasons, "expired_token")

    def test_inactive_user(self, gateway_client, issued_token, db_session, reasons):
        _, secret, user, _ = issued_token
        user.is_active = False  # directly, bypassing the revoking deactivation path
        db_session.commit()
        self._refuse(gateway_client, secret, reasons, "user_inactive")

    def test_password_change_pending(
        self, gateway_client, issued_token, db_session, reasons
    ):
        _, secret, user, _ = issued_token
        user.must_change_password = True
        db_session.commit()
        self._refuse(gateway_client, secret, reasons, "password_change_required")

    def test_not_allowed(self, gateway_client, issued_token, db_session, reasons):
        _, secret, user, _ = issued_token
        grant_access(db_session, user, allowed=False)
        self._refuse(gateway_client, secret, reasons, "user_not_allowed")

    def test_switched_off_by_the_user(
        self, gateway_client, issued_token, db_session, reasons
    ):
        _, secret, user, _ = issued_token
        grant_access(db_session, user, enabled=False)
        self._refuse(gateway_client, secret, reasons, "user_mcp_off")

    def test_access_row_missing(
        self, gateway_client, issued_token, db_session, reasons
    ):
        _, secret, user, _ = issued_token
        db_session.query(McpUserAccess).filter(
            McpUserAccess.user_id == user.id
        ).delete()
        db_session.commit()
        self._refuse(gateway_client, secret, reasons, "user_not_allowed")

    def test_patients_deleted_outside_the_hook(
        self, gateway_client, issued_token, db_session, reasons
    ):
        _, secret, _, patient = issued_token
        db_session.execute(
            text("DELETE FROM patients WHERE id = :id"), {"id": patient.id}
        )
        db_session.commit()
        self._refuse(gateway_client, secret, reasons, "no_patients")

    def test_patient_no_longer_owned(
        self, gateway_client, issued_token, db_session, reasons
    ):
        _, secret, _, patient = issued_token
        patient.owner_user_id = make_user(db_session, "newowner").id
        db_session.commit()
        self._refuse(gateway_client, secret, reasons, "no_patients")

    def test_refusals_count_toward_the_failed_attempt_limit(
        self, gateway_client, monkeypatch
    ):
        monkeypatch.setattr(mcp_auth.failed_auth_limiter, "max_requests", 2)
        statuses = [
            _post(gateway_client, "mkp_" + "B" * 43).status_code for _ in range(3)
        ]
        assert statuses == [401, 401, 429]


def test_a_database_failure_is_503_and_not_a_failed_attempt(
    gateway_client, monkeypatch
):
    def broken(*_args):
        raise RuntimeError("database down")

    monkeypatch.setattr(mcp_auth, "_authenticate_in_thread", broken)
    response = _post(gateway_client, "mkp_" + "C" * 43)
    assert response.status_code == 503
    assert mcp_auth.failed_auth_limiter.get_remaining_requests("testclient") == (
        mcp_auth.failed_auth_limiter.max_requests
    )


def test_an_mcp_token_is_not_a_session(client, issued_token):
    _, secret, _, _ = issued_token
    for path in ("/api/v1/users/me", "/api/v1/patients/me", "/api/v1/users/me/mcp"):
        response = client.get(path, headers={"Authorization": f"Bearer {secret}"})
        assert response.status_code == 401, path
