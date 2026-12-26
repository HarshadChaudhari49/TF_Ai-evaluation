"""Adapter: bridge the evaluation engine's URL-keyed fetch seam to the
ingestion engine's submission_key-keyed retrieval interface.

Why a bridge is needed at all: `tf_eval.evaluation.pipeline.evaluate_row`
calls its injectable `fetcher` as `fetcher(urls[0]) -> FetchResult` - it only
ever has a URL, never a submission_key. `ingestion_agent.pdf_retrieval` only
ever accepts a submission_key. The two are joined here using the ingestion
engine's own recorded `original_url` field on each `DownloadRecord`, which is
populated from the exact same submitted-link cell, extracted by an identical
`extract_urls` regex in both projects (verified in docs/REPOSITORY_AUDIT.md
and docs/INTEGRATION_ARCHITECTURE.md). This means:

- No modification to tf_eval is required. This adapter is a pure addition.
- The one known edge case: a submitted-link cell containing *multiple* URLs
  of different platform types. tf_eval always takes `urls[0]` (first by
  position); the ingestion engine's Stage 1 picks a "primary" URL by platform
  priority, which can differ from position for that rare case. This is a
  pre-existing data-quality edge case (tf_eval's own `checks.py` already flags
  it as MULTIPLE_URLS), not a regression introduced by this adapter - see
  docs/INTEGRATION_ARCHITECTURE.md for the measured impact.

Every function here returns a FetchResult; none of them raise, matching the
calling convention of `tf_eval.access.drive.fetch_public` so a bad lookup
degrades to a normal per-row SKIPPED/FAILED outcome instead of crashing a
multi-thousand-row batch.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

from ingestion_agent.download_records import DownloadRecord
from ingestion_agent.pdf_retrieval import PdfNotAvailable, get_pdf_bytes

from tf_eval.access.drive import ERROR, NOT_FOUND, OK, UNSUPPORTED, FetchResult

from .integration_config import resolve_state_dir


def _load_url_index(state_dir: Path) -> dict[str, str]:
    """`original_url -> submission_key` for every submission the ingestion
    engine has a Stage 3 record for (any status - the status check happens
    later, in `get_pdf_bytes`, so this index itself never hides a failure)."""
    db_path = state_dir / "downloads.db"
    if not db_path.exists():
        raise FileNotFoundError(
            f"No downloads.db found at {db_path}. Pass the ingestion engine's "
            f"real data/state directory as state_dir, or set INGESTION_STATE_DIR "
            f"in ingestion_agent/.env and omit state_dir to use resolve_state_dir()."
        )
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT record_json FROM downloads").fetchall()
    finally:
        conn.close()

    index: dict[str, str] = {}
    for (record_json,) in rows:
        record = DownloadRecord.model_validate_json(record_json)
        index.setdefault(record.original_url, record.submission_key)
    return index


def fetch_by_submission_key(submission_key: str, *, state_dir: Path | None = None) -> FetchResult:
    """Core retrieval primitive: validated PDF bytes for a known
    submission_key, already shaped as the evaluation engine's own
    FetchResult. Use this directly when the caller already has a
    submission_key (e.g. from a key-aware integration); use
    `build_ingestion_fetcher` when only a URL is available, as in
    `evaluate_row`'s default call path.
    """
    try:
        data = get_pdf_bytes(submission_key, state_dir=state_dir)
    except PdfNotAvailable as e:
        return FetchResult(NOT_FOUND, detail=str(e))
    except Exception as e:  # sqlite/filesystem errors, unexpected record shape
        return FetchResult(ERROR, detail=f"ingestion engine retrieval error: {type(e).__name__}: {e}")
    return FetchResult(
        OK, "application/pdf", data,
        detail=f"retrieved from ingestion engine (submission_key={submission_key})",
    )


def build_ingestion_fetcher(state_dir: Path | None = None) -> Callable[[str], FetchResult]:
    """Build a `Callable[[str], FetchResult]` - a drop-in replacement for
    `tf_eval.access.drive.fetch_public` - backed entirely by the ingestion
    engine's already-downloaded, already-converted, already-validated PDFs.

    The URL -> submission_key index is built once, from the ingestion
    engine's own authoritative `downloads.db` (never a second copy of it),
    at the time this fetcher is constructed. Raises FileNotFoundError
    immediately if the ingestion engine's state directory is misconfigured,
    rather than failing silently on every subsequent row.
    """
    resolved = state_dir or resolve_state_dir()
    url_index = _load_url_index(resolved)

    def fetch_via_ingestion(url: str) -> FetchResult:
        submission_key = url_index.get(url)
        if submission_key is None:
            return FetchResult(UNSUPPORTED, detail="no ingestion engine record for this URL")
        return fetch_by_submission_key(submission_key, state_dir=resolved)

    return fetch_via_ingestion
