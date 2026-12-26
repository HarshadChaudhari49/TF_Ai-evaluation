"""Unit tests for the integration adapter, against a temporary, synthetic
ingestion-engine database - never against the real 951-submission store.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pymupdf
import pytest
from ingestion_agent.download_records import DownloadRecord

from integration.ingestion_fetcher import build_ingestion_fetcher, fetch_by_submission_key
from tf_eval.access.drive import ERROR, NOT_FOUND, OK, UNSUPPORTED


def _real_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def _store_record(db_path: Path, **overrides) -> DownloadRecord:
    base = dict(
        submission_key="k1", source_row=1, student_id="s1", student_name="Student 1",
        team_name="Team 1", ps_id="ps-1", ps_name="PS One",
        original_url="https://drive.google.com/file/d/abc123/view", resolved_url=None,
        download_method="drive_uc_export", original_filename="original.pdf", detected_file_type="pdf",
        declared_content_type="application/pdf", original_file_path=None, converted_pdf_path=None,
        final_pdf_path=None, file_size_bytes=100, pdf_page_count=1, download_status="SUCCESS",
        conversion_status="NOT_NEEDED", validation_status="VALID", download_started_at=None,
        download_finished_at=None, conversion_started_at=None, conversion_finished_at=None,
        error_code=None, error_detail=None,
    )
    base.update(overrides)
    record = DownloadRecord(**base)

    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS downloads (submission_key TEXT PRIMARY KEY, source_row INTEGER NOT NULL, "
        "download_status TEXT NOT NULL, conversion_status TEXT NOT NULL, validation_status TEXT NOT NULL, "
        "recorded_at TEXT NOT NULL, last_run_id TEXT NOT NULL, record_json TEXT NOT NULL)"
    )
    conn.execute(
        "INSERT OR REPLACE INTO downloads VALUES (?, ?, ?, ?, ?, 'now', 'run1', ?)",
        (record.submission_key, record.source_row, record.download_status, record.conversion_status,
         record.validation_status, record.model_dump_json()),
    )
    conn.commit()
    conn.close()
    return record


# --- fetch_by_submission_key: the core primitive -----------------------------

def test_fetch_by_submission_key_success(tmp_path: Path) -> None:
    pdf_path = tmp_path / "final.pdf"
    pdf_path.write_bytes(_real_pdf_bytes())
    _store_record(tmp_path / "downloads.db", submission_key="k1", final_pdf_path=str(pdf_path))

    result = fetch_by_submission_key("k1", state_dir=tmp_path)

    assert result.status == OK
    assert result.content_type == "application/pdf"
    assert isinstance(result.data, bytes)
    assert result.data.startswith(b"%PDF-")
    assert result.data == pdf_path.read_bytes()
    assert "k1" in result.detail


def test_fetch_by_submission_key_missing_key_returns_not_found(tmp_path: Path) -> None:
    _store_record(tmp_path / "downloads.db", submission_key="k1")

    result = fetch_by_submission_key("does-not-exist", state_dir=tmp_path)

    assert result.status == NOT_FOUND
    assert result.data == b""


def test_fetch_by_submission_key_invalid_pdf_returns_not_found(tmp_path: Path) -> None:
    _store_record(tmp_path / "downloads.db", submission_key="k1",
                   validation_status="INVALID_UNPARSEABLE", final_pdf_path=None)

    result = fetch_by_submission_key("k1", state_dir=tmp_path)

    assert result.status == NOT_FOUND
    assert "no valid PDF" in result.detail


def test_fetch_by_submission_key_missing_file_on_disk_returns_not_found(tmp_path: Path) -> None:
    missing = tmp_path / "gone.pdf"
    _store_record(tmp_path / "downloads.db", submission_key="k1", final_pdf_path=str(missing))

    result = fetch_by_submission_key("k1", state_dir=tmp_path)

    assert result.status == NOT_FOUND
    assert "does not exist on disk" in result.detail


def test_fetch_by_submission_key_unexpected_error_returns_error_not_exception(tmp_path: Path) -> None:
    # No downloads.db at all at this path -> sqlite3 raises OperationalError
    # inside get_pdf_bytes. The adapter must degrade to FetchResult(ERROR, ...),
    # never let the exception escape and crash a batch run.
    result = fetch_by_submission_key("k1", state_dir=tmp_path)

    assert result.status == ERROR
    assert "ingestion engine retrieval error" in result.detail


# --- build_ingestion_fetcher: the URL-keyed adapter --------------------------

def test_built_fetcher_resolves_known_url_to_correct_pdf(tmp_path: Path) -> None:
    pdf_path = tmp_path / "final.pdf"
    pdf_path.write_bytes(_real_pdf_bytes())
    _store_record(
        tmp_path / "downloads.db", submission_key="k1",
        original_url="https://drive.google.com/file/d/abc123/view", final_pdf_path=str(pdf_path),
    )

    fetcher = build_ingestion_fetcher(state_dir=tmp_path)
    result = fetcher("https://drive.google.com/file/d/abc123/view")

    assert result.status == OK
    assert result.data == pdf_path.read_bytes()


def test_built_fetcher_uses_correct_key_for_the_matching_url_only(tmp_path: Path) -> None:
    """Two submissions in the same store; the fetcher must never cross-wire
    one student's URL to another student's PDF."""
    pdf_a = tmp_path / "a.pdf"
    pdf_a.write_bytes(_real_pdf_bytes())
    pdf_b = tmp_path / "b.pdf"
    pdf_b.write_bytes(_real_pdf_bytes())
    db = tmp_path / "downloads.db"
    _store_record(db, submission_key="key-a", original_url="https://drive.google.com/file/d/AAAA/view",
                   final_pdf_path=str(pdf_a), team_name="Team A")
    _store_record(db, submission_key="key-b", original_url="https://drive.google.com/file/d/BBBB/view",
                   final_pdf_path=str(pdf_b), team_name="Team B")

    fetcher = build_ingestion_fetcher(state_dir=tmp_path)

    result_a = fetcher("https://drive.google.com/file/d/AAAA/view")
    result_b = fetcher("https://drive.google.com/file/d/BBBB/view")

    assert result_a.data == pdf_a.read_bytes()
    assert result_b.data == pdf_b.read_bytes()
    assert result_a.data != result_b.data or pdf_a.read_bytes() == pdf_b.read_bytes()
    assert "key-a" in result_a.detail
    assert "key-b" in result_b.detail


def test_built_fetcher_unknown_url_is_unsupported_not_a_crash(tmp_path: Path) -> None:
    _store_record(tmp_path / "downloads.db", submission_key="k1")

    fetcher = build_ingestion_fetcher(state_dir=tmp_path)
    result = fetcher("https://example.com/never-seen-by-ingestion")

    assert result.status == UNSUPPORTED
    assert result.data == b""


def test_build_ingestion_fetcher_raises_clearly_when_db_missing(tmp_path: Path) -> None:
    empty_dir = tmp_path / "no-db-here"
    empty_dir.mkdir()

    with pytest.raises(Exception):
        build_ingestion_fetcher(state_dir=empty_dir)
