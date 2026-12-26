"""Helpers shared by every platform adapter, so each one only encodes what's
actually platform-specific."""

from __future__ import annotations

from urllib.parse import urlparse, urlunparse

from .http_utils import ProbeResult
from .status import (
    ACCESS_CHECK_FAILED, AccessCheckResult, MANUAL_REVIEW_REQUIRED, NOT_FOUND,
    RESTRICTED, TEMPORARILY_UNAVAILABLE,
)

SIGNIN_HOSTS = ("accounts.google.com", "login.microsoftonline.com", "login.live.com")


def normalize_url(url: str) -> str:
    """Canonical form of a submitted URL for comparison/display: lower-cased scheme/host,
    fragment dropped. Query/path are left alone - we don't know which params are load-bearing."""
    parsed = urlparse(url)
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path, parsed.params, parsed.query, ""))


def from_probe_error(original_url: str, platform: str, result: ProbeResult) -> AccessCheckResult:
    """Map a failed ProbeResult (network/SSRF/redirect-limit level failure) to a result."""
    resolved = result.final_url if result.final_url != original_url else None
    if result.error == "UnsafeDestination":
        return AccessCheckResult(original_url, original_url, platform, ACCESS_CHECK_FAILED, None, False,
                                  None, resolved, "UNSAFE_DESTINATION", result.error_detail)
    if result.error == "TooManyRedirects":
        return AccessCheckResult(original_url, original_url, platform, ACCESS_CHECK_FAILED, None, False,
                                  None, resolved, "TOO_MANY_REDIRECTS", result.error_detail)
    if result.error in ("TimeoutError", "socket.timeout"):
        return AccessCheckResult(original_url, original_url, platform, TEMPORARILY_UNAVAILABLE, None, False,
                                  None, resolved, "TIMEOUT", result.error_detail)
    return AccessCheckResult(original_url, original_url, platform, ACCESS_CHECK_FAILED, None, False,
                              None, resolved, result.error or "UNKNOWN_ERROR", result.error_detail)


def from_generic_http_status(
    original_url: str, probed_url: str, platform: str, result: ProbeResult,
    *, on_success_download_method: str | None, on_success_status: str,
) -> AccessCheckResult:
    """The fallback status-code mapping most adapters share once a response did come back:
    40x -> restricted/not-found, 42x/5xx -> temporarily unavailable, else manual review.
    Callers handle the 200/206 "looks successful" case themselves first, since that is where
    all the platform-specific nuance (HTML sign-in pages, viewer pages, ...) lives.
    """
    status = result.status
    if status in (401, 403):
        return AccessCheckResult(original_url, probed_url, platform, RESTRICTED, status, True,
                                  None, result.final_url, f"HTTP_{status}", None)
    if status == 404:
        return AccessCheckResult(original_url, probed_url, platform, NOT_FOUND, status, False,
                                  None, result.final_url, "HTTP_404", None)
    if status in (429, 500, 502, 503, 504):
        return AccessCheckResult(original_url, probed_url, platform, TEMPORARILY_UNAVAILABLE, status, False,
                                  None, result.final_url, f"HTTP_{status}", None)
    if status in (200, 206):
        return AccessCheckResult(original_url, probed_url, platform, on_success_status, status, False,
                                  on_success_download_method, result.final_url, None, None)
    return AccessCheckResult(original_url, probed_url, platform, MANUAL_REVIEW_REQUIRED, status, False,
                              None, result.final_url, "UNEXPECTED_STATUS", f"unexpected HTTP {status}")


def redirected_to_signin(final_url: str) -> bool:
    host = (urlparse(final_url).hostname or "").lower()
    return host in SIGNIN_HOSTS
