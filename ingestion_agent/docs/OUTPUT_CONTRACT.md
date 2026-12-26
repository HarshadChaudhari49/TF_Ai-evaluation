# Stage 1 output contract — `ingestion.v1`

Versioned independently of any downstream consumer. Every record and every run
summary carries `schema_version`, so a later adapter can detect which shape
it's reading.

## `IngestedSubmission` (one JSON object per line in `stage1_<run_id>.jsonl`)

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | str | `"ingestion.v1"` |
| `source_file` | str | Absolute path of the workbook this record came from |
| `source_row` | int | 1-based Excel row — provenance only, not part of identity |
| `submission_key` | str | Stable 16-char digest: `sha1(team, ps_id, ps_name, student_id, assignment_number)[:16]` |
| `student_id` / `student_name` / `team_name` / `ps_id` / `ps_name` / `submission_name` | str | Verbatim text from the workbook |
| `assignment_number` | int \| null | Parsed from `submission_name`; null if unparseable |
| `raw_link_cell` | str | The untouched `Submitted Github Link` cell text |
| `links` | list of `{url, platform, is_primary}` | Every URL found in the cell; exactly one `is_primary: true` when the list is non-empty |
| `primary_platform` | str \| null | `links[primary].platform`, or null if no URL was found |
| `non_text_id_cells` | list[str] | Which of `student_id`/`ps_id` Excel stored as a number, not text (fidelity risk, not necessarily an error) |
| `validation_issues` | list of `{code, field, blocking, detail}` | See codes below |
| `is_usable` | bool | `false` iff any issue in the list is `blocking` |
| `ingested_at` | str | ISO-8601 UTC timestamp |

### Platform values

`google_drive`, `google_docs`, `google_sheets`, `google_slides`, `onedrive`,
`github`, `canva`, `gemini_share`, `link_shortener`, `platform_self`, `other`.

`link_shortener` and `other` mean the real destination is not yet known — that
is the Access Checking stage's job, not Stage 1's.

### Validation issue codes

| Code | Blocking? | Meaning |
|---|---|---|
| `MISSING_REQUIRED_FIELD` | yes | One of the required columns is empty on this row |
| `NO_URL_IN_LINK_CELL` | yes | Link cell has text but no `http(s)` URL could be extracted |
| `MULTIPLE_URLS_IN_LINK_CELL` | no | More than one URL in the cell; primary chosen by platform priority |
| `LINK_POINTS_TO_PLATFORM_ITSELF` | no | The primary link's host is the platform's own site, not a document |
| `UNPARSEABLE_ASSIGNMENT_NUMBER` | no | Could not infer an assignment number from `submission_name` |
| `DUPLICATE_SUBMISSION_KEY` | no | Another row in the same sheet has the same `submission_key` |

## `RunSummary` (`stage1_<run_id>_summary.json`)

`run_id`, `source_file`, `started_at`, `finished_at`, `total_rows`,
`usable_rows`, `blocked_rows`, `duplicate_submission_keys`,
`platform_distribution` (dict), `issue_code_counts` (dict).

## Stage 2 output contract — `access.v1`

A separate, independently versioned schema (`src/ingestion_agent/access_records.py`),
joined to `ingestion.v1` by `submission_key` rather than merged into it — Stage 1's
format does not change when Stage 2 is added, removed, or re-versioned.

### `AccessCheckRecord` (one JSON object per line in `stage2_<run_id>.jsonl`)

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | str | `"access.v1"` |
| `submission_key` | str | Joins back to the `ingestion.v1` record this link came from |
| `source_row` | int | Provenance only, copied from Stage 1 |
| `original_url` | str | The link exactly as submitted |
| `normalized_url` | str | Lower-cased scheme/host, fragment dropped; otherwise untouched |
| `platform` | str | Stage 1's taxonomy, possibly refined (e.g. a shortener that resolved to Drive reports `google_drive`, not `link_shortener`) |
| `access_status` | str | One of the 10 statuses below |
| `http_status` | int \| null | The final HTTP status reached, if any |
| `authentication_required` | bool | True for `LOGIN_REQUIRED`/`RESTRICTED` results that showed a clear sign-in signal |
| `download_method` | str \| null | e.g. `drive_uc_export`, `docs_export_pdf`, `slides_export_pdf`, `sheets_export_xlsx`, `github_raw`, `github_api_repo`, `direct_http`; null when not accessible or not yet determined |
| `resolved_url` | str \| null | Where the link actually led, if different from `original_url` (export endpoint, redirect target, shortener destination) |
| `checked_at` | str | ISO-8601 UTC timestamp |
| `error_code` / `error_detail` | str \| null | Machine code + human detail when not a clean success |

### Access-status values

`ACCESSIBLE_PUBLIC`, `ACCESSIBLE_EXPORT_REQUIRED`, `RESTRICTED`,
`LOGIN_REQUIRED`, `INVALID_URL`, `NOT_FOUND`, `UNSUPPORTED_PLATFORM`,
`TEMPORARILY_UNAVAILABLE`, `ACCESS_CHECK_FAILED`, `MANUAL_REVIEW_REQUIRED`.
Full definitions and the real-data evidence behind each are in
`docs/STAGE_2_ACCESS_CHECK_REPORT.md`.

### `AccessRunSummary` (`stage2_<run_id>_summary.json`)

`run_id`, `source_ingestion_run`, `started_at`, `finished_at`,
`total_submissions_considered`, `eligible_for_checking`, `checked`,
`skipped_already_checked`, `failed_unexpectedly`, `status_counts` (dict),
`platform_counts` (dict), `authentication_required_count`.

## Stage 3 output contract — `download.v1`

A third, independently versioned schema (`src/ingestion_agent/download_records.py`),
joined to `ingestion.v1` and `access.v1` by `submission_key`. No binary PDF
bytes are ever embedded here - every file reference is a path on disk.

### `DownloadRecord` (one JSON object per line in `stage3_<run_id>.jsonl`)

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | str | `"download.v1"` |
| `submission_key` / `source_row` | str / int | Join key + provenance, from Stage 1 |
| `student_id` / `student_name` / `team_name` / `ps_id` / `ps_name` | str | Verbatim from Stage 1, untouched |
| `original_url` / `resolved_url` / `download_method` | str / str\|null / str\|null | From Stage 2's `access.v1` record |
| `original_filename` | str\|null | From the response's `Content-Disposition`, or a synthesized `<submission_key>.<ext>` |
| `detected_file_type` | str\|null | From magic bytes only (`file_signatures.py`) - never the claimed extension/Content-Type |
| `declared_content_type` | str\|null | The server's own Content-Type header, kept for audit only, never trusted for the decision above |
| `original_file_path` | str\|null | `data/downloads/<submission_key>/original.<ext>` - the exact downloaded bytes, never modified |
| `converted_pdf_path` | str\|null | `.../converted.pdf`, only present if conversion actually ran and produced bytes |
| `final_pdf_path` | str\|null | `.../final.pdf` - the canonical, *validated* PDF; absent if nothing valid was produced |
| `file_size_bytes` / `pdf_page_count` | int\|null | Of the downloaded file / the final PDF |
| `download_status` | str | `SUCCESS`, `FAILED`, `SKIPPED_NOT_ELIGIBLE` |
| `conversion_status` | str | `NOT_NEEDED`, `SUCCESS`, `FAILED`, `UNSUPPORTED_FORMAT`, `NO_CONVERTER_AVAILABLE`, `SKIPPED_DOWNLOAD_FAILED` |
| `validation_status` | str | `VALID`, `INVALID_EMPTY_FILE`, `INVALID_MAGIC_BYTES`, `INVALID_UNPARSEABLE`, `INVALID_ZERO_PAGES`, `NOT_ATTEMPTED` |
| `download_started_at` / `download_finished_at` / `conversion_started_at` / `conversion_finished_at` | str\|null | ISO-8601 UTC |
| `error_code` / `error_detail` | str\|null | Set from whichever stage (conversion or validation) actually had a problem; both null on a clean success |

### `DownloadRunSummary` (`stage3_<run_id>_summary.json`)

`run_id`, `source_access_db`, `started_at`, `finished_at`,
`total_submissions_considered`, `eligible_for_download`, `checked`,
`skipped_already_checked`, `failed_unexpectedly`,
`download_status_counts`/`conversion_status_counts`/`validation_status_counts`/
`file_type_counts` (dicts), `total_retries`, `total_bytes_downloaded`.

Eligibility is hard-gated: only `ingestion.v1`+`access.v1` pairs where
`access_status` is `ACCESSIBLE_PUBLIC` or `ACCESSIBLE_EXPORT_REQUIRED` are
ever downloaded - `MANUAL_REVIEW_REQUIRED`/`LOGIN_REQUIRED`/`RESTRICTED`
records never reach even a network call.

## Integration posture

This contract is NOT assumed to match the existing evaluation engine's input
(it doesn't — that engine wants raw PDF bytes via an injectable `fetcher`
callable, not JSON; see the integration note shared separately). A dedicated
adapter will translate `IngestedSubmission` (plus the bytes produced by later
stages) into whatever that engine's entry point needs, once this contract and
that integration approach are both approved. Nothing here is built to satisfy
that engine's current shape by accident. `download.v1`'s `final_pdf_path` +
`validation_status == VALID` is exactly the "verified PDF" the adapter would
read bytes from.
