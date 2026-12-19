"""Deterministic starting point for the Accept/Resubmit decision.

The official guidance is a judgement guide, not a formula: 3+ criteria at Good or above
normally means Accept, but Resubmit is reserved for a missing central outcome or essential
deliverable. So this function only ever *suggests* ACCEPT. Anything below the threshold is
sent to a mentor/AI judgement step instead of being auto-rejected.
"""

from __future__ import annotations

from collections.abc import Mapping

from tf_eval.knowledge.rubric import GOOD_OR_ABOVE, RATINGS, Rubric

ACCEPT = "ACCEPT"
REVIEW = "REVIEW"


def validate_ratings(ratings: Mapping[str, str], rubric: Rubric) -> None:
    """Exactly one allowed rating per rubric question; nothing missing or unknown."""
    expected = {q.id for q in rubric.questions}
    if set(ratings) != expected:
        raise ValueError(f"Rating ids {sorted(ratings)} do not match rubric ids {sorted(expected)}")
    bad = {k: v for k, v in ratings.items() if v not in RATINGS}
    if bad:
        raise ValueError(f"Invalid rating labels: {bad}")


def suggest_decision(ratings: Mapping[str, str], rubric: Rubric) -> str | None:
    """None when the assignment has no status field; otherwise ACCEPT or REVIEW."""
    validate_ratings(ratings, rubric)
    if not rubric.has_status:
        return None
    good = sum(1 for r in ratings.values() if r in GOOD_OR_ABOVE)
    return ACCEPT if good >= rubric.accept_min_good_or_above else REVIEW
