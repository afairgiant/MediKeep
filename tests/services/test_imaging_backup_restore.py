"""A full backup keeps imaging files, and restoring it brings them back."""

import shutil
import zipfile
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import settings
from app.services.backup_service import BackupService
from app.services.imaging_storage import (
    IMAGING_SUBDIR,
    IMPORT_STAGING_DIR,
    instance_path,
)
from app.services.restore_service import RestoreService
from tests.utils.dicom import dicom_bytes

STUDY_UID = "1.2.3"
SERIES_UID = "1.2.3.1"
SOP_UIDS = ("1.2.3.1.1", "1.2.3.1.2")


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setattr(settings, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(settings, "TRASH_DIR", upload_dir / "trash")
    return upload_dir


@pytest.fixture
def images(uploads):
    """Each stored image's path and bytes, laid out as an import stores them."""
    stored = {}
    for number, sop_uid in enumerate(SOP_UIDS, start=1):
        path = instance_path(7, STUDY_UID, SERIES_UID, sop_uid)
        path.parent.mkdir(parents=True, exist_ok=True)
        content = dicom_bytes(instance_number=number)
        path.write_bytes(content)
        stored[path] = content
    return stored


@pytest.fixture
def staged_import(uploads):
    upload = uploads / IMPORT_STAGING_DIR / "job" / "upload"
    upload.parent.mkdir(parents=True)
    upload.write_bytes(b"queued import")
    return upload


@pytest.fixture
def backup_service(tmp_path, conn_params):
    db = MagicMock()
    db.add.side_effect = lambda record: setattr(record, "created_at", datetime.now())
    service = BackupService(db)
    service.backup_dir = tmp_path / "backups"

    async def _dump(path, _conn_params):
        path.write_bytes(b"PGDMP-archive")

    service._create_native_database_dump = _dump
    with patch(
        "app.services.backup_service.SecurityValidator.validate_connection_params",
        return_value=conn_params,
    ):
        yield service


@pytest.fixture
def restore_service(uploads, tmp_path):
    service = RestoreService(MagicMock())
    service.upload_dir = uploads
    service.backup_dir = tmp_path / "backups"
    service._restore_database = AsyncMock(return_value={"restored_size": 0})
    return service


@pytest.mark.asyncio
async def test_full_backup_holds_imaging_files_but_not_running_imports(
    backup_service, uploads, images, staged_import
):
    result = await backup_service.create_full_backup("test")

    with zipfile.ZipFile(result["file_path"]) as zipf:
        names = set(zipf.namelist())
        for path, content in images.items():
            member = f"uploads/{path.relative_to(uploads).as_posix()}"
            assert zipf.read(member) == content
    assert not any(IMPORT_STAGING_DIR in name for name in names)


@pytest.mark.asyncio
async def test_restoring_a_full_backup_brings_back_imaging_files(
    backup_service, restore_service, uploads, images, staged_import
):
    backup = await backup_service.create_full_backup("test")
    shutil.rmtree(uploads / IMAGING_SUBDIR)
    staged_import.write_bytes(b"import started after the backup")

    await restore_service._restore_full_backup(
        backup_service.backup_dir / backup["filename"]
    )

    for path, content in images.items():
        assert path.read_bytes() == content
    assert staged_import.read_bytes() == b"import started after the backup"
    restore_service._restore_database.assert_awaited_once()
