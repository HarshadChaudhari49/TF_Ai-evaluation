"""The Stage 3 output contract: `download.v1`.

A separate, independently versioned schema from `ingestion.v1` and
`access.v1` - joined to both by `submission_key`, not merged into either.
Binary PDF bytes are never embedded here: every file reference is a path on
disk, by design (see Phase 2E in the Stage 3 brief).
"""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel

DOWNLOAD_SCHEMA_VERSION = "download.v1"

# download_status
DOWNLOAD_SUCCESS = "SUCCESS"
DOWNLOAD_FAILED = "FAILED"
DOWNLOAD_SKIPPED_NOT_ELIGIBLE = "SKIPPED_NOT_ELIGIBLE"

# conversion_status
CONVERSION_NOT_NEEDED = "NOT_NEEDED"
CONVERSION_SUCCESS = "SUCCESS"
CONVERSION_FAILED = "FAILED"
CONVERSION_UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
CONVERSION_NO_CONVERTER_AVAILABLE = "NO_CONVERTER_AVAILABLE"
CONVERSION_SKIPPED_DOWNLOAD_FAILED = "SKIPPED_DOWNLOAD_FAILED"

# validation_status
VALIDATION_VALID = "VALID"
VALIDATION_INVALID_EMPTY_FILE = "INVALID_EMPTY_FILE"
VALIDATION_INVALID_MAGIC_BYTES = "INVALID_MAGIC_BYTES"
VALIDATION_INVALID_UNPARSEABLE = "INVALID_UNPARSEABLE"
VALIDATION_INVALID_ZERO_PAGES = "INVALID_ZERO_PAGES"
VALIDATION_NOT_ATTEMPTED = "NOT_ATTEMPTED"


class DownloadRecord(BaseModel):
    schema_version: str = DOWNLOAD_SCHEMA_VERSION
    submission_key: str
    source_row: int
    student_id: str
    student_name: str
    team_name: str
    ps_id: str
    ps_name: str

    original_url: str
    resolved_url: str | None
    download_method: str | None

    original_filename: str | None
    detected_file_type: str | None
    declared_content_type: str | None

    original_file_path: str | None
    converted_pdf_path: str | None
    final_pdf_path: str | None

    file_size_bytes: int | None
    pdf_page_count: int | None

    download_status: str
    conversion_status: str
    validation_status: str

    download_started_at: str | None
    download_finished_at: str | None
    conversion_started_at: str | None
    conversion_finished_at: str | None

    error_code: str | None
    error_detail: str | None

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).isoformat()


class DownloadRunSummary(BaseModel):
    schema_version: str = DOWNLOAD_SCHEMA_VERSION
    run_id: str
    source_access_db: str | None
    started_at: str
    finished_at: str
    total_submissions_considered: int
    eligible_for_download: int
    checked: int
    skipped_already_checked: int
    failed_unexpectedly: int
    download_status_counts: dict[str, int]
    conversion_status_counts: dict[str, int]
    validation_status_counts: dict[str, int]
    file_type_counts: dict[str, int]
    total_retries: int
    total_bytes_downloaded: int
