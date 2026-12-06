"""Lab result create and update tools: every kind of value, refusals, old rows."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from datetime import date, datetime

import pytest
from sqlalchemy import text

from app.mcp.ids import decode_id
from app.models.activity_log import ActionType
from app.models.labs import LabResult, LabTestComponent
from tests.mcp.conftest import call_tool, tool_data, tool_error
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_write_tools import _agent_entries, _opaque, _tools

LAB = {"test_name": "Hemoglobin A1C"}
PRACTITIONER_NOT_FOUND = (
    "Referenced practitioner record could not be found or does not exist."
)


@pytest.fixture
def lab_writer(world):
    """(token, secret) that may write lab results and read everything else."""
    world.set_matrix({**READ_EVERYTHING, "lab_results": "write"})
    return world.token_with(None, name="Labs")


def _new_lab(world, writer, **record):
    return tool_data(
        world.client, writer[1], "create_lab_results", {"record": {**LAB, **record}}
    )["record"]


def _lab(db, token, opaque_id):
    db.expire_all()
    return db.get(LabResult, decode_id(token.id, "lab_results", opaque_id))


def _stored_lab(world, writer, db, **columns):
    """A lab result saved directly, as an older or web-made one, read back."""
    row = LabResult(patient_id=world.patient.id, **{"test_name": "Ferritin", **columns})
    db.add(row)
    db.commit()
    return _read(world, writer, row)


def _read(world, writer, row):
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {"category": "lab_results", "id": _opaque(writer[0], "lab_results", row)},
    )["record"]


def _change_lab(world, writer, record, changes, updated_at="read"):
    return call_tool(
        world.client,
        writer[1],
        "update_lab_results",
        {
            "id": record["id"],
            "updated_at": record["updated_at"] if updated_at == "read" else updated_at,
            "changes": changes,
        },
    )


class TestWhoSeesTheTools:
    def test_they_are_listed_only_for_a_token_that_may_write(self, world, lab_writer):
        assert "create_lab_results" not in _tools(world.client, world.secret)

        listed = _tools(world.client, lab_writer[1])

        assert "create_lab_results" in listed
        assert listed["update_lab_results"]["annotations"]["destructiveHint"] is True

    def test_status_is_not_offered_as_clearable(self, world, lab_writer):
        listed = _tools(world.client, lab_writer[1])

        create = listed["create_lab_results"]["inputSchema"]["properties"]["record"]
        update = listed["update_lab_results"]["inputSchema"]["properties"]["changes"]
        assert create["required"] == ["test_name"]
        assert update["properties"]["status"]["type"] == "string"
        assert update["properties"]["test_name"]["type"] == "string"
        assert "null" in update["properties"]["facility"]["type"]
        assert update["properties"]["test_type"]["enum"] == [
            "routine",
            "urgent",
            "emergency",
            "follow-up",
            "screening",
            None,
        ]


class TestLabResultCreate:
    def test_a_lab_result_is_saved_with_every_kind_of_value(
        self, world, lab_writer, db_session
    ):
        token = lab_writer[0]

        record = _new_lab(
            world,
            lab_writer,
            test_code="4548-4",
            test_category="Blood Work",
            test_type="Follow-Up",
            facility="City Lab",
            status="Completed",
            labs_result="HIGH",
            ordered_date="2025-03-01",
            completed_date="2025-03-04",
            value=6.8,
            unit="%",
            ref_range_min=4.0,
            ref_range_max=5.6,
            ref_range_text="4.0 - 5.6",
            notes="Fasting",
            tags=["Diabetes"],
            practitioner=_opaque(
                token, "practitioners", world.directory["practitioners"]
            ),
        )

        row = _lab(db_session, token, record["id"])
        assert (row.test_name, row.test_code) == ("Hemoglobin A1C", "4548-4")
        assert (row.test_category, row.test_type) == ("blood work", "follow-up")
        assert (row.status, row.labs_result) == ("completed", "high")
        assert (row.ordered_date, row.completed_date) == (
            date(2025, 3, 1),
            date(2025, 3, 4),
        )
        assert (row.value, row.unit) == (6.8, "%")
        assert (row.ref_range_min, row.ref_range_max) == (4.0, 5.6)
        assert row.tags == ["diabetes"]
        assert row.practitioner_id == world.directory["practitioners"].id
        assert row.is_panel is False
        assert (row.created_at, row.updated_at) != (None, None)
        assert record["updated_at"].endswith("Z")
        (entry,) = _agent_entries(db_session)
        assert (entry.action, entry.entity_type) == (ActionType.CREATED, "lab_result")
        assert entry.description == "Created Lab Result: Hemoglobin A1C"

    def test_a_new_result_is_ordered_unless_told_otherwise(
        self, world, lab_writer, db_session
    ):
        for extra in ({}, {"status": None}):
            record = _new_lab(world, lab_writer, **extra)

            assert _lab(db_session, lab_writer[0], record["id"]).status == "ordered"

    @pytest.mark.parametrize(
        "change, expected",
        [
            ({"test_name": None}, "test_name: Field required"),
            ({"test_name": "x"}, "test_name: "),
            ({"test_category": "astrology"}, "test_category must be one of:"),
            ({"test_type": "stat"}, "test_type must be one of:"),
            ({"status": "in_progress"}, "status must be one of:"),
            ({"status": "done"}, "status must be one of:"),
            ({"labs_result": "fine"}, "labs_result must be one of:"),
            ({"ordered_date": "01/03/2025"}, "ordered_date must be a date"),
            ({"completed_date": "2025-03-04T00:00:00Z"}, "completed_date must be"),
            (
                {"ordered_date": "2025-03-05", "completed_date": "2025-03-04"},
                "Completed date cannot be before ordered date",
            ),
            ({"value": "high"}, "value must be a number."),
            ({"value": True}, "value must be a number."),
            ({"value": 1e16}, "value: "),
            ({"ref_range_min": 5, "ref_range_max": 5}, "Reference range maximum"),
            ({"ref_range_min": 6, "ref_range_max": 5}, "Reference range maximum"),
            ({"unit": "u" * 51}, "unit must be at most 50"),
            ({"facility": "f" * 301}, "facility must be at most 300"),
            ({"notes": "n" * 5001}, "notes must be at most 5000"),
            ({"ref_range_text": "r" * 501}, "ref_range_text must be at most 500"),
            ({"tags": "diabetes"}, "tags must be a list of text."),
            ({"is_panel": True}, "Unknown field in record: is_panel."),
            ({"patient_id": "pat_x"}, "patient_id cannot be set in record"),
        ],
    )
    def test_bad_values_are_refused(
        self, world, lab_writer, db_session, change, expected
    ):
        before = db_session.query(LabResult).count()

        error = tool_error(
            world.client,
            lab_writer[1],
            "create_lab_results",
            {"record": {**LAB, **change}},
        )

        assert error.startswith(expected), error
        db_session.expire_all()
        assert db_session.query(LabResult).count() == before

    def test_another_patients_practitioner_reads_as_not_found(
        self, world, lab_writer, db_session
    ):
        error = tool_error(
            world.client,
            lab_writer[1],
            "create_lab_results",
            {"record": {**LAB, "practitioner": "prac_made-up"}},
        )

        assert error == PRACTITIONER_NOT_FOUND


class TestLabResultUpdate:
    def test_a_stored_stat_test_type_does_not_block_other_changes(
        self, world, lab_writer, db_session
    ):
        """The backend takes stat; the form does not offer it, so only sending it is refused."""
        record = _stored_lab(world, lab_writer, db_session, test_type="stat")

        result = _change_lab(world, lab_writer, record, {"notes": "Redrawn"})

        assert result.get("isError") is not True, result
        row = _lab(db_session, lab_writer[0], record["id"])
        assert (row.test_type, row.notes) == ("stat", "Redrawn")
        assert "test_type must be one of:" in tool_error(
            world.client,
            lab_writer[1],
            "update_lab_results",
            {
                "id": record["id"],
                "updated_at": _read_again(world, lab_writer, record)["updated_at"],
                "changes": {"test_type": "stat"},
            },
        )

    @pytest.mark.parametrize("field", ["status", "test_name"])
    def test_what_a_result_always_has_cannot_be_cleared(
        self, world, lab_writer, db_session, field
    ):
        record = _stored_lab(world, lab_writer, db_session, status="completed")

        error = tool_error(
            world.client,
            lab_writer[1],
            "update_lab_results",
            {
                "id": record["id"],
                "updated_at": record["updated_at"],
                "changes": {field: None},
            },
        )

        assert error == f"{field} cannot be cleared."
        row = _lab(db_session, lab_writer[0], record["id"])
        assert (row.status, row.test_name) == ("completed", "Ferritin")

    def test_other_fields_can_be_cleared_and_text_is_normalized(
        self, world, lab_writer, db_session
    ):
        record = _stored_lab(
            world,
            lab_writer,
            db_session,
            facility="City Lab",
            test_category="imaging",
            value=3.0,
        )

        result = _change_lab(
            world,
            lab_writer,
            record,
            {"facility": None, "test_category": "Hematology", "test_code": "abc"},
        )

        assert result.get("isError") is not True, result
        row = _lab(db_session, lab_writer[0], record["id"])
        assert (row.facility, row.test_category, row.test_code) == (
            None,
            "hematology",
            "ABC",
        )
        assert row.value == 3.0

    def test_a_range_is_checked_against_the_stored_other_end(
        self, world, lab_writer, db_session
    ):
        record = _stored_lab(
            world,
            lab_writer,
            db_session,
            ref_range_min=5.0,
            ordered_date=date(2025, 3, 1),
        )

        low = _change_lab(world, lab_writer, record, {"ref_range_max": 3.0})
        late = _change_lab(world, lab_writer, record, {"completed_date": "2025-02-01"})

        assert "Reference range maximum" in low["content"][0]["text"]
        assert "Completed date cannot be before ordered date" in (
            late["content"][0]["text"]
        )
        row = _lab(db_session, lab_writer[0], record["id"])
        assert (row.ref_range_max, row.completed_date) == (None, None)

    def test_an_old_row_without_updated_at_can_be_updated_once(
        self, world, lab_writer, db_session
    ):
        """Rows saved before #1376 have no updated_at; they read back null."""
        record = _stored_lab(world, lab_writer, db_session)
        db_session.execute(
            text("UPDATE lab_results SET updated_at = NULL, created_at = NULL")
        )
        db_session.commit()
        record = _read(
            world, lab_writer, db_session.get(LabResult, _db_id(record, lab_writer))
        )
        assert record["updated_at"] is None

        wrong = _change_lab(
            world, lab_writer, record, {"notes": "x"}, "2025-01-01T00:00:00Z"
        )
        first = _change_lab(world, lab_writer, record, {"notes": "Redrawn"})

        assert "changed since you read it" in wrong["content"][0]["text"]
        assert first.get("isError") is not True, first
        written = first["structuredContent"]["record"]
        assert written["notes"] == "Redrawn"
        assert written["updated_at"] is not None
        # The row now has a version, so null no longer matches
        again = _change_lab(world, lab_writer, record, {"notes": "Again"})
        assert "changed since you read it" in again["content"][0]["text"]

    @pytest.mark.parametrize(
        "change",
        [
            {"value": 5.0},
            {"labs_result": "normal"},
            {"unit": "mg/dL", "ref_range_text": "< 200"},
            {"ref_range_min": 1.0},
        ],
    )
    def test_a_panel_keeps_its_results_in_its_components(
        self, world, lab_writer, db_session, change
    ):
        """The form hides these fields once a result has components or is a panel."""
        panel = _read(world, lab_writer, world.records["lab_results"])

        result = _change_lab(world, lab_writer, panel, change)

        assert result["isError"] is True
        assert "belong to the components" in result["content"][0]["text"]
        db_session.expire_all()
        stored = db_session.get(LabResult, world.records["lab_results"].id)
        assert all(getattr(stored, name) is None for name in change)

    def test_a_result_with_components_counts_as_a_panel_even_if_not_flagged(
        self, world, lab_writer, db_session
    ):
        record = _stored_lab(world, lab_writer, db_session, is_panel=False)
        row = db_session.get(LabResult, _db_id(record, lab_writer))
        db_session.add(LabTestComponent(lab_result_id=row.id, test_name="Ferritin"))
        db_session.commit()

        refused = _change_lab(world, lab_writer, record, {"value": 40.0})
        allowed = _change_lab(world, lab_writer, record, {"notes": "Fasting"})

        assert refused["isError"] is True
        assert allowed.get("isError") is not True, allowed

    def test_a_panel_can_still_be_changed_and_its_stray_value_cleared(
        self, world, lab_writer, db_session
    ):
        stray = world.records["lab_results"]
        stray.value = 9.0
        db_session.commit()
        panel = _read(world, lab_writer, stray)

        result = _change_lab(
            world,
            lab_writer,
            panel,
            {"status": "cancelled", "notes": "Redo", "value": None},
        )

        assert result.get("isError") is not True, result
        db_session.expire_all()
        stored = db_session.get(LabResult, stray.id)
        assert (stored.status, stored.notes, stored.value) == (
            "cancelled",
            "Redo",
            None,
        )

    def test_a_single_result_can_have_its_own_value(
        self, world, lab_writer, db_session
    ):
        record = _stored_lab(world, lab_writer, db_session)

        result = _change_lab(
            world, lab_writer, record, {"value": 41.0, "unit": "ng/mL"}
        )

        assert result.get("isError") is not True, result
        row = _lab(db_session, lab_writer[0], record["id"])
        assert (row.value, row.unit) == (41.0, "ng/mL")

    def test_the_change_is_described_as_the_web_describes_it(
        self, world, lab_writer, db_session
    ):
        record = _stored_lab(world, lab_writer, db_session)

        _change_lab(world, lab_writer, record, {"status": "completed"})

        entry = _agent_entries(db_session)[-1]
        assert (entry.action, entry.entity_type) == (ActionType.UPDATED, "lab_result")
        assert entry.description.startswith("Updated Lab Result: Ferritin")
        assert isinstance(entry.timestamp, datetime)


def _db_id(record, writer):
    return decode_id(writer[0].id, "lab_results", record["id"])


def _read_again(world, writer, record):
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {"category": "lab_results", "id": record["id"]},
    )["record"]
