"""Stored times are UTC, responses say so, and calendar dates follow TZ (#1394)."""

import io
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import DateTime, text

from app.core.utils import datetime_utils
from app.models.models import Base, Vitals
from app.models.types import UtcDateTime
from app.schemas.custom_reports import DateRange
from app.services.custom_report_service import CustomReportService
from app.services.report_translations import get_translator
from app.services.trend_data_fetcher import TrendDataFetcher

# 22:18 UTC, entered with a New York offset
ENTERED = "2026-12-05T17:18:00-05:00"
INSTANT = datetime(2026, 12, 5, 22, 18, tzinfo=timezone.utc)

DEXCOM_CSV = (
    "Index,Timestamp (YYYY-MM-DDThh:mm:ss),Event Type,Glucose Value (mg/dL)\n"
    "1,2026-12-01T23:00:00,EGV,105\n"
)


@pytest.fixture
def chicago(monkeypatch):
    """A facility timezone away from UTC, as TZ would set it."""
    monkeypatch.setattr(
        datetime_utils, "FACILITY_TIMEZONE", ZoneInfo("America/Chicago")
    )


def _reading(db_session, patient_id, recorded_date):
    reading = Vitals(patient_id=patient_id, recorded_date=recorded_date, heart_rate=70)
    db_session.add(reading)
    db_session.commit()
    return reading


def test_every_datetime_column_is_utc():
    """A plain DateTime column would be sent to clients without a zone."""
    plain = [
        f"{table.name}.{column.name}"
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if isinstance(column.type, DateTime)
    ]
    assert plain == []
    assert isinstance(Vitals.__table__.columns["recorded_date"].type, UtcDateTime)


@pytest.mark.parametrize(
    "written",
    [
        datetime.fromisoformat(ENTERED),
        INSTANT,
        INSTANT.replace(tzinfo=None),
    ],
    ids=["offset", "utc", "naive_is_utc"],
)
def test_column_stores_utc_and_reads_aware(db_session, test_patient, written):
    reading = _reading(db_session, test_patient.id, written)

    stored = db_session.execute(
        text("SELECT recorded_date FROM vitals WHERE id = :id"), {"id": reading.id}
    ).scalar()
    assert stored.startswith("2026-12-05 22:18:00")
    db_session.expire_all()
    assert reading.recorded_date == INSTANT
    assert reading.recorded_date.utcoffset() == timedelta(0)
    # A bound with another offset is compared as the same instant
    later = INSTANT.astimezone(ZoneInfo("Asia/Tokyo")) + timedelta(minutes=1)
    assert db_session.query(Vitals).filter(Vitals.recorded_date < later).count() == 1


def test_vitals_responses_carry_a_zone(
    client, user_with_patient, authenticated_headers
):
    patient_id = user_with_patient["patient"].id

    created = client.post(
        "/api/v1/vitals/",
        json={"patient_id": patient_id, "recorded_date": ENTERED, "heart_rate": 70},
        headers=authenticated_headers,
    ).json()
    listed = client.get(
        f"/api/v1/vitals/patient/{patient_id}", headers=authenticated_headers
    ).json()

    for reading in (created, listed[0]):
        assert reading["recorded_date"] == "2026-12-05T22:18:00Z"
        assert reading["created_at"].endswith("Z")


def test_imported_device_times_are_facility_times(
    client, db_session, user_with_patient, authenticated_headers, chicago
):
    base = f"/api/v1/vitals/patient/{user_with_patient['patient'].id}/import"

    def upload(action):
        response = client.post(
            f"{base}/{action}",
            data={"device_key": "dexcom_clarity"},
            files={"file": ("d.csv", io.BytesIO(DEXCOM_CSV.encode()), "text/csv")},
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        return response.json()

    assert upload("execute")["imported_count"] == 1
    # 23:00 in Chicago is 05:00 UTC on the next day
    assert db_session.query(Vitals).one().recorded_date == datetime(
        2026, 12, 2, 5, 0, tzinfo=timezone.utc
    )
    assert upload("preview")["duplicate_count"] == 1

    deleted = client.delete(
        f"{base}/dexcom_clarity/date/2026-12-01", headers=authenticated_headers
    )
    assert deleted.json()["deleted_count"] == 1


def test_reports_date_a_reading_in_the_facility_zone(db_session, test_patient, chicago):
    # 21:00 on December 1 in Chicago, already December 2 in UTC
    _reading(db_session, test_patient.id, datetime(2026, 12, 2, 3, 0))
    service = CustomReportService(db_session)
    fetcher = TrendDataFetcher(db_session)
    day, next_day = date(2026, 12, 1), date(2026, 12, 2)

    for wanted, expected in ((day, 1), (next_day, 0)):
        date_range = DateRange(start_date=wanted, end_date=wanted)
        records = db_session.query(Vitals).all()
        in_python = service._apply_report_filters(records, "vitals", date_range, None)
        in_sql = service._apply_date_filter_sql(
            db_session.query(Vitals), Vitals, "vitals", date_range
        )
        trend = fetcher.fetch_vital_trend(test_patient.id, "heart_rate", wanted, wanted)

        assert len(in_python) == expected
        assert in_sql.count() == expected
        assert len(trend["dates"]) == expected

    trend = fetcher.fetch_vital_trend(test_patient.id, "heart_rate")
    # Charts plot facility wall time: an aware value would be drawn in UTC
    assert trend["dates"] == [datetime(2026, 12, 1, 21, 0)]
    assert get_translator().format_date("2026-12-02T03:00:00+00:00") == "12/01/2026"
    # A date-only value has no instant to convert
    assert get_translator().format_date("2026-12-02") == "12/02/2026"
