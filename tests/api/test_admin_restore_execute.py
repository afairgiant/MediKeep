"""Which restore failures the execute endpoint shows to the admin."""

import pytest

from app.core.database.postgres_tools import PostgresClientError
from app.services.restore_service import (
    UPLOADED_SQL_REFUSED_MESSAGE,
    RestoreRefusedError,
    RestoreService,
)

EXECUTE_URL = "/api/v1/admin/restore/execute/42"


@pytest.fixture
def restore_raises(monkeypatch):
    def _set(error):
        async def _execute(self, backup_id, confirmation_token):
            raise error

        monkeypatch.setattr(RestoreService, "execute_restore", _execute)

    return _set


@pytest.mark.parametrize(
    "error",
    [
        RestoreRefusedError(UPLOADED_SQL_REFUSED_MESSAGE),
        PostgresClientError("This backup was written by a newer pg_dump"),
    ],
)
def test_user_facing_errors_are_shown(admin_client, restore_raises, error):
    restore_raises(error)

    response = admin_client.post(EXECUTE_URL, json={"confirmation_token": "t"})

    assert response.status_code == 400
    assert str(error) in response.text


def test_other_errors_stay_generic(admin_client, restore_raises):
    restore_raises(Exception("Failed to execute restore: /secret/path"))

    response = admin_client.post(EXECUTE_URL, json={"confirmation_token": "t"})

    assert response.status_code == 500
    assert "/secret/path" not in response.text
