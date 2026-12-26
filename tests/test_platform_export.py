import openpyxl

from tf_eval.identity.submission_key import submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow
from tf_eval.knowledge.rubric import load_rubric
from tf_eval.outputs.evaluation_log import write_evaluation_log
from tf_eval.outputs.platform_workbook import IDENTITY_COLUMNS, load_layouts, simple_layouts, write_platform_workbook
from tf_eval.outputs.saved_results import SavedResult

SUB = {1: "Submission 1: Introduction to Design Thinking", 2: "Submission 2: Mind Map & Empathy",
       3: "Submission 3: Synthesizing Research, Persona & User Journey"}


def make_row(n, assignment, sid="7", link="https://drive.google.com/file/d/abcdefghij/view"):
    vals = {c: "" for c in C.SOURCE_COLUMNS}
    vals.update({C.STUDENT_NAME: "Asha Rao", C.STUDENT_ID: sid, C.COHORT: "SoE-2", C.PS_NAME: "Crop Monitoring",
                 C.PS_ID: "fc98", C.TEAM_NAME: "Team X", C.SUBMISSION_NAME: SUB[assignment], C.SUBMITTED_LINK: link})
    return SourceRow(row_number=n, values=vals)


def saved_for(row, assignment, decision="ACCEPT"):
    rubric = load_rubric(assignment)
    key = submission_key(row).digest
    data = {
        "submission_key": {"digest": key}, "model": "m", "prompt_version": "p", "text_chars": 900, "quotes_checked": 2,
        "quotes_found": 2, "missing_quotes": [], "usage": {"seconds": 5.0, "input_tokens": 100, "output_tokens": 50},
        "result": {
            "criteria": [{"id": q.id, "rating": "Good", "evidence": "p1: ok", "reasoning": "fine"} for q in rubric.questions],
            "platform_alignment": "Strong alignment", "alignment_note": "matches", "evidence_limitations": [],
            "student_feedback": "Team X, you described the farmers well; next add exact quotes.",
            "remark": "Good start, add evidence", "decision": decision, "decision_reason": "enough",
        },
    }
    return SavedResult(key, assignment, data, "2026-12-23 16:00")


def test_the_prompt_document_layout_has_its_column_counts():
    lay = load_layouts()
    assert [len(lay[a]) for a in (1, 2, 3)] == [15, 16, 15]
    assert [c["header"] for c in lay[2]].count("Problem Statement Id") == 1  # the repeat in the older layout is gone
    # Assignment 3: the layout prints Pain Points third and Journey Mapping fourth, the rubric has them the other way round,
    # so columns are tied to questions by NAME
    assert [c["question"] for c in lay[3] if c["kind"] == "rating"] == ["q1", "q2", "q4", "q3"]


def test_platform_workbook_fills_official_columns_and_leaves_unevaluated_rows_blank(tmp_path):
    done, missing = make_row(2, 1), make_row(3, 1, sid="8", link="https://drive.google.com/file/d/zzzzzzzzzz/view")
    out, counts = write_platform_workbook([done, missing], {submission_key(done).digest: saved_for(done, 1, "RESUBMIT")},
                                          tmp_path / "p.xlsx")
    ws = openpyxl.load_workbook(out)["Assignment 1"]
    rows = list(ws.iter_rows(values_only=True))
    assert [c["header"] for c in simple_layouts()[1]] == list(rows[0])
    assert rows[1][0] == "Asha Rao" and rows[1][7].startswith("https://")  # identity copied, link is the eighth column
    assert rows[1][8:13] == ("Good",) * 5 and rows[1][14] == "Re-Submit"
    assert rows[2][0] == "Asha Rao" and all(v in (None, "") for v in rows[2][8:])  # no result: evaluation columns blank
    assert dict(counts) == {"evaluated": 1, "left blank (no result)": 1}


def test_assignment_3_sheet_has_four_ratings_in_the_official_order(tmp_path):
    row = make_row(2, 3)
    out, _ = write_platform_workbook([row], {submission_key(row).digest: saved_for(row, 3)}, tmp_path / "p.xlsx")
    rows = list(openpyxl.load_workbook(out)["Assignment 3"].iter_rows(values_only=True))
    assert list(rows[0][8:12]) == ["1. User Persona Clarity", "2. User Understanding & Empathy",
                                   "3. User Journey Mapping", "4. Pain Point Identification"]  # the rubric's order, numbered 1 to 4
    assert rows[1][8:12] == ("Good",) * 4 and rows[1][12].startswith("Team X") and rows[1][13] == "Accepted"
    assert list(rows[0][12:]) == ["Overall Feedback", "Accepted / Re-Submit"]


def test_every_sheet_starts_with_the_same_eight_identity_columns_in_the_agreed_order():
    assert IDENTITY_COLUMNS == ("Student Name", "Student Unique id", "Cohort", "Problem Statement Name",
                                "Problem Statement Id", "Team Name", "Submission Name", "Submitted Link")
    for a, cols in simple_layouts().items():
        assert [c["header"] for c in cols[:8]] == list(IDENTITY_COLUMNS)
        assert [c["kind"] for c in cols[8:]] == ["rating"] * len(load_rubric(a).questions) + ["feedback", "status"]


def test_the_longer_prompt_document_layout_is_still_available(tmp_path):
    row = make_row(2, 1)
    out, _ = write_platform_workbook([row], {submission_key(row).digest: saved_for(row, 1)}, tmp_path / "p.xlsx", load_layouts())
    rows = list(openpyxl.load_workbook(out)["Assignment 1"].iter_rows(values_only=True))
    assert [c["header"] for c in load_layouts()[1]] == list(rows[0]) and len(rows[0]) == 15


def test_log_lists_evidence_and_marks_missing_results_for_review(tmp_path):
    done, bad = make_row(2, 2), make_row(3, 2, sid="99", link="my_file.pdf")
    out = write_evaluation_log([done, bad], {submission_key(done).digest: saved_for(done, 2)}, "m", tmp_path / "l.xlsx")
    wb = openpyxl.load_workbook(out)
    subs = list(wb["Submissions"].iter_rows(values_only=True))
    assert subs[1][8].startswith("Evaluated") and subs[1][15] == "Strong alignment"
    assert subs[2][8] == "Needs mentor review" and "no web link" in subs[2][9]
    assert len(list(wb["Rating evidence"].iter_rows(values_only=True))) == 1 + 5  # header + five questions
