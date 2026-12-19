"""Write the evaluation results for a run as one Excel file a mentor can read.

Sheets: Summary (one row per submission), Per question (rating, evidence, reasoning, quote check),
Feedback (the student-facing paragraph and remark).
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from tf_eval.evaluation.pipeline import EVALUATED, RowOutcome
from tf_eval.knowledge.rubric import load_rubric

_FILL = {
    "Outstanding": "C6E7C6", "Very Good": "DDF0C8", "Good": "F4F0C0",
    "Needs Improvement": "F8D9B5", "Incomplete": "F2B8B0",
}
_WRAP = Alignment(wrap_text=True, vertical="top")


def _sheet(ws, header: list[str], rows: list[list], widths: list[int]) -> None:
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="12343B")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for r in rows:
        ws.append(r)
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = _WRAP
            fill = _FILL.get(str(c.value))
            if fill:
                c.fill = PatternFill("solid", fgColor=fill)
    ws.freeze_panes = "A2"


def write_evaluation_report(outcomes: list[RowOutcome], model: str, out_path: str | Path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    outcomes = sorted(outcomes, key=lambda o: (o.assignment or 0, o.row_number))
    wb = Workbook()

    # ---- Summary ----
    ws = wb.active
    ws.title = "Summary"
    qmax = max((len(o.result.criteria) for o in outcomes if o.result), default=5)
    header = ["Excel row", "Submission key", "Assignment", "Team", "Problem statement", "Status", "Q1", "Q2", "Q3", "Q4", "Q5"][: 6 + qmax]
    header += ["Decision", "Overall feedback", "Remark", "Alignment", "Quotes found", "Seconds", "Tokens in", "Tokens out", "Flags / notes", "Link"]
    rows = []
    for o in outcomes:
        r = o.result
        ratings = [c.rating for c in r.criteria] if r else []
        ratings += [""] * (qmax - len(ratings))
        quotes = f"{o.quotes_found}/{o.quotes_checked}" if r and o.text_chars >= 500 else ("image PDF" if r else "")
        flags = "; ".join(o.flags) if o.flags else (o.note if o.status != EVALUATED else "none")
        rows.append([
            o.row_number, o.key, o.assignment, o.team, o.ps_name,
            o.status + (" (cached)" if o.cached else ""), *ratings,
            (r.decision or "n/a") if r else "", r.student_feedback if r else "", r.remark if r else "",
            r.platform_alignment if r else "", quotes,
            o.usage["seconds"] if o.usage else "", o.usage["input_tokens"] if o.usage else "",
            o.usage["output_tokens"] if o.usage else "", flags, o.link,
        ])
    widths = [9, 18, 11, 22, 26, 16] + [15] * qmax + [11, 70, 30, 20, 12, 9, 10, 10, 60, 45]
    _sheet(ws, header, rows, widths)

    # ---- Per question ----
    wq = wb.create_sheet("Per question")
    qrows = []
    for o in outcomes:
        if not o.result:
            continue
        rubric = load_rubric(o.assignment)
        area = {q.id: f"{q.number} {q.area}" for q in rubric.questions}
        for c in o.result.criteria:
            qrows.append([o.row_number, o.assignment, o.team, area.get(c.id, c.id), c.rating, c.evidence, c.reasoning])
    _sheet(wq, ["Excel row", "Assignment", "Team", "Question", "Rating", "Evidence cited", "Reasoning"], qrows,
           [9, 11, 22, 30, 16, 70, 70])

    # ---- Feedback ----
    wf = wb.create_sheet("Feedback")
    frows = [[o.row_number, o.assignment, o.team, o.result.student_feedback, o.result.remark,
              o.result.decision or "n/a", o.result.decision_reason or "", o.result.alignment_note]
             for o in outcomes if o.result]
    _sheet(wf, ["Excel row", "Assignment", "Team", "Student feedback (copy-paste)", "Remark", "Decision",
                "Decision reason", "Alignment note"], frows, [9, 11, 22, 80, 30, 11, 45, 45])

    wb.properties.title = f"Evaluation run ({model})"
    wb.save(out_path)
    return out_path
