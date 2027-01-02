"""PUT /lab-test-components/components/{id}: a range is checked against the stored other end,
and the text is kept as create keeps it."""

from datetime import date

from app.crud.lab_result import lab_result as lab_result_crud
from app.crud.lab_test_component import lab_test_component as component_crud
from app.schemas.lab_result import LabResultCreate
from app.schemas.lab_test_component import LabTestComponentCreate
from tests.api.test_lab_test_component_permissions import _make_user_with_patient


def _component(db_session, patient, **values):
    lab = lab_result_crud.create(
        db_session,
        obj_in=LabResultCreate(
            test_name="Panel",
            completed_date=date.today(),
            status="completed",
            patient_id=patient.id,
        ),
    )
    return component_crud.create(
        db_session,
        obj_in=LabTestComponentCreate(
            test_name="Glucose", unit="mg/dL", lab_result_id=lab.id, **values
        ),
    )


def test_a_maximum_below_the_stored_minimum_is_refused(client, db_session):
    _, patient, headers = _make_user_with_patient(db_session, "RangeOwner")
    component = _component(db_session, patient, value=95, ref_range_min=70)

    response = client.put(
        f"/api/v1/lab-test-components/components/{component.id}",
        json={"ref_range_max": 60},
        headers=headers,
    )

    assert response.status_code == 422, response.text
    db_session.refresh(component)
    assert component.ref_range_max is None


def test_a_maximum_above_the_stored_minimum_is_saved(client, db_session):
    _, patient, headers = _make_user_with_patient(db_session, "RangeOwner")
    component = _component(db_session, patient, value=95, ref_range_min=70)

    response = client.put(
        f"/api/v1/lab-test-components/components/{component.id}",
        json={"ref_range_max": 100},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["ref_range_max"] == 100


def test_a_stored_crossed_range_still_takes_an_unrelated_change(client, db_session):
    _, patient, headers = _make_user_with_patient(db_session, "RangeOwner")
    component = _component(db_session, patient, value=95)
    component.ref_range_min = 100
    component.ref_range_max = 50
    db_session.commit()

    response = client.put(
        f"/api/v1/lab-test-components/components/{component.id}",
        json={"canonical_test_name": "glucose"},
        headers=headers,
    )

    assert response.status_code == 200, response.text


def test_an_abbreviation_and_a_code_are_trimmed_and_capitalised_as_on_create(
    client, db_session
):
    _, patient, headers = _make_user_with_patient(db_session, "CodeOwner")
    component = _component(db_session, patient, abbreviation="OLD", test_code="1")
    url = f"/api/v1/lab-test-components/components/{component.id}"

    changed = client.put(
        url,
        json={"abbreviation": "  glu ", "test_code": " 2345-7a ", "notes": "  n  "},
        headers=headers,
    )
    cleared = client.put(
        url, json={"abbreviation": "   ", "test_code": "   "}, headers=headers
    )

    assert changed.status_code == 200, changed.text
    assert changed.json()["abbreviation"] == "GLU"
    assert changed.json()["test_code"] == "2345-7A"
    assert changed.json()["notes"] == "n"
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["abbreviation"] is None
    assert cleared.json()["test_code"] is None
