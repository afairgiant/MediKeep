"""The UTC backfill, on a real PostgreSQL server set to another zone (#1394).

SQLite cannot show the bug: it stores an aware value without converting it. Set
MEDIKEEP_TEST_POSTGRES_URL to a server where the role may create databases; the
test creates its own database there and drops it afterwards.
"""

import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.core.database.database import pin_session_to_utc

SERVER_URL = os.getenv("MEDIKEEP_TEST_POSTGRES_URL")
ROOT = Path(__file__).resolve().parents[2]
BEFORE = "e3a7c5b21d84"

pytestmark = pytest.mark.skipif(
    not SERVER_URL, reason="MEDIKEEP_TEST_POSTGRES_URL is not set"
)


def _alembic(url, *arguments):
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic/alembic.ini", *arguments],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": url, "TZ": "America/Chicago"},
        check=True,
        capture_output=True,
    )


@pytest.fixture
def database_url():
    server = sa.create_engine(SERVER_URL, isolation_level="AUTOCOMMIT")
    name = f"medikeep_utc_test_{uuid.uuid4().hex[:8]}"
    with server.connect() as connection:
        connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
        connection.exec_driver_sql(
            f"ALTER DATABASE \"{name}\" SET timezone = 'America/New_York'"
        )
    try:
        url = sa.make_url(SERVER_URL).set(database=name)
        yield url.render_as_string(hide_password=False)
    finally:
        with server.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}"')
        server.dispose()


def _instant(value):
    """An aware value as the app used to send it: converted by the session's zone."""
    return sa.cast(sa.literal(value), sa.TIMESTAMP(timezone=True))


def _naive(value):
    """A naive UTC value, stored as it is."""
    return sa.literal(datetime.fromisoformat(value), sa.TIMESTAMP())


def _insert(connection, table, **values):
    reflected = sa.Table(table, sa.MetaData(), autoload_with=connection)
    for column in ("created_at", "updated_at"):
        if column in reflected.c:
            values.setdefault(column, sa.func.now())
    return connection.execute(
        reflected.insert().values(**values).returning(reflected.c.id)
    ).scalar()


def _old_rows(connection):
    """One row of each kind, written the way the app wrote it before the pin."""
    user = _insert(
        connection,
        "users",
        username="u",
        email="u@example.com",
        password_hash="x",
        full_name="U",
        role="user",
        auth_method="local",
        last_login_at=_instant("2026-07-01T12:00:00+00:00"),
        last_sso_login=_naive("2026-07-01T12:00:00"),
    )
    patient = _insert(
        connection,
        "patients",
        user_id=user,
        owner_user_id=user,
        first_name="A",
        last_name="B",
        birth_date="1990-01-01",
        is_self_record=True,
        privacy_level="owner",
        is_externally_accessible=False,
    )
    donation = _insert(
        connection,
        "blood_donations",
        patient_id=patient,
        donation_date="2026-11-10",
        donation_type="whole_blood",
    )
    # Winter and summer, which differ by an hour in the server's zone
    for heart_rate, recorded in (
        (1, "2026-01-05T22:18:00+00:00"),
        (2, "2026-07-05T22:18:00+00:00"),
    ):
        _insert(
            connection,
            "vitals",
            patient_id=patient,
            heart_rate=heart_rate,
            recorded_date=_instant(recorded),
        )
    _insert(
        connection,
        "vitals",
        patient_id=patient,
        heart_rate=3,
        blood_donation_id=donation,
        recorded_date=_naive("2026-11-10T12:00:00"),
        created_at=_naive("2026-11-10T13:00:00"),
        updated_at=_naive("2026-11-10T13:00:00"),
    )
    _insert(
        connection,
        "vitals",
        patient_id=patient,
        heart_rate=4,
        import_source="dexcom_clarity",
        recorded_date=_naive("2026-12-01T08:00:00"),
    )
    lab = _insert(
        connection, "lab_results", patient_id=patient, test_name="CBC", status="ordered"
    )
    _insert(
        connection,
        "lab_result_files",
        lab_result_id=lab,
        file_name="old.pdf",
        file_path="uploads/old.pdf",
        file_type="application/pdf",
        uploaded_at=_naive("2026-03-03T09:00:00"),
    )
    for name, uploaded in (
        ("old.pdf", _naive("2026-03-03T09:00:00")),
        ("new.pdf", _instant("2026-03-03T09:00:00+00:00")),
    ):
        _insert(
            connection,
            "entity_files",
            entity_type="lab-result",
            entity_id=lab,
            file_name=name,
            file_path=f"uploads/{name}",
            file_type="application/pdf",
            uploaded_at=uploaded,
            storage_backend="local",
            sync_status="synced",
        )


def _stored(url):
    engine = sa.create_engine(url)
    try:
        with engine.connect() as connection:
            query = connection.exec_driver_sql
            return {
                "vitals": dict(
                    query("SELECT heart_rate, recorded_date FROM vitals").all()
                ),
                "files": dict(
                    query("SELECT file_name, uploaded_at FROM entity_files").all()
                ),
                "user": query("SELECT last_login_at, last_sso_login FROM users")
                .one()
                ._asdict(),
                "donation_created": query(
                    "SELECT created_at FROM vitals WHERE heart_rate = 3"
                ).scalar(),
            }
    finally:
        engine.dispose()


def test_backfill_converts_server_zone_rows_and_reverses(database_url):
    _alembic(database_url, "upgrade", BEFORE)
    engine = sa.create_engine(database_url)
    try:
        with engine.begin() as connection:
            _old_rows(connection)
    finally:
        # An open connection would stop the fixture dropping the database
        engine.dispose()
    old = _stored(database_url)
    assert old["vitals"][1] == datetime(2026, 1, 5, 17, 18)

    _alembic(database_url, "upgrade", "head")

    new = _stored(database_url)
    assert new["vitals"] == {
        1: datetime(2026, 1, 5, 22, 18),
        2: datetime(2026, 7, 5, 22, 18),
        # Noon on the donation's day in the facility zone (Chicago)
        3: datetime(2026, 11, 10, 18, 0),
        # Device time, read in the facility zone (Chicago)
        4: datetime(2026, 12, 1, 14, 0),
    }
    assert new["files"] == {
        "old.pdf": datetime(2026, 3, 3, 9, 0),
        "new.pdf": datetime(2026, 3, 3, 9, 0),
    }
    assert new["user"] == {
        "last_login_at": datetime(2026, 7, 1, 12, 0),
        "last_sso_login": datetime(2026, 7, 1, 12, 0),
    }
    assert new["donation_created"] == datetime(2026, 11, 10, 13, 0)

    _alembic(database_url, "downgrade", BEFORE)

    assert _stored(database_url) == old


def test_pinned_engine_stores_and_reads_utc(database_url):
    engine = sa.create_engine(database_url)
    pin_session_to_utc(engine)
    aware = datetime(2026, 12, 5, 22, 18, tzinfo=timezone.utc)
    try:
        # Twice: the setting must outlive the pool's rollback
        for _attempt in range(2):
            with engine.connect() as connection:
                assert connection.exec_driver_sql("SHOW timezone").scalar() == "UTC"
                stored = connection.execute(
                    sa.text("SELECT CAST(CAST(:v AS timestamptz) AS timestamp)"),
                    {"v": aware},
                ).scalar()
                assert stored == datetime(2026, 12, 5, 22, 18)
    finally:
        engine.dispose()
