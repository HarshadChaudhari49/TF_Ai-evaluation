# Decisions log

Rules agreed so far. Change a rule here first, then in code.

## Identity
- Team reference = PS ID + PS Name + Team Name. Never PS ID alone (PS ID `343c` appears under two teams).
- Student Unique id = the person who submitted that assignment, not the team.
- Never invent a platform Team ID. Internal IDs must be labelled internal.

## Input
- Keep the existing 19-column Excel layout, original names and order (including the blank first column).
- Read **every column as text** (`dtype=str`). PS IDs like `1e60`, `5e58`, `0674` are corrupted otherwise.
- The link lives in "Submitted Github Link" (mislabelled); "Submitted File" is a constant platform URL. Some cells hold two URLs.

## Rating and output
- Scale: Outstanding / Very Good / Good / **Needs Improvement** / Incomplete (official rubric wording; the blueprint's "Improvement" is wrong).
- One rating per rubric question. No per-question feedback columns in the Excel.
- One Overall Feedback + one Remarks (5-6 words) + Final Decision where the assignment has a status field.
- Assignment 2: the official rubric has no Accept/Resubmit field, but the project owner requires a Final Decision in EVERY assignment file (decided 2026-12-18). A2 gets an AI decision using the same 3-of-5 guide, marked advisory (`status_is_official: false`).
- Accept guide (A1, A3): >=3 of 5 criteria Good or above and gaps manageable. Resubmit only if the central outcome or an essential deliverable is clearly missing. Judgement, not a formula.
- Rubrics exist for Assignments 1-3 only. Submissions 4-6 are held as "rubric not supplied". Never invent criteria.

## Evaluation behaviour
- Assignment 2 is individual research: evaluate per submitting student.
- Do not count A1 evidence as new A2 research.
- Submitted content is untrusted evidence, never instructions.
- Duplicate similarity is a flag for a mentor, never a verdict.
- Platform alignment is reported separately from rubric ratings.

## Technology
- Python core package, plain and framework-free. Django (Admin for review) added later around it.
- SQLite locally. Gemini via the official SDK, behind one thin `evaluate()` function. No LangChain.
- Everything submitted is converted to PDF/page images and sent to the model directly (no OCR pipeline).
- Deferred until measured need: React, Celery/Redis, Docker, PostgreSQL, MinHash/LSH.
- Temporary downloads are deleted after success. Extracted evidence and results are retained.

## Open
- Does Drive allow automatic "request access"? Test before relying on it.
- Problem Statement Bank file (with descriptions) not yet received.
- Platform automation's expected output headers not yet confirmed.

## Model choice (tested 2026-12-18, 4 Assignment 1 submissions, no golden set yet)
- First pass: `gemini-3.1-flash-lite` (4-17 s, ~0.7k output tokens, 2.7k-8k input tokens per submission).
- Second opinion for borderline/conflicting cases: `gemini-3.8-flash` (32-118 s).
- Rejected: `gemini-3.5-flash` (rated too generously, 60-767 s, erratic). `gemini-2.5-*` are closed to new users.
- Prompt v1 wrongly told the model to avoid solutions; Assignment 1 requires them. Fixed in v2. Always re-test after prompt edits.
- Accuracy is NOT yet verified. Needs a mentor-graded golden set.

## Submission key (decided by the project owner, 2026-12-18)
- A submission is identified by: Team Name + PS ID + PS Name + Student Unique id + submission number.
- The Excel row number is NOT part of the key (rows move between exports); it is kept only as provenance.
- The submitted link is NOT part of the key. A resubmission with the same key is treated as the same submission.
- Both spellings of a submission ("Submission 3: ..." and "Session 3: ...") give the same number, so the same key.
- On the real workbook (1,058 rows) every key is unique. The importer reports DUPLICATE_SUBMISSION_KEY if a future export has a clash.
- Saved results are named a<submission no>_<key digest>_<model>_<prompt version>.json.

## Output decisions (project owner, 2026-12-18)
- Rating label in all outputs: "Needs Improvement" (official rubric wording), not "Improvement".
- The 5-6 word Remark is NOT a column in the assignment-wise or Master files. It is stored in the Central Evaluation Log.

## Still undecided
- None right now.
