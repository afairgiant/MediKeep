"""Imaging studies: changed by agents, never created by them."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

import pytest

from app.mcp.ids import encode_id
from app.mcp.registry import REGISTRY
from app.models.associations import EncounterImagingStudy, ImagingStudyLabResult
from app.models.imaging import ImagingStudy
from tests.mcp.conftest import call_tool, tool_data
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_links import _error, _link, _made, _rows
from tests.mcp.test_write_tools import _agent_entries, _rpc, _tools


@pytest.fixture
def writer(world):
    """(token, secret) that may write imaging studies and visits, and read all."""
    world.set_matrix({**READ_EVERYTHING, "imaging_studies": "write", "visits": "write"})
    return world.token_with(None, name="Imaging writer")


def _read(world, writer):
    study = world.records["imaging_studies"]
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {
            "category": "imaging_studies",
            "id": encode_id(writer[0].id, "imaging_studies", study.id),
        },
    )["record"]


def _change(world, writer, changes, updated_at=None):
    record = _read(world, writer)
    return call_tool(
        world.client,
        writer[1],
        "update_imaging_studies",
        {
            "id": record["id"],
            "updated_at": updated_at or record["updated_at"],
            "changes": changes,
        },
    )


def _changed(world, writer, changes):
    result = _change(world, writer, changes)
    assert result.get("isError") is not True, result
    return result["structuredContent"]["record"]


def _stored(world, db):
    db.expire_all()
    return db.get(ImagingStudy, world.records["imaging_studies"].id)


def test_what_a_person_can_edit_is_changed(world, writer, db_session):
    changed = _changed(
        world,
        writer,
        {
            "title": "  Chest CT, follow-up  ",
            "report_text": "\nNo change since March.\n",
            "notes": "  Ask about the nodule  ",
            "tags": ["Follow Up"],
            "practitioner": None,
        },
    )

    assert changed["title"] == "Chest CT, follow-up"
    assert changed["report_text"] == "No change since March."
    assert changed["notes"] == "Ask about the nodule"
    assert changed["tags"] == ["follow-up"]
    assert changed["practitioner"] is None
    study = _stored(world, db_session)
    # What came from the files stays
    assert (study.body_part, study.series_count, study.instance_count) == (
        "chest",
        2,
        120,
    )
    entry = _agent_entries(db_session)[-1]
    assert entry.entity_type == "imaging_study"
    assert entry.entity_id == study.id


def test_cleared_text_is_null_and_the_rest_stays(world, writer, db_session):
    practitioner = encode_id(
        writer[0].id, "practitioners", world.directory["practitioners"].id
    )
    _changed(world, writer, {"practitioner": practitioner, "notes": "x"})

    changed = _changed(world, writer, {"title": "   ", "notes": None})

    study = _stored(world, db_session)
    assert (study.title, study.notes) == (None, None)
    assert study.report_text == "No acute findings."
    assert changed["practitioner"]["id"] == practitioner


def test_a_long_report_is_kept_whole(world, writer, db_session):
    _changed(world, writer, {"report_text": "r" * 50000})

    assert len(_stored(world, db_session).report_text) == 50000


@pytest.mark.parametrize(
    "changes,message",
    [
        ({"report_text": "r" * 50001}, "report_text must be at most 50000"),
        ({"notes": "n" * 5001}, "notes must be at most 5000"),
        ({"title": "t" * 256}, "title must be at most 255"),
        ({"notes": "a\x00b"}, "null character"),
        ({"report_text": 5}, "report_text must be text"),
        ({"study_date": "2020-01-01"}, "Unknown field in changes: study_date"),
        ({"body_part": "head"}, "Unknown field in changes: body_part"),
        ({"series_count": 9}, "Unknown field in changes: series_count"),
        ({"patient_id": 1}, "patient_id cannot be set"),
    ],
)
def test_a_bad_change_writes_nothing(world, writer, db_session, changes, message):
    error = _error(_change(world, writer, changes))

    assert message in error
    study = _stored(world, db_session)
    assert (study.title, study.report_text) == ("Chest CT", "No acute findings.")
    assert _agent_entries(db_session)[-1].event_metadata["tool"] == "get_record"


def test_a_study_changed_since_it_was_read_is_not_overwritten(
    world, writer, db_session
):
    first = _read(world, writer)["updated_at"]
    _changed(world, writer, {"notes": "first"})

    error = _error(_change(world, writer, {"notes": "second"}, updated_at=first))

    assert "changed since you read it" in error
    assert _stored(world, db_session).notes == "first"


def test_there_is_no_create_tool(world, writer):
    listed = _tools(world.client, writer[1])
    answer = _rpc(
        world.client,
        writer[1],
        "tools/call",
        {"name": "create_imaging_studies", "arguments": {"record": {}}},
    )

    assert "update_imaging_studies" in listed
    assert "create_imaging_studies" not in listed
    assert answer["error"]["message"] == "Unknown tool: create_imaging_studies"


def test_read_access_offers_no_update(world):
    world.set_matrix(READ_EVERYTHING)
    secret = world.token_with(None, name="Reader")[1]

    assert "update_imaging_studies" not in _tools(world.client, secret)


def test_a_study_can_now_be_linked(world, writer, db_session):
    study = ("imaging_studies", world.records["imaging_studies"])
    visit = ("visits", world.records["visits"])

    _made(world, writer, _link(world, writer, visit, study, note="Reviewed"))

    (row,) = _rows(db_session, EncounterImagingStudy)
    assert (row.imaging_study_id, row.encounter_id) == (study[1].id, visit[1].id)


class TestNameOfAStudy:
    """A study is named for other records as ImagingStudy.display_name names it: its
    title, else its description, else its modality codes."""

    @pytest.mark.parametrize(
        "title, description, modalities, name",
        [
            ("Chest CT", "Description", ["CT"], "Chest CT"),
            (None, "Description", ["CT"], "Description"),
            ("", "", ["CT", "MR"], "CT, MR"),
            (None, None, ["CT"], "CT"),
            (None, None, [], None),
            (None, None, None, None),
        ],
    )
    def test_the_first_that_has_text_is_the_name(
        self, title, description, modalities, name
    ):
        spec = REGISTRY["imaging_studies"]

        assert spec.name_of([title, description, modalities]) == name

    def test_a_link_to_an_unnamed_study_shows_its_modalities(
        self, world, writer, db_session
    ):
        study = world.records["imaging_studies"]
        study.title = None
        study.modalities = ["CT", "MR"]
        db_session.commit()
        visit = ("visits", world.records["visits"])

        made = _made(
            world, writer, _link(world, writer, visit, ("imaging_studies", study))
        )[0]
        shown = tool_data(
            world.client,
            writer[1],
            "get_record",
            {"category": "visits", "id": made["from"]["id"]},
        )["record"]["links"]

        assert made["to"]["name"] == "CT, MR"
        assert [link["name"] for link in shown] == ["CT, MR"]
        (entry,) = [
            e
            for e in _agent_entries(db_session)
            if e.event_metadata["tool"] == "create_links"
        ]
        assert entry.event_metadata["between"].endswith("imaging_studies: CT, MR")


def test_a_study_and_a_lab_result_are_linked_and_unlinked(world, db_session):
    world.set_matrix(
        {**READ_EVERYTHING, "imaging_studies": "write", "lab_results": "write"}
    )
    writer = world.token_with(None, name="Lab linker")
    study = ("imaging_studies", world.records["imaging_studies"])
    lab = ("lab_results", world.records["lab_results"])

    made = _made(world, writer, _link(world, writer, study, lab, note="Same work-up"))
    (row,) = _rows(db_session, ImagingStudyLabResult)
    assert (row.imaging_study_id, row.lab_result_id) == (study[1].id, lab[1].id)

    removed = call_tool(
        world.client,
        writer[1],
        "remove_links",
        {
            "links": [
                {
                    "from": made[0]["from"]["id"],
                    "to": made[0]["to"]["id"],
                    "updated_at": made[0]["updated_at"],
                }
            ]
        },
    )

    assert removed.get("isError") is not True, removed
    assert _rows(db_session, ImagingStudyLabResult) == []
