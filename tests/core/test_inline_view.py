import pytest

from app.core.http.inline_view import view_disposition_and_headers


@pytest.mark.parametrize(
    "content_type",
    [
        "text/plain",
        "text/csv",
        "application/json",
        "image/png",
        "image/jpg",
        "IMAGE/PNG",
        "text/plain; charset=utf-8",
    ],
)
def test_passive_types_open_inline_sandboxed(content_type):
    disposition, headers = view_disposition_and_headers(content_type)

    assert disposition == "inline"
    assert headers["Content-Security-Policy"] == "sandbox"


@pytest.mark.parametrize("content_type", ["application/pdf", "video/mp4", "audio/mpeg"])
def test_browser_player_types_open_inline_without_sandbox(content_type):
    disposition, headers = view_disposition_and_headers(content_type)

    assert disposition == "inline"
    assert "Content-Security-Policy" not in headers


@pytest.mark.parametrize(
    "content_type",
    [
        "text/xml",
        "application/xml",
        "text/html",
        "TEXT/HTML; charset=utf-8",
        "application/xhtml+xml",
        "application/rss+xml",
        "image/svg+xml",
        "text/javascript",
        "multipart/x-mixed-replace",
        "application/octet-stream",
        "text/html, image/png",
        "application/pdf;,text/html",
        "video/mp4; a=b, text/html",
        "image/png;,text/html",
        "pdf",
        "",
        None,
    ],
)
def test_other_types_download_sandboxed(content_type):
    disposition, headers = view_disposition_and_headers(content_type)

    assert disposition == "attachment"
    assert headers["Content-Security-Policy"] == "sandbox"


@pytest.mark.parametrize("content_type", ["application/pdf", "image/png", "text/html"])
def test_every_type_gets_the_common_headers(content_type):
    _, headers = view_disposition_and_headers(content_type)

    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "SAMEORIGIN"
    assert headers["Cache-Control"] == "no-cache"
