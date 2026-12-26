"""The Stage 2 access-status taxonomy and the per-link result shape every adapter returns."""

from __future__ import annotations

from dataclasses import dataclass

ACCESSIBLE_PUBLIC = "ACCESSIBLE_PUBLIC"
ACCESSIBLE_EXPORT_REQUIRED = "ACCESSIBLE_EXPORT_REQUIRED"
RESTRICTED = "RESTRICTED"
LOGIN_REQUIRED = "LOGIN_REQUIRED"
INVALID_URL = "INVALID_URL"
NOT_FOUND = "NOT_FOUND"
UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"
TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"
ACCESS_CHECK_FAILED = "ACCESS_CHECK_FAILED"
MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"

ALL_STATUSES = frozenset({
    ACCESSIBLE_PUBLIC, ACCESSIBLE_EXPORT_REQUIRED, RESTRICTED, LOGIN_REQUIRED, INVALID_URL,
    NOT_FOUND, UNSUPPORTED_PLATFORM, TEMPORARILY_UNAVAILABLE, ACCESS_CHECK_FAILED,
    MANUAL_REVIEW_REQUIRED,
})

# Statuses meaning "this content is not safely ready to hand to a downloader as-is".
BLOCKING = frozenset({
    RESTRICTED, LOGIN_REQUIRED, INVALID_URL, NOT_FOUND, UNSUPPORTED_PLATFORM,
    ACCESS_CHECK_FAILED, MANUAL_REVIEW_REQUIRED,
})

TRANSIENT_HTTP_STATUS = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True)
class AccessCheckResult:
    original_url: str
    normalized_url: str
    platform: str
    access_status: str
    http_status: int | None
    authentication_required: bool
    download_method: str | None
    resolved_url: str | None
    error_code: str | None
    error_detail: str | None

    @property
    def blocking(self) -> bool:
        return self.access_status in BLOCKING
