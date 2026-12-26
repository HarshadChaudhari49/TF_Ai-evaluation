"""Driver for the dual-model (Gemini vs GPT-6 Luna) comparison experiment.

Does not modify tf_eval, ingestion_agent, prompts, rubrics, or scoring logic.
Reuses `evaluate_row` exactly as it exists - the "never re-call an API for an
already-completed assignment" guarantee comes entirely from its own existing
cache check (`if cache.exists() and not force: ... return out`, before the
fetcher or evaluator is ever touched), not from anything built here.

What this module adds, purely as an external observer:
- PDF-retrieval time, measured by wrapping the (already-built) ingestion
  fetcher - kept separate from model-response time, which is already
  measured independently inside each provider's own `Usage.seconds`.
- Wall-clock start/finish timestamps per (row, model) pair.
- Real-pricing cost computed from each provider's actual reported token usage.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from tf_eval.access.drive import FetchResult
from tf_eval.evaluation.pipeline import EVALUATED, evaluate_row
from tf_eval.evaluation.prompt_builder import load_system_prompt
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import read_source_table
from tf_eval.settings import OUTPUT_DIR

from .ingestion_fetcher import build_ingestion_fetcher
from .openai_provider import MODEL_ID as LUNA_MODEL
from . import openai_provider
from tf_eval.evaluation.gemini import evaluate_pdf as gemini_evaluate_pdf

GEMINI_MODEL = "gemini-3.1-flash-lite"
CACHE_DIR = OUTPUT_DIR / "evaluations" / "cache"

# Verified pricing, this session (2026-12-22), from the providers' own docs -
# see docs/INTEGRATION_ARCHITECTURE.md and the GPT-6 Luna provider module.
PRICING = {
    GEMINI_MODEL: {"input": 0.25, "output": 1.50},
    LUNA_MODEL: {"input": 0.10, "output": 0.50},
}

PROVIDERS = {
    "gemini": (GEMINI_MODEL, gemini_evaluate_pdf),
    "luna": (LUNA_MODEL, openai_provider.evaluate_pdf),
}


def _cost(model: str, input_tokens: int, output_tokens: int) -> float:
    p = PRICING[model]
    return (input_tokens / 1_000_000) * p["input"] + (output_tokens / 1_000_000) * p["output"]


def _timed_fetcher(base_fetcher, timing: dict):
    def wrapped(url: str) -> FetchResult:
        started = time.monotonic()
        result = base_fetcher(url)
        timing[url] = round(time.monotonic() - started, 3)
        return result
    return wrapped


def run_batch(rows: list[int], provider: str, workbook_path: str, state_dir: Path | None = None) -> list[dict]:
    """Run one provider against a list of real workbook row numbers.
    Returns one result dict per row, whether cached, newly evaluated, or failed."""
    model, evaluator = PROVIDERS[provider]
    table = read_source_table(workbook_path)
    by_row = {r.row_number: r for r in table.rows}
    system_prompt = load_system_prompt()
    fetch_timing: dict[str, float] = {}
    fetcher = _timed_fetcher(build_ingestion_fetcher(state_dir=state_dir), fetch_timing)

    results = []
    for row_number in rows:
        row = by_row[row_number]
        url = row.get(C.SUBMITTED_LINK)
        started_at = datetime.now(timezone.utc).isoformat()
        outcome = evaluate_row(row, model=model, system_prompt=system_prompt, cache_dir=CACHE_DIR,
                                fetcher=fetcher, evaluator=evaluator)
        finished_at = datetime.now(timezone.utc).isoformat()

        pdf_retrieval_seconds = fetch_timing.get(url)  # None if this was a cache hit (fetcher never called)
        input_tokens = outcome.usage["input_tokens"] if outcome.usage else None
        output_tokens = outcome.usage["output_tokens"] if outcome.usage else None
        results.append({
            "row": row_number, "submission_key": outcome.key, "team_name": outcome.team,
            "ps_name": outcome.ps_name, "assignment_number": outcome.assignment, "model": model,
            "provider": provider, "started_at": started_at, "finished_at": finished_at,
            "status": outcome.status, "cached": outcome.cached,
            "model_response_seconds": outcome.usage["seconds"] if outcome.usage else None,
            "pdf_retrieval_seconds": pdf_retrieval_seconds,
            "retry_count": (outcome.usage["attempts"] - 1) if outcome.usage else None,
            "input_tokens": input_tokens, "output_tokens": output_tokens,
            "total_tokens": (input_tokens + output_tokens) if input_tokens is not None else None,
            "estimated_cost_usd": _cost(model, input_tokens, output_tokens) if input_tokens is not None else None,
            "note": outcome.note, "flags": outcome.flags, "decision": outcome.result.decision if outcome.result else None,
            "quotes_checked": outcome.quotes_checked, "quotes_found": outcome.quotes_found,
        })
        print(f"[{provider}] row {row_number} '{outcome.team[:28]}': {outcome.status}"
              f"{' (cached)' if outcome.cached else ''}")
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=["gemini", "luna"], required=True)
    ap.add_argument("--rows", type=int, nargs="+", required=True)
    ap.add_argument("--workbook", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    results = run_batch(args.rows, args.provider, args.workbook)
    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    evaluated = sum(1 for r in results if r["status"] == EVALUATED)
    failed = sum(1 for r in results if r["status"] == "failed")
    print(f"\n{args.provider}: {evaluated} evaluated, {failed} failed, {len(results) - evaluated - failed} skipped, "
          f"written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
