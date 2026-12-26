# Submission Ingestion & Preprocessing Agent

Standalone, multi-stage pipeline. Independent of the existing AI Evaluation
Engine — no shared code, no runtime dependency on it.

- **Stage 1** (done): Excel ingestion, column identification, input
  validation, submission identity, link extraction, platform classification.
- **Stage 2** (done): link accessibility and permission checking — is each
  submission's link actually reachable, and by what mechanism, without
  downloading or converting anything.
- **Stage 3** (done, 951/951): download eligible submissions, detect their
  real file type from bytes, convert non-PDF formats to PDF, validate the
  result, and expose `get_pdf_bytes(submission_key)` for retrieval.

See `docs/ARCHITECTURE.md` for module layout and rationale,
`docs/OUTPUT_CONTRACT.md` for the exact versioned schemas each stage
produces, `docs/STAGE_2_ACCESS_CHECK_REPORT.md` / `docs/STAGE_3_PILOT_REPORT.md`
for each stage's test evidence and real-data pilot results, and
`docs/FILE_INVENTORY.md` for which workbook is real input vs. reference
material.

## Setup

```
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
```

Stage 3's Office-format conversion (DOCX/PPTX/XLSX/DOC/PPT/XLS → PDF) needs
LibreOffice installed separately (not bundled, not pip-installable):
download from https://www.libreoffice.org/download/, then either put
`soffice` on PATH or set the `INGESTION_LIBREOFFICE_PATH` env var to its
full path. Without it, those formats are detected correctly but reported
`NO_CONVERTER_AVAILABLE` rather than silently skipped.

## Run Stage 1

```
.venv\Scripts\python -m ingestion_agent.cli run
```

Reads `APPROVED ASS.xlsx` from the project root by default (override with
`--source PATH` or the `INGESTION_SOURCE_WORKBOOK` env var — see `.env.example`).
Writes `data/output/stage1_<run_id>.jsonl` + `..._summary.json`, and records
state in `data/state/ingestion.db`. No network calls.

## Run Stage 2

```
.venv\Scripts\python -m ingestion_agent.cli access-check --ingestion-jsonl data/output/stage1_<run_id>.jsonl
```

Checks the first 5 not-yet-checked, eligible submissions by default (pilot
batch size). `--batch-size 100|500|1000|0` (0 = unbounded) and `--force`
(re-check even what's already recorded) are available. All 1,058 submissions
have now been checked — see `docs/STAGE_2_ACCESS_CHECK_REPORT.md`. Writes
`data/output/stage2_<run_id>.jsonl` + `..._summary.json`; records state
in `data/state/access.db`. **Makes real network requests** (bounded,
SSRF-guarded, read-only accessibility checks — never a full download).

## Run Stage 3

```
.venv\Scripts\python -m ingestion_agent.cli download --ingestion-jsonl data/output/stage1_<run_id>.jsonl
```

Processes the first 20 not-yet-processed, eligible submissions by default
(pilot batch size) — only `ACCESSIBLE_PUBLIC`/`ACCESSIBLE_EXPORT_REQUIRED`
records from Stage 2's `access.db` are ever attempted. `--batch-size N` /
`--force` work the same as Stage 2. **All 951/951 eligible submissions have
now been processed** — see `docs/STAGE_3_PILOT_REPORT.md` for full results.
Writes `data/output/stage3_<run_id>.jsonl` + `..._summary.json`, the
downloaded/converted files under `data/downloads/<submission_key>/`, and
state in `data/state/downloads.db`. **Makes real network requests and real
local file I/O** (bounded downloads, SSRF-guarded, up to 60MB per file).

Once a submission has been processed, retrieve its validated PDF bytes by
`submission_key` alone — no knowledge of Drive/Docs/LibreOffice/conversion
needed:

```python
from ingestion_agent.pdf_retrieval import get_pdf_bytes
pdf_bytes = get_pdf_bytes(submission_key)  # raises PdfNotAvailable if not ready
```

## Tests

```
.venv\Scripts\python -m pytest
```

Fully offline — a `conftest.py` fixture stubs DNS resolution and every HTTP
response is scripted via a fake transport (Stage 3's LibreOffice calls are
mocked the same way), so no unit test makes a real network call or needs
LibreOffice installed. Stage 1 tests run against a small synthetic fixture
(`tests/conftest.py`); `tests/test_pipeline_real_workbook.py` is an
integration check against the real workbook that skips cleanly if it's
absent. Every stage's real-data pilot is a separate, explicit script
(`scripts/run_stage2_pilot.py`, `scripts/run_stage3_pilot.py`, etc.), not
part of this suite, since those do make live network calls by design.

## Not yet built

The adapter to the existing evaluation engine. Stage 3 is complete at full
scale (951/951); this is the only remaining planned follow-up, and it does
not evaluate anything itself — it would only translate `get_pdf_bytes()`'s
output into whatever shape the existing engine's own `fetcher` seam expects.
