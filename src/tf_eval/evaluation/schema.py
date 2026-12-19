"""The strict shape of what the AI must return, and checks against the rubric."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from tf_eval.knowledge.rubric import RATINGS, Rubric

Rating = Literal["Outstanding", "Very Good", "Good", "Needs Improvement", "Incomplete"]
Alignment = Literal["Strong alignment", "Partial alignment", "Weak alignment", "Unable to determine"]
Decision = Literal["ACCEPT", "RESUBMIT"]

assert set(Rating.__args__) == set(RATINGS)  # schema and official scale must never drift apart


class CriterionResult(BaseModel):
    id: str  # rubric question id, e.g. "q1"
    rating: Rating
    evidence: str = Field(min_length=3)  # short exact quote or precise pointer into the submission
    reasoning: str = Field(min_length=3)


class EvaluationResult(BaseModel):
    criteria: list[CriterionResult]
    platform_alignment: Alignment
    alignment_note: str
    evidence_limitations: list[str]
    student_feedback: str = Field(min_length=20)
    remark: str
    decision: Decision | None = None
    decision_reason: str | None = None

    @field_validator("remark")
    @classmethod
    def _remark_length(cls, v: str) -> str:
        words = len(v.split())
        if not 3 <= words <= 8:  # "approximately 5-6 words"; allow some slack
            raise ValueError(f"remark should be about 5-6 words, got {words}")
        return v


def check_against_rubric(result: EvaluationResult, rubric: Rubric) -> None:
    """Raise ValueError unless the result fits this assignment's rubric exactly."""
    got = [c.id for c in result.criteria]
    expected = [q.id for q in rubric.questions]
    if sorted(got) != sorted(expected):
        raise ValueError(f"Criteria ids {got} do not match rubric ids {expected}")
    if rubric.has_status and result.decision is None:
        raise ValueError("This assignment has a status field, so a decision is required")
    if not rubric.has_status and result.decision is not None:
        raise ValueError("This assignment has no status field; decision must be null")
