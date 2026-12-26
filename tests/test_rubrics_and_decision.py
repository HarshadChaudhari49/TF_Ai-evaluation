import json

import pytest

from tf_eval.evaluation.decision import ACCEPT, REVIEW, suggest_decision, validate_ratings
from tf_eval.knowledge.rubric import RATINGS, Rubric, RubricNotSupplied, available_assignments, load_rubric


def test_three_official_rubrics_are_available_and_valid():
    assert available_assignments() == [1, 2, 3]
    for n in (1, 2, 3):
        r = load_rubric(n)
        assert len(r.questions) == (4 if n == 3 else 5)  # A3: User Journey Mapping is not rated
        assert all(q.considerations for q in r.questions)


def test_assignment_2_is_team_work_and_its_form_has_a_status_field():
    r = load_rubric(2)
    assert not r.individual and r.has_status and r.status_is_official and r.accept_min_good_or_above == 3
    assert not load_rubric(1).individual and load_rubric(1).has_status and load_rubric(1).status_is_official


def test_official_wording_is_exact():
    assert load_rubric(1).questions[3].question == (
        'How clearly has the student framed the problem and created a relevant "How Might We" question?'
    )
    assert load_rubric(3).questions[3].area == "Pain Point Identification"  # 4 questions in the new rubric


def test_rating_scale_uses_needs_improvement():
    assert RATINGS == ("Outstanding", "Very Good", "Good", "Needs Improvement", "Incomplete")


def test_missing_rubric_is_never_invented():
    with pytest.raises(RubricNotSupplied):
        load_rubric(4)


def test_decision_threshold():
    r = load_rubric(1)
    ids = [q.id for q in r.questions]
    three_good = dict(zip(ids, ["Good", "Very Good", "Outstanding", "Needs Improvement", "Incomplete"]))
    two_good = dict(zip(ids, ["Good", "Very Good", "Needs Improvement", "Needs Improvement", "Incomplete"]))
    assert suggest_decision(three_good, r) == ACCEPT
    assert suggest_decision(two_good, r) == REVIEW  # never auto-RESUBMIT


def test_assignment_2_also_gets_a_decision_suggestion():
    r = load_rubric(2)
    assert suggest_decision({q.id: "Good" for q in r.questions}, r) == ACCEPT
    assert suggest_decision({q.id: "Incomplete" for q in r.questions}, r) == REVIEW


def test_ratings_must_match_rubric_exactly():
    r = load_rubric(1)
    ok = {q.id: "Good" for q in r.questions}
    validate_ratings(ok, r)
    with pytest.raises(ValueError):
        validate_ratings({**ok, "q6": "Good"}, r)
    with pytest.raises(ValueError):
        validate_ratings({**ok, "q1": "Improvement"}, r)  # old blueprint label is invalid
    with pytest.raises(ValueError):
        validate_ratings({k: v for k, v in ok.items() if k != "q5"}, r)


def test_inconsistent_status_config_rejected():
    data = json.loads(json.dumps({
        "assignment": 9, "title": "t", "subtitle": "s", "evaluation_type": "e",
        "individual": False, "has_status": True, "accept_min_good_or_above": None,
        "questions": [{"id": "q1", "number": "1", "area": "a", "question": "q", "considerations": ["c"]}],
    }))
    with pytest.raises(ValueError):
        Rubric.model_validate(data)
