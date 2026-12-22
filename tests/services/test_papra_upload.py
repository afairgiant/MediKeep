"""Papra uploads reuse a document the organisation already holds."""

import hashlib
from types import SimpleNamespace

import pytest

from app.core.http.integration_errors import IntegrationErrorCode
from app.services.papra_client import (
    PAPRA_DUPLICATE_READ_PERMISSION_MESSAGE,
    PAPRA_DUPLICATE_UNRESOLVED_MESSAGE,
    PapraClient,
    PapraDuplicateDocumentError,
    PapraUploadError,
    build_papra_upload_payload,
    utf8_file_content_disposition,
)

CONTENT = b"%PDF-1.4 duplicate"
DIGEST = hashlib.sha256(CONTENT).hexdigest()
GEORGIAN_NAME = "ავერსი - ეზოფაგოგასტროდუოდენოსკოპია - 09:09:2026.pdf"
ALREADY_EXISTS = (
    '{"error":{"message":"Document already exists.","code":"document.already_exists"}}'
)


class _FakeResponse:
    def __init__(self, status, body="", json_body=None):
        self.status = status
        self._body = body
        self._json = json_body

    async def json(self):
        return self._json

    async def text(self):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _FakeSession:
    def __init__(self, post_response, get_responses=None):
        self._post_response = post_response
        self._get_responses = list(get_responses or [])
        self.get_calls = []

    def post(self, *args, **kwargs):
        return self._post_response

    def get(self, *args, **kwargs):
        self.get_calls.append(kwargs.get("params"))
        if not self._get_responses:
            raise AssertionError("unexpected Papra list request")
        return self._get_responses.pop(0)

    async def close(self):
        return None


def _client(session) -> PapraClient:
    client = PapraClient(
        SimpleNamespace(url="http://papra.test", organization_id="org_1")
    )
    client._session = session
    return client


def _list_page(documents, count=None):
    return _FakeResponse(
        200,
        json_body={
            "documents": documents,
            "documentsCount": count if count is not None else len(documents),
        },
    )


@pytest.mark.asyncio
async def test_successful_upload_returns_the_new_document_id():
    session = _FakeSession(
        _FakeResponse(201, json_body={"document": {"id": "doc_new"}})
    )

    result = await _client(session).upload_document(CONTENT, "scan.pdf")

    assert result["document_id"] == "doc_new"
    assert result.get("reused") is not True
    assert session.get_calls == []


@pytest.mark.asyncio
async def test_duplicate_upload_reuses_the_document_with_the_same_hash():
    session = _FakeSession(
        _FakeResponse(409, body=ALREADY_EXISTS),
        get_responses=[
            _list_page(
                [
                    {
                        "id": "doc_other",
                        "originalSha256Hash": "0" * 64,
                    },
                    {
                        "id": "doc_existing",
                        "originalSha256Hash": DIGEST.upper(),
                    },
                ]
            )
        ],
    )

    result = await _client(session).upload_document(CONTENT, "scan.pdf")

    assert result == {
        "document_id": "doc_existing",
        "metadata": {
            "id": "doc_existing",
            "originalSha256Hash": DIGEST.upper(),
        },
        "reused": True,
    }
    assert session.get_calls[0]["searchQuery"] == "scan.pdf"


@pytest.mark.asyncio
async def test_duplicate_upload_pages_until_the_hash_is_found():
    session = _FakeSession(
        _FakeResponse(409, body=ALREADY_EXISTS),
        get_responses=[
            _list_page([]),
            _list_page(
                [{"id": "doc_other", "originalSha256Hash": "1" * 64}],
                count=2,
            ),
            _list_page(
                [{"id": "doc_existing", "originalSha256Hash": DIGEST}],
                count=2,
            ),
        ],
    )

    result = await _client(session).upload_document(CONTENT, "scan.pdf")

    assert result["document_id"] == "doc_existing"
    assert session.get_calls[0]["searchQuery"] == "scan.pdf"
    assert [call.get("searchQuery") for call in session.get_calls[1:]] == [None, None]
    assert [call["pageIndex"] for call in session.get_calls] == [0, 0, 1]


@pytest.mark.asyncio
async def test_duplicate_filename_search_falls_back_to_a_capped_scan():
    session = _FakeSession(
        _FakeResponse(409, body=ALREADY_EXISTS),
        get_responses=[
            _list_page(
                [{"id": "doc_other", "originalSha256Hash": "1" * 64, "name": "scan.pdf"}]
            ),
            _list_page(
                [
                    {
                        "id": "doc_existing",
                        "originalSha256Hash": DIGEST,
                        "name": "other.pdf",
                    }
                ]
            ),
        ],
    )

    result = await _client(session).upload_document(CONTENT, "scan.pdf")

    assert result["document_id"] == "doc_existing"
    assert session.get_calls[0]["searchQuery"] == "scan.pdf"
    assert "searchQuery" not in session.get_calls[1]


@pytest.mark.asyncio
async def test_duplicate_without_a_match_is_a_coded_error():
    session = _FakeSession(
        _FakeResponse(409, body=ALREADY_EXISTS),
        get_responses=[_list_page([]), _list_page([])],
    )

    with pytest.raises(PapraDuplicateDocumentError) as raised:
        await _client(session).upload_document(CONTENT, "scan.pdf")

    assert raised.value.integration_code == IntegrationErrorCode.DUPLICATE_DOCUMENT
    assert raised.value.integration_message == PAPRA_DUPLICATE_UNRESOLVED_MESSAGE
    assert ALREADY_EXISTS not in str(raised.value.integration_message)


@pytest.mark.asyncio
async def test_duplicate_lookup_without_read_permission_says_so():
    session = _FakeSession(
        _FakeResponse(409, body=ALREADY_EXISTS),
        get_responses=[_FakeResponse(403, body="forbidden")],
    )

    with pytest.raises(PapraDuplicateDocumentError) as raised:
        await _client(session).upload_document(CONTENT, "scan.pdf")

    assert raised.value.integration_message == PAPRA_DUPLICATE_READ_PERMISSION_MESSAGE


def test_utf8_filename_uses_rfc5987_filename_star():
    disposition = utf8_file_content_disposition(GEORGIAN_NAME)

    assert 'filename="' in disposition
    assert "filename*=UTF-8''" in disposition
    assert "%E1%83%90" in disposition
    assert GEORGIAN_NAME not in disposition.split("filename*=", 1)[0]


@pytest.mark.asyncio
async def test_upload_payload_keeps_the_unicode_filename():
    payload = build_papra_upload_payload(
        CONTENT, GEORGIAN_NAME, "application/pdf", title=GEORGIAN_NAME
    )

    class _Writer:
        def __init__(self):
            self.buf = bytearray()

        async def write(self, data):
            self.buf.extend(data)

    writer = _Writer()
    await payload.write(writer)
    body = bytes(writer.buf).decode("utf-8")

    assert "filename*=UTF-8''" in body
    assert "%E1%83%90%E1%83%95%E1%83%94%E1%83%A0%E1%83%A1%E1%83%98" in body
    # aiohttp's default quoting must not be what Papra stores as the document name.
    assert 'filename="%E1%83%90' not in body


@pytest.mark.asyncio
async def test_other_conflict_status_is_still_an_upload_error():
    session = _FakeSession(
        _FakeResponse(
            409,
            body='{"error":{"message":"Something else.","code":"document.conflict"}}',
        )
    )

    with pytest.raises(PapraUploadError) as raised:
        await _client(session).upload_document(CONTENT, "scan.pdf")

    assert not isinstance(raised.value, PapraDuplicateDocumentError)
    assert raised.value.upstream_status == 409
    assert session.get_calls == []


@pytest.mark.asyncio
async def test_conflict_without_a_papra_code_is_not_treated_as_duplicate():
    session = _FakeSession(
        _FakeResponse(409, body="<html>conflict</html>"),
    )

    with pytest.raises(PapraUploadError) as raised:
        await _client(session).upload_document(CONTENT, "scan.pdf")

    assert not isinstance(raised.value, PapraDuplicateDocumentError)
    assert raised.value.upstream_status == 409
    assert session.get_calls == []
