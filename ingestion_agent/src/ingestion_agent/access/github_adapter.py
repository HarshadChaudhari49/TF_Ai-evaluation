"""GitHub accessibility checks.

A repo's existence/visibility is checked via the public, unauthenticated REST
API (`api.github.com/repos/...`). That API is rate-limited to 60 requests per
hour per IP without a token, and - deliberately, for privacy - it returns 404
for both "does not exist" and "exists but private, no auth": we cannot tell
those apart without a token, and say so rather than guessing.

A 403 from this API is ambiguous by status code alone: GitHub uses 403 for
both "you've exhausted your rate limit" (temporary, resolves on its own) and
genuine abuse-detection/permission blocks (not temporary). Confirmed for real
in Stage 2B/2C: reporting every 403 as RESTRICTED mischaracterised a rate
limit as a permission error. GitHub's API always echoes rate-limit state in
`X-RateLimit-Remaining` (and the response body, for the primary limit), so
that is checked before falling back to a genuine-RESTRICTED classification.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from urllib.parse import urlparse

from . import http_utils as http
from .common import from_generic_http_status, from_probe_error, normalize_url
from .http_utils import ProbeResult
from .status import AccessCheckResult, INVALID_URL, TEMPORARILY_UNAVAILABLE


def check(url: str, *, transport: http.TransportFn | None = None) -> AccessCheckResult:
    normalized = normalize_url(url)
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.split("/") if p]

    if host == "raw.githubusercontent.com":
        if len(parts) < 3:
            return AccessCheckResult(url, normalized, "github", INVALID_URL, None, False, None, None,
                                      "MALFORMED_GITHUB_URL", "raw.githubusercontent.com URL missing owner/repo/path")
        return _check_file(url, normalized, url, transport)

    if host != "github.com" or len(parts) < 2:
        return AccessCheckResult(url, normalized, "github", INVALID_URL, None, False, None, None,
                                  "MALFORMED_GITHUB_URL", "not a recognisable GitHub repo/file/release URL")

    owner, repo = parts[0], parts[1]
    if len(parts) >= 5 and parts[2] == "blob":
        branch, path = parts[3], "/".join(parts[4:])
        raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"
        return _check_file(url, normalized, raw_url, transport)

    api_url = f"https://api.github.com/repos/{owner}/{repo}"
    result = http.probe(api_url, method="GET", transport=transport)
    if not result.ok:
        return replace(from_probe_error(url, "github", result), normalized_url=normalized)

    base = replace(
        from_generic_http_status(url, api_url, "github", result,
                                  on_success_download_method="github_api_repo", on_success_status="ACCESSIBLE_PUBLIC"),
        normalized_url=normalized,
    )
    if result.status == 404:
        return replace(base, error_detail="repo not found via the public API - ambiguous: may be private, or may "
                                            "not exist; the unauthenticated public API does not disambiguate")
    if result.status in (401, 403):
        limited, detail = rate_limit_signal(result)
        if limited:
            return replace(base, access_status=TEMPORARILY_UNAVAILABLE, http_status=result.status,
                            authentication_required=False, error_code="RATE_LIMITED", error_detail=detail)
        return replace(base, error_code=f"HTTP_{result.status}",
                        error_detail=f"HTTP {result.status} with no rate-limit signal in the response "
                                      "(X-RateLimit-Remaining was not '0', and the body did not say rate-limited); "
                                      "likely a genuine permission block or GitHub abuse-detection, not quota exhaustion")
    return base


def rate_limit_signal(result: ProbeResult) -> tuple[bool, str]:
    """True + a human-readable detail iff this 401/403 is GitHub's own rate
    limiting, per GitHub's documented signals: `X-RateLimit-Remaining: 0` on
    the primary limit, or 'rate limit exceeded' in the JSON body (this also
    covers the secondary/abuse rate limit, which doesn't always zero out
    X-RateLimit-Remaining but does say so in the body)."""
    remaining = http.get_header(result.headers, "X-RateLimit-Remaining")
    if remaining == "0":
        detail = "GitHub unauthenticated API rate limit exhausted (60 requests/hour/IP; X-RateLimit-Remaining: 0)"
        reset = http.get_header(result.headers, "X-RateLimit-Reset")
        if reset:
            try:
                reset_at = datetime.fromtimestamp(int(reset), tz=timezone.utc).isoformat()
                detail += f"; resets at {reset_at}"
            except (ValueError, OSError):
                pass
        return True, detail
    if b"rate limit exceeded" in result.body_prefix.lower():
        return True, "GitHub API rate limit exceeded (confirmed in the response body)"
    return False, ""


def _check_file(original_url: str, normalized: str, probe_url: str, transport):
    result = http.probe(probe_url, method="HEAD", transport=transport)
    if not result.ok:
        return replace(from_probe_error(original_url, "github", result), normalized_url=normalized)
    base = from_generic_http_status(original_url, probe_url, "github", result,
                                     on_success_download_method="github_raw", on_success_status="ACCESSIBLE_PUBLIC")
    return replace(base, normalized_url=normalized)
