"""Vitals through the generic /admin/models/ routes."""

from datetime import datetime

import pytest

from app.models.models import Vitals

BASE = "/api/v1/admin/models/vitals"


@pytest.fixture
def reading(db_session, test_patient):
    record = Vitals(
        patient_id=test_patient.id,
        recorded_date=datetime(2026, 1, 15, 9, 0, 0),
        weight=150.0,
        height=68.0,
    )
    db_session.add(record)
    db_session.commit()
    db_session.refresh(record)
    return record


class TestVitalsAdmin:
    def test_update_with_form_strings_derives_bmi(
        self, admin_client, db_session, reading
    ):
        response = admin_client.put(
            f"{BASE}/{reading.id}", json={"weight": "180", "height": 68.0, "bmi": 99}
        )

        assert response.status_code == 200
        db_session.refresh(reading)
        assert reading.weight == 180.0
        assert reading.bmi == 27.4

    def test_update_rejects_non_numeric_weight(self, admin_client, db_session, reading):
        response = admin_client.put(f"{BASE}/{reading.id}", json={"weight": "heavy"})

        assert 400 <= response.status_code < 500
        db_session.refresh(reading)
        assert reading.weight == 150.0

    def test_update_keeps_legacy_glucose_context(
        self, admin_client, db_session, reading
    ):
        reading.glucose_context = "Post-Lunch"
        db_session.commit()

        response = admin_client.put(
            f"{BASE}/{reading.id}",
            json={"weight": "180", "glucose_context": "Post-Lunch"},
        )

        assert response.status_code == 200
        db_session.refresh(reading)
        assert reading.weight == 180.0
        assert reading.glucose_context == "Post-Lunch"
