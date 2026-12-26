"""Gemini Share link accessibility checks.

`share.gemini.google` has no documented public export mechanism and no known
API. Reachability alone does not confirm the shared content is a retrievable
document (vs. a chat transcript, an image, nothing at all). This always
reports MANUAL_REVIEW_REQUIRED on a successful response rather than claiming
a confidence this check cannot back up.
"""

from __future__ import annotations

from dataclasses import replace

from . import http_utils as http
from .common import from_probe_error, normalize_url
from .status import (
    AccessCheckResult, MANUAL_REVIEW_REQUIRED, NOT_FOUND, RESTRICTED, TEMPORARILY_UNAVAILABLE,
)


def check(url: str, *, transport: http.TransportFn | None = None) -> AccessCheckResult:
    normalized = normalize_url(url)
    result = http.probe(url, method="GET", transport=transport)
    if not result.ok:
        return replace(from_probe_error(url, "gemini_share", result), normalized_url=normalized)

    status = result.status
    if status in (200, 206):
        return AccessCheckResult(url, normalized, "gemini_share", MANUAL_REVIEW_REQUIRED, status, False,
                                  None, result.final_url, "UNDOCUMENTED_PLATFORM",
                                  "no documented public export mechanism; reachability does not confirm "
                                  "the shared content is a retrievable document")
    if status == 404:
        return AccessCheckResult(url, normalized, "gemini_share", NOT_FOUND, status, False,
                                  None, result.final_url, "HTTP_404", None)
    if status in (401, 403):
        return AccessCheckResult(url, normalized, "gemini_share", RESTRICTED, status, True,
                                  None, result.final_url, f"HTTP_{status}", None)
    if status in (429, 500, 502, 503, 504):
        return AccessCheckResult(url, normalized, "gemini_share", TEMPORARILY_UNAVAILABLE, status, False,
                                  None, result.final_url, f"HTTP_{status}", None)
    return AccessCheckResult(url, normalized, "gemini_share", MANUAL_REVIEW_REQUIRED, status, False,
                              None, result.final_url, "UNEXPECTED_STATUS", f"unexpected HTTP {status}")
