"""
Test the health record import API endpoints with a hand-written FHIR bundle, a
MyChart-style C-CDA and a synthetic export in Epic's real layout.
"""

import io
import json
import re
import time
import zipfile
from datetime import date
from datetime import time as clock_time
from itertools import permutations
from pathlib import Path
from typing import Optional
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging.constants import LogFields
from app.core.utils import datetime_utils
from app.core.utils.visit_reminders import (
    check_offsets_fit_visit_time,
    reminder_fire_times,
)
from app.crud.patient import patient as patient_crud
from app.models.activity_log import ActivityLog
from app.models.models import (
    Allergy,
    Condition,
    Encounter,
    ImportProvenance,
    Medication,
    PatientShare,
    Practice,
    Practitioner,
)
from app.schemas.patient import PatientCreate
from app.services.importers import ccda_available, ccda_importer, upload
from app.services.importers.ccda_importer import (
    PATIENT_ID_BIRTH_DATES_MESSAGE,
    SHARED_RECORD_IDS_MESSAGE,
)
from app.services.importers.mappers import _fhir as f
from app.services.importers.mappers import resource_mapper_registry
from app.services.importers.patient_match import (
    NO_MATCHING_PATIENT_MESSAGE,
    NOTHING_TO_COMPARE_MESSAGE,
)
from app.services.importers.service import HealthRecordImportService
from tests.utils.user import create_random_user, create_user_token_headers

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "health_record_import"
FIXTURE = FIXTURES / "fhir_bundle_minimal.json"
MAPPER_FIXTURE = FIXTURES / "fhir_bundle_mapper.json"
ENCOUNTER_FIXTURE = FIXTURES / "fhir_bundle_encounters.json"
MYCHART_CCD = FIXTURES / "mychart_like_ccd.xml"
EPIC_CCD = FIXTURES / "mychart_epic_synthetic.xml"
FORMATS_URL = "/api/v1/health-records/import/formats"
CHICAGO = ZoneInfo("America/Chicago")


@pytest.fixture(autouse=True)
def facility_zone(monkeypatch):
    """Pin the facility zone; get_facility_timezone returns this cached value."""
    monkeypatch.setattr(datetime_utils, "FACILITY_TIMEZONE", CHICAGO)


def _preview_url(patient_id: int) -> str:
    return f"/api/v1/health-records/patient/{patient_id}/import/preview"


def _execute_url(patient_id: int) -> str:
    return f"/api/v1/health-records/patient/{patient_id}/import/execute"


def _upload(data: Optional[bytes] = None, name: str = "bundle.json"):
    """Build the files= argument for a multipart upload."""
    return {
        "file": (name, io.BytesIO(data or FIXTURE.read_bytes()), "application/json")
    }


def _xdm_zip(xml: bytes, members: int = 1) -> bytes:
    """Wrap a C-CDA in the folder layout MyChart's download produces."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for i in range(members):
            zf.writestr(
                f"MachineReadable_XDMFormat/IHE_XDM/SUBSET{i:02d}/DOC0001.XML", xml
            )
        zf.writestr("MachineReadable_XDMFormat/IHE_XDM/SUBSET00/METADATA.XML", "<x/>")
        zf.writestr("MachineReadable_XDMFormat/INDEX.HTM", "<html></html>")
    return buf.getvalue()


def _other_person(
    xml: bytes, given: bytes, birth: Optional[bytes], mark: bytes
) -> bytes:
    """The C-CDA fixture as a different person: own name, ids and entry ids.

    The birth date is replaced too unless birth is None.
    """
    other = (
        xml.replace(b"<given>Jane</given>", b"<given>" + given + b"</given>")
        .replace(b'extension="E1234567"', b'extension="E' + mark + b'"')
        .replace(b'extension="MRN00042"', b'extension="MRN' + mark + b'"')
        .replace(b'extension="CCD-2024-000042"', b'extension="CCD-' + mark + b'"')
    )
    if birth is not None:
        other = other.replace(
            b'<birthTime value="19840722"/>', b'<birthTime value="' + birth + b'"/>'
        )
    other, changed = re.subn(
        rb'extension="([A-Z]+-\d+(?:-[A-Z0-9]+)?)"',
        rb'extension="' + mark + rb'-\1"',
        other,
    )
    assert changed > 10
    return other


# Part of every name that _with_own_content gives a record
OWN_CONTENT = "Robin-only"


def _with_own_content(xml: bytes) -> bytes:
    """The C-CDA fixture with a problem, the drug allergy, a medication and both visit types under other names.

    A copy of the fixture under other ids maps to rows with the fixture's own
    content, which an import of both stores once. These names make the rows
    of the copy differ, so a stored row shows which document it came from.
    """
    names = (
        (b"Acute bronchitis", b"Robin-only problem"),
        (b"Penicillin G", b"Robin-only allergen"),
        (b"atorvastatin", b"Robin-only drug"),
        # Both visit types, so neither can hide as a duplicate of the fixture's own visit
        (b"Office or other outpatient visit", b"Robin-only visit"),
        (b"Hospital admission", b"Robin-only admission"),
    )
    for old, new in names:
        assert old in xml
        xml = xml.replace(old, new)
    return xml


def _zip_of(*documents: bytes) -> bytes:
    """A zip with each document in its own XDM subset folder."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, document in enumerate(documents, 1):
            zf.writestr(f"IHE_XDM/SUBSET{i:02d}/DOC0001.XML", document)
    return buf.getvalue()


def _bundle_with_diagnosis(diagnosis: str) -> bytes:
    """The fixture with the first condition's text changed."""
    bundle = json.loads(FIXTURE.read_text())
    bundle["entry"][1]["resource"]["code"]["text"] = diagnosis
    return json.dumps(bundle).encode()


def _unsupported_only() -> bytes:
    """The fixture reduced to its Patient and Observation entries."""
    bundle = json.loads(FIXTURE.read_text())
    bundle["entry"] = [
        e
        for e in bundle["entry"]
        if e["resource"]["resourceType"] in ("Patient", "Observation")
    ]
    return json.dumps(bundle).encode()


def _person_entry(key: str, given: str, birth: Optional[str]) -> dict:
    """A Patient entry named <given> Sampleton, with a birth date when one is given."""
    resource = {
        "resourceType": "Patient",
        "id": key,
        "name": [{"given": [given], "family": "Sampleton"}],
    }
    if birth:
        resource["birthDate"] = birth
    return {"resource": resource}


def _condition_entry(key: str, owner: Optional[str]) -> dict:
    """A Condition entry "Diagnosis <key>", with a subject when an owner is given."""
    resource = {
        "resourceType": "Condition",
        "id": key,
        "code": {"text": f"Diagnosis {key}"},
    }
    if owner:
        resource["subject"] = {"reference": f"Patient/{owner}"}
    return {"resource": resource}


def _people_bundle(*entries: dict) -> bytes:
    return json.dumps(
        {"resourceType": "Bundle", "type": "collection", "entry": list(entries)}
    ).encode()


def _conditions(db: Session, patient_id: int):
    return db.query(Condition).filter(Condition.patient_id == patient_id).all()


def _allergies(db: Session, patient_id: int):
    return db.query(Allergy).filter(Allergy.patient_id == patient_id).all()


def _medications(db: Session, patient_id: int):
    return db.query(Medication).filter(Medication.patient_id == patient_id).all()


def _encounters(db: Session, patient_id: int):
    return db.query(Encounter).filter(Encounter.patient_id == patient_id).all()


def _stored_names(db: Session, patient_id: int):
    """(record type, name) of each condition, allergy, medication and visit row, sorted.

    The name of a visit is its visit type, which _with_own_content changes; its
    reason is not changed, and an empty type is read as "" so that sorting and
    the OWN_CONTENT test do not meet None.
    """
    return sorted(
        [
            *(("condition", c.diagnosis) for c in _conditions(db, patient_id)),
            *(("allergy", a.allergen) for a in _allergies(db, patient_id)),
            *(("medication", m.medication_name) for m in _medications(db, patient_id)),
            *(("encounter", e.visit_type or "") for e in _encounters(db, patient_id)),
        ]
    )


def _assert_only_stored(db: Session, patient_id: int, alone: dict):
    """Check that the stored rows are those of the preview `alone` and none has a name from _with_own_content."""
    names = _stored_names(db, patient_id)
    assert not [name for _, name in names if OWN_CONTENT in name]
    for record_type in ("condition", "allergy", "medication", "encounter"):
        stored = [name for kind, name in names if kind == record_type]
        assert len(stored) == alone["counts"][record_type]["new"] > 0


def _provenance(db: Session, patient_id: int):
    return (
        db.query(ImportProvenance)
        .filter(ImportProvenance.patient_id == patient_id)
        .all()
    )


def _provenance_hash(db: Session, row) -> str:
    """The content_hash stored for an imported visit."""
    return (
        db.query(ImportProvenance.content_hash)
        .filter(
            ImportProvenance.record_type == "encounter",
            ImportProvenance.record_id == row.id,
        )
        .scalar()
    )


def _count_selects(session: Session, call):
    """Run call() and return how many SELECT statements it issued."""
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        call()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return len(statements)


def _bundle_with_conditions(count: int) -> bytes:
    """The fixture's first condition repeated count times with distinct ids and text."""
    bundle = json.loads(FIXTURE.read_text())
    template = bundle["entry"][1]
    entries = [bundle["entry"][0]]
    for i in range(count):
        entry = json.loads(json.dumps(template))
        entry["resource"]["id"] = f"cond-{i}"
        entry["resource"]["code"]["text"] = f"Condition {i}"
        entries.append(entry)
    bundle["entry"] = entries
    return json.dumps(bundle).encode()


def _import_logs(db: Session, patient_id: int):
    return (
        db.query(ActivityLog)
        .filter(
            ActivityLog.patient_id == patient_id,
            ActivityLog.entity_type == "health_record_import",
        )
        .all()
    )


def _shared_user_headers(db: Session, user_with_patient, permission_level: str):
    """Create a second user, share the patient with them, return their headers."""
    owner = user_with_patient["user"]
    patient_id = user_with_patient["patient"].id
    other = create_random_user(db)["user"]
    patient_crud.create_for_user(
        db,
        user_id=other.id,
        patient_data=PatientCreate(
            first_name="Other", last_name="User", birth_date=date(1985, 5, 5)
        ),
    )
    db.add(
        PatientShare(
            patient_id=patient_id,
            shared_by_user_id=owner.id,
            shared_with_user_id=other.id,
            permission_level=permission_level,
            is_active=True,
        )
    )
    db.commit()
    return create_user_token_headers(other.username)


class TestFormats:
    """Test the formats endpoint."""

    def test_lists_formats_and_limit(self, client: TestClient, authenticated_headers):
        """Test that the formats endpoint lists the available formats and the size limit."""
        response = client.get(FORMATS_URL, headers=authenticated_headers)
        assert response.status_code == 200
        body = response.json()
        expected = {"fhir_bundle", "ccda"} if ccda_available() else {"fhir_bundle"}
        assert {f["key"] for f in body["formats"]} == expected
        assert body["max_file_size_bytes"] == upload.MAX_IMPORT_FILE_SIZE

    def test_requires_auth(self, client: TestClient):
        """Test that the formats endpoint requires authentication."""
        assert client.get(FORMATS_URL).status_code == 401


class TestPreview:
    """Test the preview endpoint."""

    def test_counts_supported_and_unsupported(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that mapped resources are counted and the rest reported as unsupported."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["source"] == "fhir"
        assert body["format_key"] == "fhir_bundle"
        assert body["total_resources"] == 4
        assert body["counts"] == {
            "condition": {"new": 2, "duplicate": 0, "changed": 0, "edited": 0},
            "allergy": {"new": 1, "duplicate": 0, "changed": 0, "edited": 0},
        }
        assert body["unsupported"] == {"Observation": 1}

    def test_patient_summary_and_mismatch_warnings(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that the file's patient is summarized and differences are warned about."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        body = response.json()
        assert body["patient"] == {
            "full_name": "Jane Quinn Sampleton",
            "birth_date": "1980-04-12",
            "gender": "female",
        }
        # The fixture patient is Test User, born 1990-01-01
        assert len(body["warnings"]) == 2
        assert "Jane Quinn Sampleton" in body["warnings"][0]
        assert "1980-04-12" in body["warnings"][1]

    def test_writes_nothing(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a preview creates no rows and no provenance."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _preview_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        assert _conditions(db_session, patient_id) == []
        assert _allergies(db_session, patient_id) == []
        assert _provenance(db_session, patient_id) == []

    def test_rejects_wrong_extension(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that a file with an unsupported extension is rejected."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            files=_upload(b"<x/>", "export.csv"),
            headers=authenticated_headers,
        )
        assert response.status_code == 422
        assert "Unsupported file type" in response.text

    def test_rejects_oversized_file(
        self, client: TestClient, user_with_patient, authenticated_headers, monkeypatch
    ):
        """Test that a file over the size limit is rejected."""
        monkeypatch.setattr(upload, "MAX_IMPORT_FILE_SIZE", 100)
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            files=_upload(b"{" + b" " * 200 + b"}"),
            headers=authenticated_headers,
        )
        assert response.status_code == 422
        assert "exceeds" in response.text

    def test_rejects_non_bundle(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that JSON that is not a Bundle fails detection and explicit parsing."""
        patient_id = user_with_patient["patient"].id
        data = json.dumps({"resourceType": "Patient"}).encode()
        response = client.post(
            _preview_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        assert response.status_code == 400
        assert "Could not recognize" in response.text

        response = client.post(
            _preview_url(patient_id),
            data={"format_key": "fhir_bundle"},
            files=_upload(data),
            headers=authenticated_headers,
        )
        assert response.status_code == 400
        assert "not a FHIR Bundle" in response.text

    def test_rejects_deeply_nested_json(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that JSON nested past the parser's limit is a 400, not a crash."""
        patient_id = user_with_patient["patient"].id
        data = b"[" * 100000 + b"]" * 100000
        response = client.post(
            _preview_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        assert response.status_code == 400
        response = client.post(
            _preview_url(patient_id),
            data={"format_key": "fhir_bundle"},
            files=_upload(data),
            headers=authenticated_headers,
        )
        assert response.status_code == 400

    def test_rejects_malformed_entry(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that an entry or resource that is not an object is a 400, not a crash."""
        patient_id = user_with_patient["patient"].id
        for entries, message in [
            (["not an entry"], "entry 0 is not an object"),
            ([{"resource": "Condition"}], "entry 0 resource is not an object"),
        ]:
            data = json.dumps({"resourceType": "Bundle", "entry": entries}).encode()
            response = client.post(
                _preview_url(patient_id),
                data={"format_key": "fhir_bundle"},
                files=_upload(data),
                headers=authenticated_headers,
            )
            assert response.status_code == 400, response.text
            assert message in response.text

    def test_patient_name_in_wrong_shape_is_ignored(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that a Patient whose name is a string gives no summary name."""
        patient_id = user_with_patient["patient"].id
        bundle = json.loads(FIXTURE.read_text())
        bundle["entry"][0]["resource"]["name"] = "Alex"
        response = client.post(
            _preview_url(patient_id),
            files=_upload(json.dumps(bundle).encode()),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["patient"]["full_name"] is None

    def test_unknown_format_key(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that an unknown format key is rejected."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            data={"format_key": "nope"},
            files=_upload(),
            headers=authenticated_headers,
        )
        assert response.status_code == 400
        assert "Unsupported format" in response.text


class TestExecute:
    """Test the execute endpoint."""

    def test_unsupported_only_writes_nothing_but_logs(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a file with only unsupported resources creates no rows but is logged."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _execute_url(patient_id),
            files=_upload(_unsupported_only()),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["counts"] == {}
        assert body["unsupported"] == {"Observation": 1}
        assert len(body["import_batch_id"]) == 32
        assert _conditions(db_session, patient_id) == []
        logs = _import_logs(db_session, patient_id)
        assert len(logs) == 1
        assert logs[0].action == "imported"
        assert logs[0].event_metadata["import_batch_id"] == body["import_batch_id"]

    def test_activity_log_sanitizes_user_agent(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that the logged user agent goes through the log-input sanitizer."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _execute_url(patient_id),
            files=_upload(),
            headers={**authenticated_headers, "User-Agent": 'evil"agent'},
        )
        assert response.status_code == 200, response.text
        assert _import_logs(db_session, patient_id)[0].user_agent == "evil'agent"

    def test_creates_rows_and_provenance(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that mapped resources become rows with one provenance row each."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["counts"]["condition"] == {
            "created": 2,
            "updated": 0,
            "skipped_duplicate": 0,
            "skipped_edited": 0,
        }

        assert body["counts"]["allergy"]["created"] == 1

        rows = _conditions(db_session, patient_id)
        assert {r.diagnosis for r in rows} == {"Essential hypertension", "Asthma"}
        allergy = _allergies(db_session, patient_id)[0]
        assert (allergy.allergen, allergy.reaction) == ("Penicillin", "Hives")
        provenance = _provenance(db_session, patient_id)
        assert {(p.record_type, p.record_id) for p in provenance} == {
            *(("condition", r.id) for r in rows),
            ("allergy", allergy.id),
        }
        assert {p.external_id for p in provenance} == {"cond-1", "cond-2", "allergy-1"}
        assert {p.source for p in provenance} == {"fhir"}
        assert {p.import_batch_id for p in provenance} == {body["import_batch_id"]}

    def test_second_import_is_all_duplicates(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that importing the same file twice creates nothing the second time."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )

        preview = client.post(
            _preview_url(patient_id), files=_upload(), headers=authenticated_headers
        ).json()
        assert preview["counts"]["condition"] == {
            "new": 0,
            "duplicate": 2,
            "changed": 0,
            "edited": 0,
        }

        response = client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        assert response.json()["counts"]["condition"]["skipped_duplicate"] == 2
        assert response.json()["counts"]["condition"]["created"] == 0
        assert response.json()["counts"]["allergy"]["skipped_duplicate"] == 1
        assert len(_conditions(db_session, patient_id)) == 2
        assert len(_allergies(db_session, patient_id)) == 1

    def test_locally_edited_row_is_skipped_by_default(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a row edited in MediKeep shows as changed and is not overwritten."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )

        edited = next(
            r for r in _conditions(db_session, patient_id) if r.diagnosis == "Asthma"
        )
        edited.diagnosis = "Childhood asthma"
        db_session.commit()

        preview = client.post(
            _preview_url(patient_id), files=_upload(), headers=authenticated_headers
        ).json()
        assert preview["counts"]["condition"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 1,
            "edited": 1,
        }

        response = client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        assert response.json()["counts"]["condition"]["skipped_edited"] == 1
        db_session.refresh(edited)
        assert edited.diagnosis == "Childhood asthma"

    def test_locally_edited_row_is_overwritten_when_asked(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that skip_edited=false updates the edited row and keeps its notes."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )

        edited = next(
            r for r in _conditions(db_session, patient_id) if r.diagnosis == "Asthma"
        )
        edited.diagnosis = "Childhood asthma"
        edited.notes = "my note"
        db_session.commit()

        response = client.post(
            _execute_url(patient_id),
            data={"skip_edited": "false"},
            files=_upload(),
            headers=authenticated_headers,
        )
        assert response.json()["counts"]["condition"]["updated"] == 1
        db_session.refresh(edited)
        assert edited.diagnosis == "Asthma"
        assert edited.notes == "my note"

    def test_source_change_updates_row(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a changed value in the source file updates the untouched row."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )

        response = client.post(
            _execute_url(patient_id),
            files=_upload(_bundle_with_diagnosis("Hypertension, essential")),
            headers=authenticated_headers,
        )
        assert response.json()["counts"]["condition"] == {
            "created": 0,
            "updated": 1,
            "skipped_duplicate": 1,
            "skipped_edited": 0,
        }
        assert {r.diagnosis for r in _conditions(db_session, patient_id)} == {
            "Hypertension, essential",
            "Asthma",
        }

    def test_preview_after_user_deleted_rows_writes_nothing(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that preview leaves stale provenance alone and execute replaces it."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        for row in _conditions(db_session, patient_id):
            db_session.delete(row)
        db_session.commit()

        preview = client.post(
            _preview_url(patient_id), files=_upload(), headers=authenticated_headers
        ).json()
        assert preview["counts"]["condition"]["new"] == 2
        assert not db_session.deleted
        assert not db_session.dirty
        assert len(_provenance(db_session, patient_id)) == 3

        response = client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        assert response.json()["counts"]["condition"]["created"] == 2
        rows = _conditions(db_session, patient_id)
        provenance = _provenance(db_session, patient_id)
        assert len(rows) == 2
        assert len(provenance) == 3
        assert {r.id for r in rows} <= {p.record_id for p in provenance}

    def test_repeated_resource_in_one_file_is_a_duplicate(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that two identical id-less resources in one upload create one row."""
        patient_id = user_with_patient["patient"].id
        bundle = json.loads(FIXTURE.read_text())
        condition = next(
            e for e in bundle["entry"] if e["resource"]["resourceType"] == "Condition"
        )
        condition["resource"].pop("id")
        bundle["entry"] = [condition, json.loads(json.dumps(condition))]
        data = json.dumps(bundle).encode()

        preview = client.post(
            _preview_url(patient_id), files=_upload(data), headers=authenticated_headers
        ).json()
        assert preview["counts"]["condition"] == {
            "new": 1,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }
        response = client.post(
            _execute_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        assert response.json()["counts"]["condition"]["created"] == 1
        assert response.json()["counts"]["condition"]["skipped_duplicate"] == 1
        assert len(_conditions(db_session, patient_id)) == 1
        assert len(_provenance(db_session, patient_id)) == 1

    def test_hash_match_refreshes_external_id(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a record matched by content under a new source id keeps the new id."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        bundle = json.loads(FIXTURE.read_text())
        for entry in bundle["entry"]:
            if entry["resource"]["resourceType"] == "Condition":
                entry["resource"]["id"] = "new-" + entry["resource"]["id"]
        data = json.dumps(bundle).encode()

        response = client.post(
            _execute_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        assert response.json()["counts"]["condition"]["skipped_duplicate"] == 2
        db_session.expire_all()
        assert {p.external_id for p in _provenance(db_session, patient_id)} == {
            "new-cond-1",
            "new-cond-2",
            "allergy-1",
        }

    def test_same_external_id_across_record_types(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a Condition and an AllergyIntolerance sharing an id stay separate."""
        patient_id = user_with_patient["patient"].id
        bundle = json.loads(FIXTURE.read_text())
        bundle["entry"][1]["resource"]["id"] = "shared-1"
        allergy_entry = next(
            e
            for e in bundle["entry"]
            if e["resource"]["resourceType"] == "AllergyIntolerance"
        )
        allergy_entry["resource"]["id"] = "shared-1"
        allergy_entry["resource"]["code"]["text"] = "Peanut"
        allergy_entry["resource"]["code"].pop("coding")
        data = json.dumps(bundle).encode()

        response = client.post(
            _execute_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        assert response.status_code == 200, response.text
        counts = response.json()["counts"]
        assert counts["condition"]["created"] == 2
        assert counts["allergy"]["created"] == 1

        shared = [
            p
            for p in _provenance(db_session, patient_id)
            if p.external_id == "shared-1"
        ]
        assert {p.record_type for p in shared} == {"condition", "allergy"}
        allergy = (
            db_session.query(Allergy).filter(Allergy.patient_id == patient_id).one()
        )
        assert allergy.allergen == "Peanut"

        response = client.post(
            _execute_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        counts = response.json()["counts"]
        assert counts["condition"]["skipped_duplicate"] == 2
        assert counts["allergy"]["skipped_duplicate"] == 1
        assert len(_conditions(db_session, patient_id)) == 2

    def test_sections_filter(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a sections list excludes record types not in it."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _execute_url(patient_id),
            data={"sections": "allergy"},
            files=_upload(),
            headers=authenticated_headers,
        )
        assert response.status_code == 200
        assert list(response.json()["counts"]) == ["allergy"]
        assert _conditions(db_session, patient_id) == []
        assert len(_allergies(db_session, patient_id)) == 1

        response = client.post(
            _execute_url(patient_id),
            data={"sections": "condition"},
            files=_upload(),
            headers=authenticated_headers,
        )
        assert response.json()["counts"]["condition"]["created"] == 2
        assert len(_conditions(db_session, patient_id)) == 2

    def test_view_only_share_is_forbidden(
        self, client: TestClient, db_session: Session, user_with_patient
    ):
        """Test that a user with a view-only share cannot import."""
        patient_id = user_with_patient["patient"].id
        headers = _shared_user_headers(db_session, user_with_patient, "view")
        assert (
            client.post(_preview_url(patient_id), files=_upload(), headers=headers)
        ).status_code == 403
        assert (
            client.post(_execute_url(patient_id), files=_upload(), headers=headers)
        ).status_code == 403
        assert _import_logs(db_session, patient_id) == []

    def test_edit_share_is_allowed(
        self, client: TestClient, db_session: Session, user_with_patient
    ):
        """Test that a user with an edit share can preview and import."""
        patient_id = user_with_patient["patient"].id
        headers = _shared_user_headers(db_session, user_with_patient, "edit")
        assert (
            client.post(_preview_url(patient_id), files=_upload(), headers=headers)
        ).status_code == 200
        assert (
            client.post(_execute_url(patient_id), files=_upload(), headers=headers)
        ).status_code == 200
        assert len(_import_logs(db_session, patient_id)) == 1

    def test_malformed_patient_fields_do_not_crash(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that non-string Patient fields give no summary, a warning, and still import."""
        patient_id = user_with_patient["patient"].id
        bundle = json.loads(FIXTURE.read_text())
        bundle["entry"][0]["resource"].update(
            {"name": [{"given": [1], "family": ["x"]}], "birthDate": 123, "gender": {}}
        )
        data = json.dumps(bundle).encode()

        preview = client.post(
            _preview_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["patient"] is None
        assert preview.json()["warnings"] == [NOTHING_TO_COMPARE_MESSAGE]

        response = client.post(
            _execute_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        assert response.status_code == 200, response.text
        assert response.json()["counts"]["condition"]["created"] == 2
        assert len(_conditions(db_session, patient_id)) == 2
        assert len(_import_logs(db_session, patient_id)) == 1

    def test_invalid_resource_type_is_skipped_with_warning(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a resource without a string resourceType is skipped, not fatal."""
        patient_id = user_with_patient["patient"].id
        bundle = json.loads(FIXTURE.read_text())
        bundle["entry"].append({"resource": {"resourceType": 7}})
        bundle["entry"].append({"resource": {"id": "no-type"}})
        data = json.dumps(bundle).encode()

        response = client.post(
            _execute_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["counts"]["condition"]["created"] == 2
        assert body["unsupported"]["invalid"] == 2
        assert [w for w in body["warnings"] if w.startswith("Skipped")] == [
            "Skipped entry 5: resourceType missing or not a string",
            "Skipped entry 6: resourceType missing or not a string",
        ]

    def test_skipped_entry_is_numbered_by_its_place_in_the_upload(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that the entry number in a warning counts the entries of people left out."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1980, 4, 12)
        db_session.commit()

        def person(key, given, birth):
            return {
                "resource": {
                    "resourceType": "Patient",
                    "id": key,
                    "name": [{"given": [given], "family": "Sampleton"}],
                    "birthDate": birth,
                }
            }

        def condition(key, owner):
            return {
                "resource": {
                    "resourceType": "Condition",
                    "id": key,
                    "subject": {"reference": f"Patient/{owner}"},
                    "code": {"text": f"Diagnosis {key}"},
                }
            }

        bundle = {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                person("r", "Robin", "1975-01-01"),
                condition("r1", "r"),
                condition("r2", "r"),
                person("j", "Jane", "1980-04-12"),
                # No subject, so it is kept as a shared record and reaches the plan
                {"resource": {"id": "bad"}},
                condition("j1", "j"),
            ],
        }
        data = json.dumps(bundle).encode()

        for url in (_preview_url(patient.id), _execute_url(patient.id)):
            response = client.post(
                url, files=_upload(data), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["unsupported"] == {"invalid": 1}
            assert [w for w in body["warnings"] if w.startswith("Skipped")] == [
                "Skipped entry 4: resourceType missing or not a string"
            ]
            assert any(w.startswith("Left out 2 records") for w in body["warnings"])
        assert [c.diagnosis for c in _conditions(db_session, patient.id)] == [
            "Diagnosis j1"
        ]

    def test_record_naming_no_patient_is_left_out_with_another_person_in_the_file(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a condition without a subject is not stored once someone is left out."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1980, 4, 12)
        db_session.commit()
        data = _people_bundle(
            _person_entry("j", "Jane", "1980-04-12"),
            _condition_entry("j1", "j"),
            _person_entry("r", "Robin", "1975-01-01"),
            _condition_entry("r1", "r"),
            _condition_entry("whose", None),
            {"resource": {"resourceType": "Organization", "id": "org"}},
        )
        expected = [
            "Left out 1 record whose patient could not be identified in the file.",
            "Left out 1 record for Robin Sampleton, whose birth date 1975-01-01 "
            "differs from the selected patient's 1980-04-12.",
        ]

        preview = client.post(
            _preview_url(patient.id), files=_upload(data), headers=authenticated_headers
        )
        assert preview.status_code == 200, preview.text
        body = preview.json()
        assert body["warnings"] == expected
        assert body["total_resources"] == 2
        assert body["counts"] == {
            "condition": {"new": 1, "duplicate": 0, "changed": 0, "edited": 0}
        }
        assert body["unsupported"] == {"Organization": 1}
        assert _conditions(db_session, patient.id) == []

        response = client.post(
            _execute_url(patient.id), files=_upload(data), headers=authenticated_headers
        )
        assert response.status_code == 200, response.text
        assert response.json()["warnings"] == expected
        assert response.json()["counts"]["condition"]["created"] == 1
        assert [c.diagnosis for c in _conditions(db_session, patient.id)] == [
            "Diagnosis j1"
        ]

    def test_person_left_out_without_records_is_not_named(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a person in the file who owns no record adds no warning to preview or execute."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1980, 4, 12)
        db_session.commit()
        data = _people_bundle(
            _person_entry("j", "Jane", "1980-04-12"),
            _condition_entry("j1", "j"),
            _person_entry("r", "Robin", "1975-01-01"),
        )
        for url in (_preview_url(patient.id), _execute_url(patient.id)):
            response = client.post(
                url, files=_upload(data), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            assert response.json()["warnings"] == []
        assert [c.diagnosis for c in _conditions(db_session, patient.id)] == [
            "Diagnosis j1"
        ]

    def test_record_naming_no_patient_is_imported_when_nobody_is_left_out(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a file about one person still imports a condition without a subject."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1980, 4, 12)
        db_session.commit()
        data = _people_bundle(
            _person_entry("j", "Jane", "1980-04-12"),
            _condition_entry("j1", "j"),
            _condition_entry("whose", None),
        )
        for url in (_preview_url(patient.id), _execute_url(patient.id)):
            response = client.post(
                url, files=_upload(data), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            assert response.json()["warnings"] == []
        assert sorted(c.diagnosis for c in _conditions(db_session, patient.id)) == [
            "Diagnosis j1",
            "Diagnosis whose",
        ]

    def test_patient_without_a_birth_date_is_imported_with_a_warning(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a matching name alone imports, and both steps say only the name was checked."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1980, 4, 12)
        db_session.commit()
        data = _people_bundle(
            _person_entry("j", "Jane", None), _condition_entry("j1", "j")
        )
        expected = [
            "The file has no usable birth date for Jane Sampleton, so only the "
            "name could be checked against the selected patient."
        ]

        preview = client.post(
            _preview_url(patient.id), files=_upload(data), headers=authenticated_headers
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["warnings"] == expected
        assert preview.json()["patient"]["full_name"] == "Jane Sampleton"
        assert preview.json()["counts"]["condition"]["new"] == 1
        assert _conditions(db_session, patient.id) == []

        response = client.post(
            _execute_url(patient.id), files=_upload(data), headers=authenticated_headers
        )
        assert response.status_code == 200, response.text
        assert response.json()["warnings"] == expected
        assert [c.diagnosis for c in _conditions(db_session, patient.id)] == [
            "Diagnosis j1"
        ]

    def test_patient_without_a_birth_date_next_to_a_person_left_out(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a person known by name only is kept and reported after the person left out."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1980, 4, 12)
        db_session.commit()
        data = _people_bundle(
            _person_entry("j", "Jane", "1980-04-12"),
            _condition_entry("j1", "j"),
            _person_entry("x", "Jane", None),
            _condition_entry("x1", "x"),
            _person_entry("r", "Robin", "1975-01-01"),
            _condition_entry("r1", "r"),
        )
        expected = [
            "Left out 1 record for Robin Sampleton, whose birth date 1975-01-01 "
            "differs from the selected patient's 1980-04-12.",
            "The file has no usable birth date for Jane Sampleton, so only the "
            "name could be checked against the selected patient.",
        ]
        for url in (_preview_url(patient.id), _execute_url(patient.id)):
            response = client.post(
                url, files=_upload(data), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            assert response.json()["warnings"] == expected
        assert sorted(c.diagnosis for c in _conditions(db_session, patient.id)) == [
            "Diagnosis j1",
            "Diagnosis x1",
        ]

    def test_mapper_error_is_reported_without_detail(
        self, client: TestClient, user_with_patient, authenticated_headers, monkeypatch
    ):
        """Test that a mapper failure gives a fixed warning line and logs only its type."""
        patient_id = user_with_patient["patient"].id

        def broken(resource, bundle):
            raise KeyError("clinicalStatus")

        monkeypatch.setattr(
            resource_mapper_registry.get_mapper("Condition"), "map", broken
        )
        with patch("app.services.importers.service.logger") as logger:
            response = client.post(
                _preview_url(patient_id), files=_upload(), headers=authenticated_headers
            )
        extra = logger.warning.call_args.kwargs["extra"]
        assert extra[LogFields.EVENT] == "health_import_resource_unmapped"
        assert extra[LogFields.ERROR] == "KeyError"
        assert response.status_code == 200, response.text
        body = response.json()
        assert "condition" not in body["counts"]
        assert [w for w in body["warnings"] if w.startswith("Skipped")] == [
            "Skipped Condition/cond-1: could not be mapped",
            "Skipped Condition/cond-2: could not be mapped",
        ]
        assert "clinicalStatus" not in response.text

    def test_mapper_attribute_error_is_skipped(
        self, client: TestClient, user_with_patient, authenticated_headers, monkeypatch
    ):
        """Test that a field of the wrong shape skips the resource instead of failing."""
        patient_id = user_with_patient["patient"].id
        real_map = resource_mapper_registry.get_mapper("Condition").map

        def wrong_shape(resource, bundle):
            if resource.get("id") == "cond-1":
                return "active".get("coding")  # str has no get, like a malformed field
            return real_map(resource, bundle)

        monkeypatch.setattr(
            resource_mapper_registry.get_mapper("Condition"), "map", wrong_shape
        )
        response = client.post(
            _preview_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["counts"]["condition"]["new"] == 1
        assert "Skipped Condition/cond-1: could not be mapped" in body["warnings"]

    def test_hash_match_from_another_source_keeps_its_source_id(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a row imported from one source is not relabelled by another source."""
        patient = user_with_patient["patient"]
        bundle = json.loads(FIXTURE.read_text())
        HealthRecordImportService(db_session).execute(
            bundle, patient, "ccda", "ccda", user_id=user_with_patient["user"].id
        )
        for entry in bundle["entry"]:
            if entry["resource"]["resourceType"] == "Condition":
                entry["resource"]["id"] = "fhir-" + entry["resource"]["id"]

        response = client.post(
            _execute_url(patient.id),
            files=_upload(json.dumps(bundle).encode()),
            headers=authenticated_headers,
        )
        assert response.json()["counts"]["condition"]["skipped_duplicate"] == 2
        db_session.expire_all()
        conditions = [
            p
            for p in _provenance(db_session, patient.id)
            if p.record_type == "condition"
        ]
        assert {(p.source, p.external_id) for p in conditions} == {
            ("ccda", "cond-1"),
            ("ccda", "cond-2"),
        }
        assert len(_conditions(db_session, patient.id)) == 2

    @pytest.mark.parametrize(
        "copy_first,copy_has_new_content",
        [(False, False), (True, False), (True, True)],
        ids=["id-match-first", "old-content-copy-first", "new-content-copy-first"],
    )
    def test_provenance_row_is_claimed_once_per_import(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        copy_first,
        copy_has_new_content,
    ):
        """Test that the resource matching a row by id updates it, whatever the file order."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        bundle = json.loads(FIXTURE.read_text())
        by_id = bundle["entry"][1]
        by_hash = json.loads(json.dumps(by_id))
        by_id["resource"]["code"]["text"] = "Hypertension, essential"
        if copy_has_new_content:
            by_hash["resource"]["code"]["text"] = "Hypertension, essential"
        by_hash["resource"]["id"] = "late-copy"
        matches = [by_hash, by_id] if copy_first else [by_id, by_hash]
        bundle["entry"] = [bundle["entry"][0], *matches]
        data = json.dumps(bundle).encode()

        preview = client.post(
            _preview_url(patient_id), files=_upload(data), headers=authenticated_headers
        ).json()
        assert preview["counts"]["condition"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 1,
            "edited": 0,
        }
        response = client.post(
            _execute_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        assert response.json()["counts"]["condition"] == {
            "created": 0,
            "updated": 1,
            "skipped_duplicate": 1,
            "skipped_edited": 0,
        }
        db_session.expire_all()
        provenance = [
            p
            for p in _provenance(db_session, patient_id)
            if p.record_type == "condition"
        ]
        assert {p.external_id for p in provenance} == {"cond-1", "cond-2"}
        updated = next(p for p in provenance if p.external_id == "cond-1")
        assert db_session.get(Condition, updated.record_id).diagnosis == (
            "Hypertension, essential"
        )
        assert len(_conditions(db_session, patient_id)) == 2

    @pytest.mark.parametrize(
        "entries,expected",
        [
            # A deferred copy still marks its id seen, so its repeat is a duplicate
            (
                [
                    ("late-copy", "Hypertension, essential"),
                    ("cond-1", "Hypertension, essential"),
                    ("late-copy", "Something else"),
                ],
                {"new": 0, "duplicate": 2, "changed": 1, "edited": 0},
            ),
            # A repeated id reserves no hash, so a distinct resource with its content is new
            (
                [
                    ("cond-1", "Hypertension, essential"),
                    ("cond-1", "Something else"),
                    ("other", "Something else"),
                ],
                {"new": 1, "duplicate": 1, "changed": 1, "edited": 0},
            ),
        ],
        ids=["deferred-copy-id-repeats", "repeated-id-reserves-nothing"],
    )
    def test_repeated_ids_around_an_id_match(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        entries,
        expected,
    ):
        """Test in-file id repeats next to a resource that matches a row by id."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _execute_url(patient_id), files=_upload(), headers=authenticated_headers
        )
        bundle = json.loads(FIXTURE.read_text())
        template = bundle["entry"][1]
        resources = []
        for resource_id, text in entries:
            entry = json.loads(json.dumps(template))
            entry["resource"]["id"] = resource_id
            entry["resource"]["code"]["text"] = text
            resources.append(entry)
        bundle["entry"] = [bundle["entry"][0], *resources]

        preview = client.post(
            _preview_url(patient_id),
            files=_upload(json.dumps(bundle).encode()),
            headers=authenticated_headers,
        ).json()
        assert preview["counts"]["condition"] == expected

    def test_conditions_with_different_ids_and_equal_content_are_one_row(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that only visits keep different ids apart: conditions with equal content are one row."""
        patient_id = user_with_patient["patient"].id
        bundle = json.loads(FIXTURE.read_text())
        copy = json.loads(json.dumps(bundle["entry"][1]))
        copy["resource"]["id"] = "cond-1-copy"
        bundle["entry"] = [
            bundle["entry"][0],
            bundle["entry"][1],
            copy,
            bundle["entry"][2],
        ]
        data = json.dumps(bundle).encode()
        preview = client.post(
            _preview_url(patient_id), files=_upload(data), headers=authenticated_headers
        ).json()
        assert preview["counts"]["condition"] == {
            "new": 2,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }
        response = client.post(
            _execute_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        counts = response.json()["counts"]["condition"]
        assert counts["created"] == 2
        assert counts["skipped_duplicate"] == 1
        assert len(_conditions(db_session, patient_id)) == 2
        assert "cond-1-copy" not in {
            p.external_id for p in _provenance(db_session, patient_id)
        }

    def test_external_id_is_unique_per_patient_type_and_source(
        self, db_session: Session, user_with_patient
    ):
        """Test that two provenance rows with the same source id are refused."""
        patient_id = user_with_patient["patient"].id

        def row(record_id, external_id):
            return ImportProvenance(
                patient_id=patient_id,
                record_type="condition",
                record_id=record_id,
                source="fhir",
                external_id=external_id,
                content_hash="x" * 64,
                import_batch_id="b" * 32,
            )

        db_session.add_all([row(1, None), row(2, None), row(3, "dup")])
        db_session.flush()
        db_session.add(row(4, "dup"))
        with pytest.raises(IntegrityError):
            db_session.flush()
        db_session.rollback()


class TestQueries:
    """Test that classification does not query per resource."""

    def test_preview_query_count_does_not_grow_with_resources(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a preview of 2 and of 20 conditions issues the same SELECTs, before and after import."""
        patient_id = user_with_patient["patient"].id
        small, large = _bundle_with_conditions(2), _bundle_with_conditions(20)

        def preview(data):
            response = client.post(
                _preview_url(patient_id),
                files=_upload(data),
                headers=authenticated_headers,
            )
            assert response.status_code == 200, response.text

        assert _count_selects(db_session, lambda: preview(small)) == _count_selects(
            db_session, lambda: preview(large)
        )

        client.post(
            _execute_url(patient_id),
            files=_upload(large),
            headers=authenticated_headers,
        )
        assert _count_selects(db_session, lambda: preview(small)) == _count_selects(
            db_session, lambda: preview(large)
        )


class TestMapperFixture:
    """Test the three mappers end to end on the mapper fixture."""

    def test_preview_counts(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test per-section counts, skipped resources and the unsupported list."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            files=_upload(MAPPER_FIXTURE.read_bytes()),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        # 11 resources besides the Patient; the error, cancelled and duplicate ones map to nothing
        assert body["total_resources"] == 11
        assert body["counts"] == {
            "condition": {"new": 2, "duplicate": 0, "changed": 0, "edited": 0},
            "allergy": {"new": 3, "duplicate": 0, "changed": 0, "edited": 0},
            "medication": {"new": 2, "duplicate": 0, "changed": 0, "edited": 0},
        }
        assert body["unsupported"] == {"Observation": 1}

    def test_execute_writes_expected_rows(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test the values written for each record type."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _execute_url(patient_id),
            files=_upload(MAPPER_FIXTURE.read_bytes()),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        counts = response.json()["counts"]
        assert counts["condition"]["created"] == 2
        assert counts["allergy"]["created"] == 3
        assert counts["medication"]["created"] == 2

        htn = next(
            r for r in _conditions(db_session, patient_id) if r.icd10_code == "I10"
        )
        assert htn.snomed_code == "59621000"
        assert htn.severity == "moderate"
        assert htn.notes == "Diagnosed at annual physical."
        asthma = next(
            r for r in _conditions(db_session, patient_id) if r.diagnosis == "Asthma"
        )
        assert (asthma.status, asthma.onset_date, asthma.end_date) == (
            "resolved",
            date(1992, 6, 1),
            date(2004, 8, 15),
        )

        allergies = {a.allergen: a for a in _allergies(db_session, patient_id)}
        assert allergies["Penicillin"].reaction == "Hives, Shortness of breath"
        assert allergies["Penicillin"].severity == "severe"
        assert allergies["Peanut"].reaction == "Not specified"
        assert allergies["Peanut"].severity == "none"
        assert (allergies["Latex"].severity, allergies["Latex"].status) == (
            "severe",
            "inactive",
        )

        meds = {m.medication_name: m for m in _medications(db_session, patient_id)}
        lisinopril = meds["Lisinopril 10 MG Oral Tablet"]
        assert lisinopril.dosage == "Take 1 tablet by mouth once daily"
        assert lisinopril.route == "oral"
        assert lisinopril.indication == "Hypertension"
        albuterol = meds["Albuterol 0.09 MG/ACTUAT Metered Dose Inhaler"]
        assert (albuterol.dosage, albuterol.frequency) == ("2 puff", "2 times per day")
        assert albuterol.status == "completed"
        assert albuterol.effective_period_end == date(2004, 8, 15)

        provenance = _provenance(db_session, patient_id)
        assert len(provenance) == 7
        # The statement, not the request, is the lisinopril row's source
        assert "med-lisinopril" in {p.external_id for p in provenance}
        assert "rx-lisinopril" not in {p.external_id for p in provenance}

    def test_second_import_is_all_duplicates(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that importing the fixture twice creates nothing the second time."""
        patient_id = user_with_patient["patient"].id
        for _ in range(2):
            response = client.post(
                _execute_url(patient_id),
                files=_upload(MAPPER_FIXTURE.read_bytes()),
                headers=authenticated_headers,
            )
        counts = response.json()["counts"]
        assert {k: v["created"] for k, v in counts.items()} == {
            "condition": 0,
            "allergy": 0,
            "medication": 0,
        }
        assert {k: v["skipped_duplicate"] for k, v in counts.items()} == {
            "condition": 2,
            "allergy": 3,
            "medication": 2,
        }

    def test_edited_allergen_is_skipped(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that an allergy renamed in MediKeep is reported as changed and left alone."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _execute_url(patient_id),
            files=_upload(MAPPER_FIXTURE.read_bytes()),
            headers=authenticated_headers,
        )
        peanut = next(
            a for a in _allergies(db_session, patient_id) if a.allergen == "Peanut"
        )
        peanut.allergen = "Peanuts (all forms)"
        db_session.commit()

        preview = client.post(
            _preview_url(patient_id),
            files=_upload(MAPPER_FIXTURE.read_bytes()),
            headers=authenticated_headers,
        ).json()
        assert preview["counts"]["allergy"] == {
            "new": 0,
            "duplicate": 2,
            "changed": 1,
            "edited": 1,
        }

        response = client.post(
            _execute_url(patient_id),
            files=_upload(MAPPER_FIXTURE.read_bytes()),
            headers=authenticated_headers,
        )
        assert response.json()["counts"]["allergy"]["skipped_edited"] == 1
        db_session.refresh(peanut)
        assert peanut.allergen == "Peanuts (all forms)"

    def test_update_keeps_user_owned_fields(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a source update leaves the user's condition name and medication type alone."""
        patient_id = user_with_patient["patient"].id
        bundle = json.loads(MAPPER_FIXTURE.read_text())
        client.post(
            _execute_url(patient_id),
            files=_upload(json.dumps(bundle).encode()),
            headers=authenticated_headers,
        )
        condition = next(
            e["resource"]
            for e in bundle["entry"]
            if e["resource"]["resourceType"] == "Condition"
        )
        lisinopril = next(
            m
            for m in _medications(db_session, patient_id)
            if m.medication_name.startswith("Lisinopril")
        )
        row = next(
            c
            for c in _conditions(db_session, patient_id)
            if c.diagnosis == f.display_for(condition["code"])
        )
        row.condition_name = "My own label"
        lisinopril.medication_type = "otc"
        db_session.commit()

        condition["code"]["text"] = "Renamed in the source"
        statement = next(
            e["resource"]
            for e in bundle["entry"]
            if e["resource"]
            .get("medicationCodeableConcept", {})
            .get("text", "")
            .startswith("Lisinopril")
        )
        statement["dosage"][0]["text"] = "Take 2 tablets by mouth once daily"
        response = client.post(
            _execute_url(patient_id),
            files=_upload(json.dumps(bundle).encode()),
            headers=authenticated_headers,
        )
        counts = response.json()["counts"]
        assert counts["condition"]["updated"] == 1
        assert counts["medication"]["updated"] == 1
        db_session.refresh(row)
        db_session.refresh(lisinopril)
        assert row.diagnosis == "Renamed in the source"
        assert row.condition_name == "My own label"
        assert lisinopril.dosage == "Take 2 tablets by mouth once daily"
        assert lisinopril.medication_type == "otc"

    def test_edited_route_is_skipped(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a medication whose route was changed in MediKeep counts as edited."""
        patient_id = user_with_patient["patient"].id
        client.post(
            _execute_url(patient_id),
            files=_upload(MAPPER_FIXTURE.read_bytes()),
            headers=authenticated_headers,
        )
        lisinopril = next(
            m
            for m in _medications(db_session, patient_id)
            if m.medication_name.startswith("Lisinopril")
        )
        lisinopril.route = "sublingual"
        db_session.commit()

        preview = client.post(
            _preview_url(patient_id),
            files=_upload(MAPPER_FIXTURE.read_bytes()),
            headers=authenticated_headers,
        ).json()
        assert preview["counts"]["medication"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 1,
            "edited": 1,
        }
        response = client.post(
            _execute_url(patient_id),
            files=_upload(MAPPER_FIXTURE.read_bytes()),
            headers=authenticated_headers,
        )
        assert response.json()["counts"]["medication"]["skipped_edited"] == 1
        db_session.refresh(lisinopril)
        assert lisinopril.route == "sublingual"

    def test_future_date_is_dropped_and_the_row_kept(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a condition with an onset in the future keeps its row without the date."""
        patient_id = user_with_patient["patient"].id
        bundle = json.loads(MAPPER_FIXTURE.read_text())
        condition = next(
            e["resource"]
            for e in bundle["entry"]
            if e["resource"]["resourceType"] == "Condition"
        )
        condition["onsetDateTime"] = "2999-01-01"
        condition.pop("abatementDateTime", None)
        response = client.post(
            _execute_url(patient_id),
            files=_upload(json.dumps(bundle).encode()),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["counts"]["condition"]["created"] == 2
        assert any(
            "onset date 2999-01-01 is in the future, dropped" in w
            for w in body["warnings"]
        )
        rows = _conditions(db_session, patient_id)
        assert len(rows) == 2
        assert all(row.onset_date != date(2999, 1, 1) for row in rows)

    def test_row_failing_the_create_schema_is_skipped(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        monkeypatch,
        caplog,
    ):
        """Test that a row the create schema rejects is skipped and its value never logged."""
        patient_id = user_with_patient["patient"].id
        condition_mapper = resource_mapper_registry.get_mapper("Condition")
        monkeypatch.setattr(
            condition_mapper, "_severity", staticmethod(lambda resource: "catastrophic")
        )
        bundle = json.loads(MAPPER_FIXTURE.read_text())
        condition = next(
            e["resource"]
            for e in bundle["entry"]
            if e["resource"]["resourceType"] == "Condition"
        )
        with caplog.at_level("WARNING"):
            response = client.post(
                _execute_url(patient_id),
                files=_upload(json.dumps(bundle).encode()),
                headers=authenticated_headers,
            )
        assert response.status_code == 200, response.text
        body = response.json()
        assert (
            f"Skipped Condition/{condition['id']}: failed validation"
            in body["warnings"]
        )
        rejected = [
            record
            for record in caplog.records
            if record.getMessage() == "Health record import rejected a mapped resource"
        ]
        assert rejected
        assert "catastrophic" not in caplog.text
        assert all("catastrophic" not in str(vars(record)) for record in rejected)

    def test_sections_limits_writes(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that sections=condition writes conditions only."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _execute_url(patient_id),
            data={"sections": "condition"},
            files=_upload(MAPPER_FIXTURE.read_bytes()),
            headers=authenticated_headers,
        )
        assert list(response.json()["counts"]) == ["condition"]
        assert len(_conditions(db_session, patient_id)) == 2
        assert _allergies(db_session, patient_id) == []
        assert _medications(db_session, patient_id) == []

    def test_warning_overflow_is_counted(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that warnings past the cap are counted rather than silently dropped."""
        patient_id = user_with_patient["patient"].id
        bundle = json.loads(MAPPER_FIXTURE.read_text())
        bundle["entry"].extend({"resource": {"id": f"bad{i}"}} for i in range(60))
        response = client.post(
            _preview_url(patient_id),
            files=_upload(json.dumps(bundle).encode()),
            headers=authenticated_headers,
        )
        warnings = response.json()["warnings"]
        skipped = [w for w in warnings if w.startswith("Skipped entry")]
        assert 0 < len(skipped) < 60
        hidden = int(warnings[-1].split()[0])
        assert warnings[-1] == f"{hidden} more warnings not shown"
        assert len(skipped) + hidden >= 60

    def test_truncation_warning_is_surfaced(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that a value cut to fit a column shows up in the preview warnings."""
        patient_id = user_with_patient["patient"].id
        bundle = json.loads(MAPPER_FIXTURE.read_text())
        bundle["entry"][1]["resource"]["code"]["text"] = "z" * 600
        response = client.post(
            _preview_url(patient_id),
            files=_upload(json.dumps(bundle).encode()),
            headers=authenticated_headers,
        )
        assert "Condition/cond-htn: diagnosis truncated to 500 characters" in (
            response.json()["warnings"]
        )


def _visit(
    visit_id: str,
    start: str,
    *,
    end: Optional[str] = None,
    status: str = "finished",
    type_display: Optional[str] = "Office visit",
    reasons: tuple = ("Cough",),
) -> dict:
    """An Encounter entry for Patient/pat-1 whose type and reasons each have a display."""
    period = {"start": start}
    if end:
        period["end"] = end
    resource = {
        "resourceType": "Encounter",
        "id": visit_id,
        "status": status,
        "subject": {"reference": "Patient/pat-1"},
        "period": period,
    }
    if type_display is not None:
        resource["type"] = [{"coding": [{"code": "t", "display": type_display}]}]
    if reasons:
        resource["reasonCode"] = [
            {"coding": [{"code": "r", "display": reason}]} for reason in reasons
        ]
    return {"resource": resource}


def _visits_bundle(*entries: dict) -> bytes:
    """The encounter fixture's Patient followed by the given entries."""
    patient = json.loads(ENCOUNTER_FIXTURE.read_text())["entry"][0]
    return _people_bundle(patient, *entries)


class TestEncounterFixture:
    """Test the encounter mapper end to end on the encounter fixture."""

    WARNINGS = [
        "Encounters: visits without a full, valid date, planned visits dated before "
        "today, and visits that are cancelled, entered in error or of unknown status "
        "were left out",
        "Encounter/e6: no visit reason or type in the file, 'Visit' is used",
    ]

    def _execute(self, client, patient_id, headers, data=None):
        response = client.post(
            _execute_url(patient_id),
            files=_upload(data or ENCOUNTER_FIXTURE.read_bytes()),
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return response.json()

    def test_preview_counts(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test the counts and the exact warning list for the six visits."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            files=_upload(ENCOUNTER_FIXTURE.read_bytes()),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total_resources"] == 6
        assert body["counts"] == {
            "encounter": {"new": 5, "duplicate": 0, "changed": 0, "edited": 0}
        }
        assert body["unsupported"] == {}
        assert body["warnings"] == self.WARNINGS

    def test_execute_writes_expected_rows(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test the five rows written, and a provenance row for each."""
        patient_id = user_with_patient["patient"].id
        body = self._execute(client, patient_id, authenticated_headers)
        assert body["counts"]["encounter"]["created"] == 5
        assert body["warnings"] == self.WARNINGS

        provenance = {p.external_id: p for p in _provenance(db_session, patient_id)}
        assert set(provenance) == {"e1", "e2", "e3", "e5", "e6"}
        assert {p.record_type for p in provenance.values()} == {"encounter"}
        rows = {e.id: e for e in _encounters(db_session, patient_id)}
        assert len(rows) == 5

        def stored(external_id):
            row = rows[provenance[external_id].record_id]
            return (
                row.date,
                row.visit_time,
                row.reason,
                row.visit_type,
                row.duration_minutes,
                row.notes,
            )

        assert stored("e1") == (
            date(2024, 3, 1),
            clock_time(9, 0),
            "Cough",
            "Office visit",
            30,
            None,
        )
        assert stored("e2") == (
            date(2024, 3, 2),
            clock_time(3, 0),
            "Office visit",
            "Office visit",
            None,
            None,
        )
        assert stored("e3") == (
            date(2024, 3, 3),
            None,
            "Office visit",
            "Office visit",
            None,
            None,
        )
        assert stored("e5") == (
            date(2024, 3, 5),
            None,
            "Synthetic text only reason",
            "Synthetic text only type",
            None,
            None,
        )
        assert stored("e6") == (date(2024, 3, 6), None, "Visit", None, None, None)
        for row in rows.values():
            assert (row.practitioner_id, row.location, row.priority) == (
                None,
                None,
                None,
            )

    def test_same_day_visits_with_different_times_are_two_rows(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that two visits on one day at different times are not one row."""
        patient_id = user_with_patient["patient"].id
        data = _visits_bundle(
            _visit("m", "2024-03-01T09:00:00-06:00"),
            _visit("a", "2024-03-01T14:00:00-06:00"),
        )
        preview = client.post(
            _preview_url(patient_id),
            files=_upload(data),
            headers=authenticated_headers,
        ).json()
        assert preview["counts"]["encounter"]["new"] == 2
        body = self._execute(client, patient_id, authenticated_headers, data)
        assert body["counts"]["encounter"]["created"] == 2
        assert sorted(e.visit_time for e in _encounters(db_session, patient_id)) == [
            clock_time(9, 0),
            clock_time(14, 0),
        ]

    def test_start_times_are_stored_in_the_facility_zone(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that each start is stored as the facility's date and time, and re-imports as a duplicate."""
        patient_id = user_with_patient["patient"].id
        data = _visits_bundle(
            _visit("late", "2024-03-02T01:30:00Z"),
            _visit("ist", "2024-03-01T14:45:00+05:30"),
            _visit("local", "2024-03-01T09:00:00"),
        )
        body = self._execute(client, patient_id, authenticated_headers, data)
        assert body["counts"]["encounter"]["created"] == 3
        provenance = {
            p.external_id: p.record_id for p in _provenance(db_session, patient_id)
        }
        rows = {e.id: e for e in _encounters(db_session, patient_id)}
        stored = {
            name: (rows[record_id].date, rows[record_id].visit_time)
            for name, record_id in provenance.items()
        }
        assert stored == {
            "late": (date(2024, 3, 1), clock_time(19, 30)),
            "ist": (date(2024, 3, 1), clock_time(3, 15)),
            "local": (date(2024, 3, 1), None),
        }
        again = self._execute(client, patient_id, authenticated_headers, data)
        assert again["counts"]["encounter"]["skipped_duplicate"] == 3
        assert again["counts"]["encounter"]["created"] == 0

    @pytest.mark.parametrize("second_reason", ["Fever", "Rash"])
    def test_visits_equal_in_the_hashed_columns_are_one_row(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        second_reason,
    ):
        """Test that a copy without an id that differs only in notes is one row, with the first one's notes."""
        patient_id = user_with_patient["patient"].id
        # The notes list the reasons after the main one: equal in the first case
        # of the parameter and different in the second
        first = _visit("v1", "2024-03-01", reasons=("Cough", "Fever"))
        second = _visit("unused", "2024-03-01", reasons=("Cough", second_reason))
        del second["resource"]["id"]
        body = self._execute(
            client, patient_id, authenticated_headers, _visits_bundle(first, second)
        )
        assert body["counts"]["encounter"]["created"] == 1
        assert body["counts"]["encounter"]["skipped_duplicate"] == 1
        rows = _encounters(db_session, patient_id)
        assert [row.notes for row in rows] == ["Reasons: Fever"]
        assert [p.external_id for p in _provenance(db_session, patient_id)] == ["v1"]

    # Visits with different ids

    @staticmethod
    def _idless(start):
        """A visit entry without an id."""
        entry = _visit("unused", start)
        del entry["resource"]["id"]
        return entry

    def _service(
        self, db_session, user_with_patient, source, *entries, real_ids=True
    ):
        """Execute the visits through the service as the given source; return the visit counts.

        A C-CDA visit counts as having an id only with an identifier, so with real_ids
        each entry that has none gets one equal to its id.
        """
        for entry in entries:
            resource = entry["resource"]
            if real_ids and "identifier" not in resource:
                resource["identifier"] = [{"system": "urn:x", "value": resource["id"]}]
        result = HealthRecordImportService(db_session).execute(
            json.loads(_visits_bundle(*entries)),
            user_with_patient["patient"],
            source,
            source,
            user_id=user_with_patient["user"].id,
        )
        return result.counts["encounter"]

    def _both(self, client, patient_id, headers, entries, preview, execute):
        """Preview, then execute, the visits and check both counts."""
        data = _visits_bundle(*entries)
        got = self._post(client, _preview_url(patient_id), headers, data)
        assert got["counts"]["encounter"] == preview
        body = self._execute(client, patient_id, headers, data)
        assert body["counts"]["encounter"] == execute

    @staticmethod
    def _visit_provenance(db_session, patient_id):
        """The provenance rows of the visits, read fresh."""
        db_session.expire_all()
        return [
            p
            for p in _provenance(db_session, patient_id)
            if p.record_type == "encounter"
        ]

    def _ids(self, db_session, patient_id):
        """The set of source ids stored for the visits (None for a visit without one)."""
        return {
            p.external_id for p in self._visit_provenance(db_session, patient_id)
        }

    def _id_map(self, db_session, patient_id):
        """Source id -> record id for the visits."""
        return {
            p.external_id: p.record_id
            for p in self._visit_provenance(db_session, patient_id)
        }

    def _delete_visit(self, db_session, patient_id, source, external_id):
        """Delete the visit row of one provenance row; the provenance stays, as after a user delete."""
        found = [
            p
            for p in self._visit_provenance(db_session, patient_id)
            if p.source == source and p.external_id == external_id
        ]
        assert len(found) == 1
        row = db_session.get(Encounter, found[0].record_id)
        db_session.delete(row)
        db_session.commit()

    def test_same_day_date_only_visits_with_different_ids_are_two_rows(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that two date-only visits on one day under different ids stay two visits."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        entries = [_visit("v1", "2024-03-01"), _visit("v2", "2024-03-01")]
        self._both(
            client,
            patient_id,
            headers,
            entries,
            self._pv(new=2),
            self._ex(created=2),
        )
        ids = self._id_map(db_session, patient_id)
        assert set(ids) == {"v1", "v2"}
        assert ids["v1"] != ids["v2"]
        assert sorted(
            (e.date, e.visit_time) for e in _encounters(db_session, patient_id)
        ) == [(date(2024, 3, 1), None)] * 2
        self._both(
            client,
            patient_id,
            headers,
            entries,
            self._pv(duplicate=2),
            self._ex(skipped_duplicate=2),
        )
        assert len(_encounters(db_session, patient_id)) == 2

    def test_a_later_file_with_only_the_second_visit_adds_it(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a later file with a new id and the same content adds a visit."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        first = [_visit("v1", "2024-03-01")]
        self._execute(client, patient_id, headers, _visits_bundle(*first))
        first_row = self._id_map(db_session, patient_id)["v1"]
        self._both(
            client,
            patient_id,
            headers,
            [_visit("v2", "2024-03-01")],
            self._pv(new=1),
            self._ex(created=1),
        )
        ids = self._id_map(db_session, patient_id)
        assert set(ids) == {"v1", "v2"}
        assert ids["v1"] == first_row
        assert ids["v2"] != first_row
        assert len(_encounters(db_session, patient_id)) == 2
        self._both(
            client,
            patient_id,
            headers,
            first,
            self._pv(duplicate=1),
            self._ex(skipped_duplicate=1),
        )
        assert self._id_map(db_session, patient_id) == ids

    def test_a_visit_before_an_id_matched_equal_visit_is_not_dropped(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a new id listed before an id-matched visit with equal content is a new visit."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(_visit("v2", "2024-03-01")),
        )
        v2_row = self._id_map(db_session, patient_id)["v2"]
        self._both(
            client,
            patient_id,
            headers,
            [_visit("v1", "2024-03-01"), _visit("v2", "2024-03-01")],
            self._pv(new=1, duplicate=1),
            self._ex(created=1, skipped_duplicate=1),
        )
        ids = self._id_map(db_session, patient_id)
        assert set(ids) == {"v1", "v2"}
        assert ids["v2"] == v2_row
        assert len(_encounters(db_session, patient_id)) == 2

    def test_an_id_matched_visit_after_an_equal_visit_is_still_updated(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a visit matched by id after a visit with its new content is not dropped."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(
                _visit("v1", "2024-03-01"),
                _visit("v2", "2024-03-01", reasons=("Fever",)),
            ),
        )
        self._both(
            client,
            patient_id,
            headers,
            [_visit("v1", "2024-03-01"), _visit("v2", "2024-03-01")],
            self._pv(duplicate=1, changed=1),
            self._ex(updated=1, skipped_duplicate=1),
        )
        v2_row = self._id_map(db_session, patient_id)["v2"]
        assert db_session.get(Encounter, v2_row).reason == "Cough"
        assert len(_encounters(db_session, patient_id)) == 2

    def test_a_visit_under_a_renamed_id_is_a_second_visit(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a visit under a renamed id is added and leaves the stored visit as it is."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row, hash_before = self._visit_with_user_added_time(
            client, db_session, patient_id, headers
        )
        self._both(
            client,
            patient_id,
            headers,
            [_visit("appt3-renamed", "2999-03-01", status="planned")],
            self._pv(new=1),
            self._ex(created=1),
        )
        self._assert_kept(client, headers, db_session, row, date(2999, 3, 1), [60])
        assert _provenance_hash(db_session, row) == hash_before
        assert self._provenance_external_id(db_session, row) == "appt3"
        rows = _encounters(db_session, patient_id)
        assert len(rows) == 2
        assert [r.visit_time for r in rows if r.id != row.id] == [None]

    def test_two_new_ids_do_not_both_claim_one_stored_id_less_visit(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that one stored visit without an id takes one new id, and the other id is a new visit."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(self._idless("2024-03-01")),
        )
        assert self._ids(db_session, patient_id) == {None}
        entries = [_visit("v1", "2024-03-01"), _visit("v2", "2024-03-01")]
        self._both(
            client,
            patient_id,
            headers,
            entries,
            self._pv(new=1, duplicate=1),
            self._ex(created=1, skipped_duplicate=1),
        )
        assert self._ids(db_session, patient_id) == {"v1", "v2"}
        assert len(_encounters(db_session, patient_id)) == 2
        self._both(
            client,
            patient_id,
            headers,
            entries,
            self._pv(duplicate=2),
            self._ex(skipped_duplicate=2),
        )
        assert self._ids(db_session, patient_id) == {"v1", "v2"}

    def test_two_new_visits_matching_one_deleted_visit_are_both_created(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that two new visits matching one deleted visit are both created, and its provenance is deleted once."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        counts = self._service(
            db_session, user_with_patient, "ccda", _visit("c1", "2024-03-01")
        )
        assert counts.created == 1
        self._execute(
            client, patient_id, headers, _visits_bundle(_visit("x", "2024-04-01"))
        )
        x_row = next(
            e for e in _encounters(db_session, patient_id) if e.date == date(2024, 4, 1)
        )
        x_hash = _provenance_hash(db_session, x_row)
        self._delete_visit(db_session, patient_id, "ccda", "c1")
        deletes = []

        def record(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("DELETE FROM IMPORT_PROVENANCE"):
                deletes.append(statement)

        engine = db_session.get_bind()
        event.listen(engine, "before_cursor_execute", record)
        try:
            self._both(
                client,
                patient_id,
                headers,
                [_visit("f1", "2024-03-01"), _visit("f2", "2024-03-01")],
                self._pv(new=2),
                self._ex(created=2),
            )
        finally:
            event.remove(engine, "before_cursor_execute", record)
        assert len(deletes) == 1
        assert len(_encounters(db_session, patient_id)) == 3
        assert {
            (p.source, p.external_id)
            for p in self._visit_provenance(db_session, patient_id)
        } == {("fhir", "f1"), ("fhir", "f2"), ("fhir", "x")}
        db_session.refresh(x_row)
        assert x_row.date == date(2024, 4, 1)
        assert x_row.visit_time is None
        assert x_row.reason == "Cough"
        assert x_row.visit_type == "Office visit"
        assert _provenance_hash(db_session, x_row) == x_hash

    @pytest.mark.parametrize(
        "order",
        ["idless-then-v1", "v1-then-idless", "v1-twice"],
    )
    def test_in_file_copies_of_a_visit(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        order,
    ):
        """Test that an id-less copy before a copy with an id can add a second visit, which later imports keep."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        idless = self._idless("2024-03-01")
        v1 = _visit("v1", "2024-03-01")
        entries = {
            "idless-then-v1": [idless, v1],
            "v1-then-idless": [v1, idless],
            "v1-twice": [v1, _visit("v1", "2024-03-01")],
        }[order]
        if order == "idless-then-v1":
            self._both(
                client,
                patient_id,
                headers,
                entries,
                self._pv(new=2),
                self._ex(created=2),
            )
            assert self._ids(db_session, patient_id) == {None, "v1"}
            assert len(_encounters(db_session, patient_id)) == 2
        else:
            self._both(
                client,
                patient_id,
                headers,
                entries,
                self._pv(new=1, duplicate=1),
                self._ex(created=1, skipped_duplicate=1),
            )
            assert self._ids(db_session, patient_id) == {"v1"}
            assert len(_encounters(db_session, patient_id)) == 1
        rows = len(_encounters(db_session, patient_id))
        ids = self._ids(db_session, patient_id)
        self._both(
            client,
            patient_id,
            headers,
            entries,
            self._pv(duplicate=2),
            self._ex(skipped_duplicate=2),
        )
        assert len(_encounters(db_session, patient_id)) == rows
        assert self._ids(db_session, patient_id) == ids

    def test_a_visit_kept_apart_from_its_own_source_is_new_even_with_another_sources_visit_stored(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a visit kept apart from a same-source visit can be new even with another source's visit stored."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        self._execute(
            client, patient_id, headers, _visits_bundle(_visit("v1", "2024-03-01"))
        )
        counts = self._service(
            db_session,
            user_with_patient,
            "ccda",
            _visit("c1", "2024-03-01", reasons=("Fever",)),
        )
        assert counts.created == 1
        counts = self._service(
            db_session, user_with_patient, "ccda", _visit("c1", "2024-03-01")
        )
        assert counts.updated == 1
        self._both(
            client,
            patient_id,
            headers,
            [_visit("v3", "2024-03-01")],
            self._pv(new=1),
            self._ex(created=1),
        )
        assert len(_encounters(db_session, patient_id)) == 3
        assert {
            (p.source, p.external_id)
            for p in self._visit_provenance(db_session, patient_id)
        } == {("fhir", "v1"), ("ccda", "c1"), ("fhir", "v3")}

    def test_a_visit_kept_apart_from_its_own_source_is_new_even_with_an_id_less_visit_stored(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a visit kept apart from a same-source visit can be new even with an id-less visit stored."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        body = self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(_visit("a", "2024-03-01", reasons=("Fever",))),
        )
        assert body["counts"]["encounter"] == self._ex(created=1)
        body = self._execute(
            client, patient_id, headers, _visits_bundle(self._idless("2024-03-01"))
        )
        assert body["counts"]["encounter"] == self._ex(created=1)
        body = self._execute(
            client, patient_id, headers, _visits_bundle(_visit("a", "2024-03-01"))
        )
        assert body["counts"]["encounter"] == self._ex(updated=1)
        body = self._execute(
            client, patient_id, headers, _visits_bundle(_visit("b", "2024-03-01"))
        )
        assert body["counts"]["encounter"] == self._ex(created=1)
        assert len(_encounters(db_session, patient_id)) == 3
        assert self._ids(db_session, patient_id) == {"a", None, "b"}

    @pytest.mark.parametrize("edited", [False, True], ids=["unedited", "edited"])
    def test_two_visits_matching_one_visit_from_another_source(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        edited,
    ):
        """Test that two visits both match one stored visit from another source, and an edited one is counted for each."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        counts = self._service(
            db_session, user_with_patient, "ccda", _visit("c1", "2024-03-01")
        )
        assert counts.created == 1
        row = _encounters(db_session, patient_id)[0]
        if edited:
            self._hand_edit(client, headers, row, reason="Edited by hand")
        entries = [_visit("f1", "2024-03-01"), _visit("f2", "2024-03-01")]
        if edited:
            self._both(
                client,
                patient_id,
                headers,
                entries,
                self._pv(changed=2, edited=2),
                self._ex(skipped_edited=2),
            )
            db_session.expire_all()
            db_session.refresh(row)
            assert row.reason == "Edited by hand"
        else:
            self._both(
                client,
                patient_id,
                headers,
                entries,
                self._pv(duplicate=2),
                self._ex(skipped_duplicate=2),
            )
        assert len(_encounters(db_session, patient_id)) == 1
        assert {
            (p.source, p.external_id)
            for p in self._visit_provenance(db_session, patient_id)
        } == {("ccda", "c1")}

    def test_a_visit_skipped_as_edited_leaves_the_stored_visit_without_an_id(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a visit skipped as edited does not give the stored visit its id, so a later visit with another id matches it too."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        self._execute(
            client, patient_id, headers, _visits_bundle(self._idless("2024-03-01"))
        )
        row = _encounters(db_session, patient_id)[0]
        self._hand_edit(client, headers, row, reason="Edited by hand")
        body = self._execute(
            client, patient_id, headers, _visits_bundle(_visit("v1", "2024-03-01"))
        )
        assert body["counts"]["encounter"] == self._ex(skipped_edited=1)
        assert self._provenance_external_id(db_session, row) is None
        self._both(
            client,
            patient_id,
            headers,
            [_visit("v2", "2024-03-01")],
            self._pv(changed=1, edited=1),
            self._ex(skipped_edited=1),
        )
        assert len(_encounters(db_session, patient_id)) == 1
        assert self._ids(db_session, patient_id) == {None}
        db_session.expire_all()
        db_session.refresh(row)
        assert row.reason == "Edited by hand"

    def test_an_id_less_visit_takes_a_deleted_visit_ahead_of_a_live_one(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that an id-less visit matches the first stored visit with its content, here a deleted one, before a live one."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(_visit("v9", "2024-03-01", reasons=("Fever",))),
        )
        body = self._execute(
            client, patient_id, headers, _visits_bundle(self._idless("2024-03-01"))
        )
        assert body["counts"]["encounter"] == self._ex(created=1)
        body = self._execute(
            client, patient_id, headers, _visits_bundle(_visit("v9", "2024-03-01"))
        )
        assert body["counts"]["encounter"] == self._ex(updated=1)
        live_id = self._id_map(db_session, patient_id)[None]
        self._delete_visit(db_session, patient_id, "fhir", "v9")
        self._both(
            client,
            patient_id,
            headers,
            [self._idless("2024-03-01")],
            self._pv(new=1),
            self._ex(created=1),
        )
        rows = _encounters(db_session, patient_id)
        assert len(rows) == 2
        assert live_id in {r.id for r in rows}
        provenance = self._visit_provenance(db_session, patient_id)
        assert len(provenance) == 2
        assert all(p.external_id is None for p in provenance)

    def test_ccda_visits_are_separated_only_by_real_identifiers(
        self,
        db_session: Session,
        user_with_patient,
    ):
        """Test that a C-CDA visit counts as having an id only with an identifier of its own."""
        a = _visit("a", "2024-03-01")
        b = _visit("b", "2024-03-01")
        a["resource"]["identifier"] = [{"system": "urn:x", "value": "A"}]
        b["resource"]["identifier"] = [{"system": "urn:x", "value": "B"}]
        counts = self._service(db_session, user_with_patient, "ccda", a, b)
        assert counts.created == 2
        counts = self._service(
            db_session,
            user_with_patient,
            "ccda",
            _visit("c", "2024-03-02"),
            _visit("d", "2024-03-02"),
            real_ids=False,
        )
        assert counts.created == 1
        assert counts.skipped_duplicate == 1

    def test_ccda_visits_sharing_one_identifier_are_added_again_when_moved(
        self,
        db_session: Session,
        user_with_patient,
    ):
        """Test that visits sharing one C-CDA id can be added again when a later export moves one to a new place."""
        patient_id = user_with_patient["patient"].id
        same = [{"system": "urn:x", "value": "SAME"}]

        def entry(visit_id, **kwargs):
            visit = _visit(visit_id, "2024-03-01", **kwargs)
            visit["resource"]["identifier"] = same
            return visit

        first = entry("enc-own")
        counts = self._service(
            db_session,
            user_with_patient,
            "ccda",
            first,
            entry("enc-at-2", reasons=("Fever",)),
        )
        assert counts.created == 2
        counts = self._service(
            db_session,
            user_with_patient,
            "ccda",
            first,
            entry("enc-at-3", reasons=("Fever",)),
        )
        assert (counts.created, counts.skipped_duplicate) == (1, 1)
        assert len(_encounters(db_session, patient_id)) == 3
        assert self._ids(db_session, patient_id) == {
            "enc-own",
            "enc-at-2",
            "enc-at-3",
        }
        counts = self._service(
            db_session,
            user_with_patient,
            "ccda",
            first,
            entry("enc-at-4", reasons=("Fever",)),
        )
        assert (counts.created, counts.skipped_duplicate) == (1, 1)
        assert len(_encounters(db_session, patient_id)) == 4
        assert self._ids(db_session, patient_id) == {
            "enc-own",
            "enc-at-2",
            "enc-at-3",
            "enc-at-4",
        }

    def test_warnings_and_logs_carry_no_visit_text(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        caplog,
    ):
        """Test that warnings and log records name the visits by id and never quote their text."""
        patient_id = user_with_patient["patient"].id
        marker = "ZQXMARK"
        textual = {"text": f"{marker} text"}
        bare = {"coding": [{"code": marker}]}
        no_reason = _visit("plain", "2024-03-05", type_display=None, reasons=())
        no_reason["resource"]["type"] = [bare]
        no_reason["resource"]["reasonCode"] = [bare]
        text_only = _visit("textonly", "2024-03-06", type_display=None, reasons=())
        text_only["resource"]["type"] = [textual]
        text_only["resource"]["reasonCode"] = [textual]
        data = _visits_bundle(
            _visit(
                "long",
                "2024-03-01",
                type_display=f"{marker} " + "t" * 150,
                reasons=(f"{marker} reason",),
            ),
            no_reason,
            _visit(
                "gone",
                "2024-03-02",
                status="cancelled",
                type_display=f"{marker} type",
                reasons=(f"{marker} reason",),
            ),
            _visit(
                "later",
                "2999-01-01",
                type_display=f"{marker} type",
                reasons=(f"{marker} reason",),
            ),
            _visit(
                "past-plan",
                "2024-03-04",
                status="planned",
                type_display=f"{marker} type",
                reasons=(f"{marker} reason",),
            ),
            text_only,
            # 01:30 UTC on the 9th is the evening of the 8th in the facility zone
            _visit("tz", "2024-03-09T01:30:00Z", type_display=f"{marker} type"),
        )
        # The app's loggers sit under medical_records.app, held at the configured
        # level (WARNING in tests), so lowering the root alone would hide their DEBUG
        with caplog.at_level("DEBUG"), caplog.at_level(
            "DEBUG", logger="medical_records.app"
        ):
            preview = client.post(
                _preview_url(patient_id),
                files=_upload(data),
                headers=authenticated_headers,
            ).json()
            executed = self._execute(client, patient_id, authenticated_headers, data)
        for warnings in (preview["warnings"], executed["warnings"]):
            assert warnings == [
                self.WARNINGS[0],
                "Encounter/long: visit type truncated to 100 characters",
                "Encounter/plain: no visit reason or type in the file, "
                "'Visit' is used",
            ]
            assert not [
                w
                for w in warnings
                if marker in w
                or any(
                    day in w
                    for day in ("2999", "2024-03-04", "2024-03-08", "2024-03-09")
                )
            ]
        assert executed["counts"]["encounter"]["created"] == 5
        # The marker text is stored, and still never reaches a warning or a log record
        row = {e.date: e for e in _encounters(db_session, patient_id)}[date(2024, 3, 6)]
        assert row.reason == f"{marker} text"
        assert row.visit_type == f"{marker} text"

        # Timing, thread and location attributes are numbers or paths that can
        # hold "2999" by chance; everything else, extras included, is searched
        skipped = {
            "created",
            "msecs",
            "relativeCreated",
            "thread",
            "process",
            "lineno",
            "pathname",
            "asctime",
        }

        def record_text(record) -> str:
            """The message and every other attribute written out, but the skipped ones."""
            values = [str(v) for k, v in vars(record).items() if k not in skipped]
            return " ".join([record.getMessage(), *values])

        assert not [
            record
            for record in caplog.records
            if marker in record_text(record)
            or "2999" in record_text(record)
            or "2024-03-04" in record_text(record)
            or "2024-03-08" in record_text(record)
            or "2024-03-09" in record_text(record)
        ]
        assert marker not in caplog.text

    def test_future_planned_visit_is_imported_and_past_one_left_out(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a planned visit in the future arrives as an upcoming visit and a past one does not."""
        patient_id = user_with_patient["patient"].id
        data = _visits_bundle(
            _visit("future", "2999-01-01", status="planned"),
            _visit("past", "2024-03-04", status="planned"),
        )
        preview = client.post(
            _preview_url(patient_id),
            files=_upload(data),
            headers=authenticated_headers,
        ).json()
        assert preview["counts"]["encounter"]["new"] == 1
        body = self._execute(client, patient_id, authenticated_headers, data)
        assert body["counts"]["encounter"]["created"] == 1
        for warnings in (preview["warnings"], body["warnings"]):
            assert warnings.count(self.WARNINGS[0]) == 1
        rows = _encounters(db_session, patient_id)
        assert [row.date for row in rows] == [date(2999, 1, 1)]
        assert rows[0].reminder_enabled is False

    def test_reschedule_with_same_id_updates_in_place(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a planned visit moved to a new date under the same id is updated, not added."""
        patient_id = user_with_patient["patient"].id
        first = self._execute(
            client,
            patient_id,
            authenticated_headers,
            _visits_bundle(_visit("appt", "2999-01-01", status="planned")),
        )
        assert first["counts"]["encounter"]["created"] == 1
        second = self._execute(
            client,
            patient_id,
            authenticated_headers,
            _visits_bundle(_visit("appt", "2999-02-01", status="planned")),
        )
        assert second["counts"]["encounter"]["updated"] == 1
        assert [e.date for e in _encounters(db_session, patient_id)] == [
            date(2999, 2, 1)
        ]

    def _post(self, client, url, headers, data, form=None):
        """Post a bundle with optional form fields; return the parsed body."""
        response = client.post(
            url, data=form or {}, files=_upload(data), headers=headers
        )
        assert response.status_code == 200, response.text
        return response.json()

    @staticmethod
    def _pv(new=0, duplicate=0, changed=0, edited=0):
        """The preview counts dict for visits."""
        return {
            "new": new,
            "duplicate": duplicate,
            "changed": changed,
            "edited": edited,
        }

    @staticmethod
    def _ex(created=0, updated=0, skipped_duplicate=0, skipped_edited=0):
        """The execute counts dict for visits."""
        return {
            "created": created,
            "updated": updated,
            "skipped_duplicate": skipped_duplicate,
            "skipped_edited": skipped_edited,
        }

    def _stored(self, db_session, row):
        """The visit's stored (date, visit_time), read fresh."""
        db_session.expire_all()
        db_session.refresh(row)
        return row.date, row.visit_time

    def _hand_edit(self, client, headers, row, **fields):
        """Change a visit in MediKeep through the API."""
        response = client.put(
            f"/api/v1/encounters/{row.id}", json=fields, headers=headers
        )
        assert response.status_code == 200, response.text

    def _visit_whose_time_was_kept(self, client, db_session, patient_id, headers):
        """Import a visit at 2999-01-01 09:00, then a date-only file for the same day that keeps the time."""
        row = self._timed_visit_with_offsets(
            client,
            db_session,
            patient_id,
            headers,
            "appt6",
            "2999-01-01T09:00:00-06:00",
            [60],
        )
        body = self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(_visit("appt6", "2999-01-01", status="planned")),
        )
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        assert self._stored(db_session, row) == (date(2999, 1, 1), clock_time(9, 0))
        return row

    def _timed_visit_with_offsets(
        self, client, db_session, patient_id, headers, visit_id, start, offsets
    ):
        """Import one planned visit at start, then give it reminder offsets; return the row."""
        self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(_visit(visit_id, start, status="planned")),
        )
        row = next(
            e
            for e in _encounters(db_session, patient_id)
            if e.date == date.fromisoformat(start[:10])
        )
        response = client.put(
            f"/api/v1/encounters/{row.id}",
            json={"reminder_enabled": True, "reminder_offsets": offsets},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return row

    def _assert_kept(self, client, headers, db_session, row, day, offsets):
        """The visit is on day at its kept 09:00 with its offsets, and the merged rules accept it."""
        db_session.expire_all()
        db_session.refresh(row)
        assert row.date == day
        assert row.visit_time == clock_time(9, 0)
        assert row.reminder_offsets == offsets
        check_offsets_fit_visit_time(row.visit_time, row.reminder_offsets)
        response = client.put(
            f"/api/v1/encounters/{row.id}",
            json={"reminder_offsets": [120]},
            headers=headers,
        )
        assert response.status_code == 200, response.text

    @pytest.mark.parametrize(
        "start, offsets, skip_edited",
        [
            ("2999-01-01", [60], "true"),
            ("2999-01-01T15:00:00", [60], "true"),
            ("2999-01-01T25:00:00-06:00", [60], "true"),
            ("2999-01-01", [60], "false"),
            ("2999-01-01", [1440], "true"),
            ("2999-01-01", None, "true"),
        ],
        ids=[
            "date-only",
            "no-offset",
            "unparseable-time",
            "skip-edited-off",
            "day-offset",
            "no-offsets",
        ],
    )
    def test_reimport_without_a_start_time_keeps_the_stored_time(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        start,
        offsets,
        skip_edited,
    ):
        """Test that a file with no storable start time keeps the stored time on the same date.

        Reminder settings are left as they are.
        """
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._timed_visit_with_offsets(
            client,
            db_session,
            patient_id,
            headers,
            "appt2",
            "2999-01-01T09:00:00-06:00",
            offsets,
        )
        assert row.visit_time == clock_time(9, 0)
        hash_before = _provenance_hash(db_session, row)
        data = _visits_bundle(_visit("appt2", start, status="planned"))
        form = {"skip_edited": skip_edited}

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }
        body = self._post(client, _execute_url(patient_id), headers, data, form=form)
        assert body["counts"]["encounter"] == {
            "created": 0,
            "updated": 0,
            "skipped_duplicate": 1,
            "skipped_edited": 0,
        }
        assert _provenance_hash(db_session, row) != hash_before
        assert not any("appt2" in w for w in preview["warnings"] + body["warnings"])
        self._assert_kept(client, headers, db_session, row, date(2999, 1, 1), offsets)
        # The next import of the same file finds nothing changed or edited
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }
        body = self._post(client, _execute_url(patient_id), headers, data, form=form)
        assert body["counts"]["encounter"]["skipped_duplicate"] == 1
        assert body["counts"]["encounter"]["updated"] == 0

    def test_reimport_dropping_only_the_time_keeps_the_stored_time(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that dropping only the time from a visit's start keeps the stored time on the same day."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._timed_visit_with_offsets(
            client,
            db_session,
            patient_id,
            headers,
            "appt2",
            "2999-01-01T09:00:00-06:00",
            [60],
        )
        assert row.visit_time == clock_time(9, 0)
        hash_before = _provenance_hash(db_session, row)
        data = _visits_bundle(_visit("appt2", "2999-01-01", status="planned"))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == {
            "created": 0,
            "updated": 0,
            "skipped_duplicate": 1,
            "skipped_edited": 0,
        }
        assert _provenance_hash(db_session, row) != hash_before
        self._assert_kept(client, headers, db_session, row, date(2999, 1, 1), [60])
        # The next import of the same file finds nothing changed or edited
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"]["skipped_duplicate"] == 1
        assert body["counts"]["encounter"]["updated"] == 0

    def test_a_date_only_file_after_a_shifted_conversion_clears_the_time(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that after a shifted conversion a date-only file clears the time; a timed file restores date and time.

        01:30 UTC on the 2nd is stored as the 1st at 19:30. A later file with the date-only
        2nd moves the visit to the 2nd and clears the time. When a later file gives the time
        again, the visit goes back to the 1st at 19:30, and the next import finds nothing
        changed.
        """
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(_visit("appt", "2999-01-02T01:30:00Z", status="planned")),
        )
        row = _encounters(db_session, patient_id)[0]
        assert (row.date, row.visit_time) == (date(2999, 1, 1), clock_time(19, 30))
        data = _visits_bundle(_visit("appt", "2999-01-02", status="planned"))

        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"]["updated"] == 1
        db_session.expire_all()
        db_session.refresh(row)
        assert (row.date, row.visit_time) == (date(2999, 1, 2), None)

        # The file gives the time again: the visit goes back to the converted date and time
        data = _visits_bundle(_visit("appt", "2999-01-02T01:30:00Z", status="planned"))
        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        db_session.expire_all()
        db_session.refresh(row)
        assert (row.date, row.visit_time) == (date(2999, 1, 1), clock_time(19, 30))
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)

    def test_a_date_only_file_for_another_day_clears_the_converted_time(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a date-only file for another day than the converted date clears the stored time."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        body = self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(_visit("v", "2026-03-01T01:30:00Z")),
        )
        assert body["counts"]["encounter"] == self._ex(created=1)
        row = _encounters(db_session, patient_id)[0]
        assert self._stored(db_session, row) == (date(2026, 2, 28), clock_time(19, 30))
        data = _visits_bundle(_visit("v", "2026-03-01"))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        assert self._stored(db_session, row) == (date(2026, 3, 1), None)
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)

    @pytest.mark.parametrize(
        "start, offsets, skip_edited, fires",
        [
            ("2999-01-02", [60], "true", []),
            ("2999-01-02T15:00:00", [60], "true", []),
            ("2999-01-02T25:00:00-06:00", [60], "true", []),
            ("2999-01-02", [60], "false", []),
            ("2999-01-02", [1440], "true", [1440]),
            ("2999-01-02", None, "true", []),
        ],
        ids=[
            "date-only",
            "no-offset",
            "unparseable-time",
            "skip-edited-off",
            "day-offset",
            "no-offsets",
        ],
    )
    def test_reimport_moving_the_date_without_a_start_time_clears_the_time(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        start,
        offsets,
        skip_edited,
        fires,
    ):
        """Test that a file with no storable start time for another date clears the time, not the reminders."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._timed_visit_with_offsets(
            client,
            db_session,
            patient_id,
            headers,
            "appt2",
            "2999-01-01T09:00:00-06:00",
            offsets,
        )
        assert row.visit_time == clock_time(9, 0)
        data = _visits_bundle(_visit("appt2", start, status="planned"))
        form = {"skip_edited": skip_edited}

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._post(client, _execute_url(patient_id), headers, data, form=form)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        for warning in preview["warnings"] + body["warnings"]:
            assert "appt2" not in warning
            assert "remind" not in warning.lower()
        db_session.expire_all()
        db_session.refresh(row)
        assert row.date == date(2999, 1, 2)
        assert row.visit_time is None
        assert row.reminder_enabled is True
        assert row.reminder_offsets == offsets
        fire_offsets = [
            o
            for o, _ in reminder_fire_times(
                row.date, row.visit_time, row.reminder_offsets
            )
        ]
        assert fire_offsets == fires
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)
        body = self._post(client, _execute_url(patient_id), headers, data, form=form)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        response = client.put(
            f"/api/v1/encounters/{row.id}",
            json={"reason": "Checked by hand"},
            headers=headers,
        )
        assert response.status_code == 200, response.text

    def test_a_moved_date_clears_a_time_added_by_hand(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a date-only file for another day clears a start time that was added in MediKeep."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row, _ = self._visit_with_user_added_time(
            client, db_session, patient_id, headers
        )
        data = _visits_bundle(_visit("appt3", "2999-03-02", status="planned"))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        assert self._stored(db_session, row) == (date(2999, 3, 2), None)
        assert row.reminder_offsets == [60]
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)

    def test_a_same_day_date_only_file_keeps_a_converted_time(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a date-only file for the converted date keeps the converted time."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        body = self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(_visit("v", "2026-03-01T01:30:00Z")),
        )
        assert body["counts"]["encounter"] == self._ex(created=1)
        row = _encounters(db_session, patient_id)[0]
        assert self._stored(db_session, row) == (date(2026, 2, 28), clock_time(19, 30))
        data = _visits_bundle(_visit("v", "2026-02-28", reasons=("Fever",)))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        assert self._stored(db_session, row) == (date(2026, 2, 28), clock_time(19, 30))
        assert row.reason == "Fever"

    def _visit_with_user_added_time(
        self, client, db_session, patient_id, headers, hand_time="09:00"
    ):
        """Import a date-only visit, then give it hand_time and [60] in MediKeep; return the row and hash."""
        self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(_visit("appt3", "2999-03-01", status="planned")),
        )
        row = _encounters(db_session, patient_id)[0]
        assert row.visit_time is None
        response = client.put(
            f"/api/v1/encounters/{row.id}",
            json={"visit_time": hand_time, "reminder_offsets": [60]},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return row, _provenance_hash(db_session, row)

    def _provenance_external_id(self, db_session, row):
        """The source id stored for an imported visit."""
        return (
            db_session.query(ImportProvenance.external_id)
            .filter(
                ImportProvenance.record_type == "encounter",
                ImportProvenance.record_id == row.id,
            )
            .scalar()
        )

    @pytest.mark.parametrize("skip_edited", ["true", "false"])
    def test_user_added_time_on_a_date_only_visit_is_kept(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        skip_edited,
    ):
        """Test that a time added in MediKeep is no edit and survives an unchanged date-only file."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row, hash_before = self._visit_with_user_added_time(
            client, db_session, patient_id, headers
        )
        data = _visits_bundle(_visit("appt3", "2999-03-01", status="planned"))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }
        body = self._post(
            client,
            _execute_url(patient_id),
            headers,
            data,
            form={"skip_edited": skip_edited},
        )
        counts = body["counts"]["encounter"]
        assert counts["skipped_duplicate"] == 1
        assert counts["updated"] == 0
        assert counts["created"] == 0
        self._assert_kept(client, headers, db_session, row, date(2999, 3, 1), [60])
        assert _provenance_hash(db_session, row) == hash_before
        assert len(_encounters(db_session, patient_id)) == 1

    @pytest.mark.parametrize("reimport_id", [None], ids=["no-id"])
    def test_content_matched_visit_keeps_a_user_added_time(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        reimport_id,
    ):
        """Test that a visit without an id, matched by content, keeps a time added in MediKeep."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row, hash_before = self._visit_with_user_added_time(
            client, db_session, patient_id, headers
        )
        entry = _visit(reimport_id or "unused", "2999-03-01", status="planned")
        if reimport_id is None:
            del entry["resource"]["id"]
        data = _visits_bundle(entry)

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }
        body = self._execute(client, patient_id, headers, data)
        counts = body["counts"]["encounter"]
        assert counts["skipped_duplicate"] == 1
        assert counts["created"] == 0
        assert counts["updated"] == 0
        self._assert_kept(client, headers, db_session, row, date(2999, 3, 1), [60])
        assert _provenance_hash(db_session, row) == hash_before
        # A file with no id leaves the stored id
        assert self._provenance_external_id(db_session, row) == (reimport_id or "appt3")
        assert len(_encounters(db_session, patient_id)) == 1

    def test_file_change_updates_a_visit_with_a_user_added_time(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a real file change still applies to a visit whose time was added in MediKeep."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row, _hash = self._visit_with_user_added_time(
            client, db_session, patient_id, headers
        )
        data = _visits_bundle(
            _visit("appt3", "2999-03-01", status="planned", reasons=("Fever",))
        )

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 0,
            "changed": 1,
            "edited": 0,
        }
        body = self._execute(client, patient_id, headers, data)
        assert body["counts"]["encounter"]["updated"] == 1
        db_session.expire_all()
        db_session.refresh(row)
        assert row.reason == "Fever"
        self._assert_kept(client, headers, db_session, row, date(2999, 3, 1), [60])
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }

    def test_an_edit_elsewhere_still_counts_when_the_time_is_kept(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that ignoring a kept start time does not hide an edit to another column."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(
                _visit("appt4", "2999-01-04T09:00:00-06:00", status="planned")
            ),
        )
        row = _encounters(db_session, patient_id)[0]
        assert row.visit_time == clock_time(9, 0)
        response = client.put(
            f"/api/v1/encounters/{row.id}",
            json={"reason": "Edited by hand"},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        data = _visits_bundle(_visit("appt4", "2999-01-04", status="planned"))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 0,
            "changed": 1,
            "edited": 1,
        }
        body = self._execute(client, patient_id, headers, data)
        assert body["counts"]["encounter"]["skipped_edited"] == 1
        assert body["counts"]["encounter"]["updated"] == 0
        db_session.expire_all()
        db_session.refresh(row)
        assert row.reason == "Edited by hand"
        assert row.visit_time == clock_time(9, 0)

        body = self._post(
            client,
            _execute_url(patient_id),
            headers,
            data,
            form={"skip_edited": "false"},
        )
        assert body["counts"]["encounter"]["updated"] == 1
        db_session.expire_all()
        db_session.refresh(row)
        assert row.reason == "Cough"
        assert row.visit_time == clock_time(9, 0)
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }

    def test_a_start_time_in_the_file_replaces_the_stored_one(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a start time the file does give is written over the stored one."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._timed_visit_with_offsets(
            client,
            db_session,
            patient_id,
            headers,
            "appt5",
            "2999-01-01T09:00:00-06:00",
            [60],
        )
        data = _visits_bundle(
            _visit("appt5", "2999-01-01T10:00:00-06:00", status="planned")
        )
        body = self._execute(client, patient_id, headers, data)
        assert body["counts"]["encounter"]["updated"] == 1
        db_session.expire_all()
        db_session.refresh(row)
        assert row.visit_time == clock_time(10, 0)

    def test_a_file_giving_a_time_after_a_kept_time_applies_it(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a file moving the visit, with a time, applies after an import kept the time."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._visit_whose_time_was_kept(client, db_session, patient_id, headers)
        data = _visits_bundle(
            _visit("appt6", "2999-01-08T10:00:00-06:00", status="planned")
        )

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        assert self._stored(db_session, row) == (date(2999, 1, 8), clock_time(10, 0))
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)

    def test_a_kept_time_settles_when_the_file_gives_it_again(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a file giving back the kept time is a duplicate, and its time then counts as the file's."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._visit_whose_time_was_kept(client, db_session, patient_id, headers)
        data = _visits_bundle(
            _visit("appt6", "2999-01-01T09:00:00-06:00", status="planned")
        )

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(duplicate=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        assert self._stored(db_session, row) == (date(2999, 1, 1), clock_time(9, 0))
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)
        self._hand_edit(client, headers, row, visit_time="11:00")
        edited = self._post(client, _preview_url(patient_id), headers, data)
        assert edited["counts"]["encounter"] == self._pv(changed=1, edited=1)

    def test_alternating_files_with_and_without_the_time_are_duplicates(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that files giving the time and files without it, alternating, are duplicates and keep the time."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        timed = _visits_bundle(_visit("a", "2024-05-01T09:00:00-05:00"))
        dated = _visits_bundle(_visit("a", "2024-05-01"))
        kept = (date(2024, 5, 1), clock_time(9, 0))

        body = self._execute(client, patient_id, headers, timed)
        assert body["counts"]["encounter"] == self._ex(created=1)
        row = _encounters(db_session, patient_id)[0]
        assert self._stored(db_session, row) == kept
        h_timed = _provenance_hash(db_session, row)

        preview = self._post(client, _preview_url(patient_id), headers, dated)
        assert preview["counts"]["encounter"] == self._pv(duplicate=1)
        assert _provenance_hash(db_session, row) == h_timed
        body = self._execute(client, patient_id, headers, dated)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        h_dated = _provenance_hash(db_session, row)
        assert h_dated != h_timed
        assert self._stored(db_session, row) == kept

        preview = self._post(client, _preview_url(patient_id), headers, timed)
        assert preview["counts"]["encounter"] == self._pv(duplicate=1)
        assert _provenance_hash(db_session, row) == h_dated
        body = self._execute(client, patient_id, headers, timed)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        assert _provenance_hash(db_session, row) == h_timed
        assert self._stored(db_session, row) == kept

        body = self._execute(client, patient_id, headers, dated)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        assert self._stored(db_session, row) == kept

    def test_an_id_less_timed_copy_after_a_date_only_duplicate_is_a_second_visit(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a timed copy without an id, after a date-only duplicate kept the time, is a second visit."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        timed = _visits_bundle(_visit("v", "2024-05-01T09:00:00-05:00"))
        dated = _visits_bundle(_visit("v", "2024-05-01"))
        copy = _visits_bundle(self._idless("2024-05-01T09:00:00-05:00"))
        kept = (date(2024, 5, 1), clock_time(9, 0))

        body = self._execute(client, patient_id, headers, timed)
        assert body["counts"]["encounter"] == self._ex(created=1)
        row = _encounters(db_session, patient_id)[0]
        body = self._execute(client, patient_id, headers, dated)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        assert self._stored(db_session, row) == kept

        body = self._execute(client, patient_id, headers, copy)
        assert body["counts"]["encounter"] == self._ex(created=1)
        rows = _encounters(db_session, patient_id)
        assert len(rows) == 2
        assert self._ids(db_session, patient_id) == {"v", None}
        assert {self._stored(db_session, r) for r in rows} == {kept}

    def test_a_file_time_replaces_a_time_added_by_hand(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a time in the file replaces a time added in MediKeep to a date-only visit.

        The visit matches by id and the last file gave no time, so the hand time is no edit.
        An uploaded file can thus replace a hand-entered time without an edited flag; accepted.
        """
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row, _hash = self._visit_with_user_added_time(
            client, db_session, patient_id, headers, hand_time="14:00"
        )
        assert row.visit_time == clock_time(14, 0)
        data = _visits_bundle(
            _visit("appt3", "2999-03-01T09:00:00-06:00", status="planned")
        )

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        assert self._stored(db_session, row) == (date(2999, 3, 1), clock_time(9, 0))
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)

    def test_a_changed_file_time_still_counts_as_an_edit(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a hand change to a time the last file gave is an edit, and a new file time is skipped."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._timed_visit_with_offsets(
            client,
            db_session,
            patient_id,
            headers,
            "appt7",
            "2999-01-01T09:00:00-06:00",
            [60],
        )
        self._hand_edit(client, headers, row, visit_time="11:00")
        data = _visits_bundle(
            _visit("appt7", "2999-01-01T10:00:00-06:00", status="planned")
        )

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1, edited=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(skipped_edited=1)
        assert self._stored(db_session, row) == (date(2999, 1, 1), clock_time(11, 0))
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(changed=1, edited=1)

    def test_an_edit_elsewhere_still_counts_after_a_kept_time(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a hand-edited reason still counts as an edit once a kept time is stored."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._visit_whose_time_was_kept(client, db_session, patient_id, headers)
        self._hand_edit(client, headers, row, reason="Edited by hand")
        data = _visits_bundle(
            _visit("appt6", "2999-01-01T09:00:00-06:00", status="planned")
        )

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1, edited=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(skipped_edited=1)
        db_session.expire_all()
        db_session.refresh(row)
        assert row.reason == "Edited by hand"
        assert (row.date, row.visit_time) == (date(2999, 1, 1), clock_time(9, 0))
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(changed=1, edited=1)

    def test_a_hand_changed_time_after_a_kept_time_is_replaced(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test the accepted false 'unedited': a hand change after a dropped time is replaced.

        The last file written gave no time, so provenance cannot tell a hand change from
        the kept time. An uploaded file can replace the hand time without an edited flag.
        """
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._timed_visit_with_offsets(
            client,
            db_session,
            patient_id,
            headers,
            "appt8",
            "2999-01-01T09:00:00-06:00",
            [60],
        )
        dropped = _visits_bundle(_visit("appt8", "2999-01-01", status="planned"))
        body = self._post(client, _execute_url(patient_id), headers, dropped)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        self._hand_edit(client, headers, row, visit_time="11:00")
        assert self._stored(db_session, row) == (date(2999, 1, 1), clock_time(11, 0))
        data = _visits_bundle(
            _visit("appt8", "2999-01-01T09:00:00-06:00", status="planned")
        )

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        assert self._stored(db_session, row) == (date(2999, 1, 1), clock_time(9, 0))
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)

    def test_a_hand_changed_time_counts_as_an_edit_when_the_file_drops_it(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a hand change to a time the last file gave is an edit when the file now drops it."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._timed_visit_with_offsets(
            client,
            db_session,
            patient_id,
            headers,
            "appt9",
            "2999-01-01T09:00:00-06:00",
            [60],
        )
        self._hand_edit(client, headers, row, visit_time="11:00")
        data = _visits_bundle(_visit("appt9", "2999-01-01", status="planned"))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1, edited=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(skipped_edited=1)
        assert self._stored(db_session, row) == (date(2999, 1, 1), clock_time(11, 0))
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(changed=1, edited=1)

    def _visit_with_a_duration(self, client, db_session, patient_id, headers):
        """Import a finished visit on 2024-05-01 from 09:00 to 09:30 and return its row."""
        body = self._execute(
            client,
            patient_id,
            headers,
            _visits_bundle(
                _visit(
                    "d",
                    "2024-05-01T09:00:00-05:00",
                    end="2024-05-01T09:30:00-05:00",
                )
            ),
        )
        assert body["counts"]["encounter"] == self._ex(created=1)
        row = _encounters(db_session, patient_id)[0]
        assert self._stored_with_duration(db_session, row) == (
            date(2024, 5, 1),
            clock_time(9, 0),
            30,
        )
        return row

    def _stored_with_duration(self, db_session, row):
        """The visit's stored (date, visit_time, duration_minutes), read fresh."""
        db_session.expire_all()
        db_session.refresh(row)
        return row.date, row.visit_time, row.duration_minutes

    def test_a_file_without_a_duration_keeps_the_stored_one(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a file giving no duration keeps the stored duration and still applies its other changes."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._visit_with_a_duration(client, db_session, patient_id, headers)
        data = _visits_bundle(_visit("d", "2024-05-01", reasons=("Fever",)))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        assert self._stored_with_duration(db_session, row) == (
            date(2024, 5, 1),
            clock_time(9, 0),
            30,
        )
        assert row.reason == "Fever"
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)

    def test_a_file_dropping_only_the_end_keeps_the_duration_and_settles(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a file giving the start but no end is a duplicate and keeps the stored duration."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._visit_with_a_duration(client, db_session, patient_id, headers)
        data = _visits_bundle(_visit("d", "2024-05-01T09:00:00-05:00"))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(duplicate=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        assert self._stored_with_duration(db_session, row) == (
            date(2024, 5, 1),
            clock_time(9, 0),
            30,
        )
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)

    def test_a_moved_date_keeps_the_stored_duration(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a date-only file moving the visit clears the time and keeps the stored duration."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._visit_with_a_duration(client, db_session, patient_id, headers)
        data = _visits_bundle(_visit("d", "2024-05-02"))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        assert self._stored_with_duration(db_session, row) == (
            date(2024, 5, 2),
            None,
            30,
        )
        again = self._post(client, _preview_url(patient_id), headers, data)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)

    def test_a_hand_added_duration_is_no_edit_and_a_file_duration_replaces_it(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a duration added in MediKeep after a file without one is no edit and can be replaced."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        dated = _visits_bundle(_visit("h", "2024-05-01"))
        body = self._execute(client, patient_id, headers, dated)
        assert body["counts"]["encounter"] == self._ex(created=1)
        row = _encounters(db_session, patient_id)[0]
        self._hand_edit(client, headers, row, duration_minutes=45)

        preview = self._post(client, _preview_url(patient_id), headers, dated)
        assert preview["counts"]["encounter"] == self._pv(duplicate=1)
        body = self._execute(client, patient_id, headers, dated)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        assert self._stored_with_duration(db_session, row) == (
            date(2024, 5, 1),
            None,
            45,
        )

        timed = _visits_bundle(
            _visit(
                "h", "2024-05-01T09:00:00-05:00", end="2024-05-01T09:30:00-05:00"
            )
        )
        preview = self._post(client, _preview_url(patient_id), headers, timed)
        assert preview["counts"]["encounter"] == self._pv(changed=1)
        body = self._execute(client, patient_id, headers, timed)
        assert body["counts"]["encounter"] == self._ex(updated=1)
        assert self._stored_with_duration(db_session, row) == (
            date(2024, 5, 1),
            clock_time(9, 0),
            30,
        )
        again = self._post(client, _preview_url(patient_id), headers, timed)
        assert again["counts"]["encounter"] == self._pv(duplicate=1)

    def test_a_kept_duration_settles_when_the_file_gives_it_again(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a file giving back the kept duration is a duplicate that refreshes the hash and keeps it."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._visit_with_a_duration(client, db_session, patient_id, headers)
        h_full = _provenance_hash(db_session, row)
        full = _visits_bundle(
            _visit("d", "2024-05-01T09:00:00-05:00", end="2024-05-01T09:30:00-05:00")
        )
        start_only = _visits_bundle(_visit("d", "2024-05-01T09:00:00-05:00"))

        body = self._execute(client, patient_id, headers, start_only)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        h_start_only = _provenance_hash(db_session, row)
        assert h_start_only != h_full

        preview = self._post(client, _preview_url(patient_id), headers, full)
        assert preview["counts"]["encounter"] == self._pv(duplicate=1)
        assert _provenance_hash(db_session, row) == h_start_only
        body = self._execute(client, patient_id, headers, full)
        assert body["counts"]["encounter"] == self._ex(skipped_duplicate=1)
        assert _provenance_hash(db_session, row) == h_full
        assert self._stored_with_duration(db_session, row) == (
            date(2024, 5, 1),
            clock_time(9, 0),
            30,
        )

        self._hand_edit(client, headers, row, duration_minutes=45)
        edited = self._post(client, _preview_url(patient_id), headers, full)
        assert edited["counts"]["encounter"] == self._pv(changed=1, edited=1)

    def test_a_hand_changed_duration_counts_as_an_edit_when_the_file_drops_it(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a hand change to a duration the last file gave is an edit when the file now drops it."""
        patient_id = user_with_patient["patient"].id
        headers = authenticated_headers
        row = self._visit_with_a_duration(client, db_session, patient_id, headers)
        self._hand_edit(client, headers, row, duration_minutes=45)
        data = _visits_bundle(_visit("d", "2024-05-01T09:00:00-05:00"))

        preview = self._post(client, _preview_url(patient_id), headers, data)
        assert preview["counts"]["encounter"] == self._pv(changed=1, edited=1)
        body = self._post(client, _execute_url(patient_id), headers, data)
        assert body["counts"]["encounter"] == self._ex(skipped_edited=1)
        assert self._stored_with_duration(db_session, row) == (
            date(2024, 5, 1),
            clock_time(9, 0),
            45,
        )

    def test_reimport_is_duplicate(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that importing the fixture twice creates nothing the second time."""
        patient_id = user_with_patient["patient"].id
        first = self._execute(client, patient_id, authenticated_headers)
        assert first["counts"]["encounter"]["created"] == 5
        second = self._execute(client, patient_id, authenticated_headers)
        assert second["counts"]["encounter"]["created"] == 0
        assert second["counts"]["encounter"]["skipped_duplicate"] == 5

    def test_local_edit_is_skipped(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a visit whose reason was edited in MediKeep is left alone."""
        patient_id = user_with_patient["patient"].id
        self._execute(client, patient_id, authenticated_headers)
        cough = next(
            e for e in _encounters(db_session, patient_id) if e.reason == "Cough"
        )
        cough.reason = "Edited by hand"
        db_session.commit()

        body = self._execute(client, patient_id, authenticated_headers)
        assert body["counts"]["encounter"]["skipped_edited"] == 1
        assert body["counts"]["encounter"]["created"] == 0
        db_session.refresh(cough)
        assert cough.reason == "Edited by hand"


def _lisinopril_concept() -> dict:
    return {
        "coding": [
            {
                "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                "code": "314076",
                "display": "Lisinopril 10 MG Oral Tablet",
            }
        ]
    }


def _medication_bundle(*resources: dict) -> bytes:
    """A bundle holding only the given resources."""
    return json.dumps(
        {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [{"resource": r} for r in resources],
        }
    ).encode()


class TestMedicationPrecedence:
    """Requests are dropped only for statements that are themselves imported."""

    def _import(self, client, patient_id, headers, *resources):
        response = client.post(
            _execute_url(patient_id),
            files=_upload(_medication_bundle(*resources)),
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return response.json()

    def test_malformed_statement_does_not_affect_requests(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a statement with a string medicationReference skips only itself."""
        patient_id = user_with_patient["patient"].id
        statement = {
            "resourceType": "MedicationStatement",
            "id": "ms-bad",
            "status": "active",
            "medicationReference": "Medication/1",
        }
        requests = [
            {
                "resourceType": "MedicationRequest",
                "id": f"mr-{i}",
                "status": "active",
                "intent": "order",
                "medicationCodeableConcept": {"text": name},
            }
            for i, name in enumerate(("Lisinopril", "Albuterol"))
        ]
        body = self._import(
            client, patient_id, authenticated_headers, statement, *requests
        )
        assert body["counts"]["medication"]["created"] == 2
        assert not any("MedicationRequest" in w for w in body["warnings"])
        assert {m.medication_name for m in _medications(db_session, patient_id)} == {
            "Lisinopril",
            "Albuterol",
        }

    def test_request_with_string_dosage_is_still_mapped(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a string in dosageInstruction gives an empty dosage, not a skip."""
        patient_id = user_with_patient["patient"].id
        statement = {
            "resourceType": "MedicationStatement",
            "id": "ms-1",
            "status": "active",
            "medicationCodeableConcept": {"text": "Albuterol"},
            "effectivePeriod": {"start": "2020-01-01"},
        }
        request = {
            "resourceType": "MedicationRequest",
            "id": "mr-1",
            "status": "active",
            "intent": "order",
            "medicationCodeableConcept": {"text": "Lisinopril"},
            "dosageInstruction": ["take one daily"],
        }
        body = self._import(
            client, patient_id, authenticated_headers, statement, request
        )
        assert body["counts"]["medication"]["created"] == 2
        assert not any("could not be mapped" in w for w in body["warnings"])

    def test_text_statement_covers_coded_request_for_the_same_drug(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that one side having RxNorm and the other only a name still dedupes."""
        patient_id = user_with_patient["patient"].id
        medication = {
            "resourceType": "Medication",
            "id": "lisinopril",
            "code": _lisinopril_concept(),
        }
        statement = {
            "resourceType": "MedicationStatement",
            "id": "ms-1",
            "status": "active",
            "medicationCodeableConcept": {"text": "Lisinopril 10 MG Oral Tablet"},
        }
        request = {
            "resourceType": "MedicationRequest",
            "id": "mr-1",
            "status": "active",
            "intent": "order",
            "medicationReference": {"reference": "Medication/lisinopril"},
            "dosageInstruction": [{"text": "Take 1 tablet daily"}],
        }
        body = self._import(
            client, patient_id, authenticated_headers, medication, statement, request
        )
        assert body["counts"]["medication"]["created"] == 1
        assert len(_medications(db_session, patient_id)) == 1

    def test_statement_failing_validation_does_not_cover_a_request(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a statement the import rejects leaves the request in."""
        patient_id = user_with_patient["patient"].id
        statement = {
            "resourceType": "MedicationStatement",
            "id": "ms-1",
            "status": "active",
            "medicationCodeableConcept": {
                "coding": [
                    {
                        "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                        "code": "314076",
                        "display": "L",
                    }
                ]
            },
        }
        request = {
            "resourceType": "MedicationRequest",
            "id": "mr-1",
            "status": "active",
            "intent": "order",
            "medicationCodeableConcept": _lisinopril_concept(),
        }
        body = self._import(
            client, patient_id, authenticated_headers, statement, request
        )
        assert body["counts"]["medication"]["created"] == 1
        assert [m.medication_name for m in _medications(db_session, patient_id)] == [
            "Lisinopril 10 MG Oral Tablet"
        ]


class TestHashOfValidatedData:
    """The incoming hash is taken from the values that are written."""

    def test_value_changed_by_the_schema_is_not_a_local_edit(
        self,
        client: TestClient,
        user_with_patient,
        authenticated_headers,
        monkeypatch,
    ):
        """Test that a re-import after a schema rewrote a hashed value is a duplicate."""
        from pydantic import field_validator

        from app.schemas.medication import MedicationCreate

        class ExpandingCreate(MedicationCreate):
            @field_validator("dosage")
            @classmethod
            def expand(cls, v):
                return v.replace(" tab", " tablet") if v else v

        mapper = resource_mapper_registry.get_mapper("MedicationStatement")
        monkeypatch.setattr(mapper, "CREATE_SCHEMA", ExpandingCreate)
        patient_id = user_with_patient["patient"].id
        data = _medication_bundle(
            {
                "resourceType": "MedicationStatement",
                "id": "ms-1",
                "status": "active",
                "medicationCodeableConcept": {"text": "Lisinopril"},
                "dosage": [{"text": "1 tab"}],
            }
        )
        client.post(
            _execute_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        preview = client.post(
            _preview_url(patient_id), files=_upload(data), headers=authenticated_headers
        ).json()
        assert preview["counts"]["medication"] == {
            "new": 0,
            "duplicate": 1,
            "changed": 0,
            "edited": 0,
        }


def _snomed(code: str) -> dict:
    return {"coding": [{"system": f.SNOMED, "code": code}]}


def _status_concept(code: str) -> dict:
    return {"coding": [{"code": code}]}


class TestSkipWarnings:
    """Each resource a mapper skips gives its warning, or none, through the service."""

    NO_KNOWN_ALLERGIES = "Allergies: file states no known allergies"
    NO_KNOWN_MEDICATIONS = "Medications: file states no known medications"
    PEANUT = {"text": "Peanut"}

    def _warnings(self, db_session, user_with_patient, *resources):
        result = HealthRecordImportService(db_session).preview(
            json.loads(_medication_bundle(*resources)),
            user_with_patient["patient"],
            "fhir_bundle",
            "fhir_bundle",
        )
        assert result.counts == {}
        assert result.total_resources == len(resources)
        return result.warnings

    def _allergy(self, code, verification=None, clinical=None, **fields):
        resource = {"resourceType": "AllergyIntolerance", "id": "a1", **fields}
        if code is not None:
            resource["code"] = code
        if verification:
            resource["verificationStatus"] = _status_concept(verification)
        if clinical:
            resource["clinicalStatus"] = _status_concept(clinical)
        return resource

    def _statement(self, status, concept=None, **fields):
        resource = {"resourceType": "MedicationStatement", "id": "ms1", **fields}
        if status is not None:
            resource["status"] = status
        if concept is not None:
            resource["medicationCodeableConcept"] = concept
        return resource

    def test_allergy_skips_that_warn(self, db_session: Session, user_with_patient):
        """Test the warning of each no-allergy statement that is still current."""
        cases = [
            (self._allergy(_snomed("716186003")), self.NO_KNOWN_ALLERGIES),
            (
                self._allergy(_snomed("429625007"), "confirmed", "active"),
                "Allergies: file states no known food allergies",
            ),
            (self._allergy(_snomed("419199007"), "refuted"), self.NO_KNOWN_ALLERGIES),
            (
                self._allergy(_snomed("416098002"), "refuted", "active"),
                "Allergies: file states no known drug allergies",
            ),
        ]
        for resource, warning in cases:
            assert self._warnings(db_session, user_with_patient, resource) == [
                warning
            ], resource

    def test_allergy_skips_that_are_silent(
        self, db_session: Session, user_with_patient
    ):
        """Test that withdrawn, refuted, outdated and unnamed allergies give no warning."""
        cases = [
            self._allergy(self.PEANUT, "entered-in-error"),
            self._allergy(_snomed("716186003"), "entered-in-error"),
            self._allergy(_snomed("419199007"), "entered-in-error"),
            self._allergy(self.PEANUT, "refuted"),
            self._allergy(None, "refuted"),
            self._allergy(_snomed("716186003"), "refuted"),
            self._allergy(_snomed("419199007"), "refuted", "inactive"),
            self._allergy(_snomed("419199007"), "refuted", "resolved"),
            self._allergy(_snomed("716186003"), None, "inactive"),
            self._allergy(_snomed("716186003"), "confirmed", "resolved"),
            self._allergy(None),
            self._allergy({"coding": [{"system": f.SNOMED}]}, "confirmed", "active"),
        ]
        for resource in cases:
            assert (
                self._warnings(db_session, user_with_patient, resource) == []
            ), resource

    def test_medication_skips_that_warn(self, db_session: Session, user_with_patient):
        """Test the warning of a do-not-give order and of each no-medication statement."""
        not_to_give = "Skipped {}: an order not to give the medication"
        referenced = self._statement(
            "not-taken", medicationReference={"reference": "Medication/m1"}
        )
        medication = {
            "resourceType": "Medication",
            "id": "m1",
            "code": _snomed("410942007"),
        }
        cases = [
            (
                [
                    {
                        "resourceType": "MedicationRequest",
                        "id": "mr1",
                        "status": "active",
                        "doNotPerform": True,
                        "medicationCodeableConcept": {"text": "Aspirin"},
                    }
                ],
                not_to_give.format("MedicationRequest/mr1"),
            ),
            (
                [{"resourceType": "MedicationStatement", "doNotPerform": True}],
                not_to_give.format("MedicationStatement/?"),
            ),
            (
                [self._statement("not-taken", _snomed("410942007"), doNotPerform=True)],
                not_to_give.format("MedicationStatement/ms1"),
            ),
            (
                [self._statement("not-taken", _snomed("410942007"))],
                self.NO_KNOWN_MEDICATIONS,
            ),
            ([referenced, medication], self.NO_KNOWN_MEDICATIONS),
            (
                [self._statement("active", _snomed("787481004"))],
                self.NO_KNOWN_MEDICATIONS,
            ),
            (
                [self._statement(None, _snomed("787481004"))],
                self.NO_KNOWN_MEDICATIONS,
            ),
        ]
        for resources, warning in cases:
            assert self._warnings(db_session, user_with_patient, *resources) == [
                warning
            ], resources

    def test_medication_skips_that_are_silent(
        self, db_session: Session, user_with_patient
    ):
        """Test that withdrawn, double-negative and unnamed medications give no warning."""
        cases = [
            self._statement("entered-in-error", {"text": "Aspirin"}),
            self._statement("cancelled", {"text": "Aspirin"}, doNotPerform=True),
            self._statement("entered-in-error", _snomed("410942007")),
            self._statement("cancelled", _snomed("787481004")),
            self._statement("not-taken", _snomed("787481004")),
            self._statement("active"),
            self._statement(
                "active", medicationReference={"reference": "Medication/absent"}
            ),
            {
                "resourceType": "MedicationRequest",
                "id": "mr1",
                "status": "cancelled",
                "doNotPerform": True,
                "medicationCodeableConcept": _snomed("410942007"),
            },
        ]
        for resource in cases:
            assert (
                self._warnings(db_session, user_with_patient, resource) == []
            ), resource

    def test_condition_skips_are_silent(self, db_session: Session, user_with_patient):
        """Test that refuted, withdrawn and unnamed conditions give no warning."""
        cases = [
            {
                "resourceType": "Condition",
                "id": "c1",
                "code": {"text": "Asthma"},
                "verificationStatus": _status_concept(verification),
            }
            for verification in ("refuted", "entered-in-error")
        ]
        cases.append({"resourceType": "Condition", "id": "c2"})
        for resource in cases:
            assert (
                self._warnings(db_session, user_with_patient, resource) == []
            ), resource

    def test_each_skip_warning_is_given_once_in_file_order(
        self, db_session: Session, user_with_patient
    ):
        """Test that repeated reasons give one line each, where the first one stood."""
        warnings = self._warnings(
            db_session,
            user_with_patient,
            self._statement("not-taken", _snomed("410942007")),
            self._allergy(_snomed("716186003")),
            self._allergy(_snomed("419199007"), "refuted", id="a2"),
            self._allergy(_snomed("409137002"), id="a3"),
            self._statement("active", _snomed("787481004"), id="ms2"),
            self._statement("active", {"text": "Aspirin"}, doNotPerform=True, id="x"),
            self._statement("active", {"text": "Aspirin"}, doNotPerform=True, id="x"),
        )
        assert warnings == [
            self.NO_KNOWN_MEDICATIONS,
            self.NO_KNOWN_ALLERGIES,
            "Allergies: file states no known drug allergies",
            "Skipped MedicationStatement/x: an order not to give the medication",
        ]


class TestSharedMedicationIds:
    """A Medication id with differing copies in one bundle names no drug."""

    AMBIGUOUS = (
        "Skipped MedicationStatement/ms-b: the file has more than one Medication "
        "for its reference, with different content"
    )

    @staticmethod
    def _medication(name: str, **fields) -> dict:
        return {
            "resourceType": "Medication",
            "id": "med-1",
            "code": {"text": name},
            **fields,
        }

    @staticmethod
    def _statement(key: str, owner: str, **reference) -> dict:
        return {
            "resourceType": "MedicationStatement",
            "id": key,
            "status": "active",
            "subject": {"reference": f"Patient/{owner}"},
            "medicationReference": {"reference": "Medication/med-1", **reference},
        }

    def _execute(self, client, patient_id, headers, *entries):
        response = client.post(
            _execute_url(patient_id),
            files=_upload(_people_bundle(*entries)),
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return response.json()

    def _people(self, patient):
        return [
            _person_entry("a", "Alex", "1960-02-02"),
            _person_entry("b", patient.first_name, patient.birth_date.isoformat()),
        ]

    def test_other_persons_drug_is_not_imported(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that the selected patient's statement does not take the first copy of the id."""
        patient = user_with_patient["patient"]
        body = self._execute(
            client,
            patient.id,
            authenticated_headers,
            *self._people(patient),
            {"resource": self._medication("Lisinopril")},
            {"resource": self._statement("ms-a", "a")},
            {"resource": self._medication("Metformin")},
            {"resource": self._statement("ms-b", "b")},
        )
        assert body["counts"] == {}
        assert self.AMBIGUOUS in body["warnings"]
        assert _medications(db_session, patient.id) == []

    @pytest.mark.parametrize("subject", ["Patient/zz", "Patient/a"])
    def test_copy_left_out_with_another_person_still_counts(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        subject,
    ):
        """Test that a differing copy the patient filter drops keeps the id ambiguous."""
        patient = user_with_patient["patient"]
        data = _people_bundle(
            *self._people(patient),
            {"resource": self._medication("Metformin")},
            {
                "resource": self._medication(
                    "Lisinopril", subject={"reference": subject}
                )
            },
            {"resource": self._statement("ms-a", "a")},
            {"resource": self._statement("ms-b", "b")},
        )
        for url in (_preview_url(patient.id), _execute_url(patient.id)):
            response = client.post(
                url, files=_upload(data), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["counts"] == {}
            assert self.AMBIGUOUS in body["warnings"]
            assert any(w.startswith("Left out ") for w in body["warnings"])
        assert _medications(db_session, patient.id) == []
        assert _provenance(db_session, patient.id) == []

    def _at_url(self, patient, owner: str, *names: str) -> bytes:
        """A bundle whose statement ms-b refers to a fullUrl held only by the owner's Medications."""
        url = "urn:uuid:med-1"
        other = {"reference": f"Patient/{owner}"}
        return _people_bundle(
            *self._people(patient),
            *(
                {
                    "fullUrl": url,
                    "resource": {
                        **self._medication(name, subject=other),
                        "id": f"x{place}",
                    },
                }
                for place, name in enumerate(names)
            ),
            {"resource": self._medication("Third drug")},
            {"resource": self._statement("ms-b", "b", reference=url)},
        )

    @pytest.mark.parametrize(
        "names, warned",
        [(("Lisinopril", "Metformin"), True), (("Lisinopril",), False)],
    )
    def test_full_url_left_out_is_not_tried_by_id(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        names,
        warned,
    ):
        """Test that a reference to a fullUrl of entries left out does not take the Medication with that id."""
        patient = user_with_patient["patient"]
        data = self._at_url(patient, "a", *names)
        for url in (_preview_url(patient.id), _execute_url(patient.id)):
            response = client.post(
                url, files=_upload(data), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["counts"] == {}
            assert (self.AMBIGUOUS in body["warnings"]) is warned
            assert [w for w in body["warnings"] if "ms-b" in w] == (
                [self.AMBIGUOUS] if warned else []
            )
            assert any(w.startswith("Left out ") for w in body["warnings"])
        assert _medications(db_session, patient.id) == []
        assert _provenance(db_session, patient.id) == []

    def test_full_url_kept_is_imported(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that the same file names the drug when the Medication at the fullUrl is the patient's."""
        patient = user_with_patient["patient"]
        data = self._at_url(patient, "b", "Lisinopril")
        for url in (_preview_url(patient.id), _execute_url(patient.id)):
            response = client.post(
                url, files=_upload(data), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            counts = response.json()["counts"]["medication"]
            assert counts.get("new") == 1 or counts.get("created") == 1
        assert [m.medication_name for m in _medications(db_session, patient.id)] == [
            "Lisinopril"
        ]

    @pytest.mark.parametrize("medication_first", [True, False])
    def test_full_url_shared_with_another_type_is_imported(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        medication_first,
    ):
        """Test that an Organization at the fullUrl of the file's one Medication does not stop the import."""
        patient = user_with_patient["patient"]
        url = "urn:uuid:x"
        shared = [
            {"fullUrl": url, "resource": {**self._medication("DRUG"), "id": "x"}},
            {"fullUrl": url, "resource": {"resourceType": "Organization", "id": "x"}},
        ]
        data = _people_bundle(
            _person_entry("b", patient.first_name, patient.birth_date.isoformat()),
            *(shared if medication_first else reversed(shared)),
            {"resource": self._statement("ms-b", "b", reference=url)},
        )
        for target in (_preview_url(patient.id), _execute_url(patient.id)):
            response = client.post(
                target, files=_upload(data), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert not any("ms-b" in warning for warning in body["warnings"])
            counts = body["counts"]["medication"]
            assert counts.get("new") == 1 or counts.get("created") == 1
        assert [m.medication_name for m in _medications(db_session, patient.id)] == [
            "DRUG"
        ]

    def test_versioned_reference_is_imported_by_its_id(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that Medication/med-1/_history/2 does not take the drug of the Medication with id 2."""
        patient = user_with_patient["patient"]
        body = self._execute(
            client,
            patient.id,
            authenticated_headers,
            _person_entry("b", patient.first_name, patient.birth_date.isoformat()),
            {"resource": {**self._medication("Metformin"), "id": "2"}},
            {"resource": self._medication("Lisinopril")},
            {
                "resource": self._statement(
                    "ms-b", "b", reference="Medication/med-1/_history/2"
                )
            },
        )
        assert body["counts"]["medication"]["created"] == 1
        assert [m.medication_name for m in _medications(db_session, patient.id)] == [
            "Lisinopril"
        ]

    def _both(self, client, patient, headers, *entries):
        """The preview and execute bodies for a bundle of the patient and the entries."""
        data = _people_bundle(
            _person_entry("b", patient.first_name, patient.birth_date.isoformat()),
            *entries,
        )
        bodies = []
        for url in (_preview_url(patient.id), _execute_url(patient.id)):
            response = client.post(url, files=_upload(data), headers=headers)
            assert response.status_code == 200, response.text
            bodies.append(response.json())
        return bodies

    def _imported(self, db_session, patient, bodies, name):
        """Assert that preview and execute count one medication and the row has the name."""
        preview, executed = bodies
        assert preview["counts"]["medication"]["new"] == 1
        assert executed["counts"]["medication"]["created"] == 1
        for body in bodies:
            assert not any("ms-b" in warning for warning in body["warnings"])
        assert [m.medication_name for m in _medications(db_session, patient.id)] == [
            name
        ]
        assert len(_provenance(db_session, patient.id)) == 1

    def _not_imported(self, db_session, patient, bodies):
        """Assert that preview and execute count nothing, warn of nothing and store nothing."""
        for body in bodies:
            assert body["counts"] == {}
            assert not any("ms-b" in warning for warning in body["warnings"])
        assert _medications(db_session, patient.id) == []
        assert _provenance(db_session, patient.id) == []

    VERSIONED = (
        "Medication/med-1/_history/2",
        "https://x.example/fhir/Medication/med-1/_history/2",
    )

    @pytest.mark.parametrize("reference", VERSIONED)
    def test_other_version_is_not_imported(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        reference,
    ):
        """Test that a reference to version 2 does not take the drug of the Medication's version 3."""
        patient = user_with_patient["patient"]
        bodies = self._both(
            client,
            patient,
            authenticated_headers,
            {"resource": self._medication("Lisinopril", meta={"versionId": "3"})},
            {"resource": self._statement("ms-b", "b", reference=reference)},
        )
        self._not_imported(db_session, patient, bodies)

    def test_other_version_is_imported_under_the_display(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that the statement's own display names the drug when the version is another one."""
        patient = user_with_patient["patient"]
        bodies = self._both(
            client,
            patient,
            authenticated_headers,
            {"resource": self._medication("Lisinopril", meta={"versionId": "3"})},
            {
                "resource": self._statement(
                    "ms-b", "b", reference=self.VERSIONED[0], display="Metformin"
                )
            },
        )
        self._imported(db_session, patient, bodies, "Metformin")

    @pytest.mark.parametrize("reference", VERSIONED)
    @pytest.mark.parametrize("meta", [{"versionId": "2"}, {}, {"versionId": 3}])
    def test_same_or_no_version_is_imported(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        reference,
        meta,
    ):
        """Test that the Medication of the version named, or of no version, names the drug."""
        patient = user_with_patient["patient"]
        bodies = self._both(
            client,
            patient,
            authenticated_headers,
            {"resource": self._medication("Lisinopril", meta=meta)},
            {"resource": self._statement("ms-b", "b", reference=reference)},
        )
        self._imported(db_session, patient, bodies, "Lisinopril")

    def test_copy_of_the_version_is_imported(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that identical copies of versions 3 and 2 name the drug for a reference to version 2."""
        patient = user_with_patient["patient"]
        bodies = self._both(
            client,
            patient,
            authenticated_headers,
            {"resource": self._medication("Lisinopril", meta={"versionId": "3"})},
            {"resource": self._medication("Lisinopril", meta={"versionId": "2"})},
            {"resource": self._statement("ms-b", "b", reference=self.VERSIONED[0])},
        )
        self._imported(db_session, patient, bodies, "Lisinopril")

    def _holding(self, reference: str, **fields) -> dict:
        """Statement ms-b with a contained Medication med-1 named Aspirin."""
        statement = self._statement("ms-b", "b", reference=reference, **fields)
        statement["contained"] = [self._medication("Aspirin")]
        return statement

    @pytest.mark.parametrize(
        "reference",
        ["Medication/med-1", "urn:uuid:med-1", "Medication/med-1/_history/2"],
    )
    def test_reference_to_the_bundle_is_not_answered_by_a_contained_medication(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        reference,
    ):
        """Test that Medication/med-1 takes the bundle's med-1, not the contained one."""
        patient = user_with_patient["patient"]
        bodies = self._both(
            client,
            patient,
            authenticated_headers,
            {"resource": self._medication("Lisinopril")},
            {"resource": self._holding(reference)},
        )
        self._imported(db_session, patient, bodies, "Lisinopril")

    def test_fragment_reference_is_answered_by_the_contained_medication(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that #med-1 takes the contained med-1, not the bundle's."""
        patient = user_with_patient["patient"]
        bodies = self._both(
            client,
            patient,
            authenticated_headers,
            {"resource": self._medication("Lisinopril")},
            {"resource": self._holding("#med-1")},
        )
        self._imported(db_session, patient, bodies, "Aspirin")

    def test_fragment_reference_to_nothing_contained_is_not_imported(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that #x takes neither the bundle's Medication x nor the contained med-1."""
        patient = user_with_patient["patient"]
        bodies = self._both(
            client,
            patient,
            authenticated_headers,
            {"resource": {**self._medication("Lisinopril"), "id": "x"}},
            {"resource": self._holding("#x")},
        )
        self._not_imported(db_session, patient, bodies)

    def test_fragment_reference_to_nothing_contained_is_imported_under_the_display(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that the statement's own display names the drug when #x is not contained."""
        patient = user_with_patient["patient"]
        bodies = self._both(
            client,
            patient,
            authenticated_headers,
            {"resource": {**self._medication("Lisinopril"), "id": "x"}},
            {"resource": self._holding("#x", display="Metformin")},
        )
        self._imported(db_session, patient, bodies, "Metformin")

    def test_reference_display_is_imported(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that the statement's own display names the drug when the copies differ."""
        patient = user_with_patient["patient"]
        body = self._execute(
            client,
            patient.id,
            authenticated_headers,
            *self._people(patient),
            {"resource": self._medication("Lisinopril")},
            {"resource": self._medication("Metformin")},
            {"resource": self._statement("ms-b", "b", display="Metformin 500 mg")},
        )
        assert body["counts"]["medication"]["created"] == 1
        assert not any("ms-b" in warning for warning in body["warnings"])
        assert [m.medication_name for m in _medications(db_session, patient.id)] == [
            "Metformin 500 mg"
        ]

    def test_identical_copies_are_imported(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a Medication repeated with the same content still names the drug."""
        patient = user_with_patient["patient"]
        body = self._execute(
            client,
            patient.id,
            authenticated_headers,
            *self._people(patient),
            {"resource": self._medication("Metformin", meta={"source": "a"})},
            {"resource": self._medication("Metformin", meta={"source": "b"})},
            {"resource": self._statement("ms-b", "b")},
        )
        assert body["counts"]["medication"]["created"] == 1
        assert [m.medication_name for m in _medications(db_session, patient.id)] == [
            "Metformin"
        ]


class TestMalformedResources:
    """One badly formed resource never takes the rest of the file with it."""

    def test_many_skip_reasons_plan_in_linear_time(
        self, db_session: Session, user_with_patient
    ):
        """Test that skip warnings are deduplicated without rescanning the list."""
        count = 40000
        bundle = {
            "resourceType": "Bundle",
            "entry": [
                {
                    "resource": {
                        "resourceType": "MedicationRequest",
                        "id": f"r{i}",
                        "doNotPerform": True,
                    }
                }
                for i in range(count)
            ],
        }
        started = time.monotonic()
        result = HealthRecordImportService(db_session).preview(
            bundle, user_with_patient["patient"], "fhir_bundle", "fhir_bundle"
        )
        # Linear takes a fraction of a second; a scan per reason took about 7 s
        assert time.monotonic() - started < 10
        assert result.warnings[-1] == f"{count - 50} more warnings not shown"

    def test_unhashable_id_does_not_fail_the_import(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that list and object ids are imported without an external id."""
        patient_id = user_with_patient["patient"].id
        data = _medication_bundle(
            {
                "resourceType": "MedicationStatement",
                "id": ["x"],
                "status": "active",
                "medicationCodeableConcept": {"text": "Lisinopril"},
            },
            {
                "resourceType": "MedicationStatement",
                "id": {"a": 1},
                "status": "active",
                "medicationCodeableConcept": {"text": "Albuterol"},
            },
        )
        response = client.post(
            _execute_url(patient_id), files=_upload(data), headers=authenticated_headers
        )
        assert response.status_code == 200, response.text
        assert response.json()["counts"]["medication"]["created"] == 2

    def test_dropped_request_reports_no_warnings(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that a request covered by a statement adds nothing to the warnings."""
        patient_id = user_with_patient["patient"].id
        data = _medication_bundle(
            {
                "resourceType": "MedicationStatement",
                "id": "ms-1",
                "status": "active",
                "medicationCodeableConcept": _lisinopril_concept(),
            },
            {
                "resourceType": "MedicationRequest",
                "id": "mr-1",
                "status": "active",
                "intent": "order",
                "medicationCodeableConcept": _lisinopril_concept(),
                "dosageInstruction": [{"route": {"text": "Ophthalmic"}}],
            },
        )
        body = client.post(
            _preview_url(patient_id), files=_upload(data), headers=authenticated_headers
        ).json()
        assert body["counts"]["medication"]["new"] == 1
        assert not any("MedicationRequest" in w for w in body["warnings"])


# The C-CDA fixtures need the optional library; without it these tests are skipped
needs_library = pytest.mark.skipif(
    not ccda_available(), reason="healthrecord-bridge is not installed"
)


@needs_library
class TestCcdaFixture:
    """Test preview and execute on the MyChart-style C-CDA, as XML and as a zip."""

    # Resources the converter produces besides the Patient; the four mapped
    # types give 2 conditions, 1 allergy (the "no known food allergy" entry
    # maps to nothing), 2 medications and 2 visits
    TOTAL_RESOURCES = 25
    EXPECTED_NEW = {"condition": 2, "allergy": 1, "medication": 2, "encounter": 2}

    def test_preview_xml(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test counts, the file's patient and the converter's notes for the XML."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            files=_upload(MYCHART_CCD.read_bytes(), "DOC0001.XML"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["source"], body["format_key"]) == ("ccda", "ccda")
        assert body["total_resources"] == self.TOTAL_RESOURCES
        assert {k: v["new"] for k, v in body["counts"].items()} == self.EXPECTED_NEW
        assert body["unsupported"]["Observation"] == 9
        assert body["patient"] == {
            "full_name": "Ms. Jane Quinn Sampleton",
            "birth_date": "1984-07-22",
            "gender": "female",
        }
        assert any("Plan of Treatment" in w for w in body["warnings"])
        assert any("selected patient" in w for w in body["warnings"])
        assert "Allergies: file states no known food allergies" in body["warnings"]
        assert "Allergies: file states no known allergies" not in body["warnings"]

    def test_preview_zip_matches_xml(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that the MyChart zip previews the same as its XML."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            files=_upload(_xdm_zip(MYCHART_CCD.read_bytes()), "MyChart.zip"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["format_key"] == "ccda"
        assert body["total_resources"] == self.TOTAL_RESOURCES
        assert {k: v["new"] for k, v in body["counts"].items()} == self.EXPECTED_NEW

    def test_execute_then_reimport(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test rows and provenance from the zip, then duplicates from the XML."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _execute_url(patient_id),
            files=_upload(_xdm_zip(MYCHART_CCD.read_bytes()), "MyChart.zip"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        counts = response.json()["counts"]
        assert {k: v["created"] for k, v in counts.items()} == self.EXPECTED_NEW

        diagnoses = {c.diagnosis for c in _conditions(db_session, patient_id)}
        assert "Essential hypertension" in diagnoses
        assert {a.allergen for a in _allergies(db_session, patient_id)} == {
            "Penicillin G"
        }
        assert len(_medications(db_session, patient_id)) == 2
        provenance = _provenance(db_session, patient_id)
        assert len(provenance) == 7
        assert {p.source for p in provenance} == {"ccda"}
        assert len(_import_logs(db_session, patient_id)) == 1

        # The same document as bare XML carries the same ids, so nothing is created twice
        response = client.post(
            _execute_url(patient_id),
            files=_upload(MYCHART_CCD.read_bytes(), "DOC0001.XML"),
            headers=authenticated_headers,
        )
        counts = response.json()["counts"]
        assert {k: v["created"] for k, v in counts.items()} == {
            "condition": 0,
            "allergy": 0,
            "medication": 0,
            "encounter": 0,
        }
        assert {
            k: v["skipped_duplicate"] for k, v in counts.items()
        } == self.EXPECTED_NEW

    def _encounter_rows(self, db_session: Session, patient_id: int) -> dict:
        """The stored visits by date; the FHIR ids are derived UUIDs, so the date finds them."""
        rows = {e.date: e for e in _encounters(db_session, patient_id)}
        assert len(rows) == len(_encounters(db_session, patient_id))
        return rows

    def test_ccda_fixture_imports_its_encounters(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test the two visits of the fixture: ENC-5001 and ENC-5002, found by date."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _execute_url(patient_id),
            files=_upload(MYCHART_CCD.read_bytes(), "DOC0001.XML"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["counts"]["encounter"]["created"] == 2
        assert not any("Encounter" in w for w in body["warnings"])

        rows = self._encounter_rows(db_session, patient_id)
        assert set(rows) == {date(2024, 3, 1), date(2023, 11, 5)}
        office = rows[date(2024, 3, 1)]
        assert (
            office.visit_time,
            office.reason,
            office.visit_type,
            office.duration_minutes,
            office.notes,
        ) == (
            clock_time(9, 0),
            "Essential hypertension",
            "Office or other outpatient visit",
            30,
            None,
        )
        admission = rows[date(2023, 11, 5)]
        # The stay is over 600 minutes, so no duration
        assert (
            admission.visit_time,
            admission.reason,
            admission.visit_type,
            admission.duration_minutes,
            admission.notes,
        ) == (
            clock_time(9, 45),
            "Hospital admission",
            "Hospital admission",
            None,
            "Discharge: Discharged to home",
        )
        for row in rows.values():
            assert (row.location, row.priority, row.practitioner_id) == (
                None,
                None,
                None,
            )

    def test_clinician_and_place_text_is_not_written_when_codes_have_names(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that, when the visit's codes have names, the clinician and practice in its text are in no column."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _execute_url(patient_id),
            files=_upload(MYCHART_CCD.read_bytes(), "DOC0001.XML"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        office = self._encounter_rows(db_session, patient_id)[date(2024, 3, 1)]
        assert office.reason == "Essential hypertension"
        assert office.visit_type == "Office or other outpatient visit"
        for row in _encounters(db_session, patient_id):
            written = " ".join(
                str(getattr(row, column.name)) for column in Encounter.__table__.columns
            )
            assert "Clinician" not in written
            assert "Example Family Medicine" not in written
        assert not any(
            "Clinician" in w or "Example Family" in w
            for w in response.json()["warnings"]
        )

    def test_text_names_a_visit_whose_code_has_no_name(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a type, reason and discharge with text and no name are named by the text."""
        patient_id = user_with_patient["patient"].id
        xml = MYCHART_CCD.read_bytes()
        start, end = xml.index(b'extension="ENC-5001"'), xml.index(
            b'extension="ENC-5002"'
        )
        first = xml[start:end]
        # (a) the visit's code, with the translation that would supply a display
        code_start = first.index(b'<code code="99213"')
        code_end = first.index(b"</code>", code_start) + len(b"</code>")
        first = (
            first[:code_start]
            + b'<code nullFlavor="OTH"><originalText>'
            + b"Telehealth Visit</originalText></code>"
            + first[code_end:]
        )
        # (b) the reason observation's value
        reason = (
            b'<value xsi:type="CD" code="59621000" codeSystem="2.16.840.1.113883.6.96" '
            b'displayName="Essential hypertension"/>'
        )
        assert reason in first
        first = first.replace(
            reason,
            b'<value xsi:type="CD" nullFlavor="OTH"><originalText>Follow-up</originalText></value>',
        )
        # (c) a discharge disposition that is text only
        assert b"</effectiveTime>" in first
        first = first.replace(
            b"</effectiveTime>",
            b"</effectiveTime>"
            b'<sdtc:dischargeDispositionCode nullFlavor="OTH"><originalText>Home</originalText>'
            b"</sdtc:dischargeDispositionCode>",
            1,
        )
        xml = xml[:start] + first + xml[end:]

        response = client.post(
            _execute_url(patient_id),
            files=_upload(xml, "DOC0001.XML"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["counts"]["encounter"]["created"] == 2
        assert not [w for w in body["warnings"] if "no visit reason or type" in w]
        row = self._encounter_rows(db_session, patient_id)[date(2024, 3, 1)]
        assert row.reason == "Follow-up"
        assert row.visit_type == "Telehealth Visit"
        assert row.notes == "Discharge: Home"

    def test_narrative_text_is_stored_when_the_code_has_no_name(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test the accepted risk: a code with no name takes the narrative text its originalText points at."""
        patient_id = user_with_patient["patient"].id
        xml = MYCHART_CCD.read_bytes()
        item = re.search(rb'<item ID="enc1">(.*?)</item>', xml).group(1).decode()
        start, end = xml.index(b'extension="ENC-5001"'), xml.index(
            b'extension="ENC-5002"'
        )
        first = xml[start:end]
        code_start = first.index(b'<code code="99213"')
        code_end = first.index(b"</code>", code_start) + len(b"</code>")
        first = (
            first[:code_start]
            + b'<code code="99213" codeSystem="2.16.840.1.113883.6.12">'
            b'<originalText><reference value="#enc1"/></originalText></code>'
            + first[code_end:]
        )
        xml = xml[:start] + first + xml[end:]
        people = (db_session.query(Practitioner).count(), db_session.query(Practice).count())

        response = client.post(
            _execute_url(patient_id),
            files=_upload(xml, "DOC0001.XML"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["counts"]["encounter"]["created"] == 2
        row = self._encounter_rows(db_session, patient_id)[date(2024, 3, 1)]
        assert row.visit_type == item
        assert row.reason == "Essential hypertension"
        assert (row.practitioner_id, row.location) == (None, None)
        assert (
            db_session.query(Practitioner).count(),
            db_session.query(Practice).count(),
        ) == people
        assert not [w for w in body["warnings"] if item in w]

    def test_zip_with_two_patients_warns_for_each(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that documents for different patients in one zip each get a warning."""
        patient_id = user_with_patient["patient"].id
        jane = MYCHART_CCD.read_bytes()
        # The same birth date, so neither is left out
        robin = _other_person(jane, b"Robin", None, b"7654321")
        response = client.post(
            _preview_url(patient_id),
            files=_upload(_zip_of(jane, robin), "MyChart.zip"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        mismatches = [w for w in response.json()["warnings"] if "The file is for" in w]
        assert len(mismatches) == 2
        assert any("Robin" in w for w in mismatches)

    def test_zip_of_two_people_with_the_same_record_ids_is_rejected(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that documents of different people that reuse entry ids are refused, not merged."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1984, 7, 22)
        db_session.commit()
        jane = MYCHART_CCD.read_bytes()
        # Only the person differs; the entry ids are the fixture's own
        robin = (
            jane.replace(b"<given>Jane</given>", b"<given>Robin</given>")
            .replace(b'<birthTime value="19840722"/>', b'<birthTime value="19750101"/>')
            .replace(b'extension="E1234567"', b'extension="E7654321"')
            .replace(b'extension="MRN00042"', b'extension="MRN00043"')
            .replace(b'extension="CCD-2024-000042"', b'extension="CCD-2024-000043"')
        )
        for documents in ((jane, robin), (robin, jane)):
            for url in (_preview_url(patient.id), _execute_url(patient.id)):
                response = client.post(
                    url,
                    files=_upload(_zip_of(*documents), "MyChart.zip"),
                    headers=authenticated_headers,
                )
                assert response.status_code == 400, response.text
                assert SHARED_RECORD_IDS_MESSAGE in response.text
        assert _conditions(db_session, patient.id) == []
        assert _import_logs(db_session, patient.id) == []

    @pytest.mark.parametrize(
        "birth", [b'<birthTime value="1984"/>', b'<birthTime nullFlavor="UNK"/>']
    )
    def test_zip_reusing_record_ids_of_a_patient_without_a_full_birth_date_is_rejected(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        birth,
    ):
        """Test that another person's document cannot replace the records of a document that gives only the birth year, or none."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1984, 7, 22)
        db_session.commit()
        jane = MYCHART_CCD.read_bytes()
        # The selected patient under another Patient id, with the fixture's entry ids
        partial = (
            jane.replace(b'<birthTime value="19840722"/>', birth)
            .replace(b'extension="E1234567"', b'extension="E1111111"')
            .replace(b'extension="MRN00042"', b'extension="MRN00041"')
            .replace(b'extension="CCD-2024-000042"', b'extension="CCD-2024-000041"')
        )
        assert partial.count(birth) == 1
        # Born in the same year, so the year alone does not tell her from Jane
        robin = _with_own_content(
            jane.replace(b"<given>Jane</given>", b"<given>Robin</given>")
            .replace(b'<birthTime value="19840722"/>', b'<birthTime value="19840801"/>')
            .replace(b'extension="E1234567"', b'extension="E7654321"')
            .replace(b'extension="MRN00042"', b'extension="MRN00043"')
            .replace(b'extension="CCD-2024-000042"', b'extension="CCD-2024-000043"')
        )
        # Jane in full, so Robin would be left out after the merge
        full = _other_person(jane, b"Jane", None, b"2222222")
        for documents in permutations((partial, robin, full)):
            for url in (_preview_url(patient.id), _execute_url(patient.id)):
                response = client.post(
                    url,
                    files=_upload(_zip_of(*documents), "MyChart.zip"),
                    headers=authenticated_headers,
                )
                assert response.status_code == 400, response.text
                assert SHARED_RECORD_IDS_MESSAGE in response.text
        assert _stored_names(db_session, patient.id) == []
        assert _import_logs(db_session, patient.id) == []

    def test_zip_with_another_person_imports_only_the_selected_patient(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a second person's document in a zip is left out of preview and execute."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1984, 7, 22)
        db_session.commit()
        jane = MYCHART_CCD.read_bytes()
        # Her rows differ from Jane's, or the stored rows could not show whose they are
        robin = _with_own_content(
            _other_person(jane, b"Robin", b"19750101", b"7654321")
        )

        def post(url, data):
            response = client.post(
                url, files=_upload(data, "MyChart.zip"), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            return response.json()

        alone = post(_preview_url(patient.id), _zip_of(jane))
        assert alone["counts"]["condition"]["new"] > 0
        assert not any(w.startswith("Left out") for w in alone["warnings"])
        for documents in ((robin, jane), (jane, robin)):
            both = post(_preview_url(patient.id), _zip_of(*documents))
            assert both["counts"] == alone["counts"]
            assert both["unsupported"] == alone["unsupported"]
            assert both["total_resources"] == alone["total_resources"]
            assert both["patient"] == alone["patient"]
            left_out = [w for w in both["warnings"] if w.startswith("Left out")]
            # Every record of Robin's but the organization, which both documents share
            assert left_out == [
                f"Left out {alone['total_resources'] - 1} records for Ms. Robin Quinn "
                "Sampleton, whose birth date 1975-01-01 differs from the selected "
                "patient's 1984-07-22."
            ]
            assert not any("The file is for" in w for w in both["warnings"])

        done = post(_execute_url(patient.id), _zip_of(robin, jane))
        assert [w for w in done["warnings"] if w.startswith("Left out")] == left_out
        _assert_only_stored(db_session, patient.id, alone)
        assert {k: v["created"] for k, v in done["counts"].items()} == {
            k: v["new"] for k, v in alone["counts"].items()
        }

    def test_zip_with_a_person_known_only_by_birth_year_leaves_them_out(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a second person whose document gives only a birth year is left out."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1984, 7, 22)
        db_session.commit()
        jane = MYCHART_CCD.read_bytes()
        # Her rows differ from Jane's, or the stored rows could not show whose they are
        robin = _with_own_content(_other_person(jane, b"Robin", b"1975", b"7654321"))

        def post(url, data):
            response = client.post(
                url, files=_upload(data, "MyChart.zip"), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            return response.json()

        alone = post(_preview_url(patient.id), _zip_of(jane))
        expected = [
            f"Left out {alone['total_resources'] - 1} records for Ms. Robin Quinn "
            "Sampleton, whose birth date 1975 differs from the selected patient's "
            "1984-07-22."
        ]
        for documents in ((robin, jane), (jane, robin)):
            both = post(_preview_url(patient.id), _zip_of(*documents))
            assert both["counts"] == alone["counts"]
            assert both["patient"] == alone["patient"]
            assert [w for w in both["warnings"] if w.startswith("Left out")] == expected
            assert not any("The file is for" in w for w in both["warnings"])

        done = post(_execute_url(patient.id), _zip_of(robin, jane))
        assert [w for w in done["warnings"] if w.startswith("Left out")] == expected
        _assert_only_stored(db_session, patient.id, alone)
        assert {k: v["created"] for k, v in done["counts"].items()} == {
            k: v["new"] for k, v in alone["counts"].items()
        }

    def test_zip_with_a_less_exact_copy_of_the_patient_still_leaves_the_other_person_out(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a later document giving only the selected patient's birth year does not let a second person in."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1984, 7, 22)
        db_session.commit()
        jane = MYCHART_CCD.read_bytes()
        # The same Patient id in another document; later in the zip, so its copy is the one merged
        year_only = jane.replace(
            b'<birthTime value="19840722"/>', b'<birthTime value="1984"/>'
        ).replace(b'extension="CCD-2024-000042"', b'extension="CCD-2024-000043"')
        assert year_only.count(b'<birthTime value="1984"/>') == 1
        robin = _with_own_content(
            _other_person(jane, b"Robin", b"19750101", b"7654321")
        )
        data = _zip_of(jane, year_only, robin)

        def post(url, data):
            response = client.post(
                url, files=_upload(data, "MyChart.zip"), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            return response.json()

        alone = post(_preview_url(patient.id), _zip_of(jane))
        expected = [
            f"Left out {alone['total_resources'] - 1} records for Ms. Robin Quinn "
            "Sampleton, whose birth date 1975-01-01 differs from the selected "
            "patient's 1984-07-22."
        ]
        both = post(_preview_url(patient.id), data)
        assert both["counts"] == alone["counts"]
        assert both["patient"] == alone["patient"]
        assert [w for w in both["warnings"] if w.startswith("Left out")] == expected
        assert not any(w.startswith("The file") for w in both["warnings"])

        done = post(_execute_url(patient.id), data)
        assert [w for w in done["warnings"] if w.startswith("Left out")] == expected
        _assert_only_stored(db_session, patient.id, alone)
        assert {k: v["created"] for k, v in done["counts"].items()} == {
            k: v["new"] for k, v in alone["counts"].items()
        }

    def test_zip_of_one_person_under_two_patient_ids_is_imported(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that one person's documents that give the Patient different ids import as one file."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1984, 7, 22)
        db_session.commit()
        jane = MYCHART_CCD.read_bytes()
        # Swapping the two patientRole ids changes the Patient id the converter derives
        ids = (
            b'      <id root="1.2.840.114350.1.13.999.2.7.5.737384.14" extension="E1234567"/>\n',
            b'      <id root="1.2.840.114350.1.13.999.2.7.3.688884.100" extension="MRN00042"/>\n',
        )
        assert ids[0] + ids[1] in jane
        again = jane.replace(ids[0] + ids[1], ids[1] + ids[0]).replace(
            b'extension="CCD-2024-000042"', b'extension="CCD-2024-000043"'
        )

        def post(url, data):
            response = client.post(
                url, files=_upload(data, "MyChart.zip"), headers=authenticated_headers
            )
            assert response.status_code == 200, response.text
            return response.json()

        alone = post(_preview_url(patient.id), _zip_of(jane))
        both = post(_preview_url(patient.id), _zip_of(jane, again))
        assert both["counts"] == alone["counts"]
        assert both["patient"] == alone["patient"]
        assert not any(w.startswith(("Left out", "The file")) for w in both["warnings"])
        post(_execute_url(patient.id), _zip_of(jane, again))
        assert (
            len(_conditions(db_session, patient.id))
            == alone["counts"]["condition"]["new"]
        )

    def test_zip_with_two_people_under_one_patient_id_is_rejected(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that documents giving one Patient id two birth dates are refused, not merged."""
        patient = user_with_patient["patient"]
        patient.first_name, patient.last_name = "Jane", "Sampleton"
        patient.birth_date = date(1984, 7, 22)
        db_session.commit()
        jane = MYCHART_CCD.read_bytes()
        # Another person with her own entry ids and the fixture's patientRole ids
        robin = (
            _other_person(jane, b"Robin", b"19750101", b"7654321")
            .replace(b'extension="E7654321"', b'extension="E1234567"')
            .replace(b'extension="MRN7654321"', b'extension="MRN00042"')
        )
        for documents in ((jane, robin), (robin, jane)):
            for url in (_preview_url(patient.id), _execute_url(patient.id)):
                response = client.post(
                    url,
                    files=_upload(_zip_of(*documents), "MyChart.zip"),
                    headers=authenticated_headers,
                )
                assert response.status_code == 400, response.text
                assert PATIENT_ID_BIRTH_DATES_MESSAGE in response.text
        assert _conditions(db_session, patient.id) == []
        assert _import_logs(db_session, patient.id) == []

    def test_zip_of_other_people_only_is_rejected(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a zip of several people, none born on the selected patient's day, is refused."""
        patient_id = user_with_patient["patient"].id
        jane = MYCHART_CCD.read_bytes()
        data = _zip_of(jane, _other_person(jane, b"Robin", b"19750101", b"7654321"))
        for url in (_preview_url(patient_id), _execute_url(patient_id)):
            response = client.post(
                url, files=_upload(data, "MyChart.zip"), headers=authenticated_headers
            )
            assert response.status_code == 400, response.text
            assert NO_MATCHING_PATIENT_MESSAGE in response.text
        assert _conditions(db_session, patient_id) == []
        assert _import_logs(db_session, patient_id) == []

    def test_zip_over_member_cap(
        self, client: TestClient, user_with_patient, authenticated_headers, monkeypatch
    ):
        """Test that a zip with too many entries is rejected."""
        monkeypatch.setattr(upload, "MAX_ZIP_MEMBERS", 2)
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            data={"format_key": "ccda"},
            files=_upload(_xdm_zip(MYCHART_CCD.read_bytes(), members=3), "MyChart.zip"),
            headers=authenticated_headers,
        )
        assert response.status_code == 400
        assert "entries" in response.text

    def test_zip_over_member_cap_without_format_key(
        self, client: TestClient, user_with_patient, authenticated_headers, monkeypatch
    ):
        """Test that auto-detection reports the cap, not an unrecognized format."""
        monkeypatch.setattr(upload, "MAX_ZIP_MEMBERS", 2)
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            files=_upload(_xdm_zip(MYCHART_CCD.read_bytes(), members=3), "MyChart.zip"),
            headers=authenticated_headers,
        )
        assert response.status_code == 400
        assert "over the 2 limit" in response.text
        assert "Could not recognize" not in response.text

    def test_zip_without_documents_without_format_key(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that auto-detection says the zip holds no C-CDA, not that the format is unknown."""
        patient_id = user_with_patient["patient"].id
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("IHE_XDM/SUBSET01/METADATA.XML", "<x/>")
            zf.writestr("README.TXT", "stub")
        for url in (_preview_url(patient_id), _execute_url(patient_id)):
            for form in ({}, {"format_key": "ccda"}):
                response = client.post(
                    url,
                    data=form,
                    files=_upload(buf.getvalue(), "MyChart.zip"),
                    headers=authenticated_headers,
                )
                assert response.status_code == 400
                assert "The zip file contains no C-CDA documents" in response.text
                assert "Could not recognize" not in response.text

    def test_damaged_zip_without_format_key(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test that auto-detection says a damaged zip is not a valid archive."""
        patient_id = user_with_patient["patient"].id
        whole = _xdm_zip(MYCHART_CCD.read_bytes())
        for data in (b"not a zip", b"PK\x03\x04 not really", whole[: len(whole) // 2]):
            response = client.post(
                _preview_url(patient_id),
                files=_upload(data, "MyChart.zip"),
                headers=authenticated_headers,
            )
            assert response.status_code == 400
            assert "File is not a valid zip archive" in response.text

    def test_zip_is_read_once_without_format_key(
        self, client: TestClient, user_with_patient, authenticated_headers, monkeypatch
    ):
        """Test that auto-detection does not inflate the archive a second time."""
        reads = []
        read = ccda_importer.iter_zip_members

        def counted(data, suffixes):
            reads.append(len(data))
            return read(data, suffixes)

        monkeypatch.setattr(ccda_importer, "iter_zip_members", counted)
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            files=_upload(_xdm_zip(MYCHART_CCD.read_bytes()), "MyChart.zip"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["format_key"] == "ccda"
        assert len(reads) == 1

    @staticmethod
    def _without_office_visit_id(xml: bytes) -> bytes:
        """The fixture without the id of its first visit entry."""
        tag = b'<id root="1.2.840.114350.1.13.999.2.7.3.698084.8" extension="ENC-5001"/>'
        assert xml.count(tag) == 1
        return xml.replace(tag, b"")

    @staticmethod
    def _as_another_export(xml: bytes) -> bytes:
        """The document under another document id, as a later export has."""
        old = b'extension="CCD-2024-000042"'
        assert xml.count(old) == 1
        return xml.replace(old, b'extension="CCD-2024-000043"')

    def test_a_visit_without_its_own_id_is_one_visit_across_exports(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that a visit entry with no id of its own stays one visit when the export changes its made-up id."""
        patient_id = user_with_patient["patient"].id
        doc1 = self._without_office_visit_id(MYCHART_CCD.read_bytes())
        doc2 = self._as_another_export(doc1)

        def post(url, data):
            response = client.post(
                url,
                files=_upload(data, "DOC0001.XML"),
                headers=authenticated_headers,
            )
            assert response.status_code == 200, response.text
            return response.json()

        assert post(_execute_url(patient_id), doc1)["counts"]["encounter"][
            "created"
        ] == 2
        assert post(_preview_url(patient_id), doc2)["counts"]["encounter"] == {
            "new": 0,
            "duplicate": 2,
            "changed": 0,
            "edited": 0,
        }
        counts = post(_execute_url(patient_id), doc2)["counts"]["encounter"]
        assert (counts["created"], counts["skipped_duplicate"]) == (0, 2)
        rows = {e.date: e for e in _encounters(db_session, patient_id)}
        assert len(rows) == 2
        stored = {
            p.record_id: p.external_id
            for p in _provenance(db_session, patient_id)
            if p.record_type == "encounter"
        }
        assert stored[rows[date(2024, 3, 1)].id] is None
        assert stored[rows[date(2023, 11, 5)].id] is not None

    def test_a_visit_without_its_own_id_is_one_visit_in_a_zip_of_two_exports(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test that two exports of one document in a zip give one visit for the entry with no id of its own."""
        patient_id = user_with_patient["patient"].id
        doc1 = self._without_office_visit_id(MYCHART_CCD.read_bytes())
        doc2 = self._as_another_export(doc1)
        response = client.post(
            _execute_url(patient_id),
            files=_upload(_zip_of(doc1, doc2), "MyChart.zip"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["counts"]["encounter"] == {
            "created": 2,
            "updated": 0,
            "skipped_duplicate": 1,
            "skipped_edited": 0,
        }
        assert len(_encounters(db_session, patient_id)) == 2


@needs_library
class TestEpicFixture:
    """Test preview and execute on the synthetic export in Epic's real layout."""

    # Resources the converter produces besides the Patient. The allergies
    # section holds one "no known allergies" entry, which the converter marks
    # refuted and the mapper drops with a warning, so there is no allergy section
    TOTAL_RESOURCES = 180
    EXPECTED_NEW = {"condition": 4, "medication": 5}

    def test_preview_xml(
        self, client: TestClient, user_with_patient, authenticated_headers
    ):
        """Test counts, the file's patient, unsupported types and converter notes."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _preview_url(patient_id),
            files=_upload(EPIC_CCD.read_bytes(), "DOC0001.XML"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["source"], body["format_key"]) == ("ccda", "ccda")
        assert body["total_resources"] == self.TOTAL_RESOURCES
        assert {k: v["new"] for k, v in body["counts"].items()} == self.EXPECTED_NEW
        assert "allergy" not in body["counts"]
        # Labs, vitals and social history are Observations; lab panels are DiagnosticReports
        assert body["unsupported"]["Observation"] == 151
        assert body["unsupported"]["DiagnosticReport"] == 11
        assert body["patient"] == {
            "full_name": "Alex Testperson",
            "birth_date": "1964-01-01",
            "gender": "other",
        }
        warnings = body["warnings"]
        assert (
            "The file's birth date 1964-01-01 differs from the selected "
            "patient's 1990-01-01."
        ) in warnings
        assert "Allergies: file states no known allergies" in warnings
        assert "Section 'Care Teams' is not converted yet (1 entry)" in warnings
        assert not [w for w in warnings if "(0 entries)" in w]
        assert "Results: 2 skipped (organizer has no codable observations)" in warnings

    def test_execute_then_reimport_as_zip(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
    ):
        """Test rows and provenance from the XML, then duplicates from the zip."""
        patient_id = user_with_patient["patient"].id
        response = client.post(
            _execute_url(patient_id),
            files=_upload(EPIC_CCD.read_bytes(), "DOC0001.XML"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        counts = response.json()["counts"]
        assert {k: v["created"] for k, v in counts.items()} == self.EXPECTED_NEW
        assert (
            "Allergies: file states no known allergies" in response.json()["warnings"]
        )

        conditions = {c.icd10_code: c for c in _conditions(db_session, patient_id)}
        assert set(conditions) == {"N18.1", "J32.9", "J18.9", "J11.1"}
        assert conditions["N18.1"].diagnosis == "Chronic kidney disease stage 1"
        assert conditions["N18.1"].snomed_code == "431855005"
        assert conditions["N18.1"].onset_date == date(2024, 1, 17)
        assert _allergies(db_session, patient_id) == []
        medications = {
            m.medication_name: m for m in _medications(db_session, patient_id)
        }
        assert len(medications) == 5
        losartan = medications["losartan potassium 50 MG Oral Tablet"]
        assert (losartan.dosage, losartan.frequency, losartan.route) == (
            "50 mg",
            "daily",
            "oral",
        )
        assert losartan.effective_period_start == date(2025, 3, 7)
        # Epic writes twice daily as period 0.5 d
        sertraline = medications["sertraline 50 MG Oral Tablet"]
        assert sertraline.frequency == "2 times per day"
        assert sertraline.notes == "Sig: Take 1 tablet by mouth twice daily."
        # No timing bounds; authoredOn is the order date, not the start of therapy
        levothyroxine = medications["levothyroxine sodium 0.1 MG Oral Tablet"]
        assert levothyroxine.effective_period_start is None
        assert (
            medications["atorvastatin 80 MG Oral Tablet"].effective_period_start is None
        )
        provenance = _provenance(db_session, patient_id)
        assert len(provenance) == 9
        assert {p.source for p in provenance} == {"ccda"}
        assert len(_import_logs(db_session, patient_id)) == 1

        # The same document inside a MyChart zip carries the same ids
        response = client.post(
            _execute_url(patient_id),
            files=_upload(_xdm_zip(EPIC_CCD.read_bytes()), "MyChart.zip"),
            headers=authenticated_headers,
        )
        assert response.status_code == 200, response.text
        counts = response.json()["counts"]
        assert {k: v["created"] for k, v in counts.items()} == {
            "condition": 0,
            "medication": 0,
        }
        assert {
            k: v["skipped_duplicate"] for k, v in counts.items()
        } == self.EXPECTED_NEW
        assert len(_provenance(db_session, patient_id)) == 9
