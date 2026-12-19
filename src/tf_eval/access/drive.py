"""Fetch a submitted Google Drive/Docs link without logging in (public links only).

Restricted links are reported as such. This module never requests or changes sharing permissions.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass

_FILE = re.compile(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:[^#]*&)?id=)([\w-]{10,})")
_DOC = re.compile(r"docs\.google\.com/(document|presentation|spreadsheets)/d/([\w-]{10,})")
_FOLDER = re.compile(r"drive\.google\.com/drive/(?:u/\d+/)?folders/([\w-]{10,})")

OK, RESTRICTED, NOT_FOUND, FOLDER, UNSUPPORTED, ERROR = (
    "ok", "restricted", "not_found", "folder", "unsupported", "error",
)

_UA = "Mozilla/5.0 (compatible; tf-eval/0.1)"


@dataclass(frozen=True)
class FetchResult:
    status: str
    content_type: str = ""
    data: bytes = b""
    detail: str = ""


def export_url(url: str) -> tuple[str, str] | None:
    """Return (kind, direct-download URL) or None if the URL is not a recognised Drive/Docs link."""
    if _FOLDER.search(url):
        return "folder", url
    m = _DOC.search(url)
    if m:
        kind, fid = m.groups()
        return kind, f"https://docs.google.com/{kind}/d/{fid}/export?format=pdf"
    m = _FILE.search(url)
    if m:
        return "file", f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    return None


def fetch_public(url: str, timeout: float = 30, max_bytes: int = 60_000_000) -> FetchResult:
    target = export_url(url)
    if target is None:
        return FetchResult(UNSUPPORTED, detail="not a Google Drive/Docs URL")
    kind, direct = target
    if kind == "folder":
        return FetchResult(FOLDER, detail="folder link: needs listing, not a single file")

    req = urllib.request.Request(direct, headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
            final = resp.geturl()
            body = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return FetchResult(RESTRICTED, detail=f"HTTP {e.code}")
        if e.code == 404:
            return FetchResult(NOT_FOUND, detail="HTTP 404")
        return FetchResult(ERROR, detail=f"HTTP {e.code}")
    except Exception as e:  # network errors, timeouts
        return FetchResult(ERROR, detail=type(e).__name__)

    if len(body) > max_bytes:
        return FetchResult(ERROR, ctype, detail="file larger than limit")
    if "accounts.google.com" in final:
        return FetchResult(RESTRICTED, detail="redirected to sign-in")
    if ctype == "text/html":
        head = body[:20000].decode("utf-8", "ignore").lower()
        if "virus scan" in head or "can't scan this file" in head:
            return FetchResult(ERROR, ctype, detail="large file needs confirm step")
        if "sign in" in head or "you need access" in head or "request access" in head:
            return FetchResult(RESTRICTED, ctype, detail="sign-in or access page")
        return FetchResult(ERROR, ctype, detail="unexpected HTML page")
    return FetchResult(OK, ctype, body)


def sniff_kind(data: bytes) -> str:
    """Identify a file from its first bytes; the server's Content-Type is often just octet-stream."""
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):  # zip container: docx / pptx / xlsx
        head = data[:200_000]
        if b"ppt/" in head:
            return "pptx"
        if b"word/" in head:
            return "docx"
        if b"xl/" in head:
            return "xlsx"
        return "zip"
    if data.startswith(b"\x89PNG"):
        return "png"
    if data.startswith(b"\xff\xd8"):
        return "jpeg"
    if data[:4] == b"\xd0\xcf\x11\xe0":
        return "ole (old doc/ppt)"
    return "unknown"
