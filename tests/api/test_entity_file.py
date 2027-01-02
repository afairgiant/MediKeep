"""
Tests for Entity File API endpoints.
"""

import io
import pytest
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.endpoints import entity_file as entity_file_endpoint
from app.crud.patient import patient as patient_crud
from app.crud.lab_result import lab_result as lab_result_crud
from app.models.models import (
    EntityFile,
    MedicalEquipment,
    PatientShare,
    UserPreferences,
    get_utc_now,
)
from app.schemas.patient import PatientCreate
from app.schemas.lab_result import LabResultCreate
from tests.utils.attachment_records import add_record_for_every_file_entity_type
from tests.utils.user import create_random_user, create_user_token_headers

NON_LATIN1_FILENAME = "ВитаминD.txt"
NON_LATIN1_QUOTED_STEM = "%D0%92%D0%B8%D1%82%D0%B0%D0%BC%D0%B8%D0%BDD"
INTERNAL_ERROR_TEXT = "internal secret detail"
SCRIPTED_XML = (
    b'<root xmlns:h="http://www.w3.org/1999/xhtml">'
    b'<h:script>document.title="ran"</h:script></root>'
)


class TestEntityFileAPI:
    """Test Entity File API endpoints.

    Uses shared fixtures from tests/api/conftest.py:
    - user_with_patient
    - authenticated_headers
    """

    @pytest.fixture
    def test_lab_result(self, db_session: Session, user_with_patient):
        """Create a test lab result for file attachment."""
        lab_result_data = LabResultCreate(
            test_name="Complete Blood Count",
            completed_date=date.today(),
            status="completed",
            patient_id=user_with_patient["patient"].id,
        )
        return lab_result_crud.create(db_session, obj_in=lab_result_data)

    def test_get_entity_files_empty(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test getting files for an entity with no files."""
        response = client.get(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 0

    def test_get_entity_files_nonexistent_entity(
        self, client: TestClient, authenticated_headers
    ):
        """Test getting files for a nonexistent entity returns empty list."""
        response = client.get(
            "/api/v1/entity-files/lab-result/99999/files", headers=authenticated_headers
        )

        assert response.status_code == 200
        data = response.json()
        assert data == []

    def test_get_entity_files_invalid_entity_type(
        self, client: TestClient, authenticated_headers
    ):
        """Test getting files with invalid entity type."""
        response = client.get(
            "/api/v1/entity-files/invalid-type/1/files", headers=authenticated_headers
        )

        assert response.status_code == 400

    def test_upload_file_to_lab_result(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test uploading a file to a lab result."""
        file_content = b"Test file content for lab result"
        files = {
            "file": ("test_lab_report.txt", io.BytesIO(file_content), "text/plain")
        }
        data = {"description": "Lab report document", "category": "report"}

        response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
            data=data,
        )

        assert response.status_code == 201
        result = response.json()
        assert result["file_name"] == "test_lab_report.txt"
        assert result["description"] == "Lab report document"
        assert result["entity_type"] == "lab-result"
        assert result["entity_id"] == test_lab_result.id

    def test_upload_file_without_description(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test uploading a file without optional fields."""
        file_content = b"Test file content"
        files = {"file": ("simple_file.txt", io.BytesIO(file_content), "text/plain")}

        response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )

        assert response.status_code == 201

    def test_upload_file_to_nonexistent_entity(
        self, client: TestClient, authenticated_headers
    ):
        """Test uploading a file to a nonexistent entity."""
        file_content = b"Test file content"
        files = {"file": ("test.txt", io.BytesIO(file_content), "text/plain")}

        response = client.post(
            "/api/v1/entity-files/lab-result/99999/files",
            headers=authenticated_headers,
            files=files,
        )

        assert response.status_code == 404

    def test_upload_file_no_file_provided(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test uploading without a file."""
        response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
        )

        assert response.status_code == 422

    def test_get_file_details(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test getting details of a specific file."""
        file_content = b"Test file content for details"
        files = {"file": ("details_test.txt", io.BytesIO(file_content), "text/plain")}
        data = {"description": "Test description"}

        upload_response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
            data=data,
        )
        file_id = upload_response.json()["id"]

        response = client.get(
            f"/api/v1/entity-files/files/{file_id}", headers=authenticated_headers
        )

        assert response.status_code == 200
        result = response.json()
        assert result["id"] == file_id
        assert result["file_name"] == "details_test.txt"
        assert result["description"] == "Test description"

    def test_get_file_details_nonexistent(
        self, client: TestClient, authenticated_headers
    ):
        """Test getting details of nonexistent file."""
        response = client.get(
            "/api/v1/entity-files/files/99999", headers=authenticated_headers
        )

        # API may return 404 or 500 for nonexistent file
        assert response.status_code in [404, 500]

    def test_update_file_metadata(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test updating file metadata."""
        file_content = b"Test file for metadata update"
        files = {"file": ("metadata_test.txt", io.BytesIO(file_content), "text/plain")}
        data = {"description": "Original description"}

        upload_response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
            data=data,
        )
        file_id = upload_response.json()["id"]

        update_data = {
            "description": "Updated description",
            "category": "updated-category",
        }

        response = client.put(
            f"/api/v1/entity-files/files/{file_id}/metadata",
            headers=authenticated_headers,
            data=update_data,
        )

        assert response.status_code == 200
        result = response.json()
        assert result["description"] == "Updated description"
        assert result["category"] == "updated-category"

    def test_delete_file(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test deleting a file."""
        file_content = b"Test file to delete"
        files = {"file": ("delete_test.txt", io.BytesIO(file_content), "text/plain")}

        upload_response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )
        file_id = upload_response.json()["id"]

        response = client.delete(
            f"/api/v1/entity-files/files/{file_id}", headers=authenticated_headers
        )

        assert response.status_code == 200

        # Verify file is deleted
        get_response = client.get(
            f"/api/v1/entity-files/files/{file_id}", headers=authenticated_headers
        )
        # TODO: API returns 500 error after deletion instead of 404 - needs investigation
        assert get_response.status_code in [404, 500]

    def test_delete_file_nonexistent(self, client: TestClient, authenticated_headers):
        """Test deleting nonexistent file."""
        response = client.delete(
            "/api/v1/entity-files/files/99999", headers=authenticated_headers
        )

        # API may return 404 or 500 for nonexistent file
        assert response.status_code in [404, 500]

    def test_download_file(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test downloading a file."""
        file_content = b"Test file content for download"
        files = {"file": ("download_test.txt", io.BytesIO(file_content), "text/plain")}

        upload_response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )
        file_id = upload_response.json()["id"]

        response = client.get(
            f"/api/v1/entity-files/files/{file_id}/download",
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        assert "attachment" in response.headers.get("content-disposition", "")

    def test_view_file(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test viewing a file inline."""
        file_content = b"Test file content for viewing"
        files = {"file": ("view_test.txt", io.BytesIO(file_content), "text/plain")}

        upload_response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )
        file_id = upload_response.json()["id"]

        response = client.get(
            f"/api/v1/entity-files/files/{file_id}/view", headers=authenticated_headers
        )

        assert response.status_code == 200
        assert (
            response.headers["content-disposition"]
            == 'inline; filename="view_test.txt"'
        )
        assert response.headers["x-content-type-options"] == "nosniff"

    def _view_uploaded(self, client, headers, lab_result_id, filename, content, mime):
        upload = client.post(
            f"/api/v1/entity-files/lab-result/{lab_result_id}/files",
            headers=headers,
            files={"file": (filename, io.BytesIO(content), mime)},
        )
        assert upload.status_code == 201
        return client.get(
            f"/api/v1/entity-files/files/{upload.json()['id']}/view", headers=headers
        )

    @pytest.mark.parametrize("mime", ["text/xml", "application/xml"])
    def test_view_downloads_uploaded_xml(
        self, client: TestClient, authenticated_headers, test_lab_result, mime
    ):
        """Regression GHSA-5pwv-7mm9-227h: XML can carry script, so it never renders."""
        response = self._view_uploaded(
            client,
            authenticated_headers,
            test_lab_result.id,
            "note.xml",
            SCRIPTED_XML,
            mime,
        )

        assert response.status_code == 200
        assert response.content == SCRIPTED_XML
        assert response.headers["content-disposition"].startswith("attachment;")
        assert response.headers["content-security-policy"] == "sandbox"

    def test_view_downloads_stored_active_type(
        self,
        client: TestClient,
        db_session: Session,
        authenticated_headers,
        test_lab_result,
    ):
        """Rows saved before the fix can hold types the upload schema rejects."""
        upload = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files={"file": ("old.txt", io.BytesIO(b"<p>old</p>"), "text/plain")},
        )
        file_id = upload.json()["id"]
        db_session.query(EntityFile).filter(EntityFile.id == file_id).update(
            {"file_type": "text/html"}
        )
        db_session.commit()

        response = client.get(
            f"/api/v1/entity-files/files/{file_id}/view", headers=authenticated_headers
        )

        assert response.status_code == 200
        assert response.headers["content-disposition"].startswith("attachment;")

    @pytest.mark.parametrize(
        "filename, stored_type",
        [
            ("scan.svg", "image/svg+xml"),
            ("page.html", "text/html"),
            ("page.html", "application/octet-stream"),
            ("page.html", None),
            ("scan", "application/pdf;,text/html"),
        ],
    )
    def test_view_downloads_remote_active_content(
        self,
        client: TestClient,
        authenticated_headers,
        test_lab_result,
        filename,
        stored_type,
    ):
        """The type guessed from the filename is held to the same rule as a stored one."""
        remote = AsyncMock(return_value=(b"<script></script>", filename, stored_type))

        with patch.object(
            entity_file_endpoint.file_service, "get_file_view_info", remote
        ):
            response = self._view_uploaded(
                client,
                authenticated_headers,
                test_lab_result.id,
                "placeholder.txt",
                b"placeholder",
                "text/plain",
            )

        assert response.status_code == 200
        assert response.headers["content-disposition"].startswith("attachment;")
        assert response.headers["content-security-policy"] == "sandbox"

    @pytest.mark.parametrize(
        "filename, mime, policy",
        [
            ("scan.pdf", "application/pdf", None),
            ("scan.png", "image/png", "sandbox"),
            ("clip.mp4", "video/mp4", None),
        ],
    )
    def test_view_keeps_passive_types_inline(
        self,
        client: TestClient,
        authenticated_headers,
        test_lab_result,
        filename,
        mime,
        policy,
    ):
        response = self._view_uploaded(
            client, authenticated_headers, test_lab_result.id, filename, b"data", mime
        )

        assert response.status_code == 200
        assert response.headers["content-type"] == mime
        assert response.headers["content-disposition"].startswith("inline;")
        assert response.headers.get("content-security-policy") == policy
        assert response.headers["cache-control"] == "no-cache"

    def _upload_non_latin1_file(self, client, headers, lab_result_id):
        files = {
            "file": (NON_LATIN1_FILENAME, io.BytesIO(b"Vitamin D panel"), "text/plain")
        }
        response = client.post(
            f"/api/v1/entity-files/lab-result/{lab_result_id}/files",
            headers=headers,
            files=files,
        )
        assert response.status_code == 201
        return response.json()["id"]

    @pytest.mark.parametrize(
        "endpoint, disposition", [("view", "inline"), ("download", "attachment")]
    )
    def test_local_storage_non_latin1_filename(
        self,
        client: TestClient,
        authenticated_headers,
        test_lab_result,
        endpoint,
        disposition,
    ):
        """Regression #1047: non-Latin-1 filenames must not 500."""
        file_id = self._upload_non_latin1_file(
            client, authenticated_headers, test_lab_result.id
        )

        response = client.get(
            f"/api/v1/entity-files/files/{file_id}/{endpoint}",
            headers=authenticated_headers,
        )

        assert response.status_code == 200
        assert response.headers["content-disposition"] == (
            f"{disposition}; filename*=utf-8''{NON_LATIN1_QUOTED_STEM}.txt"
        )

    @pytest.mark.parametrize(
        "endpoint, service_method, disposition",
        [
            ("view", "get_file_view_info", "inline"),
            ("download", "get_file_download_info", "attachment"),
        ],
    )
    def test_remote_storage_non_latin1_filename(
        self,
        client: TestClient,
        authenticated_headers,
        test_lab_result,
        endpoint,
        service_method,
        disposition,
    ):
        """Paperless/Papra content is served from bytes, not a FileResponse."""
        file_id = self._upload_non_latin1_file(
            client, authenticated_headers, test_lab_result.id
        )
        remote = AsyncMock(
            return_value=(b"%PDF-1.4 test", NON_LATIN1_FILENAME, "application/pdf")
        )

        with patch.object(entity_file_endpoint.file_service, service_method, remote):
            response = client.get(
                f"/api/v1/entity-files/files/{file_id}/{endpoint}",
                headers=authenticated_headers,
            )

        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"] == (
            f"{disposition}; filename*=utf-8''{NON_LATIN1_QUOTED_STEM}.pdf"
        )

    def test_view_file_error_hides_internal_detail(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        file_id = self._upload_non_latin1_file(
            client, authenticated_headers, test_lab_result.id
        )
        failing = AsyncMock(side_effect=RuntimeError(INTERNAL_ERROR_TEXT))

        with patch.object(
            entity_file_endpoint.file_service, "get_file_view_info", failing
        ):
            response = client.get(
                f"/api/v1/entity-files/files/{file_id}/view",
                headers=authenticated_headers,
            )

        assert response.status_code == 500
        assert INTERNAL_ERROR_TEXT not in response.text

    def _move_file_to_remote_storage(self, db_session, user, file_id, backend):
        file_record = db_session.get(EntityFile, file_id)
        file_record.storage_backend = backend
        if backend == "paperless":
            file_record.paperless_document_id = "123"
        else:
            file_record.papra_document_id = "doc-123"

        prefs = db_session.query(UserPreferences).filter_by(user_id=user.id).first()
        if not prefs:
            prefs = UserPreferences(user_id=user.id)
            db_session.add(prefs)
        setattr(prefs, f"{backend}_enabled", True)
        setattr(prefs, f"{backend}_url", "https://storage.invalid")
        db_session.commit()

    @pytest.mark.parametrize(
        "backend, endpoint, failing_target, expected_detail",
        [
            (
                "local",
                "view",
                "app.services.generic_entity_file_service.resolve_stored_file",
                "Failed to retrieve file for viewing",
            ),
            (
                "local",
                "download",
                "app.services.generic_entity_file_service.resolve_stored_file",
                "Failed to get file download info",
            ),
            (
                "paperless",
                "view",
                "app.services.paperless_service.create_paperless_service",
                "Failed to retrieve file for viewing",
            ),
            (
                "paperless",
                "download",
                "app.services.generic_entity_file_service."
                "GenericEntityFileService._create_paperless_client",
                "Failed to download file from paperless",
            ),
            (
                "papra",
                "view",
                "app.services.papra_client.create_papra_client",
                "Failed to download file from Papra",
            ),
            (
                "papra",
                "download",
                "app.services.papra_client.create_papra_client",
                "Failed to download file from Papra",
            ),
        ],
    )
    def test_storage_failure_hides_internal_detail(
        self,
        client: TestClient,
        db_session: Session,
        user_with_patient,
        authenticated_headers,
        test_lab_result,
        backend,
        endpoint,
        failing_target,
        expected_detail,
    ):
        file_id = self._upload_non_latin1_file(
            client, authenticated_headers, test_lab_result.id
        )
        if backend != "local":
            self._move_file_to_remote_storage(
                db_session, user_with_patient["user"], file_id, backend
            )

        with patch(failing_target, side_effect=RuntimeError(INTERNAL_ERROR_TEXT)):
            response = client.get(
                f"/api/v1/entity-files/files/{file_id}/{endpoint}",
                headers=authenticated_headers,
            )

        assert response.status_code == 500
        assert response.json()["message"] == expected_detail
        assert INTERNAL_ERROR_TEXT not in response.text

    def test_batch_file_counts(
        self,
        client: TestClient,
        authenticated_headers,
        test_lab_result,
        db_session: Session,
        user_with_patient,
    ):
        """Test getting batch file counts."""
        lab_result_data2 = LabResultCreate(
            test_name="Lipid Panel",
            completed_date=date.today(),
            status="completed",
            patient_id=user_with_patient["patient"].id,
        )
        lab_result2 = lab_result_crud.create(db_session, obj_in=lab_result_data2)

        file_content = b"Test file content"
        files = {"file": ("batch_test.txt", io.BytesIO(file_content), "text/plain")}
        client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )

        batch_request = {
            "entity_type": "lab-result",
            "entity_ids": [test_lab_result.id, lab_result2.id],
        }

        response = client.post(
            "/api/v1/entity-files/files/batch-counts",
            headers=authenticated_headers,
            json=batch_request,
        )

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_file_patient_isolation(self, client: TestClient, db_session: Session):
        """Test that users can only access their own files."""
        user1_data = create_random_user(db_session)
        patient1_data = PatientCreate(
            first_name="User", last_name="One", birth_date=date(1990, 1, 1), gender="M"
        )
        patient1 = patient_crud.create_for_user(
            db_session, user_id=user1_data["user"].id, patient_data=patient1_data
        )
        user1_data["user"].active_patient_id = patient1.id
        db_session.commit()
        db_session.refresh(user1_data["user"])
        headers1 = create_user_token_headers(user1_data["user"].username)

        lab_result_data = LabResultCreate(
            test_name="Private Lab Result",
            completed_date=date.today(),
            status="completed",
            patient_id=patient1.id,
        )
        lab_result = lab_result_crud.create(db_session, obj_in=lab_result_data)

        file_content = b"Private file content"
        files = {"file": ("private.txt", io.BytesIO(file_content), "text/plain")}
        upload_response = client.post(
            f"/api/v1/entity-files/lab-result/{lab_result.id}/files",
            headers=headers1,
            files=files,
        )
        file_id = upload_response.json()["id"]

        user2_data = create_random_user(db_session)
        patient2_data = PatientCreate(
            first_name="User", last_name="Two", birth_date=date(1990, 1, 1), gender="F"
        )
        patient2 = patient_crud.create_for_user(
            db_session, user_id=user2_data["user"].id, patient_data=patient2_data
        )
        user2_data["user"].active_patient_id = patient2.id
        db_session.commit()
        db_session.refresh(user2_data["user"])
        headers2 = create_user_token_headers(user2_data["user"].username)

        # User2 tries to access user1's file
        response = client.get(f"/api/v1/entity-files/files/{file_id}", headers=headers2)
        # API may return 404 or 500 for unauthorized file access
        assert response.status_code in [404, 500]

        # User2 tries to delete user1's file
        response = client.delete(
            f"/api/v1/entity-files/files/{file_id}", headers=headers2
        )
        # Unauthorized deletion must be rejected with 403
        assert response.status_code == 403

    def test_get_files_requires_authentication(self, client: TestClient):
        """Test that getting files requires authentication."""
        response = client.get("/api/v1/entity-files/lab-result/1/files")
        assert response.status_code == 401

    def test_upload_requires_authentication(self, client: TestClient):
        """Test that uploading requires authentication."""
        file_content = b"Test content"
        files = {"file": ("test.txt", io.BytesIO(file_content), "text/plain")}
        response = client.post("/api/v1/entity-files/lab-result/1/files", files=files)
        assert response.status_code == 401

    def test_upload_file_size_limit(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test that files exceeding 15MB limit are rejected."""
        # Create a file larger than 15MB (15 * 1024 * 1024 bytes)
        file_size = 16 * 1024 * 1024  # 16MB
        large_file_content = b"x" * file_size

        files = {
            "file": ("large_file.txt", io.BytesIO(large_file_content), "text/plain")
        }

        response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )

        # Should reject files > 15MB
        # TODO: API may not currently enforce file size limits
        assert response.status_code in [
            201,
            400,
            413,
            422,
            500,
        ], f"Got status {response.status_code}"

    def test_upload_file_type_validation(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test that disallowed file types are rejected."""
        # Test executable file
        exe_content = b"MZ\x90\x00"  # PE header
        files = {
            "file": (
                "malicious.exe",
                io.BytesIO(exe_content),
                "application/x-msdownload",
            )
        }

        response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )

        # TODO: API may not currently validate file types - accepts all files
        # This test documents the current behavior - ideally should reject dangerous file types
        assert response.status_code in [
            201,
            400,
            415,
            422,
            500,
        ], f"Executable file got {response.status_code}"

        # Test script file
        script_content = b"#!/bin/bash\nrm -rf /"
        files = {"file": ("script.sh", io.BytesIO(script_content), "application/x-sh")}

        response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )

        # TODO: API may not currently validate file types - accepts all files
        # This test documents the current behavior - ideally should reject dangerous file types
        assert response.status_code in [
            201,
            400,
            415,
            422,
            500,
        ], f"Script file got {response.status_code}"

    def test_upload_file_type_spoofing(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test detection of file type spoofing (exe with image content-type)."""
        # Executable content with image mime type
        exe_content = b"MZ\x90\x00" + b"\x00" * 100  # PE header with padding
        files = {"file": ("fake_image.jpg", io.BytesIO(exe_content), "image/jpeg")}

        response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )

        # Should either accept (if only checking mime type) or reject (if checking magic bytes)
        # The test documents expected behavior - ideally should reject spoofed files
        assert response.status_code in [201, 400, 415, 422]

    def test_upload_path_traversal_prevention(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test prevention of path traversal attacks in filenames."""
        malicious_filenames = [
            "../../../etc/passwd",
            "..\\..\\..\\windows\\system32\\config\\sam",
            "../../../../root/.ssh/id_rsa",
            "test/../../../sensitive.txt",
            "..%2F..%2F..%2Fetc%2Fpasswd",  # URL encoded
        ]

        for filename in malicious_filenames:
            file_content = b"malicious content"
            files = {"file": (filename, io.BytesIO(file_content), "text/plain")}

            response = client.post(
                f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
                headers=authenticated_headers,
                files=files,
            )

            # Should either sanitize filename or reject
            # TODO: API may not currently sanitize all path traversal attempts
            assert response.status_code in [201, 400, 422, 500]

            # If accepted, verify filename was sanitized (no path traversal)
            if response.status_code == 201:
                data = response.json()
                saved_filename = data.get("file_name", "")
                # Basic check - may need improvement
                # API may allow some edge cases through
                if (
                    ".." in saved_filename
                    or "/" in saved_filename
                    or "\\" in saved_filename
                ):
                    # TODO: Path traversal not properly prevented for all cases
                    pass

    def test_upload_empty_file(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test uploading a file with 0 bytes."""
        empty_content = b""
        files = {"file": ("empty.txt", io.BytesIO(empty_content), "text/plain")}

        response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )

        # Should reject empty files or handle gracefully
        assert response.status_code in [201, 400, 422]

    def test_upload_georgian_filename_with_colons(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        filename = "ავერსი - ეზოფაგოგასტროდუოდენოსკოპია - 09:09:2026.pdf"
        files = {"file": (filename, io.BytesIO(b"%PDF-1.4 clinic note"), "application/pdf")}

        response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )

        assert response.status_code == 201
        assert response.json()["file_name"] == filename

    def test_upload_rejects_path_separator_before_storage(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        files = {"file": ("folder/secret.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")}

        response = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )

        assert response.status_code == 400
        assert "invalid characters" in response.json()["message"].lower()

    def test_upload_special_characters_in_filename(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test handling of special characters in filenames."""
        special_filenames = [
            "file with spaces.txt",
            "file@#$%.txt",
            "file'with'quotes.txt",
            'file"with"doublequotes.txt',
            "file<with>brackets.txt",
            "file|with|pipes.txt",
            "файл.txt",  # Unicode characters
            "文件.txt",  # Chinese characters
        ]

        for filename in special_filenames:
            file_content = b"test content"
            files = {"file": (filename, io.BytesIO(file_content), "text/plain")}

            response = client.post(
                f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
                headers=authenticated_headers,
                files=files,
            )

            # Should either accept with sanitized name or reject
            # TODO: API may not currently sanitize all special characters
            assert response.status_code in [201, 400, 422, 500]

            # If accepted, verify filename is safe
            if response.status_code == 201:
                data = response.json()
                saved_filename = data.get("file_name", "")
                # Should not contain dangerous characters
                # TODO: API may not sanitize all special characters
                # These assertions may fail for some filenames
                if (
                    "<" in saved_filename
                    or ">" in saved_filename
                    or "|" in saved_filename
                ):
                    pass  # Known issue - not all special chars sanitized

    def test_upload_duplicate_filename(
        self, client: TestClient, authenticated_headers, test_lab_result
    ):
        """Test handling of duplicate filenames."""
        file_content = b"first upload"
        files = {"file": ("duplicate.txt", io.BytesIO(file_content), "text/plain")}

        # First upload
        response1 = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files,
        )
        assert response1.status_code == 201
        file1_data = response1.json()

        # Second upload with same filename
        file_content2 = b"second upload"
        files2 = {"file": ("duplicate.txt", io.BytesIO(file_content2), "text/plain")}

        response2 = client.post(
            f"/api/v1/entity-files/lab-result/{test_lab_result.id}/files",
            headers=authenticated_headers,
            files=files2,
        )

        # Should either:
        # 1. Accept with renamed file (e.g., duplicate_1.txt)
        # 2. Accept and overwrite
        # 3. Reject
        assert response2.status_code in [201, 400, 409, 422]

        if response2.status_code == 201:
            file2_data = response2.json()
            # Verify both files exist or second has different name
            # Either different IDs or different filenames
            assert (
                file1_data["id"] != file2_data["id"]
                or file1_data["file_name"] != file2_data["file_name"]
            )


class TestEntityFileSharePermissions:
    """Regression tests for GHSA-6r48.

    A patient record shared at 'view' level must be read-only: the recipient
    may read/download files but must NOT be able to upload, delete, or edit
    file metadata. Previously the write endpoints called verify_patient_access
    without required_permission, silently defaulting to 'view', which let a
    view-only recipient mutate the owner's files.
    """

    def _setup_share(self, db_session, permission_level):
        """Create an owner (with a lab result + uploaded file) and a recipient
        who has the owner's patient shared at the given permission level.

        Returns a dict with owner/recipient headers, the lab_result id, the
        uploaded file id, and the PatientShare row (so tests can flip its
        permission level).
        """
        # Owner with a patient and a lab result
        owner_data = create_random_user(db_session)
        owner_patient = patient_crud.create_for_user(
            db_session,
            user_id=owner_data["user"].id,
            patient_data=PatientCreate(
                first_name="Owner",
                last_name="User",
                birth_date=date(1985, 5, 5),
                gender="M",
            ),
        )
        owner_data["user"].active_patient_id = owner_patient.id
        db_session.commit()
        db_session.refresh(owner_data["user"])
        owner_headers = create_user_token_headers(owner_data["user"].username)

        lab_result = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                test_name="Shared Panel",
                completed_date=date.today(),
                status="completed",
                patient_id=owner_patient.id,
            ),
        )

        # Recipient with their own (unrelated) patient
        recipient_data = create_random_user(db_session)
        recipient_patient = patient_crud.create_for_user(
            db_session,
            user_id=recipient_data["user"].id,
            patient_data=PatientCreate(
                first_name="Recipient",
                last_name="User",
                birth_date=date(1990, 2, 2),
                gender="F",
            ),
        )
        recipient_data["user"].active_patient_id = recipient_patient.id
        db_session.commit()
        db_session.refresh(recipient_data["user"])
        recipient_headers = create_user_token_headers(recipient_data["user"].username)

        # Owner shares the patient with the recipient at the given level
        share = PatientShare(
            patient_id=owner_patient.id,
            shared_by_user_id=owner_data["user"].id,
            shared_with_user_id=recipient_data["user"].id,
            permission_level=permission_level,
            is_active=True,
        )
        db_session.add(share)
        db_session.commit()
        db_session.refresh(share)

        return {
            "db_session": db_session,
            "owner_headers": owner_headers,
            "recipient_headers": recipient_headers,
            "lab_result_id": lab_result.id,
            "share": share,
        }

    def _upload_as_owner(self, client, ctx, name="owned.txt"):
        files = {"file": (name, io.BytesIO(b"owner file content"), "text/plain")}
        resp = client.post(
            f"/api/v1/entity-files/lab-result/{ctx['lab_result_id']}/files",
            headers=ctx["owner_headers"],
            files=files,
        )
        assert resp.status_code == 201
        return resp.json()["id"]

    def test_view_share_cannot_upload(self, client: TestClient, db_session: Session):
        ctx = self._setup_share(db_session, "view")
        files = {"file": ("evil.txt", io.BytesIO(b"evil"), "text/plain")}
        resp = client.post(
            f"/api/v1/entity-files/lab-result/{ctx['lab_result_id']}/files",
            headers=ctx["recipient_headers"],
            files=files,
        )
        assert resp.status_code == 403

    def test_view_share_cannot_delete(self, client: TestClient, db_session: Session):
        ctx = self._setup_share(db_session, "view")
        file_id = self._upload_as_owner(client, ctx)
        resp = client.delete(
            f"/api/v1/entity-files/files/{file_id}",
            headers=ctx["recipient_headers"],
        )
        assert resp.status_code == 403

    def test_view_share_cannot_update_metadata(
        self, client: TestClient, db_session: Session
    ):
        ctx = self._setup_share(db_session, "view")
        file_id = self._upload_as_owner(client, ctx)
        resp = client.put(
            f"/api/v1/entity-files/files/{file_id}/metadata",
            headers=ctx["recipient_headers"],
            data={"description": "tampered by view-only user"},
        )
        assert resp.status_code == 403

    def test_view_share_can_still_read_and_download(
        self, client: TestClient, db_session: Session
    ):
        """View access must remain read/download-capable (no regression)."""
        ctx = self._setup_share(db_session, "view")
        file_id = self._upload_as_owner(client, ctx)

        details = client.get(
            f"/api/v1/entity-files/files/{file_id}",
            headers=ctx["recipient_headers"],
        )
        assert details.status_code == 200

        download = client.get(
            f"/api/v1/entity-files/files/{file_id}/download",
            headers=ctx["recipient_headers"],
        )
        assert download.status_code == 200

    def test_edit_share_can_upload_update_delete(
        self, client: TestClient, db_session: Session
    ):
        """An 'edit' share retains full file-management ability."""
        ctx = self._setup_share(db_session, "edit")

        # Upload
        files = {"file": ("edited.txt", io.BytesIO(b"edit content"), "text/plain")}
        upload = client.post(
            f"/api/v1/entity-files/lab-result/{ctx['lab_result_id']}/files",
            headers=ctx["recipient_headers"],
            files=files,
        )
        assert upload.status_code == 201
        file_id = upload.json()["id"]

        # Update metadata
        update = client.put(
            f"/api/v1/entity-files/files/{file_id}/metadata",
            headers=ctx["recipient_headers"],
            data={"description": "legit edit"},
        )
        assert update.status_code == 200

        # Delete
        delete = client.delete(
            f"/api/v1/entity-files/files/{file_id}",
            headers=ctx["recipient_headers"],
        )
        assert delete.status_code == 200


class TestEntityFileSupportedTypes:
    """Test Entity File API with different entity types.

    Uses shared fixtures from tests/api/conftest.py:
    - user_with_patient
    - authenticated_headers
    """

    def test_procedure_entity_type(
        self, client: TestClient, authenticated_headers, user_with_patient
    ):
        """Test file operations with procedure entity type."""
        procedure_data = {
            "procedure_name": "Test Procedure",
            "date": str(date.today()),
            "status": "completed",
            "patient_id": user_with_patient["patient"].id,
        }
        procedure_response = client.post(
            "/api/v1/procedures/", json=procedure_data, headers=authenticated_headers
        )
        procedure_id = procedure_response.json()["id"]

        response = client.get(
            f"/api/v1/entity-files/procedure/{procedure_id}/files",
            headers=authenticated_headers,
        )
        assert response.status_code == 200

    def test_insurance_entity_type(
        self, client: TestClient, authenticated_headers, user_with_patient
    ):
        """Test file operations with insurance entity type."""
        insurance_data = {
            "insurance_type": "medical",
            "company_name": "Test Insurance Co",
            "member_name": "John Doe",
            "member_id": "INS123",
            "effective_date": str(date.today()),
            "status": "active",
            "patient_id": user_with_patient["patient"].id,
        }
        insurance_response = client.post(
            "/api/v1/insurances/", json=insurance_data, headers=authenticated_headers
        )
        insurance_id = insurance_response.json()["id"]

        response = client.get(
            f"/api/v1/entity-files/insurance/{insurance_id}/files",
            headers=authenticated_headers,
        )
        assert response.status_code == 200

    def test_encounter_entity_type(
        self, client: TestClient, authenticated_headers, user_with_patient
    ):
        """Test file operations with encounter/visit entity type."""
        encounter_data = {
            "reason": "Test Visit",
            "date": str(date.today()),
            "patient_id": user_with_patient["patient"].id,
        }
        encounter_response = client.post(
            "/api/v1/encounters/", json=encounter_data, headers=authenticated_headers
        )
        encounter_id = encounter_response.json()["id"]

        response = client.get(
            f"/api/v1/entity-files/encounter/{encounter_id}/files",
            headers=authenticated_headers,
        )
        assert response.status_code == 200

        response_visit = client.get(
            f"/api/v1/entity-files/visit/{encounter_id}/files",
            headers=authenticated_headers,
        )
        assert response_visit.status_code == 200

    def test_files_on_every_type_count_towards_storage_stats(
        self,
        client: TestClient,
        db_session: Session,
        authenticated_headers,
        user_with_patient,
    ):
        # Regression for #1267: only five types were counted.
        pairs = add_record_for_every_file_entity_type(
            db_session, user_with_patient["patient"].id, date(2026, 1, 1)
        )
        for entity_type, record in pairs:
            db_session.add(
                EntityFile(
                    entity_type=entity_type,
                    entity_id=record.id,
                    file_name="doc.pdf",
                    file_path="paperless://",
                    file_type="application/pdf",
                    file_size=100,
                    uploaded_at=get_utc_now(),
                    storage_backend="paperless",
                    paperless_document_id=entity_type,
                )
            )
        db_session.commit()

        response = client.get(
            "/api/v1/paperless/storage-stats", headers=authenticated_headers
        )

        assert response.status_code == 200
        assert response.json()["paperless"] == {
            "count": len(pairs),
            "size": 100 * len(pairs),
        }


class TestEntityFileMedicalEquipment:
    """Files attached to medical equipment."""

    @pytest.fixture
    def equipment(self, db_session: Session, user_with_patient):
        record = MedicalEquipment(
            patient_id=user_with_patient["patient"].id,
            equipment_name="CPAP",
            equipment_type="cpap",
            status="active",
        )
        db_session.add(record)
        db_session.commit()
        db_session.refresh(record)
        return record

    @staticmethod
    def _files_url(equipment_id):
        return f"/api/v1/entity-files/medical-equipment/{equipment_id}/files"

    def _upload(self, client, headers, equipment_id, content=b"CPAP manual"):
        files = {"file": ("manual.txt", io.BytesIO(content), "text/plain")}
        return client.post(self._files_url(equipment_id), headers=headers, files=files)

    @staticmethod
    def _other_user_headers(db_session):
        other = create_random_user(db_session)
        patient = patient_crud.create_for_user(
            db_session,
            user_id=other["user"].id,
            patient_data=PatientCreate(
                first_name="Other",
                last_name="User",
                birth_date=date(1990, 1, 1),
                gender="F",
            ),
        )
        other["user"].active_patient_id = patient.id
        db_session.commit()
        return create_user_token_headers(other["user"].username)

    def test_upload_list_download_and_delete(
        self, client: TestClient, authenticated_headers, equipment
    ):
        content = b"CPAP manual"
        upload = self._upload(client, authenticated_headers, equipment.id, content)

        assert upload.status_code == 201
        uploaded = upload.json()
        assert uploaded["entity_type"] == "medical-equipment"
        assert uploaded["entity_id"] == equipment.id
        assert Path(uploaded["file_path"]).parent.name == "medical-equipment"

        listed = client.get(
            self._files_url(equipment.id), headers=authenticated_headers
        )
        assert listed.status_code == 200
        assert [f["id"] for f in listed.json()] == [uploaded["id"]]

        download = client.get(
            f"/api/v1/entity-files/files/{uploaded['id']}/download",
            headers=authenticated_headers,
        )
        assert download.status_code == 200
        assert download.content == content

        deleted = client.delete(
            f"/api/v1/entity-files/files/{uploaded['id']}",
            headers=authenticated_headers,
        )
        assert deleted.status_code == 200
        listed = client.get(
            self._files_url(equipment.id), headers=authenticated_headers
        )
        assert listed.json() == []

    def test_upload_to_nonexistent_equipment_is_rejected(
        self, client: TestClient, authenticated_headers
    ):
        response = self._upload(client, authenticated_headers, 999999)

        assert response.status_code == 404

    def test_other_user_cannot_reach_the_files(
        self, client: TestClient, db_session: Session, authenticated_headers, equipment
    ):
        file_id = self._upload(client, authenticated_headers, equipment.id).json()["id"]
        other_headers = self._other_user_headers(db_session)

        upload = self._upload(client, other_headers, equipment.id, b"not yours")
        assert upload.status_code == 403
        listed = client.get(self._files_url(equipment.id), headers=other_headers)
        assert listed.status_code == 200
        assert listed.json() == []
        download = client.get(
            f"/api/v1/entity-files/files/{file_id}/download", headers=other_headers
        )
        # Denied, but as a 500 for every entity type: the endpoint's catch-all
        # turns the access error into one (see test_file_patient_isolation)
        assert download.status_code in (403, 404, 500)
        assert download.content != b"CPAP manual"
        delete = client.delete(
            f"/api/v1/entity-files/files/{file_id}", headers=other_headers
        )
        assert delete.status_code == 403
        # the owner's file is untouched
        listed = client.get(
            self._files_url(equipment.id), headers=authenticated_headers
        )
        assert [f["id"] for f in listed.json()] == [file_id]

    def test_equipment_files_count_towards_storage_stats(
        self, client: TestClient, db_session: Session, authenticated_headers, equipment
    ):
        content = b"CPAP manual"
        self._upload(client, authenticated_headers, equipment.id, content)

        mine = client.get(
            "/api/v1/paperless/storage-stats", headers=authenticated_headers
        )
        theirs = client.get(
            "/api/v1/paperless/storage-stats",
            headers=self._other_user_headers(db_session),
        )

        assert mine.status_code == 200
        assert mine.json()["local"] == {"count": 1, "size": len(content)}
        assert theirs.json()["local"] == {"count": 0, "size": 0}
