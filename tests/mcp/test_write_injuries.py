"""What is particular to injuries over MCP: the type picked by name from the shared
list, and its links.

The checks every writable kind shares are in test_write_records.
"""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

import pytest

from app.models.models import (
    Condition,
    InjuryCondition,
    InjuryMedication,
    InjuryProcedure,
    InjuryTreatment,
    InjuryType,
)
from tests.mcp.conftest import make_patient
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_links import _create as _link_records
from tests.mcp.test_links import (
    _error,
    _id,
    _made,
    _record,
    _remove,
    _rows,
    _update,
    _updated,
)
from tests.mcp.test_write_records import (
    _change,
    _count,
    _error_of,
    _fine,
    _new,
    _row,
    _create,
    writer,
)
from tests.mcp.test_write_tools import _tools

__all__ = ["writer"]  # The fixture, taken from the shared checks

# The factories keep "Fracture"; the list is shared, so its order is by name
UNKNOWN = "injury_type must be one of: Burn, Fracture, Sprain/Strain."


@pytest.fixture
def types(world, db_session):
    db_session.add_all([InjuryType(name="Sprain/Strain"), InjuryType(name="Burn")])
    db_session.commit()
    return {row.name: row.id for row in db_session.query(InjuryType)}


class TestInjuryType:
    @pytest.mark.parametrize("name", ["Sprain/Strain", "  sprain/STRAIN  "])
    def test_it_is_picked_by_name(self, world, writer, db_session, types, name):
        record = _new(world, writer, "injuries", injury_type=name)

        row = _row(db_session, writer[0], "injuries", record["id"])
        assert row.injury_type_id == types["Sprain/Strain"]
        assert record["injury_type"] == "Sprain/Strain"

    def test_an_update_changes_it_and_shows_the_new_one(
        self, world, writer, db_session, types
    ):
        record = _new(world, writer, "injuries", injury_type="Burn")

        changed = _fine(
            _change(world, writer, "injuries", record, {"injury_type": "Fracture"})
        )

        assert changed["injury_type"] == "Fracture"
        row = _row(db_session, writer[0], "injuries", record["id"])
        assert row.injury_type_id == types["Fracture"]

    @pytest.mark.parametrize("cleared", [None, "   "])
    def test_no_name_clears_it(self, world, writer, db_session, types, cleared):
        record = _new(world, writer, "injuries", injury_type="Burn")

        changed = _fine(
            _change(world, writer, "injuries", record, {"injury_type": cleared})
        )

        assert changed["injury_type"] is None
        row = _row(db_session, writer[0], "injuries", record["id"])
        assert row.injury_type_id is None

    # "%" and "_" would match any type if the name were used as a pattern
    @pytest.mark.parametrize("name", ["Whiplash", "%", "_urn", "Fract%"])
    def test_a_name_that_is_not_listed_is_refused(
        self, world, writer, db_session, types, name
    ):
        record = _new(world, writer, "injuries")
        before = _count(db_session, "injuries")

        create = _error_of(_create(world, writer, "injuries", injury_type=name))
        update = _error_of(
            _change(world, writer, "injuries", record, {"injury_type": name})
        )

        assert create == update == UNKNOWN
        assert _count(db_session, "injuries") == before
        assert db_session.query(InjuryType).count() == len(types)

    def test_only_text_names_a_type(self, world, writer, types):
        error = _error_of(_create(world, writer, "injuries", injury_type=1))

        assert error == "injury_type must be text."

    def test_the_tools_offer_it_by_name_only(self, world, writer):
        listed = _tools(world.client, writer[1])

        create = listed["create_injuries"]["inputSchema"]["properties"]["record"]
        update = listed["update_injuries"]["inputSchema"]["properties"]["changes"]

        for schema in (create, update):
            assert schema["properties"]["injury_type"]["type"] == ["string", "null"]
            # As long as a type's name can be, so every listed one can be sent
            assert schema["properties"]["injury_type"]["maxLength"] == 100
            assert "injury_type_id" not in schema["properties"]


@pytest.fixture
def injury_linker(world):
    """(token, secret) that may write injuries and everything they can be linked to."""
    world.set_matrix(
        {
            **READ_EVERYTHING,
            "injuries": "write",
            "visits": "write",
            "medications": "write",
            "conditions": "write",
            "procedures": "write",
            "treatments": "write",
        }
    )
    return world.token_with(None, name="Injury linker")


def _ends(world, writer, kind):
    return {
        "from": _id(writer[0], "injuries", world.records["injuries"]),
        "to": _id(writer[0], kind, world.records[kind]),
    }


TABLES = {
    "conditions": InjuryCondition,
    "medications": InjuryMedication,
    "procedures": InjuryProcedure,
    "treatments": InjuryTreatment,
}


class TestInjuryLinks:
    def test_a_visit_can_be_linked(self, world, injury_linker):
        links = _made(world, injury_linker, _ends(world, injury_linker, "visits"))

        assert len(links) == 1

    @pytest.mark.parametrize("kind", TABLES)
    def test_the_others_are_added_changed_and_removed(
        self, world, injury_linker, db_session, kind
    ):
        item = {**_ends(world, injury_linker, kind), "note": "  Since the fall  "}

        (link,) = _made(world, injury_linker, item)

        assert link["note"] == "Since the fall"
        shown = _record(world, injury_linker, "injuries", world.records["injuries"])
        assert [each["category"] for each in shown["links"]] == [kind]

        changed = _updated(world, injury_linker, link, {"note": "Later"})
        stale = _error(_update(world, injury_linker, link, {"note": "Too late"}))
        assert "changed since you read it" in stale
        assert [row.relevance_note for row in _rows(db_session, TABLES[kind])] == [
            "Later"
        ]

        removed = _remove(world, injury_linker, changed)
        assert removed.get("isError") is not True, removed
        assert _rows(db_session, TABLES[kind]) == []

    def test_a_record_of_another_patient_is_refused(self, world, db_session):
        second = make_patient(db_session, world.user, "Second")
        theirs = Condition(patient_id=second.id, diagnosis="Asthma", status="active")
        db_session.add(theirs)
        db_session.commit()
        world.set_matrix(
            {**READ_EVERYTHING, "injuries": "write", "conditions": "write"}
        )
        both = world.token_with(None, patients=[world.patient, second], name="Both")
        item = {
            "from": _id(both[0], "injuries", world.records["injuries"]),
            "to": _id(both[0], "conditions", theirs),
        }

        error = _error(_link_records(world, both, item))

        assert "belong to different patients" in error
        assert _rows(db_session, InjuryCondition) == []

    def test_its_links_have_no_type(self, world, injury_linker, db_session):
        item = {
            **_ends(world, injury_linker, "medications"),
            "attributes": {"relationship_type": "side_effect"},
        }

        error = _error(_link_records(world, injury_linker, item))

        assert "Unknown attribute" in error
        assert _rows(db_session, InjuryMedication) == []

    def test_write_on_injuries_and_medications_offers_the_link_tools(self, world):
        world.set_matrix(
            {**READ_EVERYTHING, "injuries": "write", "medications": "write"}
        )
        secret = world.token_with(None, name="One pair")[1]

        assert "create_links" in _tools(world.client, secret)
