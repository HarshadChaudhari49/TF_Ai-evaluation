"""Canva accessibility checks.

Canva share pages are client-side rendered (a React app): a static HTTP GET
only ever sees the initial HTML shell, not the actual design content or a
reliable login/permission signal. This can detect an explicit redirect to
Canva's login page or obvious sign-in text in that shell, but otherwise
reports MANUAL_REVIEW_REQUIRED rather than claim a confidence the check does
not have. A genuine export check needs the Canva Connect API with OAuth,
which this agent does not have.
"""

from __future__ import annotations

from dataclasses import replace

from . import http_utils as http
from .common import from_probe_error, normalize_url
from .status import (
    AccessCheckResult, LOGIN_REQUIRED, MANUAL_REVIEW_REQUIRED, NOT_FOUND, RESTRICTED,
    TEMPORARILY_UNAVAILABLE,
)

_LOGIN_MARKERS = (b"log in to canva", b"sign in to canva")


def check(url: str, *, transport: http.TransportFn | None = None) -> AccessCheckResult:
    normalized = normalize_url(url)
    result = http.probe(url, method="GET", transport=transport)
    if not result.ok:
        return replace(from_probe_error(url, "canva", result), normalized_url=normalized)

    status = result.status
    if status in (200, 206):
        body_lower = result.body_prefix.lower()
        if "canva.com/login" in result.final_url or any(m in body_lower for m in _LOGIN_MARKERS):
            return AccessCheckResult(url, normalized, "canva", LOGIN_REQUIRED, status, True,
                                      None, result.final_url, None, "design page redirected to, or asked for, Canva sign-in")
        return AccessCheckResult(url, normalized, "canva", MANUAL_REVIEW_REQUIRED, status, False,
                                  None, result.final_url, "JS_RENDERED_PAGE",
                                  "Canva share pages are client-side rendered; a static HTTP check cannot confirm "
                                  "the design is viewable/exportable without authenticated Canva API access")
    if status == 404:
        return AccessCheckResult(url, normalized, "canva", NOT_FOUND, status, False,
                                  None, result.final_url, "HTTP_404", None)
    if status in (401, 403):
        return AccessCheckResult(url, normalized, "canva", RESTRICTED, status, True,
                                  None, result.final_url, f"HTTP_{status}", None)
    if status in (429, 500, 502, 503, 504):
        return AccessCheckResult(url, normalized, "canva", TEMPORARILY_UNAVAILABLE, status, False,
                                  None, result.final_url, f"HTTP_{status}", None)
    return AccessCheckResult(url, normalized, "canva", MANUAL_REVIEW_REQUIRED, status, False,
                              None, result.final_url, "UNEXPECTED_STATUS", f"unexpected HTTP {status}")
