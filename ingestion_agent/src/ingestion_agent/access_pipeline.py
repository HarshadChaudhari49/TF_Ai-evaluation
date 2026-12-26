"""Stage 2 orchestration: batched, bounded-concurrency access checking over
Stage 1 output.

One failing/crashing link check is caught and recorded as ACCESS_CHECK_FAILED;
it never aborts the batch. Submissions already checked in a prior run are
skipped unless force=True, via the sqlite state in access_store.py.
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .access.dispatch import check_url
from .access.status import ACCESS_CHECK_FAILED, AccessCheckResult
from .access_records import AccessCheckRecord, AccessRunSummary
from .access_store import AccessStore
from .records import IngestedSubmission
from .settings import Settings

PILOT_BATCH_SIZE = 5
SUPPORTED_BATCH_SIZES = (5, 100, 500, 1000)
DEFAULT_MAX_CONCURRENCY = 8


def load_ingested_submissions(jsonl_path: Path) -> list[IngestedSubmission]:
    records: list[IngestedSubmission] = []
    with jsonl_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(IngestedSubmission.model_validate_json(line))
    return records


def _primary_url(submission: IngestedSubmission) -> str | None:
    primary = next((l for l in submission.links if l.is_primary), None)
    return primary.url if primary else None


def _eligible(submissions: list[IngestedSubmission]) -> list[IngestedSubmission]:
    return [s for s in submissions if s.is_usable and _primary_url(s) is not None]


def select_batch(
    submissions: list[IngestedSubmission], batch_size: int | None, store: AccessStore, force: bool,
) -> tuple[list[IngestedSubmission], int]:
    """Returns (batch_to_check, skipped_count)."""
    eligible = _eligible(submissions)
    if force:
        pending = eligible
        skipped = 0
    else:
        pending = [s for s in eligible if not store.already_checked(s.submission_key)]
        skipped = len(eligible) - len(pending)
    batch = pending if batch_size is None else pending[:batch_size]
    return batch, skipped


def _check_one(submission: IngestedSubmission, own_platform_host: str) -> AccessCheckRecord:
    url = _primary_url(submission)
    assert url is not None  # select_batch only includes submissions with a primary url
    try:
        result = check_url(url, own_platform_host=own_platform_host)
    except Exception as e:  # a bug in one adapter must never take down the whole batch
        result = AccessCheckResult(
            url, url, submission.primary_platform or "unknown", ACCESS_CHECK_FAILED,
            None, False, None, None, "UNEXPECTED_EXCEPTION", f"{type(e).__name__}: {e}",
        )
    return AccessCheckRecord(
        submission_key=submission.submission_key, source_row=submission.source_row,
        original_url=result.original_url, normalized_url=result.normalized_url, platform=result.platform,
        access_status=result.access_status, http_status=result.http_status,
        authentication_required=result.authentication_required, download_method=result.download_method,
        resolved_url=result.resolved_url, checked_at=AccessCheckRecord.now(),
        error_code=result.error_code, error_detail=result.error_detail,
    )


def run_stage2(
    settings: Settings, submissions: list[IngestedSubmission], *,
    batch_size: int | None = PILOT_BATCH_SIZE, max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
    force: bool = False, source_ingestion_run: str | None = None,
) -> tuple[AccessRunSummary, list[AccessCheckRecord]]:
    run_id = uuid.uuid4().hex[:12]
    started_at = AccessCheckRecord.now()
    eligible_count = len(_eligible(submissions))

    records: list[AccessCheckRecord] = []
    failed_unexpectedly = 0

    with AccessStore(settings.state_dir / "access.db") as store:
        batch, skipped = select_batch(submissions, batch_size, store, force)
        if batch:
            with ThreadPoolExecutor(max_workers=max_concurrency) as pool:
                futures = [pool.submit(_check_one, s, settings.own_platform_host) for s in batch]
                for fut in as_completed(futures):
                    rec = fut.result()  # _check_one always returns a record, never raises
                    records.append(rec)
                    if rec.error_code == "UNEXPECTED_EXCEPTION":
                        failed_unexpectedly += 1
                    store.record(run_id, rec.submission_key, rec.source_row, rec.original_url,
                                 rec.access_status, rec.checked_at, rec.model_dump_json())

    settings.output_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = settings.output_dir / f"stage2_{run_id}.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as f:
        for rec in sorted(records, key=lambda r: r.source_row):
            f.write(rec.model_dump_json() + "\n")

    status_counts = Counter(r.access_status for r in records)
    platform_counts = Counter(r.platform for r in records)
    auth_required = sum(1 for r in records if r.authentication_required)

    summary = AccessRunSummary(
        run_id=run_id, source_ingestion_run=source_ingestion_run, started_at=started_at,
        finished_at=AccessCheckRecord.now(), total_submissions_considered=len(submissions),
        eligible_for_checking=eligible_count, checked=len(records), skipped_already_checked=skipped,
        failed_unexpectedly=failed_unexpectedly, status_counts=dict(status_counts),
        platform_counts=dict(platform_counts), authentication_required_count=auth_required,
    )
    summary_path = settings.output_dir / f"stage2_{run_id}_summary.json"
    summary_path.write_text(json.dumps(summary.model_dump(), indent=2), encoding="utf-8")

    return summary, sorted(records, key=lambda r: r.source_row)
