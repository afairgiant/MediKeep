"""Tests for restoring custom-format (.dump) database archives through pg_restore."""

import json
import os
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.database.postgres_tools import PostgresClientError
from app.services.backup_service import BACKUP_HISTORY_RELATIONS
from app.services.restore_service import (
    EMPTY_ARCHIVE_REFUSED_MESSAGE,
    RestoreRefusedError,
    RestoreService,
    _check_backup_readable,
    _probe_restore_session,
    _restore_list,
    _without_backup_history,
)

PG_RESTORE_18 = "/usr/lib/postgresql/18/bin/pg_restore"
PG_RESTORE_15 = "/usr/lib/postgresql/15/bin/pg_restore"
TOO_NEW = "pg_restore: error: unsupported version (1.17) in file header"
TOC = """;
; Archive created at 2026-11-27 10:00:00 UTC
;     dbname: medical_records
;
216; 1259 16390 TABLE public allergies medapp
217; 1259 16391 SEQUENCE public allergies_id_seq medapp
218; 1259 16392 TABLE public patients medapp
3400; 0 16390 TABLE DATA public allergies medapp
3401; 0 16392 TABLE DATA public patients medapp
"""


# Every entry pg_dump writes for backup_records, around entries the restore must keep.
TOC_WITH_HISTORY = """;
; Archive created at 2026-11-28 10:00:00 UTC
;
215; 1259 16385 TABLE public backup_records medapp
216; 1259 16384 SEQUENCE public backup_records_id_seq medapp
3390; 0 0 SEQUENCE OWNED BY public backup_records_id_seq medapp
218; 1259 16392 TABLE public patients medapp
3240; 2604 16388 DEFAULT public backup_records id medapp
3380; 0 16385 TABLE DATA public backup_records medapp
3401; 0 16392 TABLE DATA public patients medapp
3410; 0 0 SEQUENCE SET public backup_records_id_seq medapp
3245; 2606 16390 CONSTRAINT public backup_records backup_records_pkey medapp
3246; 2606 16394 CONSTRAINT public patients patients_pkey medapp
3250; 1259 16395 INDEX public ix_backup_records_id medapp
3251; 1259 16396 INDEX public ix_patients_id medapp
"""
HISTORY = frozenset(BACKUP_HISTORY_RELATIONS)
INDEX_DDL = (
    "CREATE INDEX ix_backup_records_id ON public.backup_records USING btree (id);\n"
    "CREATE UNIQUE INDEX ix_patients_id ON ONLY public.patients USING btree (id);\n"
)


def _zip(path: Path, members: dict) -> Path:
    with zipfile.ZipFile(path, "w") as zipf:
        for name, content in members.items():
            zipf.writestr(name, content)
    return path


@pytest.fixture(autouse=True)
def resolved_binaries():
    # The server's client connects; the newest only reads archives.
    with patch(
        "app.services.restore_service.pg_restore_binary",
        side_effect=lambda db=None: PG_RESTORE_18 if db is None else PG_RESTORE_15,
    ), patch(
        "app.core.database.postgres_tools.installed_client_majors", return_value=[18]
    ):
        yield


@pytest.fixture
def service(tmp_path, conn_params):
    service = RestoreService(MagicMock())
    service.backup_dir = tmp_path
    with patch(
        "app.services.restore_service.SecurityValidator.validate_connection_params",
        return_value=conn_params,
    ):
        yield service


@pytest.fixture
def dump_file(tmp_path):
    path = tmp_path / "database_backup_20261127_100000.dump"
    path.write_bytes(b"PGDMP")
    return path


class TestPgRestoreCommand:
    @pytest.fixture
    def run_restore(self, service, dump_file, conn_params):
        async def _run(**run_kwargs):
            with patch("subprocess.run", **run_kwargs) as mock_run:
                await service._restore_with_pg_restore(
                    dump_file, conn_params, TOC, PG_RESTORE_15
                )
                return mock_run

        return _run

    @pytest.mark.asyncio
    async def test_restores_in_one_transaction_with_the_given_binary(
        self, run_restore, completed_process, dump_file
    ):
        lists = []

        def _run(cmd, **kwargs):
            lists.append(Path(cmd[cmd.index("--use-list") + 1]).read_text())
            return completed_process()

        mock_run = await run_restore(side_effect=_run)

        cmd = mock_run.call_args.args[0]
        assert cmd[0] == PG_RESTORE_15
        for flag in (
            "--single-transaction",
            "--exit-on-error",
            "--no-owner",
            "--no-privileges",
        ):
            assert flag in cmd
        assert lists == [TOC]
        assert cmd[-1] == str(dump_file)

    @pytest.mark.asyncio
    async def test_password_passed_via_env_not_argv(
        self, run_restore, completed_process, conn_params
    ):
        mock_run = await run_restore(return_value=completed_process())

        assert conn_params["password"] not in mock_run.call_args.args[0]
        assert mock_run.call_args.kwargs["env"]["PGPASSWORD"] == conn_params["password"]

    @pytest.mark.asyncio
    async def test_failure_surfaces_stderr(self, run_restore):
        error = subprocess.CalledProcessError(
            1, ["pg_restore"], stderr="pg_restore: error: relation exists"
        )

        with pytest.raises(Exception, match="relation exists"):
            await run_restore(side_effect=error)

    @pytest.mark.asyncio
    async def test_failure_output_leaves_out_row_data(self, run_restore):
        error = subprocess.CalledProcessError(
            1,
            ["pg_restore"],
            stderr='ERROR:  invalid input\nCONTEXT:  COPY patients, line 1: "Jane"',
        )

        with pytest.raises(Exception) as raised:
            await run_restore(side_effect=error)

        assert "invalid input" in str(raised.value)
        assert "Jane" not in str(raised.value)

    @pytest.mark.asyncio
    async def test_too_new_archive_names_the_client(self, run_restore):
        error = subprocess.CalledProcessError(1, ["pg_restore"], stderr=TOO_NEW)

        with pytest.raises(PostgresClientError, match="PostgreSQL 18"):
            await run_restore(side_effect=error)


class TestProbeRestoreSession:
    def _probe(self, dump_file, server_major=15):
        _probe_restore_session(
            PG_RESTORE_15,
            ["--host", "db"],
            dump_file,
            {"PGPASSWORD": "pw"},
            server_major,
        )

    def test_connects_in_one_transaction_with_nothing_selected(
        self, dump_file, completed_process
    ):
        lists = []

        def _run(cmd, **kwargs):
            lists.append(Path(cmd[cmd.index("--use-list") + 1]).read_text())
            return completed_process()

        with patch("subprocess.run", side_effect=_run) as mock_run:
            self._probe(dump_file)

        cmd = mock_run.call_args.args[0]
        assert cmd[:3] == [PG_RESTORE_15, "--host", "db"]
        assert "--single-transaction" in cmd and "--exit-on-error" in cmd
        assert cmd[-1] == str(dump_file)
        assert not _toc_lines(lists[0])
        assert mock_run.call_args.kwargs["env"] == {"PGPASSWORD": "pw"}

    def test_archive_too_new_for_the_server_names_the_server(self, dump_file):
        error = subprocess.CalledProcessError(1, ["pg_restore"], stderr=TOO_NEW)

        with patch("subprocess.run", side_effect=error):
            with pytest.raises(PostgresClientError, match="PostgreSQL 15 server"):
                self._probe(dump_file)

    def test_rejected_setting_names_the_server(self, dump_file):
        error = subprocess.CalledProcessError(
            1,
            ["pg_restore"],
            stderr="pg_restore: error: could not execute query: ERROR:  bad setting",
        )

        with patch("subprocess.run", side_effect=error):
            with pytest.raises(PostgresClientError, match="PostgreSQL 15 database"):
                self._probe(dump_file)

    def test_missing_client_says_so(self, dump_file):
        with patch("subprocess.run", side_effect=FileNotFoundError("pg_restore")):
            with pytest.raises(PostgresClientError, match="pg_restore was not found"):
                self._probe(dump_file)


def _toc_lines(body: str) -> list:
    return [line for line in body.splitlines() if line and not line.startswith(";")]


class TestWithoutBackupHistory:
    def test_drops_every_backup_history_entry_and_keeps_the_rest(self):
        kept = _without_backup_history(
            TOC_WITH_HISTORY, HISTORY, frozenset({"ix_backup_records_id"})
        ).splitlines()

        assert not [line for line in kept if "backup_records" in line]
        assert "218; 1259 16392 TABLE public patients medapp" in kept
        assert "3401; 0 16392 TABLE DATA public patients medapp" in kept
        assert (
            "3246; 2606 16394 CONSTRAINT public patients patients_pkey medapp" in kept
        )
        assert "3251; 1259 16396 INDEX public ix_patients_id medapp" in kept

    def test_keeps_a_table_whose_name_only_contains_backup_records(self):
        toc = "300; 1259 16500 TABLE public backup_records_archive medapp\n"

        assert "backup_records_archive" in _without_backup_history(toc, HISTORY)

    def test_skips_comments_on_skipped_indexes_only(self):
        toc = (
            "3500; 0 0 COMMENT public INDEX ix_backup_records_id medapp\n"
            "3501; 0 0 COMMENT public INDEX ix_patients_id medapp\n"
        )

        kept = _without_backup_history(
            toc, HISTORY, frozenset({"ix_backup_records_id"})
        )

        assert kept == "3501; 0 0 COMMENT public INDEX ix_patients_id medapp\n"

    def test_archive_left_with_only_a_history_index_comment_is_refused(
        self, dump_file, completed_process
    ):
        toc = (
            "215; 1259 16385 TABLE public backup_records medapp\n"
            "3250; 1259 16395 INDEX public ix_backup_records_id medapp\n"
            "3500; 0 0 COMMENT public INDEX ix_backup_records_id medapp\n"
        )

        def _run(cmd, **kwargs):
            return completed_process(INDEX_DDL if "--use-list" in cmd else toc)

        with patch("subprocess.run", side_effect=_run):
            with pytest.raises(
                RestoreRefusedError, match=EMPTY_ARCHIVE_REFUSED_MESSAGE
            ):
                _restore_list(dump_file)

    def test_keeps_objects_owned_by_a_role_with_a_history_name(self):
        toc = "218; 1259 16392 TABLE public patients backup_records\n"

        assert _without_backup_history(toc, HISTORY) == toc

    def test_skips_a_history_entry_with_no_owner(self):
        toc = (
            "215; 1259 16385 TABLE public backup_records \n"
            "218; 1259 16392 TABLE public patients \n"
        )

        assert _without_backup_history(toc, HISTORY) == (
            "218; 1259 16392 TABLE public patients \n"
        )


class TestRestoreList:
    def test_skips_backup_history_and_the_archives_indexes_on_it(
        self, dump_file, completed_process
    ):
        index_lists = []

        def _run(cmd, **kwargs):
            if "--use-list" in cmd:
                index_lists.append(Path(cmd[cmd.index("--use-list") + 1]).read_text())
                return completed_process(INDEX_DDL)
            return completed_process(TOC_WITH_HISTORY)

        with patch("subprocess.run", side_effect=_run) as mock_run:
            kept = _restore_list(dump_file)

        list_cmd, ddl_cmd = (c.args[0] for c in mock_run.call_args_list)
        assert list_cmd == [PG_RESTORE_18, "--list", str(dump_file)]
        assert ddl_cmd[ddl_cmd.index("--file") + 1] == "-"
        assert index_lists == [
            "3250; 1259 16395 INDEX public ix_backup_records_id medapp\n"
            "3251; 1259 16396 INDEX public ix_patients_id medapp\n"
        ]
        assert "backup_records" not in kept
        assert "TABLE DATA public patients" in kept
        assert "INDEX public ix_patients_id" in kept

    def test_skips_a_history_index_whose_quoted_name_holds_spaces(
        self, dump_file, completed_process
    ):
        toc = (
            "218; 1259 16392 TABLE public patients medapp\n"
            '3252; 1259 16397 INDEX public by "kind" medapp\n'
        )
        ddl = 'CREATE INDEX "by ""kind""" ON public.backup_records USING btree (id);\n'

        def _run(cmd, **kwargs):
            return completed_process(ddl if "--use-list" in cmd else toc)

        with patch("subprocess.run", side_effect=_run):
            kept = _restore_list(dump_file)

        assert kept == "218; 1259 16392 TABLE public patients medapp\n"

    def test_archive_without_indexes_is_listed_once(self, dump_file, completed_process):
        with patch("subprocess.run", return_value=completed_process(TOC)) as mock_run:
            kept = _restore_list(dump_file)

        assert mock_run.call_count == 1
        assert "TABLE DATA public patients" in kept
        assert mock_run.call_args.kwargs["encoding"] == "utf-8"
        assert mock_run.call_args.kwargs["errors"] == "replace"

    def test_archive_holding_only_backup_history_is_refused(
        self, dump_file, completed_process
    ):
        toc = "215; 1259 16385 TABLE public backup_records medapp\n"

        with patch("subprocess.run", return_value=completed_process(toc)):
            with pytest.raises(
                RestoreRefusedError, match=EMPTY_ARCHIVE_REFUSED_MESSAGE
            ):
                _restore_list(dump_file)


class TestDatabaseRestoreDispatch:
    @pytest.fixture(autouse=True)
    def _stub_steps(self, service):
        service._drop_all_tables = AsyncMock()
        service._check_psql_connection = AsyncMock()
        service._restore_with_native_psql = AsyncMock()
        service._restore_with_pg_restore = AsyncMock()

    @pytest.mark.asyncio
    async def test_dump_is_checked_and_listed_then_restored_with_pg_restore(
        self, service, dump_file, completed_process
    ):
        with patch("subprocess.run", return_value=completed_process(TOC)) as mock_run:
            await service._restore_database(dump_file)

        verify, listing, probe = (c.args[0] for c in mock_run.call_args_list)
        assert verify == [PG_RESTORE_18, "--file", os.devnull, str(dump_file)]
        assert listing == [PG_RESTORE_18, "--list", str(dump_file)]
        assert probe[0] == PG_RESTORE_15
        assert probe[-1] == str(dump_file)
        service._check_psql_connection.assert_not_awaited()
        service._drop_all_tables.assert_awaited_once()
        service._restore_with_pg_restore.assert_awaited_once()
        service._restore_with_native_psql.assert_not_awaited()
        _, _, restore_list, binary = service._restore_with_pg_restore.await_args.args
        assert "TABLE DATA public patients" in restore_list
        assert binary == PG_RESTORE_15

    @pytest.mark.asyncio
    async def test_setting_the_server_rejects_stops_before_dropping_tables(
        self, service, dump_file, completed_process
    ):
        rejected = subprocess.CalledProcessError(
            1,
            ["pg_restore"],
            stderr=(
                "pg_restore: error: could not execute query: ERROR:  unrecognized "
                'configuration parameter "transaction_timeout"\n'
                "Command was: SET transaction_timeout = 0;"
            ),
        )
        listed = completed_process(TOC)

        with patch("subprocess.run", side_effect=[listed, listed, rejected]):
            with pytest.raises(PostgresClientError, match="same PostgreSQL major"):
                await service._restore_database(dump_file)

        service._drop_all_tables.assert_not_awaited()
        assert service._data_changed is False

    @pytest.mark.asyncio
    async def test_failed_connection_check_stops_before_dropping_tables(
        self, service, dump_file, completed_process
    ):
        refused = subprocess.CalledProcessError(
            1, ["pg_restore"], stderr="pg_restore: error: connection to server failed"
        )
        listed = completed_process(TOC)

        with patch("subprocess.run", side_effect=[listed, listed, refused]):
            with pytest.raises(Exception, match="aborted before any changes"):
                await service._restore_database(dump_file)

        service._drop_all_tables.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_archive_renamed_to_sql_still_goes_to_pg_restore(
        self, service, tmp_path, completed_process
    ):
        renamed = tmp_path / "database_backup_20261127_100000.sql"
        renamed.write_bytes(b"PGDMP\x01\x0e")

        with patch("subprocess.run", return_value=completed_process(TOC)):
            await service._restore_database(renamed)

        service._restore_with_pg_restore.assert_awaited_once()
        service._restore_with_native_psql.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_unlistable_dump_aborts_before_dropping_tables(
        self, service, dump_file, completed_process
    ):
        error = subprocess.CalledProcessError(
            1, ["pg_restore"], stderr="pg_restore: error: could not read TOC"
        )
        verified = completed_process()

        with patch("subprocess.run", side_effect=[verified, error]):
            with pytest.raises(Exception, match="could not read TOC"):
                await service._restore_database(dump_file)

        service._drop_all_tables.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_dump_with_nothing_to_restore_is_refused_before_dropping_tables(
        self, service, dump_file, completed_process
    ):
        with patch("subprocess.run", return_value=completed_process(";\n")):
            with pytest.raises(RestoreRefusedError):
                await service._restore_database(dump_file)

        service._drop_all_tables.assert_not_awaited()
        assert service._data_changed is False

    @pytest.mark.asyncio
    async def test_truncated_dump_aborts_before_dropping_tables(
        self, service, dump_file
    ):
        error = subprocess.CalledProcessError(
            1, ["pg_restore"], stderr="pg_restore: error: could not read input file"
        )

        with patch("subprocess.run", side_effect=error):
            with pytest.raises(Exception, match="could not read input file"):
                await service._restore_database(dump_file)

        service._drop_all_tables.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_unreadable_dump_aborts_before_dropping_tables(
        self, service, dump_file
    ):
        error = subprocess.CalledProcessError(
            1,
            ["pg_restore"],
            stderr="pg_restore: error: input file does not appear to be a valid archive",
        )

        with patch("subprocess.run", side_effect=error):
            with pytest.raises(Exception, match="not appear to be a valid archive"):
                await service._restore_database(dump_file)

        service._drop_all_tables.assert_not_awaited()
        service._restore_with_pg_restore.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_too_new_dump_aborts_before_dropping_tables(self, service, dump_file):
        error = subprocess.CalledProcessError(1, ["pg_restore"], stderr=TOO_NEW)

        with patch("subprocess.run", side_effect=error):
            with pytest.raises(Exception, match="newer pg_dump"):
                await service._restore_database(dump_file)

        service._drop_all_tables.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_legacy_sql_still_restores_with_psql(self, service, tmp_path):
        legacy = tmp_path / "database_backup_20250101_000000.sql"
        legacy.write_text("SELECT 1;")

        with patch("subprocess.run") as mock_run:
            await service._restore_database(legacy)

        mock_run.assert_not_called()
        service._restore_with_native_psql.assert_awaited_once()
        service._restore_with_pg_restore.assert_not_awaited()


class TestDumpPreview:
    @pytest.mark.asyncio
    async def test_counts_objects_from_the_table_of_contents(
        self, service, dump_file, completed_process
    ):
        with patch("subprocess.run", return_value=completed_process(TOC)):
            stats = await service._analyze_dump_backup(dump_file)

        assert stats["total_objects"] == 5
        assert stats["table_count"] == 2
        assert stats["file_size"] == dump_file.stat().st_size

    @pytest.mark.asyncio
    async def test_unreadable_dump_reports_an_error(self, service, dump_file):
        error = subprocess.CalledProcessError(
            1, ["pg_restore"], stderr="pg_restore: error: bad archive"
        )

        with patch("subprocess.run", side_effect=error):
            stats = await service._analyze_dump_backup(dump_file)

        assert "error" in stats
        assert "total_objects" not in stats

    @pytest.mark.asyncio
    async def test_database_preview_uses_the_table_of_contents(
        self, service, dump_file, completed_process
    ):
        service._get_database_stats = AsyncMock(return_value={})

        with patch("subprocess.run", return_value=completed_process(TOC)):
            preview = await service._preview_database_restore(dump_file)

        assert preview["affected_data"]["backup_content"]["total_objects"] == 5


class TestFullArchiveWithDump:
    @pytest.fixture
    def full_backup(self, tmp_path):
        manifest = json.dumps({"components": {"database": "database.dump"}})
        return _zip(
            tmp_path / "full.zip",
            {"database.dump": "PGDMP", "backup_manifest.json": manifest},
        )

    @pytest.mark.asyncio
    async def test_restores_the_dump_member(self, service, full_backup, tmp_path):
        service.upload_dir = tmp_path / "uploads"
        service._restore_database = AsyncMock(return_value={"restored_size": 0})

        await service._restore_full_backup(full_backup)

        dump, _ = service._restore_database.await_args.args
        assert dump.name == "database.dump"

    @pytest.mark.asyncio
    async def test_prefers_the_dump_when_both_formats_are_present(
        self, service, tmp_path
    ):
        service.upload_dir = tmp_path / "uploads"
        service._restore_database = AsyncMock(return_value={"restored_size": 0})
        backup = _zip(
            tmp_path / "both.zip",
            {"database.sql": "-- dump", "database.dump": "PGDMP"},
        )

        await service._restore_full_backup(backup)

        dump, _ = service._restore_database.await_args.args
        assert dump.name == "database.dump"

    def test_is_readable_as_a_full_backup(self, full_backup, completed_process):
        with patch("subprocess.run", return_value=completed_process()) as mock_run:
            _check_backup_readable(full_backup, "full")

        cmd = mock_run.call_args.args[0]
        assert cmd[:3] == [PG_RESTORE_18, "--file", os.devnull]
        assert Path(cmd[-1]).name == "database.dump"

    def test_unreadable_dump_member_fails_the_check(self, full_backup):
        error = subprocess.CalledProcessError(
            1, ["pg_restore"], stderr="pg_restore: error: bad archive"
        )

        with patch("subprocess.run", side_effect=error):
            with pytest.raises(Exception, match="bad archive"):
                _check_backup_readable(full_backup, "full")

    @pytest.mark.asyncio
    async def test_previews_a_database_component(self, service, full_backup, tmp_path):
        service.upload_dir = tmp_path / "uploads"
        service._get_database_stats = AsyncMock(return_value={})

        preview = await service._preview_full_restore(full_backup)

        assert "Database" in preview["affected_data"]["backup_components"]

    @pytest.mark.asyncio
    async def test_preview_of_a_database_only_backup_keeps_uploads(
        self, service, full_backup, tmp_path
    ):
        service.upload_dir = tmp_path / "uploads"
        (service.upload_dir / "a.pdf").parent.mkdir()
        (service.upload_dir / "a.pdf").write_text("x")
        service._get_database_stats = AsyncMock(return_value={})

        preview = await service._preview_full_restore(full_backup)

        warnings = preview["warnings"]
        assert "This will restore the database only; current uploads are kept" in (
            warnings
        )
        assert not [w for w in warnings if "BOTH" in w or "uploads directory" in w]
        assert preview["affected_data"]["restore_method"] == "Full database replacement"

    @pytest.mark.asyncio
    async def test_preview_of_a_backup_with_files_restores_both(
        self, service, tmp_path
    ):
        service.upload_dir = tmp_path / "uploads"
        service._get_database_stats = AsyncMock(return_value={})
        backup = _zip(
            tmp_path / "full.zip",
            {"database.dump": "PGDMP", "uploads/a.pdf": "x"},
        )

        preview = await service._preview_full_restore(backup)

        assert "This will restore BOTH database and files" in preview["warnings"]


class TestUploadedDump:
    @pytest.mark.asyncio
    async def test_dump_file_is_a_database_backup(self, service, dump_file):
        assert await service._determine_backup_type(dump_file) == "database"

    @pytest.mark.asyncio
    async def test_zip_with_dump_and_manifest_is_a_full_backup(self, service, tmp_path):
        backup = _zip(
            tmp_path / "full.zip",
            {"database.dump": "PGDMP", "backup_manifest.json": "{}"},
        )

        assert await service._determine_backup_type(backup) == "full"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("member", ["database.sql", "database.dump"])
    async def test_zip_holding_only_a_database_is_a_full_backup(
        self, service, tmp_path, member
    ):
        backup = _zip(tmp_path / "db_only.zip", {member: "PGDMP"})

        assert await service._determine_backup_type(backup) == "full"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "members",
        [{"uploads/a.pdf": "x"}, {"notes.txt": "x"}, {"docs/database.sql": "x"}],
    )
    async def test_zip_without_a_top_level_database_is_a_files_backup(
        self, service, tmp_path, members
    ):
        backup = _zip(tmp_path / "files.zip", members)

        assert await service._determine_backup_type(backup) == "files"

    @pytest.mark.asyncio
    async def test_uploaded_dump_is_recorded_as_compressed(
        self, service, dump_file, tmp_path
    ):
        service.backup_dir = tmp_path / "backups"

        record = await service.process_uploaded_backup(dump_file, "admin")

        assert record.backup_type == "database"
        assert record.status == "uploaded"
        assert record.compression_used is True

    @pytest.mark.asyncio
    async def test_same_named_uploads_keep_separate_files(
        self, service, dump_file, tmp_path
    ):
        service.backup_dir = tmp_path / "backups"

        with patch("app.services.restore_service.datetime") as clock:
            clock.now.return_value = datetime(2026, 11, 28, 10, 0, 0)
            dump_file.write_bytes(b"PGDMP first")
            first = await service.process_uploaded_backup(dump_file, "admin")
            dump_file.write_bytes(b"PGDMP second")
            second = await service.process_uploaded_backup(dump_file, "admin")

        assert first.file_path != second.file_path
        assert Path(first.file_path).read_bytes() == b"PGDMP first"
        assert Path(second.file_path).read_bytes() == b"PGDMP second"


class TestDatabaseBackupReadable:
    def test_dump_is_read_in_full(self, dump_file, completed_process):
        with patch("subprocess.run", return_value=completed_process()) as mock_run:
            _check_backup_readable(dump_file, "database")

        assert mock_run.call_args.args[0] == [
            PG_RESTORE_18,
            "--file",
            os.devnull,
            str(dump_file),
        ]

    def test_unreadable_dump_fails_the_check(self, dump_file):
        error = subprocess.CalledProcessError(
            1, ["pg_restore"], stderr="pg_restore: error: bad archive"
        )

        with patch("subprocess.run", side_effect=error):
            with pytest.raises(Exception, match="bad archive"):
                _check_backup_readable(dump_file, "database")

    def test_legacy_sql_is_not_read_by_pg_restore(self, tmp_path):
        legacy = tmp_path / "database_backup_20250101_000000.sql"
        legacy.write_text("SELECT 1;")

        with patch("subprocess.run") as mock_run:
            _check_backup_readable(legacy, "database")

        mock_run.assert_not_called()
