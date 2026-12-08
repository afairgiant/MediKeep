"""Allergies, conditions, immunizations, injuries, medical equipment and blood donations:
outer spaces are not kept, text of only spaces is no value, and a number the database cannot hold is
refused instead of failing there.
"""

# pylint: disable=redefined-outer-name

from typing import NamedTuple

import pytest

from app.models.clinical import Allergy


class Kind(NamedTuple):
    path: str
    # The least a create needs, the required text field and optional ones
    body: dict
    name: str
    optional: tuple


KINDS = {
    "allergies": Kind(
        "/api/v1/allergies/",
        {"allergen": "Penicillin", "severity": "severe"},
        "allergen",
        ("notes",),
    ),
    "conditions": Kind(
        "/api/v1/conditions/",
        {"diagnosis": "Hypertension", "status": "active"},
        "diagnosis",
        ("condition_name", "notes", "icd10_code", "snomed_code", "code_description"),
    ),
    "immunizations": Kind(
        "/api/v1/immunizations/",
        {"vaccine_name": "Influenza", "date_administered": "2025-01-10"},
        "vaccine_name",
        ("vaccine_trade_name", "lot_number", "ndc_number", "manufacturer", "notes"),
    ),
    "injuries": Kind(
        "/api/v1/injuries/",
        {"injury_name": "Sprained ankle", "body_part": "Ankle"},
        "injury_name",
        ("mechanism", "treatment_received", "recovery_notes", "notes"),
    ),
    "medical-equipment": Kind(
        "/api/v1/medical-equipment/",
        {"equipment_name": "CPAP machine", "equipment_type": "cpap"},
        "equipment_name",
        ("manufacturer", "model_number", "serial_number", "supplier", "notes"),
    ),
    "blood-donations": Kind(
        "/api/v1/blood-donations/",
        {"donation_date": "2025-01-10", "donation_type": "whole_blood"},
        "donation_type",
        ("location", "notes"),
    ),
}
# A donation's type is a choice, so its text rule is only for the optional fields
NAMED = {key: kind for key, kind in KINDS.items() if key != "blood-donations"}


def _post(client, headers, patient_id, kind, **record):
    return client.post(
        kind.path,
        json={**kind.body, "patient_id": patient_id, **record},
        headers=headers,
    )


@pytest.mark.parametrize("kind", KINDS.values(), ids=KINDS)
def test_text_is_trimmed_and_text_of_only_spaces_is_no_value(
    client, authenticated_headers, patient_id, kind
):
    padded = {name: f"  {name}  " for name in kind.optional}
    blank = {name: "   " for name in kind.optional}

    created = _post(client, authenticated_headers, patient_id, kind, **padded)

    assert created.status_code == 200, created.text
    assert {name: created.json()[name] for name in kind.optional} == {
        name: name for name in kind.optional
    }

    cleared = client.put(
        f"{kind.path}{created.json()['id']}", json=blank, headers=authenticated_headers
    )

    assert cleared.status_code == 200, cleared.text
    assert all(cleared.json()[name] is None for name in kind.optional)


@pytest.mark.parametrize("kind", NAMED.values(), ids=NAMED)
def test_a_required_name_is_trimmed_and_one_of_only_spaces_is_refused(
    client, authenticated_headers, patient_id, kind
):
    padded = _post(
        client,
        authenticated_headers,
        patient_id,
        kind,
        **{kind.name: f"  {kind.body[kind.name]}  "},
    )
    refused = _post(
        client, authenticated_headers, patient_id, kind, **{kind.name: "   "}
    )
    record_id = padded.json()["id"]
    renamed = client.put(
        f"{kind.path}{record_id}",
        json={kind.name: "  "},
        headers=authenticated_headers,
    )

    assert padded.status_code == 200
    assert padded.json()[kind.name] == kind.body[kind.name]
    assert refused.status_code == 422
    assert renamed.status_code == 422


class TestAllergyReaction:
    """The reaction column cannot be null, and the web form saves no reaction as empty
    text. Creating without one used to fail in the database."""

    @pytest.mark.parametrize("given", [{}, {"reaction": None}, {"reaction": "   "}])
    def test_no_reaction_is_saved_as_empty_text(
        self, client, authenticated_headers, patient_id, db_session, given
    ):
        response = _post(
            client, authenticated_headers, patient_id, KINDS["allergies"], **given
        )

        assert response.status_code == 200, response.text
        assert response.json()["reaction"] == ""
        assert db_session.get(Allergy, response.json()["id"]).reaction == ""

    @pytest.mark.parametrize("cleared", [None, "", "  "])
    def test_a_reaction_is_cleared_to_empty_text(
        self, client, authenticated_headers, patient_id, db_session, cleared
    ):
        created = _post(
            client,
            authenticated_headers,
            patient_id,
            KINDS["allergies"],
            reaction="Hives",
        ).json()

        response = client.put(
            f"/api/v1/allergies/{created['id']}",
            json={"reaction": cleared},
            headers=authenticated_headers,
        )

        assert response.status_code == 200, response.text
        assert response.json()["reaction"] == ""

    def test_a_reaction_keeps_its_length_limit_without_the_outer_spaces(
        self, client, authenticated_headers, patient_id
    ):
        kind = KINDS["allergies"]

        at_limit = _post(
            client, authenticated_headers, patient_id, kind, reaction=f" {'r' * 500} "
        )
        over = _post(
            client, authenticated_headers, patient_id, kind, reaction="r" * 501
        )

        assert at_limit.status_code == 200
        assert over.status_code == 422


class TestInjuryUpdate:
    """An update could null what every injury has (a failure in the database) or
    save a body part of only spaces."""

    @pytest.mark.parametrize(
        "changes",
        [
            {"injury_name": None},
            {"body_part": None},
            {"body_part": "   "},
            {"status": None},
        ],
    )
    def test_it_keeps_what_a_new_injury_needs(
        self, client, authenticated_headers, patient_id, changes
    ):
        kind = KINDS["injuries"]
        created = _post(client, authenticated_headers, patient_id, kind).json()

        response = client.put(
            f"{kind.path}{created['id']}",
            json=changes,
            headers=authenticated_headers,
        )

        assert response.status_code == 422, response.text


class TestImmunizationDoseNumber:
    """The column is a 32-bit integer: a larger number failed in the database."""

    def test_the_largest_number_the_column_holds_is_saved(
        self, client, authenticated_headers, patient_id
    ):
        response = _post(
            client,
            authenticated_headers,
            patient_id,
            KINDS["immunizations"],
            dose_number=2**31 - 1,
        )

        assert response.status_code == 200, response.text
        assert response.json()["dose_number"] == 2**31 - 1

    def test_a_larger_number_is_refused_on_create_and_update(
        self, client, authenticated_headers, patient_id
    ):
        kind = KINDS["immunizations"]
        created = _post(client, authenticated_headers, patient_id, kind).json()

        too_big_on_create = _post(
            client, authenticated_headers, patient_id, kind, dose_number=2**31
        )
        too_big_on_update = client.put(
            f"{kind.path}{created['id']}",
            json={"dose_number": 2**31},
            headers=authenticated_headers,
        )
        zero = client.put(
            f"{kind.path}{created['id']}",
            json={"dose_number": 0},
            headers=authenticated_headers,
        )

        assert too_big_on_create.status_code == 422
        assert too_big_on_update.status_code == 422
        assert zero.status_code == 422
