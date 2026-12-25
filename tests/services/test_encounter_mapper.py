"""
Tests for the FHIR Encounter mapper.
"""

from datetime import date, time
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import pytest

from app.core.utils import datetime_utils
from app.models.clinical import Encounter
from app.schemas.encounter import EncounterCreate
from app.services.importers.mappers import encounter_mapper, resource_mapper_registry
from app.services.importers.mappers.base_mapper import MappedRecord, Skipped
from app.services.importers.mappers.condition_mapper import ConditionMapper
from app.services.importers.mappers.encounter_mapper import EncounterMapper
from app.services.importers.provenance import content_hash

BUNDLE = {"resourceType": "Bundle", "entry": []}
TODAY = date(2026, 11, 15)
LEFT_OUT = (
    "Encounters: visits without a full, valid date, planned visits dated before today, "
    "and visits that are cancelled, entered in error or of unknown status were left out"
)
NO_REASON = "no visit reason or type in the file, 'Visit' is used"
# A name that no test value may carry into a column
NAME = "Dr Zebediah Quill"
CHICAGO = ZoneInfo("America/Chicago")


@pytest.fixture(autouse=True)
def facility_zone(monkeypatch):
    """Pin the facility zone; get_facility_timezone returns this cached value."""
    monkeypatch.setattr(datetime_utils, "FACILITY_TIMEZONE", CHICAGO)


def _concept(display=None, **extra):
    """A CodeableConcept with one coding that has the given display."""
    coding = {"system": "http://example.org/codes", "code": "x1"}
    if display is not None:
        coding["display"] = display
    return {"coding": [coding], **extra}


def _encounter(**overrides):
    resource = {
        "resourceType": "Encounter",
        "id": "e1",
        "status": "finished",
        "type": [_concept("Office visit")],
        "reasonCode": [_concept("Cough")],
        "period": {"start": "2024-03-01T09:00:00-06:00"},
    }
    resource.update(overrides)
    return resource


class TestEncounterMapper:
    """Encounter -> encounters row."""

    mapper = EncounterMapper()

    def _map(self, **overrides):
        return self.mapper.map(_encounter(**overrides), BUNDLE)

    def _record(self, **overrides) -> MappedRecord:
        mapped = self._map(**overrides)
        assert isinstance(mapped, MappedRecord), mapped
        return mapped

    def test_declares_its_identity(self):
        """Test the class constants, including the patient field in the class itself."""
        assert self.mapper.RESOURCE_TYPE == "Encounter"
        assert self.mapper.RECORD_TYPE == "encounter"
        assert self.mapper.MODEL is Encounter
        assert self.mapper.CREATE_SCHEMA is EncounterCreate
        assert "PATIENT_REFERENCE_FIELD" in vars(EncounterMapper)
        assert self.mapper.PATIENT_REFERENCE_FIELD == "subject"

    def test_maps_every_column_and_label(self):
        """Test a complete visit: all six keys, the id and the label."""
        mapped = self._record(
            period={
                "start": "2024-03-01T09:00:00-06:00",
                "end": "2024-03-01T09:30:00-06:00",
            }
        )
        assert mapped.data == {
            "date": date(2024, 3, 1),
            "visit_time": time(9, 0),
            "reason": "Cough",
            "visit_type": "Office visit",
            "duration_minutes": 30,
            "notes": None,
        }
        assert (mapped.record_type, mapped.external_id, mapped.label) == (
            "encounter",
            "e1",
            "Encounter/e1",
        )
        assert mapped.warnings == []

    def test_reason_cascade(self):
        """Test the reason from reasonCode, then type, then "Visit"."""
        # The second reasonCode is used when the first has no display; short and
        # blank displays are passed over, and so is a non-object entry
        mapped = self._record(
            reasonCode=[
                "not an object",
                _concept(""),
                _concept("x"),
                _concept(" x "),
                _concept("  Wheeze  "),
                _concept("Cough"),
            ]
        )
        assert mapped.data["reason"] == "Wheeze"
        assert mapped.data["visit_type"] == "Office visit"

        # type[0] without a display, type[1] and type[2] with one: the first wins,
        # for both the type and the fallback reason
        mapped = self._record(
            reasonCode=None,
            type=[_concept(), _concept("Follow up"), _concept("Later type")],
        )
        assert mapped.data["reason"] == "Follow up"
        assert mapped.data["visit_type"] == "Follow up"
        assert mapped.warnings == []

        # The class is never used
        mapped = self._record(
            reasonCode=None,
            type=None,
            **{"class": {"system": "x", "code": "AMB", "display": "ambulatory"}},
        )
        assert mapped.data["reason"] == "Visit"
        assert mapped.data["visit_type"] is None
        assert mapped.warnings == [NO_REASON]

    def test_a_two_character_display_is_accepted(self):
        """Test that a display of exactly two characters is a reason and a type."""
        mapped = self._record(reasonCode=[_concept("MI")], type=[_concept("ER")])
        assert mapped.data["reason"] == "MI"
        assert mapped.data["visit_type"] == "ER"
        assert mapped.warnings == []

    def test_reason_comes_from_the_first_coding_with_a_display(self):
        """Test that a concept's codings are walked in order within one entry."""
        concept = {
            "coding": [
                {"code": "a"},
                {"code": "b", "display": 5},
                {"code": "c", "display": "Third coding"},
            ]
        }
        assert self._record(reasonCode=[concept]).data["reason"] == "Third coding"

    def test_notes_lines(self):
        """Test the Reasons and Discharge lines, their order and their folding."""
        mapped = self._record(
            reasonCode=[
                _concept("Cough"),
                _concept("  cough  "),  # equal to the main reason
                _concept("Fever"),
                _concept("FEVER"),  # a repeat
                _concept("Sore\nthroat  and\tache"),
                "not an object",
                _concept("fever"),
            ],
            hospitalization={"dischargeDisposition": _concept("Discharged\nto home")},
        )
        assert mapped.data["notes"] == (
            "Reasons: Fever; Sore throat and ache\nDischarge: Discharged to home"
        )

        # Only the first line when there is no discharge; only the second when no other reason
        assert (
            self._record(reasonCode=[_concept("Cough"), _concept("Rash")]).data["notes"]
            == "Reasons: Rash"
        )
        assert (
            self._record(
                hospitalization={"dischargeDisposition": _concept("Home")}
            ).data["notes"]
            == "Discharge: Home"
        )
        # A list is not a hospitalization
        mapped = self._record(
            hospitalization=[{"dischargeDisposition": _concept("Home")}]
        )
        assert mapped.data["notes"] is None

    @pytest.mark.parametrize(
        ("start", "day"),
        [
            ("2024-03-01", date(2024, 3, 1)),
            ("  2024-03-01  ", date(2024, 3, 1)),
            ("2024-03-01garbage", date(2024, 3, 1)),
            ("2026-11-15", date(2026, 11, 15)),  # today: kept, as is any date
            ("2026-11-16", date(2026, 11, 16)),  # after today: kept, upcoming
            ("2999-01-01", date(2999, 1, 1)),
            ("2024", None),
            ("2024-03", None),
            ("", None),
            (None, None),
            (20240301, None),
            ("20240301", None),
            ("2024-W09-5", None),
            ("2024-02-30", None),
            ("0000-01-01", None),
            (["2024-03-01"], None),
            (
                "\u0662\u0660\u0662\u0664-03-01",
                None,
            ),  # non-ASCII digits: pins the outcome (left out), not the re.ASCII flag
        ],
    )
    def test_start_parsing(self, start, day):
        """Test that only a full valid date is kept."""
        with patch.object(encounter_mapper, "get_facility_today", return_value=TODAY):
            mapped = self._map(period={"start": start})
        if day is None:
            assert mapped == Skipped(LEFT_OUT)
        else:
            assert isinstance(mapped, MappedRecord)
            assert mapped.data["date"] == day
            assert mapped.data["visit_time"] is None

    def test_start_parsing_without_a_period(self):
        """Test a period with no start, and no period at all."""
        assert self._map(period={}) == Skipped(LEFT_OUT)
        resource = _encounter()
        del resource["period"]
        assert self.mapper.map(resource, BUNDLE) == Skipped(LEFT_OUT)

    @pytest.mark.parametrize(
        ("start", "day", "visit_time"),
        [
            ("2024-03-01T09:00:00-06:00", date(2024, 3, 1), time(9, 0)),
            ("2024-03-01T09:00-06:00", date(2024, 3, 1), time(9, 0)),
            ("2024-03-01T00:00:00-06:00", date(2024, 3, 1), time(0, 0)),
            ("2024-03-01T14:45:59+05:30", date(2024, 3, 1), time(3, 15)),
            ("2024-03-01T23:59:00+13:00", date(2024, 3, 1), time(4, 59)),
            ("2024-03-01T09:00:00Z", date(2024, 3, 1), time(3, 0)),
            ("2024-03-01T09:00:00+00:00", date(2024, 3, 1), time(3, 0)),
            ("2024-03-01T09:00:00-00:00", date(2024, 3, 1), time(3, 0)),
            # The date comes from the converted instant, so it can cross a day
            ("2024-03-02T01:30:00Z", date(2024, 3, 1), time(19, 30)),
            ("2024-03-01T05:59:00Z", date(2024, 2, 29), time(23, 59)),
            ("2024-02-29T23:30:00-10:00", date(2024, 3, 1), time(3, 30)),
            # An offset past FHIR's +-14:00 is a valid instant to Python: converted as any other
            ("2024-03-01T09:00:00+23:59", date(2024, 2, 29), time(3, 1)),
            # No offset, or no usable time: the written date and no time
            ("2024-03-01T09:00:00", date(2024, 3, 1), None),
            ("2024-03-01 09:00:00-06:00", date(2024, 3, 1), None),
            ("2024-03-01t09:00:00-06:00", date(2024, 3, 1), None),
            ("2024-03-01T24:00:00-06:00", date(2024, 3, 1), None),
            ("2024-03-01T25:00:00-06:00", date(2024, 3, 1), None),
            ("2024-03-01", date(2024, 3, 1), None),
        ],
    )
    def test_a_start_with_an_offset_is_read_in_the_facility_zone(
        self, start, day, visit_time
    ):
        """Test that a start with any offset gives the facility's date and HH:MM, else the written date and no time."""
        mapped = self._record(period={"start": start})
        assert mapped.data["date"] == day
        assert mapped.data["visit_time"] == visit_time
        if visit_time is not None:
            assert type(mapped.data["visit_time"]) is time
            assert mapped.data["visit_time"].second == 0

    @pytest.fixture
    def utc_facility(self, monkeypatch):
        """The real default: no TZ, nothing cached."""
        monkeypatch.delenv("TZ", raising=False)
        monkeypatch.setattr(datetime_utils, "FACILITY_TIMEZONE", None)

    def test_facility_in_utc_keeps_the_clock_of_a_utc_start(self, utc_facility):
        """Test that with TZ unset a Z time is kept as written and an offset time moves to UTC."""
        mapped = self._record(period={"start": "2024-03-01T09:00:00Z"})
        assert mapped.data["date"] == date(2024, 3, 1)
        assert mapped.data["visit_time"] == time(9, 0)
        mapped = self._record(period={"start": "2024-03-01T23:30:00-06:00"})
        assert mapped.data["date"] == date(2024, 3, 2)
        assert mapped.data["visit_time"] == time(5, 30)

    def test_an_unknown_tz_reads_starts_in_utc(self, monkeypatch):
        """Test that an unknown TZ falls back to UTC rather than failing."""
        monkeypatch.setenv("TZ", "Not/AZone")
        monkeypatch.setattr(datetime_utils, "FACILITY_TIMEZONE", None)
        mapped = self._record(period={"start": "2024-03-01T23:30:00-06:00"})
        assert mapped.data["date"] == date(2024, 3, 2)
        assert mapped.data["visit_time"] == time(5, 30)

    @pytest.mark.parametrize(
        ("start", "visit_time"),
        [
            ("2024-03-10T07:30:00Z", time(1, 30)),
            ("2024-03-10T08:30:00Z", time(3, 30)),
            ("2024-11-03T06:30:00Z", time(1, 30)),
            ("2024-11-03T07:30:00Z", time(1, 30)),
            ("2024-07-01T14:00:00Z", time(9, 0)),
        ],
    )
    def test_dst_comes_from_the_instant(self, start, visit_time):
        """Test that the zone's rules at that instant decide the clock time."""
        mapped = self._record(period={"start": start})
        assert mapped.data["visit_time"] == visit_time

    @pytest.mark.parametrize(
        "start, day",
        [
            ("0001-01-01T00:30:00+01:00", date(1, 1, 1)),
            ("9999-12-31T20:00:00-06:00", date(9999, 12, 31)),
            # Fine in UTC, year 0 in Chicago
            ("0001-01-01T03:00:00Z", date(1, 1, 1)),
        ],
    )
    def test_an_instant_outside_datetime_range_keeps_the_written_date(self, start, day):
        """Test that an instant outside datetime's range keeps the written date and gives no time, not an error."""
        mapped = self._record(period={"start": start})
        assert mapped.data["date"] == day
        assert mapped.data["visit_time"] is None

    def test_a_date_only_start_has_no_duration(self):
        """Test that a date-only start gives no time and no duration."""
        mapped = self._record(
            period={"start": "2024-03-01", "end": "2024-03-01T10:00:00-06:00"}
        )
        assert mapped.data["visit_time"] is None
        assert mapped.data["duration_minutes"] is None

    @pytest.mark.parametrize(
        ("end", "minutes"),
        [
            ("2024-03-01T09:00:59-06:00", None),  # 59 s
            ("2024-03-01T09:01:30-06:00", 1),  # 90 s
            ("2024-03-01T19:00:00-06:00", 600),
            ("2024-03-01T19:01:00-06:00", None),  # 601 min
            ("2024-03-01T08:00:00-06:00", None),  # end before start
            ("2024-03-01T09:00:00-06:00", None),  # equal
            ("2024-03-01T16:30:00+01:00", 30),  # different offsets: true difference
            ("2024-03-01T15:30:00Z", 30),  # zero offset end: still computed
            ("2024-03-01T09:30:00", None),  # no offset
            ("2024-03-01", None),
            ("garbage", None),
            (20240301, None),
            (None, None),
        ],
    )
    def test_duration_is_floored_and_bounded(self, end, minutes):
        """Test whole minutes, rounded down, between 1 and 600, else empty."""
        mapped = self._record(period={"start": "2024-03-01T09:00:00-06:00", "end": end})
        assert mapped.data["date"] == date(2024, 3, 1)
        assert mapped.data["duration_minutes"] == minutes
        assert mapped.warnings == []

    def test_duration_needs_an_offset_on_both_times(self):
        """Test that start and end with no offset give no duration."""
        mapped = self._record(
            period={"start": "2024-03-01T09:00:00", "end": "2024-03-01T09:30:00"}
        )
        assert mapped.data["date"] == date(2024, 3, 1)
        assert mapped.data["visit_time"] is None
        assert mapped.data["duration_minutes"] is None

    def test_duration_is_computed_between_zero_offsets(self):
        """Test that a difference does not depend on the zone, so zero offsets count."""
        mapped = self._record(
            period={"start": "2024-03-01T09:00:00Z", "end": "2024-03-01T09:45:00+00:00"}
        )
        assert mapped.data["visit_time"] == time(3, 0)
        assert mapped.data["duration_minutes"] == 45

    def test_duration_across_midnight(self):
        """Test an end on the next day inside the bound."""
        mapped = self._record(
            period={
                "start": "2024-03-01T23:00:00-06:00",
                "end": "2024-03-02T01:00:00-06:00",
            }
        )
        assert mapped.data["duration_minutes"] == 120

    @pytest.mark.parametrize(
        ("status", "kept"),
        [
            ("finished", True),
            ("arrived", True),
            ("triaged", True),
            ("in-progress", True),
            ("onleave", True),
            (" Finished ", True),
            ("IN-PROGRESS", True),
            ("planned", False),  # on the default past day, so left out
            ("cancelled", False),
            ("entered-in-error", False),
            ("unknown", False),
            ("something-else", False),
            ("", False),
            (None, False),
            (3, False),
            (["finished"], False),
            ({"code": "finished"}, False),
            (True, False),
        ],
    )
    def test_kept_and_left_out_statuses(self, status, kept):
        """Test one case per FHIR R4 status plus missing, unrecognised and non-string ones."""
        mapped = self._map(status=status)
        if kept:
            assert isinstance(mapped, MappedRecord)
            assert mapped.data["reason"] == "Cough"
        else:
            assert mapped == Skipped(LEFT_OUT)

    @pytest.mark.parametrize(
        ("status", "start", "end", "expected"),
        [
            ("planned", "2026-11-15", None, {}),
            ("planned", "2026-11-16", None, {}),
            (" Planned ", "2026-11-16", None, {}),
            ("PLANNED", "2026-11-16", None, {}),
            (
                "planned",
                "2026-11-16T09:00:00-06:00",
                "2026-11-16T09:30:00-06:00",
                {"visit_time": time(9, 0), "duration_minutes": 30},
            ),
            # The converted day is compared: 01:30 UTC is the evening of the 15th in Chicago
            (
                "planned",
                "2026-11-16T01:30:00Z",
                None,
                {"date": date(2026, 11, 15), "visit_time": time(19, 30)},
            ),
            # ... and the written day is not: written the 14th, but 09:30 UTC on the 15th
            # is 03:30 in Chicago, which is today
            (
                "planned",
                "2026-11-14T23:30:00-10:00",
                None,
                {"date": date(2026, 11, 15), "visit_time": time(3, 30)},
            ),
        ],
    )
    def test_planned_is_kept_from_today_on(self, status, start, end, expected):
        """Test that a planned visit dated today or later is imported, however its status is written."""
        period = {"start": start, **({"end": end} if end else {})}
        with patch.object(encounter_mapper, "get_facility_today", return_value=TODAY):
            mapped = self._map(status=status, period=period)
        assert isinstance(mapped, MappedRecord), mapped
        assert mapped.data["date"] == expected.get(
            "date", date.fromisoformat(start[:10])
        )
        assert mapped.data["reason"] == "Cough"
        for column, value in expected.items():
            assert mapped.data[column] == value

    @pytest.mark.parametrize(
        ("status", "start"),
        [
            ("planned", "2026-11-14"),
            ("PLANNED", "2026-11-14"),
            ("planned", "2026-11"),
            # Converted: 2026-11-14 05:00, so before today
            ("planned", "2026-11-15T01:00:00+14:00"),
        ],
    )
    def test_planned_before_today_is_left_out(self, status, start):
        """Test that a planned visit dated before today is left out."""
        with patch.object(encounter_mapper, "get_facility_today", return_value=TODAY):
            mapped = self._map(status=status, period={"start": start})
        assert mapped == Skipped(LEFT_OUT)

    def test_finished_future_visit_is_kept(self):
        """Test that a finished visit dated in the future is imported with its full row."""
        mapped = self._record(
            period={
                "start": "2999-01-01T09:00:00-06:00",
                "end": "2999-01-01T09:45:00-06:00",
            }
        )
        assert mapped.data["date"] == date(2999, 1, 1)
        assert mapped.data["visit_time"] == time(9, 0)
        assert mapped.data["duration_minutes"] == 45

    @pytest.mark.parametrize(
        "status", ["cancelled", "entered-in-error", "unknown", "something-else"]
    )
    def test_future_visit_with_other_status_is_left_out(self, status):
        """Characterisation: a future visit with a status that is not kept is left out, without a date check."""
        raising = Mock(side_effect=AssertionError("get_facility_today was called"))
        with patch.object(encounter_mapper, "get_facility_today", raising):
            mapped = self._map(status=status, period={"start": "2999-01-01"})
        assert mapped == Skipped(LEFT_OUT)

    @pytest.mark.parametrize(
        "status", ["finished", "arrived", "triaged", "in-progress", "onleave"]
    )
    def test_facility_today_not_called_unless_planned(self, status):
        """Test that a kept status other than planned is imported on a future day without the clock."""
        raising = Mock(side_effect=AssertionError("get_facility_today was called"))
        with patch.object(encounter_mapper, "get_facility_today", raising):
            mapped = self._map(status=status, period={"start": "2999-01-01"})
        assert isinstance(mapped, MappedRecord), mapped
        assert mapped.data["date"] == date(2999, 1, 1)

    def test_facility_today_called_once_for_planned(self):
        """Test that one planned visit asks for the facility's date exactly once."""
        clock = Mock(return_value=TODAY)
        with patch.object(encounter_mapper, "get_facility_today", clock):
            mapped = self._map(status="planned", period={"start": "2026-11-16"})
        assert isinstance(mapped, MappedRecord), mapped
        assert clock.call_count == 1

    def test_missing_status_is_left_out(self):
        """Test a resource with no status key at all."""
        resource = _encounter()
        del resource["status"]
        assert self.mapper.map(resource, BUNDLE) == Skipped(LEFT_OUT)

    def test_long_reason_type_and_notes_are_fitted(self):
        """Test the three fit warnings, exactly, and their order."""
        mapped = self._record(
            reasonCode=[_concept("r" * 201)],
            type=[_concept("t" * 101)],
            hospitalization={"dischargeDisposition": _concept("d" * 5001)},
        )
        assert mapped.warnings == [
            "visit reason truncated to 200 characters",
            "visit type truncated to 100 characters",
            "notes truncated to 5000 characters",
        ]
        assert len(mapped.data["reason"]) == 200
        assert len(mapped.data["visit_type"]) == 100
        assert len(mapped.data["notes"]) == 5000

        # A 201-character type display with no reasonCode gives two, reason first
        mapped = self._record(reasonCode=None, type=[_concept("t" * 201)])
        assert mapped.warnings == [
            "visit reason truncated to 200 characters",
            "visit type truncated to 100 characters",
        ]

        # One of 101 to 200 characters gives only the type warning
        mapped = self._record(reasonCode=None, type=[_concept("t" * 150)])
        assert mapped.warnings == ["visit type truncated to 100 characters"]
        assert mapped.data["reason"] == "t" * 150

    @pytest.mark.parametrize(
        "overrides",
        [
            {"status": 1},
            {"status": ["finished"]},
            {"status": {"a": 1}},
            {"period": ["2024-03-01"]},
            {"period": "2024-03-01"},
            {"period": {"start": 20240301}},
            {"period": {"start": ["2024-03-01"]}},
            {"period": {"start": None}},
        ],
    )
    def test_malformed_required_fields_are_left_out(self, overrides):
        """Test that a wrong type in a required field gives the sentence and no error."""
        assert self._map(**overrides) == Skipped(LEFT_OUT)

    @pytest.mark.parametrize(
        "overrides",
        [
            {"period": {"start": "2024-03-01T09:00:00-06:00", "end": 5}},
            {"type": {"coding": []}},
            {"type": "Office visit"},
            {"type": ["Office visit"]},
            {"type": [{"coding": {"display": "Office visit"}}]},
            {"type": [{"coding": [{"display": 5}]}]},
            {"type": [{"coding": ["x", None, 3]}]},
            {"reasonCode": {"coding": [{"display": "Cough"}]}},
            {"reasonCode": "Cough"},
            {"hospitalization": ["x"]},
            {"hospitalization": "x"},
            {"hospitalization": {"dischargeDisposition": "Home"}},
            {"hospitalization": {"dischargeDisposition": {"coding": "Home"}}},
        ],
    )
    def test_malformed_fields_never_raise(self, overrides):
        """Test that a wrong type in an optional field leaves the record, with the column empty."""
        mapped = self._record(**overrides)
        assert mapped.data["date"] == date(2024, 3, 1)
        assert set(mapped.data) == {
            "date",
            "visit_time",
            "reason",
            "visit_type",
            "duration_minutes",
            "notes",
        }
        assert mapped.data["notes"] is None
        assert mapped.data["duration_minutes"] is None
        if "type" in overrides:
            assert mapped.data["visit_type"] is None
        if "reasonCode" in overrides:
            # A reasonCode that is not a list is no reason: the type's display is used
            assert mapped.data["reason"] == "Office visit"

    @pytest.mark.parametrize(
        ("resource_id", "external_id"),
        [
            ("e1", "e1"),
            (" e1 ", "e1"),
            (5, "5"),
            (["e1"], None),
            (True, None),
            ("  ", None),
            (None, None),
        ],
    )
    def test_resource_ids(self, resource_id, external_id):
        """Test the id as the shared helper reads it: a string or int is the id, anything else gives the label ?."""
        mapped = self._record(id=resource_id)
        assert mapped.external_id == external_id
        assert mapped.label == f"Encounter/{external_id or '?'}"

    def test_missing_resource_id(self):
        """Test a resource with no id key: the label is ?, the record is kept."""
        resource = _encounter()
        del resource["id"]
        mapped = self.mapper.map(resource, BUNDLE)
        assert (mapped.external_id, mapped.label) == (None, "Encounter/?")

    def test_text_names_a_concept_with_no_display(self):
        """Test that a concept with no coding display is named by its text."""
        mapped = self._record(
            type=[{"coding": [{"code": "x"}], "text": "  Office Visit "}],
            reasonCode=[{"text": "Follow-up"}],
        )
        assert mapped.data["reason"] == "Follow-up"
        assert mapped.data["visit_type"] == "Office Visit"
        assert mapped.warnings == []

        # A display of one character is no name, so the text is used
        mapped = self._record(
            reasonCode=None,
            type=[{"coding": [{"code": "y", "display": "x"}], "text": "Office"}],
        )
        assert mapped.data["visit_type"] == "Office"

    def test_a_display_wins_over_text(self):
        """Test that a coded display is used, never the text beside it."""
        mapped = self._record(
            type=[_concept("Office visit", text=NAME)],
            reasonCode=[
                _concept("Cough", text=NAME),
                _concept("Fever", text=NAME),
            ],
            hospitalization={"dischargeDisposition": _concept("Home", text=NAME)},
        )
        assert mapped.data["reason"] == "Cough"
        assert mapped.data["visit_type"] == "Office visit"
        assert mapped.data["notes"] == "Reasons: Fever\nDischarge: Home"
        assert NAME not in repr(mapped)

    @pytest.mark.parametrize("text", [" x ", "", 5, None, ["a"]])
    def test_short_or_wrongly_typed_text_is_not_a_name(self, text):
        """Test that text that is not a string of 2+ characters is no name."""
        # The text of exactly two characters is a name, so the cases below are not
        # vacuous
        named = self._record(type=[{"text": "ER"}], reasonCode=None)
        assert named.data["reason"] == "ER"
        assert named.data["visit_type"] == "ER"

        mapped = self._record(type=[{"text": text}], reasonCode=[{"text": text}])
        assert mapped.data["reason"] == "Visit"
        assert mapped.data["visit_type"] is None
        assert mapped.warnings == [NO_REASON]

        # A bare code, with no text, is no name either
        bare = {"coding": [{"code": "99213"}]}
        mapped = self._record(type=[bare], reasonCode=[bare])
        assert mapped.data["reason"] == "Visit"
        assert mapped.data["visit_type"] is None
        assert mapped.warnings == [NO_REASON]

    def test_text_in_notes_lines(self):
        """Test that text names the further reasons and the discharge in the notes."""
        mapped = self._record(
            reasonCode=[
                {"text": "Cough"},
                {"text": "  cough "},
                {"text": "Sore\n throat"},
                _concept("Fever"),
            ],
            hospitalization={"dischargeDisposition": {"text": "Home\tcare"}},
        )
        assert mapped.data["reason"] == "Cough"
        assert mapped.data["notes"] == (
            "Reasons: Sore throat; Fever\nDischarge: Home care"
        )

    def test_the_narrative_and_people_are_never_read(self):
        """Test that the resource's narrative, participants and places are not names."""
        mapped = self._record(
            type=None,
            reasonCode=None,
            text={"status": "generated", "div": f"<div>{NAME}</div>"},
            participant=[{"individual": {"display": NAME}}],
            location=[{"location": {"display": NAME}}],
            serviceProvider={"display": NAME},
        )
        assert mapped.data["reason"] == "Visit"
        assert mapped.warnings == [NO_REASON]
        assert NAME not in repr(mapped)

    def test_precedence_across_concepts(self):
        """Test that a text-only reason beats a coded type, and type[0] text beats type[1] display."""
        mapped = self._record(
            reasonCode=[{"text": "Check-up"}], type=[_concept("Office visit")]
        )
        assert mapped.data["reason"] == "Check-up"
        assert mapped.data["visit_type"] == "Office visit"

        mapped = self._record(
            reasonCode=None, type=[{"text": "First"}, _concept("Second")]
        )
        assert mapped.data["reason"] == "First"
        assert mapped.data["visit_type"] == "First"

    def test_long_text_is_fitted(self):
        """Test that text is cut to the reason and type limits, with the fit warnings."""
        mapped = self._record(
            type=[{"text": "t" * 150}], reasonCode=[{"text": "r" * 250}]
        )
        assert len(mapped.data["visit_type"]) == 100
        assert len(mapped.data["reason"]) == 200
        assert mapped.warnings == [
            "visit reason truncated to 200 characters",
            "visit type truncated to 100 characters",
        ]

    def test_nothing_but_the_six_columns_is_written(self):
        """Test that practitioner, location, priority and class stay out of the data."""
        mapped = self._record(
            participant=[{"individual": {"display": NAME}}],
            location=[{"location": {"display": NAME}}],
            priority=_concept("urgent"),
            **{"class": {"code": "EMER", "display": "emergency"}},
        )
        assert set(mapped.data) == {
            "date",
            "visit_time",
            "reason",
            "visit_type",
            "duration_minutes",
            "notes",
        }
        assert NAME not in repr(mapped)

    def test_hash_matches_row(self):
        """Test that a row built from the mapped data hashes the same as the record."""
        mapped = self._record(
            period={
                "start": "2024-03-01T09:00:00-06:00",
                "end": "2024-03-01T09:30:00-06:00",
            },
            reasonCode=[_concept("Cough"), _concept("Fever")],
        )
        assert mapped.data["notes"] == "Reasons: Fever"
        row = Encounter(patient_id=1, **mapped.data)
        original = content_hash(mapped.hash_parts)
        assert content_hash(self.mapper.hash_parts_for_row(row)) == original
        for name, value in (
            ("reason", "Edited by hand"),
            ("visit_type", "Edited by hand"),
            ("visit_time", time(10, 0)),
            ("duration_minutes", 31),
            ("date", date(2024, 3, 2)),
        ):
            previous = getattr(row, name)
            setattr(row, name, value)
            assert content_hash(self.mapper.hash_parts_for_row(row)) != original, name
            setattr(row, name, previous)
        # Notes are written but not hashed
        row.notes = "Edited by hand"
        assert content_hash(self.mapper.hash_parts_for_row(row)) == original

    @pytest.mark.parametrize(
        "identifier, expected",
        [
            ([{"system": "urn:x", "value": "E1"}], True),
            (None, False),
            ([], False),
            ([{"value": "  "}], False),
            ([{"value": 5}], False),
            (["E1"], False),
        ],
        ids=["value", "missing", "empty", "blank", "number", "not-an-object"],
    )
    def test_has_identifier_needs_a_value(self, identifier, expected):
        """Test that only an identifier object with a non-blank text value counts."""
        overrides = {} if identifier is None else {"identifier": identifier}
        assert self._record(**overrides).has_identifier is expected

    def test_only_ccda_ids_can_be_made_up(self):
        """Test that the converter's made-up ids are known for C-CDA files and not for FHIR files."""
        from app.services.importers.ccda_importer import CcdaImporter
        from app.services.importers.fhir_bundle_importer import FhirBundleImporter
        from app.services.importers.service import SOURCES_WITH_MADE_UP_IDS

        assert CcdaImporter.SOURCE in SOURCES_WITH_MADE_UP_IDS
        assert FhirBundleImporter.SOURCE not in SOURCES_WITH_MADE_UP_IDS


def test_preserve_when_missing_is_the_start_time_and_duration():
    """Test that only the visit mapper leaves a stored start time and duration when the file has none."""
    assert EncounterMapper.preserve_when_missing == ("visit_time", "duration_minutes")
    assert ConditionMapper().preserve_when_missing == ()


def test_only_the_visit_mapper_keeps_different_ids_apart():
    """Test that only the visit mapper treats records with different ids as different records."""
    assert EncounterMapper.distinct_by_id is True
    for resource_type in resource_mapper_registry.supported_types():
        if resource_type == "Encounter":
            continue
        assert resource_mapper_registry.get_mapper(resource_type).distinct_by_id is False
