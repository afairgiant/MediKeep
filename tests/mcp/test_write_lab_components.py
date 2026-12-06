"""Lab test component tools: a list created in one call, an update, and the status."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

import pytest

from app.crud.base import CRUDBase
from app.mcp.ids import decode_id, encode_id
from app.models.activity_log import ActionType, EntityType
from app.models.labs import LabResult, LabTestComponent
from tests.mcp.conftest import call_tool, make_patient, tool_data, tool_error
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_write_tools import _agent_entries, _opaque, _rpc, _tools

NOT_FOUND = "Lab result record could not be found or does not exist."
COMPONENT_NOT_FOUND = "Test component record could not be found or does not exist."
GLUCOSE = {
    "test_name": "Glucose",
    "value": 126,
    "unit": "mg/dL",
    "ref_range_min": 70,
    "ref_range_max": 99,
}


@pytest.fixture
def lab_writer(world):
    """(token, secret) that may write lab results and read everything else."""
    world.set_matrix({**READ_EVERYTHING, "lab_results": "write"})
    return world.token_with(None, name="Labs")


@pytest.fixture
def panel(world, db_session):
    """A panel the web would have made, with no components yet."""
    row = LabResult(
        patient_id=world.patient.id, test_name="Metabolic panel", is_panel=True
    )
    db_session.add(row)
    db_session.commit()
    return row


def _add(world, writer, parent, records):
    return call_tool(
        world.client,
        writer[1],
        "create_lab_components",
        {"lab_result": _opaque(writer[0], "lab_results", parent), "records": records},
    )


def _added(world, writer, parent, records):
    result = _add(world, writer, parent, records)
    assert result.get("isError") is not True, result
    return result["structuredContent"]["records"]


def _stored(db, parent):
    db.expire_all()
    return (
        db.query(LabTestComponent)
        .filter(LabTestComponent.lab_result_id == parent.id)
        .order_by(LabTestComponent.display_order, LabTestComponent.id)
        .all()
    )


def _change(world, writer, record, changes, updated_at="read"):
    return call_tool(
        world.client,
        writer[1],
        "update_lab_components",
        {
            "id": record["id"],
            "updated_at": record["updated_at"] if updated_at == "read" else updated_at,
            "changes": changes,
        },
    )


def _error(result):
    assert result["isError"] is True, result
    return result["content"][0]["text"]


class TestWhoSeesTheTools:
    def test_they_follow_the_lab_results_scope(self, world, lab_writer):
        assert "create_lab_components" not in _tools(world.client, world.secret)

        listed = _tools(world.client, lab_writer[1])

        assert {"create_lab_components", "update_lab_components"} <= set(listed)

    def test_a_token_without_the_scope_gets_the_unknown_tool_answer(self, world):
        for tool in ("create_lab_components", "update_lab_components"):
            answer = _rpc(
                world.client,
                world.secret,
                "tools/call",
                {"name": tool, "arguments": {"records": []}},
            )

            assert answer["error"]["message"] == f"Unknown tool: {tool}"

    def test_a_list_is_limited_and_the_servers_own_fields_are_not_offered(
        self, world, lab_writer
    ):
        listed = _tools(world.client, lab_writer[1])

        create = listed["create_lab_components"]["inputSchema"]
        update = listed["update_lab_components"]["inputSchema"]["properties"]["changes"]
        assert create["required"] == ["lab_result", "records"]
        assert (
            create["properties"]["records"]["minItems"],
            create["properties"]["records"]["maxItems"],
        ) == (1, 100)
        record = create["properties"]["records"]["items"]
        assert record["required"] == ["test_name"]
        assert record["properties"]["status"]["enum"] == [
            "normal",
            "abnormal",
            "critical",
            "high",
            "low",
            "borderline",
            None,
        ]
        assert None in update["properties"]["status"]["enum"]
        assert "display_order" not in record["properties"]
        assert "lab_result_id" not in record["properties"]

    def test_components_are_not_a_category_of_their_own(self, world, lab_writer):
        for tool in ("list_records", "get_record"):
            arguments = {"category": "lab_components"}
            if tool == "get_record":
                arguments["id"] = "cmp_x"

            result = call_tool(world.client, lab_writer[1], tool, arguments)

            assert result["isError"] is True


class TestWhatReadsShow:
    def test_a_component_has_an_id_and_updated_at(self, world, lab_writer):
        record = tool_data(
            world.client,
            lab_writer[1],
            "get_record",
            {
                "category": "lab_results",
                "id": _opaque(
                    lab_writer[0], "lab_results", world.records["lab_results"]
                ),
            },
        )["record"]

        component = record["components"][0]

        assert component["id"].startswith("cmp_")
        assert component["updated_at"].endswith("Z")
        assert component["test_name"] == "LDL cholesterol"

    def test_a_component_id_is_per_token(self, world, lab_writer):
        other = world.token_with(None, name="Other")
        mine = _opaque(lab_writer[0], "lab_results", world.records["lab_results"])
        theirs = _opaque(other[0], "lab_results", world.records["lab_results"])

        ids = [
            tool_data(
                world.client,
                secret,
                "get_record",
                {"category": "lab_results", "id": opaque},
            )["record"]["components"][0]["id"]
            for secret, opaque in ((lab_writer[1], mine), (other[1], theirs))
        ]

        assert ids[0] != ids[1]


class TestCreate:
    def test_a_list_is_saved_with_a_status_worked_out_for_each(
        self, world, lab_writer, panel, db_session
    ):
        records = _added(
            world,
            lab_writer,
            panel,
            [
                GLUCOSE,
                {"test_name": "Sodium", "value": 140, "ref_range_text": "135-145"},
                {"test_name": "Calcium", "value": 7, "ref_range_min": 8.5},
                {
                    "test_name": "HIV",
                    "result_type": "qualitative",
                    "qualitative_value": "Positive",
                },
                {"test_name": "Note", "result_type": "textual", "textual_value": "ok"},
                {"test_name": "Unranged", "value": 3},
            ],
        )

        stored = _stored(db_session, panel)
        assert [c.test_name for c in stored] == [
            "Glucose",
            "Sodium",
            "Calcium",
            "HIV",
            "Note",
            "Unranged",
        ]
        assert [c.status for c in stored] == [
            "high",
            "normal",
            "low",
            "abnormal",
            None,
            None,
        ]
        assert [c.display_order for c in stored] == [1, 2, 3, 4, 5, 6]
        assert [r["status"] for r in records] == [c.status for c in stored]
        assert all(r["id"].startswith("cmp_") for r in records)
        assert records[0]["lab_result"] == _opaque(lab_writer[0], "lab_results", panel)
        assert stored[3].qualitative_value == "positive"

    def test_a_status_in_the_record_stands_over_the_calculation(
        self, world, lab_writer, panel, db_session
    ):
        records = _added(
            world,
            lab_writer,
            panel,
            [
                {**GLUCOSE, "status": "critical"},
                {"test_name": "Note", "result_type": "textual", "status": "abnormal"},
            ],
        )

        assert [r["status"] for r in records] == ["critical", "abnormal"]
        assert [c.status for c in _stored(db_session, panel)] == [
            "critical",
            "abnormal",
        ]

    def test_new_rows_go_after_the_existing_ones(
        self, world, lab_writer, panel, db_session
    ):
        db_session.add_all(
            [
                LabTestComponent(
                    lab_result_id=panel.id, test_name="A", display_order=1
                ),
                LabTestComponent(
                    lab_result_id=panel.id, test_name="B", display_order=7
                ),
            ]
        )
        db_session.commit()

        _added(world, lab_writer, panel, [{"test_name": "C"}, {"test_name": "D"}])

        assert [(c.test_name, c.display_order) for c in _stored(db_session, panel)] == [
            ("A", 1),
            ("B", 7),
            ("C", 8),
            ("D", 9),
        ]

    def test_rows_without_an_order_count_toward_the_next_number(
        self, world, lab_writer, panel, db_session
    ):
        db_session.add_all(
            [LabTestComponent(lab_result_id=panel.id, test_name=n) for n in "AB"]
        )
        db_session.commit()

        _added(world, lab_writer, panel, [{"test_name": "C"}])

        added = [c for c in _stored(db_session, panel) if c.test_name == "C"]
        assert [c.display_order for c in added] == [3]

    def test_one_entry_names_the_call_and_the_patients_lab_result(
        self, world, lab_writer, panel, db_session
    ):
        _added(world, lab_writer, panel, [GLUCOSE, {"test_name": "Sodium"}])

        entries = [
            e for e in _agent_entries(db_session) if e.action == ActionType.UPDATED
        ]
        assert len(entries) == 1
        entry = entries[0]
        assert entry.entity_type == EntityType.LAB_RESULT
        assert entry.entity_id == panel.id
        assert entry.patient_id == world.patient.id
        assert (
            entry.description
            == "Added 2 test components to Lab Result: Metabolic panel"
        )
        assert entry.event_metadata["tool"] == "create_lab_components"
        assert str(entry.event_metadata["records_added"]) == "2"
        assert "126" not in str(entry.event_metadata)

    def test_a_bad_record_names_its_place_and_nothing_is_written(
        self, world, lab_writer, panel, db_session
    ):
        error = _error(
            _add(
                world,
                lab_writer,
                panel,
                [
                    GLUCOSE,
                    {
                        "test_name": "Sodium",
                        "value": 1,
                        "ref_range_min": 9,
                        "ref_range_max": 2,
                    },
                    {"test_name": "Calcium"},
                ],
            )
        )

        assert error.startswith("records[2]: ")
        assert _stored(db_session, panel) == []
        assert _agent_entries(db_session) == []

    @pytest.mark.parametrize(
        "record, expected",
        [
            (
                {"test_name": "A", "status": "severe"},
                "records[1]: status must be one of: ",
            ),
            (
                {"test_name": "A", "display_order": 1},
                "records[1]: Unknown field in this record: display_order.",
            ),
            (
                {"test_name": "A", "lab_result_id": 1},
                "records[1]: Unknown field in this record: lab_result_id.",
            ),
            (
                {"test_name": "A", "id": "cmp_x"},
                "records[1]: id cannot be set in this record",
            ),
            (
                {"test_name": "A", "patient_id": "pat_x"},
                "records[1]: patient_id cannot be set in this record",
            ),
            ({}, "records[1]: test_name: Field required"),
            ({"test_name": "  "}, "records[1]: test_name: "),
            ({"test_name": "A", "value": "5"}, "records[1]: value must be a number."),
            (
                {"test_name": "A", "category": "magic"},
                "records[1]: category must be one of: ",
            ),
            (
                {"test_name": "A", "result_type": "weird"},
                "records[1]: result_type must be one of: ",
            ),
            (
                {"test_name": "A", "qualitative_value": "maybe"},
                "records[1]: qualitative_value must be one of: ",
            ),
            (
                {"test_name": "A" * 201},
                "records[1]: test_name must be at most 200 characters.",
            ),
            (
                {"test_name": "A", "result_type": "qualitative", "value": 1},
                "records[1]: ",
            ),
            (
                {"test_name": "A", "result_type": "textual", "ref_range_min": 1},
                "records[1]: ",
            ),
            (
                {"test_name": "A", "ref_range_min": 5, "ref_range_max": 5},
                "records[1]: ",
            ),
        ],
    )
    def test_what_a_record_may_not_hold_is_refused(
        self, world, lab_writer, panel, db_session, record, expected
    ):
        error = _error(_add(world, lab_writer, panel, [record]))

        assert error.startswith(expected), error
        assert _stored(db_session, panel) == []

    def test_a_textual_result_may_be_5000_characters_and_no_more(
        self, world, lab_writer, panel, db_session
    ):
        def textual(length):
            return {
                "test_name": "Report",
                "result_type": "textual",
                "textual_value": "x" * length,
            }

        refused = _add(world, lab_writer, panel, [textual(5001)])
        accepted = _add(world, lab_writer, panel, [textual(5000)])

        assert refused["isError"] is True
        assert accepted.get("isError") is not True, accepted
        assert len(_stored(db_session, panel)) == 1

    @pytest.mark.parametrize(
        "records",
        [[], None, "x", {"test_name": "A"}, [{"test_name": "A"}] * 101, ["x"], [None]],
    )
    def test_the_list_must_be_one_to_a_hundred_records(
        self, world, lab_writer, panel, db_session, records
    ):
        result = _add(world, lab_writer, panel, records)

        assert result["isError"] is True
        assert _stored(db_session, panel) == []

    def test_a_hundred_records_are_accepted(self, world, lab_writer, panel, db_session):
        _added(
            world,
            lab_writer,
            panel,
            [{"test_name": f"T{n}", "value": n} for n in range(100)],
        )

        assert len(_stored(db_session, panel)) == 100

    def test_a_database_error_part_way_saves_nothing(
        self, world, lab_writer, panel, db_session, monkeypatch
    ):
        real_create = CRUDBase.create
        calls = []

        def failing(self, db, *, obj_in, **kwargs):
            calls.append(obj_in)
            if len(calls) == 3:
                raise RuntimeError("boom")
            return real_create(self, db, obj_in=obj_in, **kwargs)

        monkeypatch.setattr(CRUDBase, "create", failing)

        error = _error(
            _add(world, lab_writer, panel, [{"test_name": n} for n in "ABCD"])
        )

        assert error.startswith("Something went wrong")
        assert len(calls) == 3
        assert _stored(db_session, panel) == []
        assert _agent_entries(db_session) == []

    def test_when_the_entry_cannot_be_written_nothing_is_saved(
        self, world, lab_writer, panel, db_session, monkeypatch
    ):
        from app.mcp import audit

        monkeypatch.setattr(audit, "log_crud_activity", lambda *a, **k: False)

        error = _error(_add(world, lab_writer, panel, [GLUCOSE]))

        assert error.startswith("Something went wrong")
        assert _stored(db_session, panel) == []

    def test_a_result_holding_a_single_value_is_refused(
        self, world, lab_writer, db_session
    ):
        single = LabResult(
            patient_id=world.patient.id, test_name="Ferritin", value=40.0, unit="ng/mL"
        )
        db_session.add(single)
        db_session.commit()

        error = _error(_add(world, lab_writer, single, [GLUCOSE]))

        assert "holds a single result of its own" in error
        assert _stored(db_session, single) == []

    def test_a_result_with_components_already_takes_more(
        self, world, lab_writer, db_session
    ):
        _added(world, lab_writer, world.records["lab_results"], [{"test_name": "HDL"}])

        names = [c.test_name for c in _stored(db_session, world.records["lab_results"])]
        assert names == ["LDL cholesterol", "HDL"]

    def test_an_empty_result_becomes_a_panel_by_having_components(
        self, world, lab_writer, db_session
    ):
        empty = LabResult(patient_id=world.patient.id, test_name="Draft")
        db_session.add(empty)
        db_session.commit()

        _added(world, lab_writer, empty, [{"test_name": "HDL"}])

        assert len(_stored(db_session, empty)) == 1

    @pytest.mark.parametrize("forged", ["lab_x", "", "cmp_x", "pat_x"])
    def test_a_forged_lab_result_id_reads_like_a_missing_one(
        self, world, lab_writer, panel, db_session, forged
    ):
        result = call_tool(
            world.client,
            lab_writer[1],
            "create_lab_components",
            {"lab_result": forged, "records": [GLUCOSE]},
        )

        assert _error(result) == NOT_FOUND
        assert (
            db_session.query(LabTestComponent).filter_by(test_name="Glucose").count()
            == 0
        )

    def test_a_lab_result_outside_the_tokens_patients_reads_like_a_missing_one(
        self, world, lab_writer, db_session
    ):
        outside = make_patient(db_session, world.user, "Outside")
        theirs = LabResult(patient_id=outside.id, test_name="Theirs", is_panel=True)
        db_session.add(theirs)
        db_session.commit()

        answers = [
            _error(_add(world, lab_writer, theirs, [GLUCOSE])),
            _error(
                call_tool(
                    world.client,
                    lab_writer[1],
                    "create_lab_components",
                    {"lab_result": "lab_nope", "records": [GLUCOSE]},
                )
            ),
        ]

        assert answers == [NOT_FOUND, NOT_FOUND]
        assert _stored(db_session, theirs) == []

    def test_an_id_from_another_token_reads_like_a_missing_one(
        self, world, lab_writer, panel, db_session
    ):
        other = world.token_with(None, name="Second writer")

        error = _error(
            call_tool(
                world.client,
                other[1],
                "create_lab_components",
                {
                    "lab_result": _opaque(lab_writer[0], "lab_results", panel),
                    "records": [GLUCOSE],
                },
            )
        )

        assert error == NOT_FOUND
        assert _stored(db_session, panel) == []

    def test_the_other_arguments_are_checked(self, world, lab_writer, panel):
        parent = _opaque(lab_writer[0], "lab_results", panel)

        for arguments in (
            {"records": [GLUCOSE]},
            {"lab_result": parent},
            {"lab_result": parent, "records": [GLUCOSE], "patient_id": "pat_x"},
            {"lab_result": 5, "records": [GLUCOSE]},
        ):
            assert (
                call_tool(
                    world.client, lab_writer[1], "create_lab_components", arguments
                )["isError"]
                is True
            )


class TestUpdate:
    @pytest.fixture
    def glucose(self, world, lab_writer, panel):
        return _added(world, lab_writer, panel, [GLUCOSE])[0]

    def test_a_change_saves_and_returns_the_row(
        self, world, lab_writer, panel, glucose, db_session
    ):
        result = _change(world, lab_writer, glucose, {"notes": "Fasting"})

        assert result.get("isError") is not True, result
        record = result["structuredContent"]["record"]
        assert record["notes"] == "Fasting"
        assert record["id"] == glucose["id"]
        assert record["lab_result"] == glucose["lab_result"]
        assert record["updated_at"] != glucose["updated_at"]
        stored = _stored(db_session, panel)[0]
        assert (stored.notes, stored.status, stored.value) == ("Fasting", "high", 126)

    def test_the_audit_entry_names_the_lab_result_and_the_patient(
        self, world, lab_writer, panel, glucose, db_session
    ):
        _change(world, lab_writer, glucose, {"notes": "Fasting"})

        entry = _agent_entries(db_session)[-1]
        assert entry.entity_type == EntityType.LAB_TEST_COMPONENT
        assert entry.action == ActionType.UPDATED
        assert entry.patient_id == world.patient.id
        assert (
            entry.description
            == "Updated a test component of Lab Result: Metabolic panel"
        )
        assert entry.event_metadata["tool"] == "update_lab_components"
        assert "Fasting" not in str(entry.event_metadata)

    @pytest.mark.parametrize(
        "changes, status",
        [
            ({"value": 85}, "normal"),
            ({"value": 60}, "low"),
            ({"value": 99}, "normal"),
            ({"ref_range_max": 130}, "normal"),
            ({"ref_range_min": 130, "ref_range_max": 140}, "low"),
            ({"ref_range_min": None, "ref_range_max": None}, "high"),
        ],
    )
    def test_the_status_is_worked_out_again_when_its_inputs_change(
        self, world, lab_writer, panel, glucose, db_session, changes, status
    ):
        result = _change(world, lab_writer, glucose, changes)

        assert result.get("isError") is not True, result
        assert _stored(db_session, panel)[0].status == status

    def test_the_range_text_decides_when_the_ends_are_empty(
        self, world, lab_writer, panel, glucose, db_session
    ):
        result = _change(
            world,
            lab_writer,
            glucose,
            {"ref_range_min": None, "ref_range_max": None, "ref_range_text": "<200"},
        )

        assert result.get("isError") is not True, result
        assert _stored(db_session, panel)[0].status == "normal"

    def test_a_change_to_other_fields_leaves_the_status_alone(
        self, world, lab_writer, panel, glucose, db_session
    ):
        stored = _stored(db_session, panel)[0]
        stored.status = "critical"
        db_session.commit()
        record = {**glucose, "updated_at": _read_updated_at(world, lab_writer, glucose)}

        result = _change(world, lab_writer, record, {"unit": "mmol/L", "notes": "x"})

        assert result.get("isError") is not True, result
        assert _stored(db_session, panel)[0].status == "critical"

    def test_a_status_that_cannot_be_worked_out_again_is_left_alone(
        self, world, lab_writer, panel, glucose, db_session
    ):
        result = _change(
            world,
            lab_writer,
            glucose,
            {"ref_range_min": None, "ref_range_max": None},
        )

        assert result.get("isError") is not True, result
        stored = _stored(db_session, panel)[0]
        assert (stored.status, stored.value) == ("high", 126)

    def test_the_canonical_name_can_be_set_changed_and_cleared(
        self, world, lab_writer, panel, db_session
    ):
        record = _added(
            world,
            lab_writer,
            panel,
            [{"test_name": "Glu", "canonical_test_name": "  Glucose "}],
        )[0]
        assert _stored(db_session, panel)[0].canonical_test_name == "Glucose"

        changed = _change(
            world, lab_writer, record, {"canonical_test_name": "Glucose, Fasting"}
        )
        assert changed.get("isError") is not True, changed
        assert _stored(db_session, panel)[0].canonical_test_name == "Glucose, Fasting"

        cleared = _change(
            world,
            lab_writer,
            changed["structuredContent"]["record"],
            {"canonical_test_name": None},
        )
        assert cleared.get("isError") is not True, cleared
        assert _stored(db_session, panel)[0].canonical_test_name is None

    def test_a_canonical_name_over_the_limit_is_refused(
        self, world, lab_writer, panel, glucose, db_session
    ):
        error = _error(
            _change(world, lab_writer, glucose, {"canonical_test_name": "x" * 201})
        )

        assert error == "canonical_test_name must be at most 200 characters."

    def test_a_qualitative_result_follows_its_value(
        self, world, lab_writer, panel, db_session
    ):
        record = _added(
            world,
            lab_writer,
            panel,
            [
                {
                    "test_name": "HIV",
                    "result_type": "qualitative",
                    "qualitative_value": "positive",
                }
            ],
        )[0]

        result = _change(world, lab_writer, record, {"qualitative_value": "negative"})

        assert result.get("isError") is not True, result
        assert _stored(db_session, panel)[0].status == "normal"

    def test_a_status_sent_with_an_update_stands(
        self, world, lab_writer, panel, glucose, db_session
    ):
        # The value now reads normal, but the report flags it
        result = _change(
            world, lab_writer, glucose, {"value": 85, "status": "borderline"}
        )

        assert result.get("isError") is not True, result
        assert _stored(db_session, panel)[0].status == "borderline"

    def test_a_status_alone_is_saved_without_touching_the_result(
        self, world, lab_writer, panel, glucose, db_session
    ):
        result = _change(world, lab_writer, glucose, {"status": "critical"})

        assert result.get("isError") is not True, result
        stored = _stored(db_session, panel)[0]
        assert (stored.status, stored.value) == ("critical", 126)

    def test_a_status_null_works_it_out_again(
        self, world, lab_writer, panel, glucose, db_session
    ):
        flagged = _change(world, lab_writer, glucose, {"status": "critical"})
        record = flagged["structuredContent"]["record"]

        again = _change(world, lab_writer, record, {"status": None})

        assert again.get("isError") is not True, again
        assert _stored(db_session, panel)[0].status == "high"

    def test_a_status_null_clears_it_when_nothing_can_be_compared(
        self, world, lab_writer, panel, db_session
    ):
        record = _added(
            world, lab_writer, panel, [{"test_name": "Note", "status": "abnormal"}]
        )[0]
        assert record["status"] == "abnormal"

        cleared = _change(world, lab_writer, record, {"status": None})

        assert cleared.get("isError") is not True, cleared
        assert _stored(db_session, panel)[0].status is None

    def test_a_status_that_is_not_one_of_the_lists_is_refused(
        self, world, lab_writer, glucose
    ):
        error = _error(_change(world, lab_writer, glucose, {"status": "severe"}))

        assert error.startswith("status must be one of: normal, abnormal")

    def test_switching_the_result_type_needs_the_old_fields_cleared(
        self, world, lab_writer, panel, glucose, db_session
    ):
        refused = _change(world, lab_writer, glucose, {"result_type": "textual"})
        assert refused["isError"] is True

        allowed = _change(
            world,
            lab_writer,
            glucose,
            {
                "result_type": "textual",
                "value": None,
                "unit": None,
                "ref_range_min": None,
                "ref_range_max": None,
                "textual_value": "Within limits",
            },
        )

        assert allowed.get("isError") is not True, allowed
        stored = _stored(db_session, panel)[0]
        assert (stored.result_type, stored.value, stored.status) == (
            "textual",
            None,
            "high",
        )

    def test_a_range_end_cannot_cross_the_stored_other_end(
        self, world, lab_writer, panel, glucose, db_session
    ):
        error = _error(_change(world, lab_writer, glucose, {"ref_range_max": 50}))

        assert "maximum" in error.lower()
        assert _stored(db_session, panel)[0].ref_range_max == 99

    def test_the_name_cannot_be_cleared(self, world, lab_writer, glucose):
        error = _error(_change(world, lab_writer, glucose, {"test_name": None}))

        assert error == "test_name cannot be cleared."

    def test_other_fields_can_be_cleared(
        self, world, lab_writer, panel, glucose, db_session
    ):
        _change(world, lab_writer, glucose, {"notes": "x", "abbreviation": "glu"})
        fresh = {**glucose, "updated_at": _read_updated_at(world, lab_writer, glucose)}

        result = _change(
            world, lab_writer, fresh, {"notes": None, "abbreviation": None}
        )

        assert result.get("isError") is not True, result
        stored = _stored(db_session, panel)[0]
        assert (stored.notes, stored.abbreviation) == (None, None)

    def test_a_stale_updated_at_writes_nothing(
        self, world, lab_writer, panel, glucose, db_session
    ):
        _change(world, lab_writer, glucose, {"notes": "first"})

        error = _error(_change(world, lab_writer, glucose, {"notes": "second"}))

        assert error.startswith("The record changed since you read it")
        assert _stored(db_session, panel)[0].notes == "first"

    def test_no_changes_are_refused(self, world, lab_writer, glucose):
        error = _error(_change(world, lab_writer, glucose, {}))

        assert error == "changes must name at least one field."

    def test_a_component_of_another_patient_reads_like_a_missing_one(
        self, world, lab_writer, db_session
    ):
        outside = make_patient(db_session, world.user, "Outside")
        theirs = LabResult(patient_id=outside.id, test_name="Theirs", is_panel=True)
        db_session.add(theirs)
        db_session.commit()
        component = LabTestComponent(
            lab_result_id=theirs.id, test_name="Secret", value=1.0
        )
        db_session.add(component)
        db_session.commit()

        answers = [
            _error(
                call_tool(
                    world.client,
                    lab_writer[1],
                    "update_lab_components",
                    {
                        "id": opaque,
                        "updated_at": "2026-01-01T00:00:00.000000Z",
                        "changes": {"notes": "x"},
                    },
                )
            )
            for opaque in (
                encode_id(lab_writer[0].id, "lab_components", component.id),
                "cmp_x",
                encode_id(lab_writer[0].id, "lab_results", component.id),
            )
        ]

        assert answers == [COMPONENT_NOT_FOUND] * 3
        db_session.refresh(component)
        assert component.notes is None

    def test_an_id_from_another_token_reads_like_a_missing_one(
        self, world, lab_writer, glucose
    ):
        other = world.token_with(None, name="Second writer")

        error = _error(
            call_tool(
                world.client,
                other[1],
                "update_lab_components",
                {
                    "id": glucose["id"],
                    "updated_at": glucose["updated_at"],
                    "changes": {"notes": "x"},
                },
            )
        )

        assert error == COMPONENT_NOT_FOUND

    def test_a_legacy_row_without_the_columns_filled_in_still_changes(
        self, world, lab_writer, db_session
    ):
        record = tool_data(
            world.client,
            lab_writer[1],
            "get_record",
            {
                "category": "lab_results",
                "id": _opaque(
                    lab_writer[0], "lab_results", world.records["lab_results"]
                ),
            },
        )["record"]["components"][0]

        result = _change(world, lab_writer, record, {"notes": "Checked"})

        assert result.get("isError") is not True, result
        assert result["structuredContent"]["record"]["status"] is None


def _read_updated_at(world, writer, record):
    parent = decode_id(writer[0].id, "lab_results", record["lab_result"])
    shown = tool_data(
        world.client,
        writer[1],
        "get_record",
        {
            "category": "lab_results",
            "id": encode_id(writer[0].id, "lab_results", parent),
        },
    )["record"]["components"]
    return next(c["updated_at"] for c in shown if c["id"] == record["id"])
