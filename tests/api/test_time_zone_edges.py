"""Edge cases of the facility-zone date handling (#1394)."""

from datetime import date, datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.api.activity_logging import get_entity_description
from app.core.utils import datetime_utils
from app.crud.lab_test_component import lab_test_component as component_crud
from app.crud.vitals import vitals as vitals_crud
from app.api.v1.admin.models import get_model_metadata
from app.models.models import ActivityLog, LabResult, LabTestComponent, Patient, Vitals
from app.services.file_management_service import _deleted_at_instant, _deleted_at_text
from app.services.trend_data_fetcher import TrendDataFetcher
from app.services.vitals_parsers.dexcom_parser import DexcomParser


@pytest.fixture
def facility_zone(monkeypatch):
    def use(name):
        monkeypatch.setattr(datetime_utils, "FACILITY_TIMEZONE", ZoneInfo(name))

    return use


def _vitals(db_session, patient_id, recorded_date, **values):
    reading = Vitals(patient_id=patient_id, recorded_date=recorded_date, **values)
    db_session.add(reading)
    db_session.commit()
    return reading


def test_activity_description_names_a_reading_by_facility_time(facility_zone):
    facility_zone("America/Chicago")
    reading = SimpleNamespace(
        recorded_date=datetime(2026, 1, 2, 2, 0, tzinfo=timezone.utc)
    )

    description = get_entity_description(reading, "vitals", "created")

    # 02:00 UTC on January 2 is still January 1 in Chicago
    assert "2026-01-01 20:00:00" in description
    assert "+00:00" not in description


def test_delete_imported_day_takes_an_unpadded_date(
    db_session, test_patient, facility_zone
):
    facility_zone("America/Chicago")
    _vitals(
        db_session,
        test_patient.id,
        datetime(2026, 1, 5, 18, 0, tzinfo=timezone.utc),
        blood_glucose=100,
        import_source="dexcom_clarity",
    )

    deleted = vitals_crud.bulk_delete_by_import(
        db_session,
        patient_id=test_patient.id,
        import_source="dexcom_clarity",
        date_str="2026-1-5",
    )

    assert deleted == 1


def test_trend_range_accepts_the_ends_of_the_calendar(
    db_session, test_patient, facility_zone
):
    facility_zone("Pacific/Auckland")
    _vitals(
        db_session,
        test_patient.id,
        datetime(2026, 1, 5, 18, 0, tzinfo=timezone.utc),
        heart_rate=70,
    )

    trend = TrendDataFetcher(db_session).fetch_vital_trend(
        test_patient.id, "heart_rate", date.min, date.max
    )

    assert trend["values"] == [70]


@pytest.mark.parametrize(
    ("timestamp", "expected_utc"),
    [
        # Clocks go back at 02:00 on 2020-11-01: 01:30 happens twice, read as the later
        ("2020-11-01T01:30:00", datetime(2020, 11, 1, 9, 30, tzinfo=timezone.utc)),
        # Clocks go forward at 02:00 on 2020-03-08: 02:30 does not exist
        ("2020-03-08T02:30:00", datetime(2020, 3, 8, 10, 30, tzinfo=timezone.utc)),
        ("2020-06-01T12:00:00", datetime(2020, 6, 1, 19, 0, tzinfo=timezone.utc)),
    ],
    ids=["repeated_hour", "skipped_hour", "ordinary"],
)
def test_device_times_match_how_the_upgrade_reads_them(
    facility_zone, timestamp, expected_utc
):
    facility_zone("America/Los_Angeles")

    assert DexcomParser()._parse_timestamp(timestamp) == expected_utc


def test_trash_entries_sort_by_instant_across_old_and_new_metadata(facility_zone):
    facility_zone("Asia/Tokyo")
    entries = [
        # Written before #1394: local time, no offset. This is 01:00 UTC.
        {"deleted_at": "2026-12-15T10:00:00"},
        {"deleted_at": "2026-12-15T01:01:00+00:00"},
        {"deleted_at": "Unknown"},
    ]

    ordered = sorted(entries, key=_deleted_at_instant, reverse=True)

    assert [e["deleted_at"] for e in ordered] == [
        "2026-12-15T01:01:00+00:00",
        "2026-12-15T10:00:00",
        "Unknown",
    ]


def test_undated_lab_component_is_placed_by_its_facility_day(
    db_session, test_patient, facility_zone
):
    facility_zone("America/Los_Angeles")
    lab = LabResult(patient_id=test_patient.id, test_name="Panel", status="completed")
    db_session.add(lab)
    db_session.flush()
    # 01:00 UTC on December 1 is still November 30 in Los Angeles
    db_session.add(
        LabTestComponent(
            lab_result_id=lab.id,
            test_name="Glucose",
            value=95,
            unit="mg/dL",
            created_at=datetime(2026, 12, 1, 1, 0, tzinfo=timezone.utc),
        )
    )
    db_session.commit()

    def count(date_from, date_to):
        return len(
            component_crud.get_by_patient_and_test_name(
                db_session,
                patient_id=test_patient.id,
                test_name="Glucose",
                date_from=date_from,
                date_to=date_to,
            )
        )

    assert count(date(2026, 11, 30), date(2026, 11, 30)) == 1
    assert count(date(2026, 12, 1), date(2026, 12, 1)) == 0


def test_trash_listing_gives_every_deletion_time_a_zone(facility_zone):
    facility_zone("Asia/Tokyo")

    # Written before #1394: local time with no offset, so it is 01:00 UTC
    assert _deleted_at_text({"deleted_at": "2026-12-15T10:00:00"}) == (
        "2026-12-15T01:00:00+00:00"
    )
    assert _deleted_at_text({"deleted_at": "2026-12-15T01:00:00+00:00"}) == (
        "2026-12-15T01:00:00+00:00"
    )
    assert _deleted_at_text({"deleted_at": "garbage"}) == "Unknown"
    assert _deleted_at_text({}) == "Unknown"


def test_admin_model_viewer_tells_date_times_from_dates():
    # "DATETIME" contains "DATE", so the check for dates used to claim both
    def field_types(model):
        return {f.name: f.type for f in get_model_metadata(model).fields}

    assert field_types(ActivityLog)["timestamp"] == "datetime"
    assert field_types(Patient)["created_at"] == "datetime"
    assert field_types(Patient)["birth_date"] == "date"


def test_reading_at_the_start_of_the_calendar_can_be_saved_and_read(
    authenticated_client, test_patient, facility_zone
):
    facility_zone("America/Chicago")
    timestamp = "0001-01-01T02:00:00Z"
    reading = {"patient_id": test_patient.id, "recorded_date": timestamp}

    saved = authenticated_client.post(
        "/api/v1/vitals/", json={**reading, "weight": 180.0}
    )
    assert saved.status_code == 200
    # Also dated off the calendar, so the lookup reads its date as a candidate
    with_height = authenticated_client.post(
        "/api/v1/vitals/", json={**reading, "height": 70.0}
    )
    assert with_height.status_code == 200

    detail = authenticated_client.get(f"/api/v1/vitals/{saved.json()['id']}")
    listed = authenticated_client.get(f"/api/v1/vitals/patient/{test_patient.id}")

    assert detail.status_code == 200
    assert detail.json()["bmi_height"] == 70.0
    assert listed.status_code == 200
    assert len(listed.json()) == 2


def test_stored_reading_at_the_end_of_the_calendar_can_be_read(
    authenticated_client, db_session, test_patient, facility_zone
):
    """No reading can be dated in the future now, but an older one may be stored."""
    facility_zone("Pacific/Auckland")
    taken = datetime(9999, 12, 31, 22, tzinfo=timezone.utc)
    weighed = Vitals(patient_id=test_patient.id, recorded_date=taken, weight=180.0)
    measured = Vitals(patient_id=test_patient.id, recorded_date=taken, height=70.0)
    db_session.add_all([weighed, measured])
    db_session.commit()

    detail = authenticated_client.get(f"/api/v1/vitals/{weighed.id}")
    listed = authenticated_client.get(f"/api/v1/vitals/patient/{test_patient.id}")

    assert detail.status_code == 200
    assert detail.json()["bmi_height"] == 70.0
    assert listed.status_code == 200
    assert len(listed.json()) == 2
