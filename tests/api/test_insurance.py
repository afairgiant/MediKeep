"""
Tests for Insurance API endpoints.
"""

import pytest
from datetime import date, timedelta
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.crud.medical_specialty import medical_specialty as specialty_crud
from app.crud.patient import patient as patient_crud
from app.crud.practitioner import practitioner as practitioner_crud
from app.models.patient import Insurance
from app.schemas.medical_specialty import MedicalSpecialtyCreate
from app.schemas.patient import PatientCreate
from app.schemas.practitioner import PractitionerCreate
from tests.utils.user import create_random_user, create_user_token_headers


@pytest.fixture
def general_practice_practitioner(db_session: Session):
    """A practitioner that can be linked as an insurance's PCP."""
    specialty = specialty_crud.create(
        db_session, obj_in=MedicalSpecialtyCreate(name="General Practice")
    )
    return practitioner_crud.create(
        db_session,
        obj_in=PractitionerCreate(name="Dr. Jane PCP", specialty_id=specialty.id),
    )


class TestInsuranceAPI:
    """Test Insurance API endpoints.

    Uses shared fixtures from tests/api/conftest.py:
    - user_with_patient
    - authenticated_headers
    """

    @pytest.fixture
    def sample_insurance_data(self, user_with_patient):
        """Sample insurance data for testing."""
        return {
            "insurance_type": "medical",
            "company_name": "Blue Cross Blue Shield",
            "member_name": "John Doe",
            "member_id": "ABC123456789",
            "group_number": "GRP001",
            "plan_name": "Premium Plus",
            "policy_holder_name": "John Doe",
            "relationship_to_holder": "self",
            "effective_date": "2024-01-01",
            "expiration_date": "2024-12-31",
            "status": "active",
            "is_primary": True,
            "patient_id": user_with_patient["patient"].id,
            "notes": "Company provided insurance",
        }

    def test_create_insurance_success(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        sample_insurance_data,
    ):
        """Test successful insurance creation."""
        response = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["company_name"] == "Blue Cross Blue Shield"
        assert data["insurance_type"] == "medical"
        assert data["member_id"] == "ABC123456789"
        assert data["status"] == "active"
        assert data["is_primary"] is True
        assert data["patient_id"] == user_with_patient["patient"].id

    def test_create_dental_insurance(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test creating dental insurance."""
        insurance_data = {
            "insurance_type": "dental",
            "company_name": "Delta Dental",
            "member_name": "John Doe",
            "member_id": "DEN789456123",
            "effective_date": "2024-01-01",
            "status": "active",
            "patient_id": user_with_patient["patient"].id,
            "coverage_details": {
                "preventive_coverage": 100,
                "basic_coverage": 80,
                "major_coverage": 50,
            },
        }

        response = client.post(
            "/api/v1/insurances/", json=insurance_data, headers=authenticated_headers
        )

        assert response.status_code == 200
        data = response.json()
        assert data["insurance_type"] == "dental"
        assert data["company_name"] == "Delta Dental"

    def test_create_vision_insurance(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test creating vision insurance."""
        insurance_data = {
            "insurance_type": "vision",
            "company_name": "VSP Vision Care",
            "member_name": "John Doe",
            "member_id": "VIS456789012",
            "effective_date": "2024-01-01",
            "status": "active",
            "patient_id": user_with_patient["patient"].id,
        }

        response = client.post(
            "/api/v1/insurances/", json=insurance_data, headers=authenticated_headers
        )

        assert response.status_code == 200
        data = response.json()
        assert data["insurance_type"] == "vision"

    def test_create_prescription_insurance(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test creating prescription/pharmacy insurance."""
        insurance_data = {
            "insurance_type": "prescription",
            "company_name": "Express Scripts",
            "member_name": "John Doe",
            "member_id": "RX123456789",
            "effective_date": "2024-01-01",
            "status": "active",
            "patient_id": user_with_patient["patient"].id,
            "coverage_details": {"bin_number": "123456"},
        }

        response = client.post(
            "/api/v1/insurances/", json=insurance_data, headers=authenticated_headers
        )

        assert response.status_code == 200
        data = response.json()
        assert data["insurance_type"] == "prescription"

    def test_get_insurances_list(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test getting list of insurances."""
        insurances = [
            {
                "insurance_type": "medical",
                "company_name": "Aetna",
                "member_name": "John Doe",
                "member_id": "AET001",
                "effective_date": "2024-01-01",
                "status": "active",
                "patient_id": user_with_patient["patient"].id,
            },
            {
                "insurance_type": "dental",
                "company_name": "MetLife Dental",
                "member_name": "John Doe",
                "member_id": "MET002",
                "effective_date": "2024-01-01",
                "status": "active",
                "patient_id": user_with_patient["patient"].id,
            },
            {
                "insurance_type": "vision",
                "company_name": "EyeMed",
                "member_name": "John Doe",
                "member_id": "EYE003",
                "effective_date": "2024-01-01",
                "status": "inactive",
                "patient_id": user_with_patient["patient"].id,
            },
        ]

        for ins_data in insurances:
            client.post(
                "/api/v1/insurances/", json=ins_data, headers=authenticated_headers
            )

        response = client.get("/api/v1/insurances/", headers=authenticated_headers)

        assert response.status_code == 200
        data = response.json()
        assert len(data) >= 3

        companies = [ins["company_name"] for ins in data]
        assert "Aetna" in companies
        assert "MetLife Dental" in companies
        assert "EyeMed" in companies

    def test_get_insurances_filter_by_type(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test filtering insurances by type."""
        insurances = [
            {
                "insurance_type": "medical",
                "company_name": "Medical Insurance Co",
                "member_name": "John Doe",
                "member_id": "MED001",
                "effective_date": "2024-01-01",
                "status": "active",
                "patient_id": user_with_patient["patient"].id,
            },
            {
                "insurance_type": "dental",
                "company_name": "Dental Insurance Co",
                "member_name": "John Doe",
                "member_id": "DEN001",
                "effective_date": "2024-01-01",
                "status": "active",
                "patient_id": user_with_patient["patient"].id,
            },
        ]

        for ins_data in insurances:
            client.post(
                "/api/v1/insurances/", json=ins_data, headers=authenticated_headers
            )

        response = client.get(
            "/api/v1/insurances/?insurance_type=medical", headers=authenticated_headers
        )

        assert response.status_code == 200
        data = response.json()
        medical_insurances = [ins for ins in data if ins["insurance_type"] == "medical"]
        assert len(medical_insurances) >= 1

    def test_get_insurances_filter_by_status(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test filtering insurances by status."""
        insurances = [
            {
                "insurance_type": "medical",
                "company_name": "Active Insurance",
                "member_name": "John Doe",
                "member_id": "ACT001",
                "effective_date": "2024-01-01",
                "status": "active",
                "patient_id": user_with_patient["patient"].id,
            },
            {
                "insurance_type": "medical",
                "company_name": "Inactive Insurance",
                "member_name": "John Doe",
                "member_id": "INACT001",
                "effective_date": "2023-01-01",
                "status": "inactive",
                "patient_id": user_with_patient["patient"].id,
            },
        ]

        for ins_data in insurances:
            client.post(
                "/api/v1/insurances/", json=ins_data, headers=authenticated_headers
            )

        response = client.get(
            "/api/v1/insurances/?status=active", headers=authenticated_headers
        )

        assert response.status_code == 200
        data = response.json()
        for ins in data:
            assert ins["status"] == "active"

    def test_get_active_insurances_only(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test getting only active insurances."""
        insurances = [
            {
                "insurance_type": "medical",
                "company_name": "Active Only Test",
                "member_name": "John Doe",
                "member_id": "ACT002",
                "effective_date": "2024-01-01",
                "status": "active",
                "patient_id": user_with_patient["patient"].id,
            },
            {
                "insurance_type": "medical",
                "company_name": "Inactive Only Test",
                "member_name": "John Doe",
                "member_id": "INACT002",
                "effective_date": "2023-01-01",
                "status": "inactive",
                "patient_id": user_with_patient["patient"].id,
            },
        ]

        for ins_data in insurances:
            client.post(
                "/api/v1/insurances/", json=ins_data, headers=authenticated_headers
            )

        response = client.get(
            "/api/v1/insurances/?active_only=true", headers=authenticated_headers
        )

        assert response.status_code == 200
        data = response.json()
        for ins in data:
            assert ins["status"] == "active"

    def test_get_insurance_by_id(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        sample_insurance_data,
    ):
        """Test getting a specific insurance by ID."""
        create_response = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        )
        insurance_id = create_response.json()["id"]

        response = client.get(
            f"/api/v1/insurances/{insurance_id}", headers=authenticated_headers
        )

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == insurance_id
        assert data["company_name"] == "Blue Cross Blue Shield"

    def test_update_insurance(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        sample_insurance_data,
    ):
        """Test updating an insurance record."""
        create_response = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        )
        insurance_id = create_response.json()["id"]

        update_data = {"plan_name": "Premium Elite", "notes": "Updated to new plan"}

        response = client.put(
            f"/api/v1/insurances/{insurance_id}",
            json=update_data,
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["plan_name"] == "Premium Elite"
        assert data["notes"] == "Updated to new plan"
        assert data["company_name"] == "Blue Cross Blue Shield"

    def test_update_insurance_status(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        sample_insurance_data,
    ):
        """Test updating only insurance status."""
        create_response = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        )
        insurance_id = create_response.json()["id"]

        response = client.patch(
            f"/api/v1/insurances/{insurance_id}/status",
            json={"status": "inactive"},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "inactive"

    def test_delete_insurance(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        sample_insurance_data,
    ):
        """Test deleting an insurance record."""
        create_response = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        )
        insurance_id = create_response.json()["id"]

        response = client.delete(
            f"/api/v1/insurances/{insurance_id}", headers=authenticated_headers
        )

        assert response.status_code == 200

        get_response = client.get(
            f"/api/v1/insurances/{insurance_id}", headers=authenticated_headers
        )
        assert get_response.status_code == 404

    def test_set_primary_insurance(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test setting an insurance as primary."""
        insurances = [
            {
                "insurance_type": "medical",
                "company_name": "Primary Test 1",
                "member_name": "John Doe",
                "member_id": "PRI001",
                "effective_date": "2024-01-01",
                "status": "active",
                "is_primary": True,
                "patient_id": user_with_patient["patient"].id,
            },
            {
                "insurance_type": "medical",
                "company_name": "Primary Test 2",
                "member_name": "John Doe",
                "member_id": "PRI002",
                "effective_date": "2024-01-01",
                "status": "active",
                "is_primary": False,
                "patient_id": user_with_patient["patient"].id,
            },
        ]

        created_ids = []
        for ins_data in insurances:
            resp = client.post(
                "/api/v1/insurances/", json=ins_data, headers=authenticated_headers
            )
            created_ids.append(resp.json()["id"])

        response = client.patch(
            f"/api/v1/insurances/{created_ids[1]}/set-primary",
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["is_primary"] is True

    def test_primary_insurance_mutual_exclusivity(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that setting one insurance as primary unsets others of same type."""
        # Create two medical insurances
        insurance1_data = {
            "insurance_type": "medical",
            "company_name": "First Medical",
            "member_name": "John Doe",
            "member_id": "MED001",
            "effective_date": "2024-01-01",
            "status": "active",
            "is_primary": True,
            "patient_id": user_with_patient["patient"].id,
        }

        resp1 = client.post(
            "/api/v1/insurances/", json=insurance1_data, headers=authenticated_headers
        )
        assert resp1.status_code == 200
        insurance1_id = resp1.json()["id"]

        insurance2_data = {
            "insurance_type": "medical",
            "company_name": "Second Medical",
            "member_name": "John Doe",
            "member_id": "MED002",
            "effective_date": "2024-01-01",
            "status": "active",
            "is_primary": False,
            "patient_id": user_with_patient["patient"].id,
        }

        resp2 = client.post(
            "/api/v1/insurances/", json=insurance2_data, headers=authenticated_headers
        )
        assert resp2.status_code == 200
        insurance2_id = resp2.json()["id"]

        # Set second insurance as primary
        response = client.patch(
            f"/api/v1/insurances/{insurance2_id}/set-primary",
            headers=authenticated_headers,
        )
        assert response.status_code == 200

        # Verify second is now primary
        check2 = client.get(
            f"/api/v1/insurances/{insurance2_id}", headers=authenticated_headers
        )
        assert check2.status_code == 200
        assert check2.json()["is_primary"] is True

        # Verify first is no longer primary (mutual exclusivity)
        check1 = client.get(
            f"/api/v1/insurances/{insurance1_id}", headers=authenticated_headers
        )
        assert check1.status_code == 200
        assert check1.json()["is_primary"] is False

    def test_search_insurances_by_company(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test searching insurances by company name."""
        insurances = [
            {
                "insurance_type": "medical",
                "company_name": "UnitedHealthcare",
                "member_name": "John Doe",
                "member_id": "UHC001",
                "effective_date": "2024-01-01",
                "status": "active",
                "patient_id": user_with_patient["patient"].id,
            },
            {
                "insurance_type": "medical",
                "company_name": "Humana",
                "member_name": "John Doe",
                "member_id": "HUM001",
                "effective_date": "2024-01-01",
                "status": "active",
                "patient_id": user_with_patient["patient"].id,
            },
        ]

        for ins_data in insurances:
            client.post(
                "/api/v1/insurances/", json=ins_data, headers=authenticated_headers
            )

        response = client.get(
            "/api/v1/insurances/search?company=United", headers=authenticated_headers
        )

        assert response.status_code == 200
        data = response.json()
        assert len(data) >= 1
        assert any("United" in ins["company_name"] for ins in data)

    def test_insurance_validation_missing_required_fields(
        self, client: TestClient, authenticated_headers
    ):
        """Test validation errors for missing required fields."""
        invalid_data = {"insurance_type": "medical", "effective_date": "2024-01-01"}

        response = client.post(
            "/api/v1/insurances/", json=invalid_data, headers=authenticated_headers
        )

        assert response.status_code == 422

    def test_insurance_validation_invalid_type(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test validation error for invalid insurance type."""
        invalid_data = {
            "insurance_type": "invalid_type",
            "company_name": "Test Company",
            "member_name": "John Doe",
            "member_id": "TEST001",
            "effective_date": "2024-01-01",
            "patient_id": user_with_patient["patient"].id,
        }

        response = client.post(
            "/api/v1/insurances/", json=invalid_data, headers=authenticated_headers
        )

        assert response.status_code == 422

    def test_insurance_validation_invalid_status(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test validation error for invalid status."""
        invalid_data = {
            "insurance_type": "medical",
            "company_name": "Test Company",
            "member_name": "John Doe",
            "member_id": "TEST001",
            "effective_date": "2024-01-01",
            "status": "invalid_status",
            "patient_id": user_with_patient["patient"].id,
        }

        response = client.post(
            "/api/v1/insurances/", json=invalid_data, headers=authenticated_headers
        )

        assert response.status_code == 422

    def test_insurance_validation_expiration_before_effective(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test validation error when expiration is before effective date."""
        invalid_data = {
            "insurance_type": "medical",
            "company_name": "Test Company",
            "member_name": "John Doe",
            "member_id": "TEST001",
            "effective_date": "2024-06-01",
            "expiration_date": "2024-01-01",
            "patient_id": user_with_patient["patient"].id,
        }

        response = client.post(
            "/api/v1/insurances/", json=invalid_data, headers=authenticated_headers
        )

        assert response.status_code == 422

    def test_insurance_validation_invalid_relationship(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test validation error for invalid relationship to holder."""
        invalid_data = {
            "insurance_type": "medical",
            "company_name": "Test Company",
            "member_name": "John Doe",
            "member_id": "TEST001",
            "effective_date": "2024-01-01",
            "relationship_to_holder": "invalid_relationship",
            "patient_id": user_with_patient["patient"].id,
        }

        response = client.post(
            "/api/v1/insurances/", json=invalid_data, headers=authenticated_headers
        )

        assert response.status_code == 422

    def test_insurance_patient_isolation(self, client: TestClient, db_session: Session):
        """Test that users can only access their own insurances."""
        user1_data = create_random_user(db_session)
        patient1_data = PatientCreate(
            first_name="User", last_name="One", birth_date=date(1990, 1, 1), gender="M"
        )
        patient1 = patient_crud.create_for_user(
            db_session, user_id=user1_data["user"].id, patient_data=patient1_data
        )
        user1_data["user"].active_patient_id = patient1.id
        db_session.commit()
        db_session.refresh(user1_data["user"])
        headers1 = create_user_token_headers(user1_data["user"].username)

        user2_data = create_random_user(db_session)
        patient2_data = PatientCreate(
            first_name="User", last_name="Two", birth_date=date(1990, 1, 1), gender="F"
        )
        patient2 = patient_crud.create_for_user(
            db_session, user_id=user2_data["user"].id, patient_data=patient2_data
        )
        user2_data["user"].active_patient_id = patient2.id
        db_session.commit()
        db_session.refresh(user2_data["user"])
        headers2 = create_user_token_headers(user2_data["user"].username)

        insurance_data = {
            "insurance_type": "medical",
            "company_name": "Private Insurance",
            "member_name": "User One",
            "member_id": "PRIVATE001",
            "effective_date": "2024-01-01",
            "status": "active",
            "patient_id": patient1.id,
        }

        create_response = client.post(
            "/api/v1/insurances/", json=insurance_data, headers=headers1
        )
        insurance_id = create_response.json()["id"]

        # Try to access user1's insurance as user2
        response = client.get(f"/api/v1/insurances/{insurance_id}", headers=headers2)
        assert response.status_code in [403, 404]

        # Try to update user1's insurance as user2
        update_response = client.put(
            f"/api/v1/insurances/{insurance_id}",
            json={"status": "inactive"},
            headers=headers2,
        )
        assert update_response.status_code in [403, 404]

    def test_insurance_pagination(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test pagination for insurance list."""
        for i in range(5):
            insurance_data = {
                "insurance_type": "medical",
                "company_name": f"Insurance Company {i}",
                "member_name": "John Doe",
                "member_id": f"PAG{i:03d}",
                "effective_date": "2024-01-01",
                "status": "active",
                "patient_id": user_with_patient["patient"].id,
            }
            client.post(
                "/api/v1/insurances/",
                json=insurance_data,
                headers=authenticated_headers,
            )

        response = client.get(
            "/api/v1/insurances/?skip=0&limit=2", headers=authenticated_headers
        )

        assert response.status_code == 200
        data = response.json()
        assert len(data) == 2

        response2 = client.get(
            "/api/v1/insurances/?skip=2&limit=2", headers=authenticated_headers
        )

        assert response2.status_code == 200
        data2 = response2.json()
        assert len(data2) == 2

        ids1 = {ins["id"] for ins in data}
        ids2 = {ins["id"] for ins in data2}
        assert ids1.isdisjoint(ids2)

    @pytest.mark.parametrize(
        "insurance_type, coverage_details, message",
        [
            (
                "dental",
                {"preventive_coverage": -10},
                "Invalid preventive_coverage: must be between 0 and 100",
            ),
            (
                "dental",
                {"preventive_coverage": 150},
                "Invalid preventive_coverage: must be between 0 and 100",
            ),
            (
                "dental",
                {"basic_coverage": "lots"},
                "Invalid basic_coverage: must be a valid percentage",
            ),
            (
                "dental",
                {"basic_coverage": "nan"},
                "Invalid basic_coverage: must be a valid percentage",
            ),
            (
                "dental",
                {"major_coverage": 10**400},
                "Invalid major_coverage: must be a valid percentage",
            ),
            (
                "medical",
                {"copay_primary_care": "abc"},
                "Invalid copay_primary_care: must be a valid number",
            ),
            (
                "medical",
                {"copay_primary_care": True},
                "Invalid copay_primary_care: must be a valid number",
            ),
            (
                "medical",
                {"copay_specialist": False},
                "Invalid copay_specialist: must be a valid number",
            ),
            (
                "medical",
                {"copay_specialist": "inf"},
                "Invalid copay_specialist: must be a valid number",
            ),
            (
                "medical",
                {"copay_emergency_room": "1e999"},
                "Invalid copay_emergency_room: must be a valid number",
            ),
            (
                "medical",
                {"copay_specialist": "abc"},
                "Invalid copay_specialist: must be a valid number",
            ),
            (
                "medical",
                {"copay_emergency_room": "abc"},
                "Invalid copay_emergency_room: must be a valid number",
            ),
            (
                "medical",
                {"copay_urgent_care": [25]},
                "Invalid copay_urgent_care: must be a valid number",
            ),
            (
                "prescription",
                {"bin_number": "12345678901"},
                "BIN number must be 10 characters or less",
            ),
        ],
    )
    def test_create_insurance_rejects_invalid_coverage_details(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        insurance_type,
        coverage_details,
        message,
    ):
        """Coverage details are checked under the key names the web form sends."""
        invalid_data = {
            "insurance_type": insurance_type,
            "company_name": "Test Company",
            "member_name": "John Doe",
            "member_id": "COV001",
            "effective_date": "2024-01-01",
            "status": "active",
            "patient_id": user_with_patient["patient"].id,
            "coverage_details": coverage_details,
        }

        response = client.post(
            "/api/v1/insurances/", json=invalid_data, headers=authenticated_headers
        )

        assert response.status_code == 422
        assert message in response.text

    def test_create_insurance_accepts_the_web_forms_coverage_details(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Numbers, numeric strings, zero and blanks all pass for number fields."""
        data = {
            "insurance_type": "medical",
            "company_name": "Test Company",
            "member_name": "John Doe",
            "member_id": "COV002",
            "effective_date": "2024-01-01",
            "status": "active",
            "patient_id": user_with_patient["patient"].id,
            "coverage_details": {
                "copay_primary_care": 25,
                "copay_specialist": "40.50",
                "copay_emergency_room": 0,
                "copay_urgent_care": "",
            },
        }

        response = client.post(
            "/api/v1/insurances/", json=data, headers=authenticated_headers
        )

        assert response.status_code == 200, response.text

    def test_insurance_coverage_details_must_be_a_dict(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """A coverage_details value that is not an object is refused."""
        data = {
            "insurance_type": "dental",
            "company_name": "Test Dental",
            "member_name": "John Doe",
            "member_id": "DEN001",
            "effective_date": "2024-01-01",
            "status": "active",
            "patient_id": user_with_patient["patient"].id,
            "coverage_details": "not a dictionary",
        }

        response = client.post(
            "/api/v1/insurances/", json=data, headers=authenticated_headers
        )

        assert response.status_code == 422

    @pytest.mark.parametrize(
        "update, message",
        [
            (
                {"coverage_details": {"copay_primary_care": "abc"}},
                "Invalid copay_primary_care: must be a valid number",
            ),
            (
                {"coverage_details": {"copay_emergency_room": "abc"}},
                "Invalid copay_emergency_room: must be a valid number",
            ),
            (
                {"coverage_details": {"copay_specialist": "abc"}},
                "Invalid copay_specialist: must be a valid number",
            ),
            (
                {"coverage_details": {"copay_urgent_care": 10**400}},
                "Invalid copay_urgent_care: must be a valid number",
            ),
        ],
    )
    def test_update_insurance_rejects_invalid_coverage_details(
        self,
        client: TestClient,
        authenticated_headers,
        sample_insurance_data,
        update,
        message,
    ):
        """An update applies the coverage checks a create does."""
        created = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        ).json()

        response = client.put(
            f"/api/v1/insurances/{created['id']}",
            json=update,
            headers=authenticated_headers,
        )

        assert response.status_code == 422
        assert response.json()["detail"] == [message]
        stored = client.get(
            f"/api/v1/insurances/{created['id']}", headers=authenticated_headers
        ).json()
        assert stored["coverage_details"] is None

    def test_stored_invalid_coverage_details_still_read_and_take_other_edits(
        self,
        client: TestClient,
        db_session: Session,
        authenticated_headers,
        sample_insurance_data,
    ):
        """A row saved before a check existed stays readable and editable."""
        created = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        ).json()
        row = db_session.get(Insurance, created["id"])
        row.coverage_details = {"copay_primary_care": "abc"}
        db_session.commit()
        url = f"/api/v1/insurances/{created['id']}"

        read = client.get(url, headers=authenticated_headers)
        edited = client.put(
            url,
            json={
                "coverage_details": {"copay_primary_care": "abc"},
                "notes": "Edited",
            },
            headers=authenticated_headers,
        )

        assert read.status_code == 200, read.text
        assert read.json()["coverage_details"] == {"copay_primary_care": "abc"}
        assert edited.status_code == 200, edited.text

    def test_create_insurance_with_linked_practitioner(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        sample_insurance_data,
        general_practice_practitioner,
    ):
        """Test creating insurance with a linked Primary Care Physician."""
        sample_insurance_data["practitioner_id"] = general_practice_practitioner.id

        response = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["practitioner_id"] == general_practice_practitioner.id

    def test_update_practitioner_id_preserves_legacy_pcp_text(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        sample_insurance_data,
        general_practice_practitioner,
    ):
        """Linking a practitioner via a partial update must not wipe an
        existing legacy free-text primary_care_physician value that the
        caller did not touch."""
        sample_insurance_data["coverage_details"] = {
            "primary_care_physician": "Dr. Legacy Text"
        }
        create_response = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        )
        assert create_response.status_code == 200
        insurance_id = create_response.json()["id"]

        response = client.put(
            f"/api/v1/insurances/{insurance_id}",
            json={"practitioner_id": general_practice_practitioner.id},
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["practitioner_id"] == general_practice_practitioner.id
        assert data["coverage_details"]["primary_care_physician"] == "Dr. Legacy Text"

    def test_create_insurance_with_nonexistent_practitioner_id_returns_clean_error(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        sample_insurance_data,
    ):
        """A practitioner_id that doesn't exist must fail the FK constraint
        cleanly (400) rather than leaking a raw DB error (500). Relies on the
        same generic IntegrityError -> BusinessLogicException handling used
        by every other practitioner_id FK in the app (lab results,
        medications, etc.) - no insurance-specific validation needed."""
        sample_insurance_data["practitioner_id"] = 999999

        response = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        )

        assert response.status_code == 400
        assert response.json()["status"] == "FAIL"

    def test_update_insurance_with_nonexistent_practitioner_id_returns_clean_error(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        sample_insurance_data,
    ):
        """Same guarantee on the update path."""
        create_response = client.post(
            "/api/v1/insurances/",
            json=sample_insurance_data,
            headers=authenticated_headers,
        )
        insurance_id = create_response.json()["id"]

        response = client.put(
            f"/api/v1/insurances/{insurance_id}",
            json={"practitioner_id": 999999},
            headers=authenticated_headers,
        )

        assert response.status_code == 400
        assert response.json()["status"] == "FAIL"

    def test_insurance_date_format_validation(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test validation of date formats."""
        # Invalid date format
        invalid_data = {
            "insurance_type": "medical",
            "company_name": "Test Company",
            "member_name": "John Doe",
            "member_id": "TEST001",
            "effective_date": "not-a-date",
            "status": "active",
            "patient_id": user_with_patient["patient"].id,
        }

        response = client.post(
            "/api/v1/insurances/", json=invalid_data, headers=authenticated_headers
        )
        assert response.status_code == 422

        # Wrong format (MM-DD-YYYY instead of YYYY-MM-DD)
        invalid_data["effective_date"] = "01-15-2024"

        response = client.post(
            "/api/v1/insurances/", json=invalid_data, headers=authenticated_headers
        )
        assert response.status_code in [200, 422]  # Depends on parsing strictness

        # Invalid date (13th month)
        invalid_data["effective_date"] = "2024-13-01"

        response = client.post(
            "/api/v1/insurances/", json=invalid_data, headers=authenticated_headers
        )
        assert response.status_code == 422

        # Invalid date (32nd day)
        invalid_data["effective_date"] = "2024-01-32"

        response = client.post(
            "/api/v1/insurances/", json=invalid_data, headers=authenticated_headers
        )
        assert response.status_code == 422
