"""Command-line entry points.

    python -m ingestion_agent.cli run [--source PATH]
    python -m ingestion_agent.cli access-check --ingestion-jsonl PATH [--batch-size N] [--force]
    python -m ingestion_agent.cli download --ingestion-jsonl PATH [--batch-size N] [--force]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .access_pipeline import run_stage2, load_ingested_submissions
from .download_pipeline import load_access_records, run_stage3
from .download_settings import load_download_settings
from .pipeline import run_stage1
from .settings import load_settings


def _cmd_run(args: argparse.Namespace) -> int:
    settings = load_settings()
    source = Path(args.source) if args.source else None
    summary, _records = run_stage1(settings, source_path=source)
    print(f"run_id={summary.run_id}")
    print(f"source_file={summary.source_file}")
    print(f"total_rows={summary.total_rows}")
    print(f"usable_rows={summary.usable_rows}")
    print(f"blocked_rows={summary.blocked_rows}")
    print(f"duplicate_submission_keys={summary.duplicate_submission_keys}")
    print(f"platform_distribution={summary.platform_distribution}")
    print(f"issue_code_counts={summary.issue_code_counts}")
    return 0


def _cmd_access_check(args: argparse.Namespace) -> int:
    settings = load_settings()
    submissions = load_ingested_submissions(Path(args.ingestion_jsonl))
    batch_size = None if args.batch_size is not None and args.batch_size <= 0 else args.batch_size
    summary, _records = run_stage2(
        settings, submissions, batch_size=batch_size, max_concurrency=args.max_concurrency,
        force=args.force, source_ingestion_run=args.ingestion_jsonl,
    )
    print(f"run_id={summary.run_id}")
    print(f"total_submissions_considered={summary.total_submissions_considered}")
    print(f"eligible_for_checking={summary.eligible_for_checking}")
    print(f"checked={summary.checked}")
    print(f"skipped_already_checked={summary.skipped_already_checked}")
    print(f"failed_unexpectedly={summary.failed_unexpectedly}")
    print(f"status_counts={summary.status_counts}")
    print(f"platform_counts={summary.platform_counts}")
    print(f"authentication_required_count={summary.authentication_required_count}")
    return 0


def _cmd_download(args: argparse.Namespace) -> int:
    settings = load_download_settings()
    submissions = load_ingested_submissions(Path(args.ingestion_jsonl))
    access_by_key = load_access_records(settings.state_dir)
    batch_size = None if args.batch_size is not None and args.batch_size <= 0 else args.batch_size
    summary, _records = run_stage3(
        settings, submissions, access_by_key, batch_size=batch_size,
        max_concurrency=args.max_concurrency, force=args.force,
    )
    print(f"run_id={summary.run_id}")
    print(f"total_submissions_considered={summary.total_submissions_considered}")
    print(f"eligible_for_download={summary.eligible_for_download}")
    print(f"checked={summary.checked}")
    print(f"skipped_already_checked={summary.skipped_already_checked}")
    print(f"failed_unexpectedly={summary.failed_unexpectedly}")
    print(f"download_status_counts={summary.download_status_counts}")
    print(f"conversion_status_counts={summary.conversion_status_counts}")
    print(f"validation_status_counts={summary.validation_status_counts}")
    print(f"file_type_counts={summary.file_type_counts}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ingestion-agent")
    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser("run", help="Run Stage 1 ingestion against a workbook")
    run_cmd.add_argument("--source", type=str, default=None, help="Path to the workbook (defaults to settings)")

    access_cmd = sub.add_parser("access-check", help="Run Stage 2 access checking against a Stage 1 jsonl output")
    access_cmd.add_argument("--ingestion-jsonl", required=True, type=str,
                             help="Path to a stage1_<run_id>.jsonl file produced by `run`")
    access_cmd.add_argument("--batch-size", type=int, default=5,
                             help="Max eligible submissions to check this run (0 = unbounded). Default 5 (pilot).")
    access_cmd.add_argument("--max-concurrency", type=int, default=8)
    access_cmd.add_argument("--force", action="store_true",
                             help="Re-check submissions even if already checked in a prior run")

    download_cmd = sub.add_parser("download", help="Run Stage 3 download/convert/validate against Stage 2 results")
    download_cmd.add_argument("--ingestion-jsonl", required=True, type=str,
                               help="Path to a stage1_<run_id>.jsonl file produced by `run`")
    download_cmd.add_argument("--batch-size", type=int, default=20,
                               help="Max eligible submissions to process this run (0 = unbounded). Default 20 (pilot).")
    download_cmd.add_argument("--max-concurrency", type=int, default=5)
    download_cmd.add_argument("--force", action="store_true",
                               help="Re-process submissions even if already recorded in a prior run")

    args = parser.parse_args(argv)

    if args.command == "run":
        return _cmd_run(args)
    if args.command == "access-check":
        return _cmd_access_check(args)
    if args.command == "download":
        return _cmd_download(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
