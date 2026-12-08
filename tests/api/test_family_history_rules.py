"""What creating and updating family history refuses over REST, and the mark a death
year puts on a new family member.
"""

# pylint: disable=redefined-outer-name

import pytest

from app.schemas.validators import latest_today

MEMBERS = "/api/v1/family-members/"
NEXT_YEAR = latest_today().year + 1


@pytest.fixture
def create(client, authenticated_headers, patient_id):
    def _create(**values):
        return client.post(
            MEMBERS,
            json={
                "patient_id": patient_id,
                "name": "John",
                "relationship": "father",
                **values,
            },
            headers=authenticated_headers,
        )

    return _create


def test_a_death_year_marks_a_new_member_deceased(create):
    response = create(death_year=2001)

    assert response.status_code == 200, response.text
    assert response.json()["is_deceased"] is True


@pytest.mark.parametrize(
    "values",
    [
        {"death_year": 2001, "is_deceased": False},
        {"birth_year": NEXT_YEAR},
        {"name": "   "},
    ],
)
def test_create_refuses(create, values):
    assert create(**values).status_code == 422


@pytest.mark.parametrize(
    "changes",
    [
        {"name": None},
        {"relationship": None},
        {"is_deceased": None},
        {"name": "   "},
        {"birth_year": NEXT_YEAR},
        {"death_year": 2001},
    ],
)
def test_update_refuses(client, authenticated_headers, create, changes):
    member = create().json()

    response = client.put(
        f"{MEMBERS}{member['id']}", json=changes, headers=authenticated_headers
    )

    assert response.status_code == 422, response.text


@pytest.mark.parametrize("changes", [{"condition_name": None}, {"condition_name": " "}])
def test_condition_update_refuses(client, authenticated_headers, create, changes):
    url = f"{MEMBERS}{create().json()['id']}/conditions"
    condition = client.post(
        url, json={"condition_name": "Asthma"}, headers=authenticated_headers
    ).json()

    response = client.put(
        f"{url}/{condition['id']}", json=changes, headers=authenticated_headers
    )

    assert response.status_code == 422, response.text
