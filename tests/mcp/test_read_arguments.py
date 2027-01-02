"""Hostile and malformed arguments, filters, sorting and paging of the read tools."""

# pylint: disable=redefined-outer-name,unused-argument

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.core.utils import datetime_utils
from app.mcp.ids import encode_id
from app.models.clinical import Allergy, Encounter, Vitals
from app.models.labs import LabResult
from app.models.patient import EmergencyContact
from tests.mcp.conftest import call_tool, make_patient, tool_data, tool_error

MARKER = "ZZMARKER"


def _filter(field, op, value):
    return {"field": field, "op": op, "value": value}


GOOD_FILTER = _filter("allergen", "eq", "Penicillin")

BAD_LISTS = [
    ("an unknown argument", {"category": "allergies", MARKER: 1}),
    ("no category", {}),
    ("a category that is not text", {"category": 5}),
    ("a category that is a list", {"category": ["allergies"]}),
    ("a category that does not exist", {"category": MARKER}),
    ("a patient id that is not text", {"category": "allergies", "patient_id": 5}),
    (
        "a patient id that is too long",
        {"category": "allergies", "patient_id": "x" * 81},
    ),
    ("a limit of zero", {"category": "allergies", "limit": 0}),
    ("a negative limit", {"category": "allergies", "limit": -1}),
    ("a limit above the maximum", {"category": "allergies", "limit": 51}),
    ("a limit as text", {"category": "allergies", "limit": "10"}),
    ("a limit that is a boolean", {"category": "allergies", "limit": True}),
    ("a fractional limit", {"category": "allergies", "limit": 1.5}),
    ("an enormous limit", {"category": "allergies", "limit": 10**30}),
    ("a cursor that is not text", {"category": "allergies", "cursor": 5}),
    ("a cursor that is too long", {"category": "allergies", "cursor": "c" * 129}),
    ("filters that are not a list", {"category": "allergies", "filters": {}}),
    (
        "too many filters",
        {"category": "allergies", "filters": [GOOD_FILTER] * 6},
    ),
    ("a filter that is not an object", {"category": "allergies", "filters": ["x"]}),
    (
        "a filter without a value",
        {"category": "allergies", "filters": [{"field": "allergen", "op": "eq"}]},
    ),
    (
        "a filter with an extra key",
        {"category": "allergies", "filters": [{**GOOD_FILTER, MARKER: 1}]},
    ),
    (
        "a filter on the patient",
        {"category": "allergies", "filters": [_filter("patient_id", "eq", 1)]},
    ),
    (
        "a filter on the record id",
        {"category": "allergies", "filters": [_filter("id", "eq", 1)]},
    ),
    (
        "a filter on a link",
        {"category": "allergies", "filters": [_filter("medication_id", "eq", 1)]},
    ),
    (
        "tags with an operator that does not apply",
        {"category": "allergies", "filters": [_filter("tags", "eq", "x")]},
    ),
    (
        "a tag that could not be one",
        {"category": "allergies", "filters": [_filter("tags", "contains", "a/b")]},
    ),
    (
        "a tag with a wildcard",
        {"category": "allergies", "filters": [_filter("tags", "contains", "%")]},
    ),
    (
        "a tag that is too long",
        {"category": "allergies", "filters": [_filter("tags", "contains", "t" * 51)]},
    ),
    (
        "a tag that is not text",
        {"category": "allergies", "filters": [_filter("tags", "contains", 5)]},
    ),
    (
        "a filter on a list that is not tags",
        {
            "category": "symptoms",
            "filters": [_filter("typical_triggers", "contains", "x")],
        },
    ),
    (
        "a time with a zone",
        {"category": "visits", "filters": [_filter("visit_time", "gte", "14:30Z")]},
    ),
    (
        "a time that does not exist",
        {"category": "visits", "filters": [_filter("visit_time", "gte", "25:00")]},
    ),
    (
        "a time that is a date and time",
        {
            "category": "visits",
            "filters": [_filter("visit_time", "eq", "2025-03-05T14:30:00")],
        },
    ),
    (
        "a time that is a number",
        {"category": "visits", "filters": [_filter("visit_time", "eq", 1430)]},
    ),
    (
        "a time that is searched as text",
        {
            "category": "visits",
            "filters": [_filter("visit_time", "contains", "14")],
        },
    ),
    (
        "a filter on long text that is only in the full record",
        {
            "category": "imaging_studies",
            "filters": [_filter("report_text", "contains", "x")],
        },
    ),
    (
        "a filter on a field of another category",
        {"category": "allergies", "filters": [_filter("medication_name", "eq", "x")]},
    ),
    (
        "an unknown operator",
        {"category": "allergies", "filters": [_filter("allergen", "like", "x")]},
    ),
    (
        "an ordering operator on text",
        {"category": "allergies", "filters": [_filter("allergen", "gte", "x")]},
    ),
    (
        "contains on a date",
        {"category": "allergies", "filters": [_filter("onset_date", "contains", "2")]},
    ),
    (
        "an ordering operator on a flag",
        {
            "category": "emergency_contacts",
            "filters": [_filter("is_primary", "gte", True)],
        },
    ),
    (
        "a number for a text field",
        {"category": "allergies", "filters": [_filter("allergen", "eq", 5)]},
    ),
    (
        "text for a number field",
        {"category": "vitals", "filters": [_filter("heart_rate", "gte", "fast")]},
    ),
    (
        "a number beyond the database range",
        {"category": "vitals", "filters": [_filter("heart_rate", "eq", 10**30)]},
    ),
    (
        "an enormous integer",
        {"category": "vitals", "filters": [_filter("heart_rate", "gte", 10**400)]},
    ),
    (
        "a boolean for a number field",
        {"category": "vitals", "filters": [_filter("heart_rate", "eq", True)]},
    ),
    (
        "a number for a flag",
        {
            "category": "emergency_contacts",
            "filters": [_filter("is_primary", "eq", 1)],
        },
    ),
    (
        "a date that does not exist",
        {
            "category": "allergies",
            "filters": [_filter("onset_date", "eq", "2024-13-45")],
        },
    ),
    (
        "a time on a date field",
        {
            "category": "allergies",
            "filters": [_filter("onset_date", "eq", "2024-01-01T10:00")],
        },
    ),
    (
        "a value that is too long",
        {"category": "allergies", "filters": [_filter("allergen", "eq", "x" * 201)]},
    ),
    (
        "a null character in a value",
        {
            "category": "allergies",
            "filters": [_filter("allergen", "contains", "a\x00b")],
        },
    ),
    (
        "a time that is before the first year in UTC",
        {
            "category": "vitals",
            "filters": [_filter("recorded_date", "gte", "0001-01-01T00:00:00+14:00")],
        },
    ),
    (
        "a time that is after the last year in UTC",
        {
            "category": "vitals",
            "filters": [_filter("recorded_date", "lte", "9999-12-31T23:00:00-14:00")],
        },
    ),
    ("sorting by the patient", {"category": "allergies", "sort": "patient_id"}),
    ("sorting by a list field", {"category": "allergies", "sort": "tags"}),
    ("a sort that is not text", {"category": "allergies", "sort": 5}),
    ("sorting by an unknown field", {"category": "allergies", "sort": MARKER}),
]


class TestListArguments:
    @pytest.mark.parametrize(
        "label, arguments", BAD_LISTS, ids=[b[0] for b in BAD_LISTS]
    )
    def test_a_bad_request_is_a_tool_error_that_repeats_nothing(
        self, world, label, arguments
    ):
        message = tool_error(world.client, world.secret, "list_records", arguments)

        # A refusal that explains itself, not an unhandled failure
        assert message and MARKER not in message
        assert "Something went wrong" not in message

    def test_the_boundary_values_are_accepted(self, world):
        page = tool_data(
            world.client,
            world.secret,
            "list_records",
            {
                "category": "allergies",
                "limit": 50,
                "filters": [GOOD_FILTER] * 5,
                "sort": "-allergen",
            },
        )

        assert page["total"] == 1

    def test_the_error_lists_only_fields_a_token_can_see(self, world):
        message = tool_error(
            world.client,
            world.secret,
            "list_records",
            {"category": "allergies", "filters": [_filter("nope", "eq", "x")]},
        )

        assert "allergen" in message
        assert "medication_id" not in message and "patient_id" not in message

    @pytest.mark.parametrize(
        "arguments",
        [
            {"category": "allergies"},
            {"category": "allergies", "id": 5},
            {"category": "allergies", "id": "x" * 81},
            {"category": "allergies", "id": "x", MARKER: 1},
            {"id": "x"},
            {"category": MARKER, "id": "x"},
        ],
    )
    def test_get_record_checks_its_arguments_too(self, world, arguments):
        message = tool_error(world.client, world.secret, "get_record", arguments)

        assert message and MARKER not in message
        assert "Something went wrong" not in message

    def test_text_that_looks_like_sql_is_only_text(self, world, db_session):
        hostile = "x'; DROP TABLE allergies; --"

        page = tool_data(
            world.client,
            world.secret,
            "list_records",
            {"category": "allergies", "filters": [_filter("allergen", "eq", hostile)]},
        )

        assert page["total"] == 0
        assert (
            tool_data(
                world.client, world.secret, "list_records", {"category": "allergies"}
            )["total"]
            == 1
        )


@pytest.fixture
def allergies(world, db_session):
    """Allergies with names that test escaping, and dates that test ranges."""
    pid = world.patient.id
    for allergen, onset in (
        ("Peanut", date(2015, 6, 1)),
        ("Pe_nut", date(2018, 6, 1)),
        ("100% pure", date(2020, 6, 1)),
        ("Shellfish", None),
        ("Latex", date(2012, 6, 1)),
    ):
        db_session.add(
            Allergy(
                patient_id=pid, allergen=allergen, reaction="Rash", onset_date=onset
            )
        )
    db_session.commit()
    return world


def _names(world, **arguments):
    page = tool_data(
        world.client,
        world.secret,
        "list_records",
        {"category": "allergies", **arguments},
    )
    return [item["allergen"] for item in page["items"]]


class TestFilters:
    def test_equal_ignores_case(self, allergies):
        assert _names(allergies, filters=[_filter("allergen", "eq", "peanut")]) == [
            "Peanut"
        ]

    def test_contains_ignores_case(self, allergies):
        assert _names(
            allergies, filters=[_filter("allergen", "contains", "SHELL")]
        ) == ["Shellfish"]

    def test_underscore_and_percent_are_not_wildcards(self, allergies):
        assert _names(allergies, filters=[_filter("allergen", "contains", "e_n")]) == [
            "Pe_nut"
        ]
        assert _names(allergies, filters=[_filter("allergen", "contains", "%")]) == [
            "100% pure"
        ]

    def test_dates_compare_inclusively(self, allergies):
        names = _names(
            allergies,
            filters=[
                _filter("onset_date", "gte", "2015-06-01"),
                _filter("onset_date", "lte", "2018-06-01"),
            ],
            sort="onset_date",
        )

        assert names == ["Peanut", "Pe_nut"]

    def test_all_filters_must_match(self, allergies):
        names = _names(
            allergies,
            filters=[
                _filter("allergen", "contains", "pe"),
                _filter("onset_date", "gte", "2016-01-01"),
            ],
        )

        assert names == ["Pe_nut"]

    def test_numbers_compare(self, world, db_session):
        db_session.add(
            Vitals(
                patient_id=world.patient.id,
                recorded_date=datetime(2024, 8, 1, 8, 0),
                systolic_bp=150,
            )
        )
        db_session.commit()

        def high(op, value):
            page = tool_data(
                world.client,
                world.secret,
                "list_records",
                {"category": "vitals", "filters": [_filter("systolic_bp", op, value)]},
            )
            return sorted(i["systolic_bp"] for i in page["items"])

        assert high("gte", 130) == [150]
        assert high("lte", 130) == [128]
        assert high("eq", 128) == [128]
        assert high("gte", 128.0) == [128, 150]

    def test_a_date_on_a_datetime_field_covers_the_whole_day(self, world):
        def recorded(op, value):
            return tool_data(
                world.client,
                world.secret,
                "list_records",
                {
                    "category": "vitals",
                    "filters": [_filter("recorded_date", op, value)],
                },
            )["total"]

        # The reading was taken at 09:30 on 2024-07-04
        assert recorded("eq", "2024-07-04") == 1
        assert recorded("eq", "2024-07-05") == 0
        assert recorded("lte", "2024-07-04") == 1
        assert recorded("gte", "2024-07-05") == 0
        assert recorded("gte", "2024-07-04T09:00:00") == 1
        assert recorded("gte", "2024-07-04T10:00:00") == 0
        # A time as the output writes it can be given back
        assert recorded("eq", "2024-07-04T09:30:00Z") == 1
        # 09:00+02:00 is 07:00 UTC, before the reading
        assert recorded("gte", "2024-07-04T09:00:00+02:00") == 1
        assert recorded("gte", "2024-07-04T12:00:00+02:00") == 0
        # The last date there is has no next day to compare with
        assert recorded("eq", "9999-12-31") == 0
        assert recorded("lte", "9999-12-31") == 1
        assert recorded("gte", "9999-12-31") == 0

    def test_a_day_is_the_facilitys_day(self, world, db_session, monkeypatch):
        monkeypatch.setattr(
            datetime_utils, "FACILITY_TIMEZONE", ZoneInfo("America/New_York")
        )
        # 02:00 UTC on the 2nd is still the 1st in New York
        db_session.add(
            Vitals(
                patient_id=world.patient.id,
                recorded_date=datetime(2023, 3, 2, 2, 0),
                heart_rate=61,
            )
        )
        db_session.commit()

        def recorded(op, value):
            filters = [_filter("recorded_date", op, value)]
            filters.append(_filter("heart_rate", "eq", 61))
            return tool_data(
                world.client,
                world.secret,
                "list_records",
                {"category": "vitals", "filters": filters},
            )["total"]

        assert recorded("eq", "2023-03-01") == 1
        assert recorded("eq", "2023-03-02") == 0
        assert recorded("lte", "2023-03-01") == 1
        assert recorded("gte", "2023-03-02") == 0

    def test_flags_filter(self, world, db_session):
        db_session.add(
            EmergencyContact(
                patient_id=world.patient.id,
                name="Backup",
                relationship="friend",
                phone_number="555-0000",
                is_primary=False,
                is_active=True,
            )
        )
        db_session.commit()

        page = tool_data(
            world.client,
            world.secret,
            "list_records",
            {
                "category": "emergency_contacts",
                "filters": [_filter("is_primary", "eq", False)],
            },
        )

        assert [c["name"] for c in page["items"]] == ["Backup"]


@pytest.fixture
def visits(world, db_session):
    """Visits with tags and start times, and one of a patient the token does not cover."""
    for reason, tags, at in (
        ("Heart check", ["cardiology", "follow-up"], time(9, 30)),
        ("Skin check", ["dermatology", "follow-up-later"], time(14, 0)),
        ("Phone call", ["cardiology"], None),
        ("Untagged", None, time(16, 45)),
    ):
        db_session.add(
            Encounter(
                patient_id=world.patient.id,
                reason=reason,
                date=date(2025, 3, 5),
                tags=tags,
                visit_time=at,
            )
        )
    elsewhere = make_patient(db_session, world.user, "Elsewhere")
    db_session.add(
        Encounter(
            patient_id=elsewhere.id,
            reason="Someone else's",
            date=date(2025, 3, 5),
            tags=["cardiology"],
            visit_time=time(9, 30),
        )
    )
    db_session.commit()
    return world


def _visits(world, *filters):
    page = tool_data(
        world.client,
        world.secret,
        "list_records",
        {"category": "visits", "filters": list(filters)},
    )
    return sorted(item["reason"] for item in page["items"])


class TestTagAndTimeFilters:
    def test_a_tag_matches_only_the_whole_tag(self, visits):
        assert _visits(visits, _filter("tags", "contains", "follow-up")) == [
            "Heart check"
        ]
        assert _visits(visits, _filter("tags", "contains", "cardio")) == []
        assert _visits(visits, _filter("tags", "contains", "-up")) == []

    def test_a_tag_is_given_as_tags_are_stored(self, visits):
        assert _visits(visits, _filter("tags", "contains", " Follow Up ")) == [
            "Heart check"
        ]

    def test_only_the_tokens_patients_are_matched(self, visits):
        assert _visits(visits, _filter("tags", "contains", "cardiology")) == [
            "Heart check",
            "Phone call",
        ]

    def test_tag_filters_all_have_to_match(self, visits):
        assert _visits(
            visits,
            _filter("tags", "contains", "cardiology"),
            _filter("tags", "contains", "follow-up"),
        ) == ["Heart check"]
        assert (
            _visits(
                visits,
                _filter("tags", "contains", "cardiology"),
                _filter("tags", "contains", "dermatology"),
            )
            == []
        )

    def test_times_compare_inclusively_and_a_visit_without_one_never_matches(
        self, visits
    ):
        assert _visits(visits, _filter("visit_time", "gte", "14:00")) == [
            "Skin check",
            "Untagged",
        ]
        assert _visits(visits, _filter("visit_time", "lte", "14:00")) == [
            "Heart check",
            "Skin check",
        ]
        assert _visits(visits, _filter("visit_time", "eq", "14:00:00")) == [
            "Skin check"
        ]
        assert _visits(
            visits,
            _filter("visit_time", "gte", "09:30"),
            _filter("visit_time", "lte", "14:00"),
        ) == ["Heart check", "Skin check"]

    def test_time_and_tag_filters_combine(self, visits):
        assert _visits(
            visits,
            _filter("visit_time", "lte", "12:00"),
            _filter("tags", "contains", "cardiology"),
        ) == ["Heart check"]


class TestSorting:
    def test_newest_first_by_default_with_unknown_dates_last(self, allergies):
        assert _names(allergies) == [
            "100% pure",
            "Pe_nut",
            "Peanut",
            "Latex",
            "Penicillin",
            "Shellfish",
        ]

    def test_by_name_ascending_and_descending_ignoring_case(
        self, allergies, db_session
    ):
        db_session.add(
            Allergy(patient_id=allergies.patient.id, allergen="mould", reaction="Rash")
        )
        db_session.commit()

        ascending = _names(allergies, sort="allergen")
        descending = _names(allergies, sort="-allergen")

        assert ascending == sorted(ascending, key=str.lower)
        assert descending == list(reversed(ascending))

    def test_a_pending_lab_order_is_placed_by_its_ordered_date(self, world, db_session):
        db_session.add_all(
            [
                LabResult(
                    patient_id=world.patient.id,
                    test_name="Done",
                    ordered_date=date(2024, 1, 1),
                    completed_date=date(2024, 1, 5),
                ),
                LabResult(
                    patient_id=world.patient.id,
                    test_name="Pending",
                    ordered_date=date(2090, 3, 1),
                ),
            ]
        )
        db_session.commit()

        def page(**arguments):
            return tool_data(
                world.client,
                world.secret,
                "list_records",
                {"category": "lab_results", **arguments},
            )

        first = page(limit=1)
        assert first["items"][0]["test_name"] == "Pending"
        # A named sort is that column alone, and is another query to a cursor
        assert page(sort="-completed_date")["items"][-1]["test_name"] == "Pending"
        message = tool_error(
            world.client,
            world.secret,
            "list_records",
            {
                "category": "lab_results",
                "limit": 1,
                "sort": "-completed_date",
                "cursor": first["next_cursor"],
            },
        )
        assert "cursor does not match" in message

    def test_unknown_dates_come_last_either_way(self, allergies):
        assert _names(allergies, sort="onset_date")[-1] == "Shellfish"
        assert _names(allergies, sort="-onset_date")[-1] == "Shellfish"


@pytest.fixture
def crowd(world, db_session):
    """Fifty-five more allergies, so there are several pages."""
    db_session.add_all(
        Allergy(
            patient_id=world.patient.id,
            allergen=f"Allergen {number:02d}",
            reaction="Rash",
            onset_date=date(2000, 1, 1),
        )
        for number in range(55)
    )
    db_session.commit()
    return world


def _page(world, secret=None, **arguments):
    return tool_data(
        world.client,
        secret or world.secret,
        "list_records",
        {"category": "allergies", **arguments},
    )


class TestPaging:
    def test_twenty_a_page_unless_asked_and_never_more_than_fifty(self, crowd):
        assert len(_page(crowd)["items"]) == 20
        assert len(_page(crowd, limit=50)["items"]) == 50
        assert _page(crowd)["total"] == 56

    def test_walking_every_page_gives_every_record_once(self, crowd):
        seen = []
        cursor = None
        pages = 0
        while True:
            page = _page(
                crowd,
                limit=25,
                sort="allergen",
                **({"cursor": cursor} if cursor else {}),
            )
            seen += [item["id"] for item in page["items"]]
            assert page["total"] == 56
            pages += 1
            cursor = page["next_cursor"]
            if cursor is None:
                break

        assert pages == 3
        assert len(seen) == 56 and len(set(seen)) == 56

    @pytest.mark.parametrize(
        "other",
        [
            {"category": "conditions"},
            {"sort": "allergen"},
            {"filters": [GOOD_FILTER]},
            {"limit": 5, "sort": "-allergen"},
        ],
    )
    def test_a_cursor_only_works_for_the_request_it_came_from(self, crowd, other):
        cursor = _page(crowd, limit=5)["next_cursor"]

        message = tool_error(
            crowd.client,
            crowd.secret,
            "list_records",
            {"category": "allergies", **other, "cursor": cursor},
        )

        assert "does not match" in message

    def test_a_cursor_is_for_one_patient(self, crowd, db_session):
        from tests.mcp.conftest import make_patient

        second = make_patient(db_session, crowd.user, "Second")
        token, secret = crowd.token_with(None, patients=[crowd.patient, second])
        first_id = encode_id(token.id, "patient", crowd.patient.id)
        second_id = encode_id(token.id, "patient", second.id)
        cursor = _page(crowd, secret, patient_id=first_id, limit=5)["next_cursor"]

        message = tool_error(
            crowd.client,
            secret,
            "list_records",
            {
                "category": "allergies",
                "patient_id": second_id,
                "limit": 5,
                "cursor": cursor,
            },
        )

        assert "does not match" in message

    def test_a_cursor_from_another_token_or_a_forged_one_is_refused(self, crowd):
        cursor = _page(crowd, limit=5)["next_cursor"]
        _, other_secret = crowd.token_with(None, name="Other")

        for secret, text in (
            (other_secret, cursor),
            (crowd.secret, "cur_" + "A" * 40),
            (crowd.secret, "nonsense"),
            (crowd.secret, cursor[:-3] + "AAA"),
        ):
            message = tool_error(
                crowd.client,
                secret,
                "list_records",
                {"category": "allergies", "limit": 5, "cursor": text},
            )
            assert "does not match" in message
