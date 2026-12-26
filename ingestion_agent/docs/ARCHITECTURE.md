# Submission Ingestion & Preprocessing Agent — Architecture

Standalone Python backend. No import of, or runtime dependency on, the existing
AI Evaluation Engine. That engine's code was only read (see
`PROJECT_ROOT/../pdf/TF_Ai-evaluation` and the copy under `Evaluation Engine/`)
to understand its eventual input expectations; nothing here was copied from it,
and none of its files were modified.

## Why standalone

The eventual evaluation engine is not the only possible consumer, and its current
implementation (Google-Drive-only fetching, PDF-only, bytes-not-text evaluation
input) is an implementation detail of one version of it, not a contract to build
this agent around. This agent owns its own schema, versioned (`schema_version`
field on every output record, currently `ingestion.v1`), so the integration
adapter — written later, once both sides are stable — can translate without this
agent having to change shape every time the engine does.

## Stage 1 scope (this delivery)

Excel ingestion -> column identification -> input validation -> submission
identity -> link extraction -> platform classification. No network calls, no
downloading, no PDF conversion, no text extraction, no evaluation-package
assembly, no paid API calls. Those are later stages, built once Stage 1 is
confirmed correct.

## Modules (`src/ingestion_agent/`)

- `settings.py` — env-driven config (source workbook path, output dir, state dir,
  own-platform hostname). `.env.example` documents every variable.
- `columns.py` — the real header names on this platform's export, and which ones
  are required. Plain data facts, not derived from any other project's code.
- `excel_reader.py` — opens the workbook, locates the header row by its anchor
  column (`Student Name`) rather than requiring an exact column order, and reads
  every row to text. Flags cells in `ID_COLUMNS` (`Student Unique id`,
  `Problem Statement Id`) that Excel stored as a number rather than text.
- `identity.py` — `normalize()` (whitespace/case folding for matching only),
  `parse_assignment_number()` (parses "Submission N" / "Session N" / the
  unnumbered intro name), and `submission_key()` — a stable digest of
  normalized `(team, ps_id, ps_name, student_id, assignment_number)`.
- `links.py` — URL extraction (handles two URLs concatenated without a
  separator) and host/path-pattern platform classification: `google_drive`,
  `google_docs`, `google_sheets`, `google_slides`, `onedrive`, `github`,
  `canva`, `gemini_share`, `link_shortener`, `platform_self`, `other`. When a
  cell has multiple URLs, exactly one is marked primary by a fixed priority
  order (a real document host beats a shortener or a self-referential link).
- `validation.py` — per-row issues, split into *blocking* (missing a required
  field, or a non-empty link cell with no extractable URL — the row cannot be
  carried forward) and *informational* (multiple URLs in one cell, a link
  pointing back at the platform's own site, an unparseable assignment number,
  a duplicate submission key elsewhere in the sheet).
- `records.py` — the versioned output contract: `IngestedSubmission` and
  `RunSummary` (pydantic models; see `docs/OUTPUT_CONTRACT.md`).
- `store.py` — a small sqlite table (`ingested_submissions`, keyed by
  `(run_id, submission_key)`) recording that a submission was ingested in a
  given run. Groundwork for the resumability stage, not resumability itself.
- `pipeline.py` — orchestrates the above into one Stage 1 run; writes a JSONL
  file (one `IngestedSubmission` per line) and a `RunSummary` JSON per run.
- `cli.py` — `python -m ingestion_agent.cli run [--source PATH]`.

## Verified against the real data

Running Stage 1 against the real `APPROVED ASS.xlsx` (1,058 rows, no network
calls — pure parsing/validation/classification, so safe to run in full):

- `total_rows=1058`, `usable_rows=1058`, `blocked_rows=0`
- `duplicate_submission_keys=0`
- `platform_distribution`: `google_drive` 963, `google_docs` 52,
  `google_slides` 27, `link_shortener` 6, `onedrive` 5, `canva` 2,
  `github` 1, `gemini_share` 1, `platform_self` 1
- `issue_code_counts`: `LINK_POINTS_TO_PLATFORM_ITSELF` 1 (one row's link is the
  platform's own login page, not a real submission), `MULTIPLE_URLS_IN_LINK_CELL` 1

This independently confirms (not merely trusts) the prior `Day_1_Dataset_Validation.xlsx`
finding of 0 duplicate submission keys, under this agent's own key definition.

This run's artifacts are in `data/output/stage1_<run_id>.jsonl` and
`stage1_<run_id>_summary.json`; the sqlite state is in `data/state/ingestion.db`.
No downstream stage (access checking, downloading, evaluation) has touched any
of the 1,058 submissions.

## Stage 2 scope (this delivery)

Link accessibility and permission checking - determining, for each
submission's primary link, whether it is actually reachable and by what
mechanism, *without* downloading the document or converting anything. Full
detail in `docs/STAGE_2_ACCESS_CHECK_REPORT.md`; summary here.

New modules under `src/ingestion_agent/`:

- `access/http_utils.py` — the one safe HTTP primitive (`probe()`) every
  adapter uses: manual redirect-following with a per-hop SSRF guard (rejects
  private/loopback/link-local/reserved addresses, including mid-redirect),
  bounded body reads (≤8,192 bytes — never a full file), retry-with-backoff
  limited to transient failures (connection errors, timeouts, 429/5xx), a
  fixed redirect-count cap. The `transport` parameter is what makes every
  adapter unit-testable without a network call.
- `access/common.py` — case-insensitive header lookup (`get_header` — Google
  sends lowercase headers; a plain dict `.get("Content-Type")` silently
  misses them), URL normalization, and the status-mapping/error-mapping logic
  shared across adapters.
- `access/{google,github,onedrive,canva,gemini_share,shortener,direct}_adapter.py`
  — one module per platform family. A link shortener is resolved through the
  same safe redirect-follower, then the resolved destination is
  re-classified (via Stage 1's `links.classify_url()`) and re-checked by
  whichever adapter actually matches it.
- `access/dispatch.py` — routes by platform; short-circuits a non-http(s)
  scheme and the known Stage-1-flagged platform-self link without any probe.
- `access_records.py` — the `access.v1` output contract (§ below and
  `docs/OUTPUT_CONTRACT.md`), joined to `ingestion.v1` by `submission_key` —
  Stage 1's schema is untouched.
- `access_store.py` — sqlite skip-state (`access_checks` table) so a repeat
  run doesn't re-check an already-checked submission unless `force=True`.
- `access_pipeline.py` — batching, bounded concurrency
  (`ThreadPoolExecutor`), and fault isolation: one adapter exception is
  caught per submission and recorded as `ACCESS_CHECK_FAILED`, never aborts
  the batch.
- `cli.py` gained `access-check --ingestion-jsonl PATH [--batch-size N] [--force]`.

**Verified**: 59 new tests (94 total with Stage 1), all offline — a
`conftest.py` fixture stubs DNS resolution so even "mocked" tests never
resolve a real hostname, and every HTTP response is scripted via a
`FakeTransport`. A real 5-record pilot against the actual dataset (one Drive,
one Docs, one OneDrive, one link shortener, the one known platform-self
anomaly) ran with zero crashes and caught one real bug (a case-sensitive
header lookup that silently missed Google's lowercase `location` header,
fixed as `http_utils.get_header`). Full evidence in
`docs/STAGE_2_ACCESS_CHECK_REPORT.md`.

**Deliberately not claimed**: OneDrive/SharePoint and Canva get only generic
reachability/redirect/content-type checks — true permission state needs
Microsoft Graph API / Canva Connect API (OAuth), neither implemented here;
gaps are reported as `MANUAL_REVIEW_REQUIRED`, never guessed at. Gemini Share
has no documented API at all. GitHub's unauthenticated API can't
disambiguate "private" from "doesn't exist." A shortener using a
client-side JS redirect (confirmed for real in the pilot) cannot be followed
by any static HTTP check.

**Not run**: only 5 of the 1,058 submissions were access-checked, by design —
the full run needs separate authorization.

## Stage 3 scope (this delivery)

Download the eligible (`ACCESSIBLE_PUBLIC`/`ACCESSIBLE_EXPORT_REQUIRED`)
submissions, detect their real file type from bytes, convert non-PDF formats
to PDF, validate the result. Full detail and pilot evidence in
`docs/STAGE_3_PILOT_REPORT.md`; summary here.

New modules under `src/ingestion_agent/`:

- `download/http_download.py` — full-file download (Stage 2's own transport
  is hard-capped to an 8KB prefix by design and unusable here). Reuses
  Stage 2's `validate_url` SSRF guard via import, not reimplementation;
  retries transient failures with backoff; a 60MB bound reports
  `FileTooLarge` rather than silently truncating.
- `download/file_signatures.py` — magic-byte file-type detection, never
  trusting a URL/extension/Content-Type: PDF, DOCX/PPTX/XLSX (via the zip's
  internal folder layout), legacy OLE compound (.doc/.ppt/.xls, not
  disambiguated further), PNG/JPEG/GIF/BMP/WEBP, heuristic HTML/TXT.
- `download/pdf_conversion.py` — PyMuPDF handles image (PNG/JPEG/GIF,
  verified) and text conversion natively; Office formats go through
  LibreOffice via subprocess, detected at runtime and reported
  `NO_CONVERTER_AVAILABLE` with install instructions when absent — never
  silently skipped.
- `download/pdf_validation.py` — the five mandated checks: non-zero size,
  `%PDF-` magic bytes, PyMuPDF opens it, ≥1 page, no parser error.
- `download_records.py` — the `download.v1` output contract, joined to
  `ingestion.v1`/`access.v1` by `submission_key`; paths only, no binary PDF
  bytes in the JSON.
- `download_store.py` — `downloads.db`, same pattern as Stage 1/2's state
  files: duplicate protection and resume-after-interruption.
- `download_settings.py` — reuses Stage 1's `load_settings()` read-only
  (zero edits to `settings.py`), layers Stage-3-only config on top.
- `download_pipeline.py` — joins Stage 1 identity with Stage 2's
  `access.db`; hard-refuses anything not already eligible, both at
  selection time and defensively inside the per-submission worker (so a
  `MANUAL_REVIEW_REQUIRED`/`LOGIN_REQUIRED`/`RESTRICTED` record is never
  even network-requested); bounded concurrency; one failure never aborts
  the batch.
- `cli.py` gained `download --ingestion-jsonl PATH [--batch-size N] [--force]`
  (additive only).
- `pdf_retrieval.py` — the retrieval seam: `get_pdf_bytes(submission_key)`.
  A future evaluation engine (or anything else) calls this one function and
  needs to know nothing about Drive, Docs/Slides export, LibreOffice, or how
  the PDF was produced - only the `submission_key`. Reads `downloads.db`'s
  authoritative latest-result-per-submission state; raises `PdfNotAvailable`
  (never returns empty/partial bytes) if the submission was never
  processed, never reached `VALIDATION_VALID`, or its recorded file is
  missing from disk. Also exposes `get_pdf_record()` (full metadata) and
  `is_pdf_available()` (a non-raising check) for a caller doing its own
  batch planning. Does not evaluate anything and does not know the existing
  evaluation engine exists.

**A real bug found and fixed in the pilot**: Stage 2's cached `resolved_url`
for a Docs/Slides export is a short-lived *signed* link that can expire
between Stage 2 and Stage 3 running - confirmed directly (it had expired by
pilot time, degrading the download to an HTML page). Fixed by re-deriving
the stable `docs.google.com/.../export?format=...` endpoint fresh from the
file id in `original_url` for `docs_export_pdf`/`slides_export_pdf`/
`sheets_export_xlsx` only (Drive's `resolved_url` doesn't have this problem -
verified). Full suite: 156/156 passing after the fix.

**Verified, then completed at full scale**: 57 new tests at the pilot (163
total by the end, after the retrieval interface below), fully offline.
Starting from a 20-record pilot (all already-PDF - LibreOffice's real
conversion path untested against real data at that point), progressive
batches (30, 100, 300, 300, 201) processed the entire eligible pool.
**Final result: all 951/951 eligible submissions processed, 100% download
success, 100% validation success.** The dataset turned out to be almost
entirely PDF already - only one non-PDF file exists anywhere in it (a PPTX
at row 358, found in the fifth batch), and it converted via LibreOffice and
validated successfully, the first real (non-synthetic) confirmation that
path works. Full detail in `docs/STAGE_3_PILOT_REPORT.md`.

`pdf_retrieval.py`'s `get_pdf_bytes()` was verified against **all 951**
processed submissions, not a sample - every one returns real, validated
`%PDF-` bytes for its own `submission_key`.

**Stage 3 is complete.** Zero eligible submissions remain unprocessed.

## Deliberately not built yet

Text extraction, standardized evaluation packages, and the evaluation-engine
adapter. These come after Stage 3 is reviewed at full scale.

## Binding acceptance criterion: no submission reaches evaluation without a verified PDF

Mandatory for the whole engine, recorded here ahead of building the stages that
enforce it so the Conversion stage is designed and judged against it directly,
not discovered after the fact.

1. **Access Checking** confirms a link is actually reachable before anything is
   downloaded.
2. **Document Download** fetches raw bytes only once access is confirmed OK.
3. **PDF Conversion** sniffs the real byte-level file kind (not the URL-pattern
   guess Stage 1 records — that is a hint, never a guarantee). Anything that
   is not already a PDF is converted — docx/pptx/xlsx, legacy `.doc`/`.ppt`,
   images — never silently skipped as "unsupported."
4. A **mandatory verification gate** runs on the resulting bytes before any
   hand-off: the `%PDF-` magic bytes must be present *and* the bytes must
   actually parse (opens cleanly, ≥1 page). Only bytes that pass this gate are
   marked verified; nothing unverified is ever forwarded.
5. Only verified bytes are returned from the integration adapter as
   `FetchResult(status=OK, content_type="application/pdf", data=verified_bytes)`
   — the exact shape the existing engine's `evaluate_row()` / `evaluate_pdf()`
   already expects, so it is attached to the Gemini call directly, with no
   intermediate re-encoding.
6. A submission that fails conversion or fails verification is excluded
   outright, with the reason recorded — never passed through, never retried
   silently as something it isn't.

This is reinforced by a second, independent backstop already present in the
existing engine: it calls `sniff_kind()` itself and hard-requires exactly
`"pdf"` before it will call Gemini at all. Even if this agent's own
verification gate had a bug, the engine's own check still blocks a non-PDF
from reaching evaluation.

Status: steps 1-4 now exist as of Stage 3, above - Access Checking (Stage 2),
Document Download, PDF Conversion, and the verification gate
(`download/pdf_validation.py`, the same five checks this criterion lists)
are all implemented and pilot-verified at small scale (20 submissions).
Step 3's conversion coverage is honest about its real gap: Office-format
conversion (docx/pptx/xlsx/doc/ppt/xls) depends on LibreOffice, which is
not installed in this environment, so that path is tested only against a
mocked subprocess, not a real conversion, and reports
`NO_CONVERTER_AVAILABLE` rather than pretending otherwise. Step 5 (handing
verified bytes to the existing engine's `fetcher` seam) and step 6
(excluding failures outright) are implemented structurally
(`download.v1`'s `validation_status`/`final_pdf_path` already distinguish a
verified PDF from everything else) but the actual adapter to the existing
engine has not been built yet - that is still a later integration step, not
part of Stage 3.
