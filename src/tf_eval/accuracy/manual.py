"""Read the mentors' manual grades (one workbook per assignment, in the platform's sheet layout).

The files are typed by hand, so values vary ("very good", "veryg good", "Accpted", "Re-submit"). They are mapped to the
official labels here, and every value that needed a typo fix is reported, never silently changed.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

from tf_eval.identity.assignments import assignment_number
from tf_eval.identity.submission_key import SubmissionKey, student_part
from tf_eval.identity.team import normalize
from tf_eval.importing.excel_reader import _to_text
from tf_eval.knowledge.rubric import RATINGS, RubricNotSupplied, load_rubric

ACCEPT, RESUBMIT = "ACCEPT", "RESUBMIT"
_LOWER = {r.lower(): r for r in RATINGS}


def normalize_rating(value) -> tuple[str | None, bool]:
    """(official label or None, True when a typo had to be corrected). Capitalisation alone is not a typo."""
    text = re.sub(r"\s+", " ", str(value or "").strip()).lower()
    if not text:
        return None, False
    if text in _LOWER:
        return _LOWER[text], False
    close = difflib.get_close_matches(text, list(_LOWER), n=1, cutoff=0.75)
    return (_LOWER[close[0]], True) if close else (None, False)


def normalize_decision(value) -> str | None:
    text = re.sub(r"[^a-z]", "", str(value or "").lower())
    if text.startswith("acc"):  # accept, accepted, accpted
        return ACCEPT
    if text.startswith("re") and "sub" in text:  # resubmit, re-submit, re-submitted
        return RESUBMIT
    return None


@dataclass
class ManualRow:
    assignment: int | None
    key: str  # submission key digest, the same one the evaluator uses
    excel_row: int
    student_id: str
    student_name: str
    team: str
    ps_name: str
    cohort: str
    ratings: dict[str, str]  # "q1" -> official label
    decision: str | None
    source: str
    issues: list[str] = field(default_factory=list)
    submission_name: str = ""
    ps_id: str = ""  # the platform's problem id, normalised
    link: str = ""
    feedback: str = ""  # the mentor's written feedback


def _cell(row: tuple, header: dict[str, int], name: str) -> str:
    i = header.get(name)
    return _to_text(row[i])[0].strip() if i is not None and i < len(row) else ""


def load_manual(path: str | Path) -> list[ManualRow]:
    """Every sheet of the workbook (the grades may be one sheet per assignment, or one workbook per assignment)."""
    path = Path(path)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheets = [list(ws.iter_rows(values_only=True)) for ws in wb.worksheets]
    finally:
        wb.close()
    out: list[ManualRow] = []
    for rows in sheets:
        if rows and any(c not in (None, "") for c in rows[0]):
            out += _load_rows(path, rows)
    return out


def _load_rows(path: Path, rows: list[tuple]) -> list[ManualRow]:
    head = [str(c).strip() if c is not None else "" for c in rows[0]]
    idx = {h: i for i, h in enumerate(head) if h}
    # Rating columns are matched to the assignment's rubric questions by NAME, never by printed number or position: the
    # numbers can skip or differ, and a manual file may have a column the rubric no longer rates (or lack one it does).
    rating_headers = {i: h for i, h in enumerate(head) if re.match(r"^\d\.?\s", h) and "additional feedback" not in h.lower()}
    question_cache: dict[int, tuple[dict[int, str], list[str]]] = {}

    def question_columns(assignment: int | None) -> tuple[dict[int, str], list[str]]:
        """(column index -> question id, header names that are not a rubric question) for one assignment."""
        if assignment not in question_cache:
            try:
                areas = sorted(((q.area.strip().lower(), q.id) for q in load_rubric(assignment).questions), key=lambda x: -len(x[0]))
            except (RubricNotSupplied, TypeError):
                areas = []
            cols: dict[int, str] = {}
            unmatched: list[str] = []
            for i, h in rating_headers.items():
                text = re.sub(r"^\d\.?\s*", "", h).strip().lower()
                match = [qid for area, qid in areas if text.startswith(area)]
                if match:
                    cols[i] = match[0]
                else:
                    unmatched.append(h.splitlines()[0].strip())
            question_cache[assignment] = (cols, unmatched)
        return question_cache[assignment]

    status_col = next((i for i, h in enumerate(head) if h.lower().startswith("select status")), None)
    feedback_col = next((i for i, h in enumerate(head) if re.match(r"^\d\.\s*additional feedback", h.lower())), None)
    out: list[ManualRow] = []
    for n, raw in enumerate(rows[1:], start=2):
        if not any(c not in (None, "") for c in raw):
            continue
        sub_name = _cell(raw, idx, "Submission Name")
        key = SubmissionKey(
            normalize(_cell(raw, idx, "Team Name")), normalize(_cell(raw, idx, "Problem Statement Id")),
            normalize(_cell(raw, idx, "Problem Statement Name")), student_part(_cell(raw, idx, "Student Unique id"), _cell(raw, idx, "Student Name")),
            assignment_number(sub_name),
        )
        issues: list[str] = []
        ratings: dict[str, str] = {}
        columns, unmatched = question_columns(key.submission_no)
        if unmatched and not any(m.source == path.name and m.assignment == key.submission_no for m in out):
            issues.append("columns not in the rubric, so not compared: " + "; ".join(unmatched))  # said once per file
        for i, qid in sorted(columns.items()):
            label, typo = normalize_rating(raw[i] if i < len(raw) else None)
            if label is None:
                issues.append(f"{qid}: unreadable value {raw[i] if i < len(raw) else None!r}")
                continue
            if typo:
                issues.append(f"{qid}: {raw[i]!r} read as {label!r}")
            ratings[qid] = label
        decision = None
        if status_col is not None:
            decision = normalize_decision(raw[status_col])
            if decision is None:
                issues.append(f"status: unreadable value {raw[status_col]!r}")
            elif re.sub(r"[^a-z]", "", str(raw[status_col]).lower()) not in ("accepted", "resubmit"):
                issues.append(f"status: {raw[status_col]!r} read as {decision}")
        out.append(ManualRow(
            assignment=key.submission_no, key=key.digest, excel_row=n, student_id=key.student_id,
            student_name=_cell(raw, idx, "Student Name"), team=_cell(raw, idx, "Team Name"),
            ps_name=_cell(raw, idx, "Problem Statement Name"), cohort=_cell(raw, idx, "Cohort"),
            ratings=ratings, decision=decision, source=path.name, issues=issues,
            submission_name=sub_name, ps_id=key.ps_id, link=_cell(raw, idx, "Submitted Link"),
            feedback=_to_text(raw[feedback_col])[0].strip() if feedback_col is not None and feedback_col < len(raw) else "",
        ))
    return out
