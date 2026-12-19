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
