"""Evaluate one submission row end to end: fetch the PDF, call the model, verify, cache.

Fetcher and evaluator are injectable so the flow can be tested without network or AI calls.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from tf_eval.access.drive import OK, FetchResult, fetch_public, sniff_kind
from tf_eval.access.links import extract_urls
from tf_eval.evaluation.decision import ACCEPT, REVIEW, suggest_decision
from tf_eval.evaluation.gemini import EvaluationFailed, Usage, evaluate_pdf
from tf_eval.evaluation.prompt_builder import PROMPT_VERSION, ProblemContext, build_task
from tf_eval.evaluation.schema import EvaluationResult, check_against_rubric
from tf_eval.identity.assignments import assignment_number
from tf_eval.identity.submission_key import submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow
from tf_eval.knowledge.rubric import GOOD_OR_ABOVE, RubricNotSupplied, load_rubric
from tf_eval.qc.evidence_check import check_quotes, pdf_text

EVALUATED, SKIPPED, FAILED = "evaluated", "skipped", "failed"
MIN_TEXT_FOR_CHECK = 500  # below this the PDF is mostly pictures; quotes cannot be text-verified


@dataclass
class RowOutcome:
    row_number: int  # provenance only: where the submission sits in this export
    key: str  # stable submission key digest
    team: str
    ps_name: str
    assignment: int | None
    link: str
    status: str
    note: str = ""
    result: EvaluationResult | None = None
    usage: dict | None = None
    text_chars: int = 0
    quotes_checked: int = 0
    quotes_found: int = 0
    missing_quotes: list[str] = field(default_factory=list)
    cached: bool = False
    flags: list[str] = field(default_factory=list)


def compute_flags(outcome: RowOutcome, has_status: bool, threshold: int | None) -> list[str]:
    """Things a mentor should look at. Empty list means nothing stood out."""
    r = outcome.result
    if r is None:
        return []
    flags: list[str] = []
    if has_status and threshold is not None:
        good = sum(1 for c in r.criteria if c.rating in GOOD_OR_ABOVE)
        if r.decision == "RESUBMIT" and good >= threshold:
            flags.append(f"DECISION_CONFLICT: model says RESUBMIT but {good} criteria are Good or above")
        if r.decision == "ACCEPT" and good < threshold:
            flags.append(f"DECISION_CONFLICT: model says ACCEPT but only {good} criteria are Good or above")
    if all(c.rating == "Outstanding" for c in r.criteria):
        flags.append("ALL_OUTSTANDING: every criterion is Outstanding; worth a human check for leniency")
    if outcome.text_chars < MIN_TEXT_FOR_CHECK:
        flags.append("UNVERIFIED: PDF is mostly images, quotes could not be text-checked")
    elif outcome.quotes_found < outcome.quotes_checked:
        flags.append(f"QUOTE_NOT_FOUND: {outcome.quotes_checked - outcome.quotes_found} cited quote(s) not found in the PDF")
    if r.platform_alignment in ("Weak alignment", "Unable to determine"):
        flags.append(f"ALIGNMENT: {r.platform_alignment}")
    if r.evidence_limitations:
        flags.append("LIMITATIONS: " + "; ".join(r.evidence_limitations)[:200])
    return flags


def _cache_path(cache_dir: Path, assignment: int, key: str, model: str) -> Path:
    return cache_dir / f"a{assignment}_{key}_{model}_{PROMPT_VERSION}.json"


def evaluate_row(
    row: SourceRow,
    *,
    model: str,
    system_prompt: str,
    cache_dir: Path,
    force: bool = False,
    fetcher: Callable[[str], FetchResult] = fetch_public,
    evaluator: Callable[..., tuple[EvaluationResult, Usage]] = evaluate_pdf,
) -> RowOutcome:
    num = assignment_number(row.get(C.SUBMISSION_NAME))
    urls = extract_urls(row.get(C.SUBMITTED_LINK))
    out = RowOutcome(
        row_number=row.row_number, key=submission_key(row).digest, team=row.get(C.TEAM_NAME), ps_name=row.get(C.PS_NAME),
        assignment=num, link=urls[0] if urls else "", status=SKIPPED,
    )
    try:
        rubric = load_rubric(num) if num else None
    except RubricNotSupplied:
        rubric = None
    if rubric is None:
        out.note = f"no official rubric for assignment {num}"
        return out
    if not urls:
        out.note = "no link in the submission"
        return out

    cache = _cache_path(cache_dir, num, out.key, model)
    if cache.exists() and not force:
        data = json.loads(cache.read_text(encoding="utf-8"))
        out.result = EvaluationResult.model_validate(data["result"])
        out.usage, out.text_chars = data["usage"], data["text_chars"]
        out.quotes_checked, out.quotes_found = data["quotes_checked"], data["quotes_found"]
        out.missing_quotes, out.cached, out.status = data["missing_quotes"], True, EVALUATED
        out.flags = compute_flags(out, rubric.has_status, rubric.accept_min_good_or_above)
        return out

    fetched = fetcher(urls[0])
    if fetched.status != OK:
        out.note = f"link not readable: {fetched.status} ({fetched.detail})"
        return out
    kind = sniff_kind(fetched.data)
    if kind != "pdf":
        out.note = f"file is {kind}, not a PDF (only PDFs are supported so far)"
        return out

    try:
        text = pdf_text(fetched.data)
    except Exception as e:  # corrupt PDF etc.
        out.status, out.note = FAILED, f"could not read PDF text: {type(e).__name__}"
        return out

    task = build_task(rubric, ProblemContext(row.get(C.PS_ID), row.get(C.PS_NAME)), row.get(C.TEAM_NAME),
                      style_seed=out.key)
    try:
        result, usage = evaluator(fetched.data, system_prompt, task, model)
        check_against_rubric(result, rubric)
        if rubric.has_status:
            suggest_decision({c.id: c.rating for c in result.criteria}, rubric)  # validates labels too
    except (EvaluationFailed, ValueError) as e:
        out.status, out.note = FAILED, str(e)[:300]
        return out

    checked = missing = 0
    found_all: list[str] = []
    for c in result.criteria:
        for q in check_quotes(c.evidence, text):
            checked += 1
            if q.found:
                continue
            missing += 1
            found_all.append(q.quote[:120])
    out.result, out.usage, out.status = result, usage.__dict__, EVALUATED
    out.text_chars, out.quotes_checked, out.quotes_found = len(text), checked, checked - missing
    out.missing_quotes = found_all
    out.flags = compute_flags(out, rubric.has_status, rubric.accept_min_good_or_above)

    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({
        "submission_key": {**submission_key(row)._asdict(), "digest": out.key},
        "row": row.row_number, "model": model, "prompt_version": PROMPT_VERSION,
        "usage": out.usage, "text_chars": out.text_chars,
        "quotes_checked": out.quotes_checked, "quotes_found": out.quotes_found,
        "missing_quotes": out.missing_quotes, "result": result.model_dump(),
    }, indent=2), encoding="utf-8")
    return out
