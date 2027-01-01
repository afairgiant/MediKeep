"""Reports, charts and exports show the same BMI as the app (#1482)."""

import asyncio
from datetime import date, datetime

import pytest

from app.crud.patient import patient as patient_crud
from app.models.models import Vitals
from app.schemas.patient import PatientCreate
from app.services.custom_report_service import CustomReportService
from app.services.export_service import ExportService
from app.services.trend_data_fetcher import TrendDataFetcher


@pytest.fixture
def patient(db_session, test_user):
    return patient_crud.create_for_user(
        db_session,
        user_id=test_user.id,
        patient_data=PatientCreate(
            first_name="Bmi",
            last_name="Outputs",
            birth_date=date(1980, 1, 1),
            gender="F",
            address="1 Scale St",
            height=70,
        ),
    )


@pytest.fixture
def weight_only(db_session, patient):
    reading = Vitals(
        patient_id=patient.id, recorded_date=datetime(2024, 1, 2, 12), weight=180.0
    )
    db_session.add(reading)
    db_session.commit()
    return reading


def test_trend_chart_plots_and_counts_the_reading(db_session, patient, weight_only):
    fetcher = TrendDataFetcher(db_session)
    day = date(2024, 1, 2)

    assert fetcher.fetch_vital_trend(patient.id, "bmi", day, day)["values"] == [25.8]
    assert fetcher.count_vital_records(patient.id, "bmi", day, day) == 1
    assert fetcher.count_vital_records(patient.id, "bmi", date(2024, 1, 3)) == 0
    available = fetcher.get_available_vital_types(patient.id)
    assert {v["vital_type"]: v["count"] for v in available} == {"weight": 1, "bmi": 1}


def test_report_record_has_the_bmi(db_session, patient, weight_only):
    [record] = asyncio.run(
        CustomReportService(db_session)._get_selected_records(
            patient.id, "vitals", [weight_only.id]
        )
    )

    assert record["bmi"] == 25.8
    assert record["height"] is None


@pytest.mark.parametrize("unit_system", ["imperial", "metric"])
def test_export_has_the_bmi(db_session, patient, weight_only, unit_system):
    [record] = ExportService(db_session)._export_vitals(
        patient, None, None, unit_system
    )

    assert record["bmi"] == 25.8
    assert record["height"] is None
    db_session.commit()
    db_session.refresh(weight_only)
    assert weight_only.bmi is None
