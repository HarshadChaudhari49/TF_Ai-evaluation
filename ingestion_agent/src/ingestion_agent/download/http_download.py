"""Full-file download for Stage 3.

Independent of Stage 2's module (no edits to any Stage 2 file), but reuses
its tested SSRF guard (`validate_url`) via a plain import - re-implementing
that safety check from scratch here would risk silent divergence from the
already-reviewed one. Everything else is new: Stage 2's own transport is
hard-capped to an 8,192-byte prefix (by design, for accessibility checks),
which is unusable for an actual download, so this module has its own
transport that reads the full body up to a safety bound.

Stage 2 already resolved each eligible submission's `resolved_url` to its
final destination (confirmed in the real pilots: Drive's `resolved_url` is
the direct `drive.usercontent.google.com` download link, Docs/Slides'
`resolved_url` is the final signed export link) - so this normally needs
zero further redirects. A small amount of slack is kept for a signed URL
having rotated between Stage 2 and Stage 3 running.
"""

from __future__ import annotations

import http.client
import random
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urljoin, urlsplit

from ..access.http_utils import UnsafeDestination, get_header, validate_url

MAX_DOWNLOAD_BYTES = 60_000_000  # safety bound, not a target; real assignment PDFs are nowhere near this
MAX_REDIRECTS = 3
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3
_UA = "Mozilla/5.0 (compatible; ingestion-agent-download/0.1; +stage3)"
_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_TRANSIENT_STATUS = (429, 500, 502, 503, 504)
_TRANSIENT_EXCEPTIONS = (TimeoutError, ConnectionError, http.client.HTTPException, OSError)


@dataclass(frozen=True)
class RawDownloadResponse:
    status: int
    headers: dict[str, str]
    location: str | None
    data: bytes
    truncated: bool


@dataclass(frozen=True)
class DownloadResult:
    ok: bool
    status: int | None
    final_url: str
    headers: dict[str, str]
    data: bytes
    truncated: bool = False
    attempts: int = 1
    error: str | None = None
    error_detail: str = ""


TransportFn = Callable[[str, float, int], RawDownloadResponse]


def _backoff(attempt: int, base: float = 0.5, cap: float = 4.0) -> float:
    return min(cap, base * (2 ** (attempt - 1))) + random.uniform(0, 0.25)


def _socket_download_transport(url: str, timeout: float, max_bytes: int) -> RawDownloadResponse:
    parts = urlsplit(url)
    conn_cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(parts.hostname, parts.port, timeout=timeout)
    try:
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        conn.request("GET", path, headers={"User-Agent": _UA, "Accept": "*/*"})
        resp = conn.getresponse()
        headers = {k: v for k, v in resp.getheaders()}
        location = get_header(headers, "Location") or None
        chunks: list[bytes] = []
        total = 0
        truncated = False
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                truncated = True
                break
            chunks.append(chunk)
        return RawDownloadResponse(status=resp.status, headers=headers, location=location,
                                    data=b"".join(chunks), truncated=truncated)
    finally:
        conn.close()


def download(
    url: str,
    *,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    timeout: float = DEFAULT_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    max_redirects: int = MAX_REDIRECTS,
    transport: TransportFn | None = None,
) -> DownloadResult:
    transport = transport or _socket_download_transport
    current = url

    for _hop in range(max_redirects + 1):
        try:
            validate_url(current)
        except UnsafeDestination as e:
            return DownloadResult(False, None, current, {}, b"", error="UnsafeDestination", error_detail=str(e))

        attempt = 0
        resp: RawDownloadResponse | None = None
        while True:
            attempt += 1
            try:
                resp = transport(current, timeout, max_bytes)
            except _TRANSIENT_EXCEPTIONS as e:
                if attempt > max_retries:
                    return DownloadResult(False, None, current, {}, b"", attempts=attempt,
                                           error=type(e).__name__, error_detail=str(e))
                time.sleep(_backoff(attempt))
                continue
            except Exception as e:  # non-transient / unexpected: do not retry
                return DownloadResult(False, None, current, {}, b"", error=type(e).__name__, error_detail=str(e))

            if resp.status in _TRANSIENT_STATUS and attempt <= max_retries:
                time.sleep(_backoff(attempt))
                continue
            break

        assert resp is not None
        if resp.status in _REDIRECT_STATUSES and resp.location:
            current = urljoin(current, resp.location)
            continue

        if resp.truncated:
            return DownloadResult(False, resp.status, current, resp.headers, b"", truncated=True,
                                   attempts=attempt, error="FileTooLarge",
                                   error_detail=f"download exceeded the {max_bytes}-byte safety bound")
        return DownloadResult(True, resp.status, current, resp.headers, resp.data, attempts=attempt)

    return DownloadResult(False, None, current, {}, b"", error="TooManyRedirects",
                           error_detail=f"exceeded {max_redirects} redirects")
