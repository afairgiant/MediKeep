"""One primary insurance of each type and one primary emergency contact per patient,
and the rules an update shares with a create, through the REST API the web app uses.
"""

# pylint: disable=redefined-outer-name

import pytest

from app.models.patient import EmergencyContact, Insurance

INSURANCE = {
    "insurance_type": "medical",
    "company_name": "Acme Health",
    "member_name": "Pat Doe",
    "member_id": "M-100",
    "effective_date": "2025-01-01",
}
CONTACT = {"name": "Ann Lee", "relationship": "friend", "phone_number": "555-0100"}


@pytest.fixture
def api(client, authenticated_headers, user_with_patient):
    """send(method, path, **body), for the user's own patient."""
    patient = user_with_patient["patient"]

    def send(method, path, **body):
        return client.request(
            method,
            f"/api/v1/{path}",
            json=body or None,
            headers=authenticated_headers,
        )

    send.patient_id = patient.id
    return send


def _insurance(api, **fields):
    response = api(
        "POST",
        "insurances/",
        **{**INSURANCE, "patient_id": api.patient_id, **fields},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _contact(api, **fields):
    response = api("POST", "emergency-contacts/", **{**CONTACT, **fields})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _primary(db, model):
    db.expire_all()
    return {row.id for row in db.query(model).filter(model.is_primary.is_(True))}


class TestPrimaryInsurance:
    def test_a_new_primary_takes_the_mark(self, api, db_session):
        _insurance(api, is_primary=True)

        newer = _insurance(api, is_primary=True)

        assert _primary(db_session, Insurance) == {newer}

    def test_saving_a_record_as_primary_takes_the_mark(self, api, db_session):
        _insurance(api, is_primary=True)
        other = _insurance(api)

        # The web form sends every field, the mark among them
        response = api(
            "PUT", f"insurances/{other}", **{**INSURANCE, "is_primary": True}
        )

        assert response.status_code == 200, response.text
        assert _primary(db_session, Insurance) == {other}

    def test_set_primary_takes_the_mark(self, api, db_session):
        _insurance(api, is_primary=True)
        other = _insurance(api)

        response = api("PATCH", f"insurances/{other}/set-primary")

        assert response.status_code == 200, response.text
        assert _primary(db_session, Insurance) == {other}

    @pytest.mark.parametrize("insurance_type", ["dental", "vision", "prescription"])
    def test_each_type_has_its_own_primary(self, api, db_session, insurance_type):
        medical = _insurance(api, is_primary=True)
        _insurance(api, insurance_type=insurance_type, is_primary=True)

        newer = _insurance(api, insurance_type=insurance_type, is_primary=True)

        assert _primary(db_session, Insurance) == {medical, newer}

    def test_set_primary_leaves_the_other_types_alone(self, api, db_session):
        medical = _insurance(api, is_primary=True)
        _insurance(api, insurance_type="dental", is_primary=True)
        dental = _insurance(api, insurance_type="dental")

        response = api("PATCH", f"insurances/{dental}/set-primary")

        assert response.status_code == 200, response.text
        assert _primary(db_session, Insurance) == {medical, dental}

    def test_a_primary_that_changes_type_takes_that_types_mark(self, api, db_session):
        _insurance(api, is_primary=True)
        dental = _insurance(api, insurance_type="dental", is_primary=True)

        response = api("PUT", f"insurances/{dental}", insurance_type="medical")

        assert response.status_code == 200, response.text
        assert _primary(db_session, Insurance) == {dental}

    def test_a_refused_update_leaves_the_mark(self, api, db_session):
        first = _insurance(api, is_primary=True)
        other = _insurance(api)

        # Ends before it starts: refused against the stored effective date
        response = api(
            "PUT",
            f"insurances/{other}",
            is_primary=True,
            expiration_date="2000-01-01",
        )

        assert response.status_code == 422, response.text
        assert _primary(db_session, Insurance) == {first}


class TestPrimaryContact:
    def test_editing_a_contact_to_primary_takes_the_mark(self, api, db_session):
        _contact(api, is_primary=True)
        other = _contact(api)

        response = api("PUT", f"emergency-contacts/{other}", is_primary=True)

        assert response.status_code == 200, response.text
        assert _primary(db_session, EmergencyContact) == {other}

    def test_a_new_primary_takes_the_mark_from_an_inactive_contact(
        self, api, db_session
    ):
        _contact(api, is_primary=True, is_active=False)

        newer = _contact(api, is_primary=True)

        assert _primary(db_session, EmergencyContact) == {newer}

    def test_set_primary_takes_the_mark(self, api, db_session):
        _contact(api, is_primary=True)
        other = _contact(api)

        response = api("POST", f"emergency-contacts/{other}/set-primary")

        assert response.status_code == 200, response.text
        assert _primary(db_session, EmergencyContact) == {other}


class TestUpdateKeepsTheCreateRules:
    @pytest.mark.parametrize(
        "changes",
        [
            {"company_name": "   "},
            {"member_name": None},
            {"member_id": None},
            {"insurance_type": None},
            {"status": None},
            {"effective_date": None},
            {"is_primary": None},
            {"relationship_to_holder": "boss"},
        ],
    )
    def test_insurance(self, api, changes):
        record = _insurance(api)

        response = api("PUT", f"insurances/{record}", **changes)

        assert response.status_code == 422, response.text

    @pytest.mark.parametrize(
        "changes",
        [
            {"name": None},
            {"name": "   "},
            {"relationship": None},
            {"phone_number": "  "},
            {"is_primary": None},
            {"is_active": None},
        ],
    )
    def test_emergency_contact(self, api, changes):
        record = _contact(api)

        response = api("PUT", f"emergency-contacts/{record}", **changes)

        assert response.status_code == 422, response.text

    def test_text_is_trimmed_and_blank_is_no_value(self, api, db_session):
        policy = _insurance(api, plan_name="  Silver ", group_number="   ")
        person = _contact(api, address="  1 High Street ", notes="   ")

        api("PUT", f"insurances/{policy}", company_name="  Beta Mutual ")
        api("PUT", f"emergency-contacts/{person}", name="  Sam Roe ")

        db_session.expire_all()
        insurance = db_session.get(Insurance, policy)
        contact = db_session.get(EmergencyContact, person)
        assert (insurance.company_name, insurance.plan_name) == (
            "Beta Mutual",
            "Silver",
        )
        assert insurance.group_number is None
        assert (contact.name, contact.address) == ("Sam Roe", "1 High Street")
        assert contact.notes is None
