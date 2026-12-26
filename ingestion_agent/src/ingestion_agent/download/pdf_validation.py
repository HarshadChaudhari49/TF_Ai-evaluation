"""Validate a PDF before it's considered usable by anything downstream.

Every check the task specifies: magic bytes, PyMuPDF can actually parse it,
at least one page, non-zero size, no parser error. All five must pass.
"""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf

VALID = "VALID"
INVALID_EMPTY_FILE = "INVALID_EMPTY_FILE"
INVALID_MAGIC_BYTES = "INVALID_MAGIC_BYTES"
INVALID_UNPARSEABLE = "INVALID_UNPARSEABLE"
INVALID_ZERO_PAGES = "INVALID_ZERO_PAGES"


@dataclass(frozen=True)
class ValidationResult:
    status: str
    page_count: int | None
    file_size_bytes: int
    error_detail: str = ""

    @property
    def is_valid(self) -> bool:
        return self.status == VALID


def validate(data: bytes) -> ValidationResult:
    size = len(data)
    if size == 0:
        return ValidationResult(INVALID_EMPTY_FILE, None, size, "file is zero bytes")

    if not data.startswith(b"%PDF-"):
        return ValidationResult(INVALID_MAGIC_BYTES, None, size, "does not start with the %PDF- magic bytes")

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:  # pymupdf raises its own exception types for a corrupt/malformed PDF
        return ValidationResult(INVALID_UNPARSEABLE, None, size, f"{type(e).__name__}: {e}")

    try:
        page_count = doc.page_count
    finally:
        doc.close()

    if page_count < 1:
        return ValidationResult(INVALID_ZERO_PAGES, page_count, size, "parsed but has zero pages")

    return ValidationResult(VALID, page_count, size)
