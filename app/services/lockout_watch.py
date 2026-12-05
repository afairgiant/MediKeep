"""Records the end of a sign-in lockout.

A lockout lives in memory and lapses on its own, so nothing happens at the moment
it ends. Each one is noted with the time it will end, and a short interval job
writes the entry once that time has passed. Like the limits themselves, what is
noted here belongs to this process.
"""

import asyncio
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session

from app.api.activity_logging import safe_log_activity
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.core.utils.rate_limit import LimitedKey
from app.models.activity_log import ActionType, EntityType
from app.models.user import User

logger = get_logger(__name__, "app")
security_logger = get_logger(__name__, "security")

CHECK_SECONDS = 15
JOB_ID = "sign_in_lockout_watch"


class EndCause:
    """Why a lockout ended without anyone clearing it."""

    EXPIRED = "expired"
    RESTART = "restart"


_MESSAGES = {
    EndCause.EXPIRED: "Sign-in lockout ended automatically",
    EndCause.RESTART: "Sign-in lockout ended by a server restart",
}
_EVENTS = {
    EndCause.EXPIRED: "sign_in_lockout_expired",
    EndCause.RESTART: "sign_in_lockout_ended_by_restart",
}


@dataclass
class _Lockout:
    ends: float  # unix time
    limits: list[LimitedKey]


# Per user id, oldest first: one may have lapsed, unreported, before the next began
_pending: dict[int, list[_Lockout]] = {}
_lock = threading.RLock()


def note_lockout(user_id: int, limits: Sequence[LimitedKey]) -> None:
    """Remember that the user is locked out, if any of limits is used up.

    The end is fixed from here on: nothing more is counted while a limit is full.
    """
    full = [
        (limiter, key)
        for limiter, key in limits
        if limiter.get_remaining_requests(key) == 0
    ]
    if not full:
        return
    ends = max(limiter.get_reset_time(key) for limiter, key in full)
    with _lock:
        lockouts = _pending.setdefault(user_id, [])
        if lockouts and lockouts[-1].ends > time.time():
            # Still locked out: one lockout, which now ends at the later time
            lockouts[-1].ends = max(lockouts[-1].ends, ends)
            lockouts[-1].limits += full
        else:
            lockouts.append(_Lockout(ends, full))


def forget_cleared(user_id: int) -> None:
    """Call after an administrator cleared the user's limits.

    The clearing has its own entry. A limit that could not be cleared, such as
    one on a network address, stays noted until it lapses.
    """
    with _lock:
        lockouts = _pending.pop(user_id, [])
        note_lockout(user_id, [pair for item in lockouts for pair in item.limits])


def _record(db: Session, user_id: int, ended: float, cause: str) -> None:
    user = db.get(User, user_id)
    if user is None:
        return
    username = user.username
    message = f"{_MESSAGES[cause]}: {username}"
    # user_id is the account itself, as on the entry that recorded the lockout
    safe_log_activity(
        db=db,
        action=ActionType.SIGN_IN_LOCKOUT_CLEARED,
        entity_type=EntityType.USER,
        entity_obj=user,
        user_id=user_id,
        description=message,
        metadata={
            "cause": cause,
            "ended_at": datetime.fromtimestamp(ended, timezone.utc).isoformat(),
        },
    )
    security_logger.warning(
        message,
        extra={
            LogFields.CATEGORY: "security",
            LogFields.EVENT: _EVENTS[cause],
            LogFields.USER_ID: user_id,
            "username": username,
        },
    )


def report_ended(db: Session, now: Optional[float] = None) -> None:
    """Write an entry for every noted lockout that has ended."""
    now = time.time() if now is None else now
    due = []
    with _lock:
        for user_id, lockouts in list(_pending.items()):
            due += [(user_id, item.ends) for item in lockouts if item.ends <= now]
            remaining = [item for item in lockouts if item.ends > now]
            if remaining:
                _pending[user_id] = remaining
            else:
                del _pending[user_id]
    for user_id, ended in due:
        _record(db, user_id, ended, EndCause.EXPIRED)


def report_restart(db: Session) -> None:
    """Write an entry for every lockout the shutting down server still holds."""
    report_ended(db)
    with _lock:
        held = list(_pending)
        _pending.clear()
    for user_id in held:
        _record(db, user_id, time.time(), EndCause.RESTART)


def reset() -> None:
    """Forget everything noted. For tests."""
    with _lock:
        _pending.clear()


def _in_new_session(report) -> None:
    from app.core.database.database import SessionLocal

    if not _pending:
        return
    db = SessionLocal()
    try:
        report(db)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        db.rollback()
        logger.error(
            "Could not record the end of a sign-in lockout",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "sign_in_lockout_watch_failed",
                LogFields.ERROR: str(exc),
            },
        )
    finally:
        db.close()


class LockoutWatchService:
    """Singleton APScheduler wrapper that reports lapsed lockouts."""

    _instance: Optional["LockoutWatchService"] = None

    def __init__(self) -> None:
        self._scheduler: Optional[AsyncIOScheduler] = None

    @classmethod
    def get_instance(cls) -> "LockoutWatchService":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    async def start(self) -> None:
        self._scheduler = AsyncIOScheduler()
        self._scheduler.start()
        self._scheduler.add_job(
            self.run,
            trigger=IntervalTrigger(seconds=CHECK_SECONDS),
            id=JOB_ID,
            name="Sign-in lockout watch",
            coalesce=True,
            max_instances=1,
        )

    async def shutdown(self) -> None:
        """Stop checking, and record the lockouts the restart is about to end.

        Does nothing unless started, so a server that never ran it writes nothing.
        """
        if self._scheduler is None or not self._scheduler.running:
            return
        self._scheduler.shutdown(wait=False)
        self._scheduler = None
        await asyncio.to_thread(_in_new_session, report_restart)

    async def run(self) -> None:
        await asyncio.to_thread(_in_new_session, report_ended)
