"""Tests for integration/dual_model_runner.py - all against a synthetic
workbook and a temporary ingestion database. No real API calls.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import openpyxl
import pymupdf
from ingestion_agent.download_records import DownloadRecord
from tf_eval.evaluation.gemini import Usage
from tf_eval.evaluation.schema import EvaluationResult
from tf_eval.identity.submission_key import submission_key as sk_fn
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import read_source_table
from tf_eval.knowledge.rubric import load_rubric

from integration import dual_model_runner as dmr

RUBRIC = load_rubric(1)  # "Crop Monitoring" is Assignment 1 for the synthetic row below


def _fake_result(feedback_tag: str = "feedback") -> EvaluationResult:
    return EvaluationResult.model_validate({
        "criteria": [{"id": q.id, "rating": "Good", "evidence": 'p1: "Real content"', "reasoning": "Reasonable."}
                     for q in RUBRIC.questions],
        "platform_alignment": "Strong alignment", "alignment_note": "ok", "evidence_limitations": [],
        "student_feedback": f"Solid work overall from {feedback_tag}, describing the problem clearly.",
        "remark": "Good start overall", "decision": "ACCEPT", "decision_reason": "x",
    })


def _make_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 550, 800), "Real content. " * 20, fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


def _write_workbook(path: Path, rows: list[dict]) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Form Responses"
    ws.append(["SYNTHETIC"] + [""] * (len(C.SOURCE_COLUMNS) - 1))
    ws.append(list(C.SOURCE_COLUMNS))
    for overrides in rows:
        base = {c: "" for c in C.SOURCE_COLUMNS}
        base.update(overrides)
        ws.append([base[c] for c in C.SOURCE_COLUMNS])
    wb.save(path)


def _seed_db(state_dir: Path, submission_key: str, url: str, pdf_path: Path) -> None:
    record = DownloadRecord(
        submission_key=submission_key, source_row=3, student_id="9001", student_name="Student",
        team_name="Team X", ps_id="fc98", ps_name="Crop Monitoring", original_url=url, resolved_url=None,
        download_method=None, original_filename=None, detected_file_type="pdf", declared_content_type=None,
        original_file_path=None, converted_pdf_path=None, final_pdf_path=str(pdf_path),
        file_size_bytes=100, pdf_page_count=1, download_status="SUCCESS", conversion_status="NOT_NEEDED",
        validation_status="VALID", download_started_at=None, download_finished_at=None,
        conversion_started_at=None, conversion_finished_at=None, error_code=None, error_detail=None,
    )
    db = state_dir / "downloads.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS downloads (submission_key TEXT PRIMARY KEY, source_row INTEGER NOT NULL, "
        "download_status TEXT NOT NULL, conversion_status TEXT NOT NULL, validation_status TEXT NOT NULL, "
        "recorded_at TEXT NOT NULL, last_run_id TEXT NOT NULL, record_json TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO downloads VALUES (?, ?, ?, ?, ?, 'now', 'run1', ?)",
                 (record.submission_key, record.source_row, record.download_status, record.conversion_status,
                  record.validation_status, record.model_dump_json()))
    conn.commit()
    conn.close()


def _setup(tmp_path):
    workbook = tmp_path / "wb.xlsx"
    url = "https://drive.google.com/file/d/abc123/view"
    _write_workbook(workbook, [{
        C.TEAM_NAME: "Team X", C.PS_NAME: "Crop Monitoring", C.PS_ID: "fc98", C.STUDENT_ID: "9001",
        C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking", C.SUBMITTED_LINK: url,
    }])
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    pdf_path = tmp_path / "final.pdf"
    pdf_path.write_bytes(_make_pdf())
    table = read_source_table(workbook)
    key = sk_fn(table.rows[0]).digest
    _seed_db(state_dir, key, url, pdf_path)
    return workbook, state_dir, key, table.rows[0].row_number


def test_run_batch_fresh_evaluation_captures_all_required_fields(tmp_path, monkeypatch):
    workbook, state_dir, key, row_number = _setup(tmp_path)
    monkeypatch.setattr(dmr, "CACHE_DIR", tmp_path / "cache")

    def fake_evaluator(pdf, system_prompt, task, model):
        return _fake_result(), Usage(model, 2.5, 1000, 200, 1)

    monkeypatch.setitem(dmr.PROVIDERS, "gemini", (dmr.GEMINI_MODEL, fake_evaluator))

    results = dmr.run_batch([row_number], "gemini", str(workbook), state_dir=state_dir)

    assert len(results) == 1
    r = results[0]
    assert r["submission_key"] == key
    assert r["team_name"] == "Team X"
    assert r["status"] == "evaluated", r["note"]
    assert r["cached"] is False
    assert r["model_response_seconds"] == 2.5
    assert r["pdf_retrieval_seconds"] is not None and r["pdf_retrieval_seconds"] >= 0
    assert r["retry_count"] == 0
    assert r["input_tokens"] == 1000 and r["output_tokens"] == 200 and r["total_tokens"] == 1200
    assert r["estimated_cost_usd"] == (1000 / 1e6) * 0.25 + (200 / 1e6) * 1.50
    assert r["decision"] == "ACCEPT"


def test_run_batch_cache_hit_has_no_pdf_retrieval_time_and_is_marked_cached(tmp_path, monkeypatch):
    workbook, state_dir, key, row_number = _setup(tmp_path)
    monkeypatch.setattr(dmr, "CACHE_DIR", tmp_path / "cache")
    calls = []

    def fake_evaluator(pdf, system_prompt, task, model):
        calls.append(1)
        return _fake_result(), Usage(model, 2.5, 1000, 200, 1)

    monkeypatch.setitem(dmr.PROVIDERS, "gemini", (dmr.GEMINI_MODEL, fake_evaluator))

    first = dmr.run_batch([row_number], "gemini", str(workbook), state_dir=state_dir)
    assert first[0]["status"] == "evaluated", first[0]["note"]
    assert first[0]["cached"] is False
    assert len(calls) == 1

    second = dmr.run_batch([row_number], "gemini", str(workbook), state_dir=state_dir)
    assert second[0]["cached"] is True
    assert second[0]["pdf_retrieval_seconds"] is None  # fetcher never called on a cache hit
    assert len(calls) == 1  # evaluator (the "API") was not called a second time


def test_gemini_and_luna_write_to_separate_cache_files_never_colliding(tmp_path, monkeypatch):
    """Direct proof that one model's output cannot overwrite the other's -
    both are run against the identical row and identical fetched PDF bytes."""
    workbook, state_dir, key, row_number = _setup(tmp_path)
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(dmr, "CACHE_DIR", cache_dir)

    def make_fake(tag):
        def fake_evaluator(pdf, system_prompt, task, model):
            return _fake_result(tag), Usage(model, 1.0, 1000, 200, 1)
        return fake_evaluator

    monkeypatch.setitem(dmr.PROVIDERS, "gemini", (dmr.GEMINI_MODEL, make_fake("gemini")))
    monkeypatch.setitem(dmr.PROVIDERS, "luna", (dmr.LUNA_MODEL, make_fake("luna")))

    g = dmr.run_batch([row_number], "gemini", str(workbook), state_dir=state_dir)
    l = dmr.run_batch([row_number], "luna", str(workbook), state_dir=state_dir)
    assert g[0]["status"] == "evaluated" and l[0]["status"] == "evaluated"

    cache_files = list(cache_dir.glob("*.json"))
    assert len(cache_files) == 2  # one per model, never overwritten
    names = {f.name for f in cache_files}
    assert any(dmr.GEMINI_MODEL in n for n in names)
    assert any(dmr.LUNA_MODEL in n for n in names)
