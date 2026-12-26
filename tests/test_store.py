import json
from concurrent.futures import ThreadPoolExecutor

from tests.test_pipeline import fake_result, make_pdf
from tf_eval.access.drive import OK, RESTRICTED, FetchResult
from tf_eval.evaluation.gemini import Usage
from tf_eval.evaluation.pipeline import EVALUATED, SKIPPED, evaluate_row
from tf_eval.evaluation.prompt_builder import PROMPT_VERSION
from tf_eval.identity.submission_key import submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow
from tf_eval.knowledge.rubric import load_rubric
from tf_eval.store import Store


def make_row(n, sid="7", link="https://drive.google.com/file/d/abcdefghij/view"):
    vals = {c: "" for c in C.SOURCE_COLUMNS}
    vals.update({C.STUDENT_NAME: "Asha Rao", C.STUDENT_ID: sid, C.COHORT: "SoE-2", C.TEAM_NAME: "Team X", C.PS_NAME: "Crop Monitoring",
                 C.PS_ID: "fc98", C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking", C.SUBMITTED_LINK: link})
    return SourceRow(row_number=n, values=vals)


def record(key, model="m", prompt="p", decision="ACCEPT", feedback="Team X, you described the farmers well; next add quotes."):
    return {
        "submission_key": {"digest": key, "team_name": "team x", "ps_id": "fc98", "ps_name": "crop monitoring", "student_id": "7"},
        "row": 2, "model": model, "prompt_version": prompt, "usage": {"seconds": 5.0, "input_tokens": 100, "output_tokens": 50, "attempts": 1},
        "text_chars": 900, "quotes_checked": 2, "quotes_found": 2, "missing_quotes": [],
        "result": {"criteria": [{"id": "q1", "rating": "Good", "evidence": "p1", "reasoning": "ok"},
                                {"id": "q2", "rating": "Very Good", "evidence": "p2", "reasoning": "ok"}],
                   "platform_alignment": "Strong alignment", "alignment_note": "n", "evidence_limitations": [],
                   "student_feedback": feedback, "remark": "Good start, add evidence", "decision": decision, "decision_reason": "r"},
    }


def test_schema_is_created_once_and_survives_reopening(tmp_path):
    Store(tmp_path / "a" / "db.sqlite").close()
    s = Store(tmp_path / "a" / "db.sqlite")  # opening again must not fail or duplicate anything
    assert s.counts()["submissions"] == 0
    s.close()


def test_a_new_evaluation_becomes_current_and_the_old_one_is_kept(tmp_path):
    s, row = Store(tmp_path / "db.sqlite"), make_row(2)
    key = submission_key(row).digest
    s.upsert_submission(row, key, 1)
    s.save_evaluation(key, record(key, decision="ACCEPT"), "", "v2")
    s.save_evaluation(key, record(key, decision="RESUBMIT"), "", "v2")
    assert s.counts()["evaluations (all)"] == 2  # history is kept
    assert s.find_evaluation(key, "m", "p")["result"]["decision"] == "RESUBMIT"  # the newest is the current one
    assert len(s.saved_results("m", "p")) == 1
    n = s._db.execute("SELECT COUNT(*) FROM ratings").fetchone()[0]
    assert n == 4  # two ratings per evaluation, both evaluations
    s.close()


def test_results_are_separated_by_model_prompt_and_context(tmp_path):
    s, row = Store(tmp_path / "db.sqlite"), make_row(2)
    key = submission_key(row).digest
    s.upsert_submission(row, key, 1)
    s.save_evaluation(key, record(key, model="gemini"), "", "v2")
    s.save_evaluation(key, record(key, model="luna"), "", "v2")
    s.save_evaluation(key, record(key, model="gemini", prompt="p2"), "", "v2")
    assert set(s.saved_results("gemini", "p")) == {key} and set(s.saved_results("luna", "p")) == {key}
    assert s.find_evaluation(key, "gemini", "p", "abc123") is None  # a different problem description is a different context
    s.close()


def test_saved_results_have_the_shape_the_exports_expect(tmp_path):
    s, row = Store(tmp_path / "db.sqlite"), make_row(2)
    key = submission_key(row).digest
    s.upsert_submission(row, key, 1)
    s.save_evaluation(key, record(key), "", "v2", evaluated_at="2026-12-23 16:00:00")
    got = s.saved_results("m", "p")[key]
    assert got.assignment == 1 and got.evaluated_at == "2026-12-23 16:00" and got.ratings == {"q1": "Good", "q2": "Very Good"}
    assert got.result["decision"] == "ACCEPT" and got.data["usage"]["seconds"] == 5.0
    s.close()


def test_parallel_writers_do_not_lose_or_corrupt_results(tmp_path):
    s = Store(tmp_path / "db.sqlite")

    def work(i):
        row = make_row(i, sid=str(i))
        key = submission_key(row).digest
        s.upsert_submission(row, key, 1)
        s.record_attempt(key, "evaluate", "evaluated")
        s.save_evaluation(key, record(key), "", "v2")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(work, range(2, 42)))
    assert s.counts()["submissions"] == 40 and len(s.saved_results("m", "p")) == 40
    s.close()


def test_importing_old_json_results_is_idempotent(tmp_path):
    row = make_row(2)
    key = submission_key(row).digest
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / f"a1_{key}_m_p.json").write_text(json.dumps(record(key)), encoding="utf-8")
    s = Store(tmp_path / "db.sqlite")
    assert dict(s.import_cache_dir(cache, [row])) == {"imported": 1}
    assert dict(s.import_cache_dir(cache, [row])) == {"already in the database": 1}
    assert s._db.execute("SELECT student_name FROM submissions").fetchone()[0] == "Asha Rao"  # details came from the workbook row
    s.close()


def _evaluator(calls):
    def f(pdf, system, task, model):
        calls.append(model)
        return fake_result(load_rubric(1)), Usage(model, 1.0, 100, 50, 1)
    return f


def test_evaluate_row_saves_to_the_database_and_reuses_it(tmp_path):
    s, calls = Store(tmp_path / "db.sqlite"), []
    fetch = lambda url: FetchResult(OK, "application/pdf", make_pdf())
    kw = dict(model="m", system_prompt="s", store=s, fetcher=fetch, evaluator=_evaluator(calls))
    first = evaluate_row(make_row(2), **kw)
    second = evaluate_row(make_row(2), **kw)
    assert first.status == EVALUATED and not first.cached and second.cached and calls == ["m"]  # no second model call
    assert len(s.saved_results("m", PROMPT_VERSION)) == 1
    forced = evaluate_row(make_row(2), force=True, **kw)
    assert not forced.cached and calls == ["m", "m"] and s.counts()["evaluations (all)"] == 2  # old one kept
    s.close()


def test_skips_are_recorded_with_their_reason(tmp_path):
    s = Store(tmp_path / "db.sqlite")
    row = make_row(3, sid="8")
    out = evaluate_row(row, model="m", system_prompt="s", store=s,
                       fetcher=lambda url: FetchResult(RESTRICTED, detail="redirected to sign-in"), evaluator=_evaluator([]))
    assert out.status == SKIPPED
    status, note = s.latest_attempts()[out.key]
    assert status == SKIPPED and "restricted" in note
    s.close()


def test_any_change_to_what_the_model_is_given_forces_a_new_evaluation(tmp_path):
    """Instructions, rubric, problem description, year, team name: a result saved under different inputs is not reused."""
    from tf_eval.knowledge.problem_bank import ProblemBank, ProblemEntry

    s, calls = Store(tmp_path / "db.sqlite"), []
    fetch = lambda url: FetchResult(OK, "application/pdf", make_pdf())
    base = dict(model="m", store=s, fetcher=fetch, evaluator=_evaluator(calls))
    bank = lambda text: ProblemBank([ProblemEntry(1, "Crop Monitoring", text, True)])

    evaluate_row(make_row(2), system_prompt="instructions v1", problem_bank=bank("description one"), **base)
    again = evaluate_row(make_row(2), system_prompt="instructions v1", problem_bank=bank("description one"), **base)
    assert again.cached and len(calls) == 1  # identical inputs: reused

    assert not evaluate_row(make_row(2), system_prompt="instructions v2", problem_bank=bank("description one"), **base).cached
    assert not evaluate_row(make_row(2), system_prompt="instructions v1", problem_bank=bank("description TWO"), **base).cached
    assert len(calls) == 3  # a new instruction text and a new description each caused a fresh evaluation

    changed_rubric = load_rubric(1).model_copy(update={"learning_objective": "a different objective"})
    import tf_eval.evaluation.pipeline as pipeline
    original = pipeline.load_rubric
    pipeline.load_rubric = lambda n: changed_rubric
    try:
        assert not evaluate_row(make_row(2), system_prompt="instructions v1", problem_bank=bank("description one"), **base).cached
    finally:
        pipeline.load_rubric = original
    assert len(calls) == 4  # and so did a change inside the rubric
    s.close()
