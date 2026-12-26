"""The workbook with the results: one sheet per assignment.

Default layout (project owner, 2026-12-23): the same eight identity columns on every sheet, then one column per rubric
question, then Overall Feedback and Accepted / Re-Submit. `prompt_doc_layouts()` still gives the longer layout from section 11
of the Master Instruction Prompt (config/layouts/platform.json).
Rules applied to both:
- one row per student, identity columns copied exactly from the submissions list, blank when missing;
- one official rating per question, "Accepted" or "Re-Submit" for the status, one feedback paragraph;
- a submission that could not be evaluated keeps its identity columns and leaves every evaluation column blank;
- no extra columns or sections. Evidence, reasons and checks go in the separate evaluation log.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from tf_eval.identity.assignments import assignment_number
from tf_eval.identity.submission_key import submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow
from tf_eval.knowledge.rubric import load_rubric
from tf_eval.outputs.saved_results import SavedResult
from tf_eval.settings import CONFIG_DIR

LAYOUT_FILE = CONFIG_DIR / "layouts" / "platform.json"
SOURCE_ALIASES = {"Submitted Link": C.SUBMITTED_LINK}
STATUS_LABEL = {"ACCEPT": "Accepted", "RESUBMIT": "Re-Submit"}


IDENTITY_COLUMNS = ("Student Name", "Student Unique id", "Cohort", "Problem Statement Name", "Problem Statement Id",
                    "Team Name", "Submission Name", "Submitted Link")


def simple_layouts(assignments: tuple[int, ...] = (1, 2, 3)) -> dict[int, list[dict]]:
    """Identity columns, one column per rubric question (named like the official sheet), feedback, decision."""
    out: dict[int, list[dict]] = {}
    for a in assignments:
        cols = [{"header": h, "kind": "source"} for h in IDENTITY_COLUMNS]
        cols += [{"header": f"{q.number}. {q.area}", "kind": "rating", "question": q.id} for q in load_rubric(a).questions]
        cols += [{"header": "Overall Feedback", "kind": "feedback"}, {"header": "Accepted / Re-Submit", "kind": "status"}]
        out[a] = cols
    return out


def prompt_doc_layouts(path: Path = LAYOUT_FILE) -> dict[int, list[dict]]:
    """The longer layout written in the Master Instruction Prompt, section 11."""
    return {int(k): v for k, v in json.loads(Path(path).read_text(encoding="utf-8")).items()}


load_layouts = prompt_doc_layouts  # older name


def write_platform_workbook(rows: list[SourceRow], saved: dict[str, SavedResult], out_path: str | Path,
                            layouts: dict[int, list[dict]] | None = None) -> tuple[Path, Counter]:
    layouts = layouts or simple_layouts()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    sheets = {a: wb.create_sheet(f"Assignment {a}") for a in sorted(layouts)}
    for a, ws in sheets.items():
        ws.append([c["header"] for c in layouts[a]])
        for cell in ws[1]:
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="12343B")
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[1].height = 75
        for i, col in enumerate(layouts[a], 1):
            ws.column_dimensions[get_column_letter(i)].width = {"source": 20, "rating": 16, "feedback": 70, "status": 14}[col["kind"]]
        ws.freeze_panes = "A2"

    counts: Counter = Counter()
    for r in rows:
        a = assignment_number(r.get(C.SUBMISSION_NAME))
        if a not in layouts:
            counts["no layout for this assignment"] += 1
            continue
        res = saved.get(submission_key(r).digest)
        ratings = res.ratings if res else {}
        out = []
        for col in layouts[a]:
            kind = col["kind"]
            if kind == "source":
                out.append(r.get(SOURCE_ALIASES.get(col["header"], col["header"])))
            elif kind == "rating":
                out.append(ratings.get(col["question"], ""))
            elif kind == "feedback":
                out.append(res.result["student_feedback"] if res else "")
            else:
                out.append(STATUS_LABEL.get(res.result.get("decision"), "") if res else "")
        sheets[a].append(out)
        counts["evaluated" if res else "left blank (no result)"] += 1
    for ws in sheets.values():
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    wb.properties.title = "Evaluation (platform format)"
    wb.save(out_path)
    return out_path, counts
