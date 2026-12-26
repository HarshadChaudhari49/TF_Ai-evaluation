import sqlite3
from pathlib import Path

import pymupdf
import pytest

from ingestion_agent import pdf_retrieval as pr
from ingestion_agent.download_records import DownloadRecord


def _store_record(db_path: Path, **overrides) -> DownloadRecord:
    base = dict(
        submission_key="k1", source_row=1, student_id="s1", student_name="Student 1",
        team_name="Team 1", ps_id="ps-1", ps_name="PS One", original_url="https://x", resolved_url=None,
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


def _real_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def test_get_pdf_bytes_success(tmp_path: Path) -> None:
    pdf_path = tmp_path / "final.pdf"
    pdf_path.write_bytes(_real_pdf_bytes())
    _store_record(tmp_path / "downloads.db", submission_key="k1", final_pdf_path=str(pdf_path))

    data = pr.get_pdf_bytes("k1", state_dir=tmp_path)
    assert data.startswith(b"%PDF-")
    assert data == pdf_path.read_bytes()


def test_get_pdf_bytes_unknown_key_raises(tmp_path: Path) -> None:
    _store_record(tmp_path / "downloads.db", submission_key="k1")
    with pytest.raises(pr.PdfNotAvailable):
        pr.get_pdf_bytes("does-not-exist", state_dir=tmp_path)


def test_get_pdf_bytes_invalid_validation_status_raises(tmp_path: Path) -> None:
    _store_record(tmp_path / "downloads.db", submission_key="k1",
                   validation_status="INVALID_UNPARSEABLE", final_pdf_path=None)
    with pytest.raises(pr.PdfNotAvailable, match="no valid PDF"):
        pr.get_pdf_bytes("k1", state_dir=tmp_path)


def test_get_pdf_bytes_missing_file_on_disk_raises(tmp_path: Path) -> None:
    missing_path = tmp_path / "gone.pdf"
    _store_record(tmp_path / "downloads.db", submission_key="k1", final_pdf_path=str(missing_path))
    with pytest.raises(pr.PdfNotAvailable, match="does not exist on disk"):
        pr.get_pdf_bytes("k1", state_dir=tmp_path)


def test_get_pdf_record_returns_full_metadata(tmp_path: Path) -> None:
    _store_record(tmp_path / "downloads.db", submission_key="k1", pdf_page_count=7, team_name="Team Rocket")
    record = pr.get_pdf_record("k1", state_dir=tmp_path)
    assert record.pdf_page_count == 7
    assert record.team_name == "Team Rocket"
    assert record.submission_key == "k1"


def test_is_pdf_available(tmp_path: Path) -> None:
    pdf_path = tmp_path / "final.pdf"
    pdf_path.write_bytes(_real_pdf_bytes())
    _store_record(tmp_path / "downloads.db", submission_key="k1", final_pdf_path=str(pdf_path))
    _store_record(tmp_path / "downloads.db", submission_key="k2", validation_status="INVALID_EMPTY_FILE", final_pdf_path=None)

    assert pr.is_pdf_available("k1", state_dir=tmp_path) is True
    assert pr.is_pdf_available("k2", state_dir=tmp_path) is False
    assert pr.is_pdf_available("unknown", state_dir=tmp_path) is False


def test_get_pdf_bytes_against_real_stage3_output() -> None:
    """Sanity check against this session's own real downloads.db - confirms
    the retrieval function actually works end-to-end against real recorded
    state, not just the synthetic fixtures above."""
    from ingestion_agent.download_settings import load_download_settings
    settings = load_download_settings()
    db_path = settings.state_dir / "downloads.db"
    if not db_path.exists():
        pytest.skip("no real downloads.db present in this checkout")

    conn = sqlite3.connect(db_path)
    row = conn.execute(
        "SELECT submission_key FROM downloads WHERE validation_status = 'VALID' LIMIT 1"
    ).fetchone()
    conn.close()
    if row is None:
        pytest.skip("no VALID record present in the real downloads.db")

    data = pr.get_pdf_bytes(row[0])
    assert data.startswith(b"%PDF-")
    assert len(data) > 0
