#!/usr/bin/env python3
"""Check PatientAccessService against an independent access oracle.

Enumerates owner, privacy, share permission, active flag, expiry, and required
permission. Exit 0 when can_access_patient and accessible_patient_ids match the
oracle. Exit 1 on a mismatch. --broken privacy skips the private-patient deny
so the check can be seen failing.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("TESTING", "1")
os.environ.setdefault("SECRET_KEY", "verify-patient-access-secret-key-32+")
os.environ.setdefault("SKIP_MIGRATIONS", "true")
os.environ.setdefault("LOG_LEVEL", "WARNING")

DB_FILE = Path(tempfile.mkdtemp(prefix="medikeep-access-")) / "access.db"
os.environ["DATABASE_URL"] = f"sqlite:///{DB_FILE}"

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.database import Base  # noqa: E402
from app.core.utils.datetime_utils import get_utc_now  # noqa: E402
from app.crud.user import user as user_crud  # noqa: E402
from app.models.models import Patient, PatientShare, User  # noqa: E402
from app.schemas.user import UserCreate  # noqa: E402
from app.services import patient_access as patient_access_module  # noqa: E402
from app.services.patient_access import PatientAccessService  # noqa: E402


# Deliberately not app.services.patient_access.PERMISSION_LEVELS: a wrong
# production table must not also change what the oracle expects.
ORACLE_RANKS = {"view": 1, "edit": 2, "full": 3}
PERMISSIONS = ("view", "edit", "full")
SHARE_LEVELS = (None, "view", "edit", "full")
PRIVACY = ("owner", "private")
ACTIVE = (True, False)
EXPIRY = ("none", "past", "future")


def oracle(
    *,
    is_owner: bool,
    privacy_level: str,
    share_level: str | None,
    share_active: bool,
    expiry: str,
    required: str,
) -> bool:
    if is_owner:
        return True
    if privacy_level == "private":
        return False
    if share_level is None or not share_active:
        return False
    if expiry == "past":
        return False
    return ORACLE_RANKS[share_level] >= ORACLE_RANKS[required]


def make_user(db, username: str) -> User:
    return user_crud.create(
        db,
        obj_in=UserCreate(
            username=username,
            email=f"{username}@example.com",
            full_name=username.title(),
            role="user",
            password="Verify123",
        ),
    )


def make_patient(db, owner: User, privacy_level: str) -> Patient:
    patient = Patient(
        user_id=owner.id,
        owner_user_id=owner.id,
        first_name="Pat",
        last_name=privacy_level,
        birth_date=date(1990, 1, 1),
        gender="OTHER",
        privacy_level=privacy_level,
    )
    db.add(patient)
    db.flush()
    return patient


def expiry_value(kind: str) -> datetime | None:
    now = get_utc_now()
    if kind == "none":
        return None
    if kind == "past":
        return now - timedelta(days=1)
    return now + timedelta(days=1)


def apply_broken_privacy() -> None:
    original = PatientAccessService.can_access_patient

    def broken(self, user, patient, permission="view"):
        if patient.owner_user_id == user.id:
            return True
        return patient_access_module.PatientAccessService._check_individual_sharing(
            self, user, patient, permission
        )

    PatientAccessService.can_access_patient = broken  # type: ignore[method-assign]
    return original


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--broken",
        choices=("privacy",),
        help="Run a deliberately broken access check; the script must then fail.",
    )
    args = parser.parse_args()

    if args.broken == "privacy":
        apply_broken_privacy()

    engine = create_engine(
        os.environ["DATABASE_URL"], connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    owner = make_user(db, "owneruser")
    other = make_user(db, "otheruser")
    db.commit()

    failures: list[str] = []
    checked = 0

    cases = list(product(PRIVACY, SHARE_LEVELS, ACTIVE, EXPIRY, PERMISSIONS, (True, False)))
    for privacy, share_level, active, expiry, required, as_owner in cases:
        if share_level is None and (not active or expiry != "none"):
            continue
        requester = owner if as_owner else other
        patient = make_patient(db, owner, privacy)
        if share_level is not None:
            db.add(
                PatientShare(
                    patient_id=patient.id,
                    shared_by_user_id=owner.id,
                    shared_with_user_id=other.id,
                    permission_level=share_level,
                    is_active=active,
                    expires_at=expiry_value(expiry),
                )
            )
        db.commit()

        service = PatientAccessService(db)
        expected = oracle(
            is_owner=as_owner,
            privacy_level=privacy,
            share_level=share_level,
            share_active=active,
            expiry=expiry,
            required=required,
        )
        actual = service.can_access_patient(requester, patient, required)
        allowed_ids = {
            row[0]
            for row in db.execute(
                PatientAccessService.accessible_patient_ids(requester.id, required)
            )
        }
        in_ids = patient.id in allowed_ids
        checked += 1
        label = (
            f"owner={as_owner} privacy={privacy} share={share_level} "
            f"active={active} expiry={expiry} required={required}"
        )
        if actual != expected:
            failures.append(
                f"can_access_patient {label}: expected {expected}, got {actual}"
            )
        if in_ids != expected:
            failures.append(
                f"accessible_patient_ids {label}: expected {expected}, got {in_ids}"
            )
        if actual != in_ids:
            failures.append(
                f"can_access_patient and accessible_patient_ids disagree {label}: "
                f"{actual} vs {in_ids}"
            )

    db.close()
    print(f"checked {checked} cases")
    if failures:
        print(f"{len(failures)} failure(s):")
        for line in failures[:40]:
            print(f"  {line}")
        if len(failures) > 40:
            print(f"  ... {len(failures) - 40} more")
        return 1
    print("patient access matches the oracle")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
