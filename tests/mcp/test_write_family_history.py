"""What is particular to family history over MCP: the relatives' conditions, kept
inside each family member, and the rules tying a death year to being deceased.

The checks every writable kind shares are in test_write_records.
"""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

import pytest

from app.mcp.ids import decode_id, encode_id
from app.models.family import FamilyCondition, FamilyMember
from app.schemas.validators import latest_today
from tests.mcp.conftest import call_tool, make_patient, tool_data
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_write_records import (
    CHANGED_SINCE,
    _change,
    _error_of,
    _fine,
    _new,
    writer,
)
from tests.mcp.test_write_tools import _agent_entries, _tools

__all__ = ["writer"]  # The fixture, taken from the shared checks

# The year the rule refuses, which near New Year is not the local next year
NEXT_YEAR = latest_today().year + 1


def _add(world, writer, member, *records):
    return call_tool(
        world.client,
        writer[1],
        "create_family_conditions",
        {"family_member": member["id"], "records": list(records)},
    )


def _added(world, writer, member, *records):
    result = _add(world, writer, member, *records)
    assert result.get("isError") is not True, result
    return result["structuredContent"]["records"]


def _member_row(db, writer, member):
    db.expire_all()
    return db.get(FamilyMember, decode_id(writer[0].id, "family_history", member["id"]))


def _condition_row(db, writer, condition):
    db.expire_all()
    return db.get(
        FamilyCondition,
        decode_id(writer[0].id, "family_conditions", condition["id"]),
    )


@pytest.fixture
def member(world, writer):
    return _new(world, writer, "family_history")


class TestDeceased:
    def test_a_death_year_marks_a_new_member_deceased(self, world, writer):
        made = _new(world, writer, "family_history", death_year=2001)

        assert (made["death_year"], made["is_deceased"]) == (2001, True)

    @pytest.mark.parametrize(
        "values",
        [
            {"death_year": 2001, "is_deceased": False},
            {"birth_year": 1960, "death_year": 1950},
            {"birth_year": NEXT_YEAR},
            {"death_year": NEXT_YEAR},
            {"birth_year": 1899},
            {"birth_year": 10**30},
            {"gender": "unknown"},
            {"relationship": "friend"},
        ],
    )
    def test_what_cannot_be_is_not_created(self, world, writer, db_session, values):
        before = db_session.query(FamilyMember).count()
        record = {"name": "John", "relationship": "father", **values}

        result = call_tool(
            world.client, writer[1], "create_family_history", {"record": record}
        )

        _error_of(result)
        assert db_session.query(FamilyMember).count() == before

    def test_an_update_records_a_death_with_both_values(self, world, writer, member):
        error = _error_of(
            _change(world, writer, "family_history", member, {"death_year": 2001})
        )
        changed = _fine(
            _change(
                world,
                writer,
                "family_history",
                member,
                {"death_year": 2001, "is_deceased": True},
            )
        )

        assert "marked as deceased" in error
        assert (changed["death_year"], changed["is_deceased"]) == (2001, True)

    def test_a_death_year_must_be_cleared_with_the_mark(self, world, writer):
        made = _new(world, writer, "family_history", death_year=2001)

        _error_of(
            _change(world, writer, "family_history", made, {"is_deceased": False})
        )
        changed = _fine(
            _change(
                world,
                writer,
                "family_history",
                made,
                {"is_deceased": False, "death_year": None},
            )
        )

        assert (changed["death_year"], changed["is_deceased"]) == (None, False)

    def test_an_old_record_breaking_the_rules_takes_other_changes(
        self, world, writer, db_session, member
    ):
        row = _member_row(db_session, writer, member)
        row.birth_year, row.death_year = 2090, 2095
        db_session.commit()
        fresh = tool_data(
            world.client,
            writer[1],
            "get_record",
            {"category": "family_history", "id": member["id"]},
        )["record"]

        _fine(_change(world, writer, "family_history", fresh, {"notes": "x"}))

        row = _member_row(db_session, writer, member)
        assert (row.notes, row.death_year, row.is_deceased) == ("x", 2095, False)


class TestConditions:
    def test_they_are_saved_inside_the_member(self, world, writer, member):
        made = _added(
            world,
            writer,
            member,
            {"condition_name": " Asthma ", "diagnosis_age": 0, "status": "chronic"},
            {"condition_name": "Gout", "severity": "life-threatening"},
        )

        read = tool_data(
            world.client,
            writer[1],
            "get_record",
            {"category": "family_history", "id": member["id"]},
        )["record"]
        assert [c["condition_name"] for c in read["conditions"]] == ["Asthma", "Gout"]
        assert {c["id"] for c in read["conditions"]} == {m["id"] for m in made}
        assert [m["family_member"] for m in made] == [member["id"], member["id"]]
        assert made[0]["diagnosis_age"] == 0
        assert all(m["updated_at"] for m in made)

    @pytest.mark.parametrize(
        "bad",
        [
            {"severity": "mild"},
            {"condition_name": " a "},
            {"condition_name": "n" * 201},
            {"condition_name": "Flu", "diagnosis_age": -1},
            {"condition_name": "Flu", "diagnosis_age": 121},
            {"condition_name": "Flu", "severity": "critical"},
            {"condition_name": "Flu", "status": "cured"},
            {"condition_name": "Flu", "condition_type": "unknown"},
            {"condition_name": "Flu", "icd10_code": "x" * 11},
            {"condition_name": "Flu", "family_member_id": 1},
        ],
    )
    def test_one_bad_record_saves_none(self, world, writer, db_session, member, bad):
        before = db_session.query(FamilyCondition).count()

        error = _error_of(
            _add(world, writer, member, {"condition_name": "Asthma"}, bad)
        )

        assert error.startswith("records[2]: ")
        assert db_session.query(FamilyCondition).count() == before

    def test_only_what_is_sent_changes(self, world, writer, db_session, member):
        made = _added(
            world, writer, member, {"condition_name": "Asthma", "notes": "Child"}
        )[0]

        changed = _fine(
            _change(world, writer, "family_conditions", made, {"status": "resolved"})
        )
        stale = _error_of(
            _change(world, writer, "family_conditions", made, {"notes": "late"})
        )
        cleared = _error_of(
            _change(
                world, writer, "family_conditions", changed, {"condition_name": None}
            )
        )

        row = _condition_row(db_session, writer, made)
        assert (row.condition_name, row.status, row.notes) == (
            "Asthma",
            "resolved",
            "Child",
        )
        assert stale.startswith(CHANGED_SINCE)
        assert cleared == "condition_name cannot be cleared."

    def test_the_activity_entries_point_at_the_right_record(
        self, world, writer, db_session, member
    ):
        made = _added(world, writer, member, {"condition_name": "Asthma"})[0]
        added = _agent_entries(db_session)[-1]
        added = (added.entity_type, added.entity_id, added.patient_id)
        _fine(_change(world, writer, "family_conditions", made, {"notes": "x"}))
        updated = _agent_entries(db_session)[-1]

        member_row = _member_row(db_session, writer, member)
        row = _condition_row(db_session, writer, made)
        assert added == ("family_member", member_row.id, world.patient.id)
        assert (updated.entity_type, updated.entity_id, updated.patient_id) == (
            "family_condition",
            row.id,
            world.patient.id,
        )
        assert "family condition of family member" in updated.description

    def test_another_patients_member_and_condition_are_not_found(
        self, world, writer, db_session, mcp_user, member
    ):
        made = _added(world, writer, member, {"condition_name": "Asthma"})[0]
        other = make_patient(db_session, mcp_user[0], "Other")
        token, secret = world.token_with(None, patients=[other], name="Elsewhere")
        member_id = _member_row(db_session, writer, member).id
        condition_id = _condition_row(db_session, writer, made).id

        added = call_tool(
            world.client,
            secret,
            "create_family_conditions",
            {
                "family_member": encode_id(token.id, "family_history", member_id),
                "records": [{"condition_name": "Gout"}],
            },
        )
        changed = call_tool(
            world.client,
            secret,
            "update_family_conditions",
            {
                "id": encode_id(token.id, "family_conditions", condition_id),
                "updated_at": made["updated_at"],
                "changes": {"notes": "x"},
            },
        )

        assert "could not be found" in _error_of(added)
        assert "could not be found" in _error_of(changed)
        assert _condition_row(db_session, writer, made).notes is None


def test_read_access_offers_no_family_history_tools(world):
    world.set_matrix(READ_EVERYTHING)
    secret = world.token_with(None, name="Reader")[1]

    listed = _tools(world.client, secret)

    assert not [name for name in listed if "family" in name]


def test_a_member_made_for_another_patient_stays_theirs(
    world, writer, db_session, mcp_user
):
    other = make_patient(db_session, mcp_user[0], "Other")
    theirs = FamilyMember(patient_id=other.id, name="Theirs", relationship="uncle")
    db_session.add(theirs)
    db_session.commit()

    result = _add(
        world,
        writer,
        {"id": encode_id(writer[0].id, "family_history", theirs.id)},
        {"condition_name": "Gout"},
    )

    assert "could not be found" in _error_of(result)
