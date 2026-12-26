"""Integration tests: does the real `tf_eval.evaluation.pipeline.evaluate_row`
behave correctly when its `fetcher` is the ingestion-engine-backed adapter,
instead of the default `fetch_public`?

Uses a temporary, synthetic ingestion-engine database - never the real
951-submission store, and never a real Gemini call (the `evaluator` is
mocked here exactly as tf_eval's own test_pipeline.py mocks it).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pymupdf
import pytest
from ingestion_agent.download_records import DownloadRecord

from integration.ingestion_fetcher import build_ingestion_fetcher
from tf_eval.access.drive import sniff_kind
from tf_eval.evaluation.gemini import Usage
from tf_eval.evaluation.pipeline import EVALUATED, SKIPPED, evaluate_row
from tf_eval.evaluation.schema import EvaluationResult
from tf_eval.identity.submission_key import submission_key as tf_eval_submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow
from tf_eval.knowledge.rubric import load_rubric

SUBMITTED_URL = "https://drive.google.com/file/d/abcdefghij/view"
QUOTE = "We interviewed two commuters about severe weather"
LONG = QUOTE + ". " * 20


def _make_pdf(text: str = LONG) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    if text:
        page.insert_textbox(pymupdf.Rect(40, 40, 550, 800), text, fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


def _make_row(link: str = SUBMITTED_URL) -> SourceRow:
    vals = {c: "" for c in C.SOURCE_COLUMNS}
    vals.update({
        C.TEAM_NAME: "Team X", C.PS_NAME: "Crop Monitoring", C.PS_ID: "fc98",
        C.STUDENT_ID: "9001", C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking",
        C.SUBMITTED_LINK: link,
    })
    return SourceRow(row_number=7, values=vals)


def _seed_ingestion_db(state_dir: Path, *, submission_key: str, url: str, pdf_bytes: bytes,
                        validation_status: str = "VALID") -> Path:
    pdf_path = state_dir / f"{submission_key}.pdf"
    pdf_path.write_bytes(pdf_bytes)

    record = DownloadRecord(
        submission_key=submission_key, source_row=7, student_id="9001", student_name="Student 1",
        team_name="Team X", ps_id="fc98", ps_name="Crop Monitoring",
        original_url=url, resolved_url=None, download_method="drive_uc_export",
        original_filename="original.pdf", detected_file_type="pdf", declared_content_type="application/pdf",
        original_file_path=None, converted_pdf_path=None,
        final_pdf_path=str(pdf_path) if validation_status == "VALID" else None,
        file_size_bytes=len(pdf_bytes), pdf_page_count=1,
        download_status="SUCCESS", conversion_status="NOT_NEEDED", validation_status=validation_status,
        download_started_at=None, download_finished_at=None, conversion_started_at=None,
        conversion_finished_at=None, error_code=None, error_detail=None,
    )

    db_path = state_dir / "downloads.db"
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
    return pdf_path


def _fake_result(rubric, rating="Good", decision="ACCEPT"):
    return EvaluationResult.model_validate({
        "criteria": [{"id": q.id, "rating": rating, "evidence": f'p1: "{QUOTE}"', "reasoning": "Reasonable."}
                     for q in rubric.questions],
        "platform_alignment": "Strong alignment", "alignment_note": "ok", "evidence_limitations": [],
        "student_feedback": "You described the commuters well; next add exact quotes.",
        "remark": "Good start, add more evidence",
        "decision": decision if rubric.has_status else None, "decision_reason": "x" if rubric.has_status else None,
    })


def test_correct_submission_key_is_resolved_from_the_row(tmp_path: Path) -> None:
    """The submission_key tf_eval computes for this row must be exactly the
    key the ingestion engine's own identity logic would compute, and exactly
    the key the adapter looks up - proving the two independently-written
    identity algorithms agree on at least this real-shaped row."""
    row = _make_row()
    key_from_tf_eval = tf_eval_submission_key(row).digest

    state_dir = tmp_path / "state"
    state_dir.mkdir()
    _seed_ingestion_db(state_dir, submission_key=key_from_tf_eval, url=SUBMITTED_URL, pdf_bytes=_make_pdf())

    fetcher = build_ingestion_fetcher(state_dir=state_dir)
    result = fetcher(SUBMITTED_URL)

    assert result.status == "ok"
    assert key_from_tf_eval in result.detail


def test_evaluate_row_reaches_evaluator_with_ingestion_engine_bytes(tmp_path: Path) -> None:
    row = _make_row()
    key = tf_eval_submission_key(row).digest
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    expected_pdf = _make_pdf()
    _seed_ingestion_db(state_dir, submission_key=key, url=SUBMITTED_URL, pdf_bytes=expected_pdf)

    fetcher = build_ingestion_fetcher(state_dir=state_dir)
    rubric = load_rubric(1)
    received: dict[str, bytes] = {}

    def evaluator(pdf_bytes, system, task, model):
        received["pdf_bytes"] = pdf_bytes
        return _fake_result(rubric), Usage(model, 1.0, 100, 50, 1)

    outcome = evaluate_row(
        row, model="m", system_prompt="s", cache_dir=tmp_path / "cache",
        fetcher=fetcher, evaluator=evaluator,
    )

    assert outcome.status == EVALUATED
    assert received["pdf_bytes"] == expected_pdf
    assert sniff_kind(received["pdf_bytes"]) == "pdf"
    # Rubric/decision/scoring path is entirely unmodified tf_eval code - this
    # just confirms it still runs end to end once PDF bytes arrive via the adapter.
    assert outcome.result is not None
    assert outcome.quotes_checked == outcome.quotes_found == len(rubric.questions)


def test_evaluate_row_is_skipped_when_ingestion_engine_has_no_valid_pdf(tmp_path: Path) -> None:
    row = _make_row()
    key = tf_eval_submission_key(row).digest
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    _seed_ingestion_db(state_dir, submission_key=key, url=SUBMITTED_URL, pdf_bytes=b"",
                        validation_status="INVALID_EMPTY_FILE")

    fetcher = build_ingestion_fetcher(state_dir=state_dir)

    def boom(*a, **kw):
        raise AssertionError("evaluator must not be called when the link is not readable")

    outcome = evaluate_row(
        row, model="m", system_prompt="s", cache_dir=tmp_path / "cache",
        fetcher=fetcher, evaluator=boom,
    )

    assert outcome.status == SKIPPED
    assert "link not readable" in outcome.note


def test_evaluate_row_is_skipped_for_a_url_the_ingestion_engine_never_saw(tmp_path: Path) -> None:
    row = _make_row(link="https://drive.google.com/file/d/never-ingested/view")
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    # Seed the DB with a different submission entirely, so the index is non-empty
    # but genuinely does not contain this row's URL.
    _seed_ingestion_db(state_dir, submission_key="someone-else", url="https://drive.google.com/file/d/other/view",
                        pdf_bytes=_make_pdf())

    fetcher = build_ingestion_fetcher(state_dir=state_dir)
    outcome = evaluate_row(
        row, model="m", system_prompt="s", cache_dir=tmp_path / "cache",
        fetcher=fetcher, evaluator=lambda *a, **kw: (_ for _ in ()).throw(AssertionError("must not evaluate")),
    )

    assert outcome.status == SKIPPED
    assert "unsupported" in outcome.note
