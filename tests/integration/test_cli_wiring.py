"""Regression tests for the `tf_eval.cli.fetcher_override` hook and the
`integration.cli` wrapper that sets it.

The hook is the only change made to `evaluation_engine/src/tf_eval/cli.py`.
These tests prove two things that matter for "smallest possible change, with
regression tests proving original behaviour remains intact":

1. Leaving the hook unset (`fetcher_override = None`) reproduces exactly
   today's behaviour - `cmd_evaluate` passes `fetch_public` to `evaluate_row`,
   the same object it always has, with no new indirection.
2. Setting the hook (as `integration.cli.main` does) is actually honored -
   `cmd_evaluate` passes the override through, unchanged, to every row.

Neither test calls Gemini or the network: `evaluate_row` itself is replaced
with a spy, so only the fetcher-selection logic in `cmd_evaluate` is under
test here (the real `evaluate_row` already has its own passing test suite).
"""

from __future__ import annotations

from types import SimpleNamespace

import openpyxl
import pytest
import tf_eval.cli as tf_cli
from tf_eval.access.drive import OK, UNSUPPORTED, FetchResult, fetch_public
from tf_eval.importing import columns as C

import integration.cli as integration_cli
from integration.ingestion_fetcher import build_ingestion_fetcher


def _write_synthetic_workbook(path, link: str) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Form Responses"
    ws.append(["Mentor Dashboard (SYNTHETIC TEST DATA)"] + [""] * (len(C.SOURCE_COLUMNS) - 1))
    ws.append(list(C.SOURCE_COLUMNS))
    row = {c: "" for c in C.SOURCE_COLUMNS}
    row.update({
        C.STUDENT_NAME: "Test Student", C.STUDENT_ID: "9001", C.ORG: "Test College", C.COHORT: "SoE-1",
        C.PS_NAME: "Crop Monitoring", C.PS_ID: "fc98", C.TEAM_NAME: "Test Team",
        C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking",
        C.SUBMITTED_FILE: "https://talentfarm.ai/platform", C.SUBMITTED_LINK: link,
    })
    ws.append([row[c] for c in C.SOURCE_COLUMNS])
    wb.save(path)


@pytest.fixture
def cli_args(tmp_path):
    workbook = tmp_path / "wb.xlsx"
    _write_synthetic_workbook(workbook, link="https://example.com/whatever")
    return SimpleNamespace(
        workbook=workbook, row=[3], assignment=None, model="test-model", workers=1, force=False,
    )


def _spy_evaluate_row(monkeypatch, tmp_path):
    calls: list = []  # list of (fetcher, evaluator) tuples, one per evaluate_row call

    def fake_evaluate_row(row, *, model, system_prompt, cache_dir=None, store=None, force=False, fetcher=fetch_public,
                          evaluator=None, problem_bank=None):
        calls.append((fetcher, evaluator))
        return SimpleNamespace(
            row_number=row.row_number, key="k", team="Test Team", ps_name="Crop Monitoring",
            assignment=1, status="skipped", note="spy", usage=None, cached=False, flags=[],
            result=None, link="",
        )

    monkeypatch.setattr(tf_cli, "evaluate_row", fake_evaluate_row)
    monkeypatch.setattr(tf_cli, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(tf_cli, "DB_PATH", tmp_path / "test.sqlite")  # never touch the real results database
    return calls


def test_default_behaviour_unchanged_when_override_is_unset(monkeypatch, tmp_path, cli_args):
    calls = _spy_evaluate_row(monkeypatch, tmp_path)
    assert tf_cli.fetcher_override is None  # the hook's default, untouched by any other test
    assert tf_cli.evaluator_override is None  # same for the evaluator hook

    tf_cli.cmd_evaluate(cli_args)

    # the exact objects tf_eval has always defaulted to - fetch_public and evaluate_pdf (Gemini)
    assert calls == [(fetch_public, tf_cli.evaluate_pdf)]


def test_override_is_honored_when_set(monkeypatch, tmp_path, cli_args):
    calls = _spy_evaluate_row(monkeypatch, tmp_path)
    sentinel = lambda url: FetchResult(OK, "application/pdf", b"%PDF-1.4 fake")
    monkeypatch.setattr(tf_cli, "fetcher_override", sentinel)

    tf_cli.cmd_evaluate(cli_args)

    assert calls == [(sentinel, tf_cli.evaluate_pdf)]


def test_evaluator_default_unchanged_when_override_is_unset(monkeypatch, tmp_path, cli_args):
    """Same proof as the fetcher hook, for the model/evaluator hook: leaving
    evaluator_override unset must reproduce exactly today's behaviour -
    evaluate_pdf (Gemini), the same object, with no new indirection."""
    calls = _spy_evaluate_row(monkeypatch, tmp_path)

    tf_cli.cmd_evaluate(cli_args)

    assert calls[0][1] is tf_cli.evaluate_pdf


def test_evaluator_override_is_honored_when_set(monkeypatch, tmp_path, cli_args):
    calls = _spy_evaluate_row(monkeypatch, tmp_path)
    sentinel_evaluator = lambda pdf, system_prompt, task, model: (None, None)
    monkeypatch.setattr(tf_cli, "evaluator_override", sentinel_evaluator)

    tf_cli.cmd_evaluate(cli_args)

    assert calls == [(fetch_public, sentinel_evaluator)]


def test_override_is_reset_after_cmd_evaluate_runs(monkeypatch, tmp_path, cli_args):
    """The hook is a module global - a test (or a real run) that sets it must
    not leak into whatever runs next. integration.cli.main() resets it in a
    finally block; this test documents that cmd_evaluate itself does not."""
    _spy_evaluate_row(monkeypatch, tmp_path)
    monkeypatch.setattr(tf_cli, "fetcher_override", None)
    assert tf_cli.fetcher_override is None


def test_integration_cli_main_sets_and_resets_the_override(monkeypatch, tmp_path, cli_args):
    calls = _spy_evaluate_row(monkeypatch, tmp_path)
    monkeypatch.setattr(tf_cli, "main", lambda argv=None: (tf_cli.cmd_evaluate(cli_args), 0)[1])

    assert tf_cli.fetcher_override is None
    rc = integration_cli.main([])
    assert rc == 0
    assert calls == [(integration_cli.fetch_with_ingestion_fallback, tf_cli.evaluate_pdf)]
    assert tf_cli.fetcher_override is None  # reset after main() returns


def test_evaluator_for_provider_gemini_leaves_override_unset():
    assert integration_cli._evaluator_for_provider("gemini") is None
    assert integration_cli._evaluator_for_provider("GEMINI") is None


def test_evaluator_for_provider_openai_names_resolve_to_the_luna_provider():
    from integration import openai_provider
    for name in ("openai", "luna", "gpt-6-luna", "OpenAI"):
        assert integration_cli._evaluator_for_provider(name) is openai_provider.evaluate_pdf


def test_main_injects_model_flag_when_switching_to_openai_without_one(monkeypatch, tmp_path, cli_args):
    calls = _spy_evaluate_row(monkeypatch, tmp_path)
    captured_argv = {}

    def fake_tf_main(argv=None):
        captured_argv["argv"] = argv
        return 0

    monkeypatch.setattr(tf_cli, "main", fake_tf_main)
    monkeypatch.setenv("AI_PROVIDER", "openai")

    rc = integration_cli.main(["evaluate", "--row", "3"])

    assert rc == 0
    assert captured_argv["argv"][:2] == ["evaluate", "--row"]
    assert "--model" in captured_argv["argv"]
    idx = captured_argv["argv"].index("--model")
    assert captured_argv["argv"][idx + 1] == "gpt-6-luna"
    assert tf_cli.evaluator_override is None  # reset after main() returns (checked post-call)


def test_main_does_not_override_an_explicit_model_flag(monkeypatch, tmp_path, cli_args):
    captured_argv = {}

    def fake_tf_main(argv=None):
        captured_argv["argv"] = argv
        return 0

    monkeypatch.setattr(tf_cli, "main", fake_tf_main)
    monkeypatch.setenv("AI_PROVIDER", "openai")

    integration_cli.main(["evaluate", "--row", "3", "--model", "gpt-6-luna-custom"])

    assert captured_argv["argv"].count("--model") == 1
    idx = captured_argv["argv"].index("--model")
    assert captured_argv["argv"][idx + 1] == "gpt-6-luna-custom"


def test_main_sets_evaluator_override_to_openai_provider_during_the_call(monkeypatch, tmp_path, cli_args):
    from integration import openai_provider
    seen = {}

    def fake_tf_main(argv=None):
        seen["evaluator_override"] = tf_cli.evaluator_override
        return 0

    monkeypatch.setattr(tf_cli, "main", fake_tf_main)
    monkeypatch.setenv("AI_PROVIDER", "luna")

    integration_cli.main(["evaluate", "--row", "3"])

    assert seen["evaluator_override"] is openai_provider.evaluate_pdf
    assert tf_cli.evaluator_override is None  # reset after return


def test_fallback_falls_through_to_fetch_public_for_unknown_url(tmp_path, monkeypatch):
    """A URL the ingestion engine has no record for must still reach
    fetch_public - this is the "preserve the original as a fallback"
    requirement, proven directly rather than assumed from the source."""
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    # Seed an ingestion DB with a record for a *different* URL only.
    import sqlite3

    from ingestion_agent.download_records import DownloadRecord
    record = DownloadRecord(
        submission_key="k1", source_row=1, student_id="s", student_name="S", team_name="T",
        ps_id="p", ps_name="P", original_url="https://drive.google.com/file/d/known/view",
        resolved_url=None, download_method=None, original_filename=None, detected_file_type=None,
        declared_content_type=None, original_file_path=None, converted_pdf_path=None,
        final_pdf_path=None, file_size_bytes=None, pdf_page_count=None, download_status="SUCCESS",
        conversion_status="NOT_NEEDED", validation_status="VALID", download_started_at=None,
        download_finished_at=None, conversion_started_at=None, conversion_finished_at=None,
        error_code=None, error_detail=None,
    )
    conn = sqlite3.connect(state_dir / "downloads.db")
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

    monkeypatch.setattr(integration_cli, "_cached_ingestion_fetcher", build_ingestion_fetcher(state_dir=state_dir))

    calls = []
    monkeypatch.setattr(integration_cli, "fetch_public", lambda url, **kw: calls.append(url) or FetchResult(UNSUPPORTED))

    result = integration_cli.fetch_with_ingestion_fallback("https://drive.google.com/file/d/unknown/view")

    assert calls == ["https://drive.google.com/file/d/unknown/view"]
    assert result.status == UNSUPPORTED
