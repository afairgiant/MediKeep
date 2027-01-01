"""Record which rows a piece of code asks to lock.

SQLite ignores row locks, so the deadlocks these orders prevent cannot happen in the
tests; what can be checked is which tables are locked, and in what order.
"""

from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.orm import Session


@contextmanager
def recorded_locks():
    """The table of each locking query run inside the block, in order."""
    locked = []

    def note(state):
        if getattr(state.statement, "_for_update_arg", None) is not None:
            locked.append(state.statement.get_final_froms()[0].name)

    event.listen(Session, "do_orm_execute", note)
    try:
        yield locked
    finally:
        event.remove(Session, "do_orm_execute", note)
