"""Links between records: shown by get_record, made, changed and removed by tools."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import event

from app.mcp import server as mcp_server
from app.mcp import link_writes
from app.mcp.ids import encode_id
from app.mcp.link_pairs import MAX_LINKS_PER_CATEGORY
from app.models.activity_log import ActionType, EntityType
from app.models.associations import (
    EncounterCondition,
    EncounterLabResult,
    EncounterMedication,
    LabResultCondition,
    LabResultMedication,
)
from app.models.clinical import Condition, Encounter
from app.models.labs import LabResult
from tests.mcp.conftest import JsonLog, call_tool, make_patient, tool_data
from tests.mcp.factories import READ_EVERYTHING
from tests.row_lock_recorder import recorded_locks
from tests.mcp.test_write_tools import _agent_entries, _rpc, _tools


def _id(token, kind, row):
    return encode_id(token.id, kind, row.id)


@pytest.fixture
def linker(world):
    """(token, secret) that may write visits, lab results and medications, and read all."""
    world.set_matrix(
        {
            **READ_EVERYTHING,
            "visits": "write",
            "lab_results": "write",
            "medications": "write",
        }
    )
    return world.token_with(None, name="Linker")


@pytest.fixture
def far_linker(world):
    """As linker, and may also write conditions and procedures."""
    world.set_matrix(
        {
            **READ_EVERYTHING,
            "visits": "write",
            "lab_results": "write",
            "medications": "write",
            "conditions": "write",
            "procedures": "write",
        }
    )
    return world.token_with(None, name="Far linker")


def _link(world, writer, first, second, **extra):
    """A create_links item for two of the world's records, as (kind, row) pairs."""
    return {
        "from": _id(writer[0], *first),
        "to": _id(writer[0], *second),
        **extra,
    }


def _create(world, writer, *items):
    return call_tool(world.client, writer[1], "create_links", {"links": list(items)})


def _made(world, writer, *items):
    result = _create(world, writer, *items)
    assert result.get("isError") is not True, result
    return result["structuredContent"]["links"]


def _error(result):
    assert result["isError"] is True, result
    return result["content"][0]["text"]


def _record(world, writer, kind, row):
    return tool_data(
        world.client,
        writer[1],
        "get_record",
        {"category": kind, "id": _id(writer[0], kind, row)},
    )["record"]


def _rows(db, model):
    db.expire_all()
    return db.query(model).order_by(model.id).all()


@pytest.fixture
def visit(world):
    return ("visits", world.records["visits"])


@pytest.fixture
def lab(world):
    return ("lab_results", world.records["lab_results"])


@pytest.fixture
def medication(world):
    return ("medications", world.records["medications"])


@pytest.fixture
def condition(world):
    return ("conditions", world.records["conditions"])


@pytest.fixture
def procedure(world):
    return ("procedures", world.records["procedures"])


# ---------------------------------------------------------------------------
# Who gets the tools
# ---------------------------------------------------------------------------


class TestWhoSeesTheTools:
    TOOLS = ("create_links", "update_links", "remove_links")

    def test_a_token_that_cannot_write_any_pair_does_not_see_them(self, world):
        listed = _tools(world.client, world.secret)

        assert not set(self.TOOLS) & set(listed)
        for tool in self.TOOLS:
            answer = _rpc(
                world.client,
                world.secret,
                "tools/call",
                {"name": tool, "arguments": {"links": []}},
            )
            assert answer["error"]["message"] == f"Unknown tool: {tool}"

    def test_write_on_only_one_kind_of_a_pair_is_not_enough(self, world):
        # Visits have a partner among the kinds with write tools only when one is
        # writable too
        world.set_matrix({**READ_EVERYTHING, "visits": "write"})
        narrow = world.token_with(None, name="Visits only")

        assert not set(self.TOOLS) & set(_tools(world.client, narrow[1]))

    def test_write_on_both_kinds_of_a_pair_is_enough(self, world, linker):
        listed = _tools(world.client, linker[1])

        assert set(self.TOOLS) <= set(listed)
        create = listed["create_links"]["inputSchema"]
        assert create["properties"]["links"]["maxItems"] == 100
        assert listed["remove_links"]["annotations"]["destructiveHint"] is True
        assert listed["create_links"]["annotations"]["destructiveHint"] is False
        assert "visits with" in listed["create_links"]["description"]

    def test_vitals_only_is_not_a_pair(self, world):
        world.set_matrix({**READ_EVERYTHING, "vitals": "write"})
        vitals = world.token_with(None, name="Vitals")

        assert not set(self.TOOLS) & set(_tools(world.client, vitals[1]))


# ---------------------------------------------------------------------------
# Reading links
# ---------------------------------------------------------------------------


class TestReadingLinks:
    def test_both_ends_show_the_link(self, world, linker, visit, lab):
        made = _made(
            world,
            linker,
            _link(
                world,
                linker,
                visit,
                lab,
                note="Ordered at the visit",
                attributes={"purpose": "ordered_during"},
            ),
        )

        from_visit = _record(world, linker, *visit)["links"]
        from_lab = _record(world, linker, *lab)["links"]

        assert from_visit == [
            {
                "category": "lab_results",
                "id": _id(linker[0], *lab),
                "name": "Lipid panel",
                "note": "Ordered at the visit",
                "attributes": {"purpose": "ordered_during"},
                "updated_at": made[0]["updated_at"],
            }
        ]
        assert [(x["category"], x["name"]) for x in from_lab] == [
            ("visits", world.records["visits"].reason)
        ]
        assert from_lab[0]["id"] == _id(linker[0], *visit)

    def test_a_link_with_no_attributes_set_shows_them_null(
        self, world, linker, visit, lab
    ):
        _made(world, linker, _link(world, linker, visit, lab))

        link = _record(world, linker, *visit)["links"][0]

        assert link["note"] is None
        assert link["attributes"] == {"purpose": None}

    def test_a_pair_without_attributes_shows_an_empty_object(
        self, world, linker, visit, medication
    ):
        _made(world, linker, _link(world, linker, visit, medication))

        assert _record(world, linker, *visit)["links"][0]["attributes"] == {}

    def test_a_record_with_no_links_shows_an_empty_list(self, world, linker, visit):
        assert _record(world, linker, *visit)["links"] == []

    def test_links_are_not_in_a_list(self, world, linker, visit, lab):
        _made(world, linker, _link(world, linker, visit, lab))

        listed = tool_data(
            world.client, linker[1], "list_records", {"category": "visits"}
        )

        assert all("links" not in item for item in listed["items"])

    def test_a_kind_that_is_never_linked_has_no_links_key(self, world, linker):
        vitals = world.records["vitals"]

        assert "links" not in _record(world, linker, "vitals", vitals)

    def test_a_link_to_a_kind_the_token_cannot_read_is_left_out(
        self, world, linker, visit, lab, medication
    ):
        _made(
            world,
            linker,
            _link(world, linker, visit, lab),
            _link(world, linker, visit, medication),
        )
        no_labs = {
            category: level
            for category, level in READ_EVERYTHING.items()
            if category != "lab_results"
        }
        world.set_matrix(no_labs)
        narrow = world.token_with(None, name="No labs")

        links = _record(world, narrow, *visit)["links"]

        assert [x["category"] for x in links] == ["medications"]

    def test_no_readable_partner_kind_leaves_the_key_out_entirely(
        self, world, linker, visit, lab
    ):
        _made(world, linker, _link(world, linker, visit, lab))
        world.set_matrix({"patient": "read", "visits": "read"})
        visits_only = world.token_with(None, name="Visits only")

        record = _record(world, visits_only, *visit)

        assert "links" not in record
        assert "links_truncated" not in record

    def test_a_record_of_another_patient_is_never_shown(
        self, world, linker, visit, db_session
    ):
        elsewhere = make_patient(db_session, world.user, "Elsewhere")
        stray = LabResult(patient_id=elsewhere.id, test_name="Stray")
        db_session.add(stray)
        db_session.flush()
        db_session.add(
            EncounterLabResult(encounter_id=visit[1].id, lab_result_id=stray.id)
        )
        db_session.commit()

        assert _record(world, linker, *visit)["links"] == []

    def test_a_long_list_is_cut_and_counted_by_the_links_that_can_be_seen(
        self, world, linker, visit, db_session
    ):
        patient = world.patient.id
        labs = [
            LabResult(patient_id=patient, test_name=f"Test {n:02d}")
            for n in range(MAX_LINKS_PER_CATEGORY + 3)
        ]
        elsewhere = make_patient(db_session, world.user, "Elsewhere")
        stray = LabResult(patient_id=elsewhere.id, test_name="Stray")
        db_session.add_all([*labs, stray])
        db_session.flush()
        db_session.add_all(
            EncounterLabResult(encounter_id=visit[1].id, lab_result_id=row.id)
            for row in [*labs, stray]
        )
        db_session.commit()

        record = _record(world, linker, *visit)

        assert len(record["links"]) == MAX_LINKS_PER_CATEGORY
        assert [x["name"] for x in record["links"]][:2] == ["Test 00", "Test 01"]
        assert record["links_truncated"] == [
            {"category": "lab_results", "total": MAX_LINKS_PER_CATEGORY + 3}
        ]

    def test_an_old_duplicate_shows_once_with_the_oldest_row(
        self, world, linker, lab, condition, db_session
    ):
        first = LabResultCondition(
            lab_result_id=lab[1].id,
            condition_id=condition[1].id,
            relevance_note="first",
        )
        db_session.add(first)
        db_session.flush()
        db_session.add(
            LabResultCondition(
                lab_result_id=lab[1].id,
                condition_id=condition[1].id,
                relevance_note="second",
            )
        )
        db_session.commit()

        links = _record(world, linker, *lab)["links"]

        assert [(x["category"], x["note"]) for x in links] == [("conditions", "first")]

    def test_a_write_response_shows_the_links_too(self, world, linker, visit, lab):
        _made(world, linker, _link(world, linker, visit, lab))
        record = _record(world, linker, *visit)

        updated = tool_data(
            world.client,
            linker[1],
            "update_visits",
            {
                "id": record["id"],
                "updated_at": record["updated_at"],
                "changes": {"notes": "Seen"},
            },
        )["record"]

        assert [x["category"] for x in updated["links"]] == ["lab_results"]


# ---------------------------------------------------------------------------
# Making links
# ---------------------------------------------------------------------------


class TestCreate:
    def test_a_link_is_saved_and_leaves_both_records_updated_at_alone(
        self, world, linker, visit, lab, db_session
    ):
        before = (visit[1].updated_at, lab[1].updated_at)

        made = _made(
            world,
            linker,
            _link(world, linker, visit, lab, note="  Ordered then  "),
        )

        (stored,) = _rows(db_session, EncounterLabResult)
        assert (stored.encounter_id, stored.lab_result_id) == (
            visit[1].id,
            lab[1].id,
        )
        assert stored.relevance_note == "Ordered then"
        assert made == [
            {
                "from": {
                    "category": "visits",
                    "id": _id(linker[0], *visit),
                    "name": world.records["visits"].reason,
                },
                "to": {
                    "category": "lab_results",
                    "id": _id(linker[0], *lab),
                    "name": "Lipid panel",
                },
                "note": "Ordered then",
                "attributes": {"purpose": None},
                "updated_at": made[0]["updated_at"],
            }
        ]
        db_session.expire_all()
        assert (visit[1].updated_at, lab[1].updated_at) == before

    def test_either_record_can_be_named_first(
        self, world, linker, visit, lab, db_session
    ):
        _made(world, linker, _link(world, linker, lab, visit))

        (stored,) = _rows(db_session, EncounterLabResult)
        assert (stored.encounter_id, stored.lab_result_id) == (
            visit[1].id,
            lab[1].id,
        )

    def test_purpose_is_matched_as_the_web_form_does(
        self, world, linker, visit, lab, db_session
    ):
        _made(
            world,
            linker,
            _link(
                world, linker, visit, lab, attributes={"purpose": " Results_Reviewed "}
            ),
        )

        (stored,) = _rows(db_session, EncounterLabResult)
        assert stored.purpose == "results_reviewed"

    def test_several_links_are_saved_together(
        self, world, linker, visit, lab, medication, db_session
    ):
        made = _made(
            world,
            linker,
            _link(world, linker, visit, lab),
            _link(world, linker, visit, medication),
            _link(world, linker, lab, medication),
        )

        assert len(made) == 3
        assert len(_rows(db_session, EncounterLabResult)) == 1
        assert len(_rows(db_session, LabResultMedication)) == 1

    def test_pairs_whose_kinds_have_write_tools_later_work_the_same(
        self, world, far_linker, visit, lab, condition, procedure, db_session
    ):
        _made(
            world,
            far_linker,
            _link(
                world, far_linker, lab, condition, attributes={"purpose": "baseline"}
            ),
            _link(world, far_linker, visit, procedure),
        )

        (stored,) = _rows(db_session, LabResultCondition)
        assert stored.purpose == "baseline"
        assert [
            x["category"] for x in _record(world, far_linker, *procedure)["links"]
        ] == ["visits"]

    @pytest.mark.parametrize(
        "extra, expected",
        [
            ({"note": "x" * 501}, "note must be at most 500 characters."),
            ({"note": 5}, "note must be text."),
            ({"note": "a\x00b"}, "note must not contain a null character."),
            (
                {"attributes": {"purpose": "whenever"}},
                "purpose must be one of: ordered_during, results_reviewed, "
                "follow_up_for, reference, other.",
            ),
            (
                {"attributes": {"colour": "red"}},
                "Unknown attribute. Attributes of this link: purpose.",
            ),
            ({"attributes": ["purpose"]}, "attributes must be an object."),
            ({"attributes": {"purpose": 3}}, "purpose must be text."),
            ({"colour": "red"}, "Unknown field. Fields: attributes, from, note, to."),
        ],
    )
    def test_bad_values_are_refused_by_position(
        self, world, linker, visit, lab, medication, db_session, extra, expected
    ):
        error = _error(
            _create(
                world,
                linker,
                _link(world, linker, visit, medication),
                _link(world, linker, visit, lab, **extra),
            )
        )

        assert error.startswith("links[2]: ") and expected in error
        assert _rows(db_session, EncounterLabResult) == []
        assert _rows(db_session, EncounterMedication) == []

    def test_a_pair_without_attributes_refuses_them(
        self, world, linker, visit, medication
    ):
        error = _error(
            _create(
                world,
                linker,
                _link(
                    world, linker, visit, medication, attributes={"purpose": "other"}
                ),
            )
        )

        assert error == "links[1]: Unknown attribute. Attributes of this link: none."

    def test_an_empty_note_or_attribute_is_kept_as_null(
        self, world, linker, visit, lab, db_session
    ):
        _made(
            world,
            linker,
            _link(world, linker, visit, lab, note="  ", attributes={"purpose": None}),
        )

        (stored,) = _rows(db_session, EncounterLabResult)
        assert (stored.relevance_note, stored.purpose) == (None, None)

    @pytest.mark.parametrize("order", [(0, 1), (1, 0)])
    def test_a_pair_already_linked_is_refused_whichever_way_round(
        self, world, linker, visit, lab, db_session, order
    ):
        _made(world, linker, _link(world, linker, visit, lab))
        pair = (visit, lab)

        error = _error(
            _create(world, linker, _link(world, linker, pair[order[0]], pair[order[1]]))
        )

        assert error == "links[1]: These records are already linked."
        assert len(_rows(db_session, EncounterLabResult)) == 1

    def test_the_same_pair_twice_in_one_call_is_refused(
        self, world, linker, visit, lab, db_session
    ):
        error = _error(
            _create(
                world,
                linker,
                _link(world, linker, visit, lab),
                _link(world, linker, lab, visit),
            )
        )

        assert error == "links[2]: This pair is also in links[1]."
        assert _rows(db_session, EncounterLabResult) == []

    def test_a_link_made_at_the_same_moment_reads_as_already_linked(
        self, world, linker, visit, lab, db_session, monkeypatch
    ):
        real = link_writes._pair_rows  # pylint: disable=protected-access
        calls = []

        def blind_at_first(db, link, lock=False):
            calls.append(1)
            # The check before the insert sees nothing: another call has not saved yet
            return [] if len(calls) == 1 else real(db, link, lock)

        _made(world, linker, _link(world, linker, visit, lab))
        monkeypatch.setattr(link_writes, "_pair_rows", blind_at_first)

        error = _error(_create(world, linker, _link(world, linker, visit, lab)))

        assert error == "links[1]: These records are already linked."
        assert len(_rows(db_session, EncounterLabResult)) == 1

    def test_a_pair_that_cannot_be_linked_names_what_can(
        self, world, linker, visit, db_session
    ):
        vitals = ("vitals", world.records["vitals"])

        error = _error(_create(world, linker, _link(world, linker, visit, vitals)))

        assert error == "links[1]: Vitals records cannot be linked."

    def test_two_kinds_with_no_link_between_them_name_the_partners(
        self, world, linker, medication, procedure
    ):
        error = _error(
            _create(world, linker, _link(world, linker, medication, procedure))
        )

        assert error == (
            "links[1]: Medication records cannot be linked to procedure records. "
            "A medication can be linked to: conditions, lab_results, injuries, "
            "symptoms, visits, treatments."
        )

    def test_a_kind_with_no_partners_offers_none(self, world, linker, monkeypatch):
        # No kind is in this state today; the message must still make sense if one is
        monkeypatch.setattr(link_writes, "partners", lambda kind: [])
        treatment = ("treatments", world.records["treatments"])
        study = ("imaging_studies", world.records["imaging_studies"])

        error = _error(_create(world, linker, _link(world, linker, treatment, study)))

        assert error == (
            "links[1]: Treatment records cannot be linked to imaging study records."
        )

    def test_write_access_to_both_kinds_is_needed(
        self, world, linker, visit, procedure
    ):
        # The token reads procedures but cannot write them
        error = _error(_create(world, linker, _link(world, linker, visit, procedure)))

        assert "Visit records cannot be linked" not in error
        assert error == (
            "links[1]: Changing this link needs write access to procedures, "
            "which this token does not have."
        )

    def test_records_of_different_patients_are_not_linked(
        self, world, db_session, visit
    ):
        elsewhere = make_patient(db_session, world.user, "Elsewhere")
        lab_elsewhere = LabResult(patient_id=elsewhere.id, test_name="Away")
        db_session.add(lab_elsewhere)
        db_session.commit()
        world.set_matrix({**READ_EVERYTHING, "visits": "write", "lab_results": "write"})
        both = world.token_with(None, patients=[world.patient, elsewhere], name="Both")

        error = _error(
            _create(
                world, both, _link(world, both, visit, ("lab_results", lab_elsewhere))
            )
        )

        assert error == (
            "links[1]: These records belong to different patients, so they cannot "
            "be linked."
        )
        assert _rows(db_session, EncounterLabResult) == []

    def test_one_call_is_for_one_patient(self, world, db_session, visit, lab):
        elsewhere = make_patient(db_session, world.user, "Elsewhere")
        visit_elsewhere = Encounter(
            patient_id=elsewhere.id, reason="Away", date=date(2025, 1, 1)
        )
        lab_elsewhere = LabResult(patient_id=elsewhere.id, test_name="Away")
        db_session.add_all([visit_elsewhere, lab_elsewhere])
        db_session.commit()
        world.set_matrix({**READ_EVERYTHING, "visits": "write", "lab_results": "write"})
        both = world.token_with(None, patients=[world.patient, elsewhere], name="Both")

        error = _error(
            _create(
                world,
                both,
                _link(world, both, visit, lab),
                _link(
                    world,
                    both,
                    ("visits", visit_elsewhere),
                    ("lab_results", lab_elsewhere),
                ),
            )
        )

        assert error == (
            "All the links of one call must be for the same patient. Make a "
            "separate call for each patient."
        )
        assert _rows(db_session, EncounterLabResult) == []

    @pytest.mark.parametrize(
        "links, expected",
        [
            ([], "links must be a list of 1 to 100 links."),
            ("x", "links must be a list of 1 to 100 links."),
            ([5], "links[1]: This link must be an object."),
            ([{"to": "x"}], "links[1]: from is required."),
            ([{"from": "x"}], "links[1]: to is required."),
            ([{"from": 5, "to": "x"}], "links[1]: from must be text."),
        ],
    )
    def test_a_bad_list_is_refused(self, world, linker, links, expected):
        assert (
            _error(call_tool(world.client, linker[1], "create_links", {"links": links}))
            == expected
        )

    def test_a_hundred_and_one_links_are_refused(self, world, linker, visit, lab):
        item = _link(world, linker, visit, lab)

        error = _error(_create(world, linker, *([item] * 101)))

        assert error == "links must be a list of 1 to 100 links."

    def test_the_patient_is_never_taken_from_the_call(self, world, linker, visit, lab):
        result = call_tool(
            world.client,
            linker[1],
            "create_links",
            {"links": [_link(world, linker, visit, lab)], "patient_id": "x"},
        )

        assert _error(result) == "Unknown argument. Allowed: links."


class TestRecordsThatCannotBeUsed:
    """Every id that is no use reads exactly like a record that does not exist."""

    def _forged_ids(self, world, linker, visit):
        other_token = world.token_with(None, name="Other")
        return {
            "forged": "lab_" + "A" * 43,
            "unknown prefix": "zzz_" + "A" * 43,
            "another token's": _id(
                other_token[0], "lab_results", world.records["lab_results"]
            ),
            "missing": encode_id(linker[0].id, "lab_results", 999_999),
        }

    def test_forged_foreign_and_missing_ids_read_alike(self, world, linker, visit):
        for what, bad in self._forged_ids(world, linker, visit).items():
            error = _error(
                _create(
                    world,
                    linker,
                    {"from": _id(linker[0], *visit), "to": bad},
                )
            )

            expected = (
                "links[1]: Record could not be found or does not exist."
                if what == "unknown prefix"
                else "links[1]: Lab result record could not be found or does not exist."
            )
            assert error == expected, what

    def test_a_kind_the_token_cannot_read_reads_like_a_missing_record(
        self, world, linker, visit, lab
    ):
        world.set_matrix({"patient": "read", "visits": "write", "medications": "write"})
        narrow = world.token_with(None, name="No labs")
        narrow_lab = encode_id(narrow[0].id, "lab_results", lab[1].id)

        unreadable = _error(
            _create(world, narrow, {"from": _id(narrow[0], *visit), "to": narrow_lab})
        )
        missing = _error(
            _create(
                world,
                narrow,
                {
                    "from": _id(narrow[0], *visit),
                    "to": encode_id(narrow[0].id, "lab_results", 999_999),
                },
            )
        )

        assert unreadable == missing
        assert unreadable == (
            "links[1]: Lab result record could not be found or does not exist."
        )

    def test_a_missing_record_in_a_batch_is_still_logged_as_a_denial(
        self, world, linker, visit, lab, db_session
    ):
        log = JsonLog()
        mcp_server.security_logger.addHandler(log)
        try:
            error = _error(
                _create(
                    world,
                    linker,
                    _link(world, linker, visit, lab),
                    {
                        "from": _id(linker[0], *visit),
                        "to": encode_id(linker[0].id, "lab_results", 999_999),
                    },
                )
            )
        finally:
            mcp_server.security_logger.removeHandler(log)

        assert error.startswith("links[2]: Lab result record could not be found")
        denials = [x for x in log.lines if x.get("event") == "mcp_access_denied"]
        assert [(x["mcp_tool"], x["mcp_record_kind"]) for x in denials] == [
            ("create_links", "lab_results")
        ]
        assert _rows(db_session, EncounterLabResult) == []
        assert _agent_entries(db_session) == []

    def test_a_record_of_a_patient_outside_the_token_is_not_found(
        self, world, linker, visit, db_session
    ):
        elsewhere = make_patient(db_session, world.user, "Elsewhere")
        lab_elsewhere = LabResult(patient_id=elsewhere.id, test_name="Away")
        db_session.add(lab_elsewhere)
        db_session.commit()

        error = _error(
            _create(
                world,
                linker,
                {
                    "from": _id(linker[0], *visit),
                    "to": encode_id(linker[0].id, "lab_results", lab_elsewhere.id),
                },
            )
        )

        assert (
            error == "links[1]: Lab result record could not be found or does not exist."
        )


# ---------------------------------------------------------------------------
# The activity entry
# ---------------------------------------------------------------------------


class TestActivityEntry:
    def test_one_entry_names_both_records_and_counts_the_links(
        self, world, linker, visit, lab, medication, db_session
    ):
        _made(
            world,
            linker,
            _link(world, linker, visit, lab, note="private words"),
            _link(world, linker, visit, medication),
        )

        (entry,) = _agent_entries(db_session)

        assert entry.action == ActionType.UPDATED
        assert entry.entity_type == EntityType.ENCOUNTER
        assert entry.entity_id == visit[1].id
        assert entry.patient_id == world.patient.id
        assert entry.mcp_token_id == linker[0].id
        assert entry.description.startswith("Linked Visit: ")
        assert "with Lab Result: Lipid panel and 1 more" in entry.description
        assert entry.event_metadata["tool"] == "create_links"
        assert str(entry.event_metadata["links"]) == "2"
        assert entry.event_metadata["between"].startswith(
            f"visits: {world.records['visits'].reason} / lab_results: Lipid panel; "
        )
        # A new link's note is already in the record
        assert "private words" not in str(entry.event_metadata)

    def test_a_failed_call_writes_no_entry_and_no_link(
        self, world, linker, visit, lab, db_session
    ):
        _error(
            _create(
                world,
                linker,
                _link(world, linker, visit, lab),
                _link(world, linker, visit, lab, note="x" * 501),
            )
        )

        assert _agent_entries(db_session) == []
        assert _rows(db_session, EncounterLabResult) == []


# ---------------------------------------------------------------------------
# Changing links
# ---------------------------------------------------------------------------


def _update(world, writer, link, changes, updated_at="read", first=None, second=None):
    return call_tool(
        world.client,
        writer[1],
        "update_links",
        {
            "links": [
                {
                    "from": link["from"]["id"],
                    "to": link["to"]["id"],
                    "updated_at": (
                        link["updated_at"] if updated_at == "read" else updated_at
                    ),
                    "changes": changes,
                }
            ]
        },
    )


def _updated(world, writer, link, changes):
    result = _update(world, writer, link, changes)
    assert result.get("isError") is not True, result
    return result["structuredContent"]["links"][0]


@pytest.fixture
def linked(world, linker, visit, lab):
    """A visit linked to a lab result, with a note and a purpose."""
    return _made(
        world,
        linker,
        _link(
            world,
            linker,
            visit,
            lab,
            note="First",
            attributes={"purpose": "ordered_during"},
        ),
    )[0]


class TestUpdate:
    def test_only_what_is_sent_changes(self, world, linker, linked, db_session):
        again = _updated(world, linker, linked, {"note": "Second"})

        (stored,) = _rows(db_session, EncounterLabResult)
        assert (stored.relevance_note, stored.purpose) == ("Second", "ordered_during")
        assert again["note"] == "Second"
        assert again["attributes"] == {"purpose": "ordered_during"}
        assert again["updated_at"] > linked["updated_at"]

    def test_attributes_are_merged_by_key_and_null_clears_one(
        self, world, linker, linked, db_session
    ):
        changed = _updated(
            world, linker, linked, {"attributes": {"purpose": "reference"}}
        )
        (stored,) = _rows(db_session, EncounterLabResult)
        assert (stored.relevance_note, stored.purpose) == ("First", "reference")

        cleared = _updated(world, linker, changed, {"attributes": {"purpose": None}})

        (stored,) = _rows(db_session, EncounterLabResult)
        assert (stored.relevance_note, stored.purpose) == ("First", None)
        assert cleared["attributes"] == {"purpose": None}

    def test_null_clears_the_note(self, world, linker, linked, db_session):
        _updated(world, linker, linked, {"note": None})

        (stored,) = _rows(db_session, EncounterLabResult)
        assert (stored.relevance_note, stored.purpose) == (None, "ordered_during")

    def test_the_updated_at_a_write_returns_is_the_one_get_record_shows(
        self, world, linker, visit, lab
    ):
        # PostgreSQL stores a zone-aware time in a column without one as the wall
        # time of its session zone (America/New_York in development), not as UTC.
        # SQLite keeps the wall time too, so a row given a time in another zone is
        # stored like that.
        eastern = timezone(timedelta(hours=-5))

        def given_eastern(_mapper, _connection, target):
            target.updated_at = datetime.now(eastern)

        for event_name in ("before_insert", "before_update"):
            event.listen(EncounterLabResult, event_name, given_eastern)
        try:
            made = _made(world, linker, _link(world, linker, visit, lab))[0]
            shown = _record(world, linker, *visit)["links"][0]["updated_at"]
            assert made["updated_at"] == shown

            changed = _updated(world, linker, made, {"note": "Second"})
            shown = _record(world, linker, *visit)["links"][0]["updated_at"]
            assert changed["updated_at"] == shown

            # And what the write returned is accepted by the next one
            _updated(world, linker, changed, {"note": "Third"})
        finally:
            for event_name in ("before_insert", "before_update"):
                event.remove(EncounterLabResult, event_name, given_eastern)

    def test_the_new_updated_at_works_for_the_next_change(self, world, linker, linked):
        first = _updated(world, linker, linked, {"note": "One"})

        second = _updated(world, linker, first, {"note": "Two"})

        assert second["note"] == "Two"

    def test_the_records_own_updated_at_is_left_alone(
        self, world, linker, linked, visit, lab, db_session
    ):
        before = (visit[1].updated_at, lab[1].updated_at)

        _updated(world, linker, linked, {"note": "Second"})

        db_session.expire_all()
        assert (visit[1].updated_at, lab[1].updated_at) == before

    def test_a_link_changed_since_it_was_read_is_refused(
        self, world, linker, linked, db_session
    ):
        _updated(world, linker, linked, {"note": "Someone else"})

        error = _error(_update(world, linker, linked, {"note": "Mine"}))

        assert error == (
            "links[1]: The link changed since you read it, so nothing was written. Read the "
            "record again with get_record, then send the link's new updated_at."
        )
        (stored,) = _rows(db_session, EncounterLabResult)
        assert stored.relevance_note == "Someone else"

    def test_an_updated_at_with_digits_cut_off_is_refused_and_said_so(
        self, world, linker, linked
    ):
        shortened = linked["updated_at"][:-4] + "Z"

        error = _error(
            _update(world, linker, linked, {"note": "Mine"}, updated_at=shortened)
        )

        assert error.startswith("links[1]: updated_at has lost digits from its seconds")

    @pytest.mark.parametrize("bad", [None, "yesterday", "2026-01-01T00:00:00", 5])
    def test_an_updated_at_that_is_not_one_is_refused(self, world, linker, linked, bad):
        error = _error(_update(world, linker, linked, {"note": "Mine"}, updated_at=bad))

        assert error.startswith("links[1]: ") and "updated_at" in error

    @pytest.mark.parametrize(
        "changes, expected",
        [
            ({}, "changes must name at least one field."),
            ({"attributes": {}}, "attributes must name at least one attribute."),
            ({"from": "x"}, "Unknown field in changes. Fields: attributes, note."),
            ({"note": "x" * 501}, "note must be at most 500 characters."),
            ({"attributes": {"purpose": "whenever"}}, "purpose must be one of: "),
        ],
    )
    def test_bad_changes_are_refused(self, world, linker, linked, changes, expected):
        error = _error(_update(world, linker, linked, changes))

        assert error.startswith("links[1]: ") and expected in error

    def test_a_pair_that_is_not_linked_is_refused(
        self, world, linker, linked, visit, medication
    ):
        unlinked = {
            **linked,
            "to": {"id": _id(linker[0], *medication)},
        }

        error = _error(_update(world, linker, unlinked, {"note": "Mine"}))

        assert error == "links[1]: These records are not linked."

    def test_a_link_cannot_be_moved(self, world, linker, linked):
        error = _error(_update(world, linker, linked, {"to": "x"}))

        assert "Unknown field in changes" in error

    def test_the_oldest_row_of_an_old_duplicate_is_the_one_changed(
        self, world, far_linker, lab, condition, db_session
    ):
        for note in ("first", "second"):
            db_session.add(
                LabResultCondition(
                    lab_result_id=lab[1].id,
                    condition_id=condition[1].id,
                    relevance_note=note,
                )
            )
            db_session.flush()
        db_session.commit()
        shown = _record(world, far_linker, *lab)["links"][0]
        link = {
            "from": {"id": _id(far_linker[0], *lab)},
            "to": {"id": shown["id"]},
            "updated_at": shown["updated_at"],
        }

        _updated(world, far_linker, link, {"note": "changed"})

        notes = [row.relevance_note for row in _rows(db_session, LabResultCondition)]
        assert notes == ["changed", "second"]

    def test_the_entry_describes_the_change(self, world, linker, linked, db_session):
        _updated(world, linker, linked, {"note": "Second"})

        entry = _agent_entries(db_session)[-1]
        assert entry.description.startswith("Updated link of Visit: ")
        assert entry.event_metadata["tool"] == "update_links"
        assert "Second" not in str(entry.event_metadata)


# ---------------------------------------------------------------------------
# Removing links
# ---------------------------------------------------------------------------


def _remove(world, writer, link, updated_at="read"):
    return call_tool(
        world.client,
        writer[1],
        "remove_links",
        {
            "links": [
                {
                    "from": link["from"]["id"],
                    "to": link["to"]["id"],
                    "updated_at": (
                        link["updated_at"] if updated_at == "read" else updated_at
                    ),
                }
            ]
        },
    )


class TestRemove:
    def test_the_link_goes_and_the_records_stay(
        self, world, linker, linked, visit, lab, db_session
    ):
        result = _remove(world, linker, linked)

        assert result.get("isError") is not True, result
        assert result["structuredContent"]["removed"] == [
            {"from": linked["from"], "to": linked["to"]}
        ]
        assert _rows(db_session, EncounterLabResult) == []
        assert db_session.get(Encounter, visit[1].id) is not None
        assert db_session.get(LabResult, lab[1].id) is not None
        assert _record(world, linker, *visit)["links"] == []

    def test_a_link_can_be_made_again_after_it_is_removed(
        self, world, linker, linked, visit, lab
    ):
        _remove(world, linker, linked)

        assert len(_made(world, linker, _link(world, linker, visit, lab))) == 1

    def test_the_records_own_updated_at_is_left_alone(
        self, world, linker, linked, visit, lab, db_session
    ):
        before = (visit[1].updated_at, lab[1].updated_at)

        _remove(world, linker, linked)

        db_session.expire_all()
        assert (visit[1].updated_at, lab[1].updated_at) == before

    def test_the_activity_entry_names_the_records_but_not_what_the_link_carried(
        self, world, linker, linked, db_session
    ):
        _remove(world, linker, linked)

        entry = _agent_entries(db_session)[-1]
        assert entry.action == ActionType.UPDATED
        assert entry.description.startswith("Unlinked Visit: ")
        assert entry.event_metadata["tool"] == "remove_links"
        assert "lab_results: Lipid panel" in entry.event_metadata["between"]
        # The note and attributes can hold personal details: nowhere in the entry
        assert not [key for key in entry.event_metadata if key.startswith("removed_")]
        everything = f"{entry.description} {entry.event_metadata}"
        assert "First" not in everything
        assert "ordered_during" not in everything

    def test_a_link_changed_since_it_was_read_stays(
        self, world, linker, linked, db_session
    ):
        _updated(world, linker, linked, {"note": "Someone else"})

        error = _error(_remove(world, linker, linked))

        assert error.startswith("links[1]: The link changed since you read it")
        assert len(_rows(db_session, EncounterLabResult)) == 1

    def test_a_pair_that_is_not_linked_is_refused(
        self, world, linker, linked, medication
    ):
        unlinked = {**linked, "to": {"id": _id(linker[0], *medication)}}

        assert _error(_remove(world, linker, unlinked)) == (
            "links[1]: These records are not linked."
        )

    def test_all_the_rows_of_an_old_duplicate_go(
        self, world, far_linker, lab, condition, db_session
    ):
        for note in ("first", "second"):
            db_session.add(
                LabResultCondition(
                    lab_result_id=lab[1].id,
                    condition_id=condition[1].id,
                    relevance_note=note,
                )
            )
            db_session.flush()
        db_session.commit()
        shown = _record(world, far_linker, *lab)["links"][0]
        link = {
            "from": {"id": _id(far_linker[0], *lab)},
            "to": {"id": shown["id"]},
            "updated_at": shown["updated_at"],
        }

        result = _remove(world, far_linker, link)

        assert result.get("isError") is not True, result
        assert _rows(db_session, LabResultCondition) == []
        entry = _agent_entries(db_session)[-1]
        everything = f"{entry.description} {entry.event_metadata}"
        assert "first" not in everything
        assert "second" not in everything

    def test_a_removal_needs_write_access_to_both_kinds(
        self, world, linker, linked, visit, lab, db_session
    ):
        # Visits and medications can be written, so the tools are there, but not labs
        world.set_matrix({**READ_EVERYTHING, "visits": "write", "medications": "write"})
        narrow = world.token_with(None, name="No lab write")
        link = {
            **linked,
            "from": {"id": _id(narrow[0], *visit)},
            "to": {"id": _id(narrow[0], *lab)},
        }

        error = _error(_remove(world, narrow, link))

        assert error == (
            "links[1]: Changing this link needs write access to lab_results, "
            "which this token does not have."
        )
        assert len(_rows(db_session, EncounterLabResult)) == 1


class TestLocks:
    """A web delete of a record holds its link rows and then wants the record, so a
    change or removal that locked the record first would deadlock with it."""

    @pytest.mark.parametrize("call", ["update", "remove"])
    def test_a_change_to_a_link_leaves_the_records_unlocked(
        self, world, linker, linked, call
    ):
        with recorded_locks() as locked:
            result = (
                _update(world, linker, linked, {"note": "Second"})
                if call == "update"
                else _remove(world, linker, linked)
            )

        assert result.get("isError") is not True, result
        assert locked == ["patients", "encounter_lab_results"]


class TestVisitWithCondition:
    """A visit's conditions are its links: the visit has no condition field."""

    def test_both_ends_show_the_link(self, world, far_linker, visit, condition):
        made = _made(
            world,
            far_linker,
            _link(world, far_linker, visit, condition, note="Main problem"),
        )

        from_visit = _record(world, far_linker, *visit)["links"]
        from_condition = _record(world, far_linker, *condition)["links"]

        assert [(x["category"], x["id"], x["note"]) for x in from_visit] == [
            ("conditions", _id(far_linker[0], *condition), "Main problem")
        ]
        assert from_visit[0]["updated_at"] == made[0]["updated_at"]
        assert [(x["category"], x["id"], x["note"]) for x in from_condition] == [
            ("visits", _id(far_linker[0], *visit), "Main problem")
        ]

    def test_the_note_can_be_changed_and_the_link_removed(
        self, world, far_linker, visit, condition, db_session
    ):
        link = _made(
            world, far_linker, _link(world, far_linker, visit, condition, note="First")
        )[0]

        changed = _updated(world, far_linker, link, {"note": "Second"})
        assert [r.relevance_note for r in _rows(db_session, EncounterCondition)] == [
            "Second"
        ]
        result = _remove(
            world, far_linker, {**link, "updated_at": changed["updated_at"]}
        )

        assert result.get("isError") is not True, result
        assert _rows(db_session, EncounterCondition) == []

    def test_it_needs_write_access_to_both_kinds(
        self, world, linker, visit, condition, db_session
    ):
        error = _error(_create(world, linker, _link(world, linker, visit, condition)))

        assert "needs write access to conditions" in error
        assert _rows(db_session, EncounterCondition) == []

    def test_a_condition_of_another_patient_is_refused(self, world, db_session):
        second = make_patient(db_session, world.user, "Second")
        theirs = Condition(patient_id=second.id, diagnosis="Asthma", status="active")
        db_session.add(theirs)
        db_session.commit()
        world.set_matrix({**READ_EVERYTHING, "visits": "write", "conditions": "write"})
        writer = world.token_with(None, patients=[world.patient, second])
        visit = ("visits", world.records["visits"])

        error = _error(
            _create(world, writer, _link(world, writer, visit, ("conditions", theirs)))
        )

        assert "belong to different patients" in error
        assert _rows(db_session, EncounterCondition) == []
