"""A treatment's links, which carry values of their own besides the note."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from datetime import date

import pytest

from app.mcp.ids import encode_id
from app.models.associations import (
    SymptomMedication,
    TreatmentEncounter,
    TreatmentEquipment,
    TreatmentLabResult,
    TreatmentMedication,
)
from tests.mcp.factories import READ_EVERYTHING
from tests.mcp.test_links import (
    _create,
    _error,
    _id,
    _link,
    _made,
    _record,
    _remove,
    _rows,
    _update,
    _updated,
)
from tests.row_lock_recorder import recorded_locks
from tests.mcp.test_write_tools import _agent_entries, _tools

_WRITES = {
    **READ_EVERYTHING,
    "treatments": "write",
    "medications": "write",
    "visits": "write",
    "lab_results": "write",
    "medical_equipment": "write",
}


@pytest.fixture
def writer(world):
    """(token, secret) that may write treatments and all they can be linked to."""
    world.set_matrix(_WRITES)
    return world.token_with(None, name="Treatment linker")


@pytest.fixture
def treatment(world):
    return ("treatments", world.records["treatments"])


def _other(world, kind):
    return (kind, world.records[kind])


def _references(world, writer):
    """The attributes naming the world's practitioner and pharmacy."""
    return {
        "prescriber": _id(writer[0], "practitioners", world.directory["practitioners"]),
        "pharmacy": _id(writer[0], "pharmacies", world.directory["pharmacies"]),
    }


def _medication_link(world, writer, treatment, **attributes):
    medication = _other(world, "medications")
    link = _link(world, writer, treatment, medication, attributes=attributes)
    return _made(world, writer, link)[0]


# Per kind: the table, what is sent, what is kept, a change and what it leaves
PAIRS = {
    "visits": (
        TreatmentEncounter,
        {"visit_label": " Follow_Up ", "visit_sequence": 2},
        {"visit_label": "follow_up", "visit_sequence": 2},
        {"visit_sequence": 3},
        {"visit_label": "follow_up", "visit_sequence": 3},
    ),
    "lab_results": (
        TreatmentLabResult,
        {"purpose": "monitoring", "expected_frequency": "  Every 3 Months "},
        {"purpose": "monitoring", "expected_frequency": "Every 3 Months"},
        {"purpose": None},
        {"purpose": None, "expected_frequency": "Every 3 Months"},
    ),
    "medical_equipment": (
        TreatmentEquipment,
        {"usage_frequency": "Nightly", "specific_settings": "10 cmH2O"},
        {"usage_frequency": "Nightly", "specific_settings": "10 cmH2O"},
        {"specific_settings": "   "},
        {"usage_frequency": "Nightly", "specific_settings": None},
    ),
    "medications": (
        TreatmentMedication,
        {
            "specific_dosage": " 5 mg ",
            "specific_frequency": "Twice daily",
            "specific_duration": "6 weeks",
            "timing_instructions": "With Food",
            "specific_start_date": "2026-01-01",
            "specific_end_date": "2026-02-01",
        },
        {
            "specific_dosage": "5 mg",
            "specific_frequency": "Twice daily",
            "specific_duration": "6 weeks",
            "timing_instructions": "With Food",
            "specific_start_date": "2026-01-01",
            "specific_end_date": "2026-02-01",
            "prescriber": None,
            "pharmacy": None,
        },
        {"specific_end_date": None},
        {
            "specific_dosage": "5 mg",
            "specific_frequency": "Twice daily",
            "specific_duration": "6 weeks",
            "timing_instructions": "With Food",
            "specific_start_date": "2026-01-01",
            "specific_end_date": None,
            "prescriber": None,
            "pharmacy": None,
        },
    ),
}


@pytest.mark.parametrize("kind", list(PAIRS))
def test_each_pair_is_made_shown_and_changed_by_key(
    world, writer, treatment, db_session, kind
):
    model, sent, kept, change, left = PAIRS[kind]
    other = _other(world, kind)

    made = _made(
        world, writer, _link(world, writer, other, treatment, attributes=sent)
    )[0]
    (shown,) = [
        link
        for link in _record(world, writer, *treatment)["links"]
        if link["category"] == kind
    ]
    changed = _updated(world, writer, made, {"attributes": change})

    assert made["attributes"] == kept
    assert shown["attributes"] == kept
    assert changed["attributes"] == left
    assert len(_rows(db_session, model)) == 1


def test_a_medication_can_be_linked_to_a_simple_treatment(
    world, writer, treatment, db_session
):
    treatment[1].mode = "simple"
    db_session.commit()

    _medication_link(world, writer, treatment, specific_dosage="5 mg")

    db_session.expire_all()
    assert len(_rows(db_session, TreatmentMedication)) == 1
    # The mode is the person's to change
    assert treatment[1].mode == "simple"


class TestPrescriberAndPharmacy:
    def test_they_are_set_shown_by_id_and_name_and_cleared(
        self, world, writer, treatment, db_session
    ):
        sent = _references(world, writer)

        made = _medication_link(world, writer, treatment, **sent)
        (row,) = _rows(db_session, TreatmentMedication)
        stored = (row.specific_prescriber_id, row.specific_pharmacy_id)
        changed = _updated(world, writer, made, {"attributes": {"pharmacy": ""}})

        assert made["attributes"]["prescriber"] == {
            "id": sent["prescriber"],
            "name": "Dr. Ada Lovelace",
        }
        assert made["attributes"]["pharmacy"]["id"] == sent["pharmacy"]
        assert stored == (
            world.directory["practitioners"].id,
            world.directory["pharmacies"].id,
        )
        assert changed["attributes"]["pharmacy"] is None
        assert changed["attributes"]["prescriber"]["id"] == sent["prescriber"]

    def test_a_resent_prescriber_is_not_locked(self, world, writer, treatment):
        """A delete of the practitioner holds them and then wants the link row."""
        prescriber = _references(world, writer)["prescriber"]
        made = _medication_link(world, writer, treatment, prescriber=prescriber)

        with recorded_locks() as locked:
            _updated(world, writer, made, {"attributes": {"prescriber": prescriber}})

        assert "practitioners" not in locked

    @pytest.mark.parametrize("bad", ["forged", "other kind", "missing"])
    def test_one_that_cannot_be_used_is_not_found(
        self, world, writer, treatment, db_session, bad
    ):
        value = {
            "forged": "prac_forged",
            "other kind": _references(world, writer)["pharmacy"],
            "missing": encode_id(writer[0].id, "practitioners", 987654),
        }[bad]
        link = _link(
            world,
            writer,
            treatment,
            _other(world, "medications"),
            attributes={"prescriber": value},
        )

        error = _error(_create(world, writer, link))

        assert error == (
            "links[1]: Referenced practitioner record could not be found or does "
            "not exist."
        )
        assert _rows(db_session, TreatmentMedication) == []

    def test_a_token_without_the_directory_neither_sees_nor_sets_them(
        self, world, writer, treatment, db_session
    ):
        _medication_link(world, writer, treatment, **_references(world, writer))
        narrow = world.token_with(
            {k: v for k, v in _WRITES.items() if k != "directory"}, name="No directory"
        )

        (link,) = [
            link
            for link in _record(world, narrow, *treatment)["links"]
            if link["category"] == "medications"
        ]
        error = _error(
            _update(
                world,
                narrow,
                {
                    "from": {"id": _id(narrow[0], *treatment)},
                    "to": {"id": link["id"]},
                    "updated_at": link["updated_at"],
                },
                {
                    "attributes": {
                        "prescriber": _references(world, narrow)["prescriber"]
                    }
                },
            )
        )

        assert not {"prescriber", "pharmacy"} & set(link["attributes"])
        assert "could not be found" in error

    def test_removing_the_link_keeps_their_names_out_of_the_activity_log(
        self, world, writer, treatment, db_session
    ):
        made = _medication_link(world, writer, treatment, **_references(world, writer))
        assert {"prescriber", "pharmacy"} <= set(made["attributes"])

        result = _remove(world, writer, made)

        assert result.get("isError") is not True, result
        entry = _agent_entries(db_session)[-1]
        assert "medications: Lisinopril" in entry.event_metadata["between"]
        everything = f"{entry.description} {entry.event_metadata}"
        assert "Ada Lovelace" not in everything
        assert "Corner Pharmacy" not in everything


class TestValuesAreChecked:
    @pytest.mark.parametrize(
        "kind,attributes,message",
        [
            ("visits", {"visit_sequence": 0}, "visit_sequence: "),
            ("visits", {"visit_sequence": 2147483648}, "visit_sequence"),
            ("visits", {"visit_sequence": 1.5}, "visit_sequence must be a whole"),
            ("visits", {"visit_sequence": True}, "visit_sequence must be a whole"),
            ("visits", {"visit_sequence": "2"}, "visit_sequence must be a whole"),
            ("visits", {"visit_label": "annual"}, "visit_label must be one of"),
            ("visits", {"purpose": "other"}, "Unknown attribute"),
            ("lab_results", {"purpose": "ordered_during"}, "purpose must be one of"),
            ("medical_equipment", {"usage_frequency": 3}, "must be text"),
            ("medical_equipment", {"usage_frequency": "x" * 101}, "at most 100"),
            ("medical_equipment", {"specific_settings": "a\x00b"}, "null character"),
            ("medications", {"specific_start_date": "01/02/2026"}, "must be a date"),
            ("medications", {"specific_prescriber_id": 1}, "Unknown attribute"),
            (
                "medications",
                {
                    "specific_start_date": "2026-02-01",
                    "specific_end_date": "2026-01-31",
                },
                "Specific end date cannot be before specific start date",
            ),
        ],
    )
    def test_a_bad_value_saves_nothing(
        self, world, writer, treatment, db_session, kind, attributes, message
    ):
        link = _link(
            world, writer, treatment, _other(world, kind), attributes=attributes
        )

        error = _error(_create(world, writer, link))

        assert error.startswith("links[1]: ")
        assert message in error
        assert _rows(db_session, PAIRS[kind][0]) == []

    @pytest.mark.parametrize(
        "change",
        [
            {"specific_end_date": "2025-12-31"},
            {"specific_start_date": "2026-03-01"},
        ],
    )
    def test_one_date_is_checked_against_the_other_as_stored(
        self, world, writer, treatment, db_session, change
    ):
        made = _medication_link(
            world,
            writer,
            treatment,
            specific_start_date="2026-01-01",
            specific_end_date="2026-02-01",
        )

        error = _error(_update(world, writer, made, {"attributes": change}))

        assert error == (
            "links[1]: Specific end date cannot be before specific start date"
        )
        (row,) = _rows(db_session, TreatmentMedication)
        assert (row.specific_start_date, row.specific_end_date) == (
            date(2026, 1, 1),
            date(2026, 2, 1),
        )

    def test_dates_already_crossed_do_not_block_other_changes(
        self, world, writer, treatment, db_session
    ):
        db_session.add(
            TreatmentMedication(
                treatment_id=treatment[1].id,
                medication_id=world.records["medications"].id,
                specific_start_date=date(2026, 2, 1),
                specific_end_date=date(2026, 1, 1),
            )
        )
        db_session.commit()
        (link,) = [
            link
            for link in _record(world, writer, *treatment)["links"]
            if link["category"] == "medications"
        ]

        changed = _updated(
            world,
            writer,
            {
                "from": {"id": _id(writer[0], *treatment)},
                "to": {"id": link["id"]},
                "updated_at": link["updated_at"],
            },
            {"note": "Checked", "attributes": {"specific_dosage": "10 mg"}},
        )

        assert changed["note"] == "Checked"
        assert changed["attributes"]["specific_dosage"] == "10 mg"

    def test_a_bad_change_to_a_visit_number_is_refused(
        self, world, writer, treatment, db_session
    ):
        made = _made(
            world,
            writer,
            _link(world, writer, treatment, _other(world, "visits")),
        )[0]

        error = _error(
            _update(world, writer, made, {"attributes": {"visit_sequence": -1}})
        )

        assert error.startswith("links[1]: visit_sequence: ")


def test_the_tools_describe_each_value(world, writer):
    schema = _tools(world.client, writer[1])["create_links"]["inputSchema"]
    values = schema["properties"]["links"]["items"]["properties"]["attributes"][
        "properties"
    ]

    assert values["specific_start_date"]["format"] == "date"
    assert values["visit_sequence"]["type"] == ["integer", "null"]
    assert values["usage_frequency"]["maxLength"] == 100
    assert {"prescriber", "pharmacy"} <= set(values)
    assert "it cannot be cleared" in values["relationship_type"]["description"]


def test_a_symptoms_medication_link_is_shown(world, writer, db_session):
    db_session.add(
        SymptomMedication(
            symptom_id=world.records["symptoms"].id,
            medication_id=world.records["medications"].id,
            relationship_type="side_effect",
        )
    )
    db_session.commit()

    (link,) = _record(world, writer, "symptoms", world.records["symptoms"])["links"]

    assert link["category"] == "medications"
    assert link["attributes"] == {"relationship_type": "side_effect"}
