import openpyxl
import pytest

from tf_eval.accuracy.compare import RatingPair, decision_table, rates, weighted_kappa
from tf_eval.accuracy.cost import Pricing, load_pricing
from tf_eval.accuracy.manual import ACCEPT, RESUBMIT, load_manual, normalize_decision, normalize_rating


@pytest.mark.parametrize("raw,label,typo", [
    ("Very Good", "Very Good", False), ("very good", "Very Good", False), ("  outstanding ", "Outstanding", False),
    ("veryg good", "Very Good", True), ("Need improvement", "Needs Improvement", True), ("Incomplete", "Incomplete", False),
    ("", None, False), ("banana", None, False),
])
def test_ratings_are_mapped_to_official_labels_and_typos_are_flagged(raw, label, typo):
    assert normalize_rating(raw) == (label, typo)


@pytest.mark.parametrize("raw,expected", [
    ("Accepted", ACCEPT), ("Accpted", ACCEPT), ("Accept", ACCEPT), ("Re-Submit", RESUBMIT), ("Resubmit", RESUBMIT),
    ("Re-submit", RESUBMIT), ("", None), ("pending", None),
])
def test_decisions_are_mapped(raw, expected):
    assert normalize_decision(raw) == expected


def pair(mentor, ai):
    return RatingPair(1, "q1", mentor, ai)


def test_rates_and_bias_sign():
    r = rates([pair("Good", "Good"), pair("Good", "Very Good"), pair("Good", "Incomplete")])
    assert r.n == 3 and round(r.exact, 3) == 0.333 and round(r.within_one, 3) == 0.667
    assert round(r.bias, 3) == round((0 + 1 - 2) / 3, 3)  # positive would mean the AI is more generous
    assert rates([]) is None


def test_kappa_is_one_for_perfect_agreement_and_lower_otherwise():
    labels = ["Outstanding", "Good", "Incomplete", "Very Good"]
    assert weighted_kappa([pair(x, x) for x in labels]) == 1.0
    assert weighted_kappa([pair("Outstanding", "Incomplete"), pair("Incomplete", "Outstanding")]) < 0
    assert weighted_kappa([pair("Good", "Good")]) is None  # nothing to compare against chance


def test_decision_table_counts_the_two_kinds_of_miss():
    d = decision_table([(1, ACCEPT, ACCEPT), (1, ACCEPT, RESUBMIT), (1, RESUBMIT, ACCEPT), (1, RESUBMIT, RESUBMIT), (1, RESUBMIT, RESUBMIT)])
    assert d["n"] == 5 and d["accuracy"] == 3 / 5
    assert d["resubmit_caught"] == 2 / 3 and d["resubmit_precision"] == 2 / 3
    assert d["ai_accepted_a_mentor_resubmit"] == 1 and d["ai_resubmitted_a_mentor_accept"] == 1


def test_cost_in_dollars_and_rupees():
    p = Pricing(90.0, "x", "", {"m": {"input_per_million_usd": 0.25, "output_per_million_usd": 1.5}})
    usd = p.usd("m", 2_000_000, 1_000_000)
    assert usd == 0.5 + 1.5 and p.inr(usd) == 180.0
    with pytest.raises(KeyError):
        p.usd("unknown", 1, 1)


def test_price_list_has_both_models_and_a_rate():
    p = load_pricing()
    assert p.usd_to_inr > 0 and {"gemini-3.1-flash-lite", "gpt-6-luna"} <= set(p.models)


def test_manual_ratings_are_matched_to_rubric_questions_by_name(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Student Name", "Student Unique id", "Cohort", "Problem Statement Name", "Problem Statement Id", "Team Name",
               "Submission Name", "Submitted Link", "1. User Persona Clarity", "2. User Understanding & Empathy",
               "4. Pain Point Identification", "5. Problem Definition ", "4. Additional Feedback / (What stood out)",
               "Select Status / (Accepted / Re-Submit)"])
    ws.append(["Asha", "7", "SoE-1", "Crop", "fc98", "T", "Submission 3: Synthesizing Research", "http://x",
               "Outstanding", "Very Good", "Good", "Needs Improvement", "Nice work", "Accepted"])
    wb.save(tmp_path / "m.xlsx")
    (row,) = load_manual(tmp_path / "m.xlsx")
    # Persona = q1, Understanding = q2, Pain Points = q4 in the new rubric; "Problem Definition" is not a rubric question any more
    assert row.ratings == {"q1": "Outstanding", "q2": "Very Good", "q4": "Good"}
    assert any("Problem Definition" in i and "not compared" in i for i in row.issues)
    assert row.feedback == "Nice work" and row.decision == ACCEPT


def test_a_model_without_a_price_leaves_its_cost_blank_instead_of_failing(tmp_path):
    from tf_eval.accuracy.compare import ModelComparison
    from tf_eval.outputs.accuracy_report import write_accuracy_report

    out = write_accuracy_report([], [("brand-new-model", {}, ModelComparison("brand-new-model"))], load_pricing(), tmp_path / "a.xlsx")
    ws = openpyxl.load_workbook(out)["Time & cost"]
    assert ws.cell(2, 1).value == "brand-new-model" and ws.cell(2, 9).value is None  # US$ blank
    assert any("NO PRICE for brand-new-model" in str(c.value) for row in ws.iter_rows() for c in row if c.value)


def test_every_sheet_is_read_and_a_header_without_a_full_stop_still_counts(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Assignment 3"
    head = ["Student Name", "Student Unique id", "Cohort", "Problem Statement Name", "Problem Statement Id", "Team Name",
            "Submission Name", "Submitted Link"]
    ws.append(head + ["1. User Persona Clarity", "2. User Understanding & Empathy", "3 User Journey Mapping",
                      "4. Pain Point Identification", "4. Additional Feedback", "Select Status"])
    ws.append(["Asha", "7", "SoE-1", "Crop", "fc98", "T", "Submission 3: Synthesizing Research", "http://x",
               "Outstanding", "Very Good", "Good", "Need improvement", "Nice", "Accepted"])
    ws2 = wb.create_sheet("Assignment 1")
    ws2.append(head + ["1. User and Context", "6. Additional Feedback", "Select Status"])
    ws2.append(["Ravi", "8", "SoE-1", "Crop", "fc98", "U", "Submission 1: Introduction to Design Thinking", "http://y",
                "Good", "OK", "Re-Submit"])
    wb.save(tmp_path / "m.xlsx")
    a3, a1 = sorted(load_manual(tmp_path / "m.xlsx"), key=lambda r: -(r.assignment or 0))
    assert a3.ratings == {"q1": "Outstanding", "q2": "Very Good", "q3": "Good", "q4": "Needs Improvement"}  # Journey Mapping is q3
    assert a1.ratings == {"q1": "Good"} and a1.decision == "RESUBMIT" and a3.decision == "ACCEPT"


def test_a_manual_row_is_matched_by_student_problem_id_and_assignment_when_only_the_problem_name_differs():
    from tf_eval.accuracy.compare import Result, align_keys
    from tf_eval.accuracy.manual import ManualRow

    def manual(key, student="10233", ps_id="35fd"):
        return ManualRow(assignment=3, key=key, excel_row=2, student_id=student, student_name="A", team="VisionX", ps_name="VisionX",
                         cohort="SoE-1", ratings={}, decision=None, source="m.xlsx", ps_id=ps_id)

    result = Result("k-new", 3, {}, None, 1.0, 1, 1, loose=("35fd", "10233", 3))
    other = Result("k-other", 3, {}, None, 1.0, 1, 1, loose=("aaaa", "99", 3))
    row = manual("k-old")
    assert align_keys([row], {"k-new": result, "k-other": other}) == 1 and row.key == "k-new" and "matched to the result" in row.issues[-1]
    assert align_keys([manual("k-new")], {"k-new": result}) == 0  # an exact match is left alone
    assert align_keys([manual("k-x", ps_id="zzzz")], {"k-new": result}) == 0  # a different problem id: no guess
    twin = Result("k-twin", 3, {}, None, 1.0, 1, 1, loose=("35fd", "10233", 3))
    assert align_keys([manual("k-old")], {"k-new": result, "k-twin": twin}) == 0  # two candidates: no guess
