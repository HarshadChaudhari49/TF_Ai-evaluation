import openpyxl

from tf_eval.accuracy.compare import Result
from tf_eval.accuracy.cost import load_pricing
from tf_eval.accuracy.manual import ManualRow
from tf_eval.identity.submission_key import submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow
from tf_eval.outputs.comparison_workbook import short_name, write_comparison_workbook


def row(n, student, sub=1):
    vals = {c: "" for c in C.SOURCE_COLUMNS}
    vals.update({C.STUDENT_NAME: f"Student {student}", C.STUDENT_ID: student, C.COHORT: "SoE-1", C.PS_NAME: "Crop Monitoring",
                 C.PS_ID: "fc98", C.TEAM_NAME: f"Team {student}", C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking",
                 C.SUBMITTED_LINK: "https://drive.google.com/file/d/abcdefghij/view"})
    return SourceRow(n, vals)


def manual_for(r, ratings, decision, feedback="Good work."):
    return ManualRow(1, submission_key(r).digest, r.row_number, r.get(C.STUDENT_ID), r.get(C.STUDENT_NAME), r.get(C.TEAM_NAME),
                     r.get(C.PS_NAME), "SoE-1", dict(zip(["q1", "q2", "q3", "q4", "q5"], ratings)), decision, "m.xlsx", feedback=feedback)


def result_for(r, ratings, decision, seconds=5.0):
    return Result(submission_key(r).digest, 1, dict(zip(["q1", "q2", "q3", "q4", "q5"], ratings)), decision, seconds, 9000, 700,
                  feedback="Hello team.", decision_reason="Because of the evidence.")


def build(tmp_path, models=("gemini-3.1-flash-lite", "gpt-6-luna")):
    r1, r2 = row(2, "7"), row(3, "8")
    manual = [manual_for(r1, ["Very Good"] * 5, "ACCEPT"), manual_for(r2, ["Good"] * 5, "RESUBMIT")]
    results = {
        models[0]: {submission_key(r1).digest: result_for(r1, ["Outstanding"] * 5, "ACCEPT"), submission_key(r2).digest: result_for(r2, ["Good"] * 5, "ACCEPT")},
        models[1]: {submission_key(r1).digest: result_for(r1, ["Good"] * 5, "RESUBMIT", 12.0), submission_key(r2).digest: result_for(r2, ["Needs Improvement"] * 5, "RESUBMIT", 14.0)},
    }
    return write_comparison_workbook([r1, r2], manual, results, load_pricing(), tmp_path / "c.xlsx"), models


def test_sheets_follow_the_example_layout(tmp_path):
    out, _ = build(tmp_path)
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["Summary", "Assignment 1", "Analysis", "Deviations", "Time & Cost", "Score Data", "Decision Data", "Usage per Submission"]
    ws = wb["Assignment 1"]
    assert [c.value for c in ws[2]][8:14] == ["Manual", "Gemini", "Luna", "Manual", "Gemini", "Luna"]  # three columns per question
    assert str(ws["I1"].value).startswith("1. User and Context") and ws.freeze_panes == "B3"
    assert len(ws.merged_cells.ranges) >= 5 + 2  # a merged group for every question, the feedback and the status
    assert [ws.cell(3, c).value for c in (9, 10, 11)] == ["Very Good", "Outstanding", "Good"]  # manual, Gemini, Luna
    assert ws.cell(4, ws.max_column - 2).value == "Re-Submit" and ws.cell(4, ws.max_column - 1).value == "Accepted"  # row 2: manual, Gemini, Luna statuses
    assert ws.cell(4, ws.max_column - 2).fill.fgColor.rgb.endswith("F4B8B3")


def test_summary_has_decisions_time_cost_and_who_is_closer(tmp_path):
    out, _ = build(tmp_path)
    text = " ".join(str(c.value) for row in openpyxl.load_workbook(out)["Summary"].iter_rows() for c in row if c.value is not None)
    assert "Decisions: how many were accepted and sent back" in text and "All assignments" in text
    assert "Total cost (₹)" in text and "Seconds per submission (average)" in text and "Estimated cost for 10,000 submissions" in text
    assert "Which one is closer to the manual grades" in text and "Same Accept / Re-Submit as manual" in text
    assert "Input tokens (total)" in text and "Tokens per submission (average, input + output)" in text
    assert "Gemini marks" in text and "Luna marks" in text and "answering \"Accept\" for everyone" in text


def test_deviations_list_only_submissions_where_a_model_differs_and_give_the_reasons(tmp_path):
    out, _ = build(tmp_path)
    ws = openpyxl.load_workbook(out)["Deviations"]
    rows = [[c.value for c in r] for r in ws.iter_rows(min_row=5) if r[0].value is not None]
    assert len(rows) == 2  # both submissions have a model that differs from the manual decision
    assert "Because of the evidence." in rows[0]


def test_a_model_without_a_price_does_not_break_the_workbook(tmp_path):
    out, _ = build(tmp_path, models=("gemini-3.1-flash-lite", "brand-new-model"))
    text = " ".join(str(c.value) for row in openpyxl.load_workbook(out)["Time & Cost"].iter_rows() for c in row if c.value is not None)
    assert "no price" in text


def test_model_names_are_shortened():
    assert short_name("gemini-3.1-flash-lite") == "Gemini" and short_name("gpt-6-luna") == "Luna" and short_name("other") == "other"


def test_every_submission_shows_its_own_time_tokens_and_cost(tmp_path):
    out, _ = build(tmp_path)
    ws = openpyxl.load_workbook(out)["Usage per Submission"]
    head = [c.value for c in ws[1]]
    assert head[4:8] == ["Gemini: seconds", "Gemini: input tokens", "Gemini: output tokens", "Gemini: cost (₹)"]
    first = [c.value for c in ws[2]]
    assert first[4:7] == [5.0, 9000, 700] and first[7] > 0 and first[8:11] == [12.0, 9000, 700]
