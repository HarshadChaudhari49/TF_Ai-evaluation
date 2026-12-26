"""Routes a URL to the right platform adapter.

Reuses Stage 1's `links.classify_url()` for platform detection - this agent
does not maintain a second, competing classification scheme.
"""

from __future__ import annotations

from urllib.parse import urlparse

from .. import links
from . import canva_adapter, direct_adapter, gemini_share_adapter, github_adapter, google_adapter, http_utils as http, onedrive_adapter, shortener_adapter
from .status import AccessCheckResult, MANUAL_REVIEW_REQUIRED, UNSUPPORTED_PLATFORM

_ADAPTERS = {
    links.GOOGLE_DRIVE: google_adapter.check,
    links.GOOGLE_DOCS: google_adapter.check,
    links.GOOGLE_SHEETS: google_adapter.check,
    links.GOOGLE_SLIDES: google_adapter.check,
    links.GITHUB: github_adapter.check,
    links.ONEDRIVE: onedrive_adapter.check,
    links.CANVA: canva_adapter.check,
    links.GEMINI_SHARE: gemini_share_adapter.check,
}


def check_url(url: str, *, own_platform_host: str = "", transport: http.TransportFn | None = None) -> AccessCheckResult:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return AccessCheckResult(url, url, "unknown", UNSUPPORTED_PLATFORM, None, False, None, None,
                                  "UNSUPPORTED_SCHEME", f"scheme {parsed.scheme!r} is not http/https")

    platform = links.classify_url(url, own_platform_host)

    if platform == links.PLATFORM_SELF:
        return AccessCheckResult(url, url, platform, MANUAL_REVIEW_REQUIRED, None, False, None, None,
                                  "PLATFORM_SELF_LINK",
                                  "link points to the platform's own site, not a submitted document "
                                  "(already flagged by Stage 1); not probed")

    if platform == links.LINK_SHORTENER:
        def _redispatch(resolved_url: str) -> AccessCheckResult:
            return check_url(resolved_url, own_platform_host=own_platform_host, transport=transport)
        return shortener_adapter.check(url, transport=transport, redispatch=_redispatch)

    adapter = _ADAPTERS.get(platform)
    if adapter is not None:
        return adapter(url, transport=transport)

    return direct_adapter.check(url, transport=transport, platform=platform)
