"""Uploaded plain SQL never reaches psql; backups this instance made still restore."""

import contextlib
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.database.postgres_tools import PostgresClientError
from app.services.restore_service import (
    UPLOADED_SQL_REFUSED_MESSAGE,
    RestoreRefusedError,
    RestoreService,
)

BACKUP_ID = 42
TOO_NEW = "pg_restore: error: unsupported version (1.17) in file header"
MANIFEST = '{"components": {"database": "database.dump"}}'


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
}
PLAIN_SQL = ["bare_sql", "zip_sql"]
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
        "subprocess.run", return_value=completed_process()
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


class TestUploadedPlainSqlIsRefused:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", PLAIN_SQL)
    async def test_refused_before_the_safety_backup(self, service, record, payload):
        record(payload, status="uploaded", uploaded=True)

        with pytest.raises(RestoreRefusedError) as exc:
            await _execute(service)

        assert str(exc.value) == UPLOADED_SQL_REFUSED_MESSAGE
        _assert_nothing_changed(service)
        service.db.rollback.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "status", ["corrupted", "size_mismatch", "checksum_failed"]
    )
    async def test_still_refused_after_verify_relabels_it(
        self, service, record, status
    ):
        record("bare_sql", status=status, uploaded=True)

        with pytest.raises(RestoreRefusedError):
            await _execute(service)

        _assert_nothing_changed(service)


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


class TestNoUploadReachesPsql:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", PLAIN_SQL + ARCHIVES)
    @pytest.mark.parametrize("status", ["uploaded", "corrupted"])
    async def test_psql_never_runs_an_uploaded_file(
        self, service, record, payload, status
    ):
        record(payload, status=status, uploaded=True)

        with contextlib.suppress(RestoreRefusedError):
            await _execute(service)

        service._restore_with_native_psql.assert_not_awaited()


class TestUserFacingErrors:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", ["bare_dump", "zip_dump"])
    async def test_too_new_archive_message_is_not_wrapped(
        self, service, record, payload
    ):
        record(payload, status="uploaded", uploaded=True)
        service._restore_with_pg_restore.side_effect = PostgresClientError("too new")

        with pytest.raises(PostgresClientError, match="^too new$"):
            await _execute(service)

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
    @pytest.mark.parametrize("payload", PLAIN_SQL)
    async def test_uploaded_plain_sql_warns_first(self, service, record, payload):
        record(payload, status="uploaded", uploaded=True)

        preview = await service.preview_restore(BACKUP_ID)

        assert preview["warnings"][0] == UPLOADED_SQL_REFUSED_MESSAGE

    @pytest.mark.asyncio
    async def test_own_plain_sql_has_no_refusal(self, service, record):
        record("bare_sql", status="created", uploaded=False)

        preview = await service.preview_restore(BACKUP_ID)

        assert UPLOADED_SQL_REFUSED_MESSAGE not in preview["warnings"]

    @pytest.mark.asyncio
    async def test_too_new_archive_names_the_client(self, service, record):
        record("bare_dump", status="uploaded", uploaded=True)
        error = subprocess.CalledProcessError(1, ["pg_restore"], stderr=TOO_NEW)

        with patch("subprocess.run", side_effect=error):
            preview = await service.preview_restore(BACKUP_ID)

        assert "PostgreSQL 18" in preview["warnings"][0]
