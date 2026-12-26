"""One workbook that lays the mentors' grades next to each model's, in the layout of the team's example file.

Sheets: Summary (decisions, time, cost, who is closest) | Assignment 1, 2, 3 (Manual | Gemini | Luna side by side for every
question, the feedback and the Accept / Re-Submit status) | Analysis | Deviations | Time & Cost | Score Data | Decision Data.
Every number is computed from the saved results and the manual grades; nothing is typed in by hand.
"""

from __future__ import annotations

import statistics
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from tf_eval.accuracy.compare import RatingPair, Result, time_and_tokens, weighted_kappa
from tf_eval.accuracy.cost import Pricing
from tf_eval.accuracy.manual import ACCEPT, RESUBMIT, ManualRow
from tf_eval.identity.assignments import assignment_number
from tf_eval.identity.submission_key import submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow
from tf_eval.knowledge.rubric import RubricNotSupplied, load_rubric

NAVY, WHITE = "1F3349", "FFFFFF"
MANUAL_FILL = "DDE3EA"
MODEL_FILLS = ["D6E6F7", "E7DDF3", "DDEFD9", "FBE5D6"]
RATING_FILL = {"Outstanding": "A9D8B0", "Very Good": "D5EDD3", "Good": "FFF2C2", "Needs Improvement": "FAD7B5", "Incomplete": "F4B8B3"}
SCORE5 = {"Outstanding": 5, "Very Good": 4, "Good": 3, "Needs Improvement": 2, "Incomplete": 1}
LABEL5 = {v: k for k, v in SCORE5.items()}
STATUS = {ACCEPT: "Accepted", RESUBMIT: "Re-Submit"}
IDENTITY = ("Student Name", "Student Unique id", "Cohort", "Problem Statement Name", "Problem Statement Id", "Team Name",
            "Submission Name", "Submitted Link")
IDENTITY_WIDTHS = [21, 11, 9, 22, 11, 19, 24, 26]
_LINK_ALIAS = {"Submitted Link": C.SUBMITTED_LINK}
_WRAP = Alignment(wrap_text=True, vertical="top")
_CENTER = Alignment(wrap_text=True, vertical="center", horizontal="center")


def short_name(model: str) -> str:
    low = model.lower()
    return "Gemini" if "gemini" in low else ("Luna" if "luna" in low else model)


@dataclass
class Case:
    assignment: int
    row: SourceRow
    key: str
    manual: ManualRow | None
    results: dict[str, Result | None]
    pairs: dict[str, list[RatingPair]] = field(default_factory=dict)


def _fill(hex_color: str) -> PatternFill:
    return PatternFill("solid", fgColor=hex_color)


def _head(cell, fill: str = NAVY, color: str = WHITE) -> None:
    cell.fill, cell.font, cell.alignment = _fill(fill), Font(bold=True, color=color), _CENTER


def _table(ws, top: int, headers: list[str], rows: list[list], first_col_width: int | None = None, left: int = 1) -> int:
    """A navy-headed table; returns the row after the last one."""
    for j, h in enumerate(headers):
        _head(ws.cell(top, left + j, h))
    for i, row in enumerate(rows, top + 1):
        percent = any(k in str(row[0]).lower() for k in ("same rating", "same or one", "same accept", "(share)"))
        for j, v in enumerate(row):
            c = ws.cell(i, left + j, v)
            c.alignment = Alignment(wrap_text=True, vertical="top", horizontal="left" if j == 0 else "center")
            if isinstance(v, float):
                c.number_format = "0%" if percent else "0.00"
    return top + len(rows) + 2


def _title(ws, row: int, text: str, size: int = 13) -> None:
    c = ws.cell(row, 1, text)
    c.font, c.alignment = Font(bold=True, size=size, color=NAVY), Alignment(wrap_text=False, vertical="center")


def _line(ws, row: int, text: str, width_cols: int = 9, height: int | None = None, bold: bool = False) -> None:
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=width_cols)
    c = ws.cell(row, 1, text)
    c.alignment, c.font = Alignment(wrap_text=True, vertical="top"), Font(bold=bold)
    ws.row_dimensions[row].height = height or max(18, 16 * (len(text) // 120 + 1))


# --------------------------------------------------------------------------------------------- cases and statistics
def build_cases(rows: list[SourceRow], manual: list[ManualRow], results: dict[str, dict[str, Result]]) -> list[Case]:
    by_key = {m.key: m for m in manual}
    cases = []
    for r in rows:
        a = assignment_number(r.get(C.SUBMISSION_NAME))
        try:
            load_rubric(a)
        except (RubricNotSupplied, TypeError):
            continue
        key = submission_key(r).digest
        case = Case(a, r, key, by_key.get(key), {m: res.get(key) for m, res in results.items()})
        for model, res in case.results.items():
            if case.manual and res:
                case.pairs[model] = [RatingPair(a, q, case.manual.ratings[q], res.ratings[q])
                                     for q in case.manual.ratings if q in res.ratings]
        cases.append(case)
    return cases


def _scores(pairs: list[RatingPair]) -> tuple[list[int], list[int]]:
    return [SCORE5[p.mentor] for p in pairs], [SCORE5[p.ai] for p in pairs]


def _pearson(a: list[int], b: list[int]) -> float | None:
    if len(a) < 2 or len(set(a)) < 2 or len(set(b)) < 2:
        return None
    ma, mb = statistics.mean(a), statistics.mean(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = (sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) ** 0.5
    return num / den if den else None


def model_stats(cases: list[Case], model: str) -> dict:
    pairs = [p for c in cases for p in c.pairs.get(model, [])]
    m, a = _scores(pairs)
    n = len(pairs)
    d = [y - x for x, y in zip(m, a)]
    return {
        "n": n, "same": sum(x == 0 for x in d) / n if n else 0.0, "within1": sum(abs(x) <= 1 for x in d) / n if n else 0.0,
        "avg_gap": statistics.mean(abs(x) for x in d) if d else 0.0, "lean": statistics.mean(d) if d else 0.0,
        "kappa": weighted_kappa(pairs), "corr": _pearson(m, a), "gaps": Counter(max(-3, min(3, x)) for x in d), "pairs": pairs,
    }


def decision_stats(cases: list[Case], model: str) -> dict:
    rows = [(c.manual.decision, c.results[model].decision) for c in cases
            if c.manual and c.manual.decision and c.results.get(model) and c.results[model].decision]
    cnt = Counter(rows)
    return {"n": len(rows), "same": cnt[(ACCEPT, ACCEPT)] + cnt[(RESUBMIT, RESUBMIT)], "aa": cnt[(ACCEPT, ACCEPT)],
            "ar": cnt[(ACCEPT, RESUBMIT)], "ra": cnt[(RESUBMIT, ACCEPT)], "rr": cnt[(RESUBMIT, RESUBMIT)],
            "manual_accepts": sum(1 for m, _ in rows if m == ACCEPT), "manual_resubmits": sum(1 for m, _ in rows if m == RESUBMIT)}


def _cost(pricing: Pricing, model: str, results: dict[str, Result]) -> tuple[float | None, dict]:
    t = time_and_tokens(results)
    try:
        usd = pricing.usd(model, t["input_tokens"], t["output_tokens"])
    except KeyError:
        usd = None
    return usd, t


# --------------------------------------------------------------------------------------------------- the sheets
def _assignment_sheet(wb, a: int, cases: list[Case], models: list[str]) -> None:
    rub = load_rubric(a)
    g = 1 + len(models)
    ws = wb.create_sheet(f"Assignment {a}")
    groups = [(f"{q.number}. {q.area}\n({q.question})", "rating", q.id) for q in rub.questions]
    groups += [("Overall Feedback", "feedback", None), ("Accepted / Re-Submit", "status", None)]
    for j, name in enumerate(IDENTITY, 1):
        ws.merge_cells(start_row=1, start_column=j, end_row=2, end_column=j)
        _head(ws.cell(1, j, name))
        ws.cell(2, j).fill = _fill(NAVY)
        ws.column_dimensions[get_column_letter(j)].width = IDENTITY_WIDTHS[j - 1]
    col = len(IDENTITY) + 1
    for title, kind, _ in groups:
        ws.merge_cells(start_row=1, start_column=col, end_row=1, end_column=col + g - 1)
        _head(ws.cell(1, col, title))
        for k in range(1, g):
            ws.cell(1, col + k).fill = _fill(NAVY)
        sub = ["Manual"] + [short_name(m) for m in models]
        for k, label in enumerate(sub):
            c = ws.cell(2, col + k, label)
            _head(c, MANUAL_FILL if k == 0 else MODEL_FILLS[(k - 1) % len(MODEL_FILLS)], "000000")
            ws.column_dimensions[get_column_letter(col + k)].width = {"rating": 15, "feedback": 46, "status": 13}[kind]
        col += g
    ws.row_dimensions[1].height, ws.row_dimensions[2].height = 64, 20
    ws.freeze_panes = "B3"
    for i, c in enumerate([x for x in cases if x.assignment == a], 3):
        for j, name in enumerate(IDENTITY, 1):
            ws.cell(i, j, c.row.get(_LINK_ALIAS.get(name, name))).alignment = _WRAP
        col, tallest = len(IDENTITY) + 1, 1
        for _, kind, qid in groups:
            values = []
            m = c.manual
            if kind == "rating":
                values.append(m.ratings.get(qid, "") if m else "not in manual sheet")
                values += [(c.results[x].ratings.get(qid, "") if c.results.get(x) else "no result") for x in models]
            elif kind == "feedback":
                values.append(m.feedback if m else "")
                values += [(c.results[x].feedback if c.results.get(x) else "") for x in models]
            else:
                values.append(STATUS.get(m.decision, "") if m else "")
                values += [(STATUS.get(c.results[x].decision, "") if c.results.get(x) else "") for x in models]
            for k, v in enumerate(values):
                cell = ws.cell(i, col + k, v)
                cell.alignment = _CENTER if kind != "feedback" else _WRAP
                if v in RATING_FILL:
                    cell.fill = _fill(RATING_FILL[v])
                elif v == "Re-Submit":
                    cell.fill = _fill(RATING_FILL["Incomplete"])
                if kind == "feedback":
                    tallest = max(tallest, len(str(v)) // 42 + 1)
            col += g
        ws.row_dimensions[i].height = min(400, max(60, tallest * 15))


def _decision_rows(cases: list[Case], models: list[str]) -> list[list]:
    out = []
    for label, sel in [(f"Assignment {a}", [c for c in cases if c.assignment == a]) for a in (1, 2, 3)] + [("All assignments", cases)]:
        manual = [c for c in sel if c.manual and c.manual.decision]
        row = [label, len(manual), sum(1 for c in manual if c.manual.decision == ACCEPT), sum(1 for c in manual if c.manual.decision == RESUBMIT)]
        for m in models:
            ds = decision_stats(sel, m)
            res = [c.results[m] for c in sel if c.results.get(m) and c.results[m].decision]
            row += [sum(1 for r in res if r.decision == ACCEPT), sum(1 for r in res if r.decision == RESUBMIT), ds["same"]]
        out.append(row)
    return out


def _summary(wb, cases, models, results, pricing, project_n, workers) -> None:
    ws = wb.create_sheet("Summary", 0)
    ws.sheet_view.showGridLines = False
    for col, w in zip("ABCDEFGHIJKLMN", [30] + [13] * 13):
        ws.column_dimensions[col].width = w
    names = [short_name(m) for m in models]
    stats = {m: model_stats(cases, m) for m in models}
    dstats = {m: decision_stats(cases, m) for m in models}
    best = max(models, key=lambda m: stats[m]["same"])
    n_sub = sum(1 for c in cases if c.manual)
    _title(ws, 1, "Manual vs " + " vs ".join(names) + ": summary", 16)
    _line(ws, 2, f"{n_sub} submissions ({', '.join(f'Assignment {a}: ' + str(sum(1 for c in cases if c.assignment == a and c.manual)) for a in (1, 2, 3))}), "
                 f"{stats[models[0]]['n']} ratings compared per model. Every figure below is worked out from the saved results and the manual grades.", 14)

    # ---- what the numbers say
    r = 4
    _title(ws, r, "What the numbers say")
    lines = []
    lines.append(f"{short_name(best)} is the closest to the manual grades: same rating " + ", ".join(
        f"{short_name(m)} {stats[m]['same']:.0%}" for m in models) + "; within one grade " + ", ".join(
        f"{short_name(m)} {stats[m]['within1']:.0%}" for m in models) + ".")
    for m in models:
        lean = stats[m]["lean"]
        lines.append(f"{short_name(m)} marks {abs(lean):.2f} of a grade {'higher' if lean > 0 else 'lower'} than the manual grades on average.")
    for m in models:
        d = dstats[m]
        lines.append(f"{short_name(m)} agrees with the manual Accept / Re-Submit on {d['same']} of {d['n']} submissions. It sent back {d['ar']} of the "
                     f"{d['manual_accepts']} the mentors accepted, and it caught {d['rr']} of the {d['manual_resubmits']} the mentors sent back.")
    always = max(dstats[models[0]]["manual_accepts"], dstats[models[0]]["manual_resubmits"])
    lines.append(f"For reference, answering \"Accept\" for everyone would match the mentors on {dstats[models[0]]['manual_accepts']} of {dstats[models[0]]['n']} submissions.")
    usd_cost = {}
    for m in models:
        usd, t = _cost(pricing, m, results[m])
        usd_cost[m] = (usd, t)
    lines.append("Time and cost: " + "; ".join(
        f"{short_name(m)} takes {usd_cost[m][1]['seconds_mean']:.1f} s per submission and costs "
        + (f"₹{pricing.inr(usd_cost[m][0]) / usd_cost[m][1]['n']:.2f}" if usd_cost[m][0] is not None else "an unknown amount") for m in models) + ".")
    if all(stats[m]["same"] < 0.5 for m in models):
        lines.append("Neither model gives the mentors' exact rating more than half the time, so a person should check what they flag.")
    for text in lines:
        r += 1
        _line(ws, r, "•  " + text, 14)

    # ---- decisions
    r += 2
    _title(ws, r, "Decisions: how many were accepted and sent back")
    r += 1
    heads = ["Assignment", "Submissions", "Manual: Accepted", "Manual: Re-Submit"]
    for m in names:
        heads += [f"{m}: Accepted", f"{m}: Re-Submit", f"{m}: same as manual"]
    r = _table(ws, r, heads, _decision_rows(cases, models))
    ws.row_dimensions[r - 2 - len(_decision_rows(cases, models))].height = 48

    # ---- time and cost
    _title(ws, r, "Time and cost")
    r += 1
    heads = ["Measure"] + names
    rows = []
    for label, fn in [
        ("Submissions evaluated", lambda m: usd_cost[m][1]["n"]),
        ("Seconds per submission (average)", lambda m: round(usd_cost[m][1]["seconds_mean"], 1)),
        ("Seconds per submission (middle)", lambda m: round(usd_cost[m][1]["seconds_median"], 1)),
        ("Slowest submission (seconds)", lambda m: round(usd_cost[m][1]["seconds_max"], 1)),
        ("Total AI time (minutes)", lambda m: round(usd_cost[m][1]["seconds_total"] / 60, 1)),
        ("Input tokens (total)", lambda m: usd_cost[m][1]["input_tokens"]),
        ("Output tokens (total, including thinking)", lambda m: usd_cost[m][1]["output_tokens"]),
        ("Tokens per submission (average, input + output)", lambda m: round((usd_cost[m][1]["input_tokens"] + usd_cost[m][1]["output_tokens"]) / usd_cost[m][1]["n"])),
        ("Total cost (₹)", lambda m: round(pricing.inr(usd_cost[m][0]), 2) if usd_cost[m][0] is not None else "no price"),
        ("Cost per submission (₹)", lambda m: round(pricing.inr(usd_cost[m][0]) / usd_cost[m][1]["n"], 2) if usd_cost[m][0] is not None else "no price"),
        (f"Estimated cost for {project_n:,} submissions (₹)", lambda m: round(pricing.inr(usd_cost[m][0]) / usd_cost[m][1]["n"] * project_n) if usd_cost[m][0] is not None else "no price"),
    ] + [(f"Estimated hours for {project_n:,} at {w} in parallel", (lambda w: lambda m: round(usd_cost[m][1]["seconds_mean"] * project_n / w / 3600, 1))(w)) for w in workers]:
        rows.append([label] + [fn(m) for m in models])
    r = _table(ws, r, heads, rows)
    _line(ws, r - 1, f"Prices: list price per million tokens at ₹{pricing.usd_to_inr:g} per US$ ({pricing.note}) Time is the AI's own response time. "
                     f"The {project_n:,} figures scale today's average and ignore retries and waiting for rate limits.", 14)
    r += 1

    # ---- who is closer
    _title(ws, r, "Which one is closer to the manual grades")
    r += 1
    rows = []
    def pick(vals, higher=True):
        best_v = max(vals) if higher else min(vals)
        winners = [names[i] for i, v in enumerate(vals) if v == best_v]
        return winners[0] if len(winners) == 1 else "Tie"
    for label, key, higher in [("Same rating as manual", "same", True), ("Same or one grade away", "within1", True),
                               ("Average gap from manual (grades)", "avg_gap", False), ("Agreement score (weighted kappa)", "kappa", True)]:
        vals = [stats[m][key] or 0 for m in models]
        rows.append([label] + [round(v, 2) for v in vals] + [pick(vals, higher)])
    rows.append(["Lean: higher (+) or lower (−) than manual"] + [round(stats[m]["lean"], 2) for m in models] +
                [pick([-abs(stats[m]["lean"]) for m in models], True)])
    dvals = [dstats[m]["same"] / dstats[m]["n"] if dstats[m]["n"] else 0 for m in models]
    rows.append(["Same Accept / Re-Submit as manual"] + [round(v, 2) for v in dvals] + [pick(dvals, True)])
    r = _table(ws, r, ["Measure"] + names + ["Closer"], rows)
    _line(ws, r - 1, "Lean: the closer one is the one nearer to zero. Ratings are compared on a 5 to 1 scale: Outstanding 5, Very Good 4, Good 3, "
                     "Needs Improvement 2, Incomplete 1. No scores are given to students; this scale is only for comparing.", 14)


def _analysis(wb, cases, models) -> None:
    ws = wb.create_sheet("Analysis")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 44
    for col in "BCDEFGHIJKLM":
        ws.column_dimensions[col].width = 14
    names = [short_name(m) for m in models]
    stats = {m: model_stats(cases, m) for m in models}
    dstats = {m: decision_stats(cases, m) for m in models}
    r = 1
    _title(ws, r, "1. Overall similarity to the manual grades")
    rows = []
    for label, key in [("Same rating as manual (share)", "same"), ("Same or one grade away (share)", "within1"),
                       ("Average gap from manual (grades)", "avg_gap"), ("Lean: higher or lower than manual", "lean"),
                       ("Agreement score (weighted kappa)", "kappa"), ("Rank similarity (correlation)", "corr")]:
        rows.append([label] + [round(stats[m][key], 2) if stats[m][key] is not None else "n/a" for m in models])
    r = _table(ws, r + 1, ["Measure"] + names, rows)

    _title(ws, r, "2. By assignment and criterion")
    rows = []
    for a in (1, 2, 3):
        sel = [c for c in cases if c.assignment == a]
        row = [f"Assignment {a}: all criteria", sum(len(c.pairs.get(models[0], [])) for c in sel)]
        for m in models:
            ps = [p for c in sel for p in c.pairs.get(m, [])]
            mm, aa = _scores(ps)
            d = [y - x for x, y in zip(mm, aa)]
            row += [sum(x == 0 for x in d) / len(d) if d else 0, statistics.mean(abs(x) for x in d) if d else 0, statistics.mean(d) if d else 0]
        rows.append(row)
        for q in load_rubric(a).questions:
            row = ["     " + q.area, sum(1 for c in sel for p in c.pairs.get(models[0], []) if p.question == q.id)]
            for m in models:
                ps = [p for c in sel for p in c.pairs.get(m, []) if p.question == q.id]
                mm, aa = _scores(ps)
                d = [y - x for x, y in zip(mm, aa)]
                row += [sum(x == 0 for x in d) / len(d) if d else 0, statistics.mean(abs(x) for x in d) if d else 0, statistics.mean(d) if d else 0]
            rows.append(row)
    heads = ["", "Ratings"]
    for n_ in names:
        heads += [f"Same rating share: {n_}", f"Average gap: {n_}", f"Lean: {n_}"]
    start = r + 1
    r = _table(ws, r + 1, heads, rows)
    ws.row_dimensions[start].height = 48
    for i in range(start + 1, start + 1 + len(rows)):
        for j in range(3, 3 + 3 * len(models), 3):
            ws.cell(i, j).number_format = "0%"

    _title(ws, r, "3. How far each model is from the manual grades (number of ratings)")
    rows = []
    for gap, label in [(-3, "3 or more grades lower"), (-2, "2 grades lower"), (-1, "1 grade lower"), (0, "Same as manual"),
                       (1, "1 grade higher"), (2, "2 grades higher"), (3, "3 or more grades higher")]:
        rows.append([label] + [stats[m]["gaps"][gap] for m in models])
    r = _table(ws, r + 1, ["Gap from manual"] + names, rows)

    _title(ws, r, "4. Accept / Re-Submit against manual (number of submissions)")
    rows = [["Manual accepts, model accepts"] + [dstats[m]["aa"] for m in models],
            ["Manual accepts, model re-submits (model too strict)"] + [dstats[m]["ar"] for m in models],
            ["Manual re-submits, model accepts (weak work gets through)"] + [dstats[m]["ra"] for m in models],
            ["Manual re-submits, model re-submits"] + [dstats[m]["rr"] for m in models]]
    r = _table(ws, r + 1, ["Case"] + names, rows)

    _title(ws, r, "5. Reality checks (worked out on the same submissions, so they flatter the result)")
    manual_scores = [SCORE5[p.mentor] for p in stats[models[0]]["pairs"]]
    mode_score = Counter(manual_scores).most_common(1)[0][0]
    rows = []
    def line(label, preds):
        d = [p - x for x, p in zip(manual_scores, preds)]
        rows.append([label, round(sum(x == 0 for x in d) / len(d), 2), round(statistics.mean(abs(x) for x in d), 2)])
    for m in models:
        line(f"{short_name(m)} as it is", [SCORE5[p.ai] for p in stats[m]["pairs"]])
        shift = -round(stats[m]["lean"])
        if shift:
            line(f"{short_name(m)} with every rating {'raised' if shift > 0 else 'lowered'} {abs(shift)} grade{'s' if abs(shift) > 1 else ''}",
                 [max(1, min(5, SCORE5[p.ai] + shift)) for p in stats[m]["pairs"]])
    line(f'No model: "{LABEL5[mode_score]}" for everyone', [mode_score] * len(manual_scores))
    r = _table(ws, r + 1, ["", "Same rating share", "Average gap"], rows)
    for i in range(r - 2 - len(rows), r - 2 + 1):
        ws.cell(i, 2).number_format = "0%"
    _line(ws, r - 1, f'Giving "{LABEL5[mode_score]}" to everyone matches often only because the mentors use it so much. It cannot tell strong work '
                     "from weak work, so it is a benchmark for exact match and nothing more.", 9)


def _deviations(wb, cases, models) -> None:
    ws = wb.create_sheet("Deviations")
    names = [short_name(m) for m in models]
    _title(ws, 1, "Submissions where a model's Accept / Re-Submit differs from the manual decision")
    ws.cell(2, 1, "The last columns give the manual feedback and each model's own reason so the difference can be understood.").alignment = Alignment(wrap_text=False)
    heads = ["Assignment", "Student Name", "Student Unique id", "Team Name", "Manual"] + names + ["Manual feedback (start)"] + [f"{n} reason" for n in names]
    rows = []
    for c in cases:
        if not (c.manual and c.manual.decision):
            continue
        res = [c.results.get(m) for m in models]
        if all(r and r.decision == c.manual.decision for r in res):
            continue
        rows.append([c.assignment, c.row.get(C.STUDENT_NAME), c.row.get(C.STUDENT_ID), c.row.get(C.TEAM_NAME), STATUS[c.manual.decision]]
                    + [STATUS.get(r.decision, "") if r else "" for r in res] + [c.manual.feedback[:320]] + [r.decision_reason[:320] if r else "" for r in res])
    end = _table(ws, 4, heads, rows)
    for j, w in enumerate([11, 20, 11, 20, 11] + [11] * len(models) + [60] + [50] * len(models), 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    for i in range(5, 5 + len(rows)):
        ws.row_dimensions[i].height = 110
        for j in range(1, len(heads) + 1):
            cell = ws.cell(i, j)
            cell.alignment = _WRAP if j > 5 + len(models) or j in (2, 4) else _CENTER
            if cell.value == "Re-Submit":
                cell.fill = _fill(RATING_FILL["Incomplete"])
    ws.freeze_panes = "A5"


def _time_cost(wb, models, results, pricing, project_n, workers) -> None:
    ws = wb.create_sheet("Time & Cost")
    names = [short_name(m) for m in models]
    _title(ws, 1, "Time and cost per model")
    rows = []
    infos = {m: _cost(pricing, m, results[m]) for m in models}
    def inr(m, f=1.0):
        usd = infos[m][0]
        return round(pricing.inr(usd) * f, 2) if usd is not None else "no price"
    for label, fn in [
        ("Submissions evaluated", lambda m: infos[m][1]["n"]),
        ("Seconds per submission (average)", lambda m: round(infos[m][1]["seconds_mean"], 1)),
        ("Seconds per submission (middle)", lambda m: round(infos[m][1]["seconds_median"], 1)),
        ("Slowest submission (seconds)", lambda m: round(infos[m][1]["seconds_max"], 1)),
        ("Total AI time (minutes)", lambda m: round(infos[m][1]["seconds_total"] / 60, 1)),
        ("Input tokens", lambda m: infos[m][1]["input_tokens"]),
        ("Output tokens (including thinking)", lambda m: infos[m][1]["output_tokens"]),
        ("Tokens per submission (average, input + output)", lambda m: round((infos[m][1]["input_tokens"] + infos[m][1]["output_tokens"]) / infos[m][1]["n"])),
        ("Cost (US$)", lambda m: round(infos[m][0], 3) if infos[m][0] is not None else "no price"),
        ("Cost (₹)", lambda m: inr(m)),
        ("Cost per submission (₹)", lambda m: inr(m, 1 / infos[m][1]["n"])),
        (f"Estimated cost for {project_n:,} submissions (₹)", lambda m: inr(m, project_n / infos[m][1]["n"])),
    ] + [(f"Estimated hours for {project_n:,} at {w} in parallel", (lambda w: lambda m: round(infos[m][1]["seconds_mean"] * project_n / w / 3600, 1))(w)) for w in workers]:
        rows.append([label] + [fn(m) for m in models])
    r = _table(ws, 3, ["Measure"] + names, rows)
    ws.column_dimensions["A"].width = 46
    for col in "BCD":
        ws.column_dimensions[col].width = 16
    _line(ws, r, "Prices used (US$ per million tokens): " + "; ".join(
        f"{short_name(m)} {pricing.models[m]['input_per_million_usd']:g} in / {pricing.models[m]['output_per_million_usd']:g} out"
        for m in models if m in pricing.models) + f". Rate: ₹{pricing.usd_to_inr:g} per US$. {pricing.note}", 4, 60)


def _score_data(wb, cases, models) -> None:
    ws = wb.create_sheet("Score Data")
    names = [short_name(m) for m in models]
    heads = ["Assignment", "Student Name", "Student Unique id", "Team Name", "Criterion", "Manual"] + names + ["Manual score"] + \
            [f"{n} score" for n in names] + [f"{n} minus manual" for n in names] + ["Closer to manual"]
    rows = []
    for c in cases:
        if not c.manual:
            continue
        for q in load_rubric(c.assignment).questions:
            ml = c.manual.ratings.get(q.id)
            ratings = [c.results[m].ratings.get(q.id) if c.results.get(m) else None for m in models]
            if not ml or any(x is None for x in ratings):
                continue
            ms, scores = SCORE5[ml], [SCORE5[x] for x in ratings]
            gaps = [s - ms for s in scores]
            best = min(abs(g) for g in gaps)
            closer = [names[i] for i, g in enumerate(gaps) if abs(g) == best]
            rows.append([c.assignment, c.row.get(C.STUDENT_NAME), c.row.get(C.STUDENT_ID), c.row.get(C.TEAM_NAME), q.area, ml] + ratings
                        + [ms] + scores + gaps + [closer[0] if len(closer) == 1 else "Tie"])
    _table(ws, 1, heads, rows)
    for j, w in enumerate([11, 20, 11, 20, 30, 16] + [16] * len(models) + [10] * (2 * len(models) + 1) + [16], 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    for row in ws.iter_rows(min_row=2, min_col=6, max_col=6 + len(models)):
        for cell in row:
            if cell.value in RATING_FILL:
                cell.fill = _fill(RATING_FILL[cell.value])
    ws.freeze_panes = "F2"


def _decision_data(wb, cases, models) -> None:
    ws = wb.create_sheet("Decision Data")
    names = [short_name(m) for m in models]
    heads = ["Assignment", "Student Name", "Student Unique id", "Team Name", "Manual decision"] + [f"{n} decision" for n in names] + [f"{n} matches" for n in names]
    rows = []
    for c in cases:
        if not (c.manual and c.manual.decision):
            continue
        res = [c.results.get(m) for m in models]
        dec = [STATUS.get(r.decision, "") if r else "" for r in res]
        rows.append([c.assignment, c.row.get(C.STUDENT_NAME), c.row.get(C.STUDENT_ID), c.row.get(C.TEAM_NAME), STATUS[c.manual.decision]] + dec
                    + [1 if r and r.decision == c.manual.decision else 0 for r in res])
    _table(ws, 1, heads, rows)
    for j, w in enumerate([11, 20, 11, 20, 14] + [14] * (2 * len(models)), 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    for row in ws.iter_rows(min_row=2, min_col=5, max_col=5 + len(models)):
        for cell in row:
            if cell.value == "Re-Submit":
                cell.fill = _fill(RATING_FILL["Incomplete"])
    ws.freeze_panes = "A2"


def _usage_data(wb, cases, models, pricing) -> None:
    ws = wb.create_sheet("Usage per Submission")
    names = [short_name(m) for m in models]
    heads = ["Assignment", "Student Name", "Student Unique id", "Team Name"]
    for n in names:
        heads += [f"{n}: seconds", f"{n}: input tokens", f"{n}: output tokens", f"{n}: cost (₹)"]
    rows = []
    for c in cases:
        row = [c.assignment, c.row.get(C.STUDENT_NAME), c.row.get(C.STUDENT_ID), c.row.get(C.TEAM_NAME)]
        for m in models:
            r = c.results.get(m)
            if not r:
                row += ["", "", "", ""]
                continue
            try:
                cost = round(pricing.inr(pricing.usd(m, r.input_tokens, r.output_tokens)), 3)
            except KeyError:
                cost = "no price"
            row += [round(r.seconds, 1), r.input_tokens, r.output_tokens, cost]
        rows.append(row)
    _table(ws, 1, heads, rows)
    for j, w in enumerate([11, 20, 11, 20] + [13] * (4 * len(models)), 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.row_dimensions[1].height = 34
    for row in ws.iter_rows(min_row=2, min_col=6, max_col=5 + 4 * len(models)):
        for cell in row:
            if isinstance(cell.value, int):
                cell.number_format = "#,##0"
    ws.freeze_panes = "E2"


def write_comparison_workbook(rows: list[SourceRow], manual: list[ManualRow], results: dict[str, dict[str, Result]],
                              pricing: Pricing, out_path: str | Path, project_n: int = 10_000,
                              workers: tuple[int, ...] = (3, 10)) -> Path:
    """results: model name -> {submission key -> Result}. Manual rows must already be aligned to the results' keys."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    models = list(results)
    cases = build_cases(rows, manual, results)
    wb = Workbook()
    wb.remove(wb.active)
    for a in (1, 2, 3):
        if any(c.assignment == a for c in cases):
            _assignment_sheet(wb, a, cases, models)
    _analysis(wb, cases, models)
    _deviations(wb, cases, models)
    _time_cost(wb, models, results, pricing, project_n, workers)
    _score_data(wb, cases, models)
    _decision_data(wb, cases, models)
    _usage_data(wb, cases, models, pricing)
    _summary(wb, cases, models, results, pricing, project_n, workers)  # created last, placed first
    from openpyxl.worksheet.properties import PageSetupProperties

    for ws in wb.worksheets:  # print landscape, one page wide
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    wb.properties.title = "Manual vs models comparison"
    wb.save(out_path)
    return out_path
