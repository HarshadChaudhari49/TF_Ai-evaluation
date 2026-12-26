"""Load and validate the official assignment rubrics from config/rubrics/."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, field_validator, model_validator

from tf_eval.settings import CONFIG_DIR

RUBRIC_SET = "v2"  # config/rubrics/<set>/; v1 is the earlier official-question set, kept for reference
RUBRIC_DIR = CONFIG_DIR / "rubrics" / RUBRIC_SET

# The official five-level scale, best to worst. Do not add levels or scores.
RATINGS = ("Outstanding", "Very Good", "Good", "Needs Improvement", "Incomplete")
GOOD_OR_ABOVE = frozenset(RATINGS[:3])


class Question(BaseModel):
    id: str
    number: str  # numbering as printed in the official rubric
    area: str
    question: str  # exact official wording
    considerations: list[str]  # what to look for in the submission
    stronger: str = ""  # what stronger performance looks like
    common_gaps: str = ""  # typical weaknesses to check
    original_number: str = ""  # number in the source rubric, when questions were renumbered after one was dropped

    @field_validator("considerations")
    @classmethod
    def _not_empty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("a question needs at least one consideration")
        return v


class Rubric(BaseModel):
    assignment: int
    title: str
    subtitle: str
    evaluation_type: str
    individual: bool  # True: graded per submitting student, not per team
    has_status: bool  # True: this project produces an Accept/Resubmit decision for the assignment
    status_is_official: bool = True  # False: the platform form has no such field; the decision is advisory
    accept_min_good_or_above: int | None
    learning_objective: str = ""
    deliverables: list[str] = []
    excluded_criteria: list[dict[str, str]] = []  # in the source rubric but deliberately not rated here
    questions: list[Question]

    @model_validator(mode="after")
    def _consistent(self) -> "Rubric":
        ids = [q.id for q in self.questions]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate question ids")
        if self.has_status != (self.accept_min_good_or_above is not None):
            raise ValueError("accept_min_good_or_above must be set exactly when has_status is true")
        if self.accept_min_good_or_above is not None and self.accept_min_good_or_above > len(self.questions):
            raise ValueError("accept threshold exceeds number of questions")
        return self


class RubricNotSupplied(LookupError):
    """No official rubric exists for this assignment. Never invent one."""


def available_assignments(directory: Path = RUBRIC_DIR) -> list[int]:
    return sorted(int(p.stem.split("_")[1]) for p in directory.glob("assignment_*.json"))


@lru_cache(maxsize=None)
def load_rubric(assignment: int, directory: Path = RUBRIC_DIR) -> Rubric:
    path = directory / f"assignment_{assignment}.json"
    if not path.exists():
        raise RubricNotSupplied(f"No rubric supplied for assignment {assignment}")
    rubric = Rubric.model_validate(json.loads(path.read_text(encoding="utf-8")))
    if rubric.assignment != assignment:
        raise ValueError(f"{path.name} declares assignment {rubric.assignment}")
    return rubric
