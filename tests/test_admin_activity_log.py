"""
Tests for Admin Activity Log API endpoints.

Tests cover:
- GET /api/v1/admin/activity-log (paginated, filtered)
- GET /api/v1/admin/activity-log/export (CSV export)
- GET /api/v1/admin/activity-log/filters (filter options)
- Authorization (admin-only access)
"""

import csv
import io
from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.models.activity_log import (
    ActionType,
    ActivityLog,
    ActorType,
    EntityType,
)


@pytest.fixture
def sample_activities(db_session: Session, test_admin_user):
    """Create sample activity log entries for testing."""
    now = datetime.utcnow()
    activities = []

    for i in range(5):
        activity = ActivityLog(
            user_id=test_admin_user.id,
            action=ActionType.CREATED,
            entity_type=EntityType.PATIENT,
            entity_id=i + 1,
            description=f"Created patient record #{i + 1}",
            timestamp=now - timedelta(hours=i),
            ip_address="127.0.0.1",
        )
        db_session.add(activity)
        activities.append(activity)

    # Add a different action type for filter testing
    delete_activity = ActivityLog(
        user_id=test_admin_user.id,
        action=ActionType.DELETED,
        entity_type=EntityType.MEDICATION,
        entity_id=100,
        description="Deleted medication record",
        timestamp=now - timedelta(hours=10),
        ip_address="192.168.1.1",
    )
    db_session.add(delete_activity)
    activities.append(delete_activity)

    # Add a login activity
    login_activity = ActivityLog(
        user_id=test_admin_user.id,
        action=ActionType.LOGIN,
        entity_type=EntityType.USER,
        description="User logged in",
        timestamp=now - timedelta(days=2),
        ip_address="10.0.0.1",
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:131.0) Gecko/20100101 Firefox/131.0",
    )
    db_session.add(login_activity)
    activities.append(login_activity)

    db_session.commit()
    for a in activities:
        db_session.refresh(a)
    return activities


class TestGetActivityLog:
    """Tests for GET /api/v1/admin/activity-log"""

    def test_returns_paginated_results(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log")
        assert response.status_code == 200

        data = response.json()
        assert "items" in data
        assert "total" in data
        assert "page" in data
        assert "per_page" in data
        assert "total_pages" in data
        assert data["total"] == 7
        assert data["page"] == 1
        assert len(data["items"]) == 7

    def test_pagination_params(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log?page=1&per_page=3")
        assert response.status_code == 200

        data = response.json()
        assert len(data["items"]) == 3
        assert data["total"] == 7
        assert data["total_pages"] == 3

    def test_filter_by_action(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log?action=deleted")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["action"] == "deleted"

    def test_filter_by_entity_type(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log?entity_type=patient")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 5
        for item in data["items"]:
            assert item["entity_type"] == "patient"

    def test_filter_by_search(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log?search=medication")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert "medication" in data["items"][0]["description"].lower()

    def test_filter_by_user_id(self, admin_client, sample_activities, test_admin_user):
        response = admin_client.get(
            f"/api/v1/admin/activity-log?user_id={test_admin_user.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 7

    def test_filter_by_date_range(self, admin_client, sample_activities):
        now = datetime.utcnow()
        start = (now - timedelta(hours=6)).isoformat()
        end = now.isoformat()

        response = admin_client.get(
            f"/api/v1/admin/activity-log?start_date={start}&end_date={end}"
        )
        assert response.status_code == 200

        data = response.json()
        # Should include the 5 patient entries (0-5 hours ago) but not the
        # deleted medication (10 hours ago) or login (2 days ago)
        assert data["total"] == 5

    def test_date_range_takes_zoned_bounds(
        self, admin_client, db_session, test_admin_user
    ):
        """The page sends a local day's start and end as UTC instants."""
        # 5 to 10 December as days in New York, five hours behind UTC
        stamps = {
            "before": datetime(2026, 12, 5, 4, 59, 59),
            "first": datetime(2026, 12, 5, 5, 0, 0),
            "last": datetime(2026, 12, 11, 4, 59, 59),
            "after": datetime(2026, 12, 11, 5, 0, 0),
        }
        for name, stamp in stamps.items():
            db_session.add(
                ActivityLog(
                    user_id=test_admin_user.id,
                    action=ActionType.VIEWED,
                    entity_type=EntityType.PATIENT,
                    description=name,
                    timestamp=stamp,
                )
            )
        db_session.commit()

        response = admin_client.get(
            "/api/v1/admin/activity-log"
            "?start_date=2026-12-05T05:00:00.000Z"
            "&end_date=2026-12-11T04:59:59.999Z"
        )

        assert response.status_code == 200
        found = {item["description"] for item in response.json()["items"]}
        assert found == {"first", "last"}

    @pytest.mark.parametrize("bad", ["yesterday", "2026-13-45", "' OR 1=1 --"])
    def test_date_range_refuses_what_is_not_a_date(self, admin_client, bad):
        response = admin_client.get(
            "/api/v1/admin/activity-log", params={"start_date": bad}
        )
        assert response.status_code == 422

    def test_items_have_expected_fields(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log")
        assert response.status_code == 200

        item = response.json()["items"][0]
        assert "id" in item
        assert "user_id" in item
        assert "username" in item
        assert "action" in item
        assert "entity_type" in item
        assert "entity_type_display" in item
        assert "description" in item
        assert "timestamp" in item
        assert "ip_address" in item
        assert "user_agent" in item

    def test_items_carry_the_user_agent(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log?action=login")

        (item,) = response.json()["items"]
        assert "Firefox/131.0" in item["user_agent"]

    def test_empty_results(self, admin_client):
        response = admin_client.get("/api/v1/admin/activity-log")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 0
        assert data["items"] == []


class TestExportActivityLog:
    """Tests for GET /api/v1/admin/activity-log/export"""

    def test_returns_csv(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log/export")
        assert response.status_code == 200
        assert "text/csv" in response.headers["content-type"]
        assert "attachment" in response.headers.get("content-disposition", "")

    def test_csv_has_correct_headers(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log/export")
        content = response.text
        reader = csv.reader(io.StringIO(content))
        headers = next(reader)
        assert headers == [
            "Timestamp",
            "User",
            "Action",
            "Entity Type",
            "Entity ID",
            "Description",
            "IP Address",
            "User Agent",
            "Via",
        ]

    def test_csv_has_data_rows(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log/export")
        content = response.text
        reader = csv.reader(io.StringIO(content))
        rows = list(reader)
        # Header + 7 data rows
        assert len(rows) == 8

    def test_export_respects_filters(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log/export?action=deleted")
        content = response.text
        reader = csv.reader(io.StringIO(content))
        rows = list(reader)
        # Header + 1 filtered row
        assert len(rows) == 2

    def test_csv_has_the_user_agent(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log/export?action=login")
        rows = list(csv.reader(io.StringIO(response.text)))

        assert "Firefox/131.0" in rows[1][rows[0].index("User Agent")]

    def test_csv_cells_cannot_run_as_formulas(
        self, admin_client, db_session, test_admin_user
    ):
        formula = '=HYPERLINK("http://example.com","x")'
        db_session.add(
            ActivityLog(
                user_id=test_admin_user.id,
                action=ActionType.LOGIN,
                entity_type=EntityType.USER,
                description=formula,
                user_agent=formula,
            )
        )
        db_session.commit()

        response = admin_client.get("/api/v1/admin/activity-log/export")
        rows = list(csv.reader(io.StringIO(response.text)))

        user_agent = rows[0].index("User Agent")
        assert rows[1][5] == rows[1][user_agent] == f"'{formula}"


class TestGetActivityLogFilters:
    """Tests for GET /api/v1/admin/activity-log/filters"""

    def test_returns_filter_options(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log/filters")
        assert response.status_code == 200

        data = response.json()
        assert "actions" in data
        assert "entity_types" in data
        assert "users" in data

    def test_actions_include_all_types(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log/filters")
        data = response.json()

        action_values = [a["value"] for a in data["actions"]]
        assert "created" in action_values
        assert "deleted" in action_values
        assert "login" in action_values

    def test_entity_types_have_display_names(self, admin_client, sample_activities):
        response = admin_client.get("/api/v1/admin/activity-log/filters")
        data = response.json()

        entity_map = {et["value"]: et["label"] for et in data["entity_types"]}
        assert entity_map["patient"] == "Patient"
        assert entity_map["lab_result"] == "Lab Result"

    def test_entity_types_are_sorted_by_display_name(self, admin_client):
        response = admin_client.get("/api/v1/admin/activity-log/filters")

        labels = [option["label"] for option in response.json()["entity_types"]]
        assert labels == sorted(labels, key=str.casefold)
        assert "Medical Equipment" in labels

    @pytest.mark.parametrize(
        "constants, listed",
        [
            (EntityType, EntityType.get_all_types),
            (ActionType, ActionType.get_all_actions),
        ],
    )
    def test_every_constant_is_offered_as_a_filter(self, constants, listed):
        defined = {value for name, value in vars(constants).items() if name.isupper()}
        assert set(listed()) == defined

    def test_users_include_active_users(
        self, admin_client, sample_activities, test_admin_user
    ):
        response = admin_client.get("/api/v1/admin/activity-log/filters")
        data = response.json()

        user_ids = [u["value"] for u in data["users"]]
        assert test_admin_user.id in user_ids


class TestActivityLogAuth:
    """Tests for authorization on activity log endpoints."""

    def test_non_admin_gets_403_on_list(self, authenticated_client):
        response = authenticated_client.get("/api/v1/admin/activity-log")
        assert response.status_code == 403

    def test_non_admin_gets_403_on_export(self, authenticated_client):
        response = authenticated_client.get("/api/v1/admin/activity-log/export")
        assert response.status_code == 403

    def test_non_admin_gets_403_on_filters(self, authenticated_client):
        response = authenticated_client.get("/api/v1/admin/activity-log/filters")
        assert response.status_code == 403

    def test_unauthenticated_gets_401_on_list(self, client):
        response = client.get("/api/v1/admin/activity-log")
        assert response.status_code == 401


class TestGetActivityLogEntry:
    """Tests for GET /api/v1/admin/activity-log/{entry_id}"""

    def _entry(self, db_session, user_id, **fields):
        values = {
            "user_id": user_id,
            "action": ActionType.LOGIN,
            "entity_type": EntityType.USER,
            "description": "User logged in",
            "timestamp": datetime.utcnow(),
        }
        entry = ActivityLog(**{**values, **fields})
        db_session.add(entry)
        db_session.commit()
        db_session.refresh(entry)
        return entry

    def test_returns_the_entry_with_its_stored_details(
        self, admin_client, db_session, test_admin_user
    ):
        entry = self._entry(
            db_session,
            test_admin_user.id,
            event_metadata={"method": "sso"},
            ip_address="10.0.0.1",
        )

        response = admin_client.get(f"/api/v1/admin/activity-log/{entry.id}")

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == entry.id
        assert data["username"] == test_admin_user.username
        assert data["description"] == "User logged in"
        assert data["ip_address"] == "10.0.0.1"
        assert data["details"] == {"method": "sso"}

    # Each kind of entry that reads its metadata to fill in the response
    @pytest.mark.parametrize(
        "kind",
        [
            {},
            {"action": ActionType.LOGIN_FAILED},
            {"action": ActionType.SIGN_IN_LOCKOUT_CLEARED},
            {"actor_type": ActorType.MCP},
        ],
    )
    @pytest.mark.parametrize("stored", [None, ["not", "an", "object"], "text"])
    def test_details_are_null_when_there_is_no_object(
        self, admin_client, db_session, test_admin_user, stored, kind
    ):
        entry = self._entry(
            db_session, test_admin_user.id, event_metadata=stored, **kind
        )

        response = admin_client.get(f"/api/v1/admin/activity-log/{entry.id}")

        assert response.status_code == 200
        assert response.json()["details"] is None
        assert admin_client.get("/api/v1/admin/activity-log").status_code == 200

    def test_the_list_does_not_carry_details(
        self, admin_client, db_session, test_admin_user
    ):
        self._entry(db_session, test_admin_user.id, event_metadata={"method": "sso"})

        response = admin_client.get("/api/v1/admin/activity-log")

        assert "details" not in response.json()["items"][0]

    def test_missing_entry_is_404(self, admin_client):
        response = admin_client.get("/api/v1/admin/activity-log/999999")
        assert response.status_code == 404

    @pytest.mark.parametrize(
        "entry_id", ["0", "-1", "abc", "1.5", "99999999999999999999", "1 OR 1=1"]
    )
    def test_hostile_ids_are_refused(self, admin_client, entry_id):
        response = admin_client.get(f"/api/v1/admin/activity-log/{entry_id}")
        assert response.status_code == 422

    def test_non_admin_gets_403(
        self, authenticated_client, db_session, test_admin_user
    ):
        entry = self._entry(db_session, test_admin_user.id)

        response = authenticated_client.get(f"/api/v1/admin/activity-log/{entry.id}")

        assert response.status_code == 403

    def test_unauthenticated_gets_401(self, client):
        response = client.get("/api/v1/admin/activity-log/1")
        assert response.status_code == 401
