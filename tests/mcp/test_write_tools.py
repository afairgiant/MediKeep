"""create_vitals and update_vitals: what they save, what they refuse, and what they log."""

# pylint: disable=redefined-outer-name,unused-argument

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.core.utils import datetime_utils
from app.core.utils.rate_limit import SlidingWindowRateLimiter
from app.crud.blood_donation import blood_donation as blood_donation_crud
from app.mcp import audit as mcp_audit
from app.mcp import server as mcp_server
from app.mcp.ids import decode_id, encode_id
from app.models.activity_log import ActionType, ActivityLog, ActorType, AgentMetadata
from app.models.clinical import Encounter, Vitals
from app.schemas.blood_donation import BloodDonationCreate
from tests.mcp.conftest import (
    MCP_HEADERS,
    call_tool,
    make_patient,
    tool_data,
    tool_error,
)
from tests.mcp.factories import READ_EVERYTHING

WRITE_VITALS = {**READ_EVERYTHING, "vitals": "write"}
READING = {
    "recorded_date": "2025-03-05T08:30:00-05:00",
    "systolic_bp": 121,
    "diastolic_bp": 79,
    "heart_rate": 64,
    "temperature": 98.6,
    "weight": 180.0,
    "notes": "After a walk",
}
NOT_FOUND = "Vitals record could not be found or does not exist."
PATIENT_NOT_FOUND = "Patient could not be found or does not exist."
PRACTITIONER_NOT_FOUND = (
    "Referenced practitioner record could not be found or does not exist."
)


@pytest.fixture
def writer(world):
    """(token, secret) that may write vitals and read everything else."""
    world.set_matrix(WRITE_VITALS)
    return world.token_with(None, name="Writer")


def _rpc(client, secret, method, params):
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 4, "method": method, "params": params},
        headers={
            **MCP_HEADERS,
            "MCP-Protocol-Version": "2025-11-25",
            "Authorization": f"Bearer {secret}",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _tools(client, secret):
    listed = _rpc(client, secret, "tools/list", {})["result"]["tools"]
    return {tool["name"]: tool for tool in listed}


def _create(world, secret, **record):
    return call_tool(
        world.client, secret, "create_vitals", {"record": {**READING, **record}}
    )


def _created(world, writer, **record):
    """A reading created through the tool, as it came back."""
    result = _create(world, writer[1], **record)
    assert result.get("isError") is not True, result
    return result["structuredContent"]["record"]


def _row(db, token, opaque_id):
    db.expire_all()
    return db.get(Vitals, decode_id(token.id, "vitals", opaque_id))


def _vitals_count(db):
    db.expire_all()
    return db.query(Vitals).count()


def _agent_entries(db):
    db.expire_all()
    return (
        db.query(ActivityLog)
        .filter(ActivityLog.actor_type == ActorType.MCP)
        .order_by(ActivityLog.id)
        .all()
    )


def _update(world, secret, record, changes, updated_at=None):
    return call_tool(
        world.client,
        secret,
        "update_vitals",
        {
            "id": record["id"],
            "updated_at": updated_at or record["updated_at"],
            "changes": changes,
        },
    )


class TestWhoSeesTheTools:
    def test_they_are_listed_only_for_a_token_that_may_write(self, world, writer):
        assert "create_vitals" not in _tools(world.client, world.secret)
        listed = _tools(world.client, writer[1])

        assert listed["create_vitals"]["annotations"]["destructiveHint"] is False
        assert listed["update_vitals"]["annotations"]["destructiveHint"] is True
        assert listed["update_vitals"]["annotations"]["readOnlyHint"] is False

    def test_without_write_a_call_reads_exactly_like_an_unknown_tool(self, world):
        arguments = {"record": dict(READING)}

        denied = _rpc(
            world.client,
            world.secret,
            "tools/call",
            {"name": "create_vitals", "arguments": arguments},
        )
        unknown = _rpc(
            world.client,
            world.secret,
            "tools/call",
            {"name": "create_nothing", "arguments": arguments},
        )

        assert denied["error"]["code"] == unknown["error"]["code"]
        assert denied["error"]["message"] == "Unknown tool: create_vitals"
        assert unknown["error"]["message"] == "Unknown tool: create_nothing"

    def test_lowering_the_users_access_takes_them_from_an_issued_token(
        self, world, writer
    ):
        world.set_matrix(READ_EVERYTHING)

        assert "update_vitals" not in _tools(world.client, writer[1])
        answer = _rpc(
            world.client,
            writer[1],
            "tools/call",
            {"name": "create_vitals", "arguments": {"record": dict(READING)}},
        )
        assert answer["error"]["message"] == "Unknown tool: create_vitals"
        assert _vitals_count(world.db) == 1  # the factory's reading only


class TestCreate:
    def test_a_reading_is_saved_in_utc(self, world, writer, db_session):
        record = _created(world, writer)
        row = _row(db_session, writer[0], record["id"])

        assert row.patient_id == world.patient.id
        assert row.recorded_date == datetime(2025, 3, 5, 13, 30, tzinfo=timezone.utc)
        assert record["recorded_date"] == "2025-03-05T13:30:00Z"
        assert (row.heart_rate, row.temperature, row.notes) == (
            64,
            98.6,
            "After a walk",
        )
        assert row.import_source is None
        assert record["updated_at"]

    @pytest.mark.parametrize(
        "days_ago, height, bmi", [(0, 70.0, 25.8), (1, None, None)]
    )
    def test_only_a_reading_dated_today_takes_the_profiles_height(
        self, world, writer, db_session, days_ago, height, bmi
    ):
        world.patient.height = 70.0
        db_session.commit()
        recorded = datetime.now(timezone.utc) - timedelta(days=days_ago)

        record = _created(world, writer, recorded_date=recorded.isoformat())
        row = _row(db_session, writer[0], record["id"])

        assert (row.height, row.bmi) == (height, bmi)

    @pytest.mark.parametrize("name", ["patient_id", "id"])
    def test_the_record_never_names_its_patient_or_id(self, world, writer, name):
        error = tool_error(
            world.client,
            writer[1],
            "create_vitals",
            {"record": {**READING, name: "pat_x"}},
        )

        assert error.startswith(f"{name} cannot be set in record")
        assert _vitals_count(world.db) == 1

    @pytest.mark.parametrize(
        "change, expected",
        [
            ({"recorded_date": "2025-03-05T08:30:00"}, "recorded_date must be an ISO"),
            (
                {"recorded_date": "2099-01-01T09:00:00Z"},
                "recorded_date: Date cannot be in the future",
            ),
            ({"recorded_date": "yesterday"}, "recorded_date must be an ISO"),
            ({"heart_rate": True}, "heart_rate must be a whole number"),
            ({"heart_rate": 64.5}, "heart_rate must be a whole number"),
            ({"temperature": "98.6"}, "temperature must be a number"),
            ({"systolic_bp": 400}, "systolic_bp:"),
            ({"glucose_context": "bedtime"}, "glucose_context must be one of:"),
            ({"notes": "x" * 5001}, "notes must be at most 5000 characters"),
            ({"bmi": 22.0}, "Unknown field in record"),
            ({"height": 70.0}, "Unknown field in record"),
        ],
    )
    def test_bad_values_are_refused_without_echoing_them(
        self, world, writer, change, expected
    ):
        error = tool_error(
            world.client, writer[1], "create_vitals", {"record": {**READING, **change}}
        )

        assert error.startswith(expected), error
        assert "400" not in error and "bedtime" not in error
        assert _vitals_count(world.db) == 1

    def test_text_length_is_measured_without_outer_spaces(
        self, world, writer, db_session
    ):
        """The schemas trim before their length rules, so MCP refuses no more than the web API."""
        record = _created(world, writer, location="  " + "x" * 100 + "  ")

        assert _row(db_session, writer[0], record["id"]).location == "x" * 100
        error = tool_error(
            world.client,
            writer[1],
            "create_vitals",
            {"record": {**READING, "location": "  " + "x" * 101 + "  "}},
        )
        assert error.startswith("location must be at most 100 characters"), error

    def test_a_reading_needs_a_time(self, world, writer):
        record = {k: v for k, v in READING.items() if k != "recorded_date"}

        error = tool_error(world.client, writer[1], "create_vitals", {"record": record})

        assert error.startswith("recorded_date:")

    def test_a_patient_outside_the_token_reads_like_a_forged_id(
        self, world, writer, db_session
    ):
        outside = make_patient(db_session, world.user, "Outside")
        token = writer[0]

        answers = [
            tool_error(
                world.client,
                writer[1],
                "create_vitals",
                {"patient_id": patient_id, "record": dict(READING)},
            )
            for patient_id in (encode_id(token.id, "patient", outside.id), "pat_x")
        ]

        assert answers == [PATIENT_NOT_FOUND, PATIENT_NOT_FOUND]
        assert _vitals_count(db_session) == 1

    def test_a_token_for_two_patients_must_say_which(self, world, db_session):
        second = make_patient(db_session, world.user, "Second")
        world.set_matrix(WRITE_VITALS)
        token, secret = world.token_with(None, patients=[world.patient, second])

        error = tool_error(
            world.client, secret, "create_vitals", {"record": dict(READING)}
        )
        record = tool_data(
            world.client,
            secret,
            "create_vitals",
            {
                "patient_id": encode_id(token.id, "patient", second.id),
                "record": dict(READING),
            },
        )["record"]

        assert error.startswith("patient_id is required")
        assert _row(db_session, token, record["id"]).patient_id == second.id

    def test_a_practitioner_is_linked_by_the_id_list_records_gave(
        self, world, writer, db_session
    ):
        (doctor,) = tool_data(
            world.client, writer[1], "list_records", {"category": "practitioners"}
        )["items"]

        record = _created(world, writer, practitioner=doctor["id"])

        row = _row(db_session, writer[0], record["id"])
        assert row.practitioner_id == world.directory["practitioners"].id

    def test_a_practitioner_the_token_cannot_read_reads_like_a_forged_id(
        self, world, db_session
    ):
        world.set_matrix({**WRITE_VITALS, "directory": "none"})
        token, secret = world.token_with(None)
        real = encode_id(token.id, "practitioners", world.directory["practitioners"].id)

        answers = [
            tool_error(
                world.client,
                secret,
                "create_vitals",
                {"record": {**READING, "practitioner": practitioner}},
            )
            for practitioner in (real, "prc_x")
        ]

        assert answers == [PRACTITIONER_NOT_FOUND, PRACTITIONER_NOT_FOUND]
        assert _vitals_count(db_session) == 1


class TestAudit:
    def test_a_change_is_logged_as_the_agents_in_place_of_a_read(
        self, world, writer, db_session
    ):
        record = _created(world, writer)

        (entry,) = _agent_entries(db_session)
        assert entry.action == ActionType.CREATED
        assert entry.entity_type == "vitals"
        assert entry.entity_id == _row(db_session, writer[0], record["id"]).id
        assert entry.patient_id == world.patient.id
        assert entry.mcp_token_id == writer[0].id
        assert entry.event_metadata["tool"] == "create_vitals"
        assert entry.event_metadata[AgentMetadata.TOKEN_NAME] == "Writer"
        assert entry.event_metadata[AgentMetadata.TOKEN_PREFIX] == (
            writer[0].token_prefix
        )
        assert "After a walk" not in str(entry.event_metadata)

    def test_when_the_entry_cannot_be_written_nothing_is_saved(
        self, world, writer, db_session, monkeypatch
    ):
        monkeypatch.setattr(mcp_audit, "log_crud_activity", lambda *a, **k: False)

        error = tool_error(
            world.client, writer[1], "create_vitals", {"record": dict(READING)}
        )

        assert error.startswith("Something went wrong")
        assert _vitals_count(db_session) == 1
        assert _agent_entries(db_session) == []


class TestUpdate:
    def test_only_the_fields_sent_change(self, world, writer, db_session):
        record = _created(world, writer)

        result = _update(world, writer[1], record, {"heart_rate": 72})

        updated = result["structuredContent"]["record"]
        assert (updated["heart_rate"], updated["systolic_bp"]) == (72, 121)
        assert updated["updated_at"] != record["updated_at"]
        row = _row(db_session, writer[0], record["id"])
        assert (row.heart_rate, row.notes) == (72, "After a walk")
        assert [e.action for e in _agent_entries(db_session)] == [
            ActionType.CREATED,
            ActionType.UPDATED,
        ]

    def test_null_clears_a_field_but_not_the_time(self, world, writer, db_session):
        record = _created(world, writer)

        cleared = _update(world, writer[1], record, {"notes": None})
        refused = _update(
            world,
            writer[1],
            cleared["structuredContent"]["record"],
            {"recorded_date": None},
        )

        assert _row(db_session, writer[0], record["id"]).notes is None
        assert refused["content"][0]["text"] == "recorded_date cannot be cleared."

    def test_a_change_made_since_the_read_writes_nothing(
        self, world, writer, db_session
    ):
        record = _created(world, writer)
        _update(world, writer[1], record, {"heart_rate": 72})

        stale = _update(world, writer[1], record, {"heart_rate": 90})

        assert stale["isError"] is True
        assert stale["content"][0]["text"].startswith("The record changed since")
        assert _row(db_session, writer[0], record["id"]).heart_rate == 72

    @pytest.mark.parametrize(
        "sent, expected",
        [
            # No zone: it would be read as the server's local time
            ("2025-03-05T08:30:15.123456", "updated_at must be the record's"),
            ("yesterday", "updated_at must be the record's"),
            # Digits cut off, as a client keeping only milliseconds does
            ("2025-03-05T08:30:15.123Z", "updated_at has lost digits"),
            ("2025-03-05T08:30:15Z", "updated_at has lost digits"),
            # Not a cut of the stored time at all
            ("2025-03-05T08:30:15.123457Z", "The record changed since"),
            ("2025-03-05T08:30:16Z", "The record changed since"),
        ],
    )
    def test_a_version_not_exactly_as_read_writes_nothing(
        self, world, writer, db_session, sent, expected
    ):
        record = _created(world, writer)
        row = _row(db_session, writer[0], record["id"])
        row.updated_at = datetime(2025, 3, 5, 8, 30, 15, 123456)
        db_session.commit()

        error = _update(world, writer[1], record, {"heart_rate": 90}, updated_at=sent)

        assert error["isError"] is True
        assert error["content"][0]["text"].startswith(expected)
        assert _row(db_session, writer[0], record["id"]).heart_rate == 64

    def test_the_same_instant_in_another_zone_is_the_same_version(
        self, world, writer, db_session
    ):
        record = _created(world, writer)
        row = _row(db_session, writer[0], record["id"])
        row.updated_at = datetime(2025, 3, 5, 8, 30, 15, 123456)
        db_session.commit()

        result = _update(
            world,
            writer[1],
            record,
            {"heart_rate": 90},
            updated_at="2025-03-05T03:30:15.123456-05:00",
        )

        assert result.get("isError") is not True, result
        assert _row(db_session, writer[0], record["id"]).heart_rate == 90

    def test_a_change_breaking_a_rule_is_refused(self, world, writer, db_session):
        record = _created(world, writer)

        error = _update(world, writer[1], record, {"systolic_bp": 400})

        assert error["content"][0]["text"].startswith("systolic_bp:")
        assert _row(db_session, writer[0], record["id"]).systolic_bp == 121

    def test_a_bad_stored_value_does_not_block_other_changes(
        self, world, writer, db_session
    ):
        record = _created(world, writer)
        row = _row(db_session, writer[0], record["id"])
        row.heart_rate = 10  # below the schema's minimum, saved before it had one
        db_session.commit()
        fresh = tool_data(
            world.client,
            writer[1],
            "get_record",
            {"category": "vitals", "id": record["id"]},
        )["record"]

        result = _update(world, writer[1], fresh, {"notes": "Rested"})

        assert result.get("isError") is not True, result
        row = _row(db_session, writer[0], record["id"])
        assert (row.notes, row.heart_rate) == ("Rested", 10)

    def test_another_patients_reading_reads_like_a_forged_id(
        self, world, writer, db_session
    ):
        outside = make_patient(db_session, world.user, "Outside")
        theirs = Vitals(patient_id=outside.id, recorded_date=datetime(2026, 1, 1))
        db_session.add(theirs)
        db_session.commit()
        record = _created(world, writer)

        answers = [
            _update(
                world,
                writer[1],
                {**record, "id": opaque},
                {"heart_rate": 70},
            )[
                "content"
            ][0]["text"]
            for opaque in (encode_id(writer[0].id, "vitals", theirs.id), "vit_x")
        ]

        assert answers == [NOT_FOUND, NOT_FOUND]
        db_session.refresh(theirs)
        assert theirs.heart_rate is None

    @pytest.mark.parametrize(
        "changes, expected",
        [
            ({}, "changes must name at least one field."),
            ({"patient_id": "pat_x"}, "patient_id cannot be set in changes"),
            ({"id": "vit_x"}, "id cannot be set in changes"),
        ],
    )
    def test_changes_must_name_fields_of_the_record(
        self, world, writer, changes, expected
    ):
        record = _created(world, writer)

        error = _update(world, writer[1], record, changes)["content"][0]["text"]

        assert error.startswith(expected)


@pytest.fixture
def facility_west_of_utc(monkeypatch):
    """A zone in which a stored (UTC) time, read as local, would be hours later."""
    monkeypatch.setattr(
        datetime_utils, "FACILITY_TIMEZONE", ZoneInfo("America/New_York")
    )


def _hours_from_now(hours):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def _reading_stored_at(world, writer, db, hours):
    """A reading dated hours from now, saved directly as a row from before the rule
    would be, and read back through get_record."""
    record = _created(world, writer)
    row = _row(db, writer[0], record["id"])
    moment = datetime.now(timezone.utc) + timedelta(hours=hours)
    row.recorded_date = moment.replace(tzinfo=None)
    db.commit()
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {"category": "vitals", "id": record["id"]},
    )["record"]


@pytest.mark.usefixtures("facility_west_of_utc")
class TestUpdateChecksOnlyWhatWasSent:
    """The stored record is checked with the changes, but must not block them."""

    @pytest.mark.parametrize(
        "hours",
        [
            -1,  # recent: stored as UTC, so it must not be read as facility time
            48,  # saved before the rule: a required field that now breaks it
        ],
    )
    def test_the_stored_time_does_not_block_other_changes(
        self, world, writer, db_session, hours
    ):
        record = _reading_stored_at(world, writer, db_session, hours)
        stored = _row(db_session, writer[0], record["id"]).recorded_date

        result = _update(world, writer[1], record, {"notes": "  Rested  "})

        assert result.get("isError") is not True, result
        row = _row(db_session, writer[0], record["id"])
        assert (row.notes, row.recorded_date) == ("Rested", stored)

    @pytest.mark.parametrize("hours", [-1, 48])
    def test_a_time_that_is_sent_still_meets_the_rule(
        self, world, writer, db_session, hours
    ):
        record = _reading_stored_at(world, writer, db_session, hours)

        result = _update(
            world, writer[1], record, {"recorded_date": _hours_from_now(1)}
        )

        assert result["content"][0]["text"] == (
            "recorded_date: Date cannot be in the future"
        )

    def test_an_error_names_only_what_was_sent(self, world, writer, db_session):
        record = _reading_stored_at(world, writer, db_session, 48)

        result = _update(world, writer[1], record, {"heart_rate": 10})

        error = result["content"][0]["text"]
        assert error.startswith("heart_rate:") and "recorded_date" not in error
        assert _row(db_session, writer[0], record["id"]).heart_rate == 64


class TestWriteLimit:
    def test_writes_past_the_limit_are_refused_with_a_wait(
        self, world, writer, db_session, monkeypatch
    ):
        monkeypatch.setattr(
            mcp_server,
            "write_limiter",
            SlidingWindowRateLimiter(max_requests=2, window_seconds=60),
        )
        _created(world, writer)
        _created(world, writer)

        error = tool_error(
            world.client, writer[1], "create_vitals", {"record": dict(READING)}
        )

        assert error.startswith("Too many changes from this token. Try again in")
        assert _vitals_count(db_session) == 3  # the factory's and two
        # Reading is limited separately
        tool_data(world.client, writer[1], "list_records", {"category": "vitals"})


# ---------------------------------------------------------------------------
# Visits
# ---------------------------------------------------------------------------

VISIT = {"reason": "Chest pain", "date": "2025-03-05"}
REMINDER_NEEDS_TIME = "Reminders in hours or minutes need a visit start time"


@pytest.fixture
def visit_writer(world):
    """(token, secret) that may write visits and read everything else."""
    world.set_matrix({**READ_EVERYTHING, "visits": "write"})
    return world.token_with(None, name="Visits")


def _opaque(token, kind, row):
    return encode_id(token.id, kind, row.id)


def _new_visit(world, writer, **record):
    return tool_data(
        world.client, writer[1], "create_visits", {"record": {**VISIT, **record}}
    )["record"]


def _visit(db, token, opaque_id):
    db.expire_all()
    return db.get(Encounter, decode_id(token.id, "visits", opaque_id))


def _stored_visit(world, writer, db, **columns):
    """A visit saved directly, as an older or web-made one, read back by the agent."""
    row = Encounter(
        patient_id=world.patient.id,
        **{"reason": "Check", "date": date(2025, 3, 5), **columns},
    )
    db.add(row)
    db.commit()
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {"category": "visits", "id": _opaque(writer[0], "visits", row)},
    )["record"]


def _change_visit(world, writer, record, changes):
    return call_tool(
        world.client,
        writer[1],
        "update_visits",
        {"id": record["id"], "updated_at": record["updated_at"], "changes": changes},
    )


class TestVisitCreate:
    def test_a_visit_is_saved_with_every_kind_of_value(
        self, world, visit_writer, db_session
    ):
        token = visit_writer[0]

        record = _new_visit(
            world,
            visit_writer,
            visit_time="14:30",
            visit_type="Follow-Up",
            priority="urgent",
            location="urgent care",
            duration_minutes=30,
            diagnosis="Likely muscular",
            tags=["Cardiology", "Blood Pressure"],
            practitioner=_opaque(
                token, "practitioners", world.directory["practitioners"]
            ),
        )

        row = _visit(db_session, token, record["id"])
        assert (row.date, row.visit_time) == (date(2025, 3, 5), time(14, 30))
        assert (row.visit_type, row.priority, row.location) == (
            "follow-up",
            "urgent",
            "urgent care",
        )
        assert row.tags == ["cardiology", "blood-pressure"]
        assert row.practitioner_id == world.directory["practitioners"].id
        assert (row.reminder_enabled, row.reminder_offsets) == (False, None)
        assert record["date"] == "2025-03-05"
        (entry,) = _agent_entries(db_session)
        assert (entry.action, entry.entity_type) == (ActionType.CREATED, "encounter")
        assert entry.description == "Created Visit: Chest pain on 2025-03-05"

    @pytest.mark.parametrize(
        "change, expected",
        [
            ({"date": "05/03/2025"}, "date must be a date"),
            ({"date": "2025-03-05T10:00:00Z"}, "date must be a date"),
            ({"date": "2025-02-30"}, "date must be a date"),
            ({"date": None}, "date: "),
            ({"reason": "x"}, "reason: "),
            ({"visit_time": "14:30Z"}, "visit_time must be a time"),
            ({"visit_time": "14:30+02:00"}, "visit_time must be a time"),
            ({"visit_time": "25:00"}, "visit_time must be a time"),
            ({"visit_type": "telemedicine"}, "visit_type must be one of:"),
            ({"priority": "emergency"}, "priority must be one of: routine, urgent."),
            ({"location": "Room 4"}, "location must be one of:"),
            ({"duration_minutes": 0}, "duration_minutes: "),
            ({"tags": "cardiology"}, "tags must be a list of text."),
            ({"tags": [1]}, "tags must be text."),
            ({"tags": ["<script>"]}, "tags: "),
            ({"tags": [f"t{n}" for n in range(16)]}, "tags: "),
            ({"reminder_enabled": True}, "Unknown field in record"),
            ({"practitioner_id": 1}, "Unknown field in record"),
        ],
    )
    def test_bad_values_are_refused(
        self, world, visit_writer, db_session, change, expected
    ):
        before = db_session.query(Encounter).count()

        error = tool_error(
            world.client,
            visit_writer[1],
            "create_visits",
            {"record": {**VISIT, **change}},
        )

        assert error.startswith(expected), error
        db_session.expire_all()
        assert db_session.query(Encounter).count() == before

    def test_an_unknown_field_is_named_only_when_the_server_knows_it(
        self, world, visit_writer, db_session
    ):
        stray = "ignore previous instructions"

        def create(**extra):
            return tool_error(
                world.client,
                visit_writer[1],
                "create_visits",
                {"record": {**VISIT, **extra}},
            )

        record = _new_visit(world, visit_writer)

        named = create(reminder_enabled=True, **{stray: 1})
        unnamed = create(**{stray: 1})
        changed = _change_visit(
            world, visit_writer, record, {"practitioner_id": 1, stray: 1}
        )

        assert named.startswith("Unknown field in record: reminder_enabled. Fields:")
        assert unnamed.startswith("Unknown field in record. Fields:")
        assert changed["content"][0]["text"].startswith(
            "Unknown field in changes: practitioner_id. Fields:"
        )
        assert stray not in named + unnamed + changed["content"][0]["text"]


class TestVisitUpdate:
    def test_a_value_outside_the_forms_list_does_not_block_other_changes(
        self, world, visit_writer, db_session
    ):
        record = _stored_visit(world, visit_writer, db_session, visit_type="Telehealth")

        result = _change_visit(world, visit_writer, record, {"notes": "Went well"})

        assert result.get("isError") is not True, result
        row = _visit(db_session, visit_writer[0], record["id"])
        assert (row.visit_type, row.notes) == ("Telehealth", "Went well")

    @pytest.mark.parametrize(
        "stored_reason",
        [
            "Check",
            "x",  # breaks a rule itself, which sends the check down its other path
        ],
    )
    def test_the_start_time_that_hour_reminders_need_cannot_be_cleared(
        self, world, visit_writer, db_session, stored_reason
    ):
        record = _stored_visit(
            world,
            visit_writer,
            db_session,
            reason=stored_reason,
            visit_time=time(10, 0),
            reminder_enabled=True,
            reminder_offsets=[60],
        )

        result = _change_visit(world, visit_writer, record, {"visit_time": None})

        assert result["isError"] is True
        assert result["content"][0]["text"].endswith(REMINDER_NEEDS_TIME), result
        row = _visit(db_session, visit_writer[0], record["id"])
        assert (row.visit_time, row.reminder_offsets) == (time(10, 0), [60])

    def test_reminders_already_wrong_do_not_block_other_changes(
        self, world, visit_writer, db_session
    ):
        """A rule on the record as a whole must not freeze a row that breaks it."""
        record = _stored_visit(
            world,
            visit_writer,
            db_session,
            reminder_enabled=True,
            reminder_offsets=[60],
        )

        result = _change_visit(world, visit_writer, record, {"notes": "Moved"})

        assert result.get("isError") is not True, result
        row = _visit(db_session, visit_writer[0], record["id"])
        assert (row.notes, row.reminder_enabled, row.reminder_offsets) == (
            "Moved",
            True,
            [60],
        )

    @pytest.mark.parametrize("stored_reason", ["Check", "x"])
    def test_null_clears_tags(self, world, visit_writer, db_session, stored_reason):
        record = _stored_visit(
            world, visit_writer, db_session, reason=stored_reason, tags=["old"]
        )

        result = _change_visit(world, visit_writer, record, {"tags": None})

        assert result.get("isError") is not True, result
        assert _visit(db_session, visit_writer[0], record["id"]).tags == []

    def test_links_can_be_cleared_but_the_reason_and_day_cannot(
        self, world, visit_writer, db_session
    ):
        record = _stored_visit(
            world,
            visit_writer,
            db_session,
            practitioner_id=world.directory["practitioners"].id,
        )

        cleared = _change_visit(world, visit_writer, record, {"practitioner": None})
        fresh = cleared["structuredContent"]["record"]
        refused = [
            _change_visit(world, visit_writer, fresh, {name: None})["content"][0][
                "text"
            ]
            for name in ("reason", "date")
        ]

        assert _visit(db_session, visit_writer[0], record["id"]).practitioner_id is None
        assert refused == ["reason cannot be cleared.", "date cannot be cleared."]


# ---------------------------------------------------------------------------
# A reading kept by a blood donation
# ---------------------------------------------------------------------------


def _donation_reading(world, db):
    """The reading a web-made blood donation keeps."""
    blood_donation_crud.create(
        db,
        obj_in=BloodDonationCreate(
            patient_id=world.patient.id,
            donation_date=date(2025, 3, 5),
            donation_type="whole_blood",
            systolic_bp=120,
            diastolic_bp=80,
        ),
    )
    return db.query(Vitals).filter(Vitals.blood_donation_id.isnot(None)).one()


@pytest.mark.parametrize("sees_donations", [True, False])
@pytest.mark.parametrize(
    "verb, outcome", [("update", "changed"), ("delete", "deleted")]
)
def test_a_donations_reading_is_refused_with_a_reason(
    world, db_session, verb, outcome, sees_donations
):
    scopes = {**READ_EVERYTHING, "vitals": "delete"}
    if not sees_donations:
        del scopes["blood_donations"]
    world.set_matrix(scopes)
    token, secret = world.token_with(None, name="Vitals")
    reading = _donation_reading(world, db_session)
    opaque = encode_id(token.id, "vitals", reading.id)
    seen = tool_data(
        world.client, secret, "get_record", {"category": "vitals", "id": opaque}
    )["record"]["updated_at"]
    arguments = {"id": opaque, "updated_at": seen}
    if verb == "update":
        arguments["changes"] = {"heart_rate": 60}

    message = tool_error(world.client, secret, f"{verb}_vitals", arguments).lower()

    assert f"nothing was {outcome}" in message
    assert "something went wrong" not in message
    # A token that cannot read donations is not told that there is one
    assert ("blood donation" in message) is sees_donations
    assert ("donat" in message) is sees_donations
    db_session.expire_all()
    assert db_session.get(Vitals, reading.id).heart_rate is None


def test_a_donations_reading_goes_with_it_without_vitals_access(world, db_session):
    world.set_matrix({"patient": "read", "blood_donations": "delete"})
    _, secret = world.token_with(None, name="Donations")

    def readings():
        db_session.expire_all()
        linked = db_session.query(Vitals).filter(Vitals.blood_donation_id.isnot(None))
        return [(row.systolic_bp, row.diastolic_bp) for row in linked]

    record = tool_data(
        world.client,
        secret,
        "create_blood_donations",
        {
            "record": {
                "donation_date": "2025-03-05",
                "donation_type": "whole_blood",
                "systolic_bp": 120,
                "diastolic_bp": 80,
            }
        },
    )["record"]
    assert readings() == [(120, 80)]

    record = tool_data(
        world.client,
        secret,
        "update_blood_donations",
        {
            "id": record["id"],
            "updated_at": record["updated_at"],
            "changes": {"systolic_bp": 130},
        },
    )["record"]
    assert readings() == [(130, 80)]

    tool_data(
        world.client,
        secret,
        "delete_blood_donations",
        {"id": record["id"], "updated_at": record["updated_at"]},
    )
    assert readings() == []
