"""Agent entries in the admin audit log: what they show, how they filter and export."""

# pylint: disable=redefined-outer-name,unused-argument

import csv
import io

import pytest

from app.core.config import settings
from app.crud.activity_log import activity_log
from app.mcp.audit import record_tool_use
from app.mcp.principal import McpPrincipal
from app.mcp.scopes import AccessLevel
from app.models.activity_log import ActionType, ActivityLog, ActorType
from app.models.mcp import McpToken
from tests.mcp.conftest import (
    MCP_HEADERS,
    grant_access,
    issue_token,
    make_patient,
)
from tests.utils.two_factor import make_user

LOG_URL = "/api/v1/admin/activity-log"
EXPORT_URL = f"{LOG_URL}/export"


def _list_patients(client, secret):
    """One real agent call, which the server audits itself."""
    response = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "list_patients", "arguments": {}},
        },
        headers={
            **MCP_HEADERS,
            "MCP-Protocol-Version": "2025-11-25",
            "Authorization": f"Bearer {secret}",
        },
    )
    assert response.status_code == 200, response.text


def _agent_entry(db, token, user, client_name):
    """An agent entry written the way the tools write it, with a reported client."""
    principal = McpPrincipal(
        user_id=user.id,
        token_id=token.id,
        token_name=token.name,
        token_prefix=token.token_prefix,
        expires_at=token.expires_at,
        scopes={"patient": AccessLevel.READ},
        patient_ids=(),
    )
    record_tool_use(
        db,
        principal,
        tool="list_patients",
        entity_type="patient",
        description="Listed the patients a token can reach",
        client_name=client_name,
        ip_address=None,
        user_agent=None,
    )


def _person_entry(db, user, metadata=None):
    activity_log.log_activity(
        db,
        action=ActionType.VIEWED,
        entity_type="patient",
        description="Viewed a patient",
        user_id=user.id,
        metadata=metadata,
    )


def _items(admin_client, **params):
    response = admin_client.get(LOG_URL, params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def trail(db_session, mcp_client, issued_token):
    """One agent call made for real, one with a reported client, and a person's entry."""
    token, secret, user, _ = issued_token
    _list_patients(mcp_client, secret)
    _agent_entry(db_session, token, user, "Claude Desktop")
    _person_entry(db_session, user)
    return token, user


class TestEntries:
    def test_an_agent_entry_names_its_token_and_client(self, admin_client, trail):
        entries = [
            e for e in _items(admin_client)["items"] if e["actor_type"] == ActorType.MCP
        ]

        assert {(e["agent_token_name"], e["agent_client"]) for e in entries} == {
            ("Laptop", None),
            ("Laptop", "Claude Desktop"),
        }

    def test_a_persons_entry_has_no_agent_details(self, admin_client, trail):
        person = [e for e in _items(admin_client)["items"] if e["actor_type"] is None]

        assert len(person) == 1
        assert person[0]["agent_token_name"] is None
        assert person[0]["agent_client"] is None

    def test_a_persons_entry_cannot_pose_as_an_agents(
        self, db_session, admin_client, trail
    ):
        # Only the actor column makes an entry an agent's, whatever the metadata says
        _, user = trail
        _person_entry(
            db_session, user, {"mcp_token_name": "Fake", "mcp_client": "Fake"}
        )

        fakes = [
            e for e in _items(admin_client)["items"] if e["agent_token_name"] == "Fake"
        ]

        assert not fakes

    def test_the_names_remain_after_the_token_is_purged(
        self, db_session, admin_client, trail
    ):
        token, _ = trail
        db_session.query(McpToken).filter(McpToken.id == token.id).delete()
        db_session.commit()

        agents = [
            e for e in _items(admin_client)["items"] if e["actor_type"] == ActorType.MCP
        ]

        assert len(agents) == 2
        assert {e["agent_token_name"] for e in agents} == {"Laptop"}


class TestFilter:
    def test_only_agent_entries_are_returned(self, admin_client, trail):
        everything = _items(admin_client)
        agents = _items(admin_client, actor_type="mcp")

        assert everything["total"] == 3
        assert agents["total"] == 2
        assert {e["actor_type"] for e in agents["items"]} == {ActorType.MCP}

    def test_it_combines_with_the_user_filter(self, db_session, admin_client, trail):
        _, user = trail
        other = make_user(db_session, "neighbour")
        grant_access(db_session, other)
        other_token, _ = issue_token(
            db_session, other, [make_patient(db_session, other)], name="Other"
        )
        _agent_entry(db_session, other_token, other, None)

        mine = _items(admin_client, actor_type="mcp", user_id=user.id)

        assert mine["total"] == 2
        assert {e["agent_token_name"] for e in mine["items"]} == {"Laptop"}

    @pytest.mark.parametrize("value", ["human", "MCP", "mcp,human", "1"])
    def test_an_unknown_value_is_refused(self, admin_client, value):
        assert (
            admin_client.get(LOG_URL, params={"actor_type": value}).status_code == 422
        )
        assert (
            admin_client.get(EXPORT_URL, params={"actor_type": value}).status_code
            == 422
        )

    def test_a_regular_user_cannot_use_it(self, authenticated_client):
        response = authenticated_client.get(LOG_URL, params={"actor_type": "mcp"})

        assert response.status_code == 403


class TestExport:
    def _rows(self, admin_client, **params):
        response = admin_client.get(EXPORT_URL, params=params)
        assert response.status_code == 200, response.text
        return list(csv.DictReader(io.StringIO(response.text)))

    def test_agent_rows_say_who_acted_and_others_do_not(self, admin_client, trail):
        rows = self._rows(admin_client)

        assert sorted(row["Via"] for row in rows) == [
            "",
            "MCP: Laptop",
            "MCP: Laptop (Claude Desktop)",
        ]

    def test_it_honours_the_filter(self, admin_client, trail):
        rows = self._rows(admin_client, actor_type="mcp")

        assert len(rows) == 2
        assert all(row["Via"].startswith("MCP: Laptop") for row in rows)


class TestAfterTheFeatureIsTurnedOff:
    def test_past_entries_keep_their_attribution_and_stay_filterable(
        self, monkeypatch, admin_client, trail
    ):
        # Entries are history: turning the feature off does not rewrite them
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", False)

        agents = _items(admin_client, actor_type="mcp")

        assert agents["total"] == 2
        assert {e["agent_token_name"] for e in agents["items"]} == {"Laptop"}


class TestDashboardLists:
    """The two Recent activity lists name an agent too, and keep a token's names private."""

    ADMIN_URL = "/api/v1/admin/dashboard/recent-activity"
    USER_URL = "/api/v1/patients/recent-activity/"

    def _link_to_patient(self, db, patient):
        # Reads that name a patient, as the record tools will write them
        db.query(ActivityLog).filter(ActivityLog.actor_type == ActorType.MCP).update(
            {ActivityLog.patient_id: patient.id}
        )
        db.commit()

    def test_the_admin_list_names_the_token_and_client(self, admin_client, trail):
        response = admin_client.get(self.ADMIN_URL, params={"limit": 20})
        assert response.status_code == 200, response.text

        entries = response.json()
        agents = [e for e in entries if e["actor_type"] == ActorType.MCP]

        assert {(e["agent_token_name"], e["agent_client"]) for e in agents} == {
            ("Laptop", None),
            ("Laptop", "Claude Desktop"),
        }
        people = [e for e in entries if e["actor_type"] is None]
        assert people and all(
            e["agent_token_name"] is None and e["agent_client"] is None for e in people
        )

    def test_a_user_sees_their_own_agents_names(
        self, db_session, authenticated_client, issued_token, trail
    ):
        _, _, _, patient = issued_token
        self._link_to_patient(db_session, patient)

        response = authenticated_client.get(
            self.USER_URL, params={"patient_id": patient.id}
        )
        assert response.status_code == 200, response.text

        agents = [e for e in response.json() if e["actor_type"] == ActorType.MCP]
        assert {(e["agent_token_name"], e["agent_client"]) for e in agents} == {
            ("Laptop", None),
            ("Laptop", "Claude Desktop"),
        }

    def test_a_user_does_not_see_another_users_token_or_client(
        self, db_session, authenticated_client, issued_token
    ):
        # Everyone with access to a patient sees that patient's activity
        _, _, _, patient = issued_token
        other = make_user(db_session, "collaborator")
        grant_access(db_session, other)
        other_token, _ = issue_token(
            db_session, other, [make_patient(db_session, other)], name="Private"
        )
        _agent_entry(db_session, other_token, other, "Secret Client")
        self._link_to_patient(db_session, patient)

        response = authenticated_client.get(
            self.USER_URL, params={"patient_id": patient.id}
        )
        assert response.status_code == 200, response.text

        entries = response.json()
        assert entries and all(e["actor_type"] == ActorType.MCP for e in entries)
        assert all(
            e["agent_token_name"] is None and e["agent_client"] is None for e in entries
        )
        assert "Private" not in response.text
        assert "Secret Client" not in response.text

    def test_a_persons_entry_has_no_agent_details(
        self, db_session, authenticated_client, issued_token
    ):
        _, _, user, patient = issued_token
        activity_log.log_activity(
            db_session,
            action=ActionType.VIEWED,
            entity_type="patient",
            description="Viewed a patient",
            user_id=user.id,
            patient_id=patient.id,
        )

        response = authenticated_client.get(
            self.USER_URL, params={"patient_id": patient.id}
        )

        assert [e["actor_type"] for e in response.json()] == [None]
