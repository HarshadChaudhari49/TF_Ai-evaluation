import pytest
from pydantic import ValidationError

from tf_eval.evaluation.prompt_builder import ProblemContext, build_task, load_system_prompt
from tf_eval.evaluation.schema import EvaluationResult, check_against_rubric
from tf_eval.knowledge.rubric import RATINGS, load_rubric


def result(rubric, decision="ACCEPT", **over):
    data = {
        "criteria": [
            {"id": q.id, "rating": "Good", "evidence": "slide 2 shows X", "reasoning": "Reasonable attempt."}
            for q in rubric.questions
        ],
        "platform_alignment": "Strong alignment",
        "alignment_note": "Matches the selected problem.",
        "evidence_limitations": [],
        "student_feedback": "You clearly described the user and context; next, add exact interview quotes.",
        "remark": "Good start, add more evidence",
        "decision": decision,
        "decision_reason": "Meets the outcome.",
    }
    data.update(over)
    return EvaluationResult.model_validate(data)


def test_system_prompt_names_every_rating_and_untrusted_rule():
    text = load_system_prompt()
    for label in RATINGS:
        assert label in text
    assert "untrusted" in text and "Never accuse" in text


def test_task_contains_all_questions_and_problem():
    r = load_rubric(1)
    task = build_task(r, ProblemContext("fc98", "Crop Monitoring"), "Future Engineers")
    for q in r.questions:
        assert q.question in task and q.id in task
    assert "Crop Monitoring" in task and "Description: not available" in task
    assert "at least 3 of 5" in task
    assert "Individual work" not in task


def test_my_idea_hint_and_assignment_2_is_judged_as_team_work():
    task = build_task(load_rubric(2), ProblemContext("66e8", '"My Idea"'), "T")
    assert "team-defined idea" in task
    assert "Individual work" not in task  # Assignment 2 is team work (owner, 24 Dec)
    assert "advisory" not in task and "at least 3 of 5" in task  # A2 form has a status field


def test_result_must_match_rubric():
    r1, r2 = load_rubric(1), load_rubric(2)
    check_against_rubric(result(r1), r1)
    check_against_rubric(result(r2), r2)  # A2 also needs a decision now
    with pytest.raises(ValueError):
        check_against_rubric(result(r1, decision=None), r1)  # status field needs a decision
    with pytest.raises(ValueError):
        check_against_rubric(result(r2, decision=None), r2)  # A2 needs a decision too
    with pytest.raises(ValueError):
        check_against_rubric(result(r2, criteria=result(r2).criteria[:4]), r2)


def test_schema_rejects_bad_labels_and_ignores_an_old_remark():
    r = load_rubric(1)
    with pytest.raises(ValidationError):
        result(r, criteria=[{"id": "q1", "rating": "Improvement", "evidence": "abc", "reasoning": "abc"}])
    assert not hasattr(result(r, remark="Good start"), "remark")  # an old saved result with a remark still loads; it is dropped


def test_prompt_does_not_forbid_solutions_the_rubric_asks_for():
    text = load_system_prompt()
    assert "never a fault" in text and "do not reward or suggest solutions" not in text


def test_retry_waits_are_short_for_hiccups_and_long_when_the_provider_is_busy():
    from tf_eval.evaluation.gemini import retry_wait_seconds

    assert [retry_wait_seconds(a, "ConnectError: getaddrinfo failed") for a in (1, 2, 3)] == [2, 4, 8]
    for text in ("ClientError: 429 RESOURCE_EXHAUSTED. You exceeded your current quota", "ServerError: 503 UNAVAILABLE"):
        assert [retry_wait_seconds(a, text) for a in (1, 2, 3, 4, 5, 6)] == [10, 20, 40, 60, 60, 60]  # never more than a minute
