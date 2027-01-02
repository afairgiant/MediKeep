"""Medication create and update tools: values, links, reminders left alone, old rows."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from datetime import date

import pytest

from app.mcp.ids import decode_id, encode_id
from app.models.activity_log import ActionType, EntityType
from app.models.clinical import Medication
from tests.mcp.conftest import call_tool, make_patient, tool_data, tool_error
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_write_tools import _agent_entries, _opaque, _rpc, _tools

MED = {"medication_name": "Lisinopril"}
WRITE_MEDICATIONS = {**READ_EVERYTHING, "medications": "write"}
NOT_FOUND = "Medication record could not be found or does not exist."
PHARMACY_NOT_FOUND = "Referenced pharmacy record could not be found or does not exist."
PRACTITIONER_NOT_FOUND = (
    "Referenced practitioner record could not be found or does not exist."
)
REMINDERS = {
    "reminder_enabled": True,
    "reminder_times": ["08:00", "20:00"],
    "reminder_days": [0, 2, 4],
    "reminder_message": "With food",
}


@pytest.fixture
def med_writer(world):
    """(token, secret) that may write medications and read everything else."""
    world.set_matrix(WRITE_MEDICATIONS)
    return world.token_with(None, name="Meds")


def _new_med(world, writer, **record):
    return tool_data(
        world.client, writer[1], "create_medications", {"record": {**MED, **record}}
    )["record"]


def _med(db, token, opaque_id):
    db.expire_all()
    return db.get(Medication, decode_id(token.id, "medications", opaque_id))


def _stored_med(world, writer, db, **columns):
    """A medication saved directly, as an older or web-made one, read back."""
    row = Medication(
        patient_id=world.patient.id, **{"medication_name": "Metformin", **columns}
    )
    db.add(row)
    db.commit()
    return _read(world, writer, row)


def _read(world, writer, row):
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {"category": "medications", "id": _opaque(writer[0], "medications", row)},
    )["record"]


def _change_med(world, writer, record, changes, updated_at="read"):
    return call_tool(
        world.client,
        writer[1],
        "update_medications",
        {
            "id": record["id"],
            "updated_at": record["updated_at"] if updated_at == "read" else updated_at,
            "changes": changes,
        },
    )


def _directory_id(world, writer, category):
    (item,) = tool_data(
        world.client, writer[1], "list_records", {"category": category}
    )["items"]
    return item["id"]


class TestWhoSeesTheTools:
    def test_they_are_listed_only_for_a_token_that_may_write(self, world, med_writer):
        assert "create_medications" not in _tools(world.client, world.secret)

        listed = _tools(world.client, med_writer[1])

        assert listed["create_medications"]["annotations"]["destructiveHint"] is False
        assert listed["update_medications"]["annotations"]["destructiveHint"] is True

    def test_writing_another_kind_does_not_grant_them(self, world):
        world.set_matrix({**READ_EVERYTHING, "lab_results": "write"})
        _, secret = world.token_with(None)

        answer = _rpc(
            world.client,
            secret,
            "tools/call",
            {"name": "create_medications", "arguments": {"record": dict(MED)}},
        )

        assert "create_medications" not in _tools(world.client, secret)
        assert answer["error"]["message"] == "Unknown tool: create_medications"

    def test_the_tools_offer_the_fields_but_no_reminders(self, world, med_writer):
        listed = _tools(world.client, med_writer[1])

        create = listed["create_medications"]["inputSchema"]["properties"]["record"]
        update = listed["update_medications"]["inputSchema"]["properties"]["changes"]
        assert create["required"] == ["medication_name"]
        assert set(update["properties"]) == {
            "medication_name",
            "alternative_name",
            "medication_type",
            "dosage",
            "frequency",
            "route",
            "indication",
            "status",
            "effective_period_start",
            "effective_period_end",
            "notes",
            "side_effects",
            "tags",
            "practitioner",
            "pharmacy",
        }
        # What the backend checks, which is more than the web form's list offers
        assert update["properties"]["status"]["enum"] == [
            "active",
            "stopped",
            "on-hold",
            "completed",
            "cancelled",
            None,
        ]
        # What a medication always has cannot be cleared; the rest can
        assert update["properties"]["medication_type"]["type"] == "string"
        assert update["properties"]["medication_name"]["type"] == "string"
        assert "null" in update["properties"]["dosage"]["type"]
        assert update["properties"]["indication"]["maxLength"] == 500


class TestMedicationCreate:
    def test_a_medication_is_saved_with_every_kind_of_value(
        self, world, med_writer, db_session
    ):
        token = med_writer[0]

        record = _new_med(
            world,
            med_writer,
            medication_name="  Lisinopril  ",
            alternative_name="Zestril",
            medication_type="OTC",
            dosage="10 mg",
            frequency="Once daily",
            route="Oral",
            indication="High blood pressure",
            status="On-Hold",
            effective_period_start="2025-03-01",
            effective_period_end="2025-09-01",
            notes="Take in the morning",
            side_effects="Dry cough",
            tags=["Blood Pressure"],
            practitioner=_opaque(
                token, "practitioners", world.directory["practitioners"]
            ),
            pharmacy=_opaque(token, "pharmacies", world.directory["pharmacies"]),
        )

        row = _med(db_session, token, record["id"])
        assert (row.medication_name, row.alternative_name) == ("Lisinopril", "Zestril")
        assert (row.medication_type, row.route, row.status) == (
            "otc",
            "oral",
            "on-hold",
        )
        assert (row.dosage, row.frequency) == ("10 mg", "Once daily")
        assert row.indication == "High blood pressure"
        assert (row.effective_period_start, row.effective_period_end) == (
            date(2025, 3, 1),
            date(2025, 9, 1),
        )
        assert (row.notes, row.side_effects) == ("Take in the morning", "Dry cough")
        assert row.tags == ["blood-pressure"]
        assert row.patient_id == world.patient.id
        assert row.practitioner_id == world.directory["practitioners"].id
        assert row.pharmacy_id == world.directory["pharmacies"].id
        assert record["pharmacy"]["name"] == "Corner Pharmacy"

    def test_a_new_medication_is_an_active_prescription_with_reminders_off(
        self, world, med_writer, db_session
    ):
        for extra in ({}, {"status": None, "medication_type": None}):
            record = _new_med(world, med_writer, **extra)

            row = _med(db_session, med_writer[0], record["id"])
            assert (row.status, row.medication_type) == ("active", "prescription")
            assert row.reminder_enabled is False
            assert not row.reminder_times
            assert row.reminder_days is None
            assert row.reminder_message is None

    def test_text_of_only_spaces_is_no_value_and_other_text_is_trimmed(
        self, world, med_writer, db_session
    ):
        record = _new_med(
            world,
            med_writer,
            dosage="   ",
            frequency="  twice daily ",
            indication="  Pain  ",
            notes="   ",
            side_effects="  Dry cough ",
        )

        row = _med(db_session, med_writer[0], record["id"])
        assert (row.dosage, row.frequency, row.indication) == (
            None,
            "twice daily",
            "Pain",
        )
        assert (row.notes, row.side_effects) == (None, "Dry cough")
        assert record["dosage"] is None
        assert record["indication"] == "Pain"

    def test_a_status_that_is_sent_is_kept(self, world, med_writer, db_session):
        record = _new_med(world, med_writer, status="cancelled")

        assert _med(db_session, med_writer[0], record["id"]).status == "cancelled"

    @pytest.mark.parametrize(
        "change",
        [
            {"medication_name": "M" * 100},
            {"medication_name": "ab"},
            {"alternative_name": "ab"},
            {"dosage": "d" * 50},
            {"frequency": "f" * 50},
            {"indication": "i" * 500},
            {"notes": "n" * 1000},
            {"side_effects": "s" * 1000},
            {
                "effective_period_start": "2025-03-01",
                "effective_period_end": "2025-03-01",
            },
        ],
    )
    def test_values_at_the_limit_are_saved(self, world, med_writer, change):
        record = _new_med(world, med_writer, **change)

        assert record["id"]

    @pytest.mark.parametrize(
        "change, expected",
        [
            ({"medication_name": None}, "medication_name: Field required"),
            ({"medication_name": "a"}, "medication_name: Medication name must be at"),
            ({"medication_name": "M" * 101}, "medication_name must be at most 100"),
            ({"alternative_name": "a"}, "alternative_name: Alternative name must be"),
            ({"alternative_name": "a" * 101}, "alternative_name must be at most 100"),
            ({"medication_type": "candy"}, "medication_type must be one of:"),
            ({"dosage": "d" * 51}, "dosage must be at most 50"),
            ({"frequency": "f" * 51}, "frequency must be at most 50"),
            ({"route": "by mouth"}, "route must be one of:"),
            ({"indication": "i" * 501}, "indication must be at most 500"),
            ({"status": "paused"}, "status must be one of:"),
            ({"status": "on_hold"}, "status must be one of:"),
            ({"effective_period_start": "01/03/2025"}, "effective_period_start must"),
            ({"effective_period_end": "2025-03-01T00:00:00Z"}, "effective_period_end"),
            (
                {
                    "effective_period_start": "2025-03-02",
                    "effective_period_end": "2025-03-01",
                },
                "effective_period_end: End date must be after start date",
            ),
            ({"notes": "n" * 1001}, "notes must be at most 1000"),
            ({"side_effects": "s" * 1001}, "side_effects must be at most 1000"),
            ({"tags": "bp"}, "tags must be a list of text."),
            ({"tags": ["bad tag!"]}, "tags: "),
            ({"tags": ["t"] * 16}, "tags: "),
            ({"reminder_enabled": True}, "Unknown field in record: reminder_enabled."),
            ({"reminder_times": ["08:00"]}, "Unknown field in record: reminder_times."),
            ({"reminder_days": [1]}, "Unknown field in record: reminder_days."),
            ({"reminder_message": "x"}, "Unknown field in record: reminder_message."),
            ({"patient_id": "pat_x"}, "patient_id cannot be set in record"),
            ({"practitioner_id": 1}, "Unknown field in record: practitioner_id."),
        ],
    )
    def test_bad_values_are_refused(
        self, world, med_writer, db_session, change, expected
    ):
        before = db_session.query(Medication).count()

        error = tool_error(
            world.client,
            med_writer[1],
            "create_medications",
            {"record": {**MED, **change}},
        )

        assert error.startswith(expected), error
        db_session.expire_all()
        assert db_session.query(Medication).count() == before

    def test_a_refusal_never_repeats_the_value(self, world, med_writer):
        secret_note = "n" * 1001

        error = tool_error(
            world.client,
            med_writer[1],
            "create_medications",
            {"record": {**MED, "notes": secret_note}},
        )

        assert secret_note not in error


class TestLinks:
    def test_a_pharmacy_and_a_practitioner_are_set_changed_and_cleared(
        self, world, med_writer, db_session
    ):
        token = med_writer[0]
        pharmacy = _directory_id(world, med_writer, "pharmacies")
        doctor = _directory_id(world, med_writer, "practitioners")
        record = _new_med(world, med_writer)

        set_ = _change_med(
            world, med_writer, record, {"pharmacy": pharmacy, "practitioner": doctor}
        )
        row = _med(db_session, token, record["id"])
        assert (row.pharmacy_id, row.practitioner_id) == (
            world.directory["pharmacies"].id,
            world.directory["practitioners"].id,
        )
        assert set_["structuredContent"]["record"]["pharmacy"]["name"] == (
            "Corner Pharmacy"
        )

        cleared = _change_med(
            world,
            med_writer,
            set_["structuredContent"]["record"],
            {"pharmacy": None, "practitioner": None},
        )

        assert cleared.get("isError") is not True, cleared
        row = _med(db_session, token, record["id"])
        assert (row.pharmacy_id, row.practitioner_id) == (None, None)

    def test_a_pharmacy_that_is_not_the_tokens_to_use_reads_like_a_forged_id(
        self, world, med_writer, db_session
    ):
        token = med_writer[0]
        doctor = encode_id(
            token.id, "practitioners", world.directory["practitioners"].id
        )
        other_tokens = encode_id(
            world.token.id, "pharmacies", world.directory["pharmacies"].id
        )
        record = _new_med(world, med_writer)
        before = db_session.query(Medication).count()

        created = [
            tool_error(
                world.client,
                med_writer[1],
                "create_medications",
                {"record": {**MED, "pharmacy": pharmacy}},
            )
            # forged, a practitioner's id (a different kind), a real pharmacy's id
            # as another token was given it
            for pharmacy in ("pharm_made-up", doctor, other_tokens)
        ]
        changed = _change_med(world, med_writer, record, {"pharmacy": "pharm_x"})

        assert created == [PHARMACY_NOT_FOUND] * 3
        assert changed["content"][0]["text"] == PHARMACY_NOT_FOUND
        assert db_session.query(Medication).count() == before
        assert _med(db_session, token, record["id"]).pharmacy_id is None

    @pytest.mark.parametrize(
        "link, kind, expected",
        [
            ("pharmacy", "pharmacies", PHARMACY_NOT_FOUND),
            ("practitioner", "practitioners", PRACTITIONER_NOT_FOUND),
        ],
    )
    def test_a_link_the_token_cannot_read_reads_like_a_forged_id(
        self, world, db_session, link, kind, expected
    ):
        world.set_matrix({**WRITE_MEDICATIONS, "directory": "none"})
        token, secret = world.token_with(None)
        real = encode_id(token.id, kind, world.directory[kind].id)

        answers = [
            tool_error(
                world.client,
                secret,
                "create_medications",
                {"record": {**MED, link: opaque}},
            )
            for opaque in (real, f"{link}_x")
        ]

        assert answers == [expected, expected]

    def test_a_token_without_directory_access_can_still_write_the_rest(
        self, world, db_session
    ):
        world.set_matrix({**WRITE_MEDICATIONS, "directory": "none"})
        token, secret = world.token_with(None)

        record = tool_data(
            world.client,
            secret,
            "create_medications",
            {"record": {**MED, "dosage": "10 mg"}},
        )["record"]

        assert _med(db_session, token, record["id"]).dosage == "10 mg"


class TestMedicationUpdate:
    def test_only_the_fields_sent_change_and_reminders_are_left_alone(
        self, world, med_writer, db_session
    ):
        record = _stored_med(
            world,
            med_writer,
            db_session,
            dosage="5 mg",
            status="active",
            notes="Keep",
            tags=["heart"],
            **REMINDERS,
        )

        result = _change_med(
            world, med_writer, record, {"dosage": "10 mg", "status": "stopped"}
        )

        assert result.get("isError") is not True, result
        row = _med(db_session, med_writer[0], record["id"])
        assert (row.dosage, row.status) == ("10 mg", "stopped")
        assert (row.notes, row.tags) == ("Keep", ["heart"])
        assert row.medication_name == "Metformin"
        assert (
            row.reminder_enabled,
            row.reminder_times,
            row.reminder_days,
            row.reminder_message,
        ) == (True, ["08:00", "20:00"], [0, 2, 4], "With food")

    @pytest.mark.parametrize("name", list(REMINDERS))
    def test_reminder_settings_cannot_be_changed(
        self, world, med_writer, db_session, name
    ):
        record = _stored_med(world, med_writer, db_session, **REMINDERS)

        error = _change_med(world, med_writer, record, {name: None})["content"][0][
            "text"
        ]

        assert error.startswith("Unknown field in changes")
        row = _med(db_session, med_writer[0], record["id"])
        assert row.reminder_enabled is True
        assert row.reminder_times == ["08:00", "20:00"]

    @pytest.mark.parametrize("field", ["medication_name", "medication_type"])
    def test_what_a_medication_always_has_cannot_be_cleared(
        self, world, med_writer, db_session, field
    ):
        record = _stored_med(world, med_writer, db_session, medication_type="herbal")

        error = tool_error(
            world.client,
            med_writer[1],
            "update_medications",
            {
                "id": record["id"],
                "updated_at": record["updated_at"],
                "changes": {field: None},
            },
        )

        assert error == f"{field} cannot be cleared."
        row = _med(db_session, med_writer[0], record["id"])
        assert (row.medication_name, row.medication_type) == ("Metformin", "herbal")

    def test_other_fields_can_be_cleared(self, world, med_writer, db_session):
        record = _stored_med(
            world,
            med_writer,
            db_session,
            alternative_name="Glucophage",
            dosage="500 mg",
            frequency="Twice daily",
            route="oral",
            indication="Diabetes",
            status="active",
            effective_period_start=date(2025, 1, 1),
            effective_period_end=date(2025, 12, 1),
            notes="n",
            side_effects="s",
            tags=["a"],
            practitioner_id=world.directory["practitioners"].id,
            pharmacy_id=world.directory["pharmacies"].id,
        )
        cleared = {
            name: None
            for name in (
                "alternative_name",
                "dosage",
                "frequency",
                "route",
                "indication",
                "status",
                "effective_period_start",
                "effective_period_end",
                "notes",
                "side_effects",
            )
        }

        result = _change_med(
            world,
            med_writer,
            record,
            {**cleared, "practitioner": None, "pharmacy": None, "tags": None},
        )

        assert result.get("isError") is not True, result
        row = _med(db_session, med_writer[0], record["id"])
        assert [getattr(row, name) for name in cleared] == [None] * len(cleared)
        assert (row.practitioner_id, row.pharmacy_id, row.tags) == (None, None, [])
        assert (row.medication_name, row.medication_type) == (
            "Metformin",
            "prescription",
        )

    def test_blank_text_from_before_is_left_alone_and_new_blank_text_clears(
        self, world, med_writer, db_session
    ):
        """Rows saved before the rule keep what they hold until the field is sent."""
        record = _stored_med(
            world,
            med_writer,
            db_session,
            dosage="",
            frequency="  x ",
            indication="   ",
        )

        other = _change_med(world, med_writer, record, {"notes": "Checked"})
        row = _med(db_session, med_writer[0], record["id"])
        assert (row.dosage, row.frequency, row.indication) == ("", "  x ", "   ")

        sent = _change_med(
            world,
            med_writer,
            other["structuredContent"]["record"],
            {"dosage": "   ", "frequency": " daily ", "indication": "  Pain "},
        )

        assert sent.get("isError") is not True, sent
        row = _med(db_session, med_writer[0], record["id"])
        assert (row.dosage, row.frequency, row.indication) == (None, "daily", "Pain")

    @pytest.mark.parametrize(
        "stored, changes",
        [
            (
                {"effective_period_start": date(2025, 3, 1)},
                {"effective_period_end": "2025-02-01"},
            ),
            (
                {"effective_period_end": date(2025, 3, 1)},
                {"effective_period_start": "2025-04-01"},
            ),
        ],
    )
    def test_a_period_is_checked_against_the_stored_other_end(
        self, world, med_writer, db_session, stored, changes
    ):
        record = _stored_med(world, med_writer, db_session, **stored)

        error = _change_med(world, med_writer, record, changes)["content"][0]["text"]

        assert "End date must be after start date" in error
        row = _med(db_session, med_writer[0], record["id"])
        assert [getattr(row, name) for name in stored] == list(stored.values())

    def test_the_period_may_end_the_day_it_starts(self, world, med_writer, db_session):
        record = _stored_med(
            world, med_writer, db_session, effective_period_start=date(2025, 3, 1)
        )

        result = _change_med(
            world, med_writer, record, {"effective_period_end": "2025-03-01"}
        )

        assert result.get("isError") is not True, result

    def test_a_stored_period_that_is_crossed_takes_other_changes(
        self, world, med_writer, db_session
    ):
        record = _stored_med(
            world,
            med_writer,
            db_session,
            effective_period_start=date(2025, 5, 1),
            effective_period_end=date(2025, 4, 1),
        )

        result = _change_med(world, med_writer, record, {"notes": "Moved"})

        assert result.get("isError") is not True, result
        row = _med(db_session, med_writer[0], record["id"])
        assert (row.notes, row.effective_period_end) == ("Moved", date(2025, 4, 1))

    @pytest.mark.parametrize(
        "column, value",
        [
            ("status", "on_hold"),
            ("route", "by mouth"),
            ("medication_type", "generic"),
            ("reminder_times", ["25:99"]),
            ("reminder_days", [9]),
        ],
    )
    def test_a_stored_value_that_is_now_invalid_does_not_block_other_changes(
        self, world, med_writer, db_session, column, value
    ):
        record = _stored_med(world, med_writer, db_session, **{column: value})

        result = _change_med(world, med_writer, record, {"notes": "Checked"})

        assert result.get("isError") is not True, result
        row = _med(db_session, med_writer[0], record["id"])
        assert (row.notes, getattr(row, column)) == ("Checked", value)

    def test_sending_the_stored_invalid_value_back_is_still_refused(
        self, world, med_writer, db_session
    ):
        record = _stored_med(world, med_writer, db_session, status="on_hold")

        error = _change_med(world, med_writer, record, {"status": "on_hold"})

        assert "status must be one of:" in error["content"][0]["text"]

    def test_a_change_made_since_the_read_writes_nothing(
        self, world, med_writer, db_session
    ):
        record = _stored_med(world, med_writer, db_session, dosage="5 mg")
        row = _med(db_session, med_writer[0], record["id"])
        row.dosage = "7 mg"
        db_session.commit()

        result = _change_med(world, med_writer, record, {"dosage": "10 mg"})

        assert "The record changed since you read it" in result["content"][0]["text"]
        assert _med(db_session, med_writer[0], record["id"]).dosage == "7 mg"

    def test_another_patients_medication_reads_like_a_forged_id(
        self, world, med_writer, db_session
    ):
        outside = make_patient(db_session, world.user, "Outside")
        theirs = Medication(patient_id=outside.id, medication_name="Aspirin")
        db_session.add(theirs)
        db_session.commit()
        record = _new_med(world, med_writer)

        answers = [
            _change_med(
                world, med_writer, {**record, "id": opaque}, {"dosage": "81 mg"}
            )["content"][0]["text"]
            for opaque in (
                encode_id(med_writer[0].id, "medications", theirs.id),
                "med_x",
            )
        ]

        assert answers == [NOT_FOUND, NOT_FOUND]
        db_session.refresh(theirs)
        assert theirs.dosage is None


class TestAudit:
    def test_a_create_and_an_update_are_logged_as_the_agents(
        self, world, med_writer, db_session
    ):
        record = _new_med(world, med_writer, notes="Private detail")

        _change_med(world, med_writer, record, {"dosage": "10 mg"})

        created, updated = _agent_entries(db_session)
        assert (created.action, updated.action) == (
            ActionType.CREATED,
            ActionType.UPDATED,
        )
        assert created.entity_type == updated.entity_type == EntityType.MEDICATION
        assert created.description == "Created Medication: Lisinopril"
        assert updated.description.startswith("Updated Medication: Lisinopril")
        assert created.patient_id == world.patient.id
        assert created.mcp_token_id == med_writer[0].id
        assert "Private detail" not in str(created.event_metadata)
        assert "10 mg" not in str(updated.event_metadata)
