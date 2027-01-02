"""delete_ tools: who may delete, what a delete refuses, what it leaves, what it logs.

The first part runs one set of checks over every kind in KINDS, so each group of kinds
added later joins them. Then what a delete takes with it (links, references, local
files) and the inner rows that have a tool of their own.
"""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pytest

from app.core.config import settings
from app.mcp import audit as mcp_audit
from app.mcp import deletes as mcp_deletes
from app.mcp.deletes import DELETES_PER_HOUR, delete_limiter
from app.mcp.ids import encode_id
from app.mcp.link_pairs import LINKS
from app.mcp.registry import REGISTRY
from app.mcp.scopes import IMPLEMENTED_LEVELS, AccessLevel, catalog
from app.mcp.writes import write_limiter
from app.mcp.tools import TOOLS
from app.models.activity_log import ActionType, EntityType
from app.models.clinical import Symptom, SymptomOccurrence, Vitals
from app.models.family import FamilyCondition, FamilyMember
from app.models.labs import LabResultFile, LabTestComponent
from app.models.models import EntityFile, get_utc_now
from app.models.sharing import FamilyHistoryShare, Invitation
from app.services.generic_entity_file_service import FILE_ENTITY_SOURCES
from app.services.imaging_import_service import IMAGING_WRITE_LOCK
from app.services.imaging_storage import study_directory
from tests.row_lock_recorder import recorded_locks
from tests.mcp.conftest import call_tool, make_patient, tool_data, tool_error
from tests.mcp.factories import READ_EVERYTHING, make_records
from tests.mcp.test_write_tools import _agent_entries, _rpc, _tools
from tests.utils.user import create_test_user_with_patient

CHANGED_SINCE = "The record changed since you read it, so nothing was deleted."
KINDS = [
    "allergies",
    "blood_donations",
    "conditions",
    "emergency_contacts",
    "family_history",
    "imaging_studies",
    "immunizations",
    "injuries",
    "insurance",
    "lab_results",
    "medical_equipment",
    "medications",
    "procedures",
    "symptoms",
    "treatments",
    "visits",
    "vitals",
]
FULL = {kind: "delete" for kind in KINDS}
# The files the web app's delete of each kind cleans up, by their entity types
WEB_FILE_TYPES = {
    "allergies": ("allergy",),
    "conditions": ("condition",),
    "immunizations": ("immunization",),
    "injuries": ("injury",),
    "insurance": ("insurance",),
    "lab_results": ("lab-result",),
    "medical_equipment": ("medical-equipment",),
    "medications": ("medication",),
    "procedures": ("procedure",),
    "symptoms": ("symptom",),
    "treatments": ("treatment",),
    "visits": ("visit", "encounter"),
}
LINKED_KINDS = {kind for link in LINKS for kind in link.kinds}


def _not_found(kind: str) -> str:
    return f"{REGISTRY[kind].label} record could not be found or does not exist."


@pytest.fixture
def deleter(world):
    """(token, secret) with Full on the kinds here and read on everything else."""
    world.set_matrix({**READ_EVERYTHING, **FULL})
    return world.token_with(None, name="Deleter")


def _alone(world, *kinds):
    """(token, secret) that can read and delete these kinds and see nothing else."""
    world.set_matrix({"patient": "read", **{kind: "delete" for kind in kinds}})
    return world.token_with(None, name="Alone")


def _opaque(token, kind, row):
    return encode_id(token.id, kind, row.id)


def _read(world, secret, kind, opaque):
    return tool_data(
        world.client, secret, "get_record", {"category": kind, "id": opaque}
    )["record"]


def _delete(world, secret, kind, opaque, updated_at):
    return call_tool(
        world.client,
        secret,
        f"delete_{kind}",
        {"id": opaque, "updated_at": updated_at},
    )


def _deleted(world, token, kind, row):
    """Delete the row through the tool, reading it first as an agent would."""
    opaque = _opaque(token[0], kind, row)
    seen = _read(world, token[1], kind, opaque)["updated_at"]
    result = _delete(world, token[1], kind, opaque, seen)
    assert result.get("isError") is not True, result
    return result


def _count(db, kind):
    db.expire_all()
    return db.query(REGISTRY[kind].model).count()


def _counts(db):
    db.expire_all()
    return {kind: db.query(spec.model).count() for kind, spec in REGISTRY.items()}


def _theirs(world, db, kind):
    """A record of the kind that belongs to a patient the token does not cover."""
    outside = make_patient(db, world.user, "Outside")
    return make_records(db, outside, world.directory)[kind]


@pytest.mark.parametrize("kind", KINDS)
class TestDelete:
    def test_the_record_is_deleted(self, world, deleter, db_session, kind):
        opaque = _opaque(deleter[0], kind, world.records[kind])
        seen = _read(world, deleter[1], kind, opaque)["updated_at"]
        before = _count(db_session, kind)

        result = _delete(world, deleter[1], kind, opaque, seen)

        assert result.get("isError") is not True, result
        assert result["structuredContent"] == {
            "deleted": {"category": kind, "id": opaque}
        }
        assert _count(db_session, kind) == before - 1
        gone = tool_error(
            world.client, deleter[1], "get_record", {"category": kind, "id": opaque}
        )
        assert gone == _not_found(kind)

    def test_no_other_kind_of_record_is_deleted(self, world, deleter, db_session, kind):
        before = _counts(db_session)

        _deleted(world, deleter, kind, world.records[kind])

        after = _counts(db_session)
        assert after.pop(kind) == before.pop(kind) - 1
        assert after == before

    def test_it_is_logged_as_the_agents_without_the_record(
        self, world, deleter, db_session, kind
    ):
        row = world.records[kind]
        record_id = row.id

        _deleted(world, deleter, kind, row)

        (entry,) = [
            e for e in _agent_entries(db_session) if e.action == ActionType.DELETED
        ]
        assert entry.patient_id == world.patient.id
        assert entry.entity_id == record_id
        assert entry.entity_type == REGISTRY[kind].entity_type
        assert entry.mcp_token_id == deleter[0].id
        assert entry.event_metadata["tool"] == f"delete_{kind}"
        assert entry.description.startswith("Deleted ")

    def test_when_the_entry_cannot_be_written_nothing_is_deleted(
        self, world, deleter, db_session, monkeypatch, kind
    ):
        opaque = _opaque(deleter[0], kind, world.records[kind])
        seen = _read(world, deleter[1], kind, opaque)["updated_at"]
        monkeypatch.setattr(mcp_audit, "log_crud_activity", lambda *a, **k: False)
        before = _count(db_session, kind)

        error = tool_error(
            world.client,
            deleter[1],
            f"delete_{kind}",
            {"id": opaque, "updated_at": seen},
        )

        assert error.startswith("Something went wrong")
        assert _count(db_session, kind) == before

    def test_a_record_changed_since_it_was_read_is_not_deleted(
        self, world, deleter, db_session, kind
    ):
        row = world.records[kind]
        opaque = _opaque(deleter[0], kind, row)
        seen = _read(world, deleter[1], kind, opaque)["updated_at"]
        row.updated_at = datetime(2030, 1, 1, 0, 0, 0)
        db_session.commit()
        before = _count(db_session, kind)

        error = tool_error(
            world.client,
            deleter[1],
            f"delete_{kind}",
            {"id": opaque, "updated_at": seen},
        )

        assert CHANGED_SINCE in error
        assert _count(db_session, kind) == before

    def test_an_updated_at_with_lost_digits_is_told_apart_and_deletes_nothing(
        self, world, deleter, db_session, kind
    ):
        row = world.records[kind]
        row.updated_at = datetime(2030, 1, 1, 12, 0, 0, 123456)
        db_session.commit()
        opaque = _opaque(deleter[0], kind, row)
        before = _count(db_session, kind)

        error = tool_error(
            world.client,
            deleter[1],
            f"delete_{kind}",
            {"id": opaque, "updated_at": "2030-01-01T12:00:00.123000Z"},
        )

        assert error.startswith("updated_at has lost digits from its seconds")
        assert "nothing was deleted" in error
        assert _count(db_session, kind) == before

    @pytest.mark.parametrize("missing", ["id", "updated_at"])
    def test_both_arguments_are_required(
        self, world, deleter, db_session, kind, missing
    ):
        opaque = _opaque(deleter[0], kind, world.records[kind])
        seen = _read(world, deleter[1], kind, opaque)["updated_at"]
        arguments = {"id": opaque, "updated_at": seen}
        del arguments[missing]
        before = _count(db_session, kind)

        error = tool_error(world.client, deleter[1], f"delete_{kind}", arguments)

        assert error == f"{missing} is required."
        assert _count(db_session, kind) == before

    def test_another_argument_is_refused(self, world, deleter, db_session, kind):
        opaque = _opaque(deleter[0], kind, world.records[kind])
        seen = _read(world, deleter[1], kind, opaque)["updated_at"]
        before = _count(db_session, kind)

        error = tool_error(
            world.client,
            deleter[1],
            f"delete_{kind}",
            {"id": opaque, "updated_at": seen, "patient_id": "x"},
        )

        assert error == "Unknown argument. Allowed: id, updated_at."
        assert _count(db_session, kind) == before

    def test_what_the_token_cannot_see_reads_like_a_forged_id(
        self, world, deleter, db_session, kind
    ):
        theirs = _theirs(world, db_session, kind)
        before = _count(db_session, kind)

        answers = [
            tool_error(
                world.client,
                deleter[1],
                f"delete_{kind}",
                {"id": opaque, "updated_at": "2030-01-01T00:00:00.000000Z"},
            )
            for opaque in (_opaque(deleter[0], kind, theirs), "made_up")
        ]

        # The stale updated_at above would be a different answer for a record that
        # could be seen, so a hidden record must not reach that check
        assert answers == [_not_found(kind)] * 2
        assert _count(db_session, kind) == before

    def test_a_record_already_deleted_reads_like_one_that_never_existed(
        self, world, deleter, db_session, kind
    ):
        row = world.records[kind]
        opaque = _opaque(deleter[0], kind, row)
        seen = _read(world, deleter[1], kind, opaque)["updated_at"]
        _delete(world, deleter[1], kind, opaque, seen)

        again = tool_error(
            world.client,
            deleter[1],
            f"delete_{kind}",
            {"id": opaque, "updated_at": seen},
        )

        assert again == _not_found(kind)

    def test_write_access_does_not_allow_a_delete(self, world, db_session, kind):
        world.set_matrix({**READ_EVERYTHING, kind: "write"})
        token, secret = world.token_with(None)
        opaque = _opaque(token, kind, world.records[kind])
        before = _count(db_session, kind)

        answer = _rpc(
            world.client,
            secret,
            "tools/call",
            {
                "name": f"delete_{kind}",
                "arguments": {"id": opaque, "updated_at": "2030-01-01T00:00:00Z"},
            },
        )

        assert f"delete_{kind}" not in _tools(world.client, secret)
        assert answer["error"]["message"] == f"Unknown tool: delete_{kind}"
        assert _count(db_session, kind) == before

    def test_a_token_narrowed_below_full_loses_the_tool(self, world, deleter, kind):
        assert f"delete_{kind}" in _tools(world.client, deleter[1])
        world.set_matrix({**READ_EVERYTHING, **FULL, kind: "write"})

        assert f"delete_{kind}" not in _tools(world.client, deleter[1])

    def test_the_tool_warns_and_mentions_links_only_where_there_are_some(
        self, world, deleter, kind
    ):
        tool = _tools(world.client, deleter[1])[f"delete_{kind}"]

        assert tool["annotations"]["destructiveHint"] is True
        assert tool["annotations"]["readOnlyHint"] is False
        assert set(tool["inputSchema"]["required"]) == {"id", "updated_at"}
        assert "cannot be undone" in tool["description"]
        assert f"{DELETES_PER_HOUR} records an hour" in tool["description"]
        assert ("links to other records" in tool["description"]) == (
            kind in LINKED_KINDS
        )


class TestTheTool:
    def test_the_description_reads_properly(self, world, deleter):
        listed = _tools(world.client, deleter[1])

        assert listed["delete_emergency_contacts"]["description"].startswith(
            "Delete an emergency contact record for good."
        )
        assert listed["delete_vitals"]["description"].startswith(
            "Delete a vitals record for good."
        )

    def test_it_says_which_records_keep_going_without_a_reference(self, world, deleter):
        listed = _tools(world.client, deleter[1])

        assert (
            "Procedures, treatments that name it are kept, without that reference."
            in listed["delete_conditions"]["description"]
        )
        assert (
            "Allergies that name it are kept, without that reference."
            in listed["delete_medications"]["description"]
        )
        for kind in KINDS:
            if kind not in ("conditions", "medications"):
                assert "that name it" not in listed[f"delete_{kind}"]["description"]

    def test_a_kind_without_its_tool_cannot_be_granted_full(self, world):
        """Full is stored as asked but means nothing for a category with no delete
        tool: the patient profile is never deleted and documents are read only."""
        world.set_matrix(
            {**READ_EVERYTHING, **FULL, "patient": "delete", "documents": "delete"}
        )
        _, secret = world.token_with(None)

        names = set(_tools(world.client, secret))

        assert (
            not {n for n in names if n.startswith("delete_")}
            - {f"delete_{kind}" for kind in KINDS}
            - {
                "delete_symptom_occurrences",
                "delete_lab_components",
                "delete_family_conditions",
            }
        )

    def test_the_catalog_offers_full_for_these_kinds_alone(self):
        offered = {c["category"] for c in catalog() if "delete" in c["levels"]}

        assert offered == set(KINDS)
        for category in ("patient", "documents", "directory"):
            assert IMPLEMENTED_LEVELS[category] < AccessLevel.DELETE


def _link_cases():
    return [
        pytest.param(link, kind, id=f"{kind}-{link.other_kind(kind)}")
        for link in LINKS
        for kind in (link.first, link.second)
        if kind in KINDS
    ]


class TestWhatADeleteTakesWithIt:
    """Links go and the records they joined stay, whatever else the token can read."""

    @pytest.mark.parametrize("link, kind", _link_cases())
    def test_its_links_go_and_the_other_record_stays(
        self, world, db_session, link, kind
    ):
        other_kind = link.other_kind(kind)
        target, other = world.records[kind], world.records[other_kind]
        db_session.add(
            link.model(
                **{
                    link.column_of(kind): target.id,
                    link.column_of(other_kind): other.id,
                }
            )
        )
        db_session.commit()
        token = _alone(world, kind)

        _deleted(world, token, kind, target)

        db_session.expire_all()
        remaining = (
            db_session.query(link.model)
            .filter(getattr(link.model, link.column_of(other_kind)) == other.id)
            .count()
        )
        assert remaining == 0
        assert db_session.get(REGISTRY[other_kind].model, other.id) is not None

    @pytest.mark.parametrize("kind", ["procedures", "treatments"])
    def test_a_condition_is_cleared_from_the_records_that_named_it(
        self, world, db_session, kind
    ):
        condition, holder = world.records["conditions"], world.records[kind]
        holder.condition_id = condition.id
        db_session.commit()

        _deleted(world, _alone(world, "conditions"), "conditions", condition)

        db_session.expire_all()
        kept = db_session.get(REGISTRY[kind].model, holder.id)
        assert kept is not None
        assert kept.condition_id is None

    def test_a_medication_is_cleared_from_the_allergies_that_named_it(
        self, world, db_session
    ):
        medication, allergy = world.records["medications"], world.records["allergies"]
        allergy.medication_id = medication.id
        db_session.commit()

        _deleted(world, _alone(world, "medications"), "medications", medication)

        db_session.expire_all()
        kept = db_session.get(REGISTRY["allergies"].model, allergy.id)
        assert kept is not None
        assert kept.medication_id is None


@pytest.fixture
def trash(tmp_path, monkeypatch):
    """UPLOAD_DIR and TRASH_DIR under tmp_path; returns the trash folder."""
    uploads = tmp_path / "uploads"
    trash_dir = uploads / "trash"
    trash_dir.mkdir(parents=True)
    monkeypatch.setattr(settings, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(settings, "TRASH_DIR", trash_dir)
    monkeypatch.chdir(tmp_path)
    return trash_dir


def _attach(db, trash_dir, entity_type, entity_id, content, backend="local"):
    """A file attached to a record: a real local file, or a Paperless/Papra link."""
    if backend == "local":
        path = trash_dir.parent / "entity_files" / f"{entity_type}_{entity_id}.txt"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
        values = {"file_path": str(path)}
    else:
        values = {"file_path": f"{backend}://", f"{backend}_document_id": "42"}
    row = EntityFile(
        entity_type=entity_type,
        entity_id=entity_id,
        file_name="note.txt",
        file_type="text/plain",
        file_size=len(content),
        uploaded_at=get_utc_now(),
        storage_backend=backend,
        sync_status="synced",
        **values,
    )
    db.add(row)
    db.commit()
    return row


def _trashed(trash_dir):
    return sorted(p.read_bytes() for p in trash_dir.rglob("*.txt"))


def _exists(path):
    return Path(path).is_file()


def _file_cases():
    return [
        pytest.param(kind, entity_type, id=f"{kind}-{entity_type}")
        for kind, types in WEB_FILE_TYPES.items()
        for entity_type in types
    ]


class TestAttachments:
    def test_the_kinds_whose_files_are_cleaned_up_are_the_webs(self):
        """What a delete cleans up comes from the one list of file sources; this is
        what the web app's own delete of each kind cleans up."""
        for kind, types in WEB_FILE_TYPES.items():
            model = REGISTRY[kind].model
            assert {t for t, m in FILE_ENTITY_SOURCES if m is model} == set(types)
        for kind in set(KINDS) - set(WEB_FILE_TYPES):
            model = REGISTRY[kind].model
            assert not [t for t, m in FILE_ENTITY_SOURCES if m is model]

    @pytest.mark.parametrize("kind, entity_type", _file_cases())
    def test_local_files_move_to_the_trash_and_only_its_own(
        self, world, db_session, trash, kind, entity_type
    ):
        row = world.records[kind]
        mine = _attach(db_session, trash, entity_type, row.id, b"doomed")
        another = _attach(db_session, trash, entity_type, row.id + 1000, b"kept")
        mine_id, mine_path = mine.id, mine.file_path
        kept_id, kept_path = another.id, another.file_path
        token = _alone(world, kind)  # no access to documents

        _deleted(world, token, kind, row)

        db_session.expire_all()
        assert db_session.get(EntityFile, mine_id) is None
        assert not _exists(mine_path)
        assert _trashed(trash) == [b"doomed"]
        assert db_session.get(EntityFile, kept_id) is not None
        assert _exists(kept_path)

    @pytest.mark.parametrize("backend", ["paperless", "papra"])
    def test_documents_in_paperless_and_papra_are_unlinked_not_trashed(
        self, world, db_session, trash, backend
    ):
        row = world.records["medications"]
        link_id = _attach(db_session, trash, "medication", row.id, b"x", backend).id

        _deleted(world, _alone(world, "medications"), "medications", row)

        db_session.expire_all()
        assert db_session.get(EntityFile, link_id) is None
        assert _trashed(trash) == []

    def test_files_stay_when_the_delete_is_refused(
        self, world, db_session, trash, monkeypatch
    ):
        row = world.records["medications"]
        mine = _attach(db_session, trash, "medication", row.id, b"stay")
        mine_id, mine_path = mine.id, mine.file_path
        token = _alone(world, "medications")
        opaque = _opaque(token[0], "medications", row)
        seen = _read(world, token[1], "medications", opaque)["updated_at"]
        monkeypatch.setattr(mcp_audit, "log_crud_activity", lambda *a, **k: False)

        tool_error(
            world.client,
            token[1],
            "delete_medications",
            {"id": opaque, "updated_at": seen},
        )

        db_session.expire_all()
        assert db_session.get(EntityFile, mine_id) is not None
        assert _exists(mine_path)
        assert _trashed(trash) == []

    def test_a_failure_moving_the_files_does_not_undo_the_delete(
        self, world, db_session, trash, monkeypatch
    ):
        row = world.records["medications"]
        _attach(db_session, trash, "medication", row.id, b"stuck")

        def broken(*args, **kwargs):
            raise OSError("the trash is full")

        monkeypatch.setattr(mcp_deletes, "cleanup_attachments", broken)
        before = _count(db_session, "medications")

        result = _deleted(world, _alone(world, "medications"), "medications", row)

        assert result["structuredContent"]["deleted"]["category"] == "medications"
        assert _count(db_session, "medications") == before - 1


class TestSymptomOccurrences:
    """The rows kept inside a symptom have a delete tool of their own, granted by the
    symptoms level."""

    def _occurrence(self, world, token):
        symptom = world.records["symptoms"]
        record = _read(
            world, token[1], "symptoms", _opaque(token[0], "symptoms", symptom)
        )
        return record["occurrences"][0]

    def test_deleting_a_symptom_locks_its_episodes_first(self, world, deleter):
        """An edit of an episode locks it and then the symptom; the other order
        could deadlock. SQLite ignores row locks, so the order asked for is checked."""
        symptom = world.records["symptoms"]
        self._occurrence(world, deleter)
        seen = _read(
            world, deleter[1], "symptoms", _opaque(deleter[0], "symptoms", symptom)
        )
        with recorded_locks() as locked:
            result = _delete(
                world, deleter[1], "symptoms", seen["id"], seen["updated_at"]
            )

        assert result.get("isError") is not True, result
        assert locked[0] == "patients"
        assert locked.index("symptom_occurrences") < locked.index("symptoms")

    def test_an_occurrence_is_deleted_and_its_symptom_stays(
        self, world, deleter, db_session
    ):
        symptom = world.records["symptoms"]
        occurrence = self._occurrence(world, deleter)
        before = db_session.query(SymptomOccurrence).count()

        result = _delete(
            world,
            deleter[1],
            "symptom_occurrences",
            occurrence["id"],
            occurrence["updated_at"],
        )

        assert result.get("isError") is not True, result
        assert result["structuredContent"] == {
            "deleted": {"category": "symptom_occurrences", "id": occurrence["id"]}
        }
        db_session.expire_all()
        assert db_session.query(SymptomOccurrence).count() == before - 1
        assert db_session.get(Symptom, symptom.id) is not None

    def test_the_entry_names_the_symptom(self, world, deleter, db_session):
        symptom = world.records["symptoms"]
        occurrence = self._occurrence(world, deleter)

        _delete(
            world,
            deleter[1],
            "symptom_occurrences",
            occurrence["id"],
            occurrence["updated_at"],
        )

        (entry,) = [
            e for e in _agent_entries(db_session) if e.action == ActionType.DELETED
        ]
        assert entry.entity_id == symptom.id
        assert entry.patient_id == world.patient.id
        # Worded as the entries for creating and updating one are
        assert entry.description == "Deleted a symptom episode of symptom"
        assert entry.event_metadata["tool"] == "delete_symptom_occurrences"

    def test_a_changed_occurrence_is_not_deleted(self, world, deleter, db_session):
        occurrence = self._occurrence(world, deleter)
        row = db_session.query(SymptomOccurrence).first()
        row.updated_at = datetime(2030, 1, 1, 0, 0, 0)
        db_session.commit()
        before = db_session.query(SymptomOccurrence).count()

        error = tool_error(
            world.client,
            deleter[1],
            "delete_symptom_occurrences",
            {"id": occurrence["id"], "updated_at": occurrence["updated_at"]},
        )

        assert CHANGED_SINCE in error
        assert db_session.query(SymptomOccurrence).count() == before

    def test_another_patients_occurrence_reads_like_a_forged_id(
        self, world, deleter, db_session
    ):
        theirs = _theirs(world, db_session, "symptoms")
        row = (
            db_session.query(SymptomOccurrence)
            .filter(SymptomOccurrence.symptom_id == theirs.id)
            .first()
        )
        before = db_session.query(SymptomOccurrence).count()

        answers = [
            tool_error(
                world.client,
                deleter[1],
                "delete_symptom_occurrences",
                {"id": opaque, "updated_at": "2030-01-01T00:00:00.000000Z"},
            )
            for opaque in (
                encode_id(deleter[0].id, "symptom_occurrences", row.id),
                "made_up",
            )
        ]

        assert (
            answers
            == ["Symptom episode record could not be found or does not exist."] * 2
        )
        assert db_session.query(SymptomOccurrence).count() == before

    def test_write_access_does_not_allow_it(self, world, db_session):
        world.set_matrix({**READ_EVERYTHING, "symptoms": "write"})
        _, secret = world.token_with(None)

        assert "delete_symptom_occurrences" not in _tools(world.client, secret)

    def test_deleting_the_symptom_deletes_its_occurrences(
        self, world, deleter, db_session
    ):
        symptom = world.records["symptoms"]
        symptom_id = symptom.id

        _deleted(world, deleter, "symptoms", symptom)

        db_session.expire_all()
        assert (
            db_session.query(SymptomOccurrence)
            .filter(SymptomOccurrence.symptom_id == symptom_id)
            .count()
            == 0
        )


def _vitals(db, patient_id, count):
    rows = [
        Vitals(
            patient_id=patient_id,
            recorded_date=datetime(2024, 8, 1, 8, 0),
            heart_rate=70 + i,
        )
        for i in range(count)
    ]
    db.add_all(rows)
    db.commit()
    return rows


class TestTheLimit:
    def test_the_limit_is_sixty_an_hour(self):
        assert DELETES_PER_HOUR == 60

    def test_past_the_limit_a_delete_is_refused_with_a_retry_time(
        self, world, deleter, db_session, monkeypatch
    ):
        monkeypatch.setattr(delete_limiter, "max_requests", 2)
        saved = _vitals(db_session, world.patient.id, 3)
        results = []
        for row in saved:
            opaque = _opaque(deleter[0], "vitals", row)
            seen = _read(world, deleter[1], "vitals", opaque)["updated_at"]
            results.append(_delete(world, deleter[1], "vitals", opaque, seen))
        before = _count(db_session, "vitals")

        assert [r.get("isError") is True for r in results] == [False, False, True]
        text = results[2]["content"][0]["text"]
        assert text.startswith("Too many deletes from this token. Try again in ")
        assert text.endswith(" seconds.")
        assert _count(db_session, "vitals") == before
        # The refused one is still there to delete later
        db_session.expire_all()
        assert db_session.get(Vitals, saved[2].id) is not None

    def test_another_token_has_its_own_count(
        self, world, deleter, db_session, monkeypatch
    ):
        monkeypatch.setattr(delete_limiter, "max_requests", 1)
        other = world.token_with(None, name="Other")
        rows = _vitals(db_session, world.patient.id, 2)

        results = []
        for token, row in zip((deleter, other), rows):
            opaque = _opaque(token[0], "vitals", row)
            seen = _read(world, token[1], "vitals", opaque)["updated_at"]
            results.append(_delete(world, token[1], "vitals", opaque, seen))

        assert [r.get("isError") is True for r in results] == [False, False]

    def test_a_delete_refused_for_the_change_limit_gives_back_its_slot(
        self, world, deleter, db_session, monkeypatch
    ):
        monkeypatch.setattr(write_limiter, "max_requests", 0)
        opaque = _opaque(deleter[0], "vitals", world.records["vitals"])
        before = delete_limiter.get_remaining_requests(deleter[0].id)

        error = tool_error(
            world.client,
            deleter[1],
            "delete_vitals",
            {"id": opaque, "updated_at": "2030-01-01T00:00:00.000000Z"},
        )

        assert error.startswith("Too many changes from this token.")
        assert delete_limiter.get_remaining_requests(deleter[0].id) == before


def _inner(world, token, kind, key):
    """The first inner row of a record as get_record shows it."""
    opaque = _opaque(token[0], kind, world.records[kind])
    return _read(world, token[1], kind, opaque)[key][0]


class TestLabResults:
    """A lab result's components have a delete tool of their own, and its files are in
    two places: the legacy table, and the one every record uses."""

    def test_a_component_is_deleted_and_its_lab_result_stays(
        self, world, deleter, db_session
    ):
        lab = world.records["lab_results"]
        component = _inner(world, deleter, "lab_results", "components")
        before = db_session.query(LabTestComponent).count()

        result = _delete(
            world,
            deleter[1],
            "lab_components",
            component["id"],
            component["updated_at"],
        )

        assert result["structuredContent"] == {
            "deleted": {"category": "lab_components", "id": component["id"]}
        }
        db_session.expire_all()
        assert db_session.query(LabTestComponent).count() == before - 1
        assert db_session.get(REGISTRY["lab_results"].model, lab.id) is not None

    def test_the_entry_is_the_components_and_names_the_lab_result(
        self, world, deleter, db_session
    ):
        component = _inner(world, deleter, "lab_results", "components")
        row = db_session.query(LabTestComponent).one()
        component_id = row.id

        _delete(
            world,
            deleter[1],
            "lab_components",
            component["id"],
            component["updated_at"],
        )

        (entry,) = [
            e for e in _agent_entries(db_session) if e.action == ActionType.DELETED
        ]
        assert entry.entity_type == EntityType.LAB_TEST_COMPONENT
        assert entry.entity_id == component_id
        assert entry.patient_id == world.patient.id
        # Worded as the entries for changing one are
        assert (
            entry.description == "Deleted a test component of Lab Result: Lipid panel"
        )
        assert entry.event_metadata["tool"] == "delete_lab_components"

    def test_a_changed_component_is_not_deleted(self, world, deleter, db_session):
        component = _inner(world, deleter, "lab_results", "components")
        db_session.query(LabTestComponent).update(
            {"updated_at": datetime(2030, 1, 1, 0, 0, 0)}
        )
        db_session.commit()

        error = tool_error(
            world.client,
            deleter[1],
            "delete_lab_components",
            {"id": component["id"], "updated_at": component["updated_at"]},
        )

        assert CHANGED_SINCE in error
        assert db_session.query(LabTestComponent).count() == 1

    def test_another_patients_component_reads_like_a_forged_id(
        self, world, deleter, db_session
    ):
        theirs = _theirs(world, db_session, "lab_results")
        row = (
            db_session.query(LabTestComponent)
            .filter(LabTestComponent.lab_result_id == theirs.id)
            .one()
        )

        answers = [
            tool_error(
                world.client,
                deleter[1],
                "delete_lab_components",
                {"id": opaque, "updated_at": "2030-01-01T00:00:00.000000Z"},
            )
            for opaque in (
                encode_id(deleter[0].id, "lab_components", row.id),
                "made_up",
            )
        ]

        assert (
            answers
            == ["Test component record could not be found or does not exist."] * 2
        )
        assert db_session.query(LabTestComponent).count() == 2

    def test_write_access_does_not_allow_it(self, world):
        world.set_matrix({**READ_EVERYTHING, "lab_results": "write"})
        _, secret = world.token_with(None)

        assert "delete_lab_components" not in _tools(world.client, secret)

    def test_deleting_the_lab_result_deletes_its_components(
        self, world, deleter, db_session
    ):
        lab = world.records["lab_results"]
        lab_id = lab.id

        _deleted(world, deleter, "lab_results", lab)

        db_session.expire_all()
        assert (
            db_session.query(LabTestComponent)
            .filter(LabTestComponent.lab_result_id == lab_id)
            .count()
            == 0
        )

    def test_a_legacy_file_is_trashed_with_it_and_only_its_own(
        self, world, db_session, trash
    ):
        lab = world.records["lab_results"]
        other = _theirs(world, db_session, "lab_results")
        stored = []
        for owner, content in ((lab, b"legacy"), (other, b"kept")):
            path = trash.parent / "lab_result_files" / f"legacy_{owner.id}.txt"
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(content)
            db_session.add(
                LabResultFile(
                    lab_result_id=owner.id,
                    file_name=path.name,
                    file_path=str(path),
                    file_type="text/plain",
                    uploaded_at=datetime.now(),
                )
            )
            stored.append(path)
        db_session.commit()
        lab_id = lab.id

        _deleted(world, _alone(world, "lab_results"), "lab_results", lab)

        db_session.expire_all()
        assert not _exists(stored[0])
        assert _exists(stored[1])
        assert _trashed(trash) == [b"legacy"]
        assert (
            db_session.query(LabResultFile)
            .filter(LabResultFile.lab_result_id == lab_id)
            .count()
            == 0
        )
        assert db_session.query(LabResultFile).count() == 1


class TestImagingStudies:
    """What the web app's delete of a study holds while it runs, it holds here too."""

    def _call(self, world, token, study):
        opaque = _opaque(token[0], "imaging_studies", study)
        seen = _read(world, token[1], "imaging_studies", opaque)["updated_at"]
        return tool_error(
            world.client,
            token[1],
            "delete_imaging_studies",
            {"id": opaque, "updated_at": seen},
        )

    def test_its_folder_moves_to_the_trash(self, world, db_session, trash):
        study = world.records["imaging_studies"]
        directory = study_directory(world.patient.id, study.study_instance_uid)
        directory.mkdir(parents=True)
        (directory / "image.dcm").write_bytes(b"dicom")

        _deleted(world, _alone(world, "imaging_studies"), "imaging_studies", study)

        assert not directory.exists()
        assert sorted(p.read_bytes() for p in trash.rglob("*.dcm")) == [b"dicom"]

    def test_the_locks_are_free_again_afterwards(self, world, deleter):
        _deleted(world, deleter, "imaging_studies", world.records["imaging_studies"])

        assert IMAGING_WRITE_LOCK.acquire(blocking=False)
        IMAGING_WRITE_LOCK.release()

    def test_an_import_in_progress_refuses_the_delete(self, world, deleter, db_session):
        study = world.records["imaging_studies"]
        before = _count(db_session, "imaging_studies")
        assert IMAGING_WRITE_LOCK.acquire(blocking=False)
        try:
            error = self._call(world, deleter, study)
        finally:
            IMAGING_WRITE_LOCK.release()

        assert error == "An imaging import is running. Try again when it finishes."
        assert _count(db_session, "imaging_studies") == before
        # The lock taken for the refused call was not left held
        assert IMAGING_WRITE_LOCK.acquire(blocking=False)
        IMAGING_WRITE_LOCK.release()

    def test_a_refusal_for_the_lock_says_nothing_about_the_record(
        self, world, deleter, db_session
    ):
        hidden = _theirs(world, db_session, "imaging_studies")
        assert IMAGING_WRITE_LOCK.acquire(blocking=False)
        try:
            answers = [
                tool_error(
                    world.client,
                    deleter[1],
                    "delete_imaging_studies",
                    {"id": opaque, "updated_at": "2030-01-01T00:00:00.000000Z"},
                )
                for opaque in (
                    _opaque(deleter[0], "imaging_studies", hidden),
                    _opaque(
                        deleter[0], "imaging_studies", world.records["imaging_studies"]
                    ),
                    "made_up",
                )
            ]
        finally:
            IMAGING_WRITE_LOCK.release()

        assert len(set(answers)) == 1

    def test_a_restore_in_progress_refuses_the_delete(
        self, world, deleter, db_session, monkeypatch
    ):
        @contextmanager
        def restore_running(*args, **kwargs):
            yield False

        monkeypatch.setattr(mcp_deletes, "try_advisory_lock", restore_running)
        before = _count(db_session, "imaging_studies")

        error = self._call(world, deleter, world.records["imaging_studies"])

        assert error == "A backup restore is running. Try again when it finishes."
        assert _count(db_session, "imaging_studies") == before
        assert IMAGING_WRITE_LOCK.acquire(blocking=False)
        IMAGING_WRITE_LOCK.release()

    def test_a_refusal_for_a_lock_still_counts_as_a_delete(self, world, deleter):
        before = delete_limiter.get_remaining_requests(deleter[0].id)
        assert IMAGING_WRITE_LOCK.acquire(blocking=False)
        try:
            self._call(world, deleter, world.records["imaging_studies"])
        finally:
            IMAGING_WRITE_LOCK.release()

        assert delete_limiter.get_remaining_requests(deleter[0].id) == before - 1

    def test_only_the_imaging_delete_has_a_guard(self):
        guarded = {name for name, spec in TOOLS.items() if spec.guard is not None}

        assert guarded == {"delete_imaging_studies"}

    def test_imaging_cannot_be_made_deletable_without_its_guard(self, monkeypatch):
        monkeypatch.setattr(mcp_deletes, "GUARDS", {})

        with pytest.raises(RuntimeError, match="without its guard"):
            mcp_deletes._check()  # pylint: disable=protected-access


def _share(db, member, shared_by, shared_with):
    invitation = Invitation(
        sent_by_user_id=shared_by.id,
        sent_to_user_id=shared_with.id,
        invitation_type="family_history_share",
        status="accepted",
        title="Family History Share Request",
        context_data={},
    )
    db.add(invitation)
    db.flush()
    db.add(
        FamilyHistoryShare(
            invitation_id=invitation.id,
            family_member_id=member.id,
            shared_by_user_id=shared_by.id,
            shared_with_user_id=shared_with.id,
        )
    )
    db.commit()


class TestFamilyHistory:
    """A relative's conditions have a delete tool of their own, and deleting a relative
    that is shared with other users ends the sharing, as in the web app."""

    def test_the_description_says_that_sharing_ends(self, world, deleter):
        listed = _tools(world.client, deleter[1])

        assert (
            "Sharing it with other users ends with it."
            in listed["delete_family_history"]["description"]
        )
        assert (
            "Its family conditions go with it."
            in listed["delete_family_history"]["description"]
        )

    def test_the_relatives_conditions_go_with_it(self, world, deleter, db_session):
        member = world.records["family_history"]
        member_id = member.id

        _deleted(world, deleter, "family_history", member)

        db_session.expire_all()
        assert (
            db_session.query(FamilyCondition)
            .filter(FamilyCondition.family_member_id == member_id)
            .count()
            == 0
        )

    def test_the_sharing_ends_with_it_and_other_shares_stay(
        self, world, deleter, db_session
    ):
        member = world.records["family_history"]
        other = create_test_user_with_patient(db_session)["user"]
        kept = FamilyMember(
            patient_id=world.patient.id, name="Henry", relationship="father"
        )
        db_session.add(kept)
        db_session.commit()
        _share(db_session, member, world.user, other)
        _share(db_session, kept, world.user, other)
        member_id = member.id

        _deleted(world, deleter, "family_history", member)

        db_session.expire_all()
        shares = db_session.query(FamilyHistoryShare).all()
        assert [share.family_member_id for share in shares] == [kept.id]
        assert db_session.get(FamilyMember, member_id) is None
        assert db_session.get(FamilyMember, kept.id) is not None

    def test_a_relative_shared_in_by_another_user_cannot_be_deleted(
        self, world, deleter, db_session
    ):
        owner = create_test_user_with_patient(db_session)
        theirs = FamilyMember(
            patient_id=owner["patient"].id, name="Shared", relationship="aunt"
        )
        db_session.add(theirs)
        db_session.commit()
        _share(db_session, theirs, owner["user"], world.user)
        before = _count(db_session, "family_history")

        error = tool_error(
            world.client,
            deleter[1],
            "delete_family_history",
            {
                "id": _opaque(deleter[0], "family_history", theirs),
                "updated_at": "2030-01-01T00:00:00.000000Z",
            },
        )

        assert error == _not_found("family_history")
        assert _count(db_session, "family_history") == before
        assert db_session.query(FamilyHistoryShare).count() == 1

    def test_a_condition_is_deleted_and_its_relative_stays(
        self, world, deleter, db_session
    ):
        member = world.records["family_history"]
        condition = _inner(world, deleter, "family_history", "conditions")

        result = _delete(
            world,
            deleter[1],
            "family_conditions",
            condition["id"],
            condition["updated_at"],
        )

        assert result["structuredContent"] == {
            "deleted": {"category": "family_conditions", "id": condition["id"]}
        }
        db_session.expire_all()
        assert db_session.query(FamilyCondition).count() == 0
        assert db_session.get(FamilyMember, member.id) is not None

    def test_the_condition_entry_names_the_relative(self, world, deleter, db_session):
        condition = _inner(world, deleter, "family_history", "conditions")
        row_id = db_session.query(FamilyCondition).one().id

        _delete(
            world,
            deleter[1],
            "family_conditions",
            condition["id"],
            condition["updated_at"],
        )

        (entry,) = [
            e for e in _agent_entries(db_session) if e.action == ActionType.DELETED
        ]
        assert entry.entity_type == EntityType.FAMILY_CONDITION
        assert entry.entity_id == row_id
        assert entry.patient_id == world.patient.id
        # Worded as the entries for changing one are
        assert entry.description == "Deleted a family condition of family member"

    def test_a_changed_condition_is_not_deleted(self, world, deleter, db_session):
        condition = _inner(world, deleter, "family_history", "conditions")
        db_session.query(FamilyCondition).update(
            {"updated_at": datetime(2030, 1, 1, 0, 0, 0)}
        )
        db_session.commit()

        error = tool_error(
            world.client,
            deleter[1],
            "delete_family_conditions",
            {"id": condition["id"], "updated_at": condition["updated_at"]},
        )

        assert CHANGED_SINCE in error
        assert db_session.query(FamilyCondition).count() == 1

    def test_another_patients_condition_reads_like_a_forged_id(
        self, world, deleter, db_session
    ):
        theirs = _theirs(world, db_session, "family_history")
        row = (
            db_session.query(FamilyCondition)
            .filter(FamilyCondition.family_member_id == theirs.id)
            .one()
        )

        answers = [
            tool_error(
                world.client,
                deleter[1],
                "delete_family_conditions",
                {"id": opaque, "updated_at": "2030-01-01T00:00:00.000000Z"},
            )
            for opaque in (
                encode_id(deleter[0].id, "family_conditions", row.id),
                "made_up",
            )
        ]

        assert len(set(answers)) == 1
        assert "could not be found or does not exist" in answers[0]
        assert db_session.query(FamilyCondition).count() == 2

    def test_write_access_does_not_allow_it(self, world):
        world.set_matrix({**READ_EVERYTHING, "family_history": "write"})
        _, secret = world.token_with(None)

        assert "delete_family_conditions" not in _tools(world.client, secret)
