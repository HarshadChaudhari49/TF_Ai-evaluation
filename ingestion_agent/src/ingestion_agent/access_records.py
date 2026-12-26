"""The Stage 2 output contract: `access.v1`.

A separate, independently versioned schema from Stage 1's `ingestion.v1` -
joined to it by `submission_key`, not merged into it. This keeps Stage 1's
output format stable and backward-compatible: nothing about it changes when
Stage 2 is added, removed, or re-versioned.
"""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel

ACCESS_SCHEMA_VERSION = "access.v1"


class AccessCheckRecord(BaseModel):
    schema_version: str = ACCESS_SCHEMA_VERSION
    submission_key: str  # joins back to the ingestion.v1 record this link came from
    source_row: int

    original_url: str
    normalized_url: str
    platform: str
    access_status: str
    http_status: int | None
    authentication_required: bool
    download_method: str | None
    resolved_url: str | None
    checked_at: str
    error_code: str | None
    error_detail: str | None

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).isoformat()


class AccessRunSummary(BaseModel):
    schema_version: str = ACCESS_SCHEMA_VERSION
    run_id: str
    source_ingestion_run: str | None
    started_at: str
    finished_at: str
    total_submissions_considered: int  # how many Stage 1 records were passed in
    eligible_for_checking: int  # of those, usable and with a primary link
    checked: int  # actually probed in this run
    skipped_already_checked: int  # eligible but already checked in a prior run (force=False)
    failed_unexpectedly: int  # adapter raised; caught and recorded as ACCESS_CHECK_FAILED
    status_counts: dict[str, int]
    platform_counts: dict[str, int]
    authentication_required_count: int
