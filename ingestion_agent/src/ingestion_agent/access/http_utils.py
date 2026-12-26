"""A safe, bounded HTTP probe used for accessibility checking only.

Never downloads a whole file: each attempt reads at most `MAX_PREFIX_BYTES` off
the wire. Follows redirects itself (does not rely on urllib's automatic
redirect handling) so every hop can be revalidated against the SSRF guard
before connecting - a redirect to a private/loopback address is rejected even
if the original URL was safe.

The `transport` parameter makes this fully testable without a network: tests
inject a fake callable instead of `_socket_transport`.
"""

from __future__ import annotations

import http.client
import ipaddress
import random
import socket
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import quote, urljoin, urlparse, urlsplit

MAX_REDIRECTS = 8  # Microsoft's login-redirect chains alone commonly run 6-7 hops (confirmed in Stage 2B)
MAX_PREFIX_BYTES = 8192
DEFAULT_TIMEOUT = 10.0
MAX_RETRIES = 2  # additional attempts beyond the first, only for transient failures
_UA = "Mozilla/5.0 (compatible; ingestion-agent-access-check/0.1; +stage2)"
_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
# Safe for quote(): '%' is included so already-percent-encoded sequences pass through
# unchanged; everything else that's unsafe (e.g. a raw space some servers leave
# un-escaped in a Location header's embedded filename) gets properly encoded.
_URL_SAFE_CHARS = "%/:?&=,;@#+~!$'()*[]"


class UnsafeDestination(Exception):
    """The URL (or a redirect hop) resolves to a non-public address, or uses a disallowed scheme."""


@dataclass(frozen=True)
class RawResponse:
    status: int
    headers: dict[str, str]
    location: str | None
    body_prefix: bytes


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    status: int | None
    final_url: str
    headers: dict[str, str]
    body_prefix: bytes
    redirect_chain: tuple[str, ...]
    error: str | None = None
    error_detail: str = ""
    attempts: int = 1


TransportFn = Callable[[str, str, float], RawResponse]

_TRANSIENT_EXCEPTIONS = (TimeoutError, ConnectionError, http.client.HTTPException, socket.gaierror, OSError)


def get_header(headers: dict[str, str], name: str) -> str:
    """Case-insensitive header lookup. HTTP header names are case-insensitive
    per spec, but Google (among others) sends them lowercased, while this
    module's own call sites and every fake-response test fixture spell them
    in Title-Case - a plain dict .get() would silently miss a real response's
    'location'/'content-type' and mis-skip a redirect or a content-type check."""
    target = name.lower()
    for key, value in headers.items():
        if key.lower() == target:
            return value
    return ""


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
        or ip.is_multicast or ip.is_unspecified
    )


def assert_safe_host(hostname: str) -> None:
    """Resolve hostname and reject it if any resolved address is private/loopback/link-local/etc."""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as e:
        raise UnsafeDestination(f"DNS resolution failed for {hostname!r}: {e}") from e
    resolved_ips = {info[4][0] for info in infos}
    if not resolved_ips:
        raise UnsafeDestination(f"no addresses resolved for {hostname!r}")
    unsafe = sorted(ip for ip in resolved_ips if not _is_public_ip(ip))
    if unsafe:
        raise UnsafeDestination(f"{hostname!r} resolves to non-public address(es): {unsafe}")


def validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeDestination(f"unsupported scheme: {parsed.scheme!r}")
    if not parsed.hostname:
        raise UnsafeDestination("URL has no hostname")
    assert_safe_host(parsed.hostname)


def _sanitize_url(url: str) -> str:
    """Percent-encode stray unsafe characters (confirmed in Stage 2B: a OneDrive
    redirect's Location header contained a raw, un-escaped space inside an
    embedded filename) that http.client's InvalidURL check would otherwise
    reject outright. '%' stays safe so already-valid %XX sequences are untouched."""
    return quote(url, safe=_URL_SAFE_CHARS)


def _backoff(attempt: int, base: float = 0.5, cap: float = 4.0) -> float:
    return min(cap, base * (2 ** (attempt - 1))) + random.uniform(0, 0.25)


def _socket_transport(method: str, url: str, timeout: float) -> RawResponse:
    parts = urlsplit(url)
    conn_cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(parts.hostname, parts.port, timeout=timeout)
    try:
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        headers = {"User-Agent": _UA, "Accept": "*/*"}
        if method == "GET":
            headers["Range"] = f"bytes=0-{MAX_PREFIX_BYTES - 1}"
        conn.request(method, path, headers=headers)
        resp = conn.getresponse()
        hdrs = {k: v for k, v in resp.getheaders()}
        location = get_header(hdrs, "Location") or None
        body = resp.read(MAX_PREFIX_BYTES) if method == "GET" else b""
        return RawResponse(status=resp.status, headers=hdrs, location=location, body_prefix=body)
    finally:
        conn.close()


def probe(
    url: str,
    *,
    method: str = "GET",
    max_redirects: int = MAX_REDIRECTS,
    timeout: float = DEFAULT_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    transport: TransportFn | None = None,
) -> ProbeResult:
    """Follow redirects manually (revalidating each hop), reading only a bounded body prefix."""
    transport = transport or _socket_transport
    chain: list[str] = []
    current = url

    for _hop in range(max_redirects + 1):
        try:
            validate_url(current)
        except UnsafeDestination as e:
            return ProbeResult(False, None, current, {}, b"", tuple(chain), "UnsafeDestination", str(e))

        chain.append(current)
        resp: RawResponse | None = None
        attempt = 0
        while True:
            attempt += 1
            try:
                resp = transport(method, current, timeout)
            except _TRANSIENT_EXCEPTIONS as e:
                if attempt > max_retries:
                    return ProbeResult(False, None, current, {}, b"", tuple(chain),
                                        type(e).__name__, str(e), attempts=attempt)
                time.sleep(_backoff(attempt))
                continue
            except Exception as e:  # non-transient / unexpected: do not retry
                return ProbeResult(False, None, current, {}, b"", tuple(chain), type(e).__name__, str(e))

            if resp.status in (429, 500, 502, 503, 504) and attempt <= max_retries:
                time.sleep(_backoff(attempt))
                continue
            break

        assert resp is not None
        if resp.status in _REDIRECT_STATUSES and resp.location:
            current = _sanitize_url(urljoin(current, resp.location))
            continue

        return ProbeResult(True, resp.status, current, resp.headers, resp.body_prefix, tuple(chain), attempts=attempt)

    return ProbeResult(False, None, current, {}, b"", tuple(chain), "TooManyRedirects",
                        f"exceeded {max_redirects} redirects")
