"""Decide how the browser may handle a stored attachment opened for viewing."""

from typing import Dict, Optional, Tuple

# Shown by a built-in browser viewer that a CSP sandbox can break
_PLAYER_TYPES = frozenset(
    {
        "application/pdf",
        "audio/mp3",
        "audio/mp4",
        "audio/mpeg",
        "audio/wav",
        "audio/x-m4a",
        "audio/x-wav",
        "video/avi",
        "video/mp4",
        "video/quicktime",
        "video/webm",
        "video/x-msvideo",
    }
)

# Only add types that browsers never run script from
_PASSIVE_TYPES = frozenset(
    {
        "application/json",
        "image/bmp",
        "image/gif",
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/tiff",
        "image/webp",
        "text/csv",
        "text/plain",
    }
)


def view_disposition_and_headers(
    content_type: Optional[str],
) -> Tuple[str, Dict[str, str]]:
    """Content-Disposition type and security headers for viewing an attachment.

    Pass the exact content type the response will send, after any guessing or
    override; checking an earlier value lets active content through.
    """
    content_type = content_type or ""
    mime = content_type.split(";", 1)[0].strip().lower()
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "SAMEORIGIN",
        "Cache-Control": "no-cache",
    }
    # Browsers split Content-Type on commas and use the last type
    is_single_type = "," not in content_type
    if is_single_type and mime in _PLAYER_TYPES:
        return "inline", headers

    headers["Content-Security-Policy"] = "sandbox"
    if is_single_type and mime in _PASSIVE_TYPES:
        return "inline", headers
    return "attachment", headers
