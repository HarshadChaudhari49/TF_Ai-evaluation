"""The Stage 1 output contract: one IngestedSubmission per usable source row.

This is OUR schema, versioned independently of the existing evaluation engine.
It is designed to be adapted later - via a dedicated adapter - to whatever the
evaluation engine's own entry point needs; it does not assume that shape today.
"""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel

SCHEMA_VERSION = "ingestion.v1"


class LinkRecord(BaseModel):
    url: str
    platform: str
    is_primary: bool


class ValidationIssueRecord(BaseModel):
    code: str
    field: str | None
    detail: str
    blocking: bool


class IngestedSubmission(BaseModel):
    schema_version: str = SCHEMA_VERSION
    source_file: str
    source_row: int  # provenance only; not part of the identity key

    submission_key: str
    student_id: str
    student_name: str
    team_name: str
    ps_id: str
    ps_name: str
    submission_name: str
    assignment_number: int | None

    raw_link_cell: str
    links: list[LinkRecord]
    primary_platform: str | None

    non_text_id_cells: list[str]
    validation_issues: list[ValidationIssueRecord]
    is_usable: bool  # false if any blocking validation issue is present

    ingested_at: str

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).isoformat()


class RunSummary(BaseModel):
    schema_version: str = SCHEMA_VERSION
    run_id: str
    source_file: str
    started_at: str
    finished_at: str
    total_rows: int
    usable_rows: int
    blocked_rows: int
    duplicate_submission_keys: int
    platform_distribution: dict[str, int]
    issue_code_counts: dict[str, int]
