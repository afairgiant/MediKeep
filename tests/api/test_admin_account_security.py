"""Admin two-factor reset, sign-in lockouts and their end, security summary and login history."""

import time
from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.http.auth_codes import AuthErrorCode
from app.events.security_events import TwoFactorDisabledEvent
from app.models.activity_log import ActionType, ActivityLog, LoginFailureReason
from app.models.mfa import UserBackupCode, UserTotp
from app.services import lockout_watch, two_factor_service
from app.services.login_throttle import login_throttle
from tests.utils.two_factor import (
    code_at,
    enroll,
    login,
    make_user,
    request_ticket,
    verify,
)

BASE = "/api/v1/admin/user-management"
SUMMARY_URL = f"{BASE}/security-summary"
ME_URL = "/api/v1/users/me"


def _two_factor_url(user_id: int) -> str:
    return f"{BASE}/users/{user_id}/two-factor"


def _lockout_url(user_id: int) -> str:
    return f"{BASE}/users/{user_id}/sign-in-lockout"


def _history_url(user_id: int) -> str:
    return f"{BASE}/users/{user_id}/login-history"


@pytest.fixture
def user(db_session: Session):
    return make_user(db_session, "recoverme")


@pytest.fixture
def enrolled(db_session: Session, user):
    return enroll(db_session, user)


@pytest.fixture
def published():
    events = []
    with patch(
        "app.api.v1.admin.user_management.publish_from_thread",
        side_effect=events.append,
    ):
        yield events


def _as_admin(client: TestClient, admin_token_headers: dict) -> TestClient:
    client.cookies.clear()
    client.headers.update(admin_token_headers)
    return client


def _activity(db: Session, action: str) -> list[ActivityLog]:
    db.expire_all()
    return db.query(ActivityLog).filter(ActivityLog.action == action).all()


class TestAdminOnly:
    @pytest.mark.parametrize(
        "method,url",
        [
            ("get", SUMMARY_URL),
            ("delete", _two_factor_url(1)),
            ("delete", _lockout_url(1)),
        ],
    )
    def test_non_admin_is_forbidden(
        self, authenticated_client: TestClient, method, url
    ):
        response = getattr(authenticated_client, method)(url)

        assert response.status_code == 403


class TestSecuritySummary:
    def test_lists_two_factor_users_only(
        self, admin_client: TestClient, db_session, user, enrolled
    ):
        make_user(db_session, "plainuser")

        data = admin_client.get(SUMMARY_URL).json()["data"]

        assert data == {
            str(user.id): {
                "totp_enabled": True,
                "backup_codes_remaining": len(enrolled[1]),
                "sign_in_locked": False,
            }
        }

    def test_used_backup_codes_are_not_counted(
        self, admin_client: TestClient, db_session, user, enrolled
    ):
        two_factor_service.verify_backup_code(db_session, user, enrolled[1][0])

        data = admin_client.get(SUMMARY_URL).json()["data"]

        assert data[str(user.id)]["backup_codes_remaining"] == len(enrolled[1]) - 1

    def test_password_lockout_is_shown(
        self, client: TestClient, admin_token_headers, user, limiter_ceiling
    ):
        limiter_ceiling(login_throttle.by_username, 1)
        login(client, "RecoverMe", "wrong-pass1")

        data = _as_admin(client, admin_token_headers).get(SUMMARY_URL).json()["data"]

        assert data == {
            str(user.id): {
                "totp_enabled": False,
                "backup_codes_remaining": 0,
                "sign_in_locked": True,
            }
        }

    def test_code_lockout_is_shown(
        self, client: TestClient, admin_token_headers, user, enrolled, limiter_ceiling
    ):
        limiter_ceiling(two_factor_service.mfa_verify_limiter, 1)
        verify(client, request_ticket(client, "recoverme"), "000000")

        data = _as_admin(client, admin_token_headers).get(SUMMARY_URL).json()["data"]

        assert data[str(user.id)]["sign_in_locked"] is True


class TestResetTwoFactor:
    def test_removes_two_factor_and_signs_the_user_out(
        self,
        client: TestClient,
        admin_token_headers,
        db_session,
        user,
        enrolled,
        published,
    ):
        secret, _ = enrolled
        verify(client, request_ticket(client, "recoverme"), code_at(secret))
        user_cookies = dict(client.cookies)

        response = _as_admin(client, admin_token_headers).delete(
            _two_factor_url(user.id)
        )

        assert response.status_code == 204
        db_session.expire_all()
        assert db_session.query(UserTotp).filter_by(user_id=user.id).count() == 0
        assert db_session.query(UserBackupCode).filter_by(user_id=user.id).count() == 0

        client.headers.pop("Authorization")
        client.cookies.update(user_cookies)
        assert client.get(ME_URL).status_code == 401

    def test_user_signs_in_with_password_alone_afterwards(
        self, client: TestClient, admin_token_headers, user, enrolled, published
    ):
        _as_admin(client, admin_token_headers).delete(_two_factor_url(user.id))
        client.headers.pop("Authorization")

        body = login(client, "recoverme").json()

        assert "access_token" in body
        assert "mfa_required" not in body

    def test_audited_as_the_admin_and_the_user_is_notified(
        self,
        admin_client: TestClient,
        db_session,
        test_admin_user,
        user,
        enrolled,
        published,
    ):
        admin_client.delete(_two_factor_url(user.id))

        [row] = _activity(db_session, ActionType.TWO_FACTOR_RESET)
        assert row.user_id == test_admin_user.id
        assert row.entity_id == user.id
        assert [type(e) for e in published] == [TwoFactorDisabledEvent]
        assert published[0].user_id == user.id
        assert published[0].by_admin is True

    def test_user_without_two_factor_is_a_conflict(
        self, admin_client: TestClient, user, published
    ):
        response = admin_client.delete(_two_factor_url(user.id))

        assert response.status_code == 409
        assert response.json()["error_code"] == AuthErrorCode.TWO_FACTOR_NOT_ENABLED
        assert published == []

    def test_unknown_user(self, admin_client: TestClient):
        assert admin_client.delete(_two_factor_url(999999)).status_code == 404


class TestClearLockout:
    def test_password_lockout_from_any_address_is_lifted(
        self, client: TestClient, admin_token_headers, db_session, user, limiter_ceiling
    ):
        limiter_ceiling(login_throttle.by_username, 1)
        login(client, "recoverme", "wrong-pass1")
        assert login(client, "recoverme").status_code == 429

        response = _as_admin(client, admin_token_headers).delete(_lockout_url(user.id))
        client.headers.pop("Authorization")

        assert response.status_code == 204
        assert login(client, "recoverme").status_code == 200

    def test_code_lockout_is_lifted(
        self, client: TestClient, admin_token_headers, user, enrolled, limiter_ceiling
    ):
        limiter_ceiling(two_factor_service.mfa_verify_limiter, 1)
        verify(client, request_ticket(client, "recoverme"), "000000")
        assert (
            verify(client, request_ticket(client, "recoverme"), "000000").status_code
            == 429
        )

        _as_admin(client, admin_token_headers).delete(_lockout_url(user.id))
        client.headers.pop("Authorization")

        response = verify(client, request_ticket(client, "recoverme"), "000000")
        assert response.status_code == 401

    def test_other_users_stay_locked(
        self, client: TestClient, admin_token_headers, db_session, user, limiter_ceiling
    ):
        make_user(db_session, "neighbour")
        limiter_ceiling(login_throttle.by_username, 1)
        login(client, "neighbour", "wrong-pass1")

        _as_admin(client, admin_token_headers).delete(_lockout_url(user.id))
        client.headers.pop("Authorization")

        assert login(client, "neighbour").status_code == 429

    def test_audited_as_the_admin(
        self, admin_client: TestClient, db_session, test_admin_user, user
    ):
        admin_client.delete(_lockout_url(user.id))

        [row] = _activity(db_session, ActionType.SIGN_IN_LOCKOUT_CLEARED)
        assert row.user_id == test_admin_user.id
        assert row.entity_id == user.id

    def test_unknown_user(self, admin_client: TestClient):
        assert admin_client.delete(_lockout_url(999999)).status_code == 404


class TestLoginHistory:
    def test_includes_failed_sign_ins_newest_first(
        self, client: TestClient, admin_token_headers, user
    ):
        login(client, "recoverme")
        login(client, "recoverme", "wrong-pass1")

        items = (
            _as_admin(client, admin_token_headers)
            .get(_history_url(user.id))
            .json()["data"]["items"]
        )

        assert [(i["action"], i["failure_reason"]) for i in items] == [
            ("login_failed", LoginFailureReason.WRONG_PASSWORD),
            ("login", None),
        ]


def _after_the_window() -> float:
    return time.time() + login_throttle.by_username.window_seconds + 1


def _unlocks(db: Session) -> list[tuple[str, int, int]]:
    """(cause, entered under, about) of every ended lockout."""
    return [
        (row.event_metadata["cause"], row.user_id, row.entity_id)
        for row in sorted(
            _activity(db, ActionType.SIGN_IN_LOCKOUT_CLEARED), key=lambda r: r.id
        )
    ]


class _UsedUp:
    """A full limit whose lockout ends when told to."""

    def __init__(self, ends: float):
        self.ends = ends

    def get_remaining_requests(self, key):
        return 0

    def get_reset_time(self, key):
        return self.ends


class TestLockoutEnd:
    """Every recorded lockout gets a matching entry when it ends."""

    def _lock_password(self, client, limiter_ceiling, limiter=None):
        limiter_ceiling(limiter or login_throttle.by_username, 1)
        login(client, "recoverme", "wrong-pass1")
        assert login(client, "recoverme").status_code == 429

    def test_nothing_is_written_while_the_lockout_lasts(
        self, client: TestClient, db_session, user, limiter_ceiling
    ):
        self._lock_password(client, limiter_ceiling)

        lockout_watch.report_ended(db_session)

        assert _unlocks(db_session) == []

    def test_a_lapsed_lockout_is_written_once(
        self, client: TestClient, db_session, user, limiter_ceiling
    ):
        started = time.time()
        self._lock_password(client, limiter_ceiling)

        with patch.object(lockout_watch.security_logger, "warning") as security:
            lockout_watch.report_ended(db_session, now=_after_the_window())
            lockout_watch.report_ended(db_session, now=_after_the_window())

        assert _unlocks(db_session) == [("expired", user.id, user.id)]
        [row] = _activity(db_session, ActionType.SIGN_IN_LOCKOUT_CLEARED)
        assert row.description == "Sign-in lockout ended automatically: recoverme"
        ended = datetime.fromisoformat(row.event_metadata["ended_at"]).timestamp()
        window = login_throttle.by_username.window_seconds
        assert started + window - 1 <= ended <= time.time() + window
        security.assert_called_once()
        assert security.call_args.kwargs["extra"]["event"] == "sign_in_lockout_expired"

    def test_a_code_lockout_is_written_when_it_lapses(
        self, client: TestClient, db_session, user, enrolled, limiter_ceiling
    ):
        limiter_ceiling(two_factor_service.mfa_verify_limiter, 1)
        verify(client, request_ticket(client, "recoverme"), "000000")

        lockout_watch.report_ended(db_session, now=_after_the_window())

        assert _unlocks(db_session) == [("expired", user.id, user.id)]

    def test_a_cleared_lockout_is_not_reported_again(
        self,
        client: TestClient,
        admin_token_headers,
        db_session,
        test_admin_user,
        user,
        limiter_ceiling,
    ):
        self._lock_password(client, limiter_ceiling)

        with patch.object(lockout_watch.security_logger, "warning") as security:
            _as_admin(client, admin_token_headers).delete(_lockout_url(user.id))
        lockout_watch.report_ended(db_session, now=_after_the_window())

        assert _unlocks(db_session) == [("admin", test_admin_user.id, user.id)]
        events = [call.kwargs["extra"]["event"] for call in security.call_args_list]
        assert events == ["sign_in_lockout_cleared_by_admin"]

    def test_an_address_lockout_the_admin_cannot_clear_is_still_reported(
        self,
        client: TestClient,
        admin_token_headers,
        db_session,
        test_admin_user,
        user,
        limiter_ceiling,
    ):
        self._lock_password(client, limiter_ceiling, login_throttle.by_ip)

        _as_admin(client, admin_token_headers).delete(_lockout_url(user.id))
        lockout_watch.report_ended(db_session, now=_after_the_window())

        assert _unlocks(db_session) == [
            ("admin", test_admin_user.id, user.id),
            ("expired", user.id, user.id),
        ]

    def test_one_that_lapsed_before_the_click_is_still_reported(
        self, admin_client: TestClient, db_session, test_admin_user, user
    ):
        lockout_watch.note_lockout(user.id, [(_UsedUp(time.time() - 1), "k")])

        admin_client.delete(_lockout_url(user.id))

        assert _unlocks(db_session) == [
            ("expired", user.id, user.id),
            ("admin", test_admin_user.id, user.id),
        ]

    def test_two_lockouts_between_checks_are_both_reported(self, db_session, user):
        lockout_watch.note_lockout(user.id, [(_UsedUp(time.time() - 1), "k")])
        lockout_watch.note_lockout(user.id, [(_UsedUp(time.time() + 60), "k")])

        lockout_watch.report_ended(db_session, now=time.time() + 120)

        assert len(_unlocks(db_session)) == 2

    def test_a_restart_records_the_lockouts_it_ends(
        self, client: TestClient, db_session, user, limiter_ceiling
    ):
        self._lock_password(client, limiter_ceiling)

        lockout_watch.report_restart(db_session)
        lockout_watch.report_ended(db_session, now=_after_the_window())

        assert _unlocks(db_session) == [("restart", user.id, user.id)]

    def test_history_shows_how_each_lockout_ended(
        self,
        client: TestClient,
        admin_token_headers,
        db_session,
        user,
        limiter_ceiling,
    ):
        other = make_user(db_session, "neighbour")
        self._lock_password(client, limiter_ceiling)
        _as_admin(client, admin_token_headers).delete(_lockout_url(user.id))
        client.delete(_lockout_url(other.id))

        items = client.get(_history_url(user.id)).json()["data"]["items"]

        unlocks = [i for i in items if i["action"] == "sign_in_lockout_cleared"]
        assert [i["description"] for i in unlocks] == [
            "Sign-in lockout cleared by an administrator: recoverme"
        ]

    def test_entries_say_how_and_whose_so_the_screen_can_word_them(
        self,
        client: TestClient,
        admin_token_headers,
        db_session,
        test_admin_user,
        user,
        limiter_ceiling,
    ):
        self._lock_password(client, limiter_ceiling)
        lockout_watch.report_ended(db_session, now=_after_the_window())
        # As written before causes were recorded: only an administrator made these
        db_session.add(
            ActivityLog(
                action=ActionType.SIGN_IN_LOCKOUT_CLEARED,
                entity_type="user",
                entity_id=user.id,
                user_id=test_admin_user.id,
                description="Sign-in lockout cleared by an administrator: recoverme",
                timestamp=datetime(2026, 1, 1),
            )
        )
        db_session.commit()
        expected = [("expired", "recoverme"), ("admin", "recoverme")]

        def lockouts(items):
            return [
                (i["lockout_end_cause"], i["lockout_username"])
                for i in items
                if i["action"] == "sign_in_lockout_cleared"
            ]

        _as_admin(client, admin_token_headers)
        history = client.get(_history_url(user.id)).json()["data"]["items"]
        audit = client.get(
            "/api/v1/admin/activity-log",
            params={"action": "sign_in_lockout_cleared"},
        ).json()["items"]
        recent = client.get(
            "/api/v1/admin/dashboard/recent-activity",
            params={"action_filter": "sign_in_lockout_cleared"},
        ).json()

        assert lockouts(history) == expected
        assert lockouts(audit) == expected
        assert [
            (i["lockout_end_cause"], i["lockout_username"]) for i in recent
        ] == expected
        others = client.get(_history_url(user.id)).json()["data"]["items"]
        assert all(
            i["lockout_end_cause"] is None
            for i in others
            if i["action"] != "sign_in_lockout_cleared"
        )
