"""Command line entry point: `python -m tf_eval <command>`."""

from __future__ import annotations

import argparse
import random
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from tf_eval.access.drive import FetchResult, fetch_public
from tf_eval.evaluation.gemini import Usage, evaluate_pdf
from tf_eval.evaluation.pipeline import EVALUATED, evaluate_row
from tf_eval.evaluation.prompt_builder import load_system_prompt
from tf_eval.evaluation.schema import EvaluationResult
from tf_eval.identity.assignments import assignment_number
from tf_eval.importing import columns as C
from tf_eval.importing.checks import run_checks
from tf_eval.importing.excel_reader import read_source_table
from tf_eval.knowledge.problem_bank import load_problem_bank
from tf_eval.knowledge.rubric import available_assignments
from tf_eval.outputs.anomaly_report import write_anomaly_report
from tf_eval.outputs.evaluation_report import write_evaluation_report
from tf_eval.settings import AI_MODEL, DB_PATH, DEFAULT_INPUT, OUTPUT_DIR, PS_DESCRIPTIONS, PS_INDEX
from tf_eval.store import Store

# Seams for the two parts that can be swapped from outside. Left as None, the engine fetches public Drive
# links itself and calls Gemini. `integration.cli` sets them to use the ingestion agent's PDFs and/or another
# AI provider, so tf_eval never imports ingestion or provider-specific code.
fetcher_override: Callable[[str], FetchResult] | None = None
evaluator_override: Callable[..., tuple[EvaluationResult, Usage]] | None = None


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


def _evaluable(r) -> bool:
    """A row we can identify and locate: every required value present (a blank student id is fine if the name is there)."""
    return not C.missing_values(r.get) and not r.get(C.STUDENT_EMAIL).lower().endswith("@talentfarm.ai")


def _pick_rows(table, args):
    rows = table.rows
    if args.row:
        wanted = set(args.row)
        return [r for r in rows if r.row_number in wanted]
    if getattr(args, "all", False):  # every usable row of every assignment that has a rubric, in file order
        return [r for r in rows if assignment_number(r.get(C.SUBMISSION_NAME)) in available_assignments() and _evaluable(r)]
    ok = [r for r in rows if assignment_number(r.get(C.SUBMISSION_NAME)) == args.assignment and _evaluable(r)]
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
    if not args.row and not args.assignment and not args.all:
        print("Give --assignment N (with --n), --all, or --row ROW [ROW ...].")
        return 2

    table = read_source_table(args.workbook)
    rows = _pick_rows(table, args)
    if not rows:
        print("No matching rows.")
        return 1

    out_dir = OUTPUT_DIR / "evaluations"
    store = Store(DB_PATH)
    print(f"Results are saved in the database: {DB_PATH}")
    system = load_system_prompt()
    fetcher = fetcher_override or fetch_public
    evaluator = evaluator_override or evaluate_pdf
    bank = None
    if PS_INDEX.exists() and PS_DESCRIPTIONS.exists():
        bank = load_problem_bank(PS_INDEX, PS_DESCRIPTIONS)
        pairs = [(r.get(C.PS_ID), r.get(C.PS_NAME)) for r in table.rows] + store.known_problem_ids()
        for ref in getattr(args, "reference_workbook", None) or []:  # a bigger export, used only to learn which problem each platform id belongs to
            pairs += [(r.get(C.PS_ID), r.get(C.PS_NAME)) for r in read_source_table(ref).rows]
        bank.learn_ids(pairs)
        print(f"Problem statements loaded: {len(bank)}")
    else:
        print("No problem statement files in data/input: alignment is judged from the PS name only.")
    print(f"Evaluating {len(rows)} submission(s) with {model} ({args.workers} at a time)...")
    outcomes = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(evaluate_row, r, model=model, system_prompt=system,
                               store=store, force=args.force, problem_bank=bank,
                               fetcher=fetcher, evaluator=evaluator): r for r in rows}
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


def cmd_accuracy(args: argparse.Namespace) -> int:
    from tf_eval.accuracy.compare import align_keys, compare_model, results_from_saved
    from tf_eval.accuracy.cost import load_pricing
    from tf_eval.accuracy.manual import load_manual
    from tf_eval.evaluation.prompt_builder import PROMPT_VERSION
    from tf_eval.outputs.accuracy_report import write_accuracy_report

    manual = [m for path in args.manual for m in load_manual(path)]
    store = Store(DB_PATH)
    version = args.prompt_version or PROMPT_VERSION
    all_results = {model: results_from_saved(store.saved_results(model, version)) for model in args.models}
    aligned = align_keys(manual, {k: r for res in all_results.values() for k, r in res.items()})
    if aligned:
        print(f"{aligned} manual row(s) matched by student + platform problem id (see the Data notes sheet)")
    runs = []
    for model in args.models:
        results = all_results[model]
        runs.append((model, results, compare_model(model, manual, results)))
        print(f"{model}: {len(results)} saved results, {runs[-1][2].rows_compared} matched to manual rows")
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    pricing = load_pricing()
    if args.separate:  # one report per model: mentor against that model only
        for run in runs:
            out = OUTPUT_DIR / "accuracy" / f"mentor_vs_{run[0]}_{stamp}.xlsx"
            print(f"Report ({run[0]}): {write_accuracy_report(manual, [run], pricing, out)}")
        return 0
    out = args.out or OUTPUT_DIR / "accuracy" / f"accuracy_{stamp}.xlsx"
    print(f"Report: {write_accuracy_report(manual, runs, pricing, out)}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from tf_eval.accuracy.cost import load_pricing
    from tf_eval.evaluation.prompt_builder import PROMPT_VERSION
    from tf_eval.outputs.evaluation_log import write_evaluation_log
    from tf_eval.outputs.platform_workbook import prompt_doc_layouts, write_platform_workbook

    table = read_source_table(args.workbook)
    store = Store(DB_PATH)
    saved = store.saved_results(args.model, args.prompt_version or PROMPT_VERSION)
    out_dir = args.out_dir or OUTPUT_DIR / "exports" / f"{args.model}_{datetime.now():%Y%m%d_%H%M%S}"
    layouts = prompt_doc_layouts() if args.layout == "prompt" else None  # None = the simple default
    platform, counts = write_platform_workbook(table.rows, saved, out_dir / "Platform_Evaluation.xlsx", layouts)
    log = write_evaluation_log(table.rows, saved, args.model, out_dir / "Evaluation_Log.xlsx", load_pricing(),
                               attempts=store.latest_attempts())
    print(f"{len(saved)} saved results for {args.model}; rows: {dict(counts)}")
    print(f"Platform workbook: {platform}")
    print(f"Evaluation log:    {log}")
    return 0


def cmd_db(args: argparse.Namespace) -> int:
    store = Store(args.path or DB_PATH)
    if args.action == "status":
        print(f"Database: {store.path} ({store.path.stat().st_size / 1024:.0f} KB)")
        for k, v in store.counts().items():
            print(f"  {k}: {v}")
        return 0
    rows = read_source_table(args.workbook).rows if args.workbook else None  # fills in student and team details
    counts = store.import_cache_dir(args.cache_dir, rows)
    print(f"Imported from {args.cache_dir}: {dict(counts) or 'nothing found'}")
    return 0


def cmd_comparison(args: argparse.Namespace) -> int:
    from tf_eval.accuracy.compare import align_keys, results_from_saved
    from tf_eval.accuracy.cost import load_pricing
    from tf_eval.accuracy.manual import load_manual
    from tf_eval.evaluation.prompt_builder import PROMPT_VERSION
    from tf_eval.outputs.comparison_workbook import short_name, write_comparison_workbook

    rows = read_source_table(args.workbook).rows
    manual = [m for path in args.manual for m in load_manual(path)]
    store = Store(DB_PATH)
    version = args.prompt_version or PROMPT_VERSION
    results = {m: results_from_saved(store.saved_results(m, version)) for m in args.models}
    align_keys(manual, {k: r for res in results.values() for k, r in res.items()})
    out = args.out or OUTPUT_DIR / "comparison" / f"Manual_vs_{'_vs_'.join(short_name(m) for m in args.models)}_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    for m, res in results.items():
        print(f"{m}: {len(res)} saved results")
    print(f"Comparison workbook: {write_comparison_workbook(rows, manual, results, load_pricing(), out)}")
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
    e.add_argument("--all", action="store_true", help="every usable row of assignments 1-3 (ignores --n)")
    e.add_argument("--row", type=int, nargs="+", help="specific Excel row numbers instead of a random sample")
    e.add_argument("--seed", type=int, default=1, help="change to get a different random sample")
    e.add_argument("--model", help="override GEMINI_MODEL from .env")
    e.add_argument("--workers", type=int, default=3, help="evaluations in parallel (default 3)")
    e.add_argument("--force", action="store_true", help="ignore saved results and evaluate again")
    e.add_argument("--workbook", type=Path, default=DEFAULT_INPUT)
    e.add_argument("--reference-workbook", type=Path, nargs="*",
                   help="bigger platform export(s), used only to find the real problem when a row's problem name is a slip")
    e.set_defaults(func=cmd_evaluate)

    d = sub.add_parser("db", help="Look at the results database, or load old JSON results into it")
    d.add_argument("action", choices=["status", "import-cache"])
    d.add_argument("--path", type=Path, help="database file (default: data/db/tf_eval.sqlite)")
    d.add_argument("--cache-dir", type=Path, default=OUTPUT_DIR / "evaluations" / "cache", help="for import-cache")
    d.add_argument("--workbook", type=Path, help="for import-cache: the input workbook, to fill in student and team details")
    d.set_defaults(func=cmd_db)

    x = sub.add_parser("export", help="Write the platform workbook (official layout) and the evaluation log for one model")
    x.add_argument("--workbook", type=Path, default=DEFAULT_INPUT, help="the input workbook the submissions came from")
    x.add_argument("--model", required=True, help="model name exactly as in the saved results")
    x.add_argument("--prompt-version", help="default: the current one")
    x.add_argument("--out-dir", type=Path)
    x.add_argument("--layout", choices=["simple", "prompt"], default="simple",
                   help="simple: 8 identity columns, one per question, feedback, decision (default); prompt: the long layout from the prompt document")
    x.set_defaults(func=cmd_export)

    k = sub.add_parser("comparison", help="One workbook: manual grades next to each model's, with summary, time, cost and decisions")
    k.add_argument("--workbook", type=Path, required=True, help="the input workbook the submissions came from")
    k.add_argument("--manual", type=Path, nargs="+", required=True)
    k.add_argument("--models", nargs="+", required=True)
    k.add_argument("--prompt-version")
    k.add_argument("--out", type=Path)
    k.set_defaults(func=cmd_comparison)

    a = sub.add_parser("accuracy", help="Compare saved AI results with the mentors' manual grades (time and cost in rupees)")
    a.add_argument("--manual", type=Path, nargs="+", required=True, help="the manual-grade workbook(s), one per assignment")
    a.add_argument("--models", nargs="+", required=True, help="model names exactly as in the saved results")
    a.add_argument("--prompt-version", help="default: the current one")
    a.add_argument("--out", type=Path)
    a.add_argument("--separate", action="store_true", help="one report per model instead of one combined report")
    a.set_defaults(func=cmd_accuracy)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
