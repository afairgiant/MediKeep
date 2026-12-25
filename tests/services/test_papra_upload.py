"""Papra uploads reuse a document the organisation already holds."""

import hashlib
from types import SimpleNamespace
from urllib.parse import quote, unquote

import pytest

from app.core.http.integration_errors import IntegrationErrorCode
from app.services.papra_client import (
    PAPRA_DUPLICATE_READ_PERMISSION_MESSAGE,
    PAPRA_DUPLICATE_UNRESOLVED_MESSAGE,
    PapraClient,
    PapraDuplicateDocumentError,
    PapraUploadError,
    _PAPRA_DUPLICATE_SCAN_MAX_PAGES,
    build_papra_upload_payload,
    quoted_papra_filename_query,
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


class _PagedSession(_FakeSession):
    """Return list pages by search query and page index."""

    def __init__(self, post_response, pages_by_query):
        super().__init__(post_response)
        self._pages_by_query = pages_by_query

    def get(self, *args, **kwargs):
        params = kwargs.get("params") or {}
        self.get_calls.append(params)
        query = params.get("searchQuery") or ""
        page = params.get("pageIndex", 0)
        pages = self._pages_by_query.get(query) or []
        if page >= len(pages):
            raise AssertionError(f"unexpected Papra list page {page} for {query!r}")
        return pages[page]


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


def _nonmatching_page(index, count):
    return _list_page(
        [{"id": f"doc_other_{index}", "originalSha256Hash": "1" * 64}],
        count=count,
    )


def _decoded_filename_star(disposition: str) -> str:
    marker = "filename*=UTF-8''"
    assert marker in disposition
    encoded = disposition.split(marker, 1)[1]
    assert encoded.isascii()
    assert encoded.startswith(quote("ავერსი", safe=""))
    return unquote(encoded)


def _file_content_disposition(body: str) -> str:
    for line in body.splitlines():
        if line.lower().startswith("content-disposition:") and 'name="file"' in line:
            return line.split(":", 1)[1].strip()
    raise AssertionError("file Content-Disposition missing")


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
    assert session.get_calls[0]["searchQuery"] == '"scan.pdf"'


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
    assert session.get_calls[0]["searchQuery"] == '"scan.pdf"'
    assert [call.get("searchQuery") for call in session.get_calls[1:]] == [None, None]
    assert [call["pageIndex"] for call in session.get_calls] == [0, 0, 1]


@pytest.mark.asyncio
async def test_duplicate_filename_search_falls_back_when_the_hash_is_on_another_name():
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
    assert session.get_calls[0]["searchQuery"] == '"scan.pdf"'
    assert "searchQuery" not in session.get_calls[1]


@pytest.mark.asyncio
async def test_duplicate_filename_search_falls_back_to_a_capped_scan():
    remaining = _PAPRA_DUPLICATE_SCAN_MAX_PAGES + 1
    late_match = _list_page(
        [{"id": "doc_existing", "originalSha256Hash": DIGEST}],
        count=remaining,
    )
    filename_pages = [
        _nonmatching_page(index, remaining)
        for index in range(_PAPRA_DUPLICATE_SCAN_MAX_PAGES)
    ] + [late_match]
    fallback_pages = [
        _nonmatching_page(index + 10, remaining)
        for index in range(_PAPRA_DUPLICATE_SCAN_MAX_PAGES)
    ] + [late_match]
    session = _PagedSession(
        _FakeResponse(409, body=ALREADY_EXISTS),
        {'"scan.pdf"': filename_pages, "": fallback_pages},
    )

    with pytest.raises(PapraDuplicateDocumentError) as raised:
        await _client(session).upload_document(CONTENT, "scan.pdf")

    assert raised.value.integration_code == IntegrationErrorCode.DUPLICATE_DOCUMENT
    assert raised.value.integration_message == PAPRA_DUPLICATE_UNRESOLVED_MESSAGE
    assert len(session.get_calls) == _PAPRA_DUPLICATE_SCAN_MAX_PAGES * 2
    assert [call.get("searchQuery") for call in session.get_calls] == (
        ['"scan.pdf"'] * _PAPRA_DUPLICATE_SCAN_MAX_PAGES
        + [None] * _PAPRA_DUPLICATE_SCAN_MAX_PAGES
    )
    assert [call["pageIndex"] for call in session.get_calls] == list(
        range(_PAPRA_DUPLICATE_SCAN_MAX_PAGES)
    ) * 2


@pytest.mark.asyncio
async def test_duplicate_lookup_quotes_filenames_that_contain_colons():
    session = _FakeSession(
        _FakeResponse(409, body=ALREADY_EXISTS),
        get_responses=[
            _list_page(
                [
                    {
                        "id": "doc_existing",
                        "originalSha256Hash": DIGEST,
                        "name": GEORGIAN_NAME,
                    }
                ]
            )
        ],
    )

    result = await _client(session).upload_document(CONTENT, GEORGIAN_NAME)

    assert result["document_id"] == "doc_existing"
    assert session.get_calls[0]["searchQuery"] == f'"{GEORGIAN_NAME}"'


def test_quoted_filename_query_escapes_backslashes_and_quotes():
    assert quoted_papra_filename_query('scan "a\\b".pdf') == '"scan \\"a\\\\b\\".pdf"'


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
    assert GEORGIAN_NAME not in disposition.split("filename*=", 1)[0]
    assert _decoded_filename_star(disposition) == GEORGIAN_NAME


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
    disposition = _file_content_disposition(body)

    assert _decoded_filename_star(disposition) == GEORGIAN_NAME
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
