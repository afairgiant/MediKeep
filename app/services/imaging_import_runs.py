"""Bulk attachment imports, each counted once against the imaging import limit.

A run names the attachments it covers; each one can then be imported under the run
without counting again. Runs live in process memory, like the import jobs.
"""

from dataclasses import dataclass
from typing import Iterable, Set

from app.core.utils.ephemeral_store import EphemeralStore

# Long enough for a run of large archives imported one after another
RUN_RETENTION_SECONDS = 6 * 60 * 60
MAX_RUNS = 1000


@dataclass
class ImportRun:
    user_id: int
    file_ids: Set[int]


class ImportRunRegistry:
    """Tracks which attachments each run may still import. Thread-safe."""

    def __init__(self) -> None:
        self._store = EphemeralStore(RUN_RETENTION_SECONDS, MAX_RUNS)

    def start(self, user_id: int, file_ids: Iterable[int]) -> str:
        """Open a run for file_ids and return its id."""
        return self._store.put(ImportRun(user_id=user_id, file_ids=set(file_ids)))

    def claim(self, run_id: str, user_id: int, file_id: int) -> bool:
        """Take file_id out of the user's run; False when the run does not cover it."""
        entry = self._store.take(run_id)
        if entry is None:
            return False
        run: ImportRun = entry.value
        claimed = run.user_id == user_id and file_id in run.file_ids
        if claimed:
            run.file_ids.discard(file_id)
        self._store.put_back(run_id, entry)
        return claimed

    def release(self, run_id: str, user_id: int, file_id: int) -> None:
        """Give a claimed file back to its run, for an import that never queued."""
        entry = self._store.take(run_id)
        if entry is None:
            return
        run: ImportRun = entry.value
        if run.user_id == user_id:
            run.file_ids.add(file_id)
        self._store.put_back(run_id, entry)


import_runs = ImportRunRegistry()
