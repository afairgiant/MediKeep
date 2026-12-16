"""Tests for how files and full restores replace the uploads directory (#1259)."""

import asyncio
import errno
import json
import os
import threading
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import settings
from app.services import restore_service as restore_module
from app.services.backup_service import BackupService
from app.services.imaging_storage import IMPORT_STAGING_DIR
from app.services.restore_service import RestoreService
from tests.utils.log_output import records_with_event

OLD_FILES = {
    "existing.pdf": b"old",
    "photos/patient.jpg": b"old-photo",
    "photos/trash/not-the-trash.jpg": b"user folder named trash",
}
TRASH_FILE = "trash/deleted.pdf"


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    """An uploads directory that behaves like a mount point: it cannot be removed."""
    upload_dir = tmp_path / "uploads"
    for relative, content in {**OLD_FILES, TRASH_FILE: b"soft-deleted"}.items():
        path = upload_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    monkeypatch.setattr(settings, "TRASH_DIR", upload_dir / "trash")

    real_rmdir = os.rmdir

    def rmdir(path, *args, **kwargs):
        if Path(path).resolve() == upload_dir.resolve():
            raise OSError(errno.EBUSY, "Device or resource busy", str(path))
        return real_rmdir(path, *args, **kwargs)

    monkeypatch.setattr(os, "rmdir", rmdir)
    return upload_dir


@pytest.fixture
def service(uploads, tmp_path):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    svc = RestoreService(MagicMock())
    svc.upload_dir = uploads
    svc.backup_dir = backup_dir
    svc._restore_database = AsyncMock(return_value={"restored_size": 0})
    return svc


def _zip(path: Path, members: dict, compression=zipfile.ZIP_DEFLATED) -> Path:
    with zipfile.ZipFile(path, "w", compression) as zipf:
        for name, content in members.items():
            zipf.writestr(name, content)
    return path


def _corrupted_zip(path: Path, members: dict) -> Path:
    """A ZIP whose central directory is intact but whose member data fails its CRC."""
    _zip(path, members, zipfile.ZIP_STORED)
    path.write_bytes(path.read_bytes().replace(b"intact-content", b"damaged-conten"))
    return path


def _archive_members(kind, files):
    members = {f"uploads/{k}": v for k, v in files.items()}
    if kind == "full":
        members.update({"database.sql": "-- dump", "backup_manifest.json": "{}"})
    return members


def _backup(tmp_path, kind, files):
    return _zip(tmp_path / f"{kind}.zip", _archive_members(kind, files))


def _contents(upload_dir: Path) -> dict:
    return {
        p.relative_to(upload_dir).as_posix(): p.read_bytes()
        for p in upload_dir.rglob("*")
        if p.is_file()
    }


def _working_dirs(upload_dir: Path) -> list:
    return [p for p in upload_dir.iterdir() if p.name.startswith(".restore-")]


def _assert_untouched(upload_dir: Path):
    assert _contents(upload_dir) == {**OLD_FILES, TRASH_FILE: b"soft-deleted"}
    assert not _working_dirs(upload_dir)


async def _restore(service, kind, backup):
    if kind == "full":
        return await service._restore_full_backup(backup)
    return await service._restore_files(backup)


@pytest.mark.parametrize("kind", ["full", "files"])
class TestRestoreReplacesUploadsInPlace:
    @pytest.mark.asyncio
    async def test_replaces_contents_of_mounted_directory(
        self, service, uploads, tmp_path, kind
    ):
        backup = _backup(tmp_path, kind, {"restored.pdf": "new", "a/b.txt": "nested"})

        result = await _restore(service, kind, backup)

        assert result["success"] is True
        count_key = "files_restored" if kind == "full" else "restored_files"
        assert result[count_key] == 2
        contents = _contents(uploads)
        assert contents["restored.pdf"] == b"new"
        assert contents["a/b.txt"] == b"nested"
        for relative in OLD_FILES:
            assert relative not in contents

    @pytest.mark.asyncio
    async def test_keeps_trash_directory(self, service, uploads, tmp_path, kind):
        backup = _backup(
            tmp_path, kind, {"restored.pdf": "new", "trash/from-archive.pdf": "x"}
        )

        await _restore(service, kind, backup)

        contents = _contents(uploads)
        assert contents[TRASH_FILE] == b"soft-deleted"
        assert "trash/from-archive.pdf" not in contents

    @pytest.mark.asyncio
    async def test_keeps_nested_trash_directory(
        self, service, uploads, tmp_path, kind, monkeypatch
    ):
        monkeypatch.setattr(settings, "TRASH_DIR", uploads / "photos" / "trash")

        await _restore(service, kind, _backup(tmp_path, kind, {"photos/new.jpg": "n"}))

        contents = _contents(uploads)
        assert contents["photos/trash/not-the-trash.jpg"] == b"user folder named trash"
        assert contents["photos/new.jpg"] == b"n"
        assert "photos/patient.jpg" not in contents

    @pytest.mark.asyncio
    async def test_leaves_no_working_directories_behind(
        self, service, uploads, tmp_path, kind
    ):
        await _restore(service, kind, _backup(tmp_path, kind, {"restored.pdf": "new"}))

        assert not _working_dirs(uploads)
        assert not list(uploads.parent.glob("uploads_backup_*"))

    @pytest.mark.asyncio
    async def test_path_escaping_uploads_is_rejected_before_anything_changes(
        self, service, uploads, tmp_path, kind
    ):
        backup = _backup(tmp_path, kind, {"../escaped.txt": "x"})

        with pytest.raises(Exception, match="Unsafe path"):
            await _restore(service, kind, backup)

        _assert_untouched(uploads)
        assert not (uploads.parent / "escaped.txt").exists()
        service._restore_database.assert_not_awaited()

    @pytest.mark.parametrize(
        "name",
        [
            "photos/../../outside-uploads.txt",
            "../uploads/inside-uploads-outside-staging.txt",
            "/etc/absolute.txt",
            "C:/drive.txt",
            "c:drive-relative.txt",
            "photos\\..\\..\\backslash.txt",
        ],
    )
    @pytest.mark.asyncio
    async def test_unsafe_member_names_are_rejected_before_anything_changes(
        self, service, uploads, tmp_path, kind, name
    ):
        backup = _backup(tmp_path, kind, {name: "x"})

        with pytest.raises(Exception, match="Unsafe path"):
            await _restore(service, kind, backup)

        _assert_untouched(uploads)
        service._restore_database.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_dot_segments_cannot_bypass_the_trash_exclusion(
        self, service, uploads, tmp_path, kind
    ):
        backup = _backup(tmp_path, kind, {"./trash/sneaky.pdf": "x", "ok.pdf": "y"})

        await _restore(service, kind, backup)

        contents = _contents(uploads)
        assert "trash/sneaky.pdf" not in contents
        assert contents[TRASH_FILE] == b"soft-deleted"

    @pytest.mark.asyncio
    async def test_file_in_place_of_a_trash_parent_is_rejected_before_anything_changes(
        self, service, uploads, tmp_path, kind, monkeypatch
    ):
        monkeypatch.setattr(settings, "TRASH_DIR", uploads / "photos" / "trash")
        backup = _backup(tmp_path, kind, {"photos": "a file, not a folder"})

        with pytest.raises(Exception, match="holds the trash"):
            await _restore(service, kind, backup)

        _assert_untouched(uploads)
        service._restore_database.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_earlier_restore_work_directories_are_left_alone(
        self, service, uploads, tmp_path, kind
    ):
        held = uploads / ".restore-previous-earlier" / "only-copy.pdf"
        held.parent.mkdir()
        held.write_bytes(b"from a failed restore")
        backup = _backup(
            tmp_path, kind, {"restored.pdf": "new", ".restore-staging-x/a.pdf": "z"}
        )

        await _restore(service, kind, backup)

        contents = _contents(uploads)
        assert contents[".restore-previous-earlier/only-copy.pdf"] == (
            b"from a failed restore"
        )
        assert ".restore-staging-x/a.pdf" not in contents
        assert contents["restored.pdf"] == b"new"

    @pytest.mark.asyncio
    async def test_running_imaging_import_staging_is_left_alone(
        self, service, uploads, tmp_path, kind
    ):
        upload = uploads / IMPORT_STAGING_DIR / "job" / "upload"
        upload.parent.mkdir(parents=True)
        upload.write_bytes(b"queued import")

        await _restore(service, kind, _backup(tmp_path, kind, {"restored.pdf": "new"}))

        assert upload.read_bytes() == b"queued import"

    @pytest.mark.asyncio
    async def test_corrupt_archive_is_rejected_before_anything_changes(
        self, service, uploads, tmp_path, kind
    ):
        backup = _corrupted_zip(
            tmp_path / f"{kind}.zip",
            _archive_members(kind, {"restored.pdf": "intact-content"}),
        )

        with pytest.raises(Exception, match="CRC"):
            await _restore(service, kind, backup)

        _assert_untouched(uploads)
        service._restore_database.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_member_that_cannot_be_written_changes_nothing(
        self, service, uploads, tmp_path, kind
    ):
        backup = _backup(tmp_path, kind, {"a": "file", "a/b": "file below a file"})

        with pytest.raises(Exception):
            await _restore(service, kind, backup)

        _assert_untouched(uploads)
        service._restore_database.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_cancelled_extraction_removes_its_staging_directory(
        self, service, uploads, tmp_path, kind
    ):
        extracted, resume = threading.Event(), threading.Event()
        real_stage = service._stage_uploads

        def pause_after_extracting(*args):
            result = real_stage(*args)
            extracted.set()
            resume.wait(timeout=10)
            return result

        backup = _backup(tmp_path, kind, {"restored.pdf": "new"})
        with patch.object(service, "_stage_uploads", pause_after_extracting):
            task = asyncio.create_task(_restore(service, kind, backup))
            assert await asyncio.to_thread(extracted.wait, 10)
            task.cancel()
            await asyncio.sleep(0)
            resume.set()
            with pytest.raises(asyncio.CancelledError):
                await task

        _assert_untouched(uploads)
        service._restore_database.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_failed_swap_keeps_previous_files(
        self, service, uploads, tmp_path, kind
    ):
        backup = _backup(tmp_path, kind, {"restored.pdf": "new"})
        real_move = restore_module._move_contents

        def fail_moving_staged_files_in(source, *args, **kwargs):
            if source.name.startswith(".restore-staging-"):
                raise PermissionError("file is locked")
            return real_move(source, *args, **kwargs)

        with patch.object(
            restore_module, "_move_contents", fail_moving_staged_files_in
        ):
            with pytest.raises(Exception, match="previous files are in"):
                await _restore(service, kind, backup)

        (previous,) = [
            p for p in _working_dirs(uploads) if p.name.startswith(".restore-previous-")
        ]
        held = _contents(previous)
        for relative, content in OLD_FILES.items():
            assert held[relative] == content


@pytest.mark.parametrize("name", ["notes:2024/a.pdf", "a/b:c.pdf"])
def test_colon_outside_a_drive_prefix_is_a_safe_member_name(name):
    assert restore_module._safe_member_path(name).as_posix() == name


class TestFullRestore:
    @pytest.mark.asyncio
    async def test_backup_without_uploads_leaves_files_alone(
        self, service, uploads, tmp_path
    ):
        result = await service._restore_full_backup(_backup(tmp_path, "full", {}))

        assert result["files_restored"] == 0
        _assert_untouched(uploads)
        service._restore_database.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_zip_holding_only_a_database_leaves_files_alone(
        self, service, uploads, tmp_path
    ):
        backup = _zip(tmp_path / "db_only.zip", {"database.sql": "-- dump"})

        await service._restore_full_backup(backup)

        _assert_untouched(uploads)
        service._restore_database.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_manifest_listing_files_with_no_files_empties_uploads(
        self, service, uploads, tmp_path
    ):
        manifest = json.dumps({"components": {"database": "x", "files": "uploads/"}})
        backup = _zip(
            tmp_path / "full.zip",
            {"database.sql": "-- dump", "backup_manifest.json": manifest},
        )

        result = await service._restore_full_backup(backup)

        assert result["files_restored"] == 0
        assert _contents(uploads) == {TRASH_FILE: b"soft-deleted"}

    @pytest.mark.asyncio
    async def test_missing_database_dump_changes_nothing(
        self, service, uploads, tmp_path
    ):
        backup = _zip(tmp_path / "full.zip", {"uploads/restored.pdf": "new"})

        with pytest.raises(Exception, match="Database backup not found"):
            await service._restore_full_backup(backup)

        _assert_untouched(uploads)

    @pytest.mark.asyncio
    async def test_database_failure_leaves_files_alone(
        self, service, uploads, tmp_path
    ):
        service._restore_database.side_effect = Exception("psql failed")

        with pytest.raises(Exception, match="psql failed"):
            await service._restore_full_backup(
                _backup(tmp_path, "full", {"restored.pdf": "new"})
            )

        _assert_untouched(uploads)

    @pytest.mark.asyncio
    async def test_dump_is_restored_from_a_removed_subdirectory(
        self, service, tmp_path
    ):
        await service._restore_full_backup(_backup(tmp_path, "full", {}))

        dump, _ = service._restore_database.await_args.args
        assert dump.parent.parent == service.backup_dir
        assert not list(service.backup_dir.iterdir())


class TestFullRestoreCancellation:
    @pytest.mark.asyncio
    async def test_cancel_during_database_restore_still_swaps_uploads(
        self, service, uploads, tmp_path
    ):
        started, release = asyncio.Event(), asyncio.Event()

        async def slow_database_restore(_dump, _restore_list):
            started.set()
            await release.wait()
            return {"restored_size": 0}

        service._restore_database = slow_database_restore
        backup = _backup(tmp_path, "full", {"restored.pdf": "new"})

        task = asyncio.create_task(service._restore_full_backup(backup))
        await started.wait()
        task.cancel()
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert _contents(uploads)["restored.pdf"] == b"new"
        assert not _working_dirs(uploads)


class TestFullRestorePreview:
    @pytest.fixture(autouse=True)
    def _no_database(self, service):
        service._get_database_stats = AsyncMock(return_value={})

    @pytest.mark.asyncio
    async def test_manifest_listing_files_with_no_files_previews_their_removal(
        self, service, tmp_path
    ):
        manifest = json.dumps({"components": {"database": "x", "files": "uploads/"}})
        backup = _zip(
            tmp_path / "full.zip",
            {"database.sql": "-- dump", "backup_manifest.json": manifest},
        )

        preview = await service._preview_full_restore(backup)

        assert "Files" in preview["affected_data"]["backup_components"]
        assert any("removes the current uploads" in w for w in preview["warnings"])

    @pytest.mark.asyncio
    async def test_backup_without_files_component_previews_no_files(
        self, service, tmp_path
    ):
        preview = await service._preview_full_restore(_backup(tmp_path, "full", {}))

        assert preview["affected_data"]["backup_components"] == ["Database"]
        assert not any("removes the current uploads" in w for w in preview["warnings"])

    @pytest.mark.asyncio
    async def test_uploads_the_restore_skips_are_not_previewed_as_files(
        self, service, uploads, tmp_path
    ):
        backup = _zip(
            tmp_path / "full.zip",
            {
                "database.dump": "PGDMP",
                "uploads/.restore-staging-20260101_000000_000000/a.pdf": "x",
            },
        )

        preview = await service._preview_full_restore(backup)

        assert preview["affected_data"]["backup_components"] == ["Database"]
        assert preview["affected_data"]["backup_files_count"] == 0
        assert "This will restore BOTH database and files" not in preview["warnings"]


class TestFilesRestore:
    @pytest.mark.asyncio
    async def test_archive_without_uploads_prefix_still_restores(
        self, service, uploads, tmp_path
    ):
        backup = _zip(tmp_path / "files.zip", {"restored.pdf": "new"})

        result = await service._restore_files(backup)

        assert result["restored_files"] == 1
        assert _contents(uploads)["restored.pdf"] == b"new"

    @pytest.mark.asyncio
    async def test_empty_files_backup_empties_uploads(self, service, uploads, tmp_path):
        result = await service._restore_files(_zip(tmp_path / "files.zip", {}))

        assert result["restored_files"] == 0
        assert _contents(uploads) == {TRASH_FILE: b"soft-deleted"}


class TestBackupExclusionRule:
    @pytest.fixture
    def files_backup(self, tmp_path, monkeypatch):
        db = MagicMock()
        db.add.side_effect = lambda record: setattr(
            record, "created_at", datetime.now()
        )
        backup_service = BackupService(db)
        backup_service.backup_dir = tmp_path / "backups"

        async def _create(upload_dir: Path) -> list:
            monkeypatch.setattr(settings, "UPLOAD_DIR", upload_dir)
            monkeypatch.setattr(settings, "TRASH_DIR", upload_dir / "trash")
            result = await backup_service.create_files_backup("test")
            with zipfile.ZipFile(result["file_path"]) as zipf:
                return sorted(zipf.namelist())

        return _create

    @staticmethod
    def _seed(upload_dir: Path, *relatives: str):
        for relative in relatives:
            path = upload_dir / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")

    @pytest.mark.asyncio
    async def test_parent_directory_named_trash_does_not_empty_the_backup(
        self, tmp_path, files_backup
    ):
        upload_dir = tmp_path / "trash" / "uploads"
        self._seed(upload_dir, "kept.pdf", "trash/deleted.pdf")

        assert await files_backup(upload_dir) == ["uploads/kept.pdf"]

    @pytest.mark.asyncio
    async def test_only_the_configured_trash_is_skipped(self, tmp_path, files_backup):
        upload_dir = tmp_path / "uploads"
        self._seed(
            upload_dir,
            "photos/trash/user.jpg",
            "trash/deleted.pdf",
            ".restore-previous-1/held.pdf",
        )

        assert await files_backup(upload_dir) == [
            "uploads/.restore-previous-1/held.pdf",
            "uploads/photos/trash/user.jpg",
        ]

    @pytest.mark.asyncio
    async def test_restore_staging_is_skipped_while_a_failed_extraction_removes_it(
        self, tmp_path, files_backup
    ):
        upload_dir = tmp_path / "uploads"
        self._seed(
            upload_dir,
            "kept.pdf",
            ".restore-staging-1/partial.pdf",
            ".restore-previous-1/held.pdf",
        )
        real_write = zipfile.ZipFile.write

        def write_racing_cleanup(zipf, filename, *args, **kwargs):
            if ".restore-staging-" in str(filename):
                raise FileNotFoundError(filename)
            return real_write(zipf, filename, *args, **kwargs)

        with patch.object(zipfile.ZipFile, "write", write_racing_cleanup):
            names = await files_backup(upload_dir)

        assert names == ["uploads/.restore-previous-1/held.pdf", "uploads/kept.pdf"]

    @pytest.mark.asyncio
    async def test_unreadable_directory_fails_the_backup(
        self, tmp_path, files_backup, monkeypatch
    ):
        upload_dir = tmp_path / "uploads"
        self._seed(upload_dir, "kept.pdf", "locked/a.pdf")
        real_scandir = os.scandir

        def scandir(path="."):
            if Path(path).name == "locked":
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return real_scandir(path)

        monkeypatch.setattr(os, "scandir", scandir)

        with pytest.raises(Exception, match="Permission denied"):
            await files_backup(upload_dir)

    @pytest.mark.asyncio
    async def test_empty_uploads_directory_is_an_empty_backup(
        self, tmp_path, files_backup
    ):
        upload_dir = tmp_path / "uploads"
        upload_dir.mkdir()

        assert await files_backup(upload_dir) == []


class _FakeAdvisoryLock:
    """Advisory lock state of a fake Postgres engine, shared by all its connections."""

    def __init__(self):
        self.held = False
        self.fail_unlock = False
        self.conn = MagicMock()
        self.conn.execute.side_effect = self._execute

    def _execute(self, statement, params=None):
        sql = str(statement)
        result = MagicMock()
        if "pg_try_advisory_lock" in sql:
            result.scalar.return_value = not self.held
            self.held = True
        elif "pg_advisory_unlock" in sql:
            if self.fail_unlock:
                raise RuntimeError("connection lost")
            self.held = False
        return result


class TestExecuteRestore:
    BACKUP_ID = 42

    @pytest.fixture
    def run_execute(self, service, tmp_path):
        backup = _backup(tmp_path, "full", {"restored.pdf": "new"})
        service.db.query.return_value.filter.return_value.first.return_value = (
            SimpleNamespace(backup_type="full", status="created", file_path=str(backup))
        )
        token = f"restore_{self.BACKUP_ID}_{datetime.now().strftime('%Y%m%d')}"

        async def _run(safety_backup: Path):
            backup_service = MagicMock()
            backup_service.create_full_backup = AsyncMock(
                return_value={"id": 7, "file_path": str(safety_backup)}
            )
            with patch.object(
                restore_module, "BackupService", return_value=backup_service
            ):
                return await service.execute_restore(self.BACKUP_ID, token)

        return _run

    @pytest.fixture
    def good_safety_backup(self, tmp_path):
        return _zip(tmp_path / "safety.zip", {"database.sql": "-- dump"})

    @pytest.fixture
    def postgres_lock(self, monkeypatch):
        lock = _FakeAdvisoryLock()
        fake_engine = MagicMock()
        fake_engine.dialect.name = "postgresql"
        fake_engine.connect.return_value.__enter__.return_value = lock.conn
        monkeypatch.setattr(restore_module, "engine", fake_engine)
        return lock

    @pytest.mark.asyncio
    async def test_restore_is_rejected_while_another_holds_the_lock(
        self, service, uploads, run_execute, good_safety_backup, postgres_lock
    ):
        postgres_lock.held = True

        with pytest.raises(restore_module.RestoreInProgressError):
            await run_execute(good_safety_backup)

        _assert_untouched(uploads)
        service._restore_database.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_lock_is_released_after_restore(
        self, run_execute, good_safety_backup, postgres_lock
    ):
        await run_execute(good_safety_backup)

        conn = postgres_lock.conn
        conn.execution_options.assert_called_once_with(isolation_level="AUTOCOMMIT")
        statements = [str(c.args[0]) for c in conn.execute.call_args_list]
        assert statements[0].startswith("SELECT pg_try_advisory_lock")
        assert statements[-1].startswith("SELECT pg_advisory_unlock")
        assert not postgres_lock.held

    @pytest.mark.asyncio
    async def test_failed_unlock_keeps_the_restore_result(
        self, run_execute, good_safety_backup, postgres_lock, caplog
    ):
        postgres_lock.fail_unlock = True

        with caplog.at_level("ERROR"):
            result = await run_execute(good_safety_backup)

        assert result["safety_backup_id"] == 7
        postgres_lock.conn.invalidate.assert_called_once()
        assert records_with_event(caplog, "restore_lock_release_failed")

    @pytest.mark.asyncio
    async def test_failed_unlock_keeps_the_restore_error(
        self, service, run_execute, good_safety_backup, postgres_lock
    ):
        postgres_lock.fail_unlock = True
        service._restore_database.side_effect = Exception("psql failed")

        with pytest.raises(Exception, match="psql failed"):
            await run_execute(good_safety_backup)

    @pytest.mark.asyncio
    async def test_cancelled_restore_holds_the_lock_until_the_swap_stops(
        self, uploads, run_execute, good_safety_backup, postgres_lock, caplog
    ):
        moved, resume = threading.Event(), threading.Event()
        real_move = restore_module._move_contents

        def pause_after_first_move(*args):
            real_move(*args)
            if not moved.is_set():
                moved.set()
                resume.wait(timeout=10)

        with patch.object(
            restore_module, "_move_contents", pause_after_first_move
        ), caplog.at_level("ERROR"):
            first = asyncio.create_task(run_execute(good_safety_backup))
            assert await asyncio.to_thread(moved.wait, 10)
            first.cancel()
            await asyncio.sleep(0)

            with pytest.raises(restore_module.RestoreInProgressError):
                await run_execute(good_safety_backup)
            assert postgres_lock.held

            resume.set()
            with pytest.raises(asyncio.CancelledError):
                await first

        assert not postgres_lock.held
        assert _contents(uploads)["restored.pdf"] == b"new"
        assert not records_with_event(caplog, "restore_incomplete")

    @pytest.mark.asyncio
    async def test_swap_failing_after_cancellation_names_the_safety_backup(
        self, service, run_execute, good_safety_backup, caplog
    ):
        started, resume = threading.Event(), threading.Event()

        def fail_after_cancellation(_staging):
            service._data_changed = True
            started.set()
            resume.wait(timeout=10)
            raise RuntimeError("swap failed")

        with patch.object(
            service, "_swap_in_staged_uploads", side_effect=fail_after_cancellation
        ), caplog.at_level("ERROR"):
            task = asyncio.create_task(run_execute(good_safety_backup))
            assert await asyncio.to_thread(started.wait, 10)
            task.cancel()
            await asyncio.sleep(0)
            resume.set()
            with pytest.raises(asyncio.CancelledError):
                await task

        (hint,) = records_with_event(caplog, "restore_incomplete")
        assert "safety backup 7" in hint.getMessage()

    @pytest.mark.asyncio
    async def test_truncated_safety_backup_aborts_restore(
        self, service, uploads, tmp_path, run_execute, good_safety_backup
    ):
        good_safety_backup.write_bytes(good_safety_backup.read_bytes()[:-30])

        with pytest.raises(Exception, match="cannot be opened"):
            await run_execute(good_safety_backup)

        _assert_untouched(uploads)
        service._restore_database.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_safety_backup_with_damaged_dump_aborts_restore(
        self, service, uploads, tmp_path, run_execute
    ):
        safety = _corrupted_zip(
            tmp_path / "safety.zip", {"database.sql": "intact-content"}
        )

        with pytest.raises(Exception, match="database.sql is damaged"):
            await run_execute(safety)

        _assert_untouched(uploads)
        service._restore_database.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_safety_backup_without_database_aborts_restore(
        self, service, uploads, tmp_path, run_execute
    ):
        safety = _zip(tmp_path / "safety.zip", {"uploads/a.pdf": "x"})

        with pytest.raises(Exception, match="no database dump"):
            await run_execute(safety)

        _assert_untouched(uploads)

    @pytest.mark.asyncio
    async def test_readable_safety_backup_proceeds(
        self, run_execute, good_safety_backup
    ):
        result = await run_execute(good_safety_backup)

        assert result["success"] is True
        assert result["safety_backup_id"] == 7

    @pytest.mark.asyncio
    async def test_failure_before_any_change_gives_no_rollback_hint(
        self, service, run_execute, good_safety_backup, caplog
    ):
        service._restore_database.side_effect = Exception("connection refused")

        with caplog.at_level("ERROR"), pytest.raises(Exception):
            await run_execute(good_safety_backup)

        assert not records_with_event(caplog, "restore_incomplete")

    @pytest.mark.asyncio
    async def test_failure_after_changes_names_the_safety_backup(
        self, service, run_execute, good_safety_backup, caplog
    ):
        def change_then_fail(_staging):
            service._data_changed = True
            raise RuntimeError("swap failed")

        with patch.object(
            service, "_swap_in_staged_uploads", side_effect=change_then_fail
        ):
            with caplog.at_level("ERROR"), pytest.raises(Exception):
                await run_execute(good_safety_backup)

        (hint,) = records_with_event(caplog, "restore_incomplete")
        assert "safety backup 7" in hint.getMessage()
