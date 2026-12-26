# Integration: ingestion agent + evaluation engine

## What is in the repo

| Folder | What it is | Talks to |
|---|---|---|
| `src/tf_eval/` | The evaluation engine: rubrics, prompts, Gemini call, checks, reports | nothing else |
| `ingestion_agent/` | Gets the submission file: checks the link, downloads it, converts Word, PowerPoint, Docs and Slides to PDF, validates the PDF | nothing else |
| `integration/` | The only code that knows both. Turns the ingestion agent's PDFs into what the engine's `fetcher` expects. Also an optional second AI provider and a model comparison runner | both |

Neither the engine nor the ingestion agent imports `integration/`. The engine has two hooks in `tf_eval/cli.py`
(`fetcher_override`, `evaluator_override`) that `integration/cli.py` fills in. Without it, `python -m tf_eval` behaves as before.

## How a submission flows

```
Excel row -> engine builds the submission key and takes the first link
          -> fetcher(link): look up the link in the ingestion agent's downloads.db -> validated PDF bytes
          -> (link unknown to the ingestion agent: fall back to the engine's own public Drive fetch)
          -> prompt + rubric + PS description + PDF -> Gemini -> checks -> cache -> Excel report
```

The two sides give the same submission key and the same link for all 1,058 rows of the real workbook (checked).

## Setup

```powershell
.\.venv\Scripts\pip install -e ".[dev,ai,pdf,bank,openai]" -e ".\ingestion_agent[dev]"
```

`ingestion_agent/.env` (copy from `.env.example`) must point at the ingestion agent's data:
```
INGESTION_STATE_DIR=<folder that contains downloads.db>
INGESTION_DOWNLOAD_DIR=<folder with the downloaded PDFs>
```
These files are student data. They are ignored by git and must stay out of it.

## Run

```powershell
# engine on its own (public Drive links only)
.\.venv\Scripts\python.exe -m tf_eval evaluate --assignment 1 --n 20

# engine using the ingestion agent's PDFs (Drive, Docs, Slides, Word, PowerPoint, ...)
.\.venv\Scripts\python.exe -m integration.cli evaluate --assignment 1 --n 20

# second provider (optional, needs OPENAI_API_KEY)
$env:AI_PROVIDER = "openai"
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests          # engine + integration (104)
cd ingestion_agent; ..\.venv\Scripts\python.exe -m pytest -q   # ingestion agent
```

## What is not here yet

- The ingestion agent's real downloads and databases. Either get them from whoever ran Stages 2 and 3, or run those stages here
  (`python -m ingestion_agent.cli access-check ...` then `download ...`). Both make real network requests.
- LibreOffice, needed to convert uploaded Word or PowerPoint files (not needed for Google Docs/Slides export).
- 107 of 1,058 submissions had no valid PDF in the teammate's run (restricted or unsupported links).
- A single database for everything. The ingestion agent keeps three small SQLite files of its own; the planned results database
  will read from them.
