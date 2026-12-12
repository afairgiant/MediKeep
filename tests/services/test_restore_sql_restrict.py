"""Plain SQL reaches psql only behind its own \\restrict, and never switches database."""

import io

import pytest

from app.services.restore_service import (
    SQL_CONNECT_REFUSED_MESSAGE,
    RestoreRefusedError,
    _restricted_sql_lines,
    _write_restricted_sql,
)

# The shape pg_dump 17.6+ writes: its own restrict pair around SQL and COPY data
PG_DUMP_SQL = (
    b"--\n"
    b"\\restrict AbC123\n"
    b"SET client_encoding = 'UTF8';\n"
    b"COPY public.notes (id, body) FROM stdin;\n"
    b"1\t\\N\n"
    b"2\t\\\\! not a command, escaped data\n"
    b"\\.\n"
    b"SELECT 1;\n"
    b"\\unrestrict AbC123\n"
)


def _lines(sql: bytes) -> bytes:
    return b"".join(_restricted_sql_lines(io.BytesIO(sql)))


class TestRestrictedSqlLines:
    def test_drops_only_the_dumps_own_restrict_pair(self):
        kept = _lines(PG_DUMP_SQL)

        assert b"restrict AbC123" not in kept
        assert b"COPY public.notes" in kept
        assert b"1\t\\N\n" in kept
        assert b"\\.\n" in kept

    def test_windows_line_endings_are_handled(self):
        kept = _lines(PG_DUMP_SQL.replace(b"\n", b"\r\n"))

        assert b"restrict AbC123" not in kept
        assert b"SELECT 1;" in kept

    def test_trailing_blank_lines_after_the_closing_line_are_kept(self):
        kept = _lines(PG_DUMP_SQL + b"\n--\n")

        assert b"unrestrict" not in kept
        assert kept.endswith(b"SELECT 1;\n\n--\n")

    def test_restrict_shaped_lines_inside_sql_are_kept(self):
        body = (
            b"CREATE FUNCTION f() RETURNS text AS $$\n"
            b"\\restrict AbC123\n"
            b"\\unrestrict AbC123\n"
            b"$$ LANGUAGE sql;\n"
        )
        sql = b"--\n\\restrict AbC123\n" + body + b"SELECT 1;\n\\unrestrict AbC123\n"

        assert _lines(sql) == b"--\n" + body + b"SELECT 1;\n"

    def test_closing_line_with_another_key_is_kept(self):
        sql = b"\\restrict AbC123\nSELECT 1;\n\\unrestrict Other9\n"

        assert _lines(sql) == b"SELECT 1;\n\\unrestrict Other9\n"

    def test_restrict_after_sql_is_not_the_dumps_own(self):
        sql = b"SELECT 1;\n\\restrict AbC123\n"

        assert _lines(sql) == sql

    @pytest.mark.parametrize(
        "command", [b"\\connect other\n", b"  \\connect other\n", b"\\c other\n"]
    )
    def test_refuses_switching_databases(self, command):
        with pytest.raises(RestoreRefusedError) as exc:
            _lines(b"SELECT 1;\n" + command)

        assert str(exc.value) == SQL_CONNECT_REFUSED_MESSAGE

    def test_refuses_a_connect_after_copy_data_ends(self):
        with pytest.raises(RestoreRefusedError):
            _lines(b"COPY t (a) FROM stdin;\n1\n\\.\n\\connect other\n")

    @pytest.mark.parametrize(
        "sql",
        [
            # Left for \restrict to block, not refused here
            b"SELECT 1;\n\\! id\n",
            b"\\copy t to '/x'\n",
            # A multi-line string whose second line starts with a backslash
            b"INSERT INTO notes VALUES ('share at\n\\server\\share');\n",
            # COPY headers other than pg_dump's exact form
            b"copy t (a) from STDIN with (format text);\n\\connect x\n\\.\n",
            # Inside SQL quotes and comments psql reads these as text
            b"CREATE FUNCTION f() RETURNS text AS $body$\n\\connect x\n$body$;\n",
            b"SELECT 'it''s\n\\c x\n';\n",
            b"SELECT E'it\\'s\n\\c x\n';\n",
            b'CREATE TABLE "odd\n\\c x\n" (a int);\n',
            b"/* outer /* inner */\n\\connect x\n*/ SELECT 1;\n",
        ],
    )
    def test_keeps_lines_that_are_not_a_database_switch(self, sql):
        assert _lines(sql) == sql

    @pytest.mark.parametrize(
        "sql",
        [
            b"SELECT $$\n\\connect x\n$$;\n\\connect other\n",
            b"SELECT 'a;b';\n\\c other\n",
            b"SELECT a$b$c FROM t;\n\\connect other\n",
            b"SELECT 1; -- it's\n\\connect other\n",
        ],
    )
    def test_refuses_a_connect_after_quotes_close(self, sql):
        with pytest.raises(RestoreRefusedError):
            _lines(sql)

    @pytest.mark.parametrize(
        "quoted",
        [
            b"COMMENT ON TABLE t IS '\ncopy t from stdin;\n';\n",
            b"CREATE FUNCTION f() RETURNS void AS $$\nCOPY t FROM stdin;\n$$;\n",
            b"SELECT 1,\ncopy t from stdin;\n",
        ],
    )
    def test_copy_shaped_sql_does_not_hide_later_lines(self, quoted):
        sql = b"\\restrict AbC123\n" + quoted + b"\\connect other\n"

        with pytest.raises(RestoreRefusedError):
            _lines(sql)
        assert (
            _lines(b"\\restrict AbC123\n" + quoted + b"\\unrestrict AbC123\n") == quoted
        )

    @pytest.mark.parametrize(
        "setting",
        [
            b"SET standard_conforming_strings = off;\n",
            b"set standard_conforming_strings to 'false';\n",
        ],
    )
    def test_plain_strings_honor_backslash_escapes_when_not_standard(self, setting):
        sql = setting + b"INSERT INTO t VALUES ('it\\'s');\n"

        assert _lines(b"\\restrict AbC123\n" + sql + b"\\unrestrict AbC123\n") == sql
        with pytest.raises(RestoreRefusedError):
            _lines(sql + b"\\connect other\n")

    @pytest.mark.parametrize(
        "back_on",
        [
            b"SET standard_conforming_strings = on;\n",
            b"RESET standard_conforming_strings;\n",
            b"reset all;\n",
        ],
    )
    def test_standard_strings_turned_back_on_end_backslash_escapes(self, back_on):
        sql = (
            b"SET standard_conforming_strings = off;\n"
            + back_on
            + b"INSERT INTO t VALUES ('C:\\');\n"
            + b"\\connect other\n"
        )

        with pytest.raises(RestoreRefusedError):
            _lines(sql)
        sql = sql.replace(b"\\connect other\n", b"")

        assert _lines(b"\\restrict AbC123\n" + sql + b"\\unrestrict AbC123\n") == sql


class TestWriteRestrictedSql:
    def test_starts_with_the_given_key(self, tmp_path):
        source = tmp_path / "dump.sql"
        source.write_bytes(PG_DUMP_SQL)
        destination = tmp_path / "restricted.sql"

        _write_restricted_sql(source, destination, "k3y")

        written = destination.read_bytes()
        assert written.startswith(b"\\restrict k3y\n")
        assert b"AbC123" not in written
        assert written.count(b"\\restrict") == 1
