"""What is particular to symptoms over MCP: episodes, the dates they keep on the
symptom, short lists, and the links agents can read but not change.

The checks every writable kind shares are in test_write_records, and the date rules
themselves in tests/api/test_symptom_dates.
"""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from datetime import date, time, timedelta

import pytest

from app.mcp.ids import decode_id, encode_id
from app.models.clinical import Symptom, SymptomOccurrence
from tests.mcp.conftest import call_tool, make_patient, tool_data
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_links import _create as _link_records
from tests.mcp.test_links import _error, _id, _made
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


def _episode(day, **extra):
    return {"occurrence_date": day, "severity": "mild", **extra}


def _log(world, writer, symptom, *records):
    return call_tool(
        world.client,
        writer[1],
        "create_symptom_occurrences",
        {"symptom": symptom["id"], "records": list(records)},
    )


def _logged(world, writer, symptom, *records):
    result = _log(world, writer, symptom, *records)
    assert result.get("isError") is not True, result
    return result["structuredContent"]["records"]


def _read(world, writer, symptom):
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {"category": "symptoms", "id": symptom["id"]},
    )["record"]


def _symptom_row(db, writer, symptom):
    db.expire_all()
    return db.get(Symptom, decode_id(writer[0].id, "symptoms", symptom["id"]))


def _episode_row(db, writer, episode):
    db.expire_all()
    return db.get(
        SymptomOccurrence,
        decode_id(writer[0].id, "symptom_occurrences", episode["id"]),
    )


def _dates(record):
    return record["first_occurrence_date"], record["last_occurrence_date"]


@pytest.fixture
def symptom(world, writer):
    return _new(world, writer, "symptoms", first_occurrence_date="2024-01-05")


class TestLoggingEpisodes:
    def test_they_are_saved_and_the_symptom_dates_follow(self, world, writer, symptom):
        made = _logged(
            world,
            writer,
            symptom,
            _episode("2025-06-01", occurrence_time="07:30", pain_scale=4),
            _episode("2025-03-01"),
        )

        read = _read(world, writer, symptom)
        assert _dates(read) == ("2024-01-05", "2025-06-01")
        assert {item["id"] for item in read["occurrences"]} == {m["id"] for m in made}
        assert [m["symptom"] for m in made] == [symptom["id"], symptom["id"]]
        assert made[0]["occurrence_time"] == "07:30:00"
        assert all(m["updated_at"] for m in made)

    def test_an_earlier_episode_moves_the_first_date_back(self, world, writer, symptom):
        _logged(world, writer, symptom, _episode("2023-05-01"))

        assert _dates(_read(world, writer, symptom)) == ("2023-05-01", "2023-05-01")

    def test_the_symptom_then_counts_as_changed(self, world, writer, symptom):
        _logged(world, writer, symptom, _episode("2025-06-01"))

        error = _error_of(
            _change(world, writer, "symptoms", symptom, {"category": "Head"})
        )

        assert error.startswith(CHANGED_SINCE)

    @pytest.mark.parametrize(
        "bad",
        [
            {"occurrence_date": "2025-01-01"},
            {"severity": "mild"},
            _episode("2025-01-01", severity="awful"),
            _episode("2025-01-01", pain_scale=11),
            _episode("2025-01-01", resolved_date="2024-12-31"),
            _episode(
                "2025-01-01",
                resolved_date=(date.today() + timedelta(days=30)).isoformat(),
            ),
            _episode("2025-01-01", time_of_day="morning"),
            _episode("2025-01-01", symptom_id=1),
            _episode("2025-01-01", triggers="stress"),
            _episode("2025-01-01", triggers=[1]),
            _episode("2025-01-01", triggers=[f"t{n}" for n in range(21)]),
            _episode("2025-01-01", relief_methods=["r" * 101]),
        ],
    )
    def test_one_bad_record_saves_none(self, world, writer, db_session, symptom, bad):
        before = db_session.query(SymptomOccurrence).count()

        error = _error_of(_log(world, writer, symptom, _episode("2025-06-01"), bad))

        assert error.startswith("records[2]: ")
        db_session.expire_all()
        assert db_session.query(SymptomOccurrence).count() == before
        row = _symptom_row(db_session, writer, symptom)
        assert row.last_occurrence_date is None

    def test_lists_are_tidied_and_keep_their_case(
        self, world, writer, db_session, symptom
    ):
        (made,) = _logged(
            world,
            writer,
            symptom,
            _episode("2025-06-01", triggers=[" Red Wine ", "Red Wine", "Heat"]),
        )

        row = _episode_row(db_session, writer, made)
        assert row.triggers == ["Red Wine", "Heat"]
        assert not row.relief_methods

    def test_the_symptom_must_be_one_the_token_reaches(
        self, world, writer, db_session, mcp_user, symptom
    ):
        other = make_patient(db_session, mcp_user[0], "Other")
        token, secret = world.token_with(None, patients=[other], name="Elsewhere")
        row = _symptom_row(db_session, writer, symptom)

        result = call_tool(
            world.client,
            secret,
            "create_symptom_occurrences",
            {
                "symptom": encode_id(token.id, "symptoms", row.id),
                "records": [_episode("2025-06-01")],
            },
        )

        assert "could not be found" in _error_of(result)


class TestChangingEpisodes:
    @pytest.fixture
    def episodes(self, world, writer, symptom):
        return _logged(
            world, writer, symptom, _episode("2025-03-01"), _episode("2025-06-01")
        )

    def test_an_episode_the_token_does_not_reach_is_not_found(
        self, world, writer, db_session, mcp_user, episodes
    ):
        other = make_patient(db_session, mcp_user[0], "Other")
        token, secret = world.token_with(None, patients=[other], name="Elsewhere")
        row = _episode_row(db_session, writer, episodes[0])

        result = call_tool(
            world.client,
            secret,
            "update_symptom_occurrences",
            {
                "id": encode_id(token.id, "symptom_occurrences", row.id),
                "updated_at": episodes[0]["updated_at"],
                "changes": {"notes": "Reached"},
            },
        )

        assert "could not be found" in _error_of(result)
        assert _episode_row(db_session, writer, episodes[0]).notes is None

    def test_a_new_day_moves_the_symptom_dates(self, world, writer, symptom, episodes):
        changed = _fine(
            _change(
                world,
                writer,
                "symptom_occurrences",
                episodes[1],
                {"occurrence_date": "2023-12-01"},
            )
        )

        assert changed["occurrence_date"] == "2023-12-01"
        assert _dates(_read(world, writer, symptom)) == ("2023-12-01", "2025-03-01")

    def test_only_what_is_sent_changes(self, world, writer, db_session, episodes):
        _fine(
            _change(
                world,
                writer,
                "symptom_occurrences",
                episodes[0],
                {"resolved_time": "09:15", "relief_methods": ["Sleep"]},
            )
        )

        row = _episode_row(db_session, writer, episodes[0])
        assert row.resolved_time == time(9, 15)
        assert row.relief_methods == ["Sleep"]
        assert (row.occurrence_date, row.severity) == (date(2025, 3, 1), "mild")

    @pytest.mark.parametrize(
        "changes",
        [
            {"occurrence_date": None},
            {"severity": None},
            {"severity": ""},
            {"resolved_date": "2025-02-28"},
        ],
    )
    def test_what_cannot_be_is_refused(
        self, world, writer, db_session, episodes, changes
    ):
        _error_of(_change(world, writer, "symptom_occurrences", episodes[0], changes))

        row = _episode_row(db_session, writer, episodes[0])
        assert (row.occurrence_date, row.severity) == (date(2025, 3, 1), "mild")
        assert row.resolved_date is None

    def test_the_activity_entry_names_the_symptom(
        self, world, writer, db_session, symptom, episodes
    ):
        _fine(
            _change(world, writer, "symptom_occurrences", episodes[0], {"notes": "x"})
        )

        entry = _agent_entries(db_session)[-1]
        assert entry.entity_type == "symptom"
        assert entry.entity_id == _symptom_row(db_session, writer, symptom).id
        assert "symptom episode" in entry.description

    def test_the_first_date_cannot_pass_a_logged_episode(
        self, world, writer, symptom, episodes
    ):
        fresh = _read(world, writer, symptom)

        error = _error_of(
            _change(
                world,
                writer,
                "symptoms",
                fresh,
                {"first_occurrence_date": "2025-04-01"},
            )
        )
        changed = _fine(
            _change(
                world,
                writer,
                "symptoms",
                fresh,
                {"first_occurrence_date": "2025-03-01"},
            )
        )

        assert error == "First occurrence date cannot be after a logged episode"
        assert changed["first_occurrence_date"] == "2025-03-01"


def test_read_access_offers_no_symptom_tools(world):
    world.set_matrix(READ_EVERYTHING)
    secret = world.token_with(None, name="Reader")[1]

    listed = _tools(world.client, secret)

    assert not [name for name in listed if "symptom" in name]


@pytest.fixture
def symptom_linker(world):
    """(token, secret) that may write symptoms and what they can be linked to."""
    world.set_matrix(
        {
            **READ_EVERYTHING,
            "symptoms": "write",
            "visits": "write",
            "conditions": "write",
        }
    )
    return world.token_with(None, name="Symptom linker")


def _ends(world, writer, kind):
    return {
        "from": _id(writer[0], "symptoms", world.records["symptoms"]),
        "to": _id(writer[0], kind, world.records[kind]),
    }


class TestSymptomLinks:
    def test_a_visit_can_be_linked(self, world, symptom_linker):
        links = _made(world, symptom_linker, _ends(world, symptom_linker, "visits"))

        assert len(links) == 1

    @pytest.mark.parametrize("kind", ["conditions", "medications", "treatments"])
    def test_the_others_can_only_be_read(self, world, symptom_linker, kind):
        error = _error(
            _link_records(world, symptom_linker, _ends(world, symptom_linker, kind))
        )

        pair = " and ".join(sorted(["symptoms", kind]))
        assert error.startswith(f"links[1]: Links between {pair} can be read but not")

    def test_the_tools_do_not_offer_them(self, world, symptom_linker):
        listed = _tools(world.client, symptom_linker[1])

        assert "symptoms with visits;" in listed["create_links"]["description"]
