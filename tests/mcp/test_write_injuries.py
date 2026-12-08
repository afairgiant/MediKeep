"""What is particular to injuries over MCP: the type picked by name from the shared
list, and the links agents can read but not change.

The checks every writable kind shares are in test_write_records.
"""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

import pytest

from app.models.models import InjuryCondition, InjuryType
from tests.mcp.conftest import call_tool
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_links import _create as _link_records
from tests.mcp.test_links import _error, _id, _made, _record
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
        }
    )
    return world.token_with(None, name="Injury linker")


def _ends(world, writer, kind):
    return {
        "from": _id(writer[0], "injuries", world.records["injuries"]),
        "to": _id(writer[0], kind, world.records[kind]),
    }


CLOSED = ["conditions", "medications", "procedures"]


class TestInjuryLinks:
    def test_a_visit_can_be_linked(self, world, injury_linker):
        links = _made(world, injury_linker, _ends(world, injury_linker, "visits"))

        assert len(links) == 1

    @pytest.mark.parametrize("kind", CLOSED)
    def test_the_others_cannot_be_added(self, world, injury_linker, kind):
        error = _error(
            _link_records(world, injury_linker, _ends(world, injury_linker, kind))
        )

        pair = " and ".join(sorted(["injuries", kind]))
        assert error == (
            f"links[1]: Links between {pair} can be read but not changed: the "
            "MediKeep web app does not show them yet."
        )

    @pytest.mark.parametrize("tool", ["update_links", "remove_links"])
    def test_a_stored_one_is_shown_but_not_changed(
        self, world, injury_linker, db_session, tool
    ):
        injury, condition = (
            world.records["injuries"],
            world.records["conditions"],
        )
        db_session.add(
            InjuryCondition(
                injury_id=injury.id, condition_id=condition.id, relevance_note="Old"
            )
        )
        db_session.commit()
        shown = _record(world, injury_linker, "injuries", injury)["links"]
        (link,) = [item for item in shown if item["category"] == "conditions"]
        item = {
            **_ends(world, injury_linker, "conditions"),
            "updated_at": link["updated_at"],
        }
        if tool == "update_links":
            item["changes"] = {"note": "New"}

        error = _error(
            call_tool(world.client, injury_linker[1], tool, {"links": [item]})
        )

        assert "can be read but not changed" in error
        db_session.expire_all()
        assert [row.relevance_note for row in db_session.query(InjuryCondition)] == [
            "Old"
        ]

    def test_the_tools_do_not_offer_them(self, world, injury_linker):
        listed = _tools(world.client, injury_linker[1])

        description = listed["create_links"]["description"]

        assert "injuries with visits;" in description

    def test_write_on_injuries_and_medications_alone_offers_no_link_tools(self, world):
        world.set_matrix(
            {**READ_EVERYTHING, "injuries": "write", "medications": "write"}
        )
        secret = world.token_with(None, name="Closed pair")[1]

        listed = _tools(world.client, secret)

        assert "create_injuries" in listed
        assert "create_links" not in listed
