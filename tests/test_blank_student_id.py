from types import SimpleNamespace

from tf_eval.cli import _pick_rows
from tf_eval.identity.submission_key import student_part, submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.checks import run_checks
from tf_eval.importing.excel_reader import SourceRow


def make(n=1, student_id="7", name="Asha Rao", team="Team X", link="https://drive.google.com/file/d/abcdefghij/view"):
    vals = {c: "" for c in C.SOURCE_COLUMNS}
    vals.update({C.STUDENT_ID: student_id, C.STUDENT_NAME: name, C.TEAM_NAME: team, C.PS_NAME: "Crop Monitoring",
                 C.PS_ID: "fc98", C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking",
                 C.SUBMITTED_LINK: link, C.COHORT: "SoE-1"})
    return SourceRow(row_number=n, values=vals)


def test_student_id_wins_and_name_only_stands_in_when_the_id_is_blank():
    assert student_part("7", "Asha Rao") == "7"
    assert student_part("", "  Asha   RAO ") == "name:asha rao"
    assert student_part("", "") == ""


def test_the_key_is_unchanged_when_the_id_is_present():
    assert submission_key(make(student_id="7")).student_id == "7"  # so every saved result stays valid


def test_blank_id_rows_get_their_own_stable_key_per_student():
    a, b = make(student_id="", name="Asha Rao"), make(student_id="", name="Ravi Kumar")
    assert submission_key(a).digest != submission_key(b).digest
    assert submission_key(a).digest == submission_key(make(student_id="", name="asha rao")).digest


def test_a_blank_id_is_noted_not_rejected():
    codes = {f.code: f.severity for f in run_checks([make(student_id="")])}
    assert codes.get("STUDENT_ID_BLANK") == "info" and "MISSING_REQUIRED" not in codes


def test_no_id_and_no_name_is_still_rejected():
    assert {f.code for f in run_checks([make(student_id="", name="")])} >= {"MISSING_REQUIRED"}


def test_working_submissions_with_a_blank_id_or_a_blank_team_are_picked_but_a_missing_problem_is_not():
    no_problem = make(4)
    no_problem.values[C.PS_NAME] = ""
    table = SimpleNamespace(rows=[make(1, student_id=""), make(2, team=""), make(3), no_problem])
    picked = [r.row_number for r in _pick_rows(table, SimpleNamespace(all=True, row=None))]
    assert picked == [1, 2, 3]


def test_a_blank_team_or_an_excel_error_is_noted_and_never_shown_to_the_ai():
    from tf_eval.evaluation.prompt_builder import ProblemContext, build_task
    from tf_eval.identity.team import usable_team_name
    from tf_eval.knowledge.rubric import load_rubric

    assert [usable_team_name(x) for x in ("", "  ", "#N/A", "#REF!", "#value!", "Team X", " Team  Y ")] == ["", "", "", "", "", "Team X", "Team  Y"]
    codes = {f.code: f.severity for f in run_checks([make(team="#N/A")])}
    assert codes.get("TEAM_NAME_BLANK") == "info" and "MISSING_REQUIRED" not in codes
    task = build_task(load_rubric(1), ProblemContext("fc98", "Crop Monitoring"), "", style_seed="k")
    assert "no team name is given" in task.lower() and "your team" in task
    assert "your team" not in build_task(load_rubric(1), ProblemContext("fc98", "Crop Monitoring"), "Team X", style_seed="k")
