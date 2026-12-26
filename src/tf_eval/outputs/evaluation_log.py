"""The evaluation log for mentors: everything that does not belong in the platform sheets.

Per submission: which model and prompt, the evidence and reason behind every rating, platform alignment, the quote check,
flags, decision reason, time, tokens and cost. Submissions with no result are listed with the reason and marked
for mentor review.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from tf_eval.accuracy.cost import Pricing
from tf_eval.evaluation.pipeline import RowOutcome, compute_flags
from tf_eval.evaluation.schema import EvaluationResult
from tf_eval.identity.assignments import assignment_number
from tf_eval.identity.submission_key import submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow
from tf_eval.knowledge.rubric import RubricNotSupplied, load_rubric
from tf_eval.access.links import extract_urls
from tf_eval.outputs.saved_results import SavedResult


def _sheet(ws, header, rows, widths):
    ws.append(header)
    for c in ws[1]:
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="12343B"), Alignment(wrap_text=True, vertical="center")
    for r in rows:
        ws.append(r)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"


def _no_result_reason(row: SourceRow) -> str:
    if not row.get(C.SUBMITTED_LINK).strip():
        return "No link in the submission"
    if not extract_urls(row.get(C.SUBMITTED_LINK)):
        return "The link cell has text but no web link"
    return "No result saved: the link is restricted or unreadable, or it was not evaluated"


def write_evaluation_log(rows: list[SourceRow], saved: dict[str, SavedResult], model: str, out_path: str | Path,
                         pricing: Pricing | None = None, attempts: dict[str, tuple[str, str]] | None = None) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Submissions"
    wd = wb.create_sheet("Rating evidence")
    srows, drows = [], []
    for r in rows:
        a = assignment_number(r.get(C.SUBMISSION_NAME))
        try:
            rubric = load_rubric(a) if a else None
        except RubricNotSupplied:
            rubric = None
        if rubric is None:
            continue
        key = submission_key(r).digest
        ident = [a, r.get(C.COHORT), r.get(C.STUDENT_NAME), r.get(C.STUDENT_ID), r.get(C.TEAM_NAME),
                 r.get(C.PS_NAME), r.get(C.SUBMISSION_NAME), r.get(C.SUBMITTED_LINK)]
        s = saved.get(key)
        if s is None:
            why = (attempts or {}).get(key)
            srows.append(ident + ["Needs mentor review", f"{why[0]}: {why[1]}" if why and why[1] else _no_result_reason(r)] + [""] * 15 + [key, r.row_number])
            continue
        d, res = s.data, EvaluationResult.model_validate(s.data["result"])
        outcome = RowOutcome(row_number=r.row_number, key=key, team=r.get(C.TEAM_NAME), ps_name=r.get(C.PS_NAME), assignment=a,
                             link="", status="evaluated", result=res, text_chars=d.get("text_chars", 0),
                             quotes_checked=d.get("quotes_checked", 0), quotes_found=d.get("quotes_found", 0))
        flags = compute_flags(outcome, rubric.has_status, rubric.accept_min_good_or_above)
        u = d["usage"]
        cost = ""
        if pricing is not None:
            try:
                cost = pricing.inr(pricing.usd(model, u["input_tokens"], u["output_tokens"]))
            except KeyError:
                pass
        quotes = (f"{d['quotes_found']}/{d['quotes_checked']} found" if d.get("text_chars", 0) >= 500
                  else "image-only PDF: could not be text-checked")
        srows.append(ident + [
            "Evaluated" + (" - check flags" if flags else ""), "",
            d["model"], d["prompt_version"], s.evaluated_at,
            res.decision or "", res.decision_reason or "", res.platform_alignment, res.alignment_note,
            "; ".join(res.evidence_limitations), quotes, "; ".join(d.get("missing_quotes", []))[:400], "; ".join(flags),
            "Not assessed: no earlier submissions were supplied in this run", u["seconds"],
            u["input_tokens"] + u["output_tokens"], cost, key, r.row_number,
        ])
        names = {q.id: f"{q.number}. {q.area}" for q in rubric.questions}
        for c in res.criteria:
            drows.append([a, r.get(C.STUDENT_NAME), r.get(C.TEAM_NAME), names.get(c.id, c.id), c.rating, c.evidence, c.reasoning, key])

    head = ["Assignment", "Cohort", "Student Name", "Student Unique id", "Team Name", "Problem Statement Name",
            "Submission Name", "Submitted Link", "Result", "If no result: why", "Model", "Prompt version", "Evaluated at",
            "AI decision", "Decision reason", "Platform alignment", "Alignment note", "Evidence limitations",
            "Quote check", "Quotes not found", "Flags for the mentor", "Similarity check",
            "Model seconds", "Tokens (in + out)", "Cost (₹)", "Submission key", "Excel row"]
    _sheet(ws, head, srows, [10, 9, 20, 11, 20, 24, 24, 28, 20, 36, 22, 20, 16, 11, 40, 16, 45, 40, 18, 40, 50, 30, 9, 11, 10, 18, 8])
    _sheet(wd, ["Assignment", "Student Name", "Team Name", "Question", "Rating", "Evidence from the submission", "Reason", "Submission key"],
           drows, [10, 20, 20, 34, 16, 70, 70, 18])
    for row in ws.iter_rows(min_row=2, min_col=25, max_col=25):
        for c in row:
            if isinstance(c.value, (int, float)):
                c.number_format = '"₹"#,##0.00'
    wb.properties.title = f"Evaluation log ({model})"
    wb.save(out_path)
    return out_path
