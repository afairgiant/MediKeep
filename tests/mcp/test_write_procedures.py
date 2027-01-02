"""Procedure create and update tools: values, the date and status rules, links, old rows."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from datetime import date, timedelta

import pytest

from app.mcp.ids import decode_id, encode_id
from app.models.activity_log import ActionType, EntityType
from app.models.associations import EncounterProcedure
from app.models.clinical import Condition
from app.models.procedures import Procedure
from tests.mcp.conftest import call_tool, make_patient, tool_data, tool_error
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_write_tools import _agent_entries, _opaque, _rpc, _tools

TODAY = date.today()
YESTERDAY = TODAY - timedelta(days=1)
TOMORROW = TODAY + timedelta(days=1)
PROC = {
    "procedure_name": "Appendectomy",
    "date": YESTERDAY.isoformat(),
    "status": "completed",
}
WRITE_PROCEDURES = {**READ_EVERYTHING, "procedures": "write"}
NOT_FOUND = "Procedure record could not be found or does not exist."
PRACTITIONER_NOT_FOUND = (
    "Referenced practitioner record could not be found or does not exist."
)
FUTURE_COMPLETED = "Procedure date cannot be in the future for completed procedures"
FUTURE_IN_PROGRESS = "Procedure date cannot be in the future for in_progress procedures"
TOO_FAR = "Procedure date cannot be more than 10 years in the future"


@pytest.fixture
def proc_writer(world):
    """(token, secret) that may write procedures and read everything else."""
    world.set_matrix(WRITE_PROCEDURES)
    return world.token_with(None, name="Procedures")


def _new_proc(world, writer, **record):
    return tool_data(
        world.client, writer[1], "create_procedures", {"record": {**PROC, **record}}
    )["record"]


def _proc(db, token, opaque_id):
    db.expire_all()
    return db.get(Procedure, decode_id(token.id, "procedures", opaque_id))


def _stored_proc(world, writer, db, **columns):
    """A procedure saved directly, as an older or web-made one, read back."""
    row = Procedure(
        patient_id=world.patient.id,
        **{
            "procedure_name": "Colonoscopy",
            "date": date(2025, 1, 10),
            "status": "completed",
            **columns,
        },
    )
    db.add(row)
    db.commit()
    return _read(world, writer, row)


def _read(world, writer, row):
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {"category": "procedures", "id": _opaque(writer[0], "procedures", row)},
    )["record"]


def _change_proc(world, writer, record, changes, updated_at="read"):
    return call_tool(
        world.client,
        writer[1],
        "update_procedures",
        {
            "id": record["id"],
            "updated_at": record["updated_at"] if updated_at == "read" else updated_at,
            "changes": changes,
        },
    )


def _error_of(result):
    return result["content"][0]["text"]


def _directory_id(world, writer, category):
    (item,) = tool_data(
        world.client, writer[1], "list_records", {"category": category}
    )["items"]
    return item["id"]


class TestWhoSeesTheTools:
    def test_they_are_listed_only_for_a_token_that_may_write(self, world, proc_writer):
        assert "create_procedures" not in _tools(world.client, world.secret)

        listed = _tools(world.client, proc_writer[1])

        assert listed["create_procedures"]["annotations"]["destructiveHint"] is False
        assert listed["update_procedures"]["annotations"]["destructiveHint"] is True

    def test_writing_another_kind_does_not_grant_them(self, world):
        world.set_matrix({**READ_EVERYTHING, "medications": "write"})
        _, secret = world.token_with(None)

        answer = _rpc(
            world.client,
            secret,
            "tools/call",
            {"name": "create_procedures", "arguments": {"record": dict(PROC)}},
        )

        assert "create_procedures" not in _tools(world.client, secret)
        assert answer["error"]["message"] == "Unknown tool: create_procedures"

    def test_the_tools_offer_the_fields_and_no_condition(self, world, proc_writer):
        listed = _tools(world.client, proc_writer[1])

        create = listed["create_procedures"]["inputSchema"]["properties"]["record"]
        update = listed["update_procedures"]["inputSchema"]["properties"]["changes"]
        assert sorted(create["required"]) == ["date", "procedure_name", "status"]
        assert set(update["properties"]) == {
            "procedure_name",
            "procedure_type",
            "procedure_code",
            "date",
            "status",
            "outcome",
            "description",
            "notes",
            "facility",
            "procedure_setting",
            "procedure_complications",
            "procedure_duration",
            "anesthesia_type",
            "anesthesia_notes",
            "tags",
            "practitioner",
        }
        # The backend's own lists, which are also the web form's
        assert update["properties"]["status"]["enum"] == [
            "scheduled",
            "in_progress",
            "completed",
            "cancelled",
            "postponed",
        ]
        assert update["properties"]["outcome"]["enum"] == [
            "successful",
            "abnormal",
            "complications",
            "inconclusive",
            "pending",
            None,
        ]
        # What a procedure always has cannot be cleared; the rest can
        for name in ("procedure_name", "date", "status"):
            assert update["properties"][name]["type"] == "string"
        assert "null" in update["properties"]["outcome"]["type"]
        assert "null" in update["properties"]["procedure_duration"]["type"]
        assert update["properties"]["procedure_complications"]["maxLength"] == 500
        assert update["properties"]["procedure_name"]["maxLength"] == 300


class TestProcedureCreate:
    def test_a_procedure_is_saved_with_every_kind_of_value(
        self, world, proc_writer, db_session
    ):
        token = proc_writer[0]

        record = _new_proc(
            world,
            proc_writer,
            procedure_name="Appendectomy",
            procedure_type="Surgical",
            procedure_code="44950",
            date="2025-03-01",
            status="Completed",
            outcome="Successful",
            description="Laparoscopic",
            notes="Went well",
            facility="General Hospital",
            procedure_setting="Inpatient",
            procedure_complications="None",
            procedure_duration=45,
            anesthesia_type="General",
            anesthesia_notes="No reaction",
            tags=["Surgery"],
            practitioner=_opaque(
                token, "practitioners", world.directory["practitioners"]
            ),
        )

        row = _proc(db_session, token, record["id"])
        assert (row.procedure_name, row.procedure_type, row.procedure_code) == (
            "Appendectomy",
            "Surgical",
            "44950",
        )
        assert (row.date, row.status, row.outcome) == (
            date(2025, 3, 1),
            "completed",
            "successful",
        )
        assert (row.description, row.notes) == ("Laparoscopic", "Went well")
        assert (row.facility, row.procedure_setting) == (
            "General Hospital",
            "Inpatient",
        )
        assert row.procedure_complications == "None"
        assert row.procedure_duration == 45
        assert (row.anesthesia_type, row.anesthesia_notes) == (
            "General",
            "No reaction",
        )
        assert row.tags == ["surgery"]
        assert row.patient_id == world.patient.id
        assert row.practitioner_id == world.directory["practitioners"].id
        assert row.condition_id is None
        assert record["status"] == "completed"
        assert record["procedure_duration"] == 45

    def test_the_status_is_never_filled_in(self, world, proc_writer, db_session):
        before = db_session.query(Procedure).count()

        error = tool_error(
            world.client,
            proc_writer[1],
            "create_procedures",
            {"record": {"procedure_name": "Appendectomy", "date": TODAY.isoformat()}},
        )

        assert "status" in error
        assert db_session.query(Procedure).count() == before

    def test_text_of_only_spaces_is_no_value_and_other_text_is_trimmed(
        self, world, proc_writer, db_session
    ):
        record = _new_proc(
            world,
            proc_writer,
            procedure_name="  Appendectomy  ",
            procedure_type=" surgical ",
            notes="   ",
            description="",
            facility="  General Hospital ",
            anesthesia_notes="  \t ",
        )

        row = _proc(db_session, proc_writer[0], record["id"])
        assert (row.procedure_name, row.procedure_type, row.facility) == (
            "Appendectomy",
            "surgical",
            "General Hospital",
        )
        assert (row.notes, row.description, row.anesthesia_notes) == (None, None, None)
        assert record["facility"] == "General Hospital"
        assert record["notes"] is None

    def test_a_name_of_only_spaces_is_refused_and_one_at_the_limit_is_not(
        self, world, proc_writer, db_session
    ):
        before = db_session.query(Procedure).count()

        error = tool_error(
            world.client,
            proc_writer[1],
            "create_procedures",
            {"record": {**PROC, "procedure_name": "   "}},
        )
        padded = _new_proc(world, proc_writer, procedure_name=f"  {'P' * 300}  ")

        assert "procedure_name: String should have at least 2" in error
        assert db_session.query(Procedure).count() == before + 1
        row = _proc(db_session, proc_writer[0], padded["id"])
        assert row.procedure_name == "P" * 300

    @pytest.mark.parametrize(
        "extra",
        [
            {"status": "scheduled", "date": TOMORROW.isoformat()},
            {"status": "postponed", "date": TOMORROW.isoformat()},
            {"status": "cancelled", "date": TOMORROW.isoformat()},
            {"status": "scheduled", "date": YESTERDAY.isoformat()},
            {"status": "in_progress", "date": TODAY.isoformat()},
            {"status": "completed", "date": TODAY.isoformat()},
            {
                "status": "scheduled",
                "date": (TODAY + timedelta(days=3650)).isoformat(),
            },
        ],
    )
    def test_a_date_that_fits_the_status_is_saved(self, world, proc_writer, extra):
        record = _new_proc(world, proc_writer, **extra)

        assert record["id"]

    @pytest.mark.parametrize(
        "extra, expected",
        [
            (
                {"status": "completed", "date": TOMORROW.isoformat()},
                FUTURE_COMPLETED,
            ),
            (
                {"status": "in_progress", "date": TOMORROW.isoformat()},
                FUTURE_IN_PROGRESS,
            ),
            (
                {
                    "status": "scheduled",
                    "date": (TODAY + timedelta(days=3651)).isoformat(),
                },
                TOO_FAR,
            ),
            (
                {
                    "status": "cancelled",
                    "date": (TODAY + timedelta(days=3651)).isoformat(),
                },
                TOO_FAR,
            ),
        ],
    )
    def test_a_date_that_does_not_fit_the_status_is_refused(
        self, world, proc_writer, db_session, extra, expected
    ):
        before = db_session.query(Procedure).count()

        error = tool_error(
            world.client,
            proc_writer[1],
            "create_procedures",
            {"record": {**PROC, **extra}},
        )

        assert expected in error, error
        assert db_session.query(Procedure).count() == before

    @pytest.mark.parametrize(
        "change",
        [
            {"procedure_name": "P" * 300},
            {"procedure_name": "ab"},
            {"procedure_type": "t" * 50},
            {"procedure_code": "c" * 50},
            {"description": "d" * 5000},
            {"notes": "n" * 5000},
            {"facility": "f" * 300},
            {"procedure_setting": "s" * 100},
            {"procedure_complications": "c" * 500},
            {"procedure_duration": 1},
            {"procedure_duration": 2**31 - 1},
            {"anesthesia_type": "a" * 100},
            {"anesthesia_notes": "n" * 5000},
        ],
    )
    def test_values_at_the_limit_are_saved(self, world, proc_writer, change):
        record = _new_proc(world, proc_writer, **change)

        assert record["id"]

    @pytest.mark.parametrize(
        "change, expected",
        [
            ({"procedure_name": None}, "procedure_name"),
            ({"procedure_name": "a"}, "procedure_name: String should have at least 2"),
            ({"procedure_name": "P" * 301}, "procedure_name must be at most 300"),
            ({"procedure_type": "t" * 51}, "procedure_type must be at most 50"),
            ({"procedure_code": "c" * 51}, "procedure_code must be at most 50"),
            ({"date": None}, "date"),
            ({"date": "01/03/2025"}, "date must"),
            ({"date": "2025-03-01T00:00:00Z"}, "date"),
            ({"status": None}, "status"),
            ({"status": "done"}, "status must be one of:"),
            ({"status": "in-progress"}, "status must be one of:"),
            ({"outcome": "great"}, "outcome must be one of:"),
            ({"description": "d" * 5001}, "description must be at most 5000"),
            ({"notes": "n" * 5001}, "notes must be at most 5000"),
            ({"facility": "f" * 301}, "facility must be at most 300"),
            ({"procedure_setting": "s" * 101}, "procedure_setting must be at most 100"),
            (
                {"procedure_complications": "c" * 501},
                "procedure_complications must be at most 500",
            ),
            ({"procedure_duration": 0}, "procedure_duration"),
            ({"procedure_duration": -5}, "procedure_duration"),
            ({"procedure_duration": 2**31}, "procedure_duration"),
            ({"procedure_duration": 1.5}, "procedure_duration must be a whole number"),
            ({"procedure_duration": "45"}, "procedure_duration must be a"),
            ({"anesthesia_type": "a" * 101}, "anesthesia_type must be at most 100"),
            ({"anesthesia_notes": "n" * 5001}, "anesthesia_notes must be at most 5000"),
            ({"tags": "surgery"}, "tags must be a list of text."),
            ({"tags": ["bad tag!"]}, "tags: "),
            ({"tags": ["t"] * 16}, "tags: "),
            ({"patient_id": "pat_x"}, "patient_id cannot be set in record"),
            ({"practitioner_id": 1}, "Unknown field in record: practitioner_id."),
            ({"condition_id": 1}, "Unknown field in record: condition_id."),
            ({"condition": "cond_x"}, "Unknown field in record."),
        ],
    )
    def test_bad_values_are_refused(
        self, world, proc_writer, db_session, change, expected
    ):
        before = db_session.query(Procedure).count()

        error = tool_error(
            world.client,
            proc_writer[1],
            "create_procedures",
            {"record": {**PROC, **change}},
        )

        assert expected in error, error
        db_session.expire_all()
        assert db_session.query(Procedure).count() == before

    def test_a_refusal_never_repeats_the_value(self, world, proc_writer):
        secret_note = "n" * 5001

        error = tool_error(
            world.client,
            proc_writer[1],
            "create_procedures",
            {"record": {**PROC, "notes": secret_note}},
        )

        assert secret_note not in error


class TestLinksToOtherRecords:
    def test_a_procedure_is_linked_to_a_visit_by_a_token_that_writes_both(
        self, world, db_session
    ):
        world.set_matrix({**READ_EVERYTHING, "procedures": "write", "visits": "write"})
        _, secret = world.token_with(None, name="Both")
        procedure = tool_data(
            world.client, secret, "create_procedures", {"record": dict(PROC)}
        )["record"]
        visit = tool_data(
            world.client,
            secret,
            "create_visits",
            {"record": {"reason": "Surgery", "date": YESTERDAY.isoformat()}},
        )["record"]

        made = call_tool(
            world.client,
            secret,
            "create_links",
            {"links": [{"from": visit["id"], "to": procedure["id"]}]},
        )

        assert made.get("isError") is not True, made
        assert db_session.query(EncounterProcedure).count() == 1
        shown = tool_data(
            world.client,
            secret,
            "get_record",
            {"category": "procedures", "id": procedure["id"]},
        )["record"]
        assert [link["category"] for link in shown["links"]] == ["visits"]

    def test_writing_procedures_alone_offers_no_link_tools(self, world, proc_writer):
        # A pair needs write on both kinds, and no other kind is writable here
        assert "create_links" not in _tools(world.client, proc_writer[1])


class TestLinks:
    def test_a_practitioner_is_set_changed_and_cleared(
        self, world, proc_writer, db_session
    ):
        token = proc_writer[0]
        doctor = _directory_id(world, proc_writer, "practitioners")
        record = _new_proc(world, proc_writer)

        set_ = _change_proc(world, proc_writer, record, {"practitioner": doctor})
        row = _proc(db_session, token, record["id"])
        assert row.practitioner_id == world.directory["practitioners"].id
        assert set_["structuredContent"]["record"]["practitioner"]["name"]

        cleared = _change_proc(
            world,
            proc_writer,
            set_["structuredContent"]["record"],
            {"practitioner": None},
        )

        assert cleared.get("isError") is not True, cleared
        assert _proc(db_session, token, record["id"]).practitioner_id is None

    def test_a_practitioner_that_is_not_the_tokens_to_use_reads_like_a_forged_id(
        self, world, proc_writer, db_session
    ):
        token = proc_writer[0]
        pharmacy = encode_id(token.id, "pharmacies", world.directory["pharmacies"].id)
        other_tokens = encode_id(
            world.token.id, "practitioners", world.directory["practitioners"].id
        )
        record = _new_proc(world, proc_writer)
        before = db_session.query(Procedure).count()

        created = [
            tool_error(
                world.client,
                proc_writer[1],
                "create_procedures",
                {"record": {**PROC, "practitioner": practitioner}},
            )
            # forged, a pharmacy's id (a different kind), a real practitioner's id
            # as another token was given it
            for practitioner in ("prac_made-up", pharmacy, other_tokens)
        ]
        changed = _change_proc(world, proc_writer, record, {"practitioner": "prac_x"})

        assert created == [PRACTITIONER_NOT_FOUND] * 3
        assert _error_of(changed) == PRACTITIONER_NOT_FOUND
        assert db_session.query(Procedure).count() == before
        assert _proc(db_session, token, record["id"]).practitioner_id is None

    def test_a_practitioner_the_token_cannot_read_reads_like_a_forged_id(
        self, world, db_session
    ):
        world.set_matrix({**WRITE_PROCEDURES, "directory": "none"})
        token, secret = world.token_with(None)
        real = encode_id(token.id, "practitioners", world.directory["practitioners"].id)

        answers = [
            tool_error(
                world.client,
                secret,
                "create_procedures",
                {"record": {**PROC, "practitioner": opaque}},
            )
            for opaque in (real, "prac_x")
        ]

        assert answers == [PRACTITIONER_NOT_FOUND] * 2

    def test_a_token_without_directory_access_can_still_write_the_rest(
        self, world, db_session
    ):
        world.set_matrix({**WRITE_PROCEDURES, "directory": "none"})
        token, secret = world.token_with(None)

        record = tool_data(
            world.client,
            secret,
            "create_procedures",
            {"record": {**PROC, "notes": "Fine"}},
        )["record"]

        assert _proc(db_session, token, record["id"]).notes == "Fine"

    def test_a_condition_set_elsewhere_is_shown_and_left_alone(
        self, world, proc_writer, db_session
    ):
        condition = Condition(
            patient_id=world.patient.id, diagnosis="Appendicitis", status="active"
        )
        db_session.add(condition)
        db_session.commit()
        record = _stored_proc(world, proc_writer, db_session, condition_id=condition.id)
        assert record["condition"]

        error = _change_proc(world, proc_writer, record, {"condition": None})
        changed = _change_proc(world, proc_writer, record, {"notes": "Checked"})

        assert "Unknown field in changes" in _error_of(error)
        assert changed.get("isError") is not True, changed
        row = _proc(db_session, proc_writer[0], record["id"])
        assert row.condition_id == condition.id
        assert row.notes == "Checked"


class TestProcedureUpdate:
    def test_only_the_fields_sent_change(self, world, proc_writer, db_session):
        record = _stored_proc(
            world,
            proc_writer,
            db_session,
            status="scheduled",
            date=TOMORROW,
            facility="Clinic",
            notes="Keep",
            tags=["gut"],
            procedure_duration=30,
            outcome="pending",
            practitioner_id=world.directory["practitioners"].id,
        )

        result = _change_proc(
            world,
            proc_writer,
            record,
            {"status": "postponed", "procedure_setting": "Office"},
        )

        assert result.get("isError") is not True, result
        row = _proc(db_session, proc_writer[0], record["id"])
        assert (row.status, row.procedure_setting) == ("postponed", "Office")
        assert (row.procedure_name, row.date, row.facility) == (
            "Colonoscopy",
            TOMORROW,
            "Clinic",
        )
        assert (row.notes, row.tags, row.procedure_duration, row.outcome) == (
            "Keep",
            ["gut"],
            30,
            "pending",
        )
        assert row.practitioner_id == world.directory["practitioners"].id

    @pytest.mark.parametrize("field", ["procedure_name", "date", "status"])
    def test_what_a_procedure_always_has_cannot_be_cleared(
        self, world, proc_writer, db_session, field
    ):
        record = _stored_proc(world, proc_writer, db_session)

        error = tool_error(
            world.client,
            proc_writer[1],
            "update_procedures",
            {
                "id": record["id"],
                "updated_at": record["updated_at"],
                "changes": {field: None},
            },
        )

        assert error == f"{field} cannot be cleared."
        row = _proc(db_session, proc_writer[0], record["id"])
        assert (row.procedure_name, row.date, row.status) == (
            "Colonoscopy",
            date(2025, 1, 10),
            "completed",
        )

    def test_other_fields_can_be_cleared(self, world, proc_writer, db_session):
        record = _stored_proc(
            world,
            proc_writer,
            db_session,
            procedure_type="surgical",
            procedure_code="45378",
            outcome="successful",
            description="d",
            notes="n",
            facility="f",
            procedure_setting="office",
            procedure_complications="c",
            procedure_duration=20,
            anesthesia_type="local",
            anesthesia_notes="a",
            tags=["a"],
            practitioner_id=world.directory["practitioners"].id,
        )
        cleared = {
            name: None
            for name in (
                "procedure_type",
                "procedure_code",
                "outcome",
                "description",
                "notes",
                "facility",
                "procedure_setting",
                "procedure_complications",
                "procedure_duration",
                "anesthesia_type",
                "anesthesia_notes",
            )
        }

        result = _change_proc(
            world, proc_writer, record, {**cleared, "practitioner": None, "tags": None}
        )

        assert result.get("isError") is not True, result
        row = _proc(db_session, proc_writer[0], record["id"])
        assert [getattr(row, name) for name in cleared] == [None] * len(cleared)
        assert (row.practitioner_id, row.tags) == (None, [])
        assert (row.procedure_name, row.status) == ("Colonoscopy", "completed")

    @pytest.mark.parametrize(
        "stored, changes, expected",
        [
            # Only the status changes, to one the stored day does not allow
            (
                {"status": "scheduled", "date": TOMORROW},
                {"status": "completed"},
                FUTURE_COMPLETED,
            ),
            (
                {"status": "postponed", "date": TOMORROW},
                {"status": "in_progress"},
                FUTURE_IN_PROGRESS,
            ),
            # Only the day changes, to one the stored status does not allow
            (
                {"status": "completed", "date": YESTERDAY},
                {"date": TOMORROW.isoformat()},
                FUTURE_COMPLETED,
            ),
            (
                {"status": "scheduled", "date": TOMORROW},
                {"date": (TODAY + timedelta(days=3651)).isoformat()},
                TOO_FAR,
            ),
        ],
    )
    def test_the_date_and_status_are_checked_against_the_stored_other(
        self, world, proc_writer, db_session, stored, changes, expected
    ):
        record = _stored_proc(world, proc_writer, db_session, **stored)

        error = _error_of(_change_proc(world, proc_writer, record, changes))

        assert expected in error, error
        row = _proc(db_session, proc_writer[0], record["id"])
        assert [getattr(row, name) for name in stored] == list(stored.values())

    @pytest.mark.parametrize(
        "stored, changes",
        [
            # Both sent together fit, though neither fits the stored other
            (
                {"status": "scheduled", "date": TOMORROW},
                {"status": "completed", "date": TODAY.isoformat()},
            ),
            ({"status": "scheduled", "date": TOMORROW}, {"status": "cancelled"}),
            ({"status": "completed", "date": YESTERDAY}, {"status": "scheduled"}),
            ({"status": "completed", "date": YESTERDAY}, {"date": TODAY.isoformat()}),
        ],
    )
    def test_a_change_that_fits_the_other_is_saved(
        self, world, proc_writer, db_session, stored, changes
    ):
        record = _stored_proc(world, proc_writer, db_session, **stored)

        result = _change_proc(world, proc_writer, record, changes)

        assert result.get("isError") is not True, result

    @pytest.mark.parametrize(
        "stored",
        [
            {"status": "completed", "date": TOMORROW},
            {"status": None},
            {"outcome": "great"},
            {"procedure_name": "x"},
        ],
    )
    def test_a_stored_fault_does_not_block_other_changes(
        self, world, proc_writer, db_session, stored
    ):
        record = _stored_proc(world, proc_writer, db_session, **stored)

        result = _change_proc(world, proc_writer, record, {"notes": "Checked"})

        assert result.get("isError") is not True, result
        row = _proc(db_session, proc_writer[0], record["id"])
        assert row.notes == "Checked"
        assert [getattr(row, name) for name in stored] == list(stored.values())

    def test_sending_the_stored_invalid_value_back_is_still_refused(
        self, world, proc_writer, db_session
    ):
        record = _stored_proc(world, proc_writer, db_session, outcome="great")

        error = _change_proc(world, proc_writer, record, {"outcome": "great"})

        assert "outcome must be one of:" in _error_of(error)

    def test_a_stored_future_day_with_a_status_that_forbids_it_can_still_be_fixed(
        self, world, proc_writer, db_session
    ):
        record = _stored_proc(
            world, proc_writer, db_session, status="completed", date=TOMORROW
        )

        result = _change_proc(world, proc_writer, record, {"status": "scheduled"})

        assert result.get("isError") is not True, result
        assert _proc(db_session, proc_writer[0], record["id"]).status == "scheduled"

    def test_blank_text_from_before_is_left_alone_and_new_blank_text_clears(
        self, world, proc_writer, db_session
    ):
        """Rows saved before the rule keep what they hold until the field is sent."""
        record = _stored_proc(
            world,
            proc_writer,
            db_session,
            notes="   ",
            facility="  x ",
            description="",
        )

        other = _change_proc(
            world, proc_writer, record, {"procedure_setting": "Office"}
        )
        row = _proc(db_session, proc_writer[0], record["id"])
        assert (row.notes, row.facility, row.description) == ("   ", "  x ", "")

        sent = _change_proc(
            world,
            proc_writer,
            other["structuredContent"]["record"],
            {"notes": "   ", "facility": " Clinic ", "procedure_name": "  Biopsy "},
        )

        assert sent.get("isError") is not True, sent
        row = _proc(db_session, proc_writer[0], record["id"])
        assert (row.notes, row.facility, row.procedure_name) == (
            None,
            "Clinic",
            "Biopsy",
        )

    def test_a_name_changed_to_only_spaces_is_refused(
        self, world, proc_writer, db_session
    ):
        record = _stored_proc(world, proc_writer, db_session)

        error = _error_of(
            _change_proc(world, proc_writer, record, {"procedure_name": "  "})
        )

        assert "procedure_name: String should have at least 2" in error
        row = _proc(db_session, proc_writer[0], record["id"])
        assert row.procedure_name == "Colonoscopy"

    def test_a_change_made_since_the_read_writes_nothing(
        self, world, proc_writer, db_session
    ):
        record = _stored_proc(world, proc_writer, db_session, notes="Before")
        row = _proc(db_session, proc_writer[0], record["id"])
        row.notes = "Elsewhere"
        db_session.commit()

        result = _change_proc(world, proc_writer, record, {"notes": "Mine"})

        assert "The record changed since you read it" in _error_of(result)
        assert _proc(db_session, proc_writer[0], record["id"]).notes == "Elsewhere"

    def test_another_patients_procedure_reads_like_a_forged_id(
        self, world, proc_writer, db_session
    ):
        outside = make_patient(db_session, world.user, "Outside")
        theirs = Procedure(
            patient_id=outside.id,
            procedure_name="Biopsy",
            date=date(2025, 1, 1),
            status="completed",
        )
        db_session.add(theirs)
        db_session.commit()
        record = _new_proc(world, proc_writer)

        answers = [
            _error_of(
                _change_proc(
                    world, proc_writer, {**record, "id": opaque}, {"notes": "Mine"}
                )
            )
            for opaque in (
                encode_id(proc_writer[0].id, "procedures", theirs.id),
                "proc_x",
            )
        ]

        assert answers == [NOT_FOUND, NOT_FOUND]
        db_session.refresh(theirs)
        assert theirs.notes is None


class TestAudit:
    def test_a_create_and_an_update_are_logged_as_the_agents(
        self, world, proc_writer, db_session
    ):
        record = _new_proc(world, proc_writer, notes="Private detail")

        _change_proc(world, proc_writer, record, {"facility": "General Hospital"})

        created, updated = _agent_entries(db_session)
        assert (created.action, updated.action) == (
            ActionType.CREATED,
            ActionType.UPDATED,
        )
        assert created.entity_type == updated.entity_type == EntityType.PROCEDURE
        assert created.description == "Created Procedure: Appendectomy"
        assert updated.description.startswith("Updated Procedure: Appendectomy")
        assert created.patient_id == world.patient.id
        assert created.mcp_token_id == proc_writer[0].id
        assert "Private detail" not in str(created.event_metadata)
        assert "General Hospital" not in str(updated.event_metadata)
