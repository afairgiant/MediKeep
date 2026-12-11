"""
Restore Service for Medical Records

This service handles the restoration of database and file backups.
Simplified version using centralized security validation and native PostgreSQL tools.
"""

import asyncio
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import zipfile
import zlib
from collections import deque
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    FrozenSet,
    IO,
    Iterator,
    List,
    Optional,
    Tuple,
    TypeVar,
)

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database.advisory_lock import UPLOADS_RESTORE_LOCK_KEY, try_advisory_lock
from app.core.database.database import engine
from app.core.database.postgres_tools import (
    PostgresClientError,
    archive_version_error,
    get_server_major,
    missing_client_error,
    pg_restore_binary,
    psql_binary,
    redact_client_output,
)
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.core.utils.security import SecurityValidator
from app.mcp.db import mcp_session
from app.mcp.lifecycle import notify_reset, revoke_after_restore
from app.models.models import BackupRecord
from app.services.mcp_access_service import Notice
from app.services.backup_service import (
    BACKUP_HISTORY_RELATIONS,
    DATABASE_DUMP_MEMBER,
    DATABASE_DUMP_SUFFIX,
    RESTORE_STAGING_PREFIX,
    BackupService,
    backup_excluded_paths,
    is_excluded_from_backup,
)

logger = get_logger(__name__, "app")

_UPLOADS_PREFIX = "uploads/"
_LEGACY_DB_MEMBER = "database.sql"
# Preferred first, so an archive holding both restores the custom-format dump.
_DB_MEMBERS = (DATABASE_DUMP_MEMBER, _LEGACY_DB_MEMBER)
_DUMP_MAGIC = b"PGDMP"
RESTORE_WORK_DIR_PREFIX = ".restore-"
# Temporary copies of a dump, made in backup_dir while a database restore runs
_DUMP_WORK_DIR_PREFIX = "restore-work-"
_STAGING_PREFIX = RESTORE_STAGING_PREFIX
_PREVIOUS_PREFIX = f"{RESTORE_WORK_DIR_PREFIX}previous-"
_DRIVE_PREFIX = re.compile(r"[A-Za-z]:")
_CREATE_INDEX = re.compile(
    r'^CREATE (?:UNIQUE )?INDEX ("(?:[^"]|"")+"|\S+) ON (?:ONLY )?(\S+)', re.MULTILINE
)

_T = TypeVar("_T")


RESTORE_BUSY_MESSAGE = "Another restore or an imaging import is in progress"
UPLOADED_FILE_PREFIX = "uploaded_"
SQL_CONNECT_REFUSED_MESSAGE = (
    "This SQL backup switches to another database (pg_dumpall or pg_dump --create "
    "output), which a restore here cannot do. Restore it on the host with psql, or "
    "use a .dump backup instead."
)
PSQL_TOO_OLD_MESSAGE = (
    "The bundled psql is too old to restore SQL backups safely. Update the PostgreSQL "
    "client tools, or use a .dump backup instead."
)
# pg_dump 17.6+ opens a plain dump with the first and closes it with the second
_RESTRICT_LINE = re.compile(rb"^\\restrict ([A-Za-z0-9]+)\r?\n?$")
_UNRESTRICT_LINE = re.compile(rb"^\\unrestrict ([A-Za-z0-9]+)\r?\n?$")
# Only to skip COPY data; \restrict, not this scan, is what blocks psql commands
_COPY_FROM_STDIN = re.compile(rb"(?i)^\s*copy\s.*\sfrom\s+stdin\b")
_CONNECT_LINE = re.compile(rb"^\s*\\(?:connect|c)\s")
_SQL_SPECIAL = re.compile(rb"""['"$;]|--|/\*""")
_DOLLAR_TAG = re.compile(rb"\$(?:[A-Za-z_\x80-\xff][A-Za-z0-9_\x80-\xff]*)?\$")
_IDENT_CHAR = re.compile(rb"[A-Za-z0-9_$\x80-\xff]")
_BLOCK_COMMENT_MARK = re.compile(rb"/\*|\*/")
_QUOTE_OR_BACKSLASH = re.compile(rb"['\\]")
_STANDARD_STRINGS_SET = re.compile(
    rb"(?i)^\s*set\s+(?:session\s+|local\s+)?standard_conforming_strings"
    rb"\s*(?:=|to\b)\s*'?(on|off|true|false|default)\b"
)
_STANDARD_STRINGS_RESET = re.compile(
    rb"(?i)^\s*reset\s+(?:standard_conforming_strings|all)\b"
)
MISTYPED_FILES_BACKUP_MESSAGE = (
    "This backup was uploaded as a files backup but holds a database. Upload it "
    "again so it restores as a full backup."
)
EMPTY_ARCHIVE_REFUSED_MESSAGE = "This backup holds no database objects to restore."


class RestoreInProgressError(Exception):
    """Another restore or an imaging import holds the uploads lock."""


class RestoreRefusedError(Exception):
    """The restore was refused before anything changed; the message is safe to show."""


# Raised with messages written for the admin, so wrappers pass them through unchanged.
USER_FACING_RESTORE_ERRORS = (RestoreRefusedError, PostgresClientError)


@contextmanager
def _restore_lock() -> Iterator[None]:
    """Hold the uploads lock exclusively for one restore, across every process.

    Raises RestoreInProgressError at once if another restore or an imaging import
    holds it.
    """
    with try_advisory_lock(
        engine,
        UPLOADS_RESTORE_LOCK_KEY,
        shared=False,
        release_failed_event="restore_lock_release_failed",
    ) as acquired:
        if not acquired:
            raise RestoreInProgressError(RESTORE_BUSY_MESSAGE)
        yield


async def _run_to_completion(func: Callable[..., _T], *args: Any) -> _T:
    """Run func in a worker thread, finishing it even if the caller is cancelled.

    Cancellation is handled as in _finish_before_cancelling.
    """
    return await _finish_before_cancelling(asyncio.to_thread(func, *args))


async def _finish_before_cancelling(work: Awaitable[_T]) -> _T:
    """Await work to its end even if the caller is cancelled.

    If the caller is cancelled, waits for the work to finish before re-raising the
    cancellation, so locks held by the caller outlive it. An error the work raised
    meanwhile is attached to the cancellation as restore_step_error.
    """
    task = asyncio.ensure_future(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError as cancel:
        while not task.done():
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError:
                continue
        if not task.cancelled() and task.exception() is not None:
            cancel.restore_step_error = task.exception()
        raise


def _safe_member_path(name: str) -> PurePosixPath:
    """Normalized relative path for an archive member name.

    Raises ValueError for an empty, absolute, drive-qualified or backslash path, or
    one with a parent ('..') component.
    """
    path = PurePosixPath(name)
    if (
        "\\" in name
        or path.is_absolute()
        or not path.parts
        or ".." in path.parts
        or _DRIVE_PREFIX.match(name)
    ):
        raise ValueError(f"Unsafe path in backup archive: {name}")
    return path


def _move_contents(source: Path, destination: Path, keep: FrozenSet[Path]) -> None:
    """Move every entry of source into destination, merging into existing directories.

    Paths in keep stay in source; directories above them are walked into, not moved.
    """
    for child in list(source.iterdir()):
        if child in keep:
            continue
        target = destination / child.name
        is_real_dir = child.is_dir() and not child.is_symlink()
        if is_real_dir and (target.is_dir() or any(child in k.parents for k in keep)):
            target.mkdir(exist_ok=True)
            _move_contents(child, target, keep)
        else:
            child.rename(target)


def _database_member(names: Any) -> Optional[str]:
    """The archive's database dump member, or None when it has neither format."""
    return next((name for name in _DB_MEMBERS if name in names), None)


def _is_custom_dump(path: Path) -> bool:
    """True for a .dump name or a custom-format header, so a renamed archive never reaches psql."""
    if path.suffix.lower() == DATABASE_DUMP_SUFFIX:
        return True
    try:
        with open(path, "rb") as f:
            return f.read(len(_DUMP_MAGIC)) == _DUMP_MAGIC
    except OSError:
        return False


def _holds_plain_sql(path: Path, backup_type: str) -> bool:
    """True when restoring this backup would hand its database payload to psql."""
    if backup_type == "database":
        return not _is_custom_dump(path)
    if backup_type != "full":
        return False
    try:
        with zipfile.ZipFile(path, "r") as zipf:
            if _database_member(zipf.namelist()) != _LEGACY_DB_MEMBER:
                return False
            # The restore routes a database.sql holding an archive header to pg_restore.
            with zipf.open(_LEGACY_DB_MEMBER) as member:
                return member.read(len(_DUMP_MAGIC)) != _DUMP_MAGIC
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError):
        return False


@contextmanager
def _open_plain_sql(path: Path, backup_type: str) -> Iterator[IO[bytes]]:
    """The SQL of a backup that _holds_plain_sql accepts, as a binary stream."""
    if backup_type == "database":
        with open(path, "rb") as sql:
            yield sql
        return
    with zipfile.ZipFile(path, "r") as zipf, zipf.open(_LEGACY_DB_MEMBER) as sql:
        yield sql


def _is_blank_or_comment(line: bytes) -> bool:
    stripped = line.strip()
    return not stripped or stripped.startswith(b"--")


class _SqlLexState:
    """Whether each fed line of a psql script starts outside SQL quotes and comments."""

    def __init__(self) -> None:
        self._closer: Optional[bytes] = None
        self._backslash_escapes = False
        self._comment_depth = 0
        self._standard_strings = True
        self.in_statement = False

    @property
    def neutral(self) -> bool:
        return self._closer is None and not self._comment_depth

    def feed(self, line: bytes) -> None:
        if self.neutral and not self.in_statement:
            setting = _STANDARD_STRINGS_SET.match(line)
            if setting:
                self._standard_strings = setting.group(1).lower() not in (
                    b"off",
                    b"false",
                )
            elif _STANDARD_STRINGS_RESET.match(line):
                self._standard_strings = True
        pos = 0
        while pos < len(line):
            if self._comment_depth:
                pos = self._skip_block_comment(line, pos)
            elif self._closer is not None:
                pos = self._skip_quoted(line, pos)
            else:
                pos = self._skip_code(line, pos)

    def _skip_code(self, line: bytes, pos: int) -> int:
        match = _SQL_SPECIAL.search(line, pos)
        code_end = match.start() if match else len(line)
        if line[pos:code_end].strip():
            self.in_statement = True
        if match is None:
            return len(line)
        token, start = match.group(), match.start()
        if token == b"--":
            return len(line)
        if token == b"/*":
            self._comment_depth = 1
            return match.end()
        if token == b";":
            self.in_statement = False
            return match.end()
        self.in_statement = True
        # A $ or quote that continues an identifier, like a$b$, opens nothing
        follows_ident = start > 0 and _IDENT_CHAR.match(line, start - 1) is not None
        if token == b"$":
            tag = None if follows_ident else _DOLLAR_TAG.match(line, start)
            if tag is None:
                return match.end()
            self._closer = tag.group()
            return tag.end()
        if token == b"'":
            if follows_ident and line[start - 1 : start] in (b"E", b"e"):
                self._backslash_escapes = (
                    start < 2 or _IDENT_CHAR.match(line, start - 2) is None
                )
            else:
                self._backslash_escapes = not self._standard_strings
        self._closer = token
        return match.end()

    def _skip_quoted(self, line: bytes, pos: int) -> int:
        closer = self._closer
        while True:
            if self._backslash_escapes:
                stop = _QUOTE_OR_BACKSLASH.search(line, pos)
                if stop is None:
                    return len(line)
                if stop.group() == b"\\":
                    pos = stop.end() + 1
                    continue
                found = stop.start()
            else:
                found = line.find(closer, pos)
                if found < 0:
                    return len(line)
            pos = found + len(closer)
            # A doubled quote stands for itself; dollar quotes have no escape
            if len(closer) == 1 and line[pos : pos + 1] == closer:
                pos += 1
                continue
            self._closer = None
            self._backslash_escapes = False
            return pos

    def _skip_block_comment(self, line: bytes, pos: int) -> int:
        while self._comment_depth:
            mark = _BLOCK_COMMENT_MARK.search(line, pos)
            if mark is None:
                return len(line)
            self._comment_depth += 1 if mark.group() == b"/*" else -1
            pos = mark.end()
        return pos


def _restricted_sql_lines(sql: IO[bytes]) -> Iterator[bytes]:
    """The SQL's lines without pg_dump's own restrict pair.

    Only the pair's positions are dropped: a \\restrict before any SQL, and the
    \\unrestrict with its key after all SQL. Matching lines elsewhere are kept.

    Raises:
        RestoreRefusedError: a line outside COPY data and SQL quotes is a \\connect,
            which a restricted psql would reject only after tables are dropped.
    """
    lex = _SqlLexState()
    in_copy = False
    in_header = True
    dump_key = None
    # A closing \unrestrict and the lines after it, held until no SQL follows
    held: List[bytes] = []
    for line in sql:
        if held:
            if _is_blank_or_comment(line):
                held.append(line)
                continue
            yield from held
            held = []
        if in_copy:
            in_copy = line.rstrip(b"\r\n") != b"\\."
            yield line
            continue
        if in_header:
            opening = _RESTRICT_LINE.match(line)
            if opening:
                dump_key = opening.group(1)
                in_header = False
                continue
            in_header = _is_blank_or_comment(line)
        if lex.neutral:
            closing = _UNRESTRICT_LINE.match(line)
            if dump_key is not None and closing and closing.group(1) == dump_key:
                held = [line]
                continue
            if _CONNECT_LINE.match(line):
                raise RestoreRefusedError(SQL_CONNECT_REFUSED_MESSAGE)
            # psql takes the rest of a backslash line as the command's arguments
            if line.lstrip().startswith(b"\\"):
                yield line
                continue
            in_copy = not lex.in_statement and _COPY_FROM_STDIN.match(line) is not None
        lex.feed(line)
        yield line
    yield from held[1:]


def _plain_sql_refusal(path: Path, backup_type: str) -> Optional[str]:
    """Why this backup's SQL must not reach psql, or None, also for other backups."""
    if not _holds_plain_sql(path, backup_type):
        return None
    try:
        with _open_plain_sql(path, backup_type) as sql:
            deque(_restricted_sql_lines(sql), maxlen=0)
    except RestoreRefusedError as refusal:
        return str(refusal)
    # zipfile raises RuntimeError for an encrypted member, NotImplementedError for a method
    except (
        zipfile.BadZipFile,
        zlib.error,
        EOFError,
        OSError,
        RuntimeError,
        NotImplementedError,
    ):
        pass
    return None


def _write_restricted_sql(source: Path, destination: Path, key: str) -> None:
    """Copy source's SQL to destination behind a psql restrict that only key lifts."""
    with open(source, "rb") as sql, open(destination, "wb", buffering=1 << 20) as out:
        out.write(b"\\restrict " + key.encode() + b"\n")
        out.writelines(_restricted_sql_lines(sql))


def _zip_holds_database(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path, "r") as zipf:
            return _database_member(zipf.namelist()) is not None
    except (zipfile.BadZipFile, OSError):
        return False


def _restore_refusal(record: Any, path: Path) -> Optional[str]:
    """Why this backup must not be restored, as a message safe to show, or None.

    Reads all of a plain SQL backup, so run it off the event loop.
    """
    backup_type = str(record.backup_type)
    sql_refusal = _plain_sql_refusal(path, backup_type)
    if sql_refusal is not None:
        return sql_refusal
    # Verify can relabel an upload's status; the server-assigned file name never changes.
    if not (record.status == "uploaded" or path.name.startswith(UPLOADED_FILE_PREFIX)):
        return None
    # Uploads typed before full backups were recognised would replace every upload.
    if backup_type == "files" and _zip_holds_database(path):
        return MISTYPED_FILES_BACKUP_MESSAGE
    return None


def _run_pg_restore(
    args: List[str],
    timeout: int,
    env: Optional[Dict[str, str]] = None,
    binary: Optional[str] = None,
) -> str:
    """Run pg_restore with args and return its stdout.

    binary defaults to the newest bundled pg_restore.

    Raises:
        PostgresClientError: pg_restore is missing, or the archive was written by a
            newer pg_dump.
        Exception: pg_restore failed or timed out.
    """
    try:
        result = subprocess.run(
            [binary or pg_restore_binary(), *args],
            env=env,
            check=True,
            stderr=subprocess.PIPE,
            stdout=subprocess.PIPE,
            # Archive names need not decode in the server locale; --use-list reads only IDs.
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.CalledProcessError as e:
        version_error = archive_version_error(e.stderr)
        if version_error is not None:
            raise version_error
        error_details = f"pg_restore failed with exit code {e.returncode}"
        output = redact_client_output(e.stderr)
        if output:
            error_details += f". Error output: {output}"
        logger.error(error_details)
        raise Exception(error_details)
    except subprocess.TimeoutExpired:
        logger.error("pg_restore timed out")
        raise Exception("pg_restore timed out")
    except FileNotFoundError as e:
        raise missing_client_error("pg_restore") from e
    output = redact_client_output(result.stderr)
    if output:
        logger.info(f"pg_restore messages: {output}")
    return result.stdout


def _probe_restore_session(
    binary: str,
    connection_args: List[str],
    dump: Path,
    env: Dict[str, str],
    server_major: Optional[int],
) -> None:
    """Connect pg_restore to the server and set up its session, restoring nothing.

    Raises:
        PostgresClientError: pg_restore is missing, cannot read the archive, or the
            server rejected a setting it sends.
        Exception: pg_restore could not connect or timed out.
    """
    with _use_list(";\n") as nothing_selected:
        try:
            subprocess.run(
                [
                    binary,
                    *connection_args,
                    "--single-transaction",
                    "--exit-on-error",
                    *nothing_selected,
                    str(dump),
                ],
                env=env,
                check=True,
                stderr=subprocess.PIPE,
                stdout=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
        except FileNotFoundError as e:
            raise missing_client_error("pg_restore") from e
        except subprocess.TimeoutExpired as e:
            logger.error("pg_restore connection check timed out")
            raise Exception(
                "Database restore aborted before any changes: "
                "pg_restore connection check timed out"
            ) from e
        except subprocess.CalledProcessError as e:
            version_error = archive_version_error(e.stderr, server_major)
            if version_error is not None:
                raise version_error from e
            # Nothing was selected, so the output holds settings and names, never rows.
            output = (e.stderr or "").strip()
            logger.error(f"pg_restore connection check failed: {output}")
            if "could not execute query" in output:
                server = f"PostgreSQL {server_major} " if server_major else ""
                raise PostgresClientError(
                    f"The {server}database server rejected a setting this pg_restore "
                    f"sends, so nothing was changed. Use a pg_restore from the same "
                    f"PostgreSQL major version as the server."
                ) from e
            raise Exception(
                "Database restore aborted before any changes: pg_restore could not "
                "connect to the database"
            ) from e


def _archive_toc(path: Path) -> str:
    """A custom-format archive's table of contents, as pg_restore --list prints it."""
    return _run_pg_restore(["--list", str(path)], timeout=300)


def _toc_entries(toc: str) -> List[str]:
    """The object lines of a table of contents, without comments or blank lines."""
    return [
        line for line in toc.splitlines() if line.strip() and not line.startswith(";")
    ]


def _without_backup_history(
    toc: str, relations: FrozenSet[str], indexes: FrozenSet[str] = frozenset()
) -> str:
    """A table of contents minus every entry naming a skipped relation or public index."""
    # The list prints names unquoted, so an index name can hold spaces.
    skipped_indexes = {f"INDEX public {name}" for name in indexes} | {
        f"COMMENT public INDEX {name}" for name in indexes
    }

    def _skipped(line: str) -> bool:
        identity = _toc_identity(line)
        return identity in skipped_indexes or not relations.isdisjoint(identity.split())

    kept = (line for line in toc.splitlines() if not _skipped(line))
    return "\n".join(kept) + "\n"


def _toc_identity(line: str) -> str:
    """A TOC entry's type, schema and name, without its IDs or owner; '' for other lines."""
    # The owner is the last field and may be empty, which leaves a trailing space.
    parts = line.rpartition(" ")[0].split(" ", 3)
    return parts[3] if len(parts) == 4 else ""


def _unquote_identifier(name: str) -> str:
    if name.startswith('"'):
        return name[1:-1].replace('""', '"')
    return name


@contextmanager
def _use_list(body: str) -> Iterator[List[str]]:
    """pg_restore arguments that select the entries in body, valid inside the block."""
    with tempfile.TemporaryDirectory() as work_dir:
        list_file = Path(work_dir) / "restore.list"
        list_file.write_text(body, encoding="utf-8")
        yield ["--use-list", str(list_file)]


def _history_index_names(path: Path, toc: str) -> FrozenSet[str]:
    """Names of the archive's indexes on the backup history table, read without a database."""
    # Index entries name the index, not its table, so the table comes from their DDL.
    index_entries = [line for line in _toc_entries(toc) if " INDEX " in line]
    if not index_entries:
        return frozenset()
    with _use_list("\n".join(index_entries) + "\n") as selection:
        ddl = _run_pg_restore([*selection, "--file", "-", str(path)], timeout=300)
    history_table = f"public.{BackupRecord.__tablename__}"
    return frozenset(
        _unquote_identifier(name)
        for name, table in _CREATE_INDEX.findall(ddl)
        if table.replace('"', "") == history_table
    )


def _restore_list(path: Path) -> str:
    """The archive's table of contents minus backup history, as a --use-list file body.

    Raises:
        RestoreRefusedError: nothing in the archive is left to restore.
    """
    toc = _archive_toc(path)
    kept = _without_backup_history(
        toc, frozenset(BACKUP_HISTORY_RELATIONS), _history_index_names(path, toc)
    )
    if not _toc_entries(kept):
        raise RestoreRefusedError(EMPTY_ARCHIVE_REFUSED_MESSAGE)
    return kept


@contextmanager
def _custom_dump(path: Path, backup_type: str) -> Iterator[Optional[Path]]:
    """Yield a backup's custom-format dump, copied out of a full backup, or None if it has none."""
    if backup_type == "database":
        yield path if _is_custom_dump(path) else None
        return
    member = None
    if backup_type == "full":
        with zipfile.ZipFile(path, "r") as zipf:
            member = _database_member(zipf.namelist())
    if member is None:
        yield None
        return
    with tempfile.TemporaryDirectory() as work_dir, zipfile.ZipFile(path) as zipf:
        dump = _extract_member(zipf, member, Path(work_dir))
        yield dump if _is_custom_dump(dump) else None


def _backup_restore_list(path: Path, backup_type: str) -> Optional[str]:
    """The restore list for a backup's custom-format dump, or None when it has none.

    Raises as _restore_list does.
    """
    with _custom_dump(path, backup_type) as dump:
        return None if dump is None else _restore_list(dump)


def _verify_dump_archive(path: Path) -> None:
    """Read and decompress every block of a custom-format archive without touching a database.

    Raises as _run_pg_restore does when the archive is truncated, corrupt or too new.
    """
    _run_pg_restore(["--file", os.devnull, str(path)], timeout=3600)


def _extract_member(zipf: zipfile.ZipFile, member: str, dest_dir: Path) -> Path:
    """Copy one archive member into dest_dir and return the copy's path."""
    copy = dest_dir / member
    with zipf.open(member) as source, open(copy, "wb") as target:
        shutil.copyfileobj(source, target)
    return copy


def _manifest_lists_files(manifest: Any) -> bool:
    """True if a full backup's manifest declares a files component, even an empty one."""
    components = manifest.get("components") if isinstance(manifest, dict) else None
    return isinstance(components, dict) and "files" in components


def _check_backup_readable(path: Path, backup_type: str) -> None:
    """Raise unless a backup reads intact and has what its type needs.

    Custom-format dumps, bare or inside a full backup, are read in full by pg_restore.

    Raises:
        ValueError: the ZIP cannot be opened, is damaged, or lacks a database dump.
        Exception: pg_restore could not read a dump, as _verify_dump_archive.
    """
    if backup_type != "database":
        try:
            with zipfile.ZipFile(path, "r") as zipf:
                names = zipf.namelist()
                damaged = zipf.testzip()
        except (zipfile.BadZipFile, zlib.error, EOFError) as e:
            raise ValueError(f"Backup archive cannot be opened: {e}") from e
        if damaged is not None:
            raise ValueError(f"Backup archive member {damaged} is damaged")
        if backup_type == "full" and _database_member(names) is None:
            raise ValueError("Backup archive has no database dump")
    with _custom_dump(path, backup_type) as dump:
        if dump is not None:
            _verify_dump_archive(dump)


class RestoreService:
    """Service for restoring database and file backups using native PostgreSQL tools."""

    def __init__(self, db: Session):
        self.db = db
        self.backup_dir = settings.BACKUP_DIR
        self.upload_dir = settings.UPLOAD_DIR
        # Set once tables are dropped or uploads are moved; earlier failures change nothing.
        self._data_changed = False

    def _debug_print(self, message: str):
        """Print debug message only if DEBUG mode is enabled."""
        if settings.DEBUG:
            print(message)

    async def preview_restore(self, backup_id: int) -> Dict[str, Any]:
        """
        Preview what will be affected by a restore operation.

        Args:
            backup_id: ID of the backup to preview

        Returns:
            Dictionary containing preview information
        """
        try:
            # Get backup record
            backup_record = (
                self.db.query(BackupRecord).filter(BackupRecord.id == backup_id).first()
            )
            if not backup_record:
                raise ValueError(f"Backup with ID {backup_id} not found")

            backup_path = Path(backup_record.file_path)  # type: ignore
            if not backup_path.exists():
                raise ValueError(f"Backup file does not exist: {backup_path}")

            backup_type = str(backup_record.backup_type)

            preview_info = {
                "backup_id": backup_id,
                "backup_type": backup_type,
                "backup_created": backup_record.created_at.isoformat(),
                "backup_size": backup_record.size_bytes,
                "backup_description": backup_record.description,
                "warnings": [],
                "affected_data": {},
            }

            if backup_type == "database":
                preview_info.update(await self._preview_database_restore(backup_path))
            elif backup_type == "files":
                preview_info.update(await self._preview_files_restore(backup_path))
            elif backup_type == "full":
                preview_info.update(await self._preview_full_restore(backup_path))
            else:
                raise ValueError(f"Unsupported backup type: {backup_type}")

            refusal = await _run_to_completion(
                _restore_refusal, backup_record, backup_path
            )
            # A database preview already reports a dump with nothing to restore.
            if refusal is None and backup_type == "full":
                refusal = await self._empty_archive_refusal(backup_path, backup_type)
            if refusal is not None:
                preview_info["warnings"].insert(0, refusal)

            return preview_info

        except Exception as e:
            logger.error(f"Failed to preview restore for backup {backup_id}: {str(e)}")
            raise Exception(f"Failed to preview restore: {str(e)}")

    @staticmethod
    async def _empty_archive_refusal(
        backup_path: Path, backup_type: str
    ) -> Optional[str]:
        """The refusal execute would raise for a dump with nothing to restore, or None."""
        try:
            await _run_to_completion(_backup_restore_list, backup_path, backup_type)
        except RestoreRefusedError as e:
            return str(e)
        except Exception as e:
            # The type-specific analysis reports unreadable archives to the admin.
            logger.warning(f"Could not check backup for restorable entries: {e}")
        return None

    async def _preview_database_restore(self, backup_path: Path) -> Dict[str, Any]:
        """Preview database restore operation."""
        try:
            # Get current database statistics
            current_stats = await self._get_database_stats()

            if _is_custom_dump(backup_path):
                backup_stats = await self._analyze_dump_backup(backup_path)
            else:
                backup_stats = await self._analyze_sql_backup(backup_path)

            warnings = []

            # Check for potential data loss
            if current_stats.get("total_records", 0) > 0:
                warnings.append("Current database contains data that will be replaced")

            warnings.append("Current backup records will be preserved")

            # Check backup age
            backup_mtime = datetime.fromtimestamp(backup_path.stat().st_mtime)
            backup_age_days = (datetime.now() - backup_mtime).days
            if backup_age_days > 7:
                warnings.append(f"Backup is {backup_age_days} days old")

            return {
                "warnings": warnings,
                "affected_data": {
                    "current_database": current_stats,
                    "backup_content": backup_stats,
                    "restore_method": "Full database replacement",
                },
            }

        except Exception as e:
            logger.error(f"Failed to preview database restore: {str(e)}")
            unreadable = (
                str(e)
                if isinstance(e, USER_FACING_RESTORE_ERRORS)
                else "Could not analyze the backup. See the server logs for details."
            )
            return {
                "warnings": [unreadable],
                "affected_data": {"error": "Backup analysis failed"},
            }

    async def _preview_files_restore(self, backup_path: Path) -> Dict[str, Any]:
        """Preview files restore operation."""
        try:
            # Analyze ZIP file contents
            file_list = []
            total_files = 0
            total_size = 0

            with zipfile.ZipFile(backup_path, "r") as zipf:
                for info in zipf.infolist():
                    if not info.is_dir():
                        file_list.append(
                            {
                                "filename": info.filename,
                                "size": info.file_size,
                                "modified": datetime(*info.date_time).isoformat(),
                            }
                        )
                        total_files += 1
                        total_size += info.file_size

            # Check current uploads directory
            current_files = []
            current_total = 0
            if self.upload_dir.exists():
                for file_path in self.upload_dir.rglob("*"):
                    if file_path.is_file():
                        current_files.append(
                            str(file_path.relative_to(self.upload_dir))
                        )
                        current_total += 1

            warnings = []
            if current_total > 0:
                warnings.append(
                    f"Current uploads directory contains {current_total} files that will be replaced"
                )

            return {
                "warnings": warnings,
                "affected_data": {
                    "backup_files": {
                        "total_files": total_files,
                        "total_size": total_size,
                        "sample_files": file_list[:10],  # Show first 10 files
                    },
                    "current_files": {
                        "total_files": current_total,
                        "sample_files": current_files[:10],
                    },
                    "restore_method": "Complete files replacement",
                },
            }

        except Exception as e:
            logger.error(f"Failed to preview files restore: {str(e)}")
            return {
                "warnings": [
                    "Could not analyze the backup. See the server logs for details."
                ],
                "affected_data": {"error": "Backup analysis failed"},
            }

    async def _preview_full_restore(self, backup_path: Path) -> Dict[str, Any]:
        """Preview full backup restore operation."""
        try:
            # Analyze ZIP file contents to identify components
            components = []

            with zipfile.ZipFile(backup_path, "r") as zipf:
                file_list = zipf.namelist()

                # Check for manifest file
                manifest_data = None
                if "backup_manifest.json" in file_list:
                    with zipf.open("backup_manifest.json") as f:
                        manifest_data = json.loads(f.read().decode("utf-8"))

                # Check components
                if _database_member(file_list) is not None:
                    components.append("Database")

                # The same selection the restore uses, so skipped entries count as no files.
                members = self._upload_members(zipf, prefix_required=True)
                has_files = bool(members)
                total_files = len(members)
                total_size = sum(member.file_size for member, _ in members)

                if has_files or _manifest_lists_files(manifest_data):
                    components.append("Files")

            # Get current system stats
            current_db_stats = await self._get_database_stats()
            restores_files = "Files" in components
            current_files = 0
            if restores_files:
                if self.upload_dir.exists():
                    current_files = sum(
                        1 for f in self.upload_dir.rglob("*") if f.is_file()
                    )
                scope = [
                    "This will restore BOTH database and files",
                    "All current data will be replaced",
                ]
                restore_method = "Complete system replacement (database + files)"
            else:
                scope = [
                    "This will restore the database only; current uploads are kept",
                    "The current database will be replaced",
                ]
                restore_method = "Full database replacement"
            warnings = [
                *scope,
                "Current backup records will be preserved",
                "Safety backups will be created before restore",
            ]

            if current_db_stats.get("total_records", 0) > 0:
                warnings.append(
                    f"Current database has {current_db_stats['total_records']} records"
                )

            if current_files > 0:
                warnings.append(f"Current uploads directory has {current_files} files")

            if restores_files and not has_files:
                warnings.append(
                    "The backup holds no files; restoring it removes the current "
                    "uploads, except the trash"
                )

            return {
                "warnings": warnings,
                "affected_data": {
                    "backup_components": components,
                    "backup_manifest": manifest_data,
                    "backup_files_count": total_files,
                    "backup_files_size": total_size,
                    "current_database": current_db_stats,
                    "current_files_count": current_files,
                    "restore_method": restore_method,
                },
            }

        except Exception as e:
            logger.error(f"Failed to preview full restore: {str(e)}")
            return {
                "warnings": [
                    "Could not analyze the backup. See the server logs for details."
                ],
                "affected_data": {"error": "Backup analysis failed"},
            }

    async def execute_restore(
        self, backup_id: int, confirmation_token: str
    ) -> Dict[str, Any]:
        """
        Execute a restore operation with safety checks.

        Args:
            backup_id: ID of the backup to restore
            confirmation_token: Security token to confirm the operation

        Returns:
            Dictionary containing restore results

        Raises:
            RestoreInProgressError: another restore or an imaging import, in any
                process, is running.
        """
        with _restore_lock():
            return await self._execute_restore_locked(backup_id, confirmation_token)

    async def _execute_restore_locked(
        self, backup_id: int, confirmation_token: str
    ) -> Dict[str, Any]:
        safety_backup_id = None
        self._data_changed = False
        await _run_to_completion(self._remove_stale_dump_work_dirs)
        try:
            self._debug_print(
                f"🔐 RESTORE DEBUG: Starting restore execution for backup ID: {backup_id}"
            )

            # Validate confirmation token (simple implementation)
            expected_token = f"restore_{backup_id}_{datetime.now().strftime('%Y%m%d')}"
            if confirmation_token != expected_token:
                self._debug_print(
                    f"RESTORE DEBUG: Invalid confirmation token. Expected: {expected_token}, Got: {confirmation_token}"
                )
                raise ValueError("Invalid confirmation token")

            self._debug_print("RESTORE DEBUG: Confirmation token validated")

            # Get backup record and extract needed data using the original session
            self._debug_print(
                f"RESTORE DEBUG: Looking up backup record for ID: {backup_id}"
            )
            backup_record = (
                self.db.query(BackupRecord).filter(BackupRecord.id == backup_id).first()
            )
            if not backup_record:
                self._debug_print(
                    f"RESTORE DEBUG: Backup with ID {backup_id} not found in database"
                )
                raise ValueError(f"Backup with ID {backup_id} not found")

            # Extract data from the record before any operations that might detach it
            backup_type = str(backup_record.backup_type)
            backup_file_path = str(backup_record.file_path)

            self._debug_print(
                f"RESTORE DEBUG: Backup details - Type: {backup_type}, Path: {backup_file_path}"
            )

            backup_path = Path(backup_file_path)  # type: ignore
            if not backup_path.exists():
                self._debug_print(
                    f"RESTORE DEBUG: Backup file does not exist at: {backup_path}"
                )
                raise ValueError(f"Backup file does not exist: {backup_path}")

            self._debug_print(
                f"RESTORE DEBUG: Backup file exists, size: {backup_path.stat().st_size} bytes"
            )

            refusal = await _run_to_completion(
                _restore_refusal, backup_record, backup_path
            )
            if refusal is not None:
                raise RestoreRefusedError(refusal)
            restore_list = await _run_to_completion(
                _backup_restore_list, backup_path, backup_type
            )

            logger.info(f"Starting restore operation for backup {backup_id}")

            # Create safety backup before restore
            self._debug_print("RESTORE DEBUG: Creating safety backup before restore...")
            safety_backup_id = await self._create_safety_backup(backup_type)
            self._debug_print(
                f"RESTORE DEBUG: Safety backup created with ID: {safety_backup_id}"
            )

            self._debug_print(
                f"🔄 RESTORE DEBUG: Starting {backup_type} restore process..."
            )
            if backup_type == "database":
                result = await self._restore_database(backup_path, restore_list)
            elif backup_type == "files":
                result = await self._restore_files(backup_path)
            elif backup_type == "full":
                result = await self._restore_full_backup(backup_path, restore_list)
            else:
                self._debug_print(
                    f"RESTORE DEBUG: Unsupported backup type: {backup_type}"
                )
                raise ValueError(f"Unsupported backup type: {backup_type}")

            if backup_type in ("database", "full"):
                self._revoke_mcp_tokens()

            result.update(
                {
                    "backup_id": backup_id,
                    "backup_type": backup_type,
                    "safety_backup_id": safety_backup_id,
                    "restore_completed": datetime.now().isoformat(),
                }
            )

            self._debug_print(
                f"RESTORE DEBUG: Restore operation completed successfully for backup {backup_id}"
            )
            logger.info(
                f"Restore operation completed successfully for backup {backup_id}"
            )
            return result

        except asyncio.CancelledError as cancel:
            step_error = getattr(cancel, "restore_step_error", None)
            if step_error is not None:
                self._report_restore_failure(backup_id, safety_backup_id, step_error)
            raise
        except Exception as e:
            # A refusal happens before anything changes, so it is not a failed restore.
            if not isinstance(e, RestoreRefusedError):
                self._report_restore_failure(backup_id, safety_backup_id, e)
            # Once tables are dropped, "refused or unreadable" would hide that data changed.
            if isinstance(e, USER_FACING_RESTORE_ERRORS) and not self._data_changed:
                raise
            raise Exception(f"Failed to execute restore: {str(e)}")

    @staticmethod
    def _revoke_mcp_tokens() -> None:
        """Revoke every MCP token in the restored database, and load its MCP settings.

        Never raises: the restore itself succeeded. MCP is switched off in this process
        first, so if revoking fails (a dump older than the MCP tables, say) it stays off.
        """
        settings.MCP_INSTANCE_ENABLED = False
        try:
            with mcp_session() as db:
                affected = revoke_after_restore(db)
        except Exception as e:
            logger.error(
                "Could not revoke MCP tokens after the restore; MCP stays off",
                extra={
                    LogFields.CATEGORY: "security",
                    LogFields.EVENT: "mcp_restore_revoke_failed",
                    LogFields.ERROR: type(e).__name__,
                },
            )
            return
        notify_reset(affected, Notice.RESTORE)

    def _report_restore_failure(
        self, backup_id: int, safety_backup_id: Any, error: BaseException
    ) -> None:
        """Roll back the session and log the failure, naming the safety backup if data changed."""
        # Rollback any pending transaction to prevent transaction abort errors
        try:
            self.db.rollback()
            logger.debug("Rolled back transaction after restore failure")
        except Exception as rollback_error:
            logger.warning(f"Could not rollback transaction: {str(rollback_error)}")

        logger.error(f"Failed to execute restore for backup {backup_id}: {str(error)}")
        if self._data_changed and safety_backup_id is not None:
            logger.error(
                f"Restore of backup {backup_id} left data partly changed; restore "
                f"safety backup {safety_backup_id} to roll back",
                extra={
                    LogFields.CATEGORY: "app",
                    LogFields.EVENT: "restore_incomplete",
                    LogFields.RECORD_ID: backup_id,
                },
            )

    async def _create_safety_backup(self, backup_type: str) -> int:
        """Create a safety backup before restore operation."""
        try:
            backup_service = BackupService(self.db)
            description = f"Safety backup before restore - {datetime.now().isoformat()}"

            if backup_type == "database":
                result = await backup_service.create_database_backup(description)
            elif backup_type == "files":
                result = await backup_service.create_files_backup(description)
            elif backup_type == "full":
                result = await backup_service.create_full_backup(description)
            else:
                raise ValueError(f"Unknown backup type: {backup_type}")

            # The restore replaces current data, so the copy it falls back on must be readable.
            await _run_to_completion(
                _check_backup_readable, Path(result["file_path"]), backup_type
            )

            logger.info(f"Created and checked safety backup with ID: {result['id']}")
            return result["id"]

        except PostgresClientError:
            raise
        except Exception as e:
            logger.error(f"Failed to create safety backup: {str(e)}")
            raise Exception(f"Failed to create safety backup: {str(e)}")

    async def _restore_database(
        self, backup_path: Path, restore_list: Optional[str] = None
    ) -> Dict[str, Any]:
        """Replace the database with a dump in one transaction.

        A custom-format archive restores through pg_restore, without its backup history
        entries; anything else is legacy SQL run by psql with backslash commands blocked.

        Raises:
            RestoreRefusedError: the archive holds nothing to restore, or the SQL
                switches database; nothing changed.
        """
        work_dirs = ExitStack()
        try:
            self._debug_print(
                f"RESTORE DEBUG: Starting native database restore for backup: {backup_path}"
            )
            logger.info("Starting native database restore")

            # Validate backup path
            allowed_dirs = [self.backup_dir, self.upload_dir]
            if not SecurityValidator.validate_backup_path(backup_path, allowed_dirs):
                raise ValueError(f"Invalid backup path: {backup_path}")

            # Get validated connection parameters
            conn_params = SecurityValidator.validate_connection_params(
                settings.DATABASE_URL
            )

            # Dropping tables is irreversible, so prove the login and the archive first
            binary = None
            restricted_sql: Optional[Path] = None
            if not _is_custom_dump(backup_path):
                restore_list = None
                await self._check_psql_connection(conn_params)
                work_dir = work_dirs.enter_context(self._dump_work_dir())
                restricted_sql = work_dir / "restricted.sql"
                await _run_to_completion(
                    _write_restricted_sql,
                    backup_path,
                    restricted_sql,
                    secrets.token_hex(16),
                )
            else:
                binary = pg_restore_binary(self.db)
                await _run_to_completion(_verify_dump_archive, backup_path)
                if restore_list is None:
                    restore_list = await _run_to_completion(_restore_list, backup_path)
                await _run_to_completion(
                    _probe_restore_session,
                    binary,
                    self._connection_flags(conn_params),
                    backup_path,
                    self._psql_env(conn_params),
                    get_server_major(self.db),
                )

            # Step 1: Drop existing tables to allow restore to recreate them
            self._debug_print("RESTORE DEBUG: Step 1 - Dropping tables with CASCADE...")
            logger.info("Step 1: Dropping tables with CASCADE...")
            self._data_changed = True
            await self._drop_all_tables()

            if binary is not None:
                await self._restore_with_pg_restore(
                    backup_path, conn_params, restore_list, binary
                )
            else:
                await self._restore_with_native_psql(restricted_sql, conn_params)

            self._debug_print("RESTORE DEBUG: Database restore completed successfully!")
            logger.info("Database restore completed successfully")

            return {
                "success": True,
                "message": "Database restored successfully using native PostgreSQL tools",
                "restored_size": backup_path.stat().st_size,
                "warnings": None,
            }

        except USER_FACING_RESTORE_ERRORS:
            raise
        except Exception as e:
            error_msg = f"Database restore failed: {str(e)}"
            self._debug_print(f"RESTORE DEBUG: {error_msg}")
            logger.error(error_msg)
            raise Exception(error_msg)
        finally:
            work_dirs.close()

    async def _drop_all_tables(self):
        """Drop all user tables to allow restore to recreate them with proper SQL escaping."""
        try:
            self._debug_print("RESTORE DEBUG: Starting DROP TABLE CASCADE operation...")
            logger.info("Dropping existing tables with CASCADE to allow restore...")

            # Get list of all user tables (excluding only backup_records to preserve backup history)
            tables_query = text("""
                SELECT tablename 
                FROM pg_tables 
                WHERE schemaname = 'public' 
                AND tablename != 'backup_records'
                AND tablename ~ '^[a-zA-Z][a-zA-Z0-9_]*$'  -- Validate table names
                ORDER BY tablename
            """)

            result = self.db.execute(tables_query).fetchall()
            table_names = [row[0] for row in result]

            if not table_names:
                self._debug_print("RESTORE DEBUG: No tables found to drop")
                logger.info("No tables found to drop")
                return

            # Additional security validation: ensure all table names are safe
            safe_table_names = []
            for table_name in table_names:
                # Only allow alphanumeric and underscore characters
                if (
                    table_name.replace("_", "").replace("-", "").isalnum()
                    and len(table_name) <= 63
                ):
                    safe_table_names.append(table_name)
                else:
                    logger.warning(
                        f"Skipping potentially unsafe table name: {table_name}"
                    )

            if not safe_table_names:
                self._debug_print("RESTORE DEBUG: No safe table names to drop")
                logger.info("No safe table names to drop")
                return

            self._debug_print(
                f"RESTORE DEBUG: Found {len(safe_table_names)} tables to drop: {safe_table_names}"
            )

            # Use parameterized query construction to prevent SQL injection
            # Build individual DROP statements for each table to ensure safety
            self._debug_print(
                f"RESTORE DEBUG: Executing DROP TABLE CASCADE on {len(safe_table_names)} tables..."
            )
            logger.info(f"Dropping {len(safe_table_names)} tables with CASCADE...")

            # Execute DROP for each table individually for maximum safety
            dropped_tables = []
            for table_name in safe_table_names:
                try:
                    # Use SQL identifier quoting for safety
                    drop_query = text(f'DROP TABLE IF EXISTS "{table_name}" CASCADE')
                    self.db.execute(drop_query)
                    dropped_tables.append(table_name)
                    self._debug_print(f"   RESTORE DEBUG: Dropped table: {table_name}")
                except Exception as e:
                    logger.warning(f"Failed to drop table {table_name}: {str(e)}")
                    # Continue with other tables

            if dropped_tables:
                self.db.commit()
                self._debug_print(
                    f"RESTORE DEBUG: Successfully dropped {len(dropped_tables)} tables with CASCADE"
                )
                logger.info(f"Successfully dropped {len(dropped_tables)} tables")
            else:
                raise Exception("No tables were successfully dropped")

        except Exception as e:
            try:
                self.db.rollback()
                logger.debug("Rolled back transaction after drop failure")
            except Exception as rollback_error:
                logger.warning(f"Could not rollback transaction: {str(rollback_error)}")

            error_msg = f"Failed to drop tables: {str(e)}"
            self._debug_print(f"RESTORE DEBUG: {error_msg}")
            logger.error(error_msg)
            raise Exception(error_msg)

    @staticmethod
    def _psql_connection_args(conn_params: Dict[str, str]) -> list:
        return [psql_binary(), *RestoreService._connection_flags(conn_params)]

    @staticmethod
    def _connection_flags(conn_params: Dict[str, str]) -> list:
        return [
            "--host",
            conn_params["hostname"],
            "--port",
            conn_params["port"],
            "--username",
            conn_params["username"],
            "--dbname",
            conn_params["database"],
            "--no-password",
        ]

    @staticmethod
    def _psql_env(conn_params: Dict[str, str]) -> Dict[str, str]:
        env = os.environ.copy()
        env["PGPASSWORD"] = conn_params["password"]
        return env

    async def _check_psql_connection(self, conn_params: Dict[str, str]) -> None:
        """Run a trivial query through psql, restricted as a restore runs, with its credentials.

        Raises:
            PostgresClientError: psql is too old to restrict backslash commands.
            Exception: psql could not connect or authenticate; nothing was changed.
        """
        cmd = self._psql_connection_args(conn_params) + [
            "--quiet",
            "--set",
            "ON_ERROR_STOP=on",
            "--command",
            f"\\restrict {secrets.token_hex(16)}",
            "--command",
            "SELECT 1",
        ]

        # Untranslated messages, so the missing-\restrict error below can be recognised
        env = {**self._psql_env(conn_params), "LC_ALL": "C", "LC_MESSAGES": "C"}
        try:
            subprocess.run(
                cmd,
                env=env,
                check=True,
                stderr=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                timeout=30,
            )
        except subprocess.CalledProcessError as e:
            # Clients before 17.6, 16.10, 15.14, 14.19 and 13.22 lack \restrict
            if "invalid command \\restrict" in (e.stderr or ""):
                logger.error(
                    "psql cannot restrict backslash commands; SQL restore refused",
                    extra={
                        LogFields.CATEGORY: "app",
                        LogFields.EVENT: "restore_psql_restrict_unsupported",
                    },
                )
                raise PostgresClientError(PSQL_TOO_OLD_MESSAGE) from e
            error_details = f"psql could not connect (exit code {e.returncode})"
            output = redact_client_output(e.stderr)
            if output:
                error_details += f". Error output: {output}"
            logger.error(error_details)
            raise Exception(
                f"Database restore aborted before any changes: {error_details}"
            )
        except FileNotFoundError as e:
            raise missing_client_error("psql") from e
        except subprocess.TimeoutExpired:
            logger.error("psql connection check timed out")
            raise Exception(
                "Database restore aborted before any changes: "
                "psql connection check timed out"
            )

    async def _restore_with_native_psql(
        self, backup_path: Path, conn_params: Dict[str, str]
    ) -> None:
        """Restore database using native psql command within container."""
        logger.info("Using native psql for database restore")

        cmd = self._psql_connection_args(conn_params) + [
            "--file",
            str(backup_path),
            "--single-transaction",  # All-or-nothing restore
            "--echo-errors",  # Show errors
            "--quiet",  # Reduce verbose output
            "--set",
            "ON_ERROR_STOP=on",  # Stop on first error
        ]

        env = self._psql_env(conn_params)

        self._debug_print("RESTORE DEBUG: Running native psql command")
        logger.debug("Executing native psql restore command")

        try:
            result = subprocess.run(
                cmd,
                env=env,
                check=True,
                stderr=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                timeout=3600,  # 1 hour timeout for large restores
            )

            messages = redact_client_output(result.stderr)
            if messages:
                logger.info(f"psql messages: {messages}")
            if result.stdout:
                logger.debug(f"psql output: {result.stdout}")

        except subprocess.CalledProcessError as e:
            error_details = f"psql failed with exit code {e.returncode}"
            output = redact_client_output(e.stderr)
            if output:
                error_details += f". Error output: {output}"
            if e.stdout:
                error_details += f". Standard output: {e.stdout}"
            logger.error(error_details)
            raise Exception(f"Database restore failed: {error_details}")
        except FileNotFoundError as e:
            raise missing_client_error("psql") from e

    async def _restore_with_pg_restore(
        self,
        backup_path: Path,
        conn_params: Dict[str, str],
        restore_list: str,
        binary: str,
    ) -> None:
        """Load the entries in restore_list, a --use-list file body, in one transaction."""
        with _use_list(restore_list) as selection:
            args = [
                *self._connection_flags(conn_params),
                "--single-transaction",
                "--exit-on-error",
                "--no-owner",
                "--no-privileges",
                *selection,
                str(backup_path),
            ]

            logger.debug("Executing pg_restore command")
            await _run_to_completion(
                _run_pg_restore, args, 3600, self._psql_env(conn_params), binary
            )

    async def _restore_files(self, backup_path: Path) -> Dict[str, Any]:
        """Replace the contents of the uploads directory with a files backup."""
        try:
            with zipfile.ZipFile(backup_path, "r") as zipf:
                members = self._upload_members(zipf, prefix_required=False)
                staging = self._new_staging_dir()
                try:
                    extracted_files, total_size = await _run_to_completion(
                        self._stage_uploads, zipf, members, staging
                    )
                except BaseException:
                    shutil.rmtree(staging, ignore_errors=True)
                    raise
            await _run_to_completion(self._swap_in_staged_uploads, staging)

            logger.info(f"Restored {extracted_files} files ({total_size} bytes)")

            return {
                "success": True,
                "message": "Files restored successfully",
                "restored_files": extracted_files,
                "restored_size": total_size,
            }

        except Exception as e:
            error_msg = f"Files restore failed: {str(e)}"
            logger.error(error_msg)
            raise Exception(error_msg)

    async def _restore_full_backup(
        self, backup_path: Path, restore_list: Optional[str] = None
    ) -> Dict[str, Any]:
        """Restore full backup (database + files) from ZIP archive."""
        try:
            staging = None
            files_restored = 0
            files_size = 0
            with zipfile.ZipFile(backup_path, "r") as zipf:
                members = self._upload_members(zipf, prefix_required=True)
                names = set(zipf.namelist())
                db_member = _database_member(names)
                if db_member is None:
                    raise Exception("Database backup not found in full backup archive")

                manifest_data = None
                if "backup_manifest.json" in names:
                    manifest_data = json.loads(zipf.read("backup_manifest.json"))
                    logger.info(f"Restoring full backup with manifest: {manifest_data}")

                if members or _manifest_lists_files(manifest_data):
                    staging = self._new_staging_dir()

                # Staged before the database restore, so an unreadable archive changes nothing.
                if staging is not None:
                    try:
                        files_restored, files_size = await _run_to_completion(
                            self._stage_uploads, zipf, members, staging
                        )
                    except BaseException:
                        shutil.rmtree(staging, ignore_errors=True)
                        raise
                # Once the database is replaced, its uploads must follow even if cancelled.
                db_result = await _finish_before_cancelling(
                    self._restore_database_then_uploads(
                        zipf, db_member, staging, restore_list
                    )
                )

            if staging is not None:
                logger.info(f"Restored {files_restored} files ({files_size} bytes)")

            return {
                "success": True,
                "message": "Full backup restored successfully",
                "database_restored": True,
                "files_restored": files_restored,
                "total_restored_size": db_result.get("restored_size", 0) + files_size,
                "manifest": manifest_data,
                "warnings": db_result.get("warnings"),  # Pass through database warnings
            }

        except USER_FACING_RESTORE_ERRORS:
            raise
        except Exception as e:
            error_msg = f"Full backup restore failed: {str(e)}"
            logger.error(error_msg)
            raise Exception(error_msg)

    async def _restore_database_then_uploads(
        self,
        zipf: zipfile.ZipFile,
        db_member: str,
        staging: Optional[Path],
        restore_list: Optional[str],
    ) -> Dict[str, Any]:
        """Restore the database member, then swap in staged uploads.

        Removes staging if the database restore fails; returns the database result.
        """
        try:
            db_result = await self._restore_database_member(
                zipf, db_member, restore_list
            )
        except BaseException:
            if staging is not None:
                shutil.rmtree(staging, ignore_errors=True)
            raise
        if staging is not None:
            logger.info("Restoring files from full backup...")
            await _run_to_completion(self._swap_in_staged_uploads, staging)
        return db_result

    @contextmanager
    def _dump_work_dir(self) -> Iterator[Path]:
        """A temporary folder for a copy of a dump, removed on exit.

        Hold the restore lock: _execute_restore_locked removes any it finds left over.
        """
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        # Under backup_dir, the only place _restore_database accepts; nested so orphan cleanup skips it
        with tempfile.TemporaryDirectory(
            dir=self.backup_dir, prefix=_DUMP_WORK_DIR_PREFIX
        ) as work_dir:
            yield Path(work_dir)

    def _remove_stale_dump_work_dirs(self) -> None:
        """Remove dump copies a killed restore left behind; call under the restore lock."""
        for work_dir in self.backup_dir.glob(f"{_DUMP_WORK_DIR_PREFIX}*"):
            shutil.rmtree(work_dir, ignore_errors=True)

    async def _restore_database_member(
        self, zipf: zipfile.ZipFile, member: str, restore_list: Optional[str]
    ) -> Dict[str, Any]:
        """Restore the database from the archive's dump member, removing the temporary copy."""
        with self._dump_work_dir() as work_dir:
            dump = await _run_to_completion(_extract_member, zipf, member, work_dir)
            logger.info("Restoring database from full backup...")
            return await self._restore_database(dump, restore_list)

    def _upload_members(
        self, zipf: zipfile.ZipFile, prefix_required: bool
    ) -> List[Tuple[zipfile.ZipInfo, str]]:
        """Archive files to restore, as (member, path relative to the uploads directory).

        Raises ValueError for an unsafe path, or a file where the trash directory or
        one of its parents must stay a directory. Paths backups exclude and restore
        work directories are left out.
        """
        excluded = backup_excluded_paths(self.upload_dir)
        members = []
        for member in zipf.infolist():
            if member.is_dir():
                continue
            name = member.filename
            if name.startswith(_UPLOADS_PREFIX):
                name = name[len(_UPLOADS_PREFIX) :]
            elif prefix_required:
                continue
            relative = Path(_safe_member_path(name))
            if relative.parts[0].startswith(RESTORE_WORK_DIR_PREFIX):
                continue
            if is_excluded_from_backup(relative, excluded):
                continue
            if any(path.is_relative_to(relative) for path in excluded):
                raise ValueError(
                    f"Backup archive file {member.filename} would replace a directory "
                    "that holds the trash"
                )
            members.append((member, relative.as_posix()))
        return members

    def _new_staging_dir(self) -> Path:
        """Create an empty staging directory inside the uploads directory."""
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        staging = self.upload_dir / f"{_STAGING_PREFIX}{stamp}"
        staging.mkdir()
        return staging

    def _stage_uploads(
        self,
        zipf: zipfile.ZipFile,
        members: List[Tuple[zipfile.ZipInfo, str]],
        staging: Path,
    ) -> Tuple[int, int]:
        """Extract members into staging and return (files, bytes).

        On failure staging is left partly written; the caller removes it.
        """
        staging_root = staging.resolve()
        extracted_files = 0
        total_size = 0
        for member, relative in members:
            target_path = staging / relative
            if not target_path.resolve().is_relative_to(staging_root):
                raise ValueError(f"Unsafe path in backup archive: {member.filename}")
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with zipf.open(member) as source, open(target_path, "wb") as target:
                shutil.copyfileobj(source, target)
            extracted_files += 1
            total_size += member.file_size
        return extracted_files, total_size

    def _swap_in_staged_uploads(self, staging: Path) -> None:
        """Replace the uploads directory's contents with staging's, keeping excluded paths.

        The uploads directory itself is never removed. If the swap fails, the previous
        contents are left in a holding directory named in the error, not deleted.
        """
        previous = self.upload_dir / (
            _PREVIOUS_PREFIX + staging.name[len(_STAGING_PREFIX) :]
        )
        previous.mkdir()
        # Earlier restores' work directories can hold the only copy of files; leave them.
        earlier_work_dirs = {
            p
            for p in self.upload_dir.iterdir()
            if p.name.startswith(RESTORE_WORK_DIR_PREFIX)
            and p not in (staging, previous)
        }
        if earlier_work_dirs:
            names = ", ".join(sorted(p.name for p in earlier_work_dirs))
            logger.warning(
                f"Leaving earlier restore work directories in place: {names}"
            )
        keep = frozenset(
            {staging, previous}
            | earlier_work_dirs
            | {self.upload_dir / p for p in backup_excluded_paths(self.upload_dir)}
        )

        self._data_changed = True
        try:
            _move_contents(self.upload_dir, previous, keep)
            _move_contents(staging, self.upload_dir, frozenset())
        except Exception as e:
            raise RuntimeError(
                f"Could not move restored files into place; the previous files are "
                f"in {previous}: {e}"
            ) from e

        for leftover in (previous, staging):
            try:
                shutil.rmtree(leftover)
            except OSError as e:
                logger.warning(f"Could not remove {leftover} after restore: {e}")

    async def _get_database_stats(self) -> Dict[str, Any]:
        """Get current database statistics."""
        try:
            # Get table counts
            tables_query = text("""
                SELECT schemaname, tablename, n_tup_ins as inserts, n_tup_upd as updates, n_tup_del as deletes
                FROM pg_stat_user_tables 
                ORDER BY schemaname, tablename
            """)

            result = self.db.execute(tables_query).fetchall()

            tables = []
            total_records = 0

            for row in result:
                table_info = {
                    "schema": row[0],
                    "table": row[1],
                    "inserts": row[2] or 0,
                    "updates": row[3] or 0,
                    "deletes": row[4] or 0,
                }
                tables.append(table_info)
                total_records += table_info["inserts"]

            return {
                "total_tables": len(tables),
                "total_records": total_records,
                "tables": tables[:10],  # Show first 10 tables
            }

        except Exception as e:
            logger.error(f"Failed to get database stats: {str(e)}")
            return {"error": "Could not read database statistics"}

    async def _analyze_sql_backup(self, backup_path: Path) -> Dict[str, Any]:
        """Analyze SQL backup file content without loading into memory."""
        try:
            # Basic file-based analysis without loading entire content
            file_size = backup_path.stat().st_size

            # Quick line count without loading full file
            line_count = 0
            with open(backup_path, "r", encoding="utf-8") as f:
                for _ in f:
                    line_count += 1

            return {
                "file_size": file_size,
                "estimated_lines": line_count,
                "analysis_method": "File-based (no memory loading)",
            }

        except Exception as e:
            logger.error(f"Failed to analyze SQL backup: {str(e)}")
            return {"error": "Could not analyze the SQL backup"}

    async def _analyze_dump_backup(self, backup_path: Path) -> Dict[str, Any]:
        """Object counts from a custom-format archive's table of contents."""
        try:
            entries = _toc_entries(await _run_to_completion(_restore_list, backup_path))
            return {
                "file_size": backup_path.stat().st_size,
                "total_objects": len(entries),
                "table_count": sum(1 for line in entries if " TABLE public " in line),
                "analysis_method": "pg_restore --list",
            }
        except USER_FACING_RESTORE_ERRORS:
            raise
        except Exception as e:
            logger.error(f"Failed to analyze dump backup: {str(e)}")
            return {"error": "Could not analyze the backup archive"}

    def generate_confirmation_token(self, backup_id: int) -> str:
        """Generate confirmation token for restore operation."""
        return f"restore_{backup_id}_{datetime.now().strftime('%Y%m%d')}"

    async def process_uploaded_backup(
        self, uploaded_file: Path, uploaded_by: str
    ) -> "BackupRecord":
        """
        Process an uploaded backup file and create a backup record.

        Args:
            uploaded_file: Path to the uploaded backup file
            uploaded_by: Username of the admin who uploaded the file

        Returns:
            BackupRecord: The created backup record
        """
        try:
            # Determine backup type from file extension and content
            backup_type = await self._determine_backup_type(uploaded_file)

            # Create permanent storage location
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            # Random part so same-named uploads in one second never share a file.
            filename = (
                f"{UPLOADED_FILE_PREFIX}{backup_type}_{timestamp}_"
                f"{secrets.token_hex(4)}_{uploaded_file.name}"
            )
            permanent_path = self.backup_dir / filename

            # Ensure backup directory exists
            self.backup_dir.mkdir(parents=True, exist_ok=True)

            # Exclusive create: an existing archive is never replaced.
            with open(uploaded_file, "rb") as source, open(
                permanent_path, "xb"
            ) as target:
                shutil.copyfileobj(source, target)

            # Get file size
            file_size = permanent_path.stat().st_size

            # Create backup record
            backup_record = BackupRecord(
                backup_type=backup_type,
                status="uploaded",
                file_path=str(permanent_path),
                size_bytes=file_size,
                description=f"Uploaded by {uploaded_by} - {uploaded_file.name}",
                compression_used=backup_type in ["files", "full"]
                or _is_custom_dump(uploaded_file),
                checksum=await self._calculate_checksum(permanent_path),
            )

            self.db.add(backup_record)
            self.db.commit()
            self.db.refresh(backup_record)

            logger.info(
                f"Processed uploaded backup: {filename} (type: {backup_type}, size: {file_size})"
            )

            return backup_record

        except Exception as e:
            logger.error(f"Failed to process uploaded backup: {str(e)}")
            raise Exception(f"Failed to process uploaded backup: {str(e)}")

    async def _determine_backup_type(self, file_path: Path) -> str:
        """
        Determine the backup type from file extension and content.

        Args:
            file_path: Path to the backup file

        Returns:
            str: Backup type ('database', 'files', or 'full')
        """
        try:
            filename = file_path.name.lower()

            if filename.endswith((".sql", DATABASE_DUMP_SUFFIX)):
                return "database"
            if filename.endswith(".zip"):
                # Check ZIP contents to determine if it's files or full backup
                with zipfile.ZipFile(file_path, "r") as zipf:
                    file_list = zipf.namelist()

                    # Files backups keep everything under uploads/, so a top-level dump is a database.
                    if _database_member(file_list) is not None:
                        return "full"
                    return "files"
            else:
                raise ValueError(f"Unsupported file type: {filename}")

        except Exception as e:
            logger.error(f"Failed to determine backup type: {str(e)}")
            raise Exception(f"Failed to determine backup type: {str(e)}")

    async def _calculate_checksum(self, file_path: Path) -> str:
        """Calculate SHA256 checksum of a file."""
        import hashlib

        sha256_hash = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                sha256_hash.update(chunk)
        return sha256_hash.hexdigest()
