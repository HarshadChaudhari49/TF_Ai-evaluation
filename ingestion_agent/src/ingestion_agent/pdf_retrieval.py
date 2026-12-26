"""The retrieval seam: `get_pdf_bytes(submission_key)`.

This is the one function a future evaluation engine (or any other consumer)
should need to call. It knows nothing about Google Drive, Docs/Slides
export, LibreOffice, or how the PDF was produced - only `data/state/
downloads.db`'s authoritative latest-result-per-submission state, and the
`final_pdf_path` recorded there once a submission has a validated PDF.

Deliberately does not evaluate anything, does not call any AI model, and
does not know the existing evaluation engine exists.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .download_records import VALIDATION_VALID, DownloadRecord
from .download_settings import load_download_settings


class PdfNotAvailable(Exception):
    """No validated PDF exists yet for this submission_key - either it
    hasn't been processed by Stage 3 at all, or it was processed but never
    reached a VALID result (download/conversion/validation failure)."""


def _load_record(submission_key: str, state_dir: Path | None) -> DownloadRecord:
    resolved_state_dir = state_dir or load_download_settings().state_dir
    conn = sqlite3.connect(resolved_state_dir / "downloads.db")
    try:
        row = conn.execute(
            "SELECT record_json FROM downloads WHERE submission_key = ?", (submission_key,)
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        raise PdfNotAvailable(f"no Stage 3 record for submission_key={submission_key!r}")
    return DownloadRecord.model_validate_json(row[0])


def get_pdf_record(submission_key: str, *, state_dir: Path | None = None) -> DownloadRecord:
    """The full Stage 3 record (identity, statuses, paths, page count, ...)
    for a submission_key. Raises PdfNotAvailable if Stage 3 never processed
    this submission."""
    return _load_record(submission_key, state_dir)


def get_pdf_bytes(submission_key: str, *, state_dir: Path | None = None) -> bytes:
    """The validated PDF's raw bytes for one submission, looked up purely
    by submission_key - the only thing a caller needs to know.

    Raises PdfNotAvailable if this submission was never processed, never
    reached a VALID validation result, or its recorded file is missing from
    disk (each checked explicitly - never a silent empty/partial read).
    """
    record = _load_record(submission_key, state_dir)
    if record.validation_status != VALIDATION_VALID or not record.final_pdf_path:
        raise PdfNotAvailable(
            f"submission_key={submission_key!r} has no valid PDF "
            f"(validation_status={record.validation_status!r})"
        )

    path = Path(record.final_pdf_path)
    if not path.exists():
        raise PdfNotAvailable(f"submission_key={submission_key!r}: recorded final_pdf_path "
                               f"does not exist on disk: {path}")

    data = path.read_bytes()
    if not data.startswith(b"%PDF-"):
        raise PdfNotAvailable(f"submission_key={submission_key!r}: file on disk no longer "
                               f"starts with the %PDF- magic bytes (path: {path})")
    return data


def is_pdf_available(submission_key: str, *, state_dir: Path | None = None) -> bool:
    """True iff get_pdf_bytes() would succeed for this submission_key, without
    raising - useful for a caller doing its own batch planning/filtering."""
    try:
        record = _load_record(submission_key, state_dir)
    except PdfNotAvailable:
        return False
    return record.validation_status == VALIDATION_VALID and bool(record.final_pdf_path) \
        and Path(record.final_pdf_path).exists()
