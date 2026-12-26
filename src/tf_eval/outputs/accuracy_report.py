"""Excel report: AI results against the mentors' manual grades, with time and cost in rupees."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from tf_eval.accuracy.compare import (
    SCORE, ModelComparison, Result, by_assignment, by_question, decision_table, mix, rates, time_and_tokens,
    weighted_kappa,
)
from tf_eval.accuracy.cost import Pricing
from tf_eval.accuracy.manual import ACCEPT, RESUBMIT, ManualRow
from tf_eval.knowledge.rubric import RATINGS, RubricNotSupplied, load_rubric

_HEAD = PatternFill("solid", fgColor="12343B")
_GREEN, _AMBER, _RED = (PatternFill("solid", fgColor=c) for c in ("C6E5B8", "F7DFA5", "F2B8B0"))
_WRAP = Alignment(wrap_text=True, vertical="top")
PCT, RS, DEC1 = "0%", '"₹"#,##0.00', "0.00"


def _sheet(ws, header: list[str], rows: list[list], widths: list[int], formats: dict[int, str] | None = None) -> None:
    ws.append(header)
    for c in ws[1]:
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), _HEAD, Alignment(wrap_text=True, vertical="center")
    for r in rows:
        ws.append(r)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = _WRAP
            if formats and c.column in formats and isinstance(c.value, (int, float)):
                c.number_format = formats[c.column]
    ws.freeze_panes = "A2"


def _name(assignment: int, q: str) -> str:
    try:
        for x in load_rubric(assignment).questions:
            if x.id == q:
                return f"{x.number}. {x.area}"
    except RubricNotSupplied:
        pass
    return q


def write_accuracy_report(manual: list[ManualRow], runs: list[tuple[str, dict[str, Result], ModelComparison]],
                          pricing: Pricing, out_path: str | Path, project_n: int = 10_000,
                          worker_scenarios: tuple[int, ...] = (3, 10)) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    models = [m for m, _, _ in runs]

    # ---- Summary ----
    ws = wb.active
    ws.title = "Summary"
    rows = []
    for model, _, cmp in runs:
        d = decision_table(cmp.decisions)
        total = rates(cmp.pairs)
        rows.append([
            model, cmp.rows_compared, len(cmp.pairs), total.exact if total else None, total.within_one if total else None,
            weighted_kappa(cmp.pairs), total.bias if total else None, d["accuracy"], d["resubmit_caught"],
            d["resubmit_precision"],
        ])
    _sheet(ws, ["Model", "Submissions compared", "Ratings compared", "Exact same rating as mentor",
                "Within one level of mentor", "Agreement score (weighted kappa, 1 = perfect)",
                "Bias (levels; + = AI more generous)", "Same Accept / Re-Submit as mentor",
                "Mentor Re-Submits the AI also flagged", "AI Re-Submits the mentor agreed with"],
           rows, [28, 14, 12, 14, 14, 18, 16, 16, 18, 18], {4: PCT, 5: PCT, 6: DEC1, 7: DEC1, 8: PCT, 9: PCT, 10: PCT})
    ws.row_dimensions[1].height = 62
    r0 = len(rows) + 4
    ws.cell(r0 - 1, 1, "Rating mix (share of all ratings)").font = Font(bold=True)
    ws.cell(r0, 1, "Who")
    for j, lab in enumerate(RATINGS, 2):
        ws.cell(r0, j, lab)
    mentor_labels = [x for m in manual for x in m.ratings.values()]
    mix_rows = [("Mentors (all manual rows)", mix(mentor_labels))] + [(model, mix([p.ai for p in cmp.pairs])) for model, _, cmp in runs]
    for i, (who, mx) in enumerate(mix_rows, r0 + 1):
        ws.cell(i, 1, who)
        for j, lab in enumerate(RATINGS, 2):
            ws.cell(i, j, mx[lab]).number_format = PCT
    n0 = r0 + len(mix_rows) + 3
    notes = [
        "How to read this",
        "Exact same rating: the AI gave the same label as the mentor for that question.",
        "Within one level: the AI was the same or one step away (for example Very Good against Good).",
        "Bias: average gap in steps, AI minus mentor. Above zero means the AI rates higher than the mentors.",
        "Agreement score: 1 is perfect, 0 is no better than chance. It also punishes big misses more than near misses.",
        "Mentor Re-Submits the AI also flagged: of the submissions a mentor sent back, how many the AI sent back too.",
        "AI Re-Submits the mentor agreed with: of the submissions the AI sent back, how many a mentor also sent back.",
        "Only submissions that both a mentor and the AI evaluated are counted. Skipped submissions (unreadable link) are left out.",
        "Mentor grades were typed by hand; typos were mapped to the official labels (see the Data notes sheet).",
    ]
    for i, t in enumerate(notes, n0):
        ws.cell(i, 1, t).font = Font(bold=(i == n0))

    # ---- By question ----
    wq = wb.create_sheet("By question")
    qrows = []
    for model, _, cmp in runs:
        for (a, q), r in by_question(cmp.pairs).items():
            qrows.append([f"Assignment {a}", _name(a, q), model, r.n, r.exact, r.within_one, r.bias])
        for a, r in by_assignment(cmp.pairs).items():
            qrows.append([f"Assignment {a}", "ALL QUESTIONS", model, r.n, r.exact, r.within_one, r.bias])
    qrows.sort(key=lambda x: (x[0], x[1] == "ALL QUESTIONS", x[1], x[2]))
    _sheet(wq, ["Assignment", "Question", "Model", "Ratings compared", "Exact same", "Within one level", "Bias (+ = AI more generous)"],
           qrows, [14, 38, 26, 12, 12, 14, 16], {5: PCT, 6: PCT, 7: DEC1})

    # ---- Decisions ----
    wd = wb.create_sheet("Decisions")
    drows = []
    for model, _, cmp in runs:
        d = decision_table(cmp.decisions)
        c = d["counts"]
        drows += [
            [model, "Mentor Accepted, AI Accepted", c[(ACCEPT, ACCEPT)]],
            [model, "Mentor Accepted, AI Re-Submit", c[(ACCEPT, RESUBMIT)]],
            [model, "Mentor Re-Submit, AI Accepted", c[(RESUBMIT, ACCEPT)]],
            [model, "Mentor Re-Submit, AI Re-Submit", c[(RESUBMIT, RESUBMIT)]],
            [model, "Total compared", d["n"]],
        ]
    _sheet(wd, ["Model", "Case", "Submissions"], drows, [28, 36, 14])

    # ---- Time and cost ----
    wt = wb.create_sheet("Time & cost")
    trows, unpriced = [], []
    for model, results, _ in runs:
        t = time_and_tokens(results)
        try:
            usd = pricing.usd(model, t["input_tokens"], t["output_tokens"])
            inr = pricing.inr(usd)
            per = inr / t["n"] if t["n"] else 0.0
        except KeyError:  # a model with no price in config/pricing.json: leave the cost blank, never fail the report
            usd = inr = per = None
            unpriced.append(model)
        row = [model, t["n"], t["seconds_mean"], t["seconds_median"], t["seconds_max"], t["seconds_total"] / 60,
               t["input_tokens"], t["output_tokens"], usd, inr, per, per * project_n if per is not None else None]
        for w in worker_scenarios:
            row.append(t["seconds_mean"] * project_n / w / 3600)
        trows.append(row)
    head = ["Model", "Evaluations", "Seconds per evaluation (mean)", "Seconds (median)", "Seconds (slowest)",
            "Total model time (minutes)", "Input tokens", "Output tokens (incl. thinking)", "Cost (US$)", "Cost (₹)",
            "Cost per submission (₹)", f"Estimated cost for {project_n:,} submissions (₹)"]
    head += [f"Estimated hours for {project_n:,} at {w} in parallel" for w in worker_scenarios]
    fmts = {3: "0.0", 4: "0.0", 5: "0.0", 6: "0.0", 7: "#,##0", 8: "#,##0", 9: "0.00", 10: RS, 11: RS, 12: '"₹"#,##0'}
    fmts.update({13 + i: "0.0" for i in range(len(worker_scenarios))})
    _sheet(wt, head, trows, [26, 11, 14, 11, 11, 13, 13, 14, 10, 12, 14, 18] + [18] * len(worker_scenarios), fmts)
    wt.row_dimensions[1].height = 62
    base = len(trows) + 3
    notes = [
        "How these numbers were made",
        f"Prices: list price per million tokens, converted at ₹{pricing.usd_to_inr:g} per US$ ({pricing.note})",
        *[f"  {m}: ${p['input_per_million_usd']:g} input, ${p['output_per_million_usd']:g} output. {p['note']}" for m, p in pricing.models.items() if m in models],
        *([f"NO PRICE for {m} in config/pricing.json: its cost is left blank. Add its price there and run this report again." for m in unpriced]),
        "Time is the AI's own response time per submission. It does not include finding and downloading the PDF.",
        "Cost uses the real token counts the providers reported for every evaluation. It is not a bill: discounts and taxes are not included.",
        f"The {project_n:,}-submission figures simply scale today's average. Real runs also need retries and rate-limit waits, so treat them as a floor.",
    ]
    for i, t in enumerate(notes, base):
        wt.cell(i, 1, t).font = Font(bold=(i == base))

    # ---- Row comparison ----
    wr = wb.create_sheet("Row comparison")
    head = ["Assignment", "Team", "Student ID", "Cohort", "Problem statement"]
    for n in range(1, 6):
        head += [f"{n}. Mentor"] + [f"{n}. {m}" for m in models]
    head += ["Decision: Mentor"] + [f"Decision: {m}" for m in models]
    rrows = []
    for m in sorted(manual, key=lambda x: (x.assignment or 0, x.excel_row)):
        row = [m.assignment, m.team, m.student_id, m.cohort, m.ps_name]
        for n in range(1, 6):
            q = f"q{n}"
            row.append(m.ratings.get(q, ""))
            for _, results, _ in runs:
                r = results.get(m.key)
                row.append(r.ratings.get(q, "") if r else ("no result" if q in m.ratings else ""))
        row.append({ACCEPT: "Accepted", RESUBMIT: "Re-Submit"}.get(m.decision, ""))
        for _, results, _ in runs:
            r = results.get(m.key)
            row.append({ACCEPT: "Accepted", RESUBMIT: "Re-Submit"}.get(r.decision, "") if r else "no result")
        rrows.append(row)
    _sheet(wr, head, rrows, [11, 22, 11, 9, 26] + ([15] + [15] * len(models)) * 5 + [13] + [13] * len(models))
    step = 1 + len(models)
    for row in wr.iter_rows(min_row=2):
        for n in range(5):
            mentor = row[5 + n * step].value
            for j in range(len(models)):
                c = row[6 + n * step + j]
                if mentor and c.value in SCORE and mentor in SCORE:
                    d = abs(SCORE[c.value] - SCORE[mentor])
                    c.fill = _GREEN if d == 0 else (_AMBER if d == 1 else _RED)
        dec = row[5 + 5 * step].value
        for j in range(len(models)):
            c = row[6 + 5 * step + j]
            if dec and c.value in ("Accepted", "Re-Submit"):
                c.fill = _GREEN if c.value == dec else _RED

    # ---- Consolidated: assignment details, mentor feedback, each model's feedback ----
    wc = wb.create_sheet("Consolidated", 1)
    label = {ACCEPT: "Accepted", RESUBMIT: "Re-Submit"}
    head = ["Assignment", "Cohort", "Student Name", "Student ID", "Team", "Problem statement", "Submission", "Submitted link",
            "Mentor decision", "Mentor feedback"]
    for model in models:
        head += [f"{model} decision", f"{model} feedback"]
    crows = []
    for m in sorted(manual, key=lambda x: (x.assignment or 0, x.excel_row)):
        row = [m.assignment, m.cohort, m.student_name, m.student_id, m.team, m.ps_name, m.submission_name, m.link,
               label.get(m.decision, ""), m.feedback]
        for _, results, _ in runs:
            r = results.get(m.key)
            row += [label.get(r.decision, "") if r else "no result", r.feedback if r else ""]
        crows.append(row)
    _sheet(wc, head, crows, [11, 9, 20, 11, 20, 24, 24, 30, 12, 70] + [13, 70] * len(models))
    for row in wc.iter_rows(min_row=2):  # mark where a model's decision differs from the mentor's
        mentor = row[8].value
        for j in range(len(models)):
            c = row[10 + 2 * j]
            if mentor and c.value in ("Accepted", "Re-Submit"):
                c.fill = _GREEN if c.value == mentor else _RED

    # ---- Data notes ----
    wn = wb.create_sheet("Data notes")
    nrows = [[m.source, m.excel_row, m.team, issue] for m in manual for issue in m.issues]
    for model, _, cmp in runs:
        nrows.append(["(run)", "", model, f"{cmp.rows_without_result} manual rows had no result from this model and are left out"])
    manual_keys = {m.key for m in manual}
    for model, results, _ in runs:
        extra = sum(1 for k in results if k not in manual_keys)
        if extra:
            nrows.append(["(run)", "", model, f"{extra} evaluated submissions are not in the manual files"])
    _sheet(wn, ["Manual file", "Excel row", "Team / model", "Note"], nrows or [["", "", "", "no issues"]], [34, 10, 28, 90])

    wb.properties.title = "AI against manual grades"
    wb.save(out_path)
    return out_path
