"""
Papra Client

A clean client for Papra document management operations.
Unlike Paperless, Papra uploads are synchronous - no task polling needed.
"""

import hashlib
import json
from typing import Optional, Tuple
from urllib.parse import quote

import aiohttp

from app.core.http.integration_errors import (
    PAPRA_AUTH_FAILED_MESSAGE,
    PAPRA_DELETE_PERMISSION_MESSAGE,
    IntegrationErrorCode,
    IntegrationFailureInfo,
)
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields
from app.services.papra_auth import PapraAuth

logger = get_logger(__name__)


class PapraClientError(IntegrationFailureInfo, Exception):
    """Base exception for Papra client errors."""


class PapraConnectionError(PapraClientError):
    """Connection-related errors."""


class PapraUploadError(PapraClientError):
    """Upload-related errors."""


class PapraClientAuthError(PapraClientError):
    """Papra rejected the configured API token (HTTP 401/403)."""

    integration_message = PAPRA_AUTH_FAILED_MESSAGE
    integration_code = IntegrationErrorCode.AUTH_FAILED


PAPRA_DOCUMENT_ALREADY_EXISTS_CODE = "document.already_exists"
# Papra lists at most this many documents per page.
_PAPRA_LIST_PAGE_SIZE = 100
# Duplicate lookup stays inside the upload request, so each pass is capped.
_PAPRA_DUPLICATE_SCAN_MAX_PAGES = 5

PAPRA_DUPLICATE_UNRESOLVED_MESSAGE = (
    "This file is already in Papra, but MediKeep could not find the existing "
    "document to attach. Use Link Papra Document to attach it from your Papra "
    "library."
)
PAPRA_DUPLICATE_READ_PERMISSION_MESSAGE = (
    "This file is already in Papra. The API key needs permission to read "
    "documents so MediKeep can attach the existing copy."
)


class PapraDuplicateDocumentError(PapraUploadError):
    """Papra already holds this file and the existing document could not be reused."""

    integration_code = IntegrationErrorCode.DUPLICATE_DOCUMENT
    integration_message = PAPRA_DUPLICATE_UNRESOLVED_MESSAGE


def _raise_if_token_rejected(status: int) -> None:
    """Papra answers 401/403 when the API token is wrong or lacks permission."""
    if status in (401, 403):
        raise PapraClientAuthError(f"Papra rejected the API token (HTTP {status})")


def _as_document(item) -> dict:
    """A list item as a document dict, including a nested ``{"document": ...}`` shape."""
    if isinstance(item, dict) and isinstance(item.get("document"), dict):
        return item["document"]
    return item if isinstance(item, dict) else {}


def _document_sha256(document: dict) -> Optional[str]:
    """The content hash Papra stores, lowercased, or None if it is missing."""
    value = document.get("originalSha256Hash") or document.get("original_sha256_hash")
    if isinstance(value, str) and value.strip():
        return value.strip().lower()
    return None


def _papra_error_code(error_text: str) -> Optional[str]:
    """The ``error.code`` Papra put in a JSON error body, if it is one we can read."""
    try:
        payload = json.loads(error_text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if isinstance(error, dict):
        code = error.get("code")
        if isinstance(code, str) and code:
            return code
    return None


def _is_document_already_exists(status: int, error_text: str) -> bool:
    """Return True when Papra rejected the upload as an existing document."""
    if status != 409:
        return False
    return _papra_error_code(error_text) == PAPRA_DOCUMENT_ALREADY_EXISTS_CODE


def quoted_papra_filename_query(filename: str) -> str:
    """Return a Papra search query that matches ``filename`` as literal text."""
    escaped = filename.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def utf8_file_content_disposition(filename: str) -> str:
    """Return a Content-Disposition value that preserves a UTF-8 upload filename."""
    fallback = []
    for char in filename:
        if char in {'"', "\\"} or not (32 <= ord(char) < 127):
            fallback.append("_")
        else:
            fallback.append(char)
    ascii_name = "".join(fallback).strip() or "upload"
    return (
        f'form-data; name="file"; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )


def build_papra_upload_payload(
    file_data: bytes,
    filename: str,
    content_type: Optional[str] = None,
    title: Optional[str] = None,
):
    """Multipart body for a Papra document upload, with a UTF-8 filename."""
    form_data = aiohttp.FormData()
    form_data.add_field(
        "file",
        file_data,
        filename=filename,
        content_type=content_type or "application/octet-stream",
    )
    if title:
        form_data.add_field("title", title)
    payload = form_data()
    for part, _, _ in payload:
        disposition = part.headers.get("Content-Disposition", "")
        if 'name="file"' in disposition:
            part.headers["Content-Disposition"] = utf8_file_content_disposition(
                filename
            )
    return payload


class PapraClient:
    """
    Papra client for document operations.

    All API calls are organization-scoped via the organization_id.
    """

    def __init__(self, auth: PapraAuth):
        """Initialize client with authentication."""
        self.auth = auth
        self._session = None

    async def __aenter__(self):
        """Async context manager entry."""
        await self._ensure_session()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        if self._session:
            await self._session.close()
            self._session = None

    async def _ensure_session(self):
        """Ensure HTTP session is created."""
        if not self._session:
            from app.core.config import settings

            timeout_seconds = getattr(settings, "PAPRA_REQUEST_TIMEOUT", 30)

            self._session = self.auth.make_session(
                timeout=aiohttp.ClientTimeout(total=timeout_seconds)
            )

            logger.debug("Created Papra session")

    def _org_url(self, path: str = "") -> str:
        """Build organization-scoped API URL."""
        return f"{self.auth.url}/api/organizations/{self.auth.organization_id}{path}"

    async def test_connection(self) -> Tuple[bool, str]:
        """Test connection to Papra."""
        return await self.auth.test_connection()

    async def upload_document(
        self,
        file_data: bytes,
        filename: str,
        title: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> dict:
        """
        Upload a document to Papra. Returns document info synchronously.

        Args:
            file_data: The file content as bytes
            filename: Name of the file
            title: Optional document title
            content_type: MIME type of the file

        Returns:
            Dict with document_id and metadata

        Raises:
            PapraUploadError: If upload fails
        """
        await self._ensure_session()

        try:
            payload = build_papra_upload_payload(
                file_data,
                filename,
                content_type=content_type,
                title=title,
            )

            logger.debug(f"Uploading document to Papra: {filename}")

            from app.core.config import settings

            upload_timeout_seconds = getattr(settings, "PAPRA_UPLOAD_TIMEOUT", 300)
            upload_timeout = aiohttp.ClientTimeout(total=upload_timeout_seconds)

            url = self._org_url("/documents")
            duplicate = False
            status = None
            error_text = ""
            result = None
            async with self._session.post(
                url, data=payload, timeout=upload_timeout
            ) as response:
                _raise_if_token_rejected(response.status)
                status = response.status
                if status not in [200, 201]:
                    error_text = await response.text()
                    logger.error(f"Papra upload failed: {status} - {error_text}")
                    duplicate = _is_document_already_exists(status, error_text)
                    if not duplicate:
                        raise PapraUploadError(
                            f"Upload failed with status {status}: {error_text}",
                            upstream_status=status,
                        )
                else:
                    result = await response.json()

            if duplicate:
                return await self._reuse_existing_document(file_data, filename)

            # Papra returns {"document": {"id": "doc_xxx", ...}}
            doc_data = result.get("document", {}) if isinstance(result, dict) else {}
            doc_id = (
                doc_data.get("id")
                or (result.get("id") if isinstance(result, dict) else None)
                or (result.get("documentId") if isinstance(result, dict) else None)
                or (result.get("document_id") if isinstance(result, dict) else None)
            )
            if not doc_id:
                logger.error(f"Papra upload response missing document ID: {result}")
                raise PapraUploadError("No document ID returned from Papra upload")

            logger.info(f"Document uploaded to Papra: {filename} -> {doc_id}")
            return {"document_id": str(doc_id), "metadata": doc_data or result}

        except aiohttp.ClientError as e:
            logger.error(f"Papra upload connection error: {e}")
            raise PapraConnectionError(f"Connection error during upload: {e}")
        except (PapraUploadError, PapraClientAuthError, PapraClientError):
            raise
        except Exception as e:
            logger.error(f"Unexpected Papra upload error: {e}")
            raise PapraUploadError(f"Upload error: {e}")

    async def _reuse_existing_document(self, file_data: bytes, filename: str) -> dict:
        """Return the Papra document that already holds these bytes."""
        sha256 = hashlib.sha256(file_data).hexdigest()
        try:
            existing = await self.find_document_by_sha256(sha256, filename=filename)
        except PapraClientAuthError:
            logger.warning(
                "Papra duplicate lookup was refused because the API key cannot list documents",
                extra={
                    LogFields.CATEGORY: "app",
                    LogFields.EVENT: "papra_duplicate_lookup_forbidden",
                },
            )
            raise PapraDuplicateDocumentError(
                "Document already exists in Papra and could not be listed",
                integration_message=PAPRA_DUPLICATE_READ_PERMISSION_MESSAGE,
            )
        except PapraClientError as lookup_error:
            logger.warning(
                "Papra duplicate lookup failed",
                extra={
                    LogFields.CATEGORY: "app",
                    LogFields.EVENT: "papra_duplicate_lookup_failed",
                    LogFields.ERROR: str(lookup_error),
                },
            )
            existing = None

        doc_id = existing.get("id") if isinstance(existing, dict) else None
        if doc_id:
            logger.info(
                "Reusing existing Papra document",
                extra={
                    LogFields.CATEGORY: "app",
                    LogFields.EVENT: "papra_document_reused",
                    "papra_document_id": str(doc_id),
                },
            )
            return {
                "document_id": str(doc_id),
                "metadata": existing,
                "reused": True,
            }

        raise PapraDuplicateDocumentError("Document already exists in Papra")

    async def find_document_by_sha256(
        self, sha256: str, filename: Optional[str] = None
    ) -> Optional[dict]:
        """Find the organisation document whose content hash is ``sha256``."""
        wanted = sha256.strip().lower()
        if filename:
            matched = await self._scan_documents_for_hash(
                wanted,
                query=quoted_papra_filename_query(filename),
                max_pages=_PAPRA_DUPLICATE_SCAN_MAX_PAGES,
            )
            if matched:
                return matched
        return await self._scan_documents_for_hash(
            wanted, query="", max_pages=_PAPRA_DUPLICATE_SCAN_MAX_PAGES
        )

    async def _scan_documents_for_hash(
        self, wanted: str, query: str, max_pages: int
    ) -> Optional[dict]:
        """Page Papra documents and return the first hash match."""
        page = 0
        seen = 0
        while page < max_pages:
            result = await self.search_documents(
                query=query, page=page, page_size=_PAPRA_LIST_PAGE_SIZE
            )
            documents = result.get("documents") or []
            for item in documents:
                document = _as_document(item)
                if _document_sha256(document) == wanted and document.get("id"):
                    return document
            seen += len(documents)
            total = result.get("documentsCount")
            if not documents:
                return None
            if isinstance(total, int) and total > 0:
                if seen >= total:
                    return None
            elif len(documents) < _PAPRA_LIST_PAGE_SIZE:
                return None
            page += 1
        logger.warning(
            "Stopped looking for Papra document after the duplicate scan page limit",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "papra_duplicate_scan_capped",
                LogFields.COUNT: max_pages,
            },
        )
        return None

    async def download_document(self, document_id: str) -> bytes:
        """
        Download a document by ID.

        Args:
            document_id: The document ID to download

        Returns:
            Document content as bytes

        Raises:
            PapraClientError: If download fails
        """
        await self._ensure_session()

        try:
            url = self._org_url(f"/documents/{document_id}/file")

            async with self._session.get(url) as response:
                if response.status == 404:
                    raise PapraClientError(f"Document {document_id} not found")
                if response.status == 403:
                    raise PapraClientError(f"Access denied to document {document_id}")
                if response.status != 200:
                    raise PapraClientError(
                        f"Download failed with status {response.status}"
                    )

                content = await response.read()
                logger.debug(
                    f"Downloaded Papra document {document_id}: {len(content)} bytes"
                )
                return content

        except aiohttp.ClientError as e:
            logger.error(f"Papra download connection error: {e}")
            raise PapraConnectionError(f"Connection error during download: {e}")

    async def delete_document(self, document_id: str) -> bool:
        """
        Delete a document by ID.

        Args:
            document_id: The document ID to delete

        Returns:
            True if deletion successful

        Raises:
            PapraClientError: If deletion fails
        """
        await self._ensure_session()

        try:
            url = self._org_url(f"/documents/{document_id}")

            async with self._session.delete(url) as response:
                if response.status == 404:
                    logger.warning(
                        f"Papra document {document_id} not found for deletion"
                    )
                    return True  # Already gone
                if response.status == 403:
                    raise PapraClientError(
                        "Papra refused the delete (HTTP 403)",
                        integration_message=PAPRA_DELETE_PERMISSION_MESSAGE,
                        integration_code=IntegrationErrorCode.DELETE_PERMISSION_DENIED,
                        upstream_status=403,
                    )
                _raise_if_token_rejected(response.status)
                if response.status not in [200, 204]:
                    raise PapraClientError(
                        f"Delete failed with status {response.status}",
                        upstream_status=response.status,
                    )

                logger.info(f"Papra document {document_id} deleted successfully")
                return True

        except aiohttp.ClientError as e:
            logger.error(f"Papra delete connection error: {e}")
            raise PapraConnectionError(f"Connection error during delete: {e}") from e

    async def search_documents(
        self, query: str = "", page: int = 0, page_size: int = 20
    ) -> dict:
        """
        Search or list documents in the organization.

        Args:
            query: Optional search query string; empty string returns all documents.
            page: Zero-based page index.
            page_size: Number of documents per page.

        Returns:
            Dict with ``documents`` list and ``documentsCount`` integer as returned
            by the Papra API.

        Raises:
            PapraClientError: If the request fails.
        """
        await self._ensure_session()

        try:
            params = {
                "pageIndex": page,
                "pageSize": page_size,
            }
            if query:
                params["searchQuery"] = query

            url = self._org_url("/documents")
            logger.debug(
                f"Searching Papra documents: query={query!r} page={page} page_size={page_size}"
            )

            async with self._session.get(url, params=params) as response:
                _raise_if_token_rejected(response.status)
                if response.status != 200:
                    error_text = await response.text()
                    raise PapraClientError(
                        f"Document search failed with status {response.status}: {error_text}",
                        upstream_status=response.status,
                    )

                data = await response.json()
                # Normalise to always return the expected shape
                if isinstance(data, dict):
                    return {
                        "documents": data.get("documents", []),
                        "documentsCount": data.get("documentsCount", 0),
                    }
                # Unexpected shape – return empty
                logger.warning(f"Unexpected Papra search response shape: {type(data)}")
                return {"documents": [], "documentsCount": 0}

        except aiohttp.ClientError as e:
            logger.error(f"Papra search connection error: {e}")
            raise PapraConnectionError(f"Connection error during document search: {e}")
        except PapraClientError:
            raise
        except Exception as e:
            logger.error(f"Unexpected Papra search error: {e}")
            raise PapraClientError(f"Document search error: {e}")

    async def get_document_info(self, document_id: str) -> Optional[dict]:
        """
        Get document metadata.

        Args:
            document_id: The document ID

        Returns:
            Document metadata dict or None if not found
        """
        await self._ensure_session()

        try:
            url = self._org_url(f"/documents/{document_id}")

            async with self._session.get(url) as response:
                if response.status == 404:
                    return None
                _raise_if_token_rejected(response.status)
                if response.status != 200:
                    raise PapraClientError(
                        f"Get info failed with status {response.status}",
                        upstream_status=response.status,
                    )

                data = await response.json()
                # Papra returns {"document": {...}}
                if isinstance(data, dict) and "document" in data:
                    return data["document"]
                return data

        except aiohttp.ClientError as e:
            logger.error(f"Papra get info connection error: {e}")
            raise PapraConnectionError(f"Connection error getting document info: {e}")


def create_papra_client(
    url: str, encrypted_token: str, organization_id: str, user_id: int = None
) -> PapraClient:
    """
    Factory function to create a PapraClient from encrypted credentials.

    Args:
        url: Papra instance URL
        encrypted_token: Encrypted API token
        organization_id: Organization ID
        user_id: User ID for logging context

    Returns:
        PapraClient instance
    """
    from app.services.papra_auth import create_papra_auth

    auth = create_papra_auth(
        url=url,
        encrypted_token=encrypted_token,
        organization_id=organization_id,
        user_id=user_id,
    )

    return PapraClient(auth)
