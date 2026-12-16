"""Bulk attachment import runs: what a run lets in, and for how long."""

from app.core.utils import ephemeral_store
from app.services import imaging_import_runs
from app.services.imaging_import_runs import ImportRunRegistry


def test_a_run_lets_each_of_its_files_in_once_for_its_user():
    runs = ImportRunRegistry()
    run_id = runs.start(1, [10, 11])

    assert runs.claim(run_id, 1, 10)
    assert not runs.claim(run_id, 1, 10)
    assert not runs.claim(run_id, 2, 11)
    assert not runs.claim(run_id, 1, 12)
    assert not runs.claim("unknown", 1, 11)
    assert runs.claim(run_id, 1, 11)


def test_a_released_file_can_be_claimed_again():
    runs = ImportRunRegistry()
    run_id = runs.start(1, [10])
    runs.claim(run_id, 1, 10)

    runs.release(run_id, 1, 10)

    assert runs.claim(run_id, 1, 10)


def test_a_run_expires(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(ephemeral_store.time, "monotonic", lambda: clock[0])
    runs = ImportRunRegistry()
    run_id = runs.start(1, [10, 11])
    assert runs.claim(run_id, 1, 10)

    clock[0] += imaging_import_runs.RUN_RETENTION_SECONDS + 1

    assert not runs.claim(run_id, 1, 11)
