"""OneDrive / SharePoint accessibility checks.

Generic reachability + redirect + content-type inspection only. A genuine
permission determination - "is this file actually shared with anyone with
the link, or just with specific people" - requires the Microsoft Graph API
(`GET /drives/{drive-id}/items/{item-id}` with an OAuth app registration),
which this agent does not have. That gap is reported explicitly via
MANUAL_REVIEW_REQUIRED rather than guessed at.
"""

from __future__ import annotations

from dataclasses import replace

from . import http_utils as http
from .common import from_probe_error, normalize_url, redirected_to_signin
from .status import (
    ACCESSIBLE_PUBLIC, AccessCheckResult, LOGIN_REQUIRED, MANUAL_REVIEW_REQUIRED, NOT_FOUND,
    RESTRICTED, TEMPORARILY_UNAVAILABLE,
)


def check(url: str, *, transport: http.TransportFn | None = None) -> AccessCheckResult:
    normalized = normalize_url(url)
    result = http.probe(url, method="GET", transport=transport)
    if not result.ok:
        return replace(from_probe_error(url, "onedrive", result), normalized_url=normalized)

    status = result.status
    if status in (200, 206):
        if redirected_to_signin(result.final_url):
            return AccessCheckResult(url, normalized, "onedrive", LOGIN_REQUIRED, status, True,
                                      None, result.final_url, None, "redirected to Microsoft sign-in")
        ctype = http.get_header(result.headers, "Content-Type").split(";")[0].strip().lower()
        if ctype == "text/html":
            return AccessCheckResult(url, normalized, "onedrive", MANUAL_REVIEW_REQUIRED, status, False,
                                      None, result.final_url, "VIEWER_PAGE",
                                      "reachable but the response is an HTML viewer page; OneDrive/SharePoint "
                                      "permission state cannot be confirmed without Microsoft Graph API access")
        return AccessCheckResult(url, normalized, "onedrive", ACCESSIBLE_PUBLIC, status, False,
                                  "direct_http", result.final_url, None, None)
    if status in (401, 403):
        return AccessCheckResult(url, normalized, "onedrive", RESTRICTED, status, True,
                                  None, result.final_url, f"HTTP_{status}", None)
    if status == 404:
        return AccessCheckResult(url, normalized, "onedrive", NOT_FOUND, status, False,
                                  None, result.final_url, "HTTP_404", None)
    if status in (429, 500, 502, 503, 504):
        return AccessCheckResult(url, normalized, "onedrive", TEMPORARILY_UNAVAILABLE, status, False,
                                  None, result.final_url, f"HTTP_{status}", None)
    return AccessCheckResult(url, normalized, "onedrive", MANUAL_REVIEW_REQUIRED, status, False,
                              None, result.final_url, "UNEXPECTED_STATUS", f"unexpected HTTP {status}")
