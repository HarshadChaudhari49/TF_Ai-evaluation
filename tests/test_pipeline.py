import pytest

pymupdf = pytest.importorskip("pymupdf")

from tf_eval.access.drive import OK, RESTRICTED, FetchResult
from tf_eval.evaluation.gemini import Usage
from tf_eval.evaluation.pipeline import EVALUATED, SKIPPED, evaluate_row
from tf_eval.evaluation.schema import EvaluationResult
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow
from tf_eval.knowledge.rubric import load_rubric

LONG = "We interviewed two commuters about severe weather. " * 20
QUOTE = "We interviewed two commuters about severe weather"


def make_pdf(text=LONG) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    if text:
        page.insert_textbox(pymupdf.Rect(40, 40, 550, 800), text, fontsize=10)
    return doc.tobytes()


def make_row(assignment="Submission 1: Introduction to Design Thinking", link="https://drive.google.com/file/d/abcdefghij/view"):
    vals = {c: "" for c in C.SOURCE_COLUMNS}
    vals.update({C.TEAM_NAME: "Team X", C.PS_NAME: "Crop Monitoring", C.PS_ID: "fc98",
                 C.SUBMISSION_NAME: assignment, C.SUBMITTED_LINK: link})
    return SourceRow(row_number=7, values=vals)


def fake_result(rubric, rating="Good", decision="ACCEPT", evidence=f'p1: "{QUOTE}"', alignment="Strong alignment"):
    return EvaluationResult.model_validate({
        "criteria": [{"id": q.id, "rating": rating, "evidence": evidence, "reasoning": "Reasonable."} for q in rubric.questions],
        "platform_alignment": alignment, "alignment_note": "ok", "evidence_limitations": [],
        "student_feedback": "You described the commuters well; next add exact quotes.",
        "remark": "Good start, add more evidence",
        "decision": decision if rubric.has_status else None, "decision_reason": "x" if rubric.has_status else None,
    })


def run(tmp_path, row, result_kwargs=None, pdf=None, fetch=None, calls=None, **kw):
    r = load_rubric(1)

    def evaluator(pdf_bytes, system, task, model):
        if calls is not None:
            calls.append(model)
        return fake_result(r, **(result_kwargs or {})), Usage(model, 1.0, 100, 50, 1)

    fetcher = fetch or (lambda url: FetchResult(OK, "application/pdf", pdf or make_pdf()))
    return evaluate_row(row, model="m", system_prompt="s", cache_dir=tmp_path, fetcher=fetcher, evaluator=evaluator, **kw)


def test_good_evaluation_has_verified_quotes_and_no_flags(tmp_path):
    o = run(tmp_path, make_row())
    assert o.status == EVALUATED and o.quotes_checked == 5 and o.quotes_found == 5
    assert o.flags == []


def test_assignment_without_rubric_is_skipped_without_fetching(tmp_path):
    def boom(url):
        raise AssertionError("must not fetch")

    o = run(tmp_path, make_row("Submission 4: Ideation and Creative Problem-Solving"), fetch=boom)
    assert o.status == SKIPPED and "no official rubric" in o.note


def test_restricted_link_is_skipped_with_reason(tmp_path):
    o = run(tmp_path, make_row(), fetch=lambda u: FetchResult(RESTRICTED, detail="HTTP 401"))
    assert o.status == SKIPPED and "restricted" in o.note


def test_invented_quote_is_flagged(tmp_path):
    o = run(tmp_path, make_row(), result_kwargs={"evidence": 'p1: "managers refused to share any handover notes"'})
    assert any(f.startswith("QUOTE_NOT_FOUND") for f in o.flags)


def test_image_only_pdf_is_marked_unverified(tmp_path):
    o = run(tmp_path, make_row(), pdf=make_pdf(""))
    assert any(f.startswith("UNVERIFIED") for f in o.flags)


def test_decision_conflict_is_flagged(tmp_path):
    o = run(tmp_path, make_row(), result_kwargs={"rating": "Good", "decision": "RESUBMIT"})
    assert any(f.startswith("DECISION_CONFLICT") for f in o.flags)


def test_weak_alignment_is_flagged(tmp_path):
    o = run(tmp_path, make_row(), result_kwargs={"alignment": "Weak alignment"})
    assert any(f.startswith("ALIGNMENT") for f in o.flags)


def test_second_run_uses_cache_and_force_overrides_it(tmp_path):
    calls: list[str] = []
    run(tmp_path, make_row(), calls=calls)
    again = run(tmp_path, make_row(), calls=calls)
    assert again.cached and calls == ["m"]
    run(tmp_path, make_row(), calls=calls, force=True)
    assert calls == ["m", "m"]


def test_all_outstanding_is_flagged_for_a_human_check(tmp_path):
    o = run(tmp_path, make_row(), result_kwargs={"rating": "Outstanding"})
    assert any(f.startswith("ALL_OUTSTANDING") for f in o.flags)


def test_cache_is_found_even_when_the_row_moves_in_a_new_export(tmp_path):
    calls: list[str] = []
    run(tmp_path, make_row(), calls=calls)
    moved = SourceRow(row_number=900, values=make_row().values)  # same submission, different row number
    again = run(tmp_path, moved, calls=calls)
    assert again.cached and calls == ["m"]
