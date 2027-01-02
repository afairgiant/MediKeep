"""A symptom's first and last occurrence dates follow its episodes: the last is the
latest episode's, and the first, which a person enters, only ever moves earlier. Also
what an update of a symptom or episode may not clear.
"""

# pylint: disable=redefined-outer-name

from datetime import date, timedelta

import pytest

from app.models.clinical import Symptom

SYMPTOMS = "/api/v1/symptoms/"


@pytest.fixture
def symptom(client, authenticated_headers, patient_id):
    response = client.post(
        SYMPTOMS,
        json={
            "patient_id": patient_id,
            "symptom_name": "Headache",
            "first_occurrence_date": "2024-01-05",
        },
        headers=authenticated_headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def api(client, authenticated_headers, symptom):
    class Api:
        url = f"{SYMPTOMS}{symptom['id']}"

        def log(self, day, **extra):
            response = client.post(
                f"{self.url}/occurrences",
                json={"occurrence_date": day, "severity": "mild", **extra},
                headers=authenticated_headers,
            )
            assert response.status_code == 200, response.text
            return response.json()["id"]

        def edit_episode(self, episode_id, **changes):
            return client.put(
                f"{self.url}/occurrences/{episode_id}",
                json=changes,
                headers=authenticated_headers,
            )

        def remove(self, episode_id):
            response = client.delete(
                f"{self.url}/occurrences/{episode_id}", headers=authenticated_headers
            )
            assert response.status_code == 200, response.text

        def edit(self, **changes):
            return client.put(self.url, json=changes, headers=authenticated_headers)

        def dates(self):
            read = client.get(self.url, headers=authenticated_headers).json()
            return read["first_occurrence_date"], read["last_occurrence_date"]

    return Api()


class TestDatesFollowEpisodes:
    def test_an_older_episode_does_not_move_the_last_date_back(self, api):
        api.log("2025-06-01")
        api.log("2025-03-01")

        assert api.dates() == ("2024-01-05", "2025-06-01")

    def test_an_episode_before_the_first_date_moves_it_back(self, api):
        api.log("2023-05-01")

        assert api.dates() == ("2023-05-01", "2023-05-01")

    def test_saving_an_episode_does_not_move_the_first_date_later(self, api):
        episode = api.log("2025-06-01")

        # The web form sends the day with every save
        assert (
            api.edit_episode(episode, occurrence_date="2025-06-01").status_code == 200
        )

        assert api.dates() == ("2024-01-05", "2025-06-01")

    def test_deleting_episodes_moves_the_last_date_only(self, api):
        older = api.log("2025-03-01")
        newer = api.log("2025-06-01")

        api.remove(newer)
        assert api.dates() == ("2024-01-05", "2025-03-01")
        api.remove(older)
        assert api.dates() == ("2024-01-05", None)

    def test_a_wrong_stored_last_date_is_put_right_by_the_next_save(
        self, api, db_session, symptom
    ):
        episode = api.log("2025-06-01")
        db_session.get(Symptom, symptom["id"]).last_occurrence_date = date(2020, 1, 1)
        db_session.commit()

        api.edit_episode(episode, occurrence_date="2025-06-01")

        assert api.dates() == ("2024-01-05", "2025-06-01")

    def test_a_refused_episode_change_leaves_the_symptom_alone(self, api):
        episode = api.log("2025-03-01", resolved_date="2025-03-02")

        refused = api.edit_episode(episode, occurrence_date="2025-04-01")

        assert refused.status_code == 422, refused.text
        assert api.dates() == ("2024-01-05", "2025-03-01")


def test_an_episode_cannot_end_in_the_future(api, client, authenticated_headers):
    later = (date.today() + timedelta(days=30)).isoformat()
    episode = api.log("2025-03-01")

    created = client.post(
        f"{api.url}/occurrences",
        json={
            "occurrence_date": "2025-03-01",
            "severity": "mild",
            "resolved_date": later,
        },
        headers=authenticated_headers,
    )
    changed = api.edit_episode(episode, resolved_date=later)

    assert (created.status_code, changed.status_code) == (422, 422)


class TestEditingTheFirstDate:
    def test_it_can_be_changed(self, api):
        assert api.edit(first_occurrence_date="2023-02-02").status_code == 200

        assert api.dates() == ("2023-02-02", None)

    def test_it_cannot_be_moved_past_a_logged_episode(self, api):
        api.log("2025-03-01")

        refused = api.edit(first_occurrence_date="2025-03-02")

        assert refused.status_code == 422, refused.text
        assert api.dates() == ("2024-01-05", "2025-03-01")

    def test_a_stored_date_already_past_an_episode_can_be_sent_back(
        self, api, db_session, symptom
    ):
        api.log("2025-03-01")
        db_session.get(Symptom, symptom["id"]).first_occurrence_date = date(2025, 5, 1)
        db_session.commit()

        response = api.edit(first_occurrence_date="2025-05-01", general_notes="Edited")

        assert response.status_code == 200, response.text

    def test_it_cannot_follow_the_resolved_date(self, api):
        assert api.edit(resolved_date="2024-02-01").status_code == 200

        assert api.edit(first_occurrence_date="2024-03-01").status_code == 422


@pytest.mark.parametrize(
    "changes",
    [
        {"symptom_name": None},
        {"symptom_name": "   "},
        {"status": None},
        {"status": ""},
        {"is_chronic": None},
        {"first_occurrence_date": None},
    ],
)
def test_a_symptom_keeps_what_every_symptom_has(api, changes):
    response = api.edit(**changes)

    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "changes", [{"occurrence_date": None}, {"severity": None}, {"severity": ""}]
)
def test_an_episode_keeps_what_every_episode_has(api, changes):
    episode = api.log("2025-03-01")

    response = api.edit_episode(episode, **changes)

    assert response.status_code == 422, response.text
