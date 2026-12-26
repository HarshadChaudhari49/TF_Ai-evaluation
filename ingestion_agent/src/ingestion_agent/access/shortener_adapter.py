"""Link-shortener accessibility checks: resolve the redirect (through the same
safe, SSRF-guarded redirect follower every other adapter uses - this does not
blindly trust the shortener), then re-classify and re-check whatever it
actually leads to, so a shortener pointing at Drive gets real Drive handling
rather than a generic guess.

The `original_url` is always preserved; `resolved_url` records where it led.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Callable

from . import direct_adapter, http_utils as http
from .common import from_probe_error, normalize_url
from .status import AccessCheckResult, MANUAL_REVIEW_REQUIRED, NOT_FOUND, RESTRICTED, TEMPORARILY_UNAVAILABLE

Redispatch = Callable[[str], AccessCheckResult]


def check(url: str, *, transport: http.TransportFn | None = None, redispatch: Redispatch | None = None) -> AccessCheckResult:
    normalized = normalize_url(url)
    result = http.probe(url, method="HEAD", transport=transport)
    if not result.ok:
        return replace(from_probe_error(url, "link_shortener", result), normalized_url=normalized)

    if result.final_url != url and redispatch is not None:
        resolved = redispatch(result.final_url)
        return AccessCheckResult(
            original_url=url, normalized_url=normalized, platform=resolved.platform,
            access_status=resolved.access_status, http_status=resolved.http_status,
            authentication_required=resolved.authentication_required,
            download_method=resolved.download_method, resolved_url=result.final_url,
            error_code=resolved.error_code, error_detail=resolved.error_detail,
        )

    if result.final_url != url:
        # resolved to a distinct destination but no redispatch callback was supplied
        # (e.g. direct unit testing of this adapter): fall back to a generic check.
        generic = direct_adapter.check(result.final_url, transport=transport, platform="link_shortener")
        return replace(generic, original_url=url, normalized_url=normalized, resolved_url=result.final_url)

    status = result.status
    if status in (200, 206):
        return AccessCheckResult(url, normalized, "link_shortener", MANUAL_REVIEW_REQUIRED, status, False,
                                  None, result.final_url, "NO_REDIRECT_RESOLVED",
                                  "shortener responded without redirecting anywhere distinct; manual check needed")
    if status == 404:
        return AccessCheckResult(url, normalized, "link_shortener", NOT_FOUND, status, False,
                                  None, result.final_url, "HTTP_404", None)
    if status in (401, 403):
        return AccessCheckResult(url, normalized, "link_shortener", RESTRICTED, status, True,
                                  None, result.final_url, f"HTTP_{status}", None)
    if status in (429, 500, 502, 503, 504):
        return AccessCheckResult(url, normalized, "link_shortener", TEMPORARILY_UNAVAILABLE, status, False,
                                  None, result.final_url, f"HTTP_{status}", None)
    return AccessCheckResult(url, normalized, "link_shortener", MANUAL_REVIEW_REQUIRED, status, False,
                              None, result.final_url, "UNEXPECTED_STATUS", f"unexpected HTTP {status}")
