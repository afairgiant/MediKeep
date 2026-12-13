"""What is particular to insurance and emergency contacts over MCP: one primary per
patient, the detail fields that depend on the insurance type, and the form's checks.

The checks every writable kind shares are in test_write_records.
"""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from datetime import date

import pytest

from app.mcp import audit as mcp_audit
from tests.mcp.conftest import make_patient
from tests.mcp.test_write_records import (
    BY_KIND,
    CHANGED_SINCE,
    _change,
    _count,
    _directory_id,
    _error_of,
    _fine,
    _make_row,
    _new,
    _row,
    _stored,
    _create,
    writer,
)
from tests.mcp.test_write_tools import _agent_entries, _tools

__all__ = ["writer"]  # The fixture, taken from the shared checks

PRIMARY_KINDS = ["insurance", "emergency_contacts"]


def _saved(db, kind, patient_id, **columns):
    """A record saved directly, as an older or web-made one."""
    row = _make_row(BY_KIND[kind], patient_id)
    for name, value in columns.items():
        setattr(row, name, value)
    db.add(row)
    db.commit()
    return row


def _is_primary(db, *rows):
    for row in rows:
        db.refresh(row)
    return [row.is_primary for row in rows]


@pytest.mark.parametrize("kind", PRIMARY_KINDS)
class TestOnePrimary:
    def test_a_new_primary_takes_the_mark(self, world, writer, db_session, kind):
        old = _saved(db_session, kind, world.patient.id, is_primary=True)

        record = _new(world, writer, kind, is_primary=True)

        assert _is_primary(db_session, old) == [False]
        assert _row(db_session, writer[0], kind, record["id"]).is_primary is True

    def test_marking_a_record_clears_every_other_one(
        self, world, writer, db_session, kind
    ):
        # Two left over from before the rule
        old = [
            _saved(db_session, kind, world.patient.id, is_primary=True)
            for _ in range(2)
        ]
        record = _new(world, writer, kind)

        _fine(_change(world, writer, kind, record, {"is_primary": True}))

        assert _is_primary(db_session, *old) == [False, False]
        assert _row(db_session, writer[0], kind, record["id"]).is_primary is True

    def test_another_patients_primary_is_left_alone(
        self, world, writer, db_session, kind
    ):
        outside = make_patient(db_session, world.user, "Outside")
        theirs = _saved(db_session, kind, outside.id, is_primary=True)

        _new(world, writer, kind, is_primary=True)

        assert _is_primary(db_session, theirs) == [True]

    def test_a_write_that_does_not_mark_changes_no_other_record(
        self, world, writer, db_session, kind
    ):
        old = _saved(db_session, kind, world.patient.id, is_primary=True)
        before = old.updated_at

        record = _new(world, writer, kind, is_primary=False)
        _fine(_change(world, writer, kind, record, BY_KIND[kind].change))

        assert _is_primary(db_session, old) == [True]
        assert old.updated_at == before

    def test_the_record_that_lost_the_mark_reads_as_changed(
        self, world, writer, db_session, kind
    ):
        first = _new(world, writer, kind, is_primary=True)

        _new(world, writer, kind, is_primary=True)
        result = _change(world, writer, kind, first, BY_KIND[kind].change)

        assert CHANGED_SINCE in _error_of(result)

    def test_when_the_write_fails_the_old_primary_keeps_the_mark(
        self, world, writer, db_session, monkeypatch, kind
    ):
        old = _saved(db_session, kind, world.patient.id, is_primary=True)
        before = _count(db_session, kind)
        monkeypatch.setattr(mcp_audit, "log_crud_activity", lambda *a, **k: False)

        _error_of(_create(world, writer, kind, is_primary=True))

        assert _is_primary(db_session, old) == [True]
        assert _count(db_session, kind) == before


def test_a_primary_contact_takes_the_mark_from_an_inactive_one(
    world, writer, db_session
):
    old = _saved(
        db_session,
        "emergency_contacts",
        world.patient.id,
        is_primary=True,
        is_active=False,
    )

    _new(world, writer, "emergency_contacts", is_primary=True)

    assert _is_primary(db_session, old) == [False]


class TestOnePrimaryOfEachType:
    @pytest.mark.parametrize("insurance_type", ["dental", "vision"])
    def test_a_new_primary_takes_the_mark_from_its_own_type_only(
        self, world, writer, db_session, insurance_type
    ):
        medical = _saved(db_session, "insurance", world.patient.id, is_primary=True)
        old = _saved(
            db_session,
            "insurance",
            world.patient.id,
            insurance_type=insurance_type,
            is_primary=True,
        )

        record = _new(
            world,
            writer,
            "insurance",
            insurance_type=insurance_type,
            is_primary=True,
        )

        assert record["is_primary"] is True
        assert _is_primary(db_session, medical, old) == [True, False]

    def test_marking_a_record_takes_the_mark_from_its_own_type_only(
        self, world, writer, db_session
    ):
        medical = _saved(db_session, "insurance", world.patient.id, is_primary=True)
        old = _saved(
            db_session,
            "insurance",
            world.patient.id,
            insurance_type="dental",
            is_primary=True,
        )
        record = _new(world, writer, "insurance", insurance_type="dental")

        changed = _fine(
            _change(world, writer, "insurance", record, {"is_primary": True})
        )

        assert changed["is_primary"] is True
        assert _is_primary(db_session, medical, old) == [True, False]

    def test_a_primary_record_can_be_edited_without_losing_the_mark(
        self, world, writer, db_session
    ):
        record = _new(
            world, writer, "insurance", insurance_type="dental", is_primary=True
        )

        changed = _fine(
            _change(world, writer, "insurance", record, {"notes": "New card"})
        )

        assert changed["notes"] == "New card"
        assert changed["is_primary"] is True


class TestTypeIsFixed:
    def test_only_a_new_record_takes_a_type(self, world, writer):
        listed = _tools(world.client, writer[1])

        create = listed["create_insurance"]["inputSchema"]["properties"]["record"]
        update = listed["update_insurance"]["inputSchema"]["properties"]["changes"]

        assert "insurance_type" in create["properties"]
        assert "insurance_type" not in update["properties"]

    @pytest.mark.parametrize("value", ["dental", "medical", "bogus", None])
    def test_an_update_cannot_send_it(self, world, writer, db_session, value):
        record = _new(world, writer, "insurance")

        error = _error_of(
            _change(
                world,
                writer,
                "insurance",
                record,
                {"insurance_type": value, "plan_name": "Gold"},
            )
        )

        assert error == "insurance_type cannot be changed."
        row = _row(db_session, writer[0], "insurance", record["id"])
        assert (row.insurance_type, row.plan_name) == ("medical", None)


MEDICAL_DETAILS = {"plan_type": "hmo", "copay_specialist": 40, "deductible_family": 0}
PRESCRIPTION = {
    "insurance_type": "prescription",
    "coverage_details": {"bin_number": "610014", "pcn_number": "MEDDADV"},
}
PRESCRIPTION_NEEDS = (
    "Prescription insurance needs coverage_details.bin_number and "
    "coverage_details.pcn_number."
)


class TestInsuranceDetails:
    def test_an_update_changes_only_the_keys_sent(self, world, writer, db_session):
        # primary_care_physician is a key older records hold and nothing edits now
        record = _stored(
            world,
            writer,
            db_session,
            "insurance",
            coverage_details={**MEDICAL_DETAILS, "primary_care_physician": "Dr Old"},
            contact_info={"website_url": "www.example.com"},
        )

        record = _fine(
            _change(
                world,
                writer,
                "insurance",
                record,
                {"coverage_details": {"copay_specialist": 55, "plan_type": None}},
            )
        )

        row = _row(db_session, writer[0], "insurance", record["id"])
        assert row.coverage_details == {
            "copay_specialist": 55,
            "deductible_family": 0,
            "primary_care_physician": "Dr Old",
        }
        assert row.contact_info == {"website_url": "www.example.com"}
        assert record["coverage_details"] == row.coverage_details

    def test_blank_text_clears_a_key_and_is_not_stored(self, world, writer, db_session):
        record = _new(
            world,
            writer,
            "insurance",
            contact_info={"claims_address": " PO Box 1 ", "website_url": "   "},
        )
        row = _row(db_session, writer[0], "insurance", record["id"])
        assert row.contact_info == {"claims_address": "PO Box 1"}

        _fine(
            _change(
                world,
                writer,
                "insurance",
                record,
                {"contact_info": {"claims_address": ""}},
            )
        )

        row = _row(db_session, writer[0], "insurance", record["id"])
        assert row.contact_info == {}

    @pytest.mark.parametrize(
        "group, key, value",
        [
            ("coverage_details", "annual_maximum", 1000),
            ("coverage_details", "bin_number", "610014"),
        ],
    )
    def test_a_key_of_another_type_is_refused(
        self, world, writer, db_session, group, key, value
    ):
        record = _new(world, writer, "insurance")
        expected = f"{group}.{key} is not a field of medical insurance."

        create = _error_of(_create(world, writer, "insurance", **{group: {key: value}}))
        update = _error_of(
            _change(world, writer, "insurance", record, {group: {key: value}})
        )

        assert create == update == expected
        assert _row(
            db_session, writer[0], "insurance", record["id"]
        ).coverage_details in (
            None,
            {},
        )

    def test_a_stored_key_of_another_type_can_be_cleared(
        self, world, writer, db_session
    ):
        # As on a record whose type was changed in the web app
        record = _stored(
            world,
            writer,
            db_session,
            "insurance",
            effective_date=date(2020, 1, 1),
            coverage_details={"annual_maximum": 1500, "copay_specialist": 40},
        )

        record = _fine(
            _change(
                world,
                writer,
                "insurance",
                record,
                {"coverage_details": {"annual_maximum": None}},
            )
        )

        assert record["coverage_details"] == {"copay_specialist": 40}

    @pytest.mark.parametrize(
        "group, value, expected",
        [
            (
                "coverage_details",
                {"copay_specialist": "40"},
                "coverage_details.copay_specialist must be a number.",
            ),
            (
                "coverage_details",
                {"copay_specialist": -1},
                "coverage_details.copay_specialist must be at least 0.",
            ),
            (
                "coverage_details",
                {"plan_type": "gold"},
                "coverage_details.plan_type must be one of",
            ),
            (
                "coverage_details",
                {"primary_care_physician": "Dr X"},
                "Unknown field in coverage_details.",
            ),
            ("coverage_details", "ppo", "coverage_details must be an object."),
            (
                "contact_info",
                {"preauth_phone": "call us"},
                "contact_info.preauth_phone contains invalid characters.",
            ),
            (
                "contact_info",
                {"customer_service_phone": "1" * 21},
                "contact_info.customer_service_phone must be at most 20",
            ),
            (
                "contact_info",
                {"website_url": "javascript:alert(1)"},
                "contact_info.website_url must be a web address",
            ),
            (
                "contact_info",
                {"website_url": "data:text/html,x"},
                "contact_info.website_url must be a web address",
            ),
            (
                "contact_info",
                {"website_url": "java\tscript:alert(1)"},
                "contact_info.website_url must be a web address",
            ),
        ],
    )
    def test_a_bad_value_is_refused(
        self, world, writer, db_session, group, value, expected
    ):
        before = _count(db_session, "insurance")

        error = _error_of(_create(world, writer, "insurance", **{group: value}))

        assert expected in error
        assert _count(db_session, "insurance") == before

    @pytest.mark.parametrize(
        "address",
        ["https://example.com/a?b=1", "HTTP://EXAMPLE.COM", "example.com/a:b"],
    )
    def test_a_web_address_is_taken(self, world, writer, db_session, address):
        record = _new(world, writer, "insurance", contact_info={"website_url": address})

        assert record["contact_info"] == {"website_url": address}

    @pytest.mark.parametrize("value", [-1, 101])
    def test_a_covered_share_is_a_percentage(self, world, writer, db_session, value):
        error = _error_of(
            _create(
                world,
                writer,
                "insurance",
                insurance_type="dental",
                coverage_details={"basic_coverage": value},
            )
        )

        assert error == "coverage_details.basic_coverage must be from 0 to 100."

    @pytest.mark.parametrize("value", ["yes", 1])
    def test_is_primary_is_true_or_false(self, world, writer, db_session, value):
        error = _error_of(_create(world, writer, "insurance", is_primary=value))

        assert error == "is_primary must be true or false."

    def test_the_practitioner_is_for_medical_insurance(self, world, writer, db_session):
        doctor = _directory_id(world, writer, "practitioners")
        record = _new(world, writer, "insurance", practitioner=doctor)
        row = _row(db_session, writer[0], "insurance", record["id"])
        assert row.practitioner_id == world.directory["practitioners"].id

        error = _error_of(
            _create(
                world,
                writer,
                "insurance",
                insurance_type="vision",
                practitioner=doctor,
            )
        )

        assert error == "practitioner can only be set on medical insurance."

    def test_the_tools_name_each_key_and_the_types_that_have_it(self, world, writer):
        listed = _tools(world.client, writer[1])
        record = listed["create_insurance"]["inputSchema"]["properties"]["record"]

        coverage = record["properties"]["coverage_details"]
        contact = record["properties"]["contact_info"]

        assert coverage["additionalProperties"] is False
        assert coverage["properties"]["bin_number"]["description"].endswith(
            "Only prescription."
        )
        assert contact["properties"]["provider_services_phone"]["description"].endswith(
            "Only medical, dental."
        )
        assert "Only" not in contact["properties"]["website_url"]["description"]
        assert "primary_care_physician" not in coverage["properties"]

    def test_ids_of_the_policy_stay_out_of_the_activity_log(
        self, world, writer, db_session
    ):
        _new(world, writer, "insurance", member_id="SECRET-77", group_number="GRP-88")

        (entry,) = _agent_entries(db_session)

        logged = f"{entry.description} {entry.event_metadata}"
        assert "SECRET-77" not in logged and "GRP-88" not in logged


class TestStoredBadCoverage:
    """A value saved before its check existed is not the agent's to answer for."""

    @pytest.mark.parametrize(
        "kind, stored, sent",
        [
            pytest.param(
                "medical",
                {"copay_primary_care": "abc"},
                {"copay_specialist": 30},
                id="another-copay",
            ),
            pytest.param(
                "dental",
                {"preventive_coverage": 150},
                {"basic_coverage": 80},
                id="another-share",
            ),
            pytest.param(
                "medical",
                {"copay_primary_care": "abc", "copay_specialist": "xyz"},
                {"copay_primary_care": 10},
                id="one-of-two-put-right",
            ),
            pytest.param(
                "medical",
                {"copay_primary_care": "abc", "copay_specialist": "xyz"},
                {"copay_primary_care": None},
                id="one-of-two-cleared",
            ),
        ],
    )
    def test_it_does_not_block_a_change(
        self, world, writer, db_session, kind, stored, sent
    ):
        record = _stored(
            world,
            writer,
            db_session,
            "insurance",
            insurance_type=kind,
            coverage_details=stored,
        )

        _fine(_change(world, writer, "insurance", record, {"coverage_details": sent}))

        row = _row(db_session, writer[0], "insurance", record["id"])
        merged = {**stored, **sent}
        assert row.coverage_details == {
            key: value for key, value in merged.items() if value is not None
        }


class TestPrescriptionNumbers:
    @pytest.mark.parametrize(
        "details",
        [None, {"bin_number": "610014"}, {"pcn_number": "A", "bin_number": " "}],
    )
    def test_a_new_policy_needs_both(self, world, writer, db_session, details):
        extra = {} if details is None else {"coverage_details": details}

        error = _error_of(
            _create(world, writer, "insurance", insurance_type="prescription", **extra)
        )

        assert error == PRESCRIPTION_NEEDS

    @pytest.mark.parametrize("cleared", [None, ""])
    def test_neither_can_be_cleared(self, world, writer, db_session, cleared):
        record = _new(world, writer, "insurance", **PRESCRIPTION)

        error = _error_of(
            _change(
                world,
                writer,
                "insurance",
                record,
                {"coverage_details": {"pcn_number": cleared}},
            )
        )

        assert error == (
            "coverage_details.pcn_number cannot be cleared on prescription insurance."
        )

    def test_an_older_record_without_them_can_still_be_changed(
        self, world, writer, db_session
    ):
        record = _stored(
            world,
            writer,
            db_session,
            "insurance",
            insurance_type="prescription",
            effective_date=date(2020, 1, 1),
        )

        record = _fine(
            _change(
                world,
                writer,
                "insurance",
                record,
                {"coverage_details": {"copay_generic": 5}},
            )
        )

        assert record["coverage_details"] == {"copay_generic": 5}


class TestContactChecks:
    @pytest.mark.parametrize(
        "field, value, expected",
        [
            ("phone_number", "call me", "Phone number contains invalid characters"),
            ("phone_number", "   ", "Phone number is required"),
            ("secondary_phone", "---", "Phone number must contain at least one digit"),
            ("email", "not-an-address", "Invalid email format"),
            ("relationship", "boss", "relationship must be one of"),
            ("name", "A", "name:"),
            ("is_active", "no", "is_active must be true or false."),
        ],
    )
    def test_a_bad_value_is_refused(
        self, world, writer, db_session, field, value, expected
    ):
        record = _new(world, writer, "emergency_contacts")
        before = _count(db_session, "emergency_contacts")

        create = _error_of(
            _create(world, writer, "emergency_contacts", **{field: value})
        )
        update = _error_of(
            _change(world, writer, "emergency_contacts", record, {field: value})
        )

        assert expected in create and expected in update
        assert _count(db_session, "emergency_contacts") == before

    def test_an_older_contact_with_a_blank_phone_can_still_be_changed(
        self, world, writer, db_session
    ):
        record = _stored(
            world, writer, db_session, "emergency_contacts", phone_number=""
        )

        record = _fine(
            _change(
                world, writer, "emergency_contacts", record, {"notes": "Lives nearby"}
            )
        )

        assert record["notes"] == "Lives nearby"

    def test_a_refused_change_leaves_the_primary_alone(self, world, writer, db_session):
        old = _saved(
            db_session, "emergency_contacts", world.patient.id, is_primary=True
        )
        record = _new(world, writer, "emergency_contacts")

        error = _error_of(
            _change(
                world,
                writer,
                "emergency_contacts",
                record,
                {"is_primary": True, "email": "nope"},
            )
        )

        assert "Invalid email format" in error
        assert _is_primary(db_session, old) == [True]
