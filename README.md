# TF AI Evaluation

AI-assisted evaluation of Design Thinking assignment submissions for TalentFarm AI.
Status: **scaffold only**. See [docs/DECISIONS.md](docs/DECISIONS.md) for agreed rules.

## Layout

| Path | What lives here |
|---|---|
| `src/tf_eval/` | The core Python package, one sub-package per pipeline stage (below). No web framework in here. |
| `config/rubrics/` | One JSON file per assignment rubric (questions, considerations, rating scale). |
| `config/prompts/` | Evaluation prompts, versioned. |
| `config/problem_statements/` | Problem Statement Bank export. |
| `data/input/` | The source Excel. **Git-ignored** (contains student emails and phones). |
| `data/temp/` | Temporary downloads. Deleted after successful processing. |
| `data/evidence/` | Retained extracted text and images. Git-ignored. |
| `data/output/` | Generated Excel files and the Central Evaluation Log. Git-ignored. |
| `data/logs/` | Run logs. Git-ignored. |
| `webapp/` | The local web interface (Flask). Only calls `tf_eval`; no evaluation logic of its own. |
| `tests/` | pytest tests, mirroring `src/tf_eval/`. |
| `scripts/` | Small one-off helper scripts (not part of the package). |
| `docs/` | Decisions, the blueprint, notes. |

## Pipeline stages (`src/tf_eval/`)

`importing` -> `identity` -> `knowledge` -> `access` -> `extraction` -> `evaluation` -> `qc` -> `outputs`

A Django app (Admin for mentor review) will be added later as a sibling folder, `webapp/`. It will import `tf_eval`; `tf_eval` never imports Django.

## Setup

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
```

## Web interface

```
pip install -e ".[web]"
python -m webapp
```

Open http://127.0.0.1:5000. It listens on this computer only. Screens: Home, Data in (submissions, mentor grades, problem
statements, with checks), Run (cost estimate in rupees first, start/stop, live progress, what failed and why), Results
(filter, side-by-side Mentor / Gemini / Luna), Mentor review (queue; corrections saved as separate records), Data out
(platform workbook, evaluation log, accuracy report, comparison), Settings (prices, active rubric and instructions, whether
each API key is set; the keys themselves are never shown). Uploaded files go to `data/input/uploads/` (git-ignored).
