"""
The profile rules are the same on create and update, on both patient routes (#1414).
"""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.v1.endpoints.patient_management import (
    PatientCreateRequest,
    PatientUpdateRequest,
)
from app.models.models import Patient
from app.schemas.patient import Patient as PatientRead
from app.schemas.patient import PatientCreate, PatientUpdate

SCHEMAS = [PatientCreateRequest, PatientUpdateRequest, PatientCreate, PatientUpdate]
BASE = {"first_name": "Jane", "last_name": "Doe", "birth_date": "1990-01-01"}


@pytest.mark.parametrize("schema", SCHEMAS)
@pytest.mark.parametrize(
    "field,value",
    [
        ("first_name", "   "),
        ("last_name", "A" * 101),
        ("birth_date", "2999-01-01"),
        ("birth_date", "1800-01-01"),
        ("address", "abc"),
        ("address", "A" * 501),
        ("blood_type", "C+"),
        ("gender", "not_a_gender"),
        ("height", 5),
        ("height", 5000),
        ("height", float("nan")),
        ("weight", 0.5),
        ("weight", 99999),
        ("weight", float("inf")),
        ("physician_id", 0),
        ("relationship_to_self", "x" * 31),
    ],
)
def test_invalid_value_is_refused(schema, field, value):
    with pytest.raises(ValidationError):
        schema.model_validate({**BASE, field: value})


@pytest.mark.parametrize("schema", SCHEMAS)
@pytest.mark.parametrize(
    "field,value,stored",
    [
        ("first_name", "  McDonald ", "McDonald"),
        ("last_name", "A" * 100, "A" * 100),
        ("address", "  " + "A" * 500 + " ", "A" * 500),
        ("address", "   ", None),
        ("address", "", None),
        ("blood_type", " ab+ ", "AB+"),
        ("blood_type", "", None),
        ("gender", "female", "F"),
        ("gender", " female ", "F"),
        ("gender", "   ", None),
        ("relationship_to_self", "", None),
        # What the form stores for its metric extremes (30-274 cm, 0.5-450 kg)
        ("height", 11.81, 11.81),
        ("height", 107.87, 107.87),
        ("weight", 1.1, 1.1),
        ("weight", 992.08, 992.08),
    ],
)
def test_valid_value_is_normalized(schema, field, value, stored):
    result = schema.model_validate({**BASE, field: value})

    assert getattr(result, field) == stored


@pytest.mark.parametrize("schema", [PatientUpdate, PatientUpdateRequest])
@pytest.mark.parametrize("field", ["first_name", "last_name", "birth_date"])
@pytest.mark.parametrize("value", ["", None])
def test_update_leaves_empty_required_field_unset(schema, field, value):
    result = schema.model_validate({field: value})

    assert result.model_dump(exclude_unset=True) == {}


@pytest.mark.parametrize("schema", SCHEMAS)
@pytest.mark.parametrize(
    "field,value,bounds",
    [
        ("height", 11.7, "between 11.8 and 108 inches"),
        ("weight", 992.2, "between 1 and 992.1 pounds"),
    ],
)
def test_refusal_states_the_enforced_bounds(schema, field, value, bounds):
    with pytest.raises(ValidationError, match=bounds):
        schema.model_validate({**BASE, field: value})


def test_read_schema_returns_stored_values_unchanged():
    address = "A" * 500

    result = PatientRead.model_validate(
        {**BASE, "id": 1, "first_name": "McDonald", "address": address}
    )

    assert result.first_name == "McDonald"
    assert result.address == address


@pytest.mark.parametrize(
    "changes",
    [
        {"first_name": "   "},
        {"birth_date": "2999-01-01"},
        {"blood_type": "C+"},
        {"height": 5000},
    ],
)
def test_management_create_refuses_invalid_profile(
    authenticated_client: TestClient, changes: dict
):
    response = authenticated_client.post(
        "/api/v1/patient-management/", json={**BASE, **changes}
    )

    assert response.status_code == 422


@pytest.mark.parametrize("field", ["first_name", "last_name", "birth_date"])
def test_me_update_ignores_empty_required_field(
    authenticated_client: TestClient, test_patient: Patient, field: str
):
    before = authenticated_client.get("/api/v1/patients/me").json()[field]

    response = authenticated_client.put("/api/v1/patients/me", json={field: ""})

    assert response.status_code == 200
    assert response.json()[field] == before


def test_long_address_and_name_survive_a_round_trip(
    authenticated_client: TestClient, test_patient: Patient
):
    address = "A" * 300

    response = authenticated_client.put(
        f"/api/v1/patient-management/{test_patient.id}",
        json={"first_name": "McDonald", "address": address},
    )
    assert response.status_code == 200

    stored = authenticated_client.get("/api/v1/patients/me").json()
    assert stored["first_name"] == "McDonald"
    assert stored["address"] == address
