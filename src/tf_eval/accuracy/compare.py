"""Measure a model's saved results against the mentors' manual grades."""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from tf_eval.knowledge.rubric import RATINGS

from .manual import ACCEPT, RESUBMIT, ManualRow

# Best to worst, so a positive difference (AI minus mentor) means the AI was more generous.
SCORE = {r: len(RATINGS) - 1 - i for i, r in enumerate(RATINGS)}


@dataclass
class Result:
    key: str
    assignment: int
    ratings: dict[str, str]
    decision: str | None
    seconds: float
    input_tokens: int
    output_tokens: int
    feedback: str = ""  # the student feedback paragraph the AI wrote
    loose: tuple = ()  # (platform problem id, student, assignment): a looser way to recognise the same submission
    decision_reason: str = ""  # why the AI gave its Accept / Re-Submit


def results_from_saved(saved: dict) -> dict[str, Result]:
    """Turn saved evaluations (from the database or old JSON files) into the figures the comparison needs."""
    out: dict[str, Result] = {}
    for key, s in saved.items():
        d, r = s.data, s.data["result"]
        sk = d.get("submission_key", {})
        out[key] = Result(
            key=key, assignment=s.assignment, ratings={c["id"]: c["rating"] for c in r["criteria"]},
            decision=r.get("decision"), seconds=float(d["usage"]["seconds"]),
            input_tokens=int(d["usage"]["input_tokens"]), output_tokens=int(d["usage"]["output_tokens"]),
            feedback=r.get("student_feedback", ""),
            loose=(sk.get("ps_id"), sk.get("student_id"), sk.get("submission_no")),
            decision_reason=r.get("decision_reason") or "",
        )
    return out


def load_results(cache_dir: Path, model: str, prompt_version: str) -> dict[str, Result]:
    """Same, from the old JSON files."""
    from tf_eval.outputs.saved_results import load_saved

    return results_from_saved(load_saved(cache_dir, model, prompt_version))


@dataclass
class RatingPair:
    assignment: int
    question: str  # "q1"
    mentor: str
    ai: str

    @property
    def diff(self) -> int:
        return SCORE[self.ai] - SCORE[self.mentor]


@dataclass
class ModelComparison:
    model: str
    pairs: list[RatingPair] = field(default_factory=list)
    decisions: list[tuple[int, str, str]] = field(default_factory=list)  # (assignment, mentor, ai)
    rows_compared: int = 0
    rows_without_result: int = 0
    rows_by_assignment: Counter = field(default_factory=Counter)


def align_keys(manual: list[ManualRow], results: dict[str, Result]) -> int:
    """A manual row whose exact submission key has no result (for example because a problem name was corrected in the input
    after the manual file was made) is matched on platform problem id + student + assignment, but only when exactly one
    result fits. The row's key is then replaced and the row says so. Returns how many rows were aligned."""
    loose: dict[tuple, list[str]] = {}
    for key, r in results.items():
        loose.setdefault(r.loose, []).append(key)
    aligned = 0
    for m in manual:
        if m.key in results:
            continue
        candidates = loose.get((m.ps_id, m.student_id, m.assignment), [])
        if len(candidates) == 1:
            m.issues.append(f"matched to the result by student, platform problem id and assignment: the problem name here is "
                            f"{m.ps_name!r} but the evaluated submission has a different name for it")
            m.key = candidates[0]
            aligned += 1
    return aligned


def compare_model(model: str, manual: list[ManualRow], results: dict[str, Result]) -> ModelComparison:
    cmp = ModelComparison(model)
    for m in manual:
        r = results.get(m.key)
        if r is None:
            cmp.rows_without_result += 1
            continue
        cmp.rows_compared += 1
        cmp.rows_by_assignment[m.assignment] += 1
        for q, mentor in m.ratings.items():
            if q in r.ratings:
                cmp.pairs.append(RatingPair(m.assignment or 0, q, mentor, r.ratings[q]))
        if m.decision and r.decision:
            cmp.decisions.append((m.assignment or 0, m.decision, r.decision))
    return cmp


@dataclass
class Rates:
    n: int
    exact: float
    within_one: float
    bias: float  # mean (AI minus mentor) in rating levels; positive = AI more generous


def rates(pairs: list[RatingPair]) -> Rates | None:
    if not pairs:
        return None
    n = len(pairs)
    return Rates(n, sum(p.diff == 0 for p in pairs) / n, sum(abs(p.diff) <= 1 for p in pairs) / n,
                 sum(p.diff for p in pairs) / n)


def weighted_kappa(pairs: list[RatingPair]) -> float | None:
    """Quadratic-weighted Cohen's kappa: 1 = perfect, 0 = no better than chance. None if undefined."""
    k = len(RATINGS)
    if not pairs:
        return None
    obs = [[0] * k for _ in range(k)]
    for p in pairs:
        obs[SCORE[p.mentor]][SCORE[p.ai]] += 1
    n = len(pairs)
    row = [sum(r) for r in obs]
    col = [sum(obs[i][j] for i in range(k)) for j in range(k)]
    num = sum(((i - j) ** 2) * obs[i][j] for i in range(k) for j in range(k))
    den = sum(((i - j) ** 2) * row[i] * col[j] / n for i in range(k) for j in range(k))
    return None if den == 0 else 1 - num / den


def by_question(pairs: list[RatingPair]) -> dict[tuple[int, str], Rates]:
    groups: dict[tuple[int, str], list[RatingPair]] = defaultdict(list)
    for p in pairs:
        groups[(p.assignment, p.question)].append(p)
    return {k: rates(v) for k, v in sorted(groups.items())}


def by_assignment(pairs: list[RatingPair]) -> dict[int, Rates]:
    groups: dict[int, list[RatingPair]] = defaultdict(list)
    for p in pairs:
        groups[p.assignment].append(p)
    return {k: rates(v) for k, v in sorted(groups.items())}


def decision_table(decisions: list[tuple[int, str, str]]) -> dict:
    """Mentor-versus-AI counts and the rates a mentor cares about."""
    c = Counter((m, a) for _, m, a in decisions)
    n = len(decisions)
    tp = c[(RESUBMIT, RESUBMIT)]
    fn = c[(RESUBMIT, ACCEPT)]  # mentor said resubmit, AI accepted
    fp = c[(ACCEPT, RESUBMIT)]  # mentor accepted, AI said resubmit
    return {
        "n": n, "counts": c, "accuracy": (c[(ACCEPT, ACCEPT)] + tp) / n if n else None,
        "resubmit_caught": tp / (tp + fn) if tp + fn else None,  # of mentor Re-Submits, how many the AI also flagged
        "resubmit_precision": tp / (tp + fp) if tp + fp else None,  # of AI Re-Submits, how many the mentor agreed with
        "ai_accepted_a_mentor_resubmit": fn, "ai_resubmitted_a_mentor_accept": fp,
    }


def mix(labels: list[str]) -> dict[str, float]:
    c = Counter(labels)
    n = sum(c.values()) or 1
    return {r: c[r] / n for r in RATINGS}


def time_and_tokens(results: dict[str, Result]) -> dict:
    secs = [r.seconds for r in results.values()]
    return {
        "n": len(results), "seconds_total": sum(secs), "seconds_mean": statistics.mean(secs) if secs else 0.0,
        "seconds_median": statistics.median(secs) if secs else 0.0, "seconds_max": max(secs, default=0.0),
        "input_tokens": sum(r.input_tokens for r in results.values()),
        "output_tokens": sum(r.output_tokens for r in results.values()),
    }
