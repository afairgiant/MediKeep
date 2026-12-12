"""Plain SQL restores, uploaded or not, unless it switches database; archives restore."""

import subprocess
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.database.postgres_tools import PostgresClientError
from app.services.restore_service import (
    EMPTY_ARCHIVE_REFUSED_MESSAGE,
    MISTYPED_FILES_BACKUP_MESSAGE,
    SQL_CONNECT_REFUSED_MESSAGE,
    RestoreRefusedError,
    RestoreService,
)

BACKUP_ID = 42
TOO_NEW = "pg_restore: error: unsupported version (1.17) in file header"
MANIFEST = '{"components": {"database": "database.dump"}}'
TOC = "218; 1259 16392 TABLE public patients medapp\n"


def _zip(path: Path, members: dict) -> Path:
    with zipfile.ZipFile(path, "w") as zipf:
        for name, content in members.items():
            zipf.writestr(name, content)
    return path


def _write(path: Path, content: bytes) -> Path:
    path.write_bytes(content)
    return path


# (backup type, file name, builder) for each payload shape.
PAYLOADS = {
    "bare_sql": (
        "database",
        "database.sql",
        lambda p: _write(p, b"SELECT 1;"),
    ),
    "zip_sql": (
        "full",
        "full.zip",
        lambda p: _zip(p, {"database.sql": "SELECT 1;", "backup_manifest.json": "{}"}),
    ),
    "bare_dump": (
        "database",
        "database.dump",
        lambda p: _write(p, b"PGDMP"),
    ),
    "renamed_dump": (
        "database",
        "database.sql",
        lambda p: _write(p, b"PGDMP\x01\x0e"),
    ),
    "zip_dump": (
        "full",
        "full.zip",
        lambda p: _zip(p, {"database.dump": "PGDMP", "backup_manifest.json": MANIFEST}),
    ),
    "zip_renamed_dump": (
        "full",
        "full.zip",
        lambda p: _zip(p, {"database.sql": "PGDMP\x01", "backup_manifest.json": "{}"}),
    ),
    "zip_both": (
        "full",
        "full.zip",
        lambda p: _zip(p, {"database.sql": "SELECT 1;", "database.dump": "PGDMP"}),
    ),
    "files_with_db": (
        "files",
        "files.zip",
        lambda p: _zip(p, {"database.dump": "PGDMP", "uploads/a.pdf": "x"}),
    ),
    "bare_sql_connect": (
        "database",
        "database.sql",
        lambda p: _write(p, b"SELECT 1;\n\\connect other\n"),
    ),
    "zip_sql_connect": (
        "full",
        "full.zip",
        lambda p: _zip(p, {"database.sql": "SELECT 1;\n\\connect other\n"}),
    ),
}
PLAIN_SQL = ["bare_sql", "zip_sql"]
SQL_WITH_CONNECT = ["bare_sql_connect", "zip_sql_connect"]
ARCHIVES = ["bare_dump", "renamed_dump", "zip_dump", "zip_renamed_dump", "zip_both"]


@pytest.fixture
def service(tmp_path, conn_params, completed_process):
    service = RestoreService(MagicMock())
    service.backup_dir = tmp_path / "backups"
    service.backup_dir.mkdir()
    service.upload_dir = tmp_path / "uploads"
    service._create_safety_backup = AsyncMock(return_value=7)
    service._check_psql_connection = AsyncMock()
    service._drop_all_tables = AsyncMock()
    service._restore_with_native_psql = AsyncMock()
    service._restore_with_pg_restore = AsyncMock()
    with patch(
        "app.services.restore_service.SecurityValidator.validate_connection_params",
        return_value=conn_params,
    ), patch(
        "app.services.restore_service.pg_restore_binary", return_value="pg_restore"
    ), patch(
        "app.core.database.postgres_tools.installed_client_majors", return_value=[18]
    ), patch(
        "subprocess.run", return_value=completed_process(TOC)
    ):
        yield service


@pytest.fixture
def record(service):
    """Store a backup record for BACKUP_ID; uploaded ones get the server's upload name."""

    def _make(payload: str, status: str, uploaded: bool) -> SimpleNamespace:
        backup_type, name, build = PAYLOADS[payload]
        prefix = f"uploaded_{backup_type}_20261128_100000_" if uploaded else "backup_"
        path = build(service.backup_dir / f"{prefix}{name}")
        row = SimpleNamespace(
            backup_type=backup_type,
            status=status,
            file_path=str(path),
            created_at=datetime.now(),
            size_bytes=path.stat().st_size,
            description="test",
        )
        service.db.query.return_value.filter.return_value.first.return_value = row
        return row

    return _make


async def _execute(service):
    token = service.generate_confirmation_token(BACKUP_ID)
    return await service.execute_restore(BACKUP_ID, token)


def _assert_nothing_changed(service):
    service._create_safety_backup.assert_not_awaited()
    service._drop_all_tables.assert_not_awaited()
    service._restore_with_native_psql.assert_not_awaited()
    service._restore_with_pg_restore.assert_not_awaited()


class TestSqlThatSwitchesDatabaseIsRefused:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", SQL_WITH_CONNECT)
    @pytest.mark.parametrize("uploaded", [True, False])
    async def test_refused_before_the_safety_backup(
        self, service, record, payload, uploaded
    ):
        record(payload, status="uploaded" if uploaded else "created", uploaded=uploaded)

        with pytest.raises(RestoreRefusedError) as exc:
            await _execute(service)

        assert str(exc.value) == SQL_CONNECT_REFUSED_MESSAGE
        _assert_nothing_changed(service)
        service.db.rollback.assert_not_called()


class TestUploadedPlainSqlRestores:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", PLAIN_SQL)
    @pytest.mark.parametrize("status", ["uploaded", "corrupted"])
    async def test_restores_through_restricted_psql(
        self, service, record, payload, status
    ):
        record(payload, status=status, uploaded=True)

        result = await _execute(service)

        assert result["safety_backup_id"] == 7
        (restricted, _), _ = service._restore_with_native_psql.await_args
        assert restricted.name == "restricted.sql"
        service._restore_with_pg_restore.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_restricted_copy_is_removed_afterwards(self, service, record):
        record("bare_sql", status="uploaded", uploaded=True)

        await _execute(service)

        assert not list(service.backup_dir.glob("restore-work-*"))

    @pytest.mark.asyncio
    async def test_copies_a_killed_restore_left_are_removed(self, service, record):
        leftover = service.backup_dir / "restore-work-killed"
        leftover.mkdir()
        (leftover / "restricted.sql").write_text("SELECT 1;")
        record("bare_dump", status="created", uploaded=False)

        await _execute(service)

        assert not leftover.exists()


class TestMistypedFilesUploadIsRefused:
    @pytest.mark.asyncio
    async def test_refused_before_the_safety_backup(self, service, record):
        record("files_with_db", status="uploaded", uploaded=True)

        with pytest.raises(RestoreRefusedError) as exc:
            await _execute(service)

        assert str(exc.value) == MISTYPED_FILES_BACKUP_MESSAGE
        _assert_nothing_changed(service)

    @pytest.mark.asyncio
    async def test_preview_warns_first(self, service, record):
        record("files_with_db", status="uploaded", uploaded=True)

        preview = await service.preview_restore(BACKUP_ID)

        assert preview["warnings"][0] == MISTYPED_FILES_BACKUP_MESSAGE

    @pytest.mark.asyncio
    async def test_own_files_backup_is_not_refused(self, service, record):
        record("files_with_db", status="created", uploaded=False)

        preview = await service.preview_restore(BACKUP_ID)

        assert MISTYPED_FILES_BACKUP_MESSAGE not in preview["warnings"]


class TestArchiveWithNothingToRestore:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", ["bare_dump", "zip_dump"])
    @pytest.mark.parametrize("uploaded", [True, False])
    async def test_refused_before_the_safety_backup(
        self, service, record, completed_process, payload, uploaded
    ):
        record(payload, status="uploaded" if uploaded else "created", uploaded=uploaded)
        history_only = "215; 1259 16385 TABLE public backup_records medapp\n"

        with patch("subprocess.run", return_value=completed_process(history_only)):
            with pytest.raises(RestoreRefusedError) as exc:
                await _execute(service)

        assert str(exc.value) == EMPTY_ARCHIVE_REFUSED_MESSAGE
        _assert_nothing_changed(service)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", ["bare_dump", "zip_dump"])
    async def test_preview_warns_first(
        self, service, record, completed_process, payload
    ):
        service._get_database_stats = AsyncMock(return_value={})
        record(payload, status="created", uploaded=False)

        with patch("subprocess.run", return_value=completed_process(";\n")):
            preview = await service.preview_restore(BACKUP_ID)

        assert preview["warnings"][0] == EMPTY_ARCHIVE_REFUSED_MESSAGE


class TestOwnPlainSqlStillRestores:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", PLAIN_SQL)
    @pytest.mark.parametrize("status", ["created", "verified"])
    async def test_restores_through_psql(self, service, record, payload, status):
        record(payload, status=status, uploaded=False)

        result = await _execute(service)

        assert result["safety_backup_id"] == 7
        service._restore_with_native_psql.assert_awaited_once()
        service._restore_with_pg_restore.assert_not_awaited()


class TestUploadedArchivesStillRestore:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", ARCHIVES)
    async def test_restores_through_pg_restore(self, service, record, payload):
        record(payload, status="uploaded", uploaded=True)

        await _execute(service)

        service._restore_with_pg_restore.assert_awaited_once()
        service._restore_with_native_psql.assert_not_awaited()


class TestRestoreListIsBuiltOnce:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", ["bare_dump", "zip_dump"])
    async def test_execute_lists_the_archive_once(
        self, service, record, completed_process, payload
    ):
        record(payload, status="created", uploaded=False)

        with patch("subprocess.run", return_value=completed_process(TOC)) as mock_run:
            await _execute(service)

        listings = [c for c in mock_run.call_args_list if "--list" in c.args[0]]
        assert len(listings) == 1
        _, _, restore_list, _ = service._restore_with_pg_restore.await_args.args
        assert restore_list == TOC


class TestUserFacingErrors:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", ["bare_dump", "zip_dump"])
    async def test_too_new_archive_message_is_not_wrapped(
        self, service, record, payload
    ):
        record(payload, status="uploaded", uploaded=True)
        error = subprocess.CalledProcessError(1, ["pg_restore"], stderr=TOO_NEW)

        with patch("subprocess.run", side_effect=error):
            with pytest.raises(PostgresClientError, match="PostgreSQL 18"):
                await _execute(service)

        service._drop_all_tables.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_version_error_after_the_drop_is_generic(self, service, record):
        record("bare_dump", status="uploaded", uploaded=True)
        service._restore_with_pg_restore.side_effect = PostgresClientError("too new")

        with pytest.raises(Exception) as exc:
            await _execute(service)

        assert type(exc.value) is Exception
        assert str(exc.value).startswith("Failed to execute restore")

    @pytest.mark.asyncio
    async def test_other_failures_stay_generic(self, service, record):
        record("bare_dump", status="uploaded", uploaded=True)
        service._restore_with_pg_restore.side_effect = RuntimeError("boom")

        with pytest.raises(Exception) as exc:
            await _execute(service)

        assert type(exc.value) is Exception
        assert str(exc.value).startswith("Failed to execute restore")


class TestPreview:
    @pytest.fixture(autouse=True)
    def _stats(self, service):
        service._get_database_stats = AsyncMock(return_value={})

    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", SQL_WITH_CONNECT)
    async def test_sql_that_switches_database_warns_first(
        self, service, record, payload
    ):
        record(payload, status="uploaded", uploaded=True)

        preview = await service.preview_restore(BACKUP_ID)

        assert preview["warnings"][0] == SQL_CONNECT_REFUSED_MESSAGE

    @pytest.mark.asyncio
    @pytest.mark.parametrize("uploaded", [True, False])
    async def test_plain_sql_has_no_refusal(self, service, record, uploaded):
        record(
            "bare_sql", status="uploaded" if uploaded else "created", uploaded=uploaded
        )

        preview = await service.preview_restore(BACKUP_ID)

        assert SQL_CONNECT_REFUSED_MESSAGE not in preview["warnings"]

    @pytest.mark.asyncio
    async def test_too_new_archive_names_the_client(self, service, record):
        record("bare_dump", status="uploaded", uploaded=True)
        error = subprocess.CalledProcessError(1, ["pg_restore"], stderr=TOO_NEW)

        with patch("subprocess.run", side_effect=error):
            preview = await service.preview_restore(BACKUP_ID)

        assert "PostgreSQL 18" in preview["warnings"][0]
