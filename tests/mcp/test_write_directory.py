"""Create and update tools for the shared directory: practitioners, practices and
pharmacies."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

import pytest

from app.mcp.ids import decode_id
from app.models.activity_log import ActionType
from app.models.practice import MedicalSpecialty, Pharmacy, Practice, Practitioner
from tests.mcp.conftest import call_tool, make_patient, tool_data, tool_error
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_write_tools import _agent_entries, _opaque, _tools

WRITE_DIRECTORY = {**READ_EVERYTHING, "directory": "write"}
KINDS = {
    "practitioners": (
        Practitioner,
        {"name": "Dr. Grace Hopper", "specialty": "Cardiology"},
    ),
    "practices": (Practice, {"name": "Lake Clinic"}),
    "pharmacies": (Pharmacy, {"name": "Hill Pharmacy"}),
}


@pytest.fixture
def writer(world):
    """(token, secret) that may write the directory and read everything."""
    world.set_matrix(WRITE_DIRECTORY)
    return world.token_with(None, name="Directory")


def _create(world, writer, kind, record, **extra):
    return tool_data(
        world.client, writer[1], f"create_{kind}", {"record": record, **extra}
    )["record"]


def _refused(world, writer, kind, record, **extra):
    return tool_error(
        world.client, writer[1], f"create_{kind}", {"record": record, **extra}
    )


def _read(world, writer, kind, row):
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {"category": kind, "id": _opaque(writer[0], kind, row)},
    )["record"]


def _update(world, writer, kind, record, changes):
    return call_tool(
        world.client,
        writer[1],
        f"update_{kind}",
        {"id": record["id"], "updated_at": record["updated_at"], "changes": changes},
    )


def _updated(world, writer, kind, record, changes):
    result = _update(world, writer, kind, record, changes)
    assert result.get("isError") is not True, result
    return result["structuredContent"]["record"]


def _error(result):
    assert result.get("isError") is True, result
    return result["content"][0]["text"]


def _row(db, writer, kind, record):
    db.expire_all()
    return db.get(KINDS[kind][0], decode_id(writer[0].id, kind, record["id"]))


class TestAccess:
    def test_read_access_offers_no_directory_write_tools(self, world):
        tools = _tools(world.client, world.secret)

        for kind in KINDS:
            assert f"create_{kind}" not in tools
            assert f"update_{kind}" not in tools

    def test_write_access_offers_create_and_update_but_no_delete(self, world, writer):
        tools = _tools(world.client, writer[1])

        for kind in KINDS:
            assert f"create_{kind}" in tools
            assert f"update_{kind}" in tools
            assert f"delete_{kind}" not in tools
            assert (
                "patient_id" not in tools[f"create_{kind}"]["inputSchema"]["properties"]
            )

    def test_only_people_and_pharmacies_take_the_same_name_flag(self, world, writer):
        tools = _tools(world.client, writer[1])

        offered = {
            kind: "allow_same_name"
            in tools[f"create_{kind}"]["inputSchema"]["properties"]
            for kind in KINDS
        }

        assert offered == {
            "practitioners": True,
            "practices": False,
            "pharmacies": True,
        }

    @pytest.mark.parametrize("kind", KINDS)
    @pytest.mark.parametrize(
        "matrix, patients",
        [
            ({"directory": "write"}, 1),
            ({"directory": "write", "patient": "read"}, 2),
        ],
    )
    def test_no_patient_has_to_be_named(self, world, kind, matrix, patients):
        second = make_patient(world.db, world.user, first_name="Other")
        world.set_matrix(matrix)
        token = world.token_with(None, patients=[world.patient, second][:patients])

        created = _create(world, token, kind, KINDS[kind][1])

        assert created["name"] == KINDS[kind][1]["name"]

    @pytest.mark.parametrize("kind", KINDS)
    def test_a_patient_cannot_be_named(self, world, writer, kind):
        error = tool_error(
            world.client,
            writer[1],
            f"create_{kind}",
            {"patient_id": "x", "record": KINDS[kind][1]},
        )

        assert error.startswith("Unknown argument")
        assert "patient_id" not in error


class TestCreateAndUpdate:
    @pytest.mark.parametrize("kind", KINDS)
    def test_the_change_is_saved_and_logged_against_no_patient(
        self, world, writer, db_session, kind
    ):
        created = _create(world, writer, kind, KINDS[kind][1])
        changed = _updated(world, writer, kind, created, {"phone_number": "555-0199"})

        assert changed["phone_number"] == "555-0199"
        assert _row(db_session, writer, kind, created).phone_number == "555-0199"
        entries = _agent_entries(db_session)[-2:]
        assert [e.action for e in entries] == [ActionType.CREATED, ActionType.UPDATED]
        assert [e.patient_id for e in entries] == [None, None]
        assert all(KINDS[kind][1]["name"] in e.description for e in entries)

    def test_a_practitioner_takes_a_practice_and_a_specialty_by_name(
        self, world, writer, db_session
    ):
        db_session.add(MedicalSpecialty(name="Neurology", is_active=True))
        db_session.commit()
        practice = _opaque(writer[0], "practices", world.directory["practices"])

        created = _create(
            world,
            writer,
            "practitioners",
            {
                "name": "  Dr. Grace Hopper  ",
                "specialty": "cardiology",
                "linked_practice": practice,
            },
        )
        changed = _updated(
            world, writer, "practitioners", created, {"specialty": "NEUROLOGY"}
        )

        assert created["name"] == "Dr. Grace Hopper"
        assert created["specialty"] == "Cardiology"
        assert created["linked_practice"]["id"] == practice
        assert changed["specialty"] == "Neurology"

    def test_a_specialty_that_is_not_offered_is_refused_with_the_list(
        self, world, writer, db_session
    ):
        db_session.add(MedicalSpecialty(name="Retired", is_active=False))
        db_session.commit()

        for name in ("Wizardry", "Retired"):
            error = _refused(
                world,
                writer,
                "practitioners",
                {"name": "Dr. Grace Hopper", "specialty": name},
            )
            assert error == "specialty must be one of: Cardiology."

    def test_a_practitioner_keeps_a_specialty_since_retired(
        self, world, writer, db_session
    ):
        row = world.directory["practitioners"]
        db_session.get(MedicalSpecialty, row.specialty_id).is_active = False
        db_session.commit()
        record = _read(world, writer, "practitioners", row)

        changed = _updated(
            world, writer, "practitioners", record, {"specialty": "Cardiology"}
        )

        assert changed["specialty"] == "Cardiology"

    @pytest.mark.parametrize("specialty", [None, "", "   "])
    def test_a_specialty_cannot_be_cleared_or_left_out(self, world, writer, specialty):
        record = _read(world, writer, "practitioners", world.directory["practitioners"])

        update = _update(
            world, writer, "practitioners", record, {"specialty": specialty}
        )
        create = _refused(
            world,
            writer,
            "practitioners",
            {"name": "Dr. Grace Hopper", "specialty": specialty},
        )

        assert "specialty" in _error(update)
        assert "specialty" in create

    def test_locations_are_stored_whole_and_replaced(self, world, writer, db_session):
        created = _create(
            world,
            writer,
            "practices",
            {
                "name": "Lake Clinic",
                "locations": [{"city": " Troy "}, {"label": "Annex"}],
            },
        )
        stored = _row(db_session, writer, "practices", created).locations

        replaced = _updated(
            world, writer, "practices", created, {"locations": [{"city": "Albany"}]}
        )
        after_update = _row(db_session, writer, "practices", created).locations
        cleared = _updated(world, writer, "practices", replaced, {"locations": []})

        keys = {"label", "address", "city", "state", "zip", "phone"}
        assert [set(entry) for entry in stored] == [keys, keys]
        assert stored[0]["city"] == "Troy"
        assert [set(entry) for entry in after_update] == [keys]
        assert [entry["city"] for entry in replaced["locations"]] == ["Albany"]
        assert _row(db_session, writer, "practices", created).locations is None
        assert not cleared.get("locations")

    @pytest.mark.parametrize(
        "locations, said",
        [
            ("Troy", "must be a list"),
            (["Troy"], "locations[0]"),
            ([{}], "holds nothing"),
            ([{"city": "  "}], "holds nothing"),
            ([{"planet": "Mars"}], "Unknown field"),
            ([{"city": 7}], "locations[0].city"),
            ([{"city": "x" * 101}], "locations[0].city"),
            ([{"phone": "call me"}], "locations[0].phone"),
            ([{"city": "Troy"}] * 51, "at most 50"),
        ],
    )
    def test_a_bad_location_is_refused(self, world, writer, locations, said):
        error = _refused(
            world,
            writer,
            "practices",
            {"name": "Lake Clinic", "locations": locations},
        )

        assert said in error

    @pytest.mark.parametrize(
        "kind, record, said",
        [
            ("practices", {"name": "x"}, "name"),
            ("practices", {"name": "Lake", "website": "not a site"}, "website"),
            ("pharmacies", {"name": "Hill Pharmacy", "email": "nobody"}, "email"),
            ("pharmacies", {"name": "Hill Pharmacy", "zip_code": "!!"}, "zip_code"),
            (
                "practitioners",
                {"name": "Dr. Who", "specialty": "Cardiology", "rating": 6},
                "rating",
            ),
            (
                "practitioners",
                {"name": "Dr. Who", "specialty": "Cardiology", "specialty_id": 1},
                "Unknown field",
            ),
        ],
    )
    def test_a_bad_value_is_refused(self, world, writer, kind, record, said):
        assert said in _refused(world, writer, kind, record)


class TestSameName:
    @pytest.mark.parametrize("kind", ["practitioners", "pharmacies"])
    def test_a_second_of_a_name_needs_the_flag(self, world, writer, kind):
        row = world.directory[kind]
        record = {**KINDS[kind][1], "name": f" {row.name.upper()} "}

        error = _refused(world, writer, kind, record)
        added = _create(world, writer, kind, record, allow_same_name=True)

        assert _opaque(writer[0], kind, row) in error
        assert "allow_same_name" in error
        assert added["name"] == row.name.upper()

    def test_a_second_practice_of_a_name_is_always_refused(self, world, writer):
        row = world.directory["practices"]

        error = _refused(world, writer, "practices", {"name": "heart clinic"})

        assert _opaque(writer[0], "practices", row) in error
        assert "allow_same_name" not in error

    def test_a_practice_cannot_take_anothers_name(self, world, writer):
        other = _create(world, writer, "practices", {"name": "Lake Clinic"})

        error = _error(
            _update(world, writer, "practices", other, {"name": "HEART CLINIC"})
        )

        assert "already exists" in error

    def test_a_practice_can_change_the_case_of_its_own_name(self, world, writer):
        record = _read(world, writer, "practices", world.directory["practices"])

        changed = _updated(world, writer, "practices", record, {"name": "HEART CLINIC"})

        assert changed["name"] == "HEART CLINIC"
