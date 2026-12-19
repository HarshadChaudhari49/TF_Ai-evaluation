"""Command line entry point: `python -m tf_eval <command>`."""

from __future__ import annotations

import argparse
import random
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from tf_eval.evaluation.pipeline import EVALUATED, evaluate_row
from tf_eval.evaluation.prompt_builder import load_system_prompt
from tf_eval.identity.assignments import assignment_number
from tf_eval.importing import columns as C
from tf_eval.importing.checks import run_checks
from tf_eval.importing.excel_reader import read_source_table
from tf_eval.knowledge.rubric import available_assignments
from tf_eval.outputs.anomaly_report import write_anomaly_report
from tf_eval.outputs.evaluation_report import write_evaluation_report
from tf_eval.settings import AI_MODEL, DEFAULT_INPUT, OUTPUT_DIR


def cmd_anomalies(args: argparse.Namespace) -> int:
    table = read_source_table(args.workbook)
    findings = run_checks(table.rows)
    out = write_anomaly_report(table, findings, args.out)
    counts = {}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    print(f"Read {len(table.rows)} rows from {table.path.name}")
    print("Findings:", counts or "none")
    print(f"Report: {out}")
    return 0


def _pick_rows(table, args):
    rows = table.rows
    if args.row:
        wanted = set(args.row)
        return [r for r in rows if r.row_number in wanted]
    ok = [
        r for r in rows
        if assignment_number(r.get(C.SUBMISSION_NAME)) == args.assignment
        and not r.get(C.STUDENT_EMAIL).lower().endswith("@talentfarm.ai")  # platform test accounts
    ]
    random.Random(args.seed).shuffle(ok)
    if args.per_cohort:
        # N from each program (cohort name before the dash: SoE, SoF, TMSL), so every program is covered
        groups: dict[str, list] = {}
        for r in ok:
            groups.setdefault(r.get(C.COHORT).split("-")[0], []).append(r)
        return [r for g in sorted(groups) for r in groups[g][: args.per_cohort]]
    return ok[: args.n]


def cmd_evaluate(args: argparse.Namespace) -> int:
    from dotenv import load_dotenv

    load_dotenv()
    model = args.model or AI_MODEL
    if not model:
        print("No model set. Put GEMINI_MODEL=... in .env or pass --model.")
        return 2
    if args.assignment and args.assignment not in available_assignments():
        print(f"No rubric for assignment {args.assignment}. Available: {available_assignments()}")
        return 2
    if not args.row and not args.assignment:
        print("Give --assignment N (with --n) or --row ROW [ROW ...].")
        return 2

    table = read_source_table(args.workbook)
    rows = _pick_rows(table, args)
    if not rows:
        print("No matching rows.")
        return 1

    out_dir = OUTPUT_DIR / "evaluations"
    system = load_system_prompt()
    print(f"Evaluating {len(rows)} submission(s) with {model} ({args.workers} at a time)...")
    outcomes = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(evaluate_row, r, model=model, system_prompt=system,
                               cache_dir=out_dir / "cache", force=args.force): r for r in rows}
        for i, fut in enumerate(as_completed(futures), 1):
            o = fut.result()
            outcomes.append(o)
            secs = f"{o.usage['seconds']}s" if o.usage else "-"
            tag = "cached" if o.cached else secs
            detail = ("flags: " + str(len(o.flags))) if o.status == EVALUATED else o.note
            print(f"[{i}/{len(rows)}] row {o.row_number} A{o.assignment} {o.team[:24]!r}: {o.status} ({tag}) {detail}")

    path = out_dir / f"run_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    write_evaluation_report(outcomes, model, path)
    done = [o for o in outcomes if o.status == EVALUATED]
    print(f"\nEvaluated {len(done)}, skipped {sum(o.status == 'skipped' for o in outcomes)}, "
          f"failed {sum(o.status == 'failed' for o in outcomes)}; "
          f"{sum(bool(o.flags) for o in done)} need a look.")
    if done:
        secs = [o.usage["seconds"] for o in done if o.usage and not o.cached]
        if secs:
            print(f"Average {sum(secs) / len(secs):.1f}s per evaluation.")
    print(f"Open this file: {path}")
    return 0


def make_console_safe() -> None:
    """Team names can contain emoji or non-Latin text; never let console encoding crash a long run."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    make_console_safe()
    parser = argparse.ArgumentParser(prog="tf_eval")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("anomalies", help="Check the input workbook and write an anomaly report")
    p.add_argument("workbook", nargs="?", type=Path, default=DEFAULT_INPUT)
    p.add_argument("--out", type=Path, default=OUTPUT_DIR / "anomaly_report.xlsx")
    p.set_defaults(func=cmd_anomalies)

    e = sub.add_parser("evaluate", help="Evaluate a few submissions and write a readable Excel report")
    e.add_argument("--assignment", type=int, help="assignment number (1-3 have rubrics)")
    e.add_argument("--n", type=int, default=5, help="how many random submissions (default 5)")
    e.add_argument("--per-cohort", type=int, help="instead of --n: take this many from EACH program (SoE, SoF, TMSL)")
    e.add_argument("--row", type=int, nargs="+", help="specific Excel row numbers instead of a random sample")
    e.add_argument("--seed", type=int, default=1, help="change to get a different random sample")
    e.add_argument("--model", help="override GEMINI_MODEL from .env")
    e.add_argument("--workers", type=int, default=3, help="evaluations in parallel (default 3)")
    e.add_argument("--force", action="store_true", help="ignore saved results and evaluate again")
    e.add_argument("--workbook", type=Path, default=DEFAULT_INPUT)
    e.set_defaults(func=cmd_evaluate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
