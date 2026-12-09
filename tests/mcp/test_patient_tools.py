"""get_my_access and list_patients, end to end through the SDK, and their audit trail."""

# pylint: disable=redefined-outer-name,unused-argument

import dataclasses
import json
from types import SimpleNamespace

import pytest

from app.mcp import server as mcp_server
from app.mcp.ids import decode_id
from app.models.activity_log import ActivityLog, ActorType
from app.models.mcp import McpToken
from app.services import mcp_token_service
from tests.mcp.conftest import (
    MCP_HEADERS,
    JsonLog,
    grant_access,
    issue_token,
    make_patient,
)
from tests.utils.two_factor import make_user


def _call(client, secret, tool, arguments=None):
    response = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments or {}},
        },
        headers={
            **MCP_HEADERS,
            "MCP-Protocol-Version": "2025-11-25",
            "Authorization": f"Bearer {secret}",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _result(client, secret, tool):
    body = _call(client, secret, tool)
    assert body["result"].get("isError") is not True, body
    return body["result"]["structuredContent"]


@pytest.fixture
def two_patients(db_session, mcp_user):
    user, first = mcp_user
    return user, first, make_patient(db_session, user, "Second")


class TestListPatients:
    def test_lists_the_tokens_patients_with_opaque_ids(
        self, mcp_client, db_session, two_patients
    ):
        user, first, second = two_patients
        token, secret = issue_token(db_session, user, [first, second])
        patients = _result(mcp_client, secret, "list_patients")["patients"]

        assert [p["first_name"] for p in patients] == ["Second", "Test"]
        assert all(
            set(p)
            == {
                "id",
                "first_name",
                "last_name",
                "birth_date",
                "gender",
                "relationship_to_self",
                "address",
                "blood_type",
                "height",
                "weight",
                "updated_at",
            }
            for p in patients
        )
        ids = {decode_id(token.id, "patient", p["id"]) for p in patients}
        assert ids == {first.id, second.id}
        assert all(
            str(first.id) != p["id"] and str(second.id) != p["id"] for p in patients
        )

    def test_only_the_patients_on_the_token(self, mcp_client, db_session, two_patients):
        user, first, _ = two_patients
        _, secret = issue_token(db_session, user, [first])
        patients = _result(mcp_client, secret, "list_patients")["patients"]
        assert [p["first_name"] for p in patients] == ["Test"]

    def test_ids_differ_between_tokens(self, mcp_client, db_session, mcp_user):
        user, patient = mcp_user
        _, one = issue_token(db_session, user, [patient], name="one")
        _, two = issue_token(db_session, user, [patient], name="two")
        first = _result(mcp_client, one, "list_patients")["patients"][0]["id"]
        second = _result(mcp_client, two, "list_patients")["patients"][0]["id"]
        assert first != second
        assert first == _result(mcp_client, one, "list_patients")["patients"][0]["id"]

    def test_empty_once_the_matrix_drops_patient_read(
        self, mcp_client, db_session, two_patients
    ):
        """Narrowing the matrix narrows an existing token at once."""
        user, first, second = two_patients
        _, secret = issue_token(db_session, user, [first, second])
        grant_access(db_session, user, {})
        assert _result(mcp_client, secret, "list_patients") == {"patients": []}

    def test_widening_the_matrix_never_widens_a_token(
        self, mcp_client, db_session, mcp_user
    ):
        user, patient = mcp_user
        _, secret = issue_token(db_session, user, [patient])
        grant_access(db_session, user, {"patient": "read", "vitals": "delete"})
        assert _result(mcp_client, secret, "get_my_access")["access"] == {
            "patient": "read"
        }

    def test_another_users_patients_never_appear(
        self, mcp_client, db_session, mcp_user
    ):
        user, patient = mcp_user
        other = make_user(db_session, "neighbour")
        make_patient(db_session, other, "Neighbour")
        _, secret = issue_token(db_session, user, [patient])
        names = [
            p["first_name"]
            for p in _result(mcp_client, secret, "list_patients")["patients"]
        ]
        assert names == ["Test"]


class TestGetMyAccess:
    def test_describes_the_token(self, mcp_client, issued_token):
        token, secret, _, _ = issued_token
        result = _result(mcp_client, secret, "get_my_access")
        assert result["token"]["name"] == "Laptop"
        assert result["token"]["expires_at"].endswith("Z")
        assert result["access"] == {"patient": "read"}
        assert [p["first_name"] for p in result["patients"]] == ["Test"]

    def test_patients_are_left_out_without_patient_read(
        self, mcp_client, db_session, issued_token
    ):
        _, secret, user, _ = issued_token
        grant_access(db_session, user, {})
        result = _result(mcp_client, secret, "get_my_access")
        assert result["access"] == {}
        assert "patients" not in result


class TestErrors:
    def test_an_unknown_tool_is_a_protocol_error(self, mcp_client, issued_token):
        _, secret, _, _ = issued_token
        body = _call(mcp_client, secret, "delete_everything")
        assert body["error"]["code"] == -32602
        assert "result" not in body

    def test_arguments_are_refused(self, mcp_client, issued_token):
        _, secret, _, _ = issued_token
        body = _call(mcp_client, secret, "list_patients", {"patient_id": 1})
        assert body["error"]["code"] == -32602

    def test_a_failure_returns_a_reference_and_no_details(
        self, mcp_client, issued_token, db_session, monkeypatch
    ):
        _, secret, user, _ = issued_token

        def broken(*_args):
            raise RuntimeError("SELECT ... WHERE first_name = 'Test'")

        spec = mcp_server.TOOLS["list_patients"]
        monkeypatch.setitem(
            mcp_server.TOOLS,
            "list_patients",
            dataclasses.replace(spec, run=broken),
        )
        log = JsonLog()
        mcp_server.logger.addHandler(log)
        try:
            result = _call(mcp_client, secret, "list_patients")["result"]
        finally:
            mcp_server.logger.removeHandler(log)
        assert result["isError"] is True
        text = result["content"][0]["text"]
        assert text.startswith("Something went wrong (reference ")
        assert "first_name" not in text
        # The reference the user is given can be found in the log file
        (line,) = [x for x in log.lines if x.get("event") == "mcp_tool_failed"]
        assert f"(reference {line['mcp_error_reference']})" in text
        assert (line["mcp_tool"], line["error"]) == ("list_patients", "RuntimeError")
        assert "first_name" not in json.dumps(line)
        db_session.expire_all()
        assert (
            db_session.query(ActivityLog)
            .filter(ActivityLog.actor_type.isnot(None))
            .count()
            == 0
        )


class TestAudit:
    def test_each_call_is_attributed_to_the_token_without_patient_data(
        self, mcp_client, db_session, issued_token
    ):
        token, secret, user, _ = issued_token
        _result(mcp_client, secret, "list_patients")
        db_session.expire_all()
        (entry,) = db_session.query(ActivityLog).filter(
            ActivityLog.actor_type == ActorType.MCP
        )
        assert entry.user_id == user.id
        assert entry.mcp_token_id == token.id
        assert entry.action == "viewed"
        assert entry.event_metadata["tool"] == "list_patients"
        assert entry.event_metadata["mcp_token_name"] == "Laptop"
        assert entry.event_metadata["mcp_token_prefix"] == token.token_prefix
        assert "Test" not in entry.description and "Test" not in str(
            entry.event_metadata
        )

    def test_attribution_survives_the_token_being_purged(
        self, mcp_client, db_session, issued_token
    ):
        token, secret, _, _ = issued_token
        _result(mcp_client, secret, "get_my_access")
        db_session.query(McpToken).filter(McpToken.id == token.id).delete()
        db_session.commit()
        db_session.expire_all()
        (entry,) = db_session.query(ActivityLog).filter(
            ActivityLog.actor_type == ActorType.MCP
        )
        assert entry.mcp_token_id is None
        assert entry.event_metadata["mcp_token_name"] == "Laptop"


class TestClientName:
    def test_the_reported_name_is_cleaned_and_stored(self, db_session, issued_token):
        token, _, _, _ = issued_token
        mcp_token_service.record_client_name(
            db_session, token.id, "Claude\x00 Code\n" + "x" * 200
        )
        db_session.expire_all()
        stored = db_session.get(McpToken, token.id).last_client_name
        assert stored.startswith("Claude Code") and len(stored) == 100

    def test_it_is_read_from_the_session_when_present(self):
        ctx = SimpleNamespace(
            session=SimpleNamespace(
                client_params=SimpleNamespace(
                    client_info=SimpleNamespace(name="Cursor")
                )
            )
        )
        assert mcp_server._client_name(ctx) == "Cursor"
        assert mcp_server._client_name(SimpleNamespace(session=None)) is None

    @pytest.mark.parametrize(
        "reported, expected",
        [
            ("Claude\x00 Code\n", "Claude Code"),
            ("x" * 500, "x" * 100),
            ("\x07\x1b", None),
            ("   ", None),
        ],
    )
    def test_the_name_is_cleaned_before_it_reaches_the_audit_trail(
        self, reported, expected
    ):
        # An agent chooses this text and administrators read it in the audit log
        ctx = SimpleNamespace(
            session=SimpleNamespace(
                client_params=SimpleNamespace(
                    client_info=SimpleNamespace(name=reported)
                )
            )
        )
        assert mcp_server._client_name(ctx) == expected
