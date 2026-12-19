"""Write the import anomaly report as an Excel workbook (Summary + Findings)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from tf_eval.identity.assignments import assignment_number
from tf_eval.importing import columns as C
from tf_eval.importing.checks import Finding, summarize_links
from tf_eval.importing.excel_reader import SourceTable

_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def _write_table(ws, header: list[str], rows: list[list]) -> None:
    ws.append(header)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in rows:
        ws.append(r)
    for i, h in enumerate(header, start=1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:200]]) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(width, 90)
    ws.freeze_panes = "A2"


def write_anomaly_report(table: SourceTable, findings: list[Finding], out_path: str | Path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows = table.rows

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"

    by_code = Counter((f.severity, f.code) for f in findings)
    by_assignment = Counter(assignment_number(r.get(C.SUBMISSION_NAME)) for r in rows)
    by_cohort = Counter(r.get(C.COHORT) for r in rows)

    summary: list[list] = [
        ["Source file", table.path.name],
        ["Data rows", len(rows)],
        ["Unique students", len({r.get(C.STUDENT_ID) for r in rows})],
        ["Unique team names", len({r.get(C.TEAM_NAME) for r in rows})],
        [],
        ["Rows per assignment number", "Rows"],
        *[[f"Assignment {k}" if k else "Unrecognised", v] for k, v in sorted(by_assignment.items(), key=lambda x: (x[0] is None, x[0]))],
        [],
        ["Rows per cohort", "Rows"],
        *[[k, v] for k, v in sorted(by_cohort.items())],
        [],
        ["Rows per link type", "Rows"],
        *[[k, v] for k, v in sorted(summarize_links(rows).items())],
        [],
        ["Finding", "Count"],
        *[[f"[{sev}] {code}", n] for (sev, code), n in sorted(by_code.items(), key=lambda x: (_SEVERITY_ORDER[x[0][0]], x[0][1]))],
    ]
    for line in summary:
        ws.append(line)
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 40
    for cell in ws["A"]:
        if cell.value in ("Rows per assignment number", "Rows per cohort", "Rows per link type", "Finding"):
            cell.font = Font(bold=True)

    wf = wb.create_sheet("Findings")
    ordered = sorted(findings, key=lambda f: (_SEVERITY_ORDER[f.severity], f.code, f.rows[0] if f.rows else 0))
    _write_table(
        wf,
        ["Severity", "Code", "Message", "Excel rows"],
        [[f.severity, f.code, f.message, ", ".join(map(str, f.rows))] for f in ordered],
    )

    wb.save(out_path)
    return out_path
