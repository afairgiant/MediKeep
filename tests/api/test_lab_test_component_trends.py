"""
Tests for the lab test component trends endpoint.

Regression coverage for GitHub issue #916: trend lookups for test names
containing non-ASCII characters (e.g. Chinese, Thai, Cyrillic) were rejected
by an overly strict search-query validator.
"""

import pytest
from datetime import date
from types import SimpleNamespace
from sqlalchemy.orm import Session

from app.crud.patient import patient as patient_crud
from app.schemas.patient import PatientCreate
from app.api.v1.endpoints.lab_test_component import resolve_series_result_type
from tests.utils.user import create_random_user, create_user_token_headers


class TestLabTestComponentTrendsAPI:
    """Test the /lab-test-components/patient/{id}/trends endpoint."""

    @pytest.fixture
    def user_with_patient(self, db_session: Session):
        user_data = create_random_user(db_session)
        patient_data = PatientCreate(
            first_name="Jane",
            last_name="Trends",
            birth_date=date(1985, 6, 15),
            gender="F",
            address="456 Lab Ave",
        )
        patient = patient_crud.create_for_user(
            db_session, user_id=user_data["user"].id, patient_data=patient_data
        )
        user_data["user"].active_patient_id = patient.id
        db_session.commit()
        db_session.refresh(user_data["user"])
        return {**user_data, "patient": patient}

    @pytest.fixture
    def authenticated_headers(self, user_with_patient):
        return create_user_token_headers(user_with_patient["user"].username)

    def _create_component(self, client, headers, patient_id, test_name):
        lr_resp = client.post(
            "/api/v1/lab-results/",
            json={
                "patient_id": patient_id,
                "test_name": "Panel",
                "status": "completed",
                "completed_date": "2024-06-01",
            },
            headers=headers,
        )
        assert lr_resp.status_code == 201
        lab_result_id = lr_resp.json()["id"]

        bulk_resp = client.post(
            f"/api/v1/lab-test-components/lab-result/{lab_result_id}/components/bulk",
            json={
                "lab_result_id": lab_result_id,
                "components": [
                    {
                        "test_name": test_name,
                        "value": 170.0,
                        "unit": "cm",
                        "status": "normal",
                        "lab_result_id": lab_result_id,
                        "result_type": "quantitative",
                    }
                ],
            },
            headers=headers,
        )
        assert bulk_resp.status_code == 201
        return lab_result_id

    def test_trends_accepts_chinese_test_name(
        self, client, user_with_patient, authenticated_headers
    ):
        """Trend lookup for a test name in Chinese should succeed (issue #916)."""
        patient_id = user_with_patient["patient"].id
        test_name = "身高"  # "height" in Chinese

        self._create_component(client, authenticated_headers, patient_id, test_name)

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/trends",
            params={"test_name": test_name},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["test_name"] == test_name
        assert len(data["data_points"]) == 1

    @pytest.mark.parametrize(
        "malicious_query",
        [
            "'; DROP TABLE lab_test_components; --",
            "<script>alert(1)</script>",
            "test\x00name",
        ],
    )
    def test_trends_rejects_injection_style_characters(
        self, client, user_with_patient, authenticated_headers, malicious_query
    ):
        """Search-input validation still blocks control/quote/angle-bracket characters."""
        patient_id = user_with_patient["patient"].id

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/trends",
            params={"test_name": malicious_query},
            headers=authenticated_headers,
        )

        assert response.status_code == 400


class TestLegacyLabResultsInComponentEndpoints:
    """Regression coverage for #1014: component-less "legacy" LabResults (a
    result value stored directly on the lab_results row, with no
    LabTestComponent children) must appear in the /all and /trends
    endpoints alongside real components, marked with is_legacy=True."""

    @pytest.fixture
    def user_with_patient(self, db_session: Session):
        user_data = create_random_user(db_session)
        patient_data = PatientCreate(
            first_name="Lee",
            last_name="Gacy",
            birth_date=date(1985, 6, 15),
            gender="F",
            address="789 Legacy Ln",
        )
        patient = patient_crud.create_for_user(
            db_session, user_id=user_data["user"].id, patient_data=patient_data
        )
        user_data["user"].active_patient_id = patient.id
        db_session.commit()
        db_session.refresh(user_data["user"])
        return {**user_data, "patient": patient}

    @pytest.fixture
    def authenticated_headers(self, user_with_patient):
        return create_user_token_headers(user_with_patient["user"].username)

    def _create_legacy_result(
        self, client, headers, patient_id, test_name, value, unit="ng/mL"
    ):
        resp = client.post(
            "/api/v1/lab-results/",
            json={
                "patient_id": patient_id,
                "test_name": test_name,
                "status": "completed",
                "completed_date": "2024-06-01",
                "value": value,
                "unit": unit,
            },
            headers=headers,
        )
        assert resp.status_code == 201
        return resp.json()["id"]

    def _create_legacy_status_only_result(
        self, client, headers, patient_id, test_name, labs_result
    ):
        resp = client.post(
            "/api/v1/lab-results/",
            json={
                "patient_id": patient_id,
                "test_name": test_name,
                "status": "completed",
                "completed_date": "2024-06-01",
                "labs_result": labs_result,
            },
            headers=headers,
        )
        assert resp.status_code == 201
        return resp.json()["id"]

    def _create_linked_a1c_component(
        self, client, headers, patient_id, completed_date, value
    ):
        """A "Hemoglobin A1c" component linked to the library entry of that name."""
        order = client.post(
            "/api/v1/lab-results/",
            json={
                "patient_id": patient_id,
                "test_name": "Panel",
                "status": "completed",
                "completed_date": completed_date,
            },
            headers=headers,
        )
        assert order.status_code == 201
        order_id = order.json()["id"]
        bulk = client.post(
            f"/api/v1/lab-test-components/lab-result/{order_id}/components/bulk",
            json={
                "lab_result_id": order_id,
                "components": [
                    {
                        "test_name": "Hemoglobin A1c",
                        "canonical_test_name": "Hemoglobin A1c",
                        "value": value,
                        "unit": "%",
                        "status": "normal",
                        "lab_result_id": order_id,
                        "result_type": "quantitative",
                    }
                ],
            },
            headers=headers,
        )
        assert bulk.status_code == 201

    def test_all_endpoint_includes_legacy_result(
        self, client, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        lab_result_id = self._create_legacy_result(
            client, authenticated_headers, patient_id, "Ferritin", 50.0
        )

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/all",
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        entry = next(e for e in data if e["lab_result_id"] == lab_result_id)
        assert entry["is_legacy"] is True
        assert entry["value"] == 50.0
        assert entry["test_name"] == "Ferritin"

    def test_trends_endpoint_includes_legacy_result(
        self, client, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        self._create_legacy_result(
            client, authenticated_headers, patient_id, "Ferritin", 50.0
        )

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/trends",
            params={"test_name": "Ferritin"},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert len(data["data_points"]) == 1
        assert data["data_points"][0]["value"] == 50.0
        # Regression (#1025 follow-up): a legacy point WITH a value is still
        # result_type "quantitative", not "status_only" - is_legacy is the
        # only field that distinguishes it from a real component, and it's
        # what the frontend trend panel keys Edit/Delete routing on.
        assert data["data_points"][0]["result_type"] == "quantitative"
        assert data["data_points"][0]["is_legacy"] is True

    def test_trends_endpoint_includes_legacy_result_recorded_under_a_variant_name(
        self, client, user_with_patient, authenticated_headers
    ):
        """Regression (#1425): a legacy "A1C" belongs to the "Hemoglobin A1c" trend
        of linked components, and is listed under that same name by /all."""
        patient_id = user_with_patient["patient"].id
        self._create_linked_a1c_component(
            client, authenticated_headers, patient_id, "2024-06-01", 5.5
        )
        legacy_id = self._create_legacy_result(
            client, authenticated_headers, patient_id, "A1C", 6.1, unit="%"
        )

        listed = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/all",
            headers=authenticated_headers,
        ).json()
        legacy_entry = next(e for e in listed if e["lab_result_id"] == legacy_id)
        assert legacy_entry["canonical_test_name"] == "Hemoglobin A1c"

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/trends",
            params={"test_name": legacy_entry["canonical_test_name"], "unit": "%"},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        points = response.json()["data_points"]
        assert sorted(p["value"] for p in points) == [5.5, 6.1]
        assert [p["is_legacy"] for p in points if p["value"] == 6.1] == [True]

    def test_status_only_legacy_variant_does_not_change_a_numeric_trend(
        self, client, user_with_patient, authenticated_headers
    ):
        """An older status-only legacy "A1C" (no value) now shares the merged-units
        trend of the numeric "Hemoglobin A1c" components: the series stays
        quantitative and its statistics come from the numeric points only."""
        patient_id = user_with_patient["patient"].id
        self._create_linked_a1c_component(
            client, authenticated_headers, patient_id, "2024-07-01", 5.5
        )
        self._create_legacy_status_only_result(
            client, authenticated_headers, patient_id, "A1C", "abnormal"
        )

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/trends",
            params={"test_name": "Hemoglobin A1c"},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["result_type"] == "quantitative"
        assert [p["value"] for p in data["data_points"]] == [5.5, None]
        stats = data["statistics"]
        assert (stats["average"], stats["min"], stats["max"]) == (5.5, 5.5, 5.5)

    def test_unit_trend_keeps_its_unit_when_the_newest_point_has_none(
        self, client, user_with_patient, authenticated_headers
    ):
        """A legacy result without a unit joins the trend of its test's unit, and may
        be its newest point. The series unit must not become empty because of it, and
        the point's own recorded unit stays as recorded."""
        patient_id = user_with_patient["patient"].id
        self._create_linked_a1c_component(
            client, authenticated_headers, patient_id, "2024-01-01", 5.5
        )
        self._create_legacy_result(
            client, authenticated_headers, patient_id, "A1C", 6.1, unit=None
        )

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/trends",
            params={"test_name": "Hemoglobin A1c", "unit": "%"},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["unit"] == "%"
        newest = data["data_points"][0]
        assert (newest["value"], newest["unit"], newest["is_legacy"]) == (
            6.1,
            None,
            True,
        )

    def test_newest_status_only_legacy_result_keeps_a_numeric_series_numeric(
        self, client, user_with_patient, authenticated_headers
    ):
        """The type the chart is chosen by must agree with the statistics beside it:
        a series with numeric points is quantitative even when its newest point is a
        status-only legacy result."""
        patient_id = user_with_patient["patient"].id
        self._create_linked_a1c_component(
            client, authenticated_headers, patient_id, "2024-01-01", 5.5
        )
        self._create_legacy_status_only_result(
            client, authenticated_headers, patient_id, "A1C", "abnormal"
        )

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/trends",
            params={"test_name": "Hemoglobin A1c"},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert [p["value"] for p in data["data_points"]] == [None, 5.5]
        assert data["result_type"] == "quantitative"
        assert data["statistics"]["average"] == 5.5

    def test_date_ranged_trend_includes_result_without_completed_date(
        self, client, user_with_patient, authenticated_headers
    ):
        """Regression (#1376): without a completed date, a result is dated by when it
        was saved, which used to be empty, so any date range dropped it."""
        patient_id = user_with_patient["patient"].id
        resp = client.post(
            "/api/v1/lab-results/",
            json={
                "patient_id": patient_id,
                "test_name": "Ferritin",
                "status": "in-progress",
                "value": 50.0,
                "unit": "ng/mL",
            },
            headers=authenticated_headers,
        )
        assert resp.status_code == 201

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/trends",
            params={"test_name": "Ferritin", "date_from": "2000-01-01"},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data_points = response.json()["data_points"]
        assert len(data_points) == 1
        assert data_points[0]["created_at"] is not None

    def test_all_endpoint_includes_status_only_legacy_result(
        self, client, user_with_patient, authenticated_headers
    ):
        """A legacy LabResult with no value but a normal/abnormal interpretation
        (#1025 gap) must still appear in Test Result mode, tagged status_only."""
        patient_id = user_with_patient["patient"].id
        lab_result_id = self._create_legacy_status_only_result(
            client, authenticated_headers, patient_id, "A1C", "abnormal"
        )

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/all",
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        entry = next(e for e in data if e["lab_result_id"] == lab_result_id)
        assert entry["is_legacy"] is True
        assert entry["value"] is None
        assert entry["status"] == "abnormal"
        assert entry["result_type"] == "status_only"
        assert entry["test_name"] == "A1C"

    def test_trends_endpoint_includes_status_only_legacy_result(
        self, client, user_with_patient, authenticated_headers
    ):
        patient_id = user_with_patient["patient"].id
        self._create_legacy_status_only_result(
            client, authenticated_headers, patient_id, "A1C", "abnormal"
        )
        self._create_legacy_status_only_result(
            client, authenticated_headers, patient_id, "A1C", "normal"
        )

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/trends",
            params={"test_name": "A1C"},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["result_type"] == "status_only"
        assert all(p["is_legacy"] is True for p in data["data_points"])
        assert len(data["data_points"]) == 2
        assert all(p["value"] is None for p in data["data_points"])
        assert data["statistics"]["normal_count"] == 1
        assert data["statistics"]["abnormal_count"] == 1
        assert data["statistics"]["qualitative_summary"] == {
            "abnormal": 1,
            "normal": 1,
        }

    def test_legacy_result_with_no_value_and_no_interpretation_still_excluded(
        self, client, user_with_patient, authenticated_headers
    ):
        """A legacy LabResult with neither a value nor an interpretation has
        nothing to show and must remain excluded (pre-#1025-followup behavior)."""
        patient_id = user_with_patient["patient"].id
        resp = client.post(
            "/api/v1/lab-results/",
            json={
                "patient_id": patient_id,
                "test_name": "Pending Test",
                "status": "ordered",
            },
            headers=authenticated_headers,
        )
        assert resp.status_code == 201

        response = client.get(
            f"/api/v1/lab-test-components/patient/{patient_id}/all",
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert all(e["test_name"] != "Pending Test" for e in data)


@pytest.mark.parametrize(
    "types, expected",
    [
        (["quantitative"], "quantitative"),
        ([None], "quantitative"),
        (["status_only", "status_only"], "status_only"),
        (["qualitative", "qualitative"], "qualitative"),
        (["status_only", "quantitative"], "quantitative"),
        (["quantitative", "status_only"], "quantitative"),
        (["status_only", "qualitative"], "status_only"),
        (["qualitative", "status_only"], "qualitative"),
    ],
)
def test_resolve_series_result_type(types, expected):
    """Points are newest first. A series is quantitative when any point is, as
    calculate_trend_statistics treats it; otherwise the newest point decides."""
    components = [SimpleNamespace(result_type=t) for t in types]

    assert resolve_series_result_type(components) == expected
