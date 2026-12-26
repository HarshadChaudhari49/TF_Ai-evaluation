"""Generic direct-HTTP accessibility check: used for the 'other'/unrecognised
platform bucket, and as the fallback once a shortener's destination has been
resolved but doesn't match a richer, platform-specific adapter.
"""

from __future__ import annotations

from dataclasses import replace

from . import http_utils as http
from .common import from_probe_error, normalize_url
from .status import (
    ACCESSIBLE_PUBLIC, AccessCheckResult, MANUAL_REVIEW_REQUIRED, NOT_FOUND, RESTRICTED,
    TEMPORARILY_UNAVAILABLE,
)

_DOCUMENT_MIME_PREFIXES = (
    "application/pdf", "application/msword", "application/vnd.openxmlformats-officedocument",
    "application/vnd.ms-powerpoint", "application/vnd.ms-excel",
)


def check(url: str, *, transport: http.TransportFn | None = None, platform: str = "other") -> AccessCheckResult:
    normalized = normalize_url(url)
    result = http.probe(url, method="GET", transport=transport)
    if not result.ok:
        return replace(from_probe_error(url, platform, result), normalized_url=normalized)

    status = result.status
    if status in (200, 206):
        ctype = http.get_header(result.headers, "Content-Type").split(";")[0].strip().lower()
        if any(ctype.startswith(p) for p in _DOCUMENT_MIME_PREFIXES):
            return AccessCheckResult(url, normalized, platform, ACCESSIBLE_PUBLIC, status, False,
                                      "direct_http", result.final_url, None, None)
        if ctype == "text/html":
            return AccessCheckResult(url, normalized, platform, MANUAL_REVIEW_REQUIRED, status, False,
                                      None, result.final_url, "HTML_PAGE_NOT_DOCUMENT",
                                      "reachable but the response is an HTML page, not a document file")
        return AccessCheckResult(url, normalized, platform, MANUAL_REVIEW_REQUIRED, status, False,
                                  None, result.final_url, "UNKNOWN_CONTENT_TYPE", f"unrecognised content-type {ctype!r}")
    if status in (401, 403):
        return AccessCheckResult(url, normalized, platform, RESTRICTED, status, True,
                                  None, result.final_url, f"HTTP_{status}", None)
    if status == 404:
        return AccessCheckResult(url, normalized, platform, NOT_FOUND, status, False,
                                  None, result.final_url, "HTTP_404", None)
    if status in (429, 500, 502, 503, 504):
        return AccessCheckResult(url, normalized, platform, TEMPORARILY_UNAVAILABLE, status, False,
                                  None, result.final_url, f"HTTP_{status}", None)
    return AccessCheckResult(url, normalized, platform, MANUAL_REVIEW_REQUIRED, status, False,
                              None, result.final_url, "UNEXPECTED_STATUS", f"unexpected HTTP {status}")
