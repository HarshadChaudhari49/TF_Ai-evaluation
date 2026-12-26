"""Google Drive / Docs / Slides / Sheets accessibility checks.

Drive files have a real direct-download endpoint (`uc?export=download`): a
successful, non-HTML response there means the raw bytes are directly
reachable, so it is ACCESSIBLE_PUBLIC. Google-native Docs/Slides/Sheets have
no raw bytes at all - they only exist through the `/export?format=...`
endpoint, so a successful response there is ACCESSIBLE_EXPORT_REQUIRED: the
content exists and is reachable, but a specific conversion mechanism (already
identified) must be used to retrieve it.

A 200 status is never trusted by itself: Google serves its sign-in and
"you need access" pages with HTTP 200, not 403, so the response is sniffed
for those cases before anything is called accessible.
"""

from __future__ import annotations

import re
from dataclasses import replace

from . import http_utils as http
from .common import from_probe_error, normalize_url, redirected_to_signin
from .status import (
    ACCESSIBLE_EXPORT_REQUIRED, ACCESSIBLE_PUBLIC, AccessCheckResult, INVALID_URL, LOGIN_REQUIRED,
    MANUAL_REVIEW_REQUIRED, NOT_FOUND, RESTRICTED, TEMPORARILY_UNAVAILABLE,
)

_FILE_ID = re.compile(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:[^#]*&)?id=)([\w-]{10,})")
_FOLDER_ID = re.compile(r"drive\.google\.com/drive/(?:u/\d+/)?folders/([\w-]{10,})")
_DOC_ID = re.compile(r"docs\.google\.com/(document|presentation|spreadsheets)/d/([\w-]{10,})")

_EXPORT_FORMAT = {"document": "pdf", "presentation": "pdf", "spreadsheets": "xlsx"}
_EXPORT_METHOD = {"document": "docs_export_pdf", "presentation": "slides_export_pdf", "spreadsheets": "sheets_export_xlsx"}
_EXPORT_PLATFORM = {"document": "google_docs", "presentation": "google_slides", "spreadsheets": "google_sheets"}

_ACCESS_DENIED_MARKERS = (b"you need access", b"request access", b"sign in to continue", b"doesn't exist")
_VIRUS_SCAN_MARKERS = (b"virus scan", b"can't scan this file")


def check(url: str, *, transport: http.TransportFn | None = None) -> AccessCheckResult:
    normalized = normalize_url(url)

    folder_m = _FOLDER_ID.search(url)
    if folder_m:
        return AccessCheckResult(url, normalized, "google_drive", MANUAL_REVIEW_REQUIRED, None, False,
                                  None, None, "FOLDER_LINK", "folder share: needs listing, not a single file")

    doc_m = _DOC_ID.search(url)
    if doc_m:
        kind, file_id = doc_m.groups()
        platform = _EXPORT_PLATFORM[kind]
        export_url = f"https://docs.google.com/{kind}/d/{file_id}/export?format={_EXPORT_FORMAT[kind]}"
        return _check_export(url, normalized, export_url, platform, _EXPORT_METHOD[kind], transport)

    file_m = _FILE_ID.search(url)
    if file_m:
        direct_url = f"https://drive.google.com/uc?export=download&id={file_m.group(1)}"
        return _check_drive_file(url, normalized, direct_url, transport)

    return AccessCheckResult(url, normalized, "google_drive", INVALID_URL, None, False, None, None,
                              "UNRECOGNIZED_GOOGLE_URL", "URL did not match any known Drive/Docs/Slides/Sheets pattern")


def _check_export(original_url, normalized, export_url, platform, method, transport):
    result = http.probe(export_url, method="GET", transport=transport)
    if not result.ok:
        err = from_probe_error(original_url, platform, result)
        return _with_normalized(err, normalized)

    status = result.status
    if status in (200, 206):
        if redirected_to_signin(result.final_url):
            return AccessCheckResult(original_url, normalized, platform, LOGIN_REQUIRED, status, True,
                                      None, result.final_url, None, "export endpoint redirected to Google sign-in")
        ctype = http.get_header(result.headers, "Content-Type").split(";")[0].strip().lower()
        if ctype == "text/html" and _matches_any(result.body_prefix, _ACCESS_DENIED_MARKERS):
            return AccessCheckResult(original_url, normalized, platform, RESTRICTED, status, True,
                                      None, result.final_url, None, "export endpoint returned an access-denied/sign-in page")
        return AccessCheckResult(original_url, normalized, platform, ACCESSIBLE_EXPORT_REQUIRED, status, False,
                                  method, result.final_url, None, None)
    if status in (401, 403):
        return AccessCheckResult(original_url, normalized, platform, RESTRICTED, status, True,
                                  None, result.final_url, f"HTTP_{status}", None)
    if status == 404:
        return AccessCheckResult(original_url, normalized, platform, NOT_FOUND, status, False,
                                  None, result.final_url, "HTTP_404", None)
    if status in (429, 500, 502, 503, 504):
        return AccessCheckResult(original_url, normalized, platform, TEMPORARILY_UNAVAILABLE, status, False,
                                  None, result.final_url, f"HTTP_{status}", None)
    return AccessCheckResult(original_url, normalized, platform, MANUAL_REVIEW_REQUIRED, status, False,
                              None, result.final_url, "UNEXPECTED_STATUS", f"unexpected HTTP {status}")


def _check_drive_file(original_url, normalized, direct_url, transport):
    result = http.probe(direct_url, method="GET", transport=transport)
    if not result.ok:
        err = from_probe_error(original_url, "google_drive", result)
        return _with_normalized(err, normalized)

    status = result.status
    if status in (200, 206):
        if redirected_to_signin(result.final_url):
            return AccessCheckResult(original_url, normalized, "google_drive", LOGIN_REQUIRED, status, True,
                                      None, result.final_url, None, "redirected to Google sign-in")
        ctype = http.get_header(result.headers, "Content-Type").split(";")[0].strip().lower()
        if ctype == "text/html":
            body_lower = result.body_prefix.lower()
            if _matches_any(result.body_prefix, _ACCESS_DENIED_MARKERS):
                return AccessCheckResult(original_url, normalized, "google_drive", RESTRICTED, status, True,
                                          None, result.final_url, None, "access-denied/sign-in page returned instead of the file")
            if _matches_any(result.body_prefix, _VIRUS_SCAN_MARKERS):
                return AccessCheckResult(original_url, normalized, "google_drive", MANUAL_REVIEW_REQUIRED, status, False,
                                          None, result.final_url, "VIRUS_SCAN_INTERSTITIAL",
                                          "large file needs a manual confirm step before it downloads")
            return AccessCheckResult(original_url, normalized, "google_drive", MANUAL_REVIEW_REQUIRED, status, False,
                                      None, result.final_url, "UNEXPECTED_HTML", "200 OK but response is an HTML page, not the file")
        return AccessCheckResult(original_url, normalized, "google_drive", ACCESSIBLE_PUBLIC, status, False,
                                  "drive_uc_export", result.final_url, None, None)
    if status in (401, 403):
        return AccessCheckResult(original_url, normalized, "google_drive", RESTRICTED, status, True,
                                  None, result.final_url, f"HTTP_{status}", None)
    if status == 404:
        return AccessCheckResult(original_url, normalized, "google_drive", NOT_FOUND, status, False,
                                  None, result.final_url, "HTTP_404", None)
    if status in (429, 500, 502, 503, 504):
        return AccessCheckResult(original_url, normalized, "google_drive", TEMPORARILY_UNAVAILABLE, status, False,
                                  None, result.final_url, f"HTTP_{status}", None)
    return AccessCheckResult(original_url, normalized, "google_drive", MANUAL_REVIEW_REQUIRED, status, False,
                              None, result.final_url, "UNEXPECTED_STATUS", f"unexpected HTTP {status}")


def _matches_any(body: bytes, markers: tuple[bytes, ...]) -> bool:
    lower = body.lower()
    return any(m in lower for m in markers)


def _with_normalized(result: AccessCheckResult, normalized: str) -> AccessCheckResult:
    return replace(result, normalized_url=normalized)
