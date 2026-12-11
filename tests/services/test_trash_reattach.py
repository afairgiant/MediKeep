"""Restoring a trashed attachment recreates the file row that deleting it removed."""

import json
import shutil
from pathlib import Path

import pytest

from app.core.config import settings
from app.core.utils.datetime_utils import get_utc_now
from app.models.models import EntityFile, LabResult, User
from app.services.file_management_service import (
    FileManagementService,
    TrashRecordGoneError,
    _metadata_path,
)
from app.services.generic_entity_file_service import GenericEntityFileService

RESTORE_URL = "/api/v1/admin/trash/restore"


@pytest.fixture
def lab_result(db_session, test_patient):
    record = LabResult(
        patient_id=test_patient.id, test_name="Panel", status="completed"
    )
    db_session.add(record)
    db_session.commit()
    return record


def _attachment(db_session, storage, parent, uploader=None, stored_path=None):
    on_disk = storage / "files" / "lab_results" / "report.txt"
    on_disk.parent.mkdir(parents=True, exist_ok=True)
    on_disk.write_bytes(b"report")
    row = EntityFile(
        entity_type="lab-result",
        entity_id=parent.id,
        file_name="report.txt",
        file_path=stored_path or str(on_disk),
        file_type="text/plain",
        file_size=6,
        description="Annual panel",
        category="result",
        uploaded_at=get_utc_now(),
        uploaded_by_user_id=uploader.id if uploader else None,
        storage_backend="local",
    )
    db_session.add(row)
    db_session.commit()
    return row


def _trash_with_row(db_session, row) -> Path:
    trashed = FileManagementService().move_to_trash(
        row.file_path, reason="test", entity_files=[row]
    )["trash_path"]
    db_session.delete(row)
    db_session.commit()
    return Path(trashed)


def _orphaned_entry(db_session, storage, parent) -> Path:
    """A trashed attachment whose record was deleted afterwards."""
    trashed = _trash_with_row(db_session, _attachment(db_session, storage, parent))
    db_session.delete(parent)
    db_session.commit()
    return trashed


def _fail_commit():
    raise RuntimeError("database down")


def _rows(db_session, parent):
    return (
        db_session.query(EntityFile)
        .filter(
            EntityFile.entity_type == "lab-result", EntityFile.entity_id == parent.id
        )
        .all()
    )


class TestSidecarKeepsTheRow:
    def test_deleting_an_attachment_saves_its_row(
        self, db_session, storage, lab_result, test_user, authenticated_client
    ):
        row = _attachment(db_session, storage, lab_result, uploader=test_user)

        response = authenticated_client.delete(f"/api/v1/entity-files/files/{row.id}")

        assert response.status_code == 200
        (sidecar,) = settings.TRASH_DIR.rglob("*.meta")
        (saved,) = json.loads(sidecar.read_text(encoding="utf-8"))["entity_files"]
        assert saved["entity_type"] == "lab-result"
        assert saved["entity_id"] == lab_result.id
        assert saved["description"] == "Annual panel"
        assert saved["uploaded_by_user_id"] == test_user.id

    def test_record_deletion_saves_every_row_of_a_shared_file(
        self, db_session, storage, lab_result
    ):
        first = _attachment(db_session, storage, lab_result)
        second = _attachment(db_session, storage, lab_result)

        GenericEntityFileService().remove_entity_files(
            db_session, [first, second], reason="record deleted"
        )

        (sidecar,) = settings.TRASH_DIR.rglob("*.meta")
        saved = json.loads(sidecar.read_text(encoding="utf-8"))["entity_files"]
        assert len(saved) == 2

    def test_malformed_saved_rows_do_not_break_the_listing(self, db_session, storage):
        source = storage / "files" / "x.txt"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"x")
        trashed = Path(FileManagementService().move_to_trash(str(source))["trash_path"])
        sidecar = _metadata_path(trashed)
        metadata = json.loads(sidecar.read_text(encoding="utf-8"))
        metadata["entity_files"] = ["x"]
        sidecar.write_text(json.dumps(metadata), encoding="utf-8")

        (entry,) = FileManagementService().list_trash_contents(db_session)

        assert entry["entity_type"] is None

    def test_listing_shows_the_record_type(self, db_session, storage, lab_result):
        _trash_with_row(db_session, _attachment(db_session, storage, lab_result))

        (entry,) = FileManagementService().list_trash_contents(db_session)

        assert entry["entity_type"] == "lab-result"
        assert entry["record_deleted"] is False


class TestRestoreReattaches:
    def test_restore_recreates_the_row(self, db_session, storage, lab_result):
        # The ".." shows the row keeps its stored spelling, not the resolved path
        stored = str(storage / "files" / ".." / "files" / "lab_results" / "report.txt")
        trashed = _trash_with_row(
            db_session,
            _attachment(db_session, storage, lab_result, stored_path=stored),
        )

        result = FileManagementService().restore_from_trash(db_session, str(trashed))

        assert result["reattached"] == 1
        (row,) = _rows(db_session, lab_result)
        assert row.file_path == stored
        assert row.file_name == "report.txt"
        assert row.description == "Annual panel"
        assert Path(row.file_path).read_bytes() == b"report"

    def test_renamed_restore_points_the_row_at_the_new_name(
        self, db_session, storage, lab_result
    ):
        trashed = _trash_with_row(
            db_session, _attachment(db_session, storage, lab_result)
        )
        (storage / "files" / "lab_results" / "report.txt").write_bytes(b"newer")

        result = FileManagementService().restore_from_trash(db_session, str(trashed))

        (row,) = _rows(db_session, lab_result)
        assert row.file_path == result["restored_path"]
        assert Path(row.file_path).name == "report_restored_1.txt"
        assert Path(row.file_path).read_bytes() == b"report"

    def test_deleted_uploader_is_left_empty(self, db_session, storage, lab_result):
        uploader = User(
            username="gone",
            email="gone@example.com",
            password_hash="x",
            full_name="Gone",
            role="user",
        )
        db_session.add(uploader)
        db_session.commit()
        trashed = _trash_with_row(
            db_session,
            _attachment(db_session, storage, lab_result, uploader=uploader),
        )
        db_session.delete(uploader)
        db_session.commit()

        FileManagementService().restore_from_trash(db_session, str(trashed))

        (row,) = _rows(db_session, lab_result)
        assert row.uploaded_by_user_id is None

    def test_entry_without_saved_rows_restores_the_file_only(
        self, db_session, storage, lab_result
    ):
        row = _attachment(db_session, storage, lab_result)
        trashed = Path(
            FileManagementService().move_to_trash(row.file_path)["trash_path"]
        )
        db_session.delete(row)
        db_session.commit()

        result = FileManagementService().restore_from_trash(db_session, str(trashed))

        assert result["reattached"] == 0
        assert Path(result["restored_path"]).read_bytes() == b"report"
        assert _rows(db_session, lab_result) == []

    def test_row_that_survived_a_failed_delete_is_not_duplicated(
        self, db_session, storage, lab_result
    ):
        row = _attachment(db_session, storage, lab_result)
        trashed = FileManagementService().move_to_trash(
            row.file_path, reason="test", entity_files=[row]
        )["trash_path"]

        result = FileManagementService().restore_from_trash(db_session, trashed)

        # Still attached through the surviving row, so the restore says so
        assert result["reattached"] == 1
        assert [r.id for r in _rows(db_session, lab_result)] == [row.id]

    def test_surviving_row_follows_a_renamed_restore(
        self, db_session, storage, lab_result
    ):
        row = _attachment(db_session, storage, lab_result)
        trashed = FileManagementService().move_to_trash(
            row.file_path, reason="test", entity_files=[row]
        )["trash_path"]
        (storage / "files" / "lab_results" / "report.txt").write_bytes(b"other")

        result = FileManagementService().restore_from_trash(db_session, trashed)

        db_session.refresh(row)
        assert row.file_path == result["restored_path"]
        assert Path(row.file_path).name == "report_restored_1.txt"
        assert Path(row.file_path).read_bytes() == b"report"
        assert [r.id for r in _rows(db_session, lab_result)] == [row.id]

    def test_failed_move_back_still_reports_the_failure(
        self, db_session, storage, lab_result, monkeypatch
    ):
        trashed = _trash_with_row(
            db_session, _attachment(db_session, storage, lab_result)
        )
        real_move = shutil.move
        moves = []

        def _move(src, dst):
            moves.append(dst)
            if len(moves) > 1:
                raise PermissionError("locked")
            return real_move(src, dst)

        monkeypatch.setattr("app.services.file_management_service.shutil.move", _move)
        monkeypatch.setattr(db_session, "commit", _fail_commit)

        with pytest.raises(RuntimeError, match="reattach") as raised:
            FileManagementService().restore_from_trash(db_session, str(trashed))

        restored = storage / "files" / "lab_results" / "report.txt"
        assert restored.read_bytes() == b"report"
        assert str(restored.resolve()) in str(raised.value)

    def test_failed_row_lookup_moves_the_file_back(
        self, db_session, storage, lab_result, monkeypatch
    ):
        trashed = _trash_with_row(
            db_session, _attachment(db_session, storage, lab_result)
        )

        def _fail_lookup(*args, **kwargs):
            raise RuntimeError("database down")

        monkeypatch.setattr(
            "app.services.file_management_service._surviving_row", _fail_lookup
        )

        with pytest.raises(RuntimeError, match="reattach"):
            FileManagementService().restore_from_trash(db_session, str(trashed))

        assert trashed.read_bytes() == b"report"
        assert _metadata_path(trashed).exists()

    def test_failed_commit_moves_the_file_back(
        self, db_session, storage, lab_result, monkeypatch
    ):
        trashed = _trash_with_row(
            db_session, _attachment(db_session, storage, lab_result)
        )

        monkeypatch.setattr(db_session, "commit", _fail_commit)

        with pytest.raises(RuntimeError, match="reattach"):
            FileManagementService().restore_from_trash(db_session, str(trashed))

        assert trashed.read_bytes() == b"report"
        assert _metadata_path(trashed).exists()
        assert not (storage / "files" / "lab_results" / "report.txt").exists()


class TestParentGone:
    def test_file_deleted_with_its_record_is_refused(
        self, db_session, storage, lab_result
    ):
        row = _attachment(db_session, storage, lab_result)
        db_session.delete(lab_result)
        db_session.commit()
        GenericEntityFileService().remove_entity_files(
            db_session, [row], reason="record deleted"
        )

        (entry,) = FileManagementService().list_trash_contents(db_session)

        assert entry["record_deleted"] is True
        with pytest.raises(TrashRecordGoneError):
            FileManagementService().restore_from_trash(db_session, entry["trash_path"])
        assert Path(entry["trash_path"]).read_bytes() == b"report"

    def test_service_refuses_and_keeps_the_entry(self, db_session, storage, lab_result):
        trashed = _orphaned_entry(db_session, storage, lab_result)

        with pytest.raises(TrashRecordGoneError):
            FileManagementService().restore_from_trash(db_session, str(trashed))

        assert trashed.read_bytes() == b"report"
        assert _metadata_path(trashed).exists()

    def test_endpoint_returns_409(self, db_session, storage, lab_result, admin_client):
        trashed = _orphaned_entry(db_session, storage, lab_result)

        response = admin_client.post(RESTORE_URL, json={"trash_path": str(trashed)})

        assert response.status_code == 409
        assert "deleted" in response.json()["message"]
        assert trashed.exists()

    def test_endpoint_reports_the_reattached_count(
        self, db_session, storage, lab_result, admin_client
    ):
        trashed = _trash_with_row(
            db_session, _attachment(db_session, storage, lab_result)
        )

        response = admin_client.post(RESTORE_URL, json={"trash_path": str(trashed)})

        assert response.status_code == 200
        assert response.json()["reattached"] == 1
        assert len(_rows(db_session, lab_result)) == 1
