import pandas as pd

from tf_eval.evaluation.pipeline import EVALUATED, RowOutcome
from tf_eval.evaluation.schema import EvaluationResult
from tf_eval.knowledge.rubric import load_rubric
from tf_eval.outputs.evaluation_report import write_evaluation_report


def outcome():
    r = load_rubric(1)
    res = EvaluationResult.model_validate({
        "criteria": [{"id": q.id, "rating": "Good", "evidence": "p1 shows it", "reasoning": "Fine."} for q in r.questions],
        "platform_alignment": "Strong alignment", "alignment_note": "ok", "evidence_limitations": [],
        "student_feedback": "You described the user well; next add exact interview quotes to back it up.",
        "remark": "Good start, add more evidence", "decision": "ACCEPT", "decision_reason": "Meets the outcome.",
    })
    return RowOutcome(row_number=5, key="abc123", team="Team X", ps_name="P", assignment=1, link="https://x",
                      status=EVALUATED, result=res, usage={"seconds": 1.0, "input_tokens": 10, "output_tokens": 5, "attempts": 1})


def test_summary_sheet_shows_feedback_and_remark_next_to_the_decision(tmp_path):
    path = write_evaluation_report([outcome()], "m", tmp_path / "r.xlsx")
    summary = pd.read_excel(path, sheet_name="Summary")
    cols = list(summary.columns)
    assert cols.index("Overall feedback") == cols.index("Decision") + 1
    assert "exact interview quotes" in summary["Overall feedback"].iloc[0]
    assert summary["Remark"].iloc[0] == "Good start, add more evidence"
    assert "Feedback" in pd.ExcelFile(path).sheet_names  # the copy-paste sheet still exists
