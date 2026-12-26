import pytest

from tf_eval.evaluation.prompt_builder import ProblemContext, build_task, load_system_prompt
from tf_eval.identity.cohort import cohort_year
from tf_eval.knowledge.rubric import load_rubric

PS = ProblemContext("fc98", "Crop Monitoring")


@pytest.mark.parametrize("label,year", [("SoE-1", 1), ("SoF-2", 2), ("TMSL-3", 3), (" SoE-2 ", 2),
                                        ("2", 2), ("3", 3), ("", None), ("4", None), ("SoE-4", None), ("SoE", None), ("Second year", None)])
def test_year_is_the_digit_after_the_dash_or_a_bare_digit(label, year):
    assert cohort_year(label) == year


def test_known_cohort_applies_the_calibration_for_that_year():
    task = build_task(load_rubric(1), PS, "T", cohort="SoE-2")
    assert "2nd year" in task and "calibration" in task


def test_unknown_cohort_is_never_guessed():
    task = build_task(load_rubric(1), PS, "T", cohort="Second year")
    assert "could not be determined" in task and "Do not infer" in task
    assert "not provided" in build_task(load_rubric(1), PS, "T", cohort="")


def test_task_carries_the_review_indicators_and_the_required_deliverables():
    task = build_task(load_rubric(1), PS, "T")
    assert "Learning objective:" in task and "Required deliverables" in task
    assert "Stronger performance:" in task and "Common gaps to check:" in task


def test_assignments_1_and_2_keep_all_five_questions():
    for n in (1, 2):
        r = load_rubric(n)
        assert len(r.questions) == 5 and r.has_status and r.deliverables and r.learning_objective


def test_assignment_3_has_the_four_questions_of_the_new_rubric():
    r = load_rubric(3)
    assert [q.area for q in r.questions] == ["User Persona Clarity", "User Understanding & Empathy", "User Journey Mapping",
                                             "Pain Point Identification"]
    assert [q.id for q in r.questions] == ["q1", "q2", "q3", "q4"]
    assert not r.excluded_criteria  # nothing is dropped any more; Problem Definition is simply not in the new rubric
    assert "Not rated in this assignment" not in build_task(r, PS, "T")


def test_the_not_rated_note_is_still_added_when_a_rubric_excludes_a_criterion():
    r = load_rubric(3).model_copy(update={"excluded_criteria": [{"number": "3", "area": "User Journey Mapping", "question": "q"}]})
    task = build_task(r, PS, "T")
    assert "Not rated in this assignment" in task and "User Journey Mapping" in task


def test_system_prompt_v4_has_framework_calibration_and_program_rules():
    text = load_system_prompt()
    assert "Cohort-based calibration" in text and "1st year - Beginner" in text
    assert "Accept / Resubmit decision guidance" in text
    assert "program rules" in text and "Return only JSON" in text
    assert "Mandatory Final Evaluation Output Format" not in text  # the Excel layout is the program's job
