"""Tests for PostgreSQL client binary resolution."""

from unittest.mock import MagicMock

import pytest

from app.core.database import postgres_tools
from app.core.database.postgres_tools import (
    PostgresClientError,
    archive_version_error,
    get_server_major,
    installed_client_majors,
    missing_client_error,
    pg_dump_binary,
    pg_restore_binary,
    psql_binary,
    redact_client_output,
)


@pytest.fixture
def bin_root(tmp_path, monkeypatch):
    """Install fake client binaries for the given majors and point the module at them."""

    def _make(majors):
        for major in majors:
            bin_dir = tmp_path / str(major) / "bin"
            bin_dir.mkdir(parents=True)
            for tool in ("pg_dump", "pg_restore", "psql"):
                binary = bin_dir / tool
                binary.write_text("#!/bin/sh\n")
                binary.chmod(0o755)
        monkeypatch.setattr(postgres_tools, "PG_BIN_ROOT", tmp_path)
        return tmp_path

    return _make


def _session(dialect="postgresql", version_num="180004"):
    db = MagicMock()
    db.bind.dialect.name = dialect
    row = None if version_num is None else (version_num,)
    db.execute.return_value.fetchone.return_value = row
    return db


class TestInstalledClientMajors:
    def test_lists_majors_ascending(self, bin_root):
        bin_root([18, 15, 17])

        assert installed_client_majors() == [15, 17, 18]

    def test_ignores_dirs_without_pg_dump(self, bin_root):
        root = bin_root([15])
        (root / "16" / "bin").mkdir(parents=True)

        assert installed_client_majors() == [15]

    def test_missing_root_returns_empty(self, tmp_path, monkeypatch):
        monkeypatch.setattr(postgres_tools, "PG_BIN_ROOT", tmp_path / "nope")

        assert installed_client_majors() == []


class TestGetServerMajor:
    def test_parses_server_version_num(self):
        assert get_server_major(_session(version_num="180004")) == 18

    def test_parses_two_digit_minor(self):
        assert get_server_major(_session(version_num="150019")) == 15

    def test_non_postgres_dialect_returns_none(self):
        db = _session(dialect="sqlite")

        assert get_server_major(db) is None
        db.execute.assert_not_called()

    def test_no_row_returns_none(self):
        assert get_server_major(_session(version_num=None)) is None

    def test_query_error_returns_none(self):
        db = _session()
        db.execute.side_effect = RuntimeError("connection lost")

        assert get_server_major(db) is None


class TestPgDumpBinary:
    def test_exact_match(self, bin_root):
        root = bin_root([15, 16, 17, 18])

        assert pg_dump_binary(_session(version_num="180004")) == str(
            root / "18" / "bin" / "pg_dump"
        )

    def test_picks_lowest_client_above_server(self, bin_root):
        root = bin_root([15, 16, 17, 18])

        assert pg_dump_binary(_session(version_num="140012")) == str(
            root / "15" / "bin" / "pg_dump"
        )

    def test_server_newer_than_every_client_raises(self, bin_root):
        bin_root([15, 16, 17, 18])

        with pytest.raises(PostgresClientError) as exc:
            pg_dump_binary(_session(version_num="190001"))

        assert "19" in str(exc.value)
        assert "15, 16, 17, 18" in str(exc.value)

    def test_unknown_server_version_uses_path(self, bin_root):
        bin_root([18])

        assert pg_dump_binary(_session(dialect="sqlite")) == "pg_dump"

    def test_no_bundled_client_uses_path(self, tmp_path, monkeypatch):
        monkeypatch.setattr(postgres_tools, "PG_BIN_ROOT", tmp_path / "nope")

        assert pg_dump_binary(_session()) == "pg_dump"


class TestPsqlBinary:
    def test_picks_newest_installed(self, bin_root):
        root = bin_root([15, 16, 17, 18])

        assert psql_binary() == str(root / "18" / "bin" / "psql")

    def test_no_bundled_client_uses_path(self, tmp_path, monkeypatch):
        monkeypatch.setattr(postgres_tools, "PG_BIN_ROOT", tmp_path / "nope")

        assert psql_binary() == "psql"


class TestPgRestoreBinary:
    def test_picks_newest_installed(self, bin_root):
        root = bin_root([15, 16, 17, 18])

        assert pg_restore_binary() == str(root / "18" / "bin" / "pg_restore")

    @pytest.mark.parametrize(
        ("version_num", "major"), [("150008", 15), ("160004", 16), ("140012", 15)]
    )
    def test_with_a_session_picks_the_servers_client(
        self, bin_root, version_num, major
    ):
        root = bin_root([15, 16, 17, 18])

        assert pg_restore_binary(_session(version_num=version_num)) == str(
            root / str(major) / "bin" / "pg_restore"
        )

    def test_with_a_session_and_no_bundled_client_uses_path(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(postgres_tools, "PG_BIN_ROOT", tmp_path / "nope")

        assert pg_restore_binary(_session()) == "pg_restore"

    def test_server_newer_than_every_client_raises(self, bin_root):
        bin_root([15, 16, 17, 18])

        with pytest.raises(PostgresClientError, match="pg_restore client"):
            pg_restore_binary(_session(version_num="190001"))

    def test_no_bundled_client_uses_path(self, tmp_path, monkeypatch):
        monkeypatch.setattr(postgres_tools, "PG_BIN_ROOT", tmp_path / "nope")

        assert pg_restore_binary() == "pg_restore"


class TestArchiveVersionError:
    STDERR = "pg_restore: error: unsupported version (1.17) in file header"

    def test_names_the_bundled_client(self, bin_root):
        bin_root([15, 18])

        error = archive_version_error(self.STDERR)

        assert isinstance(error, PostgresClientError)
        assert "PostgreSQL 18" in str(error)
        assert "newer pg_dump" in str(error)

    def test_without_bundled_client_still_explains(self, tmp_path, monkeypatch):
        monkeypatch.setattr(postgres_tools, "PG_BIN_ROOT", tmp_path / "nope")

        assert "newer pg_dump" in str(archive_version_error(self.STDERR))

    @pytest.mark.parametrize("stderr", ["could not open input file", "", None])
    def test_other_failures_are_not_version_errors(self, stderr):
        assert archive_version_error(stderr) is None

    def test_for_a_servers_client_names_the_server(self, bin_root):
        bin_root([15, 18])

        error = str(archive_version_error(self.STDERR, server_major=15))

        assert "PostgreSQL 15 server" in error
        assert "Upgrade MediKeep" not in error


def test_missing_client_error_names_the_tool():
    error = missing_client_error("pg_dump")

    assert isinstance(error, PostgresClientError)
    assert "pg_dump was not found" in str(error)
    assert "PATH" in str(error)


class TestRedactClientOutput:
    def test_drops_lines_that_quote_row_data(self):
        stderr = (
            'pg_restore: error: COPY failed for table "patients": ERROR:  '
            "duplicate key value violates unique constraint\n"
            "DETAIL:  Key (email)=(jane@example.com) already exists.\n"
            'CONTEXT:  COPY patients, line 1: "1\tJane\tDoe"\n'
            "Command was: INSERT INTO patients VALUES (1, 'Jane');\n"
            "psql:dump.sql:12: STATEMENT:  INSERT INTO patients VALUES (1, 'Jane');\n"
            "LINE 1: INSERT INTO patients VALUES (1, 'Jane');\n"
        )

        redacted = redact_client_output(stderr)

        assert "duplicate key value" in redacted
        assert "Jane" not in redacted
        assert "jane@example.com" not in redacted

    def test_masks_quoted_values_in_the_error_line(self):
        stderr = (
            "pg_restore: error: could not execute query: ERROR:  invalid input "
            'syntax for type date: "1970-02-31"'
        )

        redacted = redact_client_output(stderr)

        assert "invalid input syntax for type date" in redacted
        assert "1970-02-31" not in redacted

    def test_drops_continuation_lines(self):
        stderr = (
            "psql:dump.sql:12: ERROR:  syntax error at end of input\n"
            "    Jane Doe, 1970-01-01, 555-0100\n"
        )

        redacted = redact_client_output(stderr)

        assert "syntax error at end of input" in redacted
        assert "Jane" not in redacted

    @pytest.mark.parametrize("output", [None, ""])
    def test_empty_output_is_empty(self, output):
        assert redact_client_output(output) == ""
