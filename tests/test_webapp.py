"""The web interface: empty screens, the review record, the review queue rules and the background run (with a fake engine)."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("flask")

from tf_eval.evaluation.pipeline import EVALUATED, FAILED, SKIPPED, RowOutcome  # noqa: E402
from tf_eval.importing.excel_reader import SourceRow  # noqa: E402
from tf_eval.store import Store  # noqa: E402
from webapp import core  # noqa: E402
from webapp.app import create_app  # noqa: E402


@pytest.fixture
def ui(tmp_path, monkeypatch):
    """The app on an empty database and an empty state file, never the real ones."""
    monkeypatch.setattr(core, "store", Store(tmp_path / "t.sqlite"))
    monkeypatch.setattr(core, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(core, "_cache", {})
    monkeypatch.setattr(core, "runner", core.Runner())
    import webapp.app as app_module

    monkeypatch.setattr(app_module, "store", core.store)
    monkeypatch.setattr(app_module, "runner", core.runner)
    return create_app().test_client()


@pytest.mark.parametrize("url", ["/", "/data", "/run", "/results", "/review", "/review?tab=done", "/export", "/settings", "/api/job"])
def test_every_screen_opens_with_nothing_loaded(ui, url):
    assert ui.get(url).status_code == 200


def test_unknown_submission_is_a_404(ui):
    assert ui.get("/results/doesnotexist").status_code == 404


def test_run_needs_a_choice_and_a_key(ui, monkeypatch):
    assert ui.post("/api/run/start", data={}).status_code == 400
    monkeypatch.setattr(core, "pick_rows", lambda a, n: [SourceRow(2, {})])
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    r = ui.post("/api/run/start", data={"assignment": "1", "model": "gemini-3.1-flash-lite"})
    assert r.status_code == 400 and "API key" in r.get_json()["error"]


def test_reviews_are_kept_beside_the_ai_answer_never_over_it(tmp_path):
    from tf_eval.importing import columns as C

    store = Store(tmp_path / "t.sqlite")
    row = SourceRow(2, {C.STUDENT_ID: "s1", C.PS_NAME: "P", C.PS_ID: "PS-1", C.SUBMISSION_NAME: "3 Design Thinking Assignment 1"})
    store.upsert_submission(row, "k1", 1)
    store.add_review("k1", "Asha", "gemini", "RESUBMIT", {"q1": "Good"}, "too generous")
    store.add_review("k1", "Ravi", "gemini", None, {}, "")
    reviews = store.reviews("k1")
    assert [r["reviewer"] for r in reviews] == ["Asha", "Ravi"]  # the last one counts, the first is still there
    assert reviews[0]["ratings"] == {"q1": "Good"} and reviews[0]["decision"] == "RESUBMIT"


def test_limitations_note_does_not_put_a_submission_in_the_review_queue():
    sub = core.Sub("k", SourceRow(2, {}), 1)
    sub.flags = {"gemini-3.1-flash-lite": ["LIMITATIONS: video not visible"]}
    assert sub.all_flags == [] and sub.notes == ["Gemini: video not visible"] and core.needs_review(sub) == []
    sub.flags["gemini-3.1-flash-lite"].append("QUOTE_NOT_FOUND: 2 cited quote(s) not found in the PDF")
    assert core.needs_review(sub) == ["flagged by the checks"]


def test_background_run_counts_results_and_keeps_going_after_a_bad_row(ui, monkeypatch):
    calls = []

    def fake_evaluate_row(row, **kw):
        calls.append(row.row_number)
        status = {2: FAILED, 3: SKIPPED}.get(len(calls), EVALUATED)
        return RowOutcome(row.row_number, f"k{len(calls)}", "Team", "P", 1, "", status, note="link not readable" if status != EVALUATED else "",
                          usage={"input_tokens": 1000, "output_tokens": 100, "seconds": 1} if status == EVALUATED else None)

    monkeypatch.setattr(core, "evaluate_row", fake_evaluate_row)
    monkeypatch.setattr(core, "_fetcher", lambda job: None)
    monkeypatch.setattr(core, "_evaluator", lambda model: None)
    monkeypatch.setattr(core, "problem_bank", lambda rows: None)
    monkeypatch.setattr(core, "table", lambda: None)
    rows = [SourceRow(n, {}) for n in range(2, 7)]
    job = core.runner.start(rows, ["gemini-3.1-flash-lite"], workers=1, force=True)
    for _ in range(100):
        if job.state != "running":
            break
        time.sleep(0.05)
    assert job.state == "done" and job.done == 5
    assert (job.evaluated, job.failed, job.skipped) == (3, 1, 1)
    assert [p["note"] for p in job.problems] == ["link not readable"] * 2 and job.cost_usd > 0
    with pytest.raises(RuntimeError):
        job.state = "running"
        core.runner.job = job
        core.runner.start(rows, ["gemini-3.1-flash-lite"], 1, False)
