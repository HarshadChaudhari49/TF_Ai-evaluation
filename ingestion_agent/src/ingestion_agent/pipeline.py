"""Stage 1 orchestration: Excel ingestion, validation, identity, link classification.

Deliberately stops here. Access checking, downloading, PDF conversion, text
extraction and packaging for the evaluation engine are later stages, not this one.
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from pathlib import Path

from . import columns as C
from .excel_reader import SourceTable, read_source_table
from .identity import submission_key
from .links import classify_cell
from .records import IngestedSubmission, LinkRecord, RunSummary, ValidationIssueRecord
from .settings import Settings
from .store import IngestionStore
from .validation import BLOCKING, DUPLICATE_SUBMISSION_KEY, ValidationIssue, find_duplicate_keys, validate_row


def _build_record(
    table: SourceTable, row, own_platform_host: str, duplicate_digests: set[str],
) -> IngestedSubmission:
    key = submission_key(row)
    links = classify_cell(row.get(C.SUBMITTED_LINK), own_platform_host)
    issues = validate_row(row, key, links)
    if key.digest in duplicate_digests:
        issues = [*issues, ValidationIssue(DUPLICATE_SUBMISSION_KEY, None,
                                            "this submission key also appears on another row")]

    primary = next((link_ for link_ in links if link_.is_primary), None)
    is_usable = not any(issue.code in BLOCKING for issue in issues)

    return IngestedSubmission(
        source_file=str(table.path),
        source_row=row.row_number,
        submission_key=key.digest,
        student_id=row.get(C.STUDENT_ID),
        student_name=row.get(C.STUDENT_NAME),
        team_name=row.get(C.TEAM_NAME),
        ps_id=row.get(C.PS_ID),
        ps_name=row.get(C.PS_NAME),
        submission_name=row.get(C.SUBMISSION_NAME),
        assignment_number=key.assignment_number,
        raw_link_cell=row.get(C.SUBMITTED_LINK),
        links=[LinkRecord(url=l.url, platform=l.platform, is_primary=l.is_primary) for l in links],
        primary_platform=primary.platform if primary else None,
        non_text_id_cells=list(row.non_text_id_cells),
        validation_issues=[
            ValidationIssueRecord(code=i.code, field=i.field, detail=i.detail, blocking=i.blocking)
            for i in issues
        ],
        is_usable=is_usable,
        ingested_at=IngestedSubmission.now(),
    )


def run_stage1(settings: Settings, source_path: Path | None = None) -> tuple[RunSummary, list[IngestedSubmission]]:
    source = source_path or settings.source_workbook
    table = read_source_table(source)
    if table.missing_required:
        raise ValueError(f"workbook is missing required columns: {table.missing_required}")

    run_id = uuid.uuid4().hex[:12]
    started_at = IngestedSubmission.now()

    keyed = [(row, submission_key(row)) for row in table.rows]
    duplicate_digests = set(find_duplicate_keys(keyed).keys())

    records = [_build_record(table, row, settings.own_platform_host, duplicate_digests) for row in table.rows]

    settings.output_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = settings.output_dir / f"stage1_{run_id}.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(rec.model_dump_json() + "\n")

    with IngestionStore(settings.state_dir / "ingestion.db") as store:
        for rec in records:
            store.record(run_id, rec.submission_key, rec.source_file, rec.source_row,
                         rec.is_usable, rec.ingested_at)

    platform_counts = Counter(rec.primary_platform or "none" for rec in records)
    issue_counts = Counter(issue.code for rec in records for issue in rec.validation_issues)

    summary = RunSummary(
        run_id=run_id,
        source_file=str(table.path),
        started_at=started_at,
        finished_at=IngestedSubmission.now(),
        total_rows=len(records),
        usable_rows=sum(1 for r in records if r.is_usable),
        blocked_rows=sum(1 for r in records if not r.is_usable),
        duplicate_submission_keys=len(duplicate_digests),
        platform_distribution=dict(platform_counts),
        issue_code_counts=dict(issue_counts),
    )
    summary_path = settings.output_dir / f"stage1_{run_id}_summary.json"
    summary_path.write_text(json.dumps(summary.model_dump(), indent=2), encoding="utf-8")

    return summary, records
