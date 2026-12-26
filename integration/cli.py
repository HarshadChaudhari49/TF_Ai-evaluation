"""CLI entry point that wires the ingestion-engine-backed fetcher (with the
original `fetch_public` preserved as a fallback) and a selectable evaluation
provider into the existing `tf_eval` CLI - without `tf_eval` importing
anything ingestion- or OpenAI-related itself.

Usage (identical arguments to `python -m tf_eval`):
    python -m integration.cli evaluate --row 3 4 5 --workers 1
    python -m integration.cli anomalies

Provider selection: reads `AI_PROVIDER` from the environment (the same
variable already present, unused, in tf_eval's own `.env.example` - no new
config scheme invented). `AI_PROVIDER=gemini` (or unset) leaves
`evaluator_override` unset, i.e. today's exact Gemini behaviour.
`AI_PROVIDER=openai` (or `luna`) switches to the GPT-6 Luna provider - model
id read from `OPENAI_MODEL`, defaulting to `integration.openai_provider.MODEL_ID`.

Fallback behaviour: a URL the ingestion engine has no record for (status
UNSUPPORTED) falls through to the original `fetch_public` - e.g. Google
Drive/Docs links for submissions not yet processed by Stage 3. A URL the
ingestion engine *does* have a record for, but with no valid PDF (status
NOT_FOUND) or an unexpected error (status ERROR), is NOT retried via
fetch_public - that would silently mask an ingestion-engine failure as a
"field is just a Drive link" case. Those statuses pass through unchanged.
"""

from __future__ import annotations

import os
from collections.abc import Callable

import tf_eval.cli as tf_cli
from tf_eval.access.drive import UNSUPPORTED, FetchResult, fetch_public
from tf_eval.evaluation.gemini import Usage
from tf_eval.evaluation.schema import EvaluationResult

from .ingestion_fetcher import build_ingestion_fetcher

_cached_ingestion_fetcher: Callable[[str], FetchResult] | None = None

OPENAI_PROVIDER_NAMES = {"openai", "luna", "gpt-6-luna"}


def _ingestion_fetcher() -> Callable[[str], FetchResult]:
    global _cached_ingestion_fetcher
    if _cached_ingestion_fetcher is None:
        _cached_ingestion_fetcher = build_ingestion_fetcher()
    return _cached_ingestion_fetcher


def fetch_with_ingestion_fallback(url: str) -> FetchResult:
    primary = _ingestion_fetcher()(url)
    if primary.status == UNSUPPORTED:
        return fetch_public(url)
    return primary


def _evaluator_for_provider(provider: str) -> Callable[..., tuple[EvaluationResult, Usage]] | None:
    """None means 'leave tf_eval's own default (Gemini) untouched'."""
    if provider.lower() in OPENAI_PROVIDER_NAMES:
        from . import openai_provider
        return openai_provider.evaluate_pdf
    return None


def main(argv: list[str] | None = None) -> int:
    import sys

    argv = list(argv if argv is not None else sys.argv[1:])
    provider = os.environ.get("AI_PROVIDER", "gemini")
    evaluator = _evaluator_for_provider(provider)

    # `cmd_evaluate` resolves its model as `args.model or GEMINI_MODEL` - that
    # env var is Gemini-specific, so when switching providers we must supply
    # the right model id explicitly (unless the caller already did), rather
    # than letting tf_eval silently hand the Gemini model name to another
    # provider's API. This is argv manipulation, not a tf_eval code change.
    if evaluator is not None and "--model" not in argv and argv and argv[0] == "evaluate":
        from . import openai_provider
        model_id = os.environ.get("OPENAI_MODEL", openai_provider.MODEL_ID)
        argv = argv + ["--model", model_id]

    tf_cli.fetcher_override = fetch_with_ingestion_fallback
    tf_cli.evaluator_override = evaluator
    try:
        return tf_cli.main(argv)
    finally:
        tf_cli.fetcher_override = None
        tf_cli.evaluator_override = None


if __name__ == "__main__":
    raise SystemExit(main())
