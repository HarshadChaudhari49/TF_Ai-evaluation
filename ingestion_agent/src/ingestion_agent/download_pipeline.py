"""Stage 3 orchestration: download -> detect file type -> convert to PDF if
needed -> validate the result. Joins Stage 1's `IngestedSubmission` (for
identity) with Stage 2's `access.db` (for `access_status`/`resolved_url`/
`download_method`) by `submission_key` - neither Stage 1's nor Stage 2's
output is written to.

Hard-refuses anything not already ACCESSIBLE_PUBLIC or
ACCESSIBLE_EXPORT_REQUIRED, even defensively inside the per-submission
worker (not just at batch-selection time), per the explicit requirement to
never attempt a MANUAL_REVIEW_REQUIRED/LOGIN_REQUIRED/RESTRICTED resource.
Fault-isolated and resumable, the same pattern as Stage 2's pipeline.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .access.http_utils import get_header
from .download import file_signatures, http_download, pdf_conversion, pdf_validation
from .download_records import (
    CONVERSION_NOT_NEEDED, CONVERSION_SKIPPED_DOWNLOAD_FAILED, CONVERSION_SUCCESS, DOWNLOAD_FAILED,
    DOWNLOAD_SKIPPED_NOT_ELIGIBLE, DOWNLOAD_SUCCESS, VALIDATION_NOT_ATTEMPTED, DownloadRecord, DownloadRunSummary,
)
from .download_settings import DownloadSettings
from .download_store import DownloadStore
from .records import IngestedSubmission

ELIGIBLE_STATUSES = frozenset({"ACCESSIBLE_PUBLIC", "ACCESSIBLE_EXPORT_REQUIRED"})
DEFAULT_MAX_CONCURRENCY = 5  # lower than Stage 2's: these are real downloads, not 8KB probes

_EXT_BY_TYPE = {
    file_signatures.PDF: ".pdf", file_signatures.DOCX: ".docx", file_signatures.PPTX: ".pptx",
    file_signatures.XLSX: ".xlsx", file_signatures.OLE_COMPOUND: ".doc", file_signatures.ZIP_UNKNOWN: ".zip",
    file_signatures.PNG: ".png", file_signatures.JPEG: ".jpg", file_signatures.GIF: ".gif",
    file_signatures.BMP: ".bmp", file_signatures.WEBP: ".webp", file_signatures.HTML: ".html",
    file_signatures.TXT: ".txt", file_signatures.UNKNOWN: ".bin", file_signatures.EMPTY: ".bin",
}

_CONTENT_DISPOSITION_FILENAME = re.compile(r'filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?', re.IGNORECASE)

# Confirmed in the Stage 3 pilot: Stage 2's cached `resolved_url` for a Google-
# native Docs/Slides/Sheets export is a short-lived SIGNED link (an embedded
# timestamp + token) that had already expired by the time Stage 3 ran hours
# later, silently degrading the download to an HTML page instead of a PDF.
# The stable docs.google.com/.../export?format=... endpoint, re-derived here
# from the file id in `original_url`, does not expire the same way - verified
# fresh against the real file that failed. Drive's resolved_url does not have
# this problem (verified: all 18 Drive downloads in the pilot succeeded using
# the cached URL as-is), so only Docs/Slides/Sheets re-derive.
_DOC_ID_FROM_URL = re.compile(r"docs\.google\.com/(document|presentation|spreadsheets)/d/([\w-]{10,})")
_EXPORT_FORMAT_BY_KIND = {"document": "pdf", "presentation": "pdf", "spreadsheets": "xlsx"}
_REDERIVE_EXPORT_METHODS = frozenset({"docs_export_pdf", "slides_export_pdf", "sheets_export_xlsx"})


def _effective_download_url(access: dict) -> str:
    if access.get("download_method") in _REDERIVE_EXPORT_METHODS:
        m = _DOC_ID_FROM_URL.search(access["original_url"])
        if m:
            kind, file_id = m.groups()
            fmt = _EXPORT_FORMAT_BY_KIND.get(kind, "pdf")
            return f"https://docs.google.com/{kind}/d/{file_id}/export?format={fmt}"
    return access.get("resolved_url") or access["original_url"]


def load_access_records(state_dir: Path) -> dict[str, dict]:
    """submission_key -> the latest access.v1 record (parsed from access.db)."""
    conn = sqlite3.connect(state_dir / "access.db")
    try:
        rows = conn.execute("SELECT submission_key, record_json FROM access_checks").fetchall()
    finally:
        conn.close()
    return {key: json.loads(rj) for key, rj in rows}


def select_eligible(
    submissions: list[IngestedSubmission], access_by_key: dict[str, dict],
) -> list[tuple[IngestedSubmission, dict]]:
    out = []
    for s in submissions:
        access = access_by_key.get(s.submission_key)
        if access is not None and access["access_status"] in ELIGIBLE_STATUSES:
            out.append((s, access))
    return out


def select_batch(
    eligible: list[tuple[IngestedSubmission, dict]], batch_size: int | None, store: DownloadStore, force: bool,
) -> tuple[list[tuple[IngestedSubmission, dict]], int]:
    if force:
        pending = eligible
        skipped = 0
    else:
        pending = [pair for pair in eligible if not store.already_processed(pair[0].submission_key)]
        skipped = len(eligible) - len(pending)
    batch = pending if batch_size is None else pending[:batch_size]
    return batch, skipped


def _filename_from_headers(headers: dict[str, str]) -> str | None:
    disposition = get_header(headers, "Content-Disposition")
    if not disposition:
        return None
    m = _CONTENT_DISPOSITION_FILENAME.search(disposition)
    return m.group(1).strip() if m else None


def _process_one(
    submission: IngestedSubmission, access: dict, settings: DownloadSettings,
) -> DownloadRecord:
    base = dict(
        submission_key=submission.submission_key, source_row=submission.source_row,
        student_id=submission.student_id, student_name=submission.student_name,
        team_name=submission.team_name, ps_id=submission.ps_id, ps_name=submission.ps_name,
        original_url=access["original_url"], resolved_url=access.get("resolved_url"),
        download_method=access.get("download_method"),
    )

    access_status = access.get("access_status")
    if access_status not in ELIGIBLE_STATUSES:
        return DownloadRecord(
            **base, original_filename=None, detected_file_type=None, declared_content_type=None,
            original_file_path=None, converted_pdf_path=None, final_pdf_path=None,
            file_size_bytes=None, pdf_page_count=None, download_status=DOWNLOAD_SKIPPED_NOT_ELIGIBLE,
            conversion_status=CONVERSION_SKIPPED_DOWNLOAD_FAILED, validation_status=VALIDATION_NOT_ATTEMPTED,
            download_started_at=None, download_finished_at=None, conversion_started_at=None,
            conversion_finished_at=None, error_code="NOT_ELIGIBLE",
            error_detail=f"access_status={access_status!r} is not eligible for download; refused without any network call",
        )

    url = _effective_download_url(access)
    download_started = DownloadRecord.now()
    result = http_download.download(url, max_bytes=settings.max_download_bytes)
    download_finished = DownloadRecord.now()

    if not result.ok:
        return DownloadRecord(
            **base, original_filename=None, detected_file_type=None, declared_content_type=None,
            original_file_path=None, converted_pdf_path=None, final_pdf_path=None,
            file_size_bytes=None, pdf_page_count=None, download_status=DOWNLOAD_FAILED,
            conversion_status=CONVERSION_SKIPPED_DOWNLOAD_FAILED, validation_status=VALIDATION_NOT_ATTEMPTED,
            download_started_at=download_started, download_finished_at=download_finished,
            conversion_started_at=None, conversion_finished_at=None,
            error_code=result.error, error_detail=result.error_detail,
        )

    data = result.data
    detected = file_signatures.detect(data)
    declared_ctype = get_header(result.headers, "Content-Type") or None
    filename = _filename_from_headers(result.headers) or f"{submission.submission_key}{_EXT_BY_TYPE.get(detected.file_type, '.bin')}"

    sub_dir = settings.download_dir / submission.submission_key
    sub_dir.mkdir(parents=True, exist_ok=True)
    original_path = sub_dir / f"original{_EXT_BY_TYPE.get(detected.file_type, '.bin')}"
    original_path.write_bytes(data)

    conversion_started = DownloadRecord.now()
    conv = pdf_conversion.convert(data, detected.file_type, libreoffice_path=settings.libreoffice_path)
    conversion_finished = DownloadRecord.now()

    converted_path: Path | None = None
    final_bytes: bytes | None = None
    if conv.status == CONVERSION_NOT_NEEDED:
        final_bytes = data
    elif conv.pdf_bytes is not None:
        converted_path = sub_dir / "converted.pdf"
        converted_path.write_bytes(conv.pdf_bytes)
        final_bytes = conv.pdf_bytes

    validation_status = VALIDATION_NOT_ATTEMPTED
    page_count = None
    final_path: Path | None = None
    validation_error_detail: str | None = None
    if final_bytes is not None:
        v = pdf_validation.validate(final_bytes)
        validation_status = v.status
        page_count = v.page_count
        validation_error_detail = v.error_detail or None
        if v.is_valid:
            final_path = sub_dir / "final.pdf"
            final_path.write_bytes(final_bytes)

    # Report whichever stage actually has a problem; a clean run has neither.
    if conv.status not in (CONVERSION_NOT_NEEDED, CONVERSION_SUCCESS):
        error_code, error_detail = conv.status, conv.error_detail or None
    elif validation_status != "VALID" and validation_status != VALIDATION_NOT_ATTEMPTED:
        error_code, error_detail = validation_status, validation_error_detail
    else:
        error_code, error_detail = None, None

    return DownloadRecord(
        **base, original_filename=filename, detected_file_type=detected.file_type,
        declared_content_type=declared_ctype, original_file_path=str(original_path),
        converted_pdf_path=str(converted_path) if converted_path else None,
        final_pdf_path=str(final_path) if final_path else None,
        file_size_bytes=len(data), pdf_page_count=page_count,
        download_status=DOWNLOAD_SUCCESS, conversion_status=conv.status, validation_status=validation_status,
        download_started_at=download_started, download_finished_at=download_finished,
        conversion_started_at=conversion_started, conversion_finished_at=conversion_finished,
        error_code=error_code, error_detail=error_detail,
    )


def run_stage3(
    settings: DownloadSettings, submissions: list[IngestedSubmission], access_by_key: dict[str, dict], *,
    batch_size: int | None = 20, max_concurrency: int = DEFAULT_MAX_CONCURRENCY, force: bool = False,
) -> tuple[DownloadRunSummary, list[DownloadRecord]]:
    run_id = uuid.uuid4().hex[:12]
    started_at = DownloadRecord.now()
    eligible = select_eligible(submissions, access_by_key)

    records: list[DownloadRecord] = []
    failed_unexpectedly = 0

    with DownloadStore(settings.state_dir / "downloads.db") as store:
        batch, skipped = select_batch(eligible, batch_size, store, force)
        if batch:
            with ThreadPoolExecutor(max_workers=max_concurrency) as pool:
                futures = []
                for submission, access in batch:
                    futures.append(pool.submit(_safe_process_one, submission, access, settings))
                for fut in as_completed(futures):
                    rec = fut.result()
                    records.append(rec)
                    if rec.error_code == "UNEXPECTED_EXCEPTION":
                        failed_unexpectedly += 1
                    store.record(run_id, rec.submission_key, rec.source_row, rec.download_status,
                                 rec.conversion_status, rec.validation_status, DownloadRecord.now(),
                                 rec.model_dump_json())

    settings.output_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = settings.output_dir / f"stage3_{run_id}.jsonl"
    records_sorted = sorted(records, key=lambda r: r.source_row)
    with jsonl_path.open("w", encoding="utf-8") as f:
        for rec in records_sorted:
            f.write(rec.model_dump_json() + "\n")

    summary = DownloadRunSummary(
        run_id=run_id, source_access_db=str(settings.state_dir / "access.db"), started_at=started_at,
        finished_at=DownloadRecord.now(), total_submissions_considered=len(submissions),
        eligible_for_download=len(eligible), checked=len(records), skipped_already_checked=skipped,
        failed_unexpectedly=failed_unexpectedly,
        download_status_counts=dict(Counter(r.download_status for r in records)),
        conversion_status_counts=dict(Counter(r.conversion_status for r in records)),
        validation_status_counts=dict(Counter(r.validation_status for r in records)),
        file_type_counts=dict(Counter(r.detected_file_type for r in records if r.detected_file_type)),
        total_retries=0,  # filled in by the caller script via its own CountingTransport, same pattern as Stage 2
        total_bytes_downloaded=sum(r.file_size_bytes or 0 for r in records),
    )
    summary_path = settings.output_dir / f"stage3_{run_id}_summary.json"
    summary_path.write_text(json.dumps(summary.model_dump(), indent=2), encoding="utf-8")

    return summary, records_sorted


def _safe_process_one(submission: IngestedSubmission, access: dict, settings: DownloadSettings) -> DownloadRecord:
    try:
        return _process_one(submission, access, settings)
    except Exception as e:  # a bug in download/detect/convert/validate must never take down the batch
        return DownloadRecord(
            submission_key=submission.submission_key, source_row=submission.source_row,
            student_id=submission.student_id, student_name=submission.student_name,
            team_name=submission.team_name, ps_id=submission.ps_id, ps_name=submission.ps_name,
            original_url=access.get("original_url", ""), resolved_url=access.get("resolved_url"),
            download_method=access.get("download_method"), original_filename=None, detected_file_type=None,
            declared_content_type=None, original_file_path=None, converted_pdf_path=None, final_pdf_path=None,
            file_size_bytes=None, pdf_page_count=None, download_status=DOWNLOAD_FAILED,
            conversion_status=CONVERSION_SKIPPED_DOWNLOAD_FAILED, validation_status=VALIDATION_NOT_ATTEMPTED,
            download_started_at=None, download_finished_at=None, conversion_started_at=None,
            conversion_finished_at=None, error_code="UNEXPECTED_EXCEPTION", error_detail=f"{type(e).__name__}: {e}",
        )
