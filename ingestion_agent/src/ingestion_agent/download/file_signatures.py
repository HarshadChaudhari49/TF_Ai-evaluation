"""Detect a file's real type from its bytes - never from a URL, a claimed
filename, or an HTTP Content-Type header, all of which are easy for a
platform or a misnamed upload to get wrong.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from io import BytesIO

PDF = "pdf"
DOCX = "docx"
PPTX = "pptx"
XLSX = "xlsx"
OLE_COMPOUND = "ole_compound"  # legacy .doc/.ppt/.xls; same magic bytes for all three
ZIP_UNKNOWN = "zip_unknown"  # a zip that isn't a recognised Office format
PNG = "png"
JPEG = "jpeg"
GIF = "gif"
BMP = "bmp"
WEBP = "webp"
HTML = "html"
TXT = "txt"
UNKNOWN = "unknown"
EMPTY = "empty"

# Formats this agent can actually convert to PDF (see pdf_conversion.py).
# OLE_COMPOUND/ZIP_UNKNOWN/DOCX/PPTX/XLSX need an external converter (LibreOffice);
# whether one is actually available is a separate, runtime question.
IMAGE_TYPES = frozenset({PNG, JPEG, GIF, BMP, WEBP})
OFFICE_TYPES = frozenset({DOCX, PPTX, XLSX, OLE_COMPOUND})


@dataclass(frozen=True)
class DetectedType:
    file_type: str
    detail: str = ""


def _zip_subtype(data: bytes) -> DetectedType:
    try:
        with zipfile.ZipFile(BytesIO(data)) as zf:
            names = zf.namelist()
    except zipfile.BadZipFile:
        return DetectedType(ZIP_UNKNOWN, "zip magic bytes present but the archive could not be read")

    if any(n.startswith("word/") for n in names):
        return DetectedType(DOCX)
    if any(n.startswith("ppt/") for n in names):
        return DetectedType(PPTX)
    if any(n.startswith("xl/") for n in names):
        return DetectedType(XLSX)
    return DetectedType(ZIP_UNKNOWN, "zip archive with no word/ppt/xl top-level folder; not a recognised Office format")


def _looks_like_html(data: bytes) -> bool:
    head = data[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html")


def _looks_like_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def detect(data: bytes) -> DetectedType:
    """Classify by magic bytes alone. `data` should be the full downloaded
    file (or at least its first few KB - every signature checked here lives
    in the first 8 bytes except the zip-subtype check, which needs the
    whole archive to read its directory)."""
    if not data:
        return DetectedType(EMPTY, "zero-byte file")

    if data.startswith(b"%PDF-"):
        return DetectedType(PDF)
    if data[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        return _zip_subtype(data)
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return DetectedType(OLE_COMPOUND, "legacy OLE2 compound file (.doc/.ppt/.xls share this signature; "
                                           "install `olefile` to disambiguate - not done for this pilot)")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return DetectedType(PNG)
    if data[:3] == b"\xff\xd8\xff":
        return DetectedType(JPEG)
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return DetectedType(GIF)
    if data[:2] == b"BM":
        return DetectedType(BMP)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return DetectedType(WEBP)
    if _looks_like_html(data):
        return DetectedType(HTML, "heuristic: starts with <!DOCTYPE html> or <html> - not a byte-level signature")
    if _looks_like_text(data):
        return DetectedType(TXT, "heuristic: decodes cleanly as UTF-8 with no null bytes - not a byte-level signature")
    return DetectedType(UNKNOWN, f"no known signature matched; first bytes: {data[:16]!r}")
