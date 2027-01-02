"""A patient's profile: read in full by list_patients, changed by update_patients."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from datetime import date

import pytest

from app.mcp.ids import encode_id
from app.models.activity_log import ActionType, EntityType
from app.models.patient import Patient
from tests.mcp.conftest import call_tool, make_patient, tool_data, tool_error
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_write_tools import _agent_entries, _tools
from tests.utils.two_factor import make_user

NOT_FOUND = "Patient record could not be found or does not exist."


@pytest.fixture
def writer(world):
    """(token, secret) that may write patient details and read everything."""
    world.set_matrix({**READ_EVERYTHING, "patient": "write"})
    return world.token_with(None, name="Profile writer")


def _profile(world, secret):
    patients = tool_data(world.client, secret, "list_patients")["patients"]
    assert len(patients) == 1
    return patients[0]


def _update(world, secret, changes, patient=None, updated_at=None):
    patient = patient or _profile(world, secret)
    return call_tool(
        world.client,
        secret,
        "update_patients",
        {
            "id": patient["id"],
            "updated_at": updated_at or patient["updated_at"],
            "changes": changes,
        },
    )


def _updated(world, secret, changes):
    result = _update(world, secret, changes)
    assert result.get("isError") is not True, result
    return result["structuredContent"]["patient"]


def _stored(world, db):
    db.expire_all()
    return db.get(Patient, world.patient.id)


class TestReadingTheProfile:
    def test_list_patients_shows_what_the_profile_holds(self, world, db_session):
        stored = _stored(world, db_session)
        stored.gender = "F"
        stored.blood_type = "O-"
        stored.height = 66.5
        stored.weight = 140.25
        stored.address = "12 Elm Street, Springfield"
        stored.relationship_to_self = "self"
        stored.physician_id = world.directory["practitioners"].id
        db_session.commit()

        patient = _profile(world, world.secret)

        assert patient["first_name"] == "Test"
        assert patient["birth_date"] == "1990-01-01"
        assert patient["gender"] == "F"
        assert patient["blood_type"] == "O-"
        assert patient["height"] == 66.5
        assert patient["weight"] == 140.25
        assert patient["address"] == "12 Elm Street, Springfield"
        assert patient["relationship_to_self"] == "self"
        assert patient["physician"]["name"] == world.directory["practitioners"].name
        assert patient["updated_at"].endswith("Z")

    def test_an_empty_profile_has_nulls_not_missing_keys(self, world):
        patient = _profile(world, world.secret)

        for name in ("gender", "address", "blood_type", "height", "weight"):
            assert patient[name] is None
        assert patient["physician"] is None

    def test_the_physician_is_left_out_without_directory_access(
        self, world, db_session
    ):
        _stored(world, db_session).physician_id = world.directory["practitioners"].id
        db_session.commit()
        _, secret = world.token_with({"patient": "read"}, name="Patient only")

        assert "physician" not in _profile(world, secret)

    def test_get_my_access_still_names_the_patients_only(self, world):
        listed = tool_data(world.client, world.secret, "get_my_access")["patients"][0]

        assert set(listed) == {"id", "first_name", "last_name", "birth_date"}


def _open(world, secret, patient_id):
    return call_tool(
        world.client,
        secret,
        "get_record",
        {"category": "patients", "id": patient_id},
    )


class TestOpeningAPatient:
    def test_get_record_gives_the_profile_list_patients_gives(self, world):
        listed = _profile(world, world.secret)

        opened = tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "patients", "id": listed["id"]},
        )

        assert opened == {"category": "patients", "record": listed}

    def test_the_updated_at_it_gives_is_the_one_an_update_needs(self, world, writer):
        opened = tool_data(
            world.client,
            writer[1],
            "get_record",
            {"category": "patients", "id": _profile(world, writer[1])["id"]},
        )["record"]

        result = call_tool(
            world.client,
            writer[1],
            "update_patients",
            {
                "id": opened["id"],
                "updated_at": opened["updated_at"],
                "changes": {"weight": 152},
            },
        )

        assert result["structuredContent"]["patient"]["weight"] == 152

    def test_every_patient_it_may_not_open_reads_as_not_found(self, world, db_session):
        other = make_patient(db_session, world.user, "Other")
        both = world.token_with(None, patients=[world.patient, other], name="Both")
        listed = {
            p["first_name"]: p["id"]
            for p in tool_data(world.client, both[1], "list_patients")["patients"]
        }
        refused = [
            # A patient this token does not cover (its id is another token's, too)
            listed["Other"],
            # Another token's id for a patient this token does cover
            listed["Test"],
            "pat_forged",
        ]

        for patient_id in refused:
            result = _open(world, world.secret, patient_id)
            assert result["isError"] is True
            assert result["content"][0]["text"] == NOT_FOUND

    def test_without_read_access_to_patient_details_it_reads_as_not_found(self, world):
        listed = _profile(world, world.secret)
        world.set_matrix({"vitals": "read"})

        result = _open(world, world.secret, listed["id"])

        assert result["isError"] is True
        assert result["content"][0]["text"] == NOT_FOUND

    def test_list_records_does_not_take_patients(self, world):
        text = tool_error(
            world.client, world.secret, "list_records", {"category": "patients"}
        )

        assert "category must be one of" in text
        assert "patients" not in text

    def test_opening_one_is_a_view_of_that_patient(self, world, db_session):
        listed = _profile(world, world.secret)
        tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "patients", "id": listed["id"]},
        )

        entry = _agent_entries(db_session)[-1]

        assert entry.action == ActionType.VIEWED
        assert entry.entity_type == EntityType.PATIENT
        assert (entry.entity_id, entry.patient_id) == (world.patient.id,) * 2
        assert entry.description == "Agent viewed patient record"


class TestUpdatingTheProfile:
    def test_every_field_is_changed_and_returned_as_listed(
        self, world, writer, db_session
    ):
        doctor = world.directory["practitioners"]
        changed = _updated(
            world,
            writer[1],
            {
                "first_name": "  McDonald ",
                "last_name": "O'Neil",
                "birth_date": "1985-06-30",
                "gender": "f",
                "relationship_to_self": "spouse",
                "address": "  99 Oak Avenue, Portland ",
                "blood_type": "ab+",
                "height": 70,
                "weight": 180.5,
                "physician": encode_id(writer[0].id, "practitioners", doctor.id),
            },
        )

        assert changed["first_name"] == "McDonald"
        assert changed["last_name"] == "O'Neil"
        assert changed["birth_date"] == "1985-06-30"
        assert changed["gender"] == "F"
        assert changed["blood_type"] == "AB+"
        assert changed["address"] == "99 Oak Avenue, Portland"
        assert changed["physician"]["name"] == doctor.name
        stored = _stored(world, db_session)
        assert (stored.first_name, stored.birth_date) == ("McDonald", date(1985, 6, 30))
        assert (stored.height, stored.weight) == (70, 180.5)
        assert stored.physician_id == doctor.id
        assert changed == _profile(world, writer[1])

    def test_only_the_named_fields_change(self, world, writer, db_session):
        stored = _stored(world, db_session)
        stored.blood_type = "A+"
        stored.address = "1 Main Street, Town"
        db_session.commit()

        _updated(world, writer[1], {"weight": 150})

        stored = _stored(world, db_session)
        assert stored.weight == 150
        assert (stored.blood_type, stored.address) == ("A+", "1 Main Street, Town")
        assert (stored.first_name, stored.owner_user_id) == ("Test", world.user.id)

    def test_null_clears_an_optional_field(self, world, writer, db_session):
        stored = _stored(world, db_session)
        stored.blood_type = "B-"
        stored.height = 65
        db_session.commit()

        changed = _updated(world, writer[1], {"blood_type": None, "height": None})

        assert changed["blood_type"] is None
        assert changed["height"] is None

    def test_the_physician_can_be_cleared(self, world, writer, db_session):
        _stored(world, db_session).physician_id = world.directory["practitioners"].id
        db_session.commit()

        assert _updated(world, writer[1], {"physician": None})["physician"] is None
        assert _stored(world, db_session).physician_id is None

    def test_a_physician_needs_read_access_to_the_directory(
        self, world, writer, db_session
    ):
        world.set_matrix({"patient": "write"})
        narrow = world.token_with(None, name="No directory")
        doctor = world.directory["practitioners"]

        patient = _profile(world, narrow[1])

        text = tool_error(
            world.client,
            narrow[1],
            "update_patients",
            {
                "id": patient["id"],
                "updated_at": patient["updated_at"],
                "changes": {
                    "physician": encode_id(narrow[0].id, "practitioners", doctor.id)
                },
            },
        )

        assert text == (
            "Referenced practitioner record could not be found or does not exist."
        )
        assert _stored(world, db_session).physician_id is None

    def test_one_activity_entry_names_the_patient_and_the_token(
        self, world, writer, db_session
    ):
        _updated(world, writer[1], {"weight": 151})
        entries = [
            e for e in _agent_entries(db_session) if e.action == ActionType.UPDATED
        ]

        assert len(entries) == 1
        entry = entries[0]
        assert entry.action == ActionType.UPDATED
        assert entry.entity_type == EntityType.PATIENT
        assert entry.patient_id == world.patient.id
        assert entry.mcp_token_id == writer[0].id


class TestRefusals:
    @pytest.mark.parametrize(
        "changes, complaint",
        [
            ({"first_name": None}, "first_name cannot be cleared"),
            ({"last_name": None}, "last_name cannot be cleared"),
            ({"birth_date": None}, "birth_date cannot be cleared"),
            ({"first_name": "   "}, "first_name"),
            ({"birth_date": "2999-01-01"}, "birth_date"),
            ({"birth_date": "1700-01-01"}, "birth_date"),
            ({"birth_date": "1990-13-40"}, "birth_date"),
            ({"gender": "X"}, "gender must be one of"),
            ({"blood_type": "C+"}, "blood_type must be one of"),
            ({"relationship_to_self": "boss"}, "relationship_to_self must be one of"),
            ({"height": 0}, "height"),
            ({"height": -3}, "height"),
            ({"weight": 0}, "weight"),
            ({"weight": -3}, "weight"),
            ({"address": "abc"}, "address"),
            ({"address": "x" * 501}, "address"),
            ({"is_self_record": True}, "Unknown field"),
            ({"owner_user_id": 1}, "Unknown field"),
            ({"privacy_level": "public"}, "Unknown field"),
            ({"id": "pat_x"}, "cannot be set in changes"),
            ({"patient_id": "pat_x"}, "cannot be set in changes"),
        ],
    )
    def test_a_bad_value_changes_nothing(
        self, world, writer, db_session, changes, complaint
    ):
        before = _stored(world, db_session).updated_at

        patient = _profile(world, writer[1])

        text = tool_error(
            world.client,
            writer[1],
            "update_patients",
            {
                "id": patient["id"],
                "updated_at": patient["updated_at"],
                "changes": changes,
            },
        )

        assert complaint in text
        assert _stored(world, db_session).updated_at == before
        assert all(e.action != ActionType.UPDATED for e in _agent_entries(db_session))

    def test_a_birth_date_of_today_is_accepted(self, world, writer):
        today = date.today().isoformat()
        assert _updated(world, writer[1], {"birth_date": today})["birth_date"] == today

    def test_a_change_made_since_reading_is_refused(self, world, writer, db_session):
        patient = _profile(world, writer[1])
        _updated(world, writer[1], {"weight": 160})

        text = tool_error(
            world.client,
            writer[1],
            "update_patients",
            {
                "id": patient["id"],
                "updated_at": patient["updated_at"],
                "changes": {"weight": 170},
            },
        )

        assert "changed since you read it" in text
        assert "get_record or list_patients" in text
        assert _stored(world, db_session).weight == 160

    def test_another_patients_id_reads_as_not_found(self, world, writer, db_session):
        other = make_patient(db_session, world.user, "Other")
        both = world.token_with(None, patients=[world.patient, other], name="Both")
        ids = {
            p["first_name"]: p
            for p in tool_data(world.client, both[1], "list_patients")["patients"]
        }

        # The second patient is not on the writer's token; ids are per token as well
        for patient in (ids["Other"], {**ids["Other"], "id": "pat_forged"}):
            text = tool_error(
                world.client,
                writer[1],
                "update_patients",
                {
                    "id": patient["id"],
                    "updated_at": patient["updated_at"],
                    "changes": {"weight": 99},
                },
            )
            assert text == NOT_FOUND
        db_session.expire_all()
        assert db_session.get(Patient, other.id).weight is None

    def test_a_patient_of_another_user_is_not_reachable(
        self, world, writer, db_session
    ):
        stranger = make_user(db_session, "stranger")
        theirs = make_patient(db_session, stranger, "Theirs")

        text = tool_error(
            world.client,
            writer[1],
            "update_patients",
            {
                "id": encode_id(writer[0].id, "patient", theirs.id),
                "updated_at": "2030-01-01T00:00:00Z",
                "changes": {"weight": 99},
            },
        )

        assert text == NOT_FOUND
        db_session.expire_all()
        assert db_session.get(Patient, theirs.id).weight is None


class TestWhoMayUseIt:
    def test_the_tool_needs_write_access_to_patient_details(self, world, writer):
        assert "update_patients" in _tools(world.client, writer[1])
        assert "update_patients" not in _tools(world.client, world.secret)

    def test_no_tool_creates_or_deletes_a_patient(self, world, writer):
        names = set(_tools(world.client, writer[1]))

        assert not {"create_patients", "delete_patients"} & names
