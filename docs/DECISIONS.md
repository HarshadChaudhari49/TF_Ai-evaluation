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

## Decided (project owner, 2026-12-23)
- SUPERSEDED (2026-12-23, new rubric): Assignment 3 questions are now those of the new rubric draft, see the section below.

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

## Ingestion agent merged in (2026-12-23)
- A teammate's repo (`Assignment-Evaluation--main`) holds the same evaluation engine as ours plus a separate `ingestion_agent` (link access checks, download, Word/PowerPoint/Docs/Slides to PDF, PDF validation) and a small `integration` adapter. All three are now in this repo.
- The ingestion agent stays a separate package (`ingestion_agent/`). The engine never imports it. `integration/` is the only code that knows both sides.
- Only change to our engine: two hooks in `tf_eval/cli.py` (`fetcher_override`, `evaluator_override`). Default behaviour is unchanged.
- Verified on the real workbook: both packages give the same submission key and the same extracted link for all 1,058 rows.
- Not copied: the one-off stage batch scripts and the long result reports (they hold run-specific details and real team data).
- The ingestion agent's real downloaded PDFs and state databases are NOT in the repo. They must be provided or re-created (see docs/INTEGRATION.md).

## Open, found in the teammate's reports (not decided)
- Official output layout: their Stage 7 says the platform's reference Google Sheet has one tab per assignment: identity columns, criteria columns, "Additional Feedback", and "Select Status (Accepted / Re-Submit)". Assignment 3 has only 4 criteria (no User Journey Mapping) and Assignment 2 repeats Problem Statement Id. Our rubric for Assignment 3 has 5 questions.
- The same sheet is said to hold real mentor-graded rows, which could serve as the accuracy ground truth.
- Second provider: `gpt-6-luna` through OpenAI (adapter included, optional). Sending student PDFs to a second provider needs the owner's approval.

## New rubric and prompt adopted (2026-12-23, project owner's drafts)
- Source files: `Master_instruction_prompt_draft_1.docx` and `rubrick draft .docx`, imported by `scripts/import_instruction_docs.py` (wording copied, not retyped).
- System prompt is now `evaluation_system_v4`; rubrics are now the `v2` set (`config/rubrics/v2/`). The earlier official-question set is kept in `config/rubrics/v1/`, prompts v1 to v3 stay in `config/prompts/`.
- Each question now also carries review indicators, "stronger performance" and "common gaps"; each assignment carries its learning objective and required deliverables.
- Cohort calibration: the task tells the model the academic year (1st/2nd/3rd). The year is the digit 1, 2 or 3 at the end of the label (SoE-1 and SoF-1 are 1st year, SoE-2 is 2nd year) or a bare digit ("2"); confirmed by the project owner. Any other label is "unknown" and is never guessed.
- Assignment 2 now has an official Accept/Resubmit field (the rubric says the form includes it). This replaces the earlier "advisory" decision.
- Similarity and continuity are not judged by the model: no earlier submissions are supplied in a run. The program will do duplicate checks separately.
- Input workbooks may now have fewer than 19 columns (the 8-column common pool) if every required column is present. "Submitted Link" is accepted as the link column.
- Platform output layout (from the prompt document): one sheet per assignment; A1 15 columns, A2 17 (Problem Statement Id appears twice), A3 15 with four rating columns numbered 1, 2, 4, 5; status values Accepted / Re-Submit.

## Open
- Where the manual (mentor) grades are, and in what format.

## First accuracy test against mentors (2026-12-23, 70 pool submissions, prompt v4 / rubric v2)
- Command: `python -m tf_eval accuracy --manual <A1> <A2> <A3 files> --models gemini-3.1-flash-lite gpt-6-luna`. Report: `data/output/accuracy/accuracy_<time>.xlsx`.
- Gemini 3.1 Flash Lite: same rating as mentors 44%, within one level 90%, same Accept/Re-Submit 84%, slightly generous (+0.12 levels).
- GPT-6 Luna: same rating 25%, within one level 76%, same Accept/Re-Submit 64%, too strict (-0.97 levels).
- Mentors accepted 65 of 70, so "always Accept" would match 93% of decisions: judge the decision by how many mentor Re-Submits are caught and how many Accepts are wrongly sent back, not by the raw match rate. Only 5 mentor Re-Submits: too few to be conclusive.
- Cost uses list prices in `config/pricing.json` (Gemini 3.1 Flash-Lite US$0.25 in / US$1.50 out per million tokens; GPT-6 Luna US$0.10 / US$0.50) and about Rs 92.35 per US$ (web search, 20 Dec 2026). Update the rate before quoting costs.

## Blank student ID (project owner, 2026-12-23)
- A working submission is never skipped only because the Student Unique id is blank. The key then uses "name:<student name>" in place of the id. Keys of rows that have an id are unchanged, so every saved result stays valid.
- A row still needs PS name, PS id, team name, submission name and a link, plus either a student id or a student name. A blank id is reported as an info finding (STUDENT_ID_BLANK), not an error.
- The evaluation engine, the ingestion agent and the manual-grade matcher all use the same rule (a test checks the two packages give the same key).
- Result on the 90-row pool: 75 evaluated by each model (was 70). The 15 skipped: 3 with no URL in the link cell, and 12 with restricted, folder or non-Drive links.
- Updated accuracy on those 75: Gemini same rating 45%, within one level 90%, same decision 85% (caught 9 of 10 mentor Re-Submits); Luna 27%, 77%, 67% (caught 10 of 10, but sent back 25 Accepted submissions).

## Output format follows the Master Instruction Prompt (project owner, 2026-12-23)
- The platform file is one workbook with a sheet per assignment (Assignment 1, 2, 3), using the exact columns and order in section 11 of the prompt document (15, 17 and 15 columns; Assignment 2 repeats Problem Statement Id; Assignment 3 has rating columns 1, 2, 4, 5 and a feedback column numbered 4). Layout is read from `config/layouts/platform.json` (made by `scripts/import_output_layouts.py`).
- Status values are "Accepted" / "Re-Submit". A submission that could not be evaluated keeps its identity columns and leaves every evaluation column blank.
- Evidence, reasons, alignment, quote check, flags, remark, similarity note, model, prompt version, time and cost go in the separate Evaluation Log (not in the platform sheets).
- Command: `python -m tf_eval export --workbook <input> --model <model>`; files in `data/output/exports/<model>_<time>/`.
- This replaces the earlier agreed "19 source columns + Q ratings + Overall Feedback + Final Decision" layout for the platform file. The Master Evaluation workbook from the earlier plan is not built; the owner has not asked for it again.
- Sheets for Assignments 4 to 9 are not created (the prompt says not to create their columns yet).

## Results are stored in a database (project owner approved, 2026-12-23)
- One SQLite file, `data/db/tf_eval.sqlite` (override with `TF_EVAL_DB`), is the record of every submission, attempt and evaluation. `data/output/` holds only disposable exports, so clearing it can no longer lose results. The database is ignored by git (it holds student data); back it up by copying the file.
- Tables: `submissions`, `attempts` (every skip, failure and evaluation, with the reason), `evaluations` (one row per run; a new run of the same submission/model/prompt/context becomes current and the old one is kept), `ratings` (one row per question). The full evaluation record is also kept as JSON in `evaluations.raw_json`.
- `evaluate` now saves to the database and reuses what it finds there (no second AI call). `export` and `accuracy` read from it. `python -m tf_eval db status` shows what is stored; `db import-cache` loads old JSON result files.
- Not in the database yet: the mentors' manual grades and mentor reviews (the accuracy command still reads the manual Excel files), and a similarity check. `integration/dual_model_runner.py` still uses the old JSON file cache.

## Simple platform layout (project owner, 2026-12-23)
- The results workbook now defaults to a simple layout on every assignment sheet: the same eight identity columns in this order (Student Name, Student Unique id, Cohort, Problem Statement Name, Problem Statement Id, Team Name, Submission Name, Submitted Link), then one column per rubric question, numbered 1, 2, 3 ... in the rubric's order ("1. User and Context"), then "Overall Feedback" and "Accepted / Re-Submit".
- This replaces the longer layout from the prompt document as the default. That layout is still available: `python -m tf_eval export ... --layout prompt`.

## Problem descriptions: reader bug fixed (2026-12-23)
- The PS description Word file has all 218 problem sections. 39 headings are written with no space after the number (`PS-160Children Navigating Digital Content`); the first reader needed a space and skipped them, so 39 problems wrongly looked like they had no description. Fixed in `knowledge/problem_bank.py` (test added). Titles are also compared ignoring spaces around hyphens.
- Result on the new pool (74 rows): 73 get the full description. The remaining row is team "VisionX" (problem name "VisionX"), which is not in the index.
- Index against Word file: titles agree for every number except PS-018 (index "Crop monitoring using Computer Vision", Word file "Crop Monitoring") and PS-075 (a typo in the index). Smart Grids (PS-101/102) still has two entries with the same title, so both descriptions are sent.

## How a submission's problem is found (project owner confirmed, 2026-12-23)
- Flow: problem name -> PS number (index title, Word heading or a confirmed alias) -> Word section. Fallbacks in order: partial title when exactly one problem fits; same platform problem id in another submission from the same team; otherwise not found (reported, never guessed). Shared titles (Smart Grids) send every description.
- Confirmed special cases are in `config/problem_aliases.json`: "Plan Recommendation Assistant (Pricing Bot)" is PS-079 "(Pricing / Plans)". Add new confirmed names there, not in code.
- "Vehicle and Property damage verification for Insurance claims" is PS-113 (found by partial title). "Crop Monitoring" is PS-018 (the index calls it "Crop monitoring using Computer Vision"). A "VisionX" problem cell is a data slip; the same platform id shows the real problem.
- On the full 1,058-row dashboard every row now finds a full description (1,053 by title, 4 by partial title, 1 by alias).

## New rubric adopted, Assignment 3 final (project owner, 2026-12-23)
- Source: `rubrick draft 2 H.docx` (with the prompt `Master_instruction_prompt_draft_1.docx`), now in `data/input/` and imported by `scripts/import_instruction_docs.py` (which now reads the text, not Word styles).
- Assignment 3 has FOUR rated questions: 1 User Persona Clarity, 2 User Understanding & Empathy, 3 User Journey Mapping, 4 Pain Point Identification. Problem Definition is not rated (it stays a required deliverable). Nothing is excluded any more; the earlier decision to drop Journey Mapping is replaced by this one.
- The prompt document's own Assignment 3 column list prints Pain Points third and Journey Mapping fourth, and Assignment 2's list no longer repeats Problem Statement Id (16 columns). The longer layout (`export --layout prompt`) ties columns to rubric questions by NAME, so the different order cannot mix them up. The simple layout (default) follows the rubric order.
- Manual grades are the three existing files (no newer ones). They are matched to rubric questions by NAME. For Assignment 3 the compared questions are Persona, Understanding and Pain Points; the manual "Problem Definition" column is not compared, and Journey Mapping has no manual grade. The accuracy report's Data notes sheet says so.
- The Accept threshold stays at 3 good-or-above (the rubric states it for five-question assignments); review it for four-question Assignment 3.

## Re-runs, missing team name, no remark (project owner, 2026-12-23)
- A saved result is reused only when EVERYTHING the model is given is unchanged: the general instructions, the rubric and brief, the problem description, the student's year, the team name and the feedback style. They are combined into a fingerprint stored with each result. Change any of them and the submission is evaluated again (the old result is kept). Not covered: a student replacing the file behind the same link; use `--force` for that.
- A missing team name no longer rejects a row. A blank name or an Excel error value such as #N/A is reported as an info finding, and the feedback is addressed to "your team". The submission key still uses the cell as written.
- The short remark is no longer produced. It is removed from the AI's output format, from every instruction about it in the generated prompt, and from all reports and the evaluation log. Supersedes the earlier decision to keep the remark in the log.
- The general instructions (`config/prompts/evaluation_system_v4.md`) are 3,943 words: about half is the Master Instruction Prompt, about a third the Master Evaluation Rubric's general sections (principles, cohort calibration, rating scale, decision guidance, evidence categories), and the rest are program rules written for how the program uses the AI. All three are regenerated by `scripts/import_instruction_docs.py`.

## Edits made to input data (project owner approved, 2026-12-23)
- `data/input/common_pool_V1_new.xlsx`, row 64 (team VisionX, student 10233, Assignment 3): Problem Statement Name changed from "VisionX" (the team name typed into the wrong cell) to "Food Ingredients Transparency". Evidence: the same team and student used the same platform problem id 35fd for that problem in Assignment 1. Only that one cell was changed. The original file in Downloads is untouched. Every pool row now finds its problem by title, so `--reference-workbook` is no longer needed for this pool (it still helps for other files).
- `data/input/Problem_Statement_Descriptions.docx`, paragraph 522: heading changed from "PS-018 Crop Monitoring" to "PS-018 Crop monitoring using Computer Vision" so the Word file and the index use the same title. Only that heading changed (all 5,193 paragraphs compared). "Crop Monitoring", the name students see on the platform, is kept working by a confirmed entry in `config/problem_aliases.json`. The original Word file in Downloads is untouched. The only remaining title difference between the two files is a typo in the index (PS-075 "Persoanlized Insurance").
- PS-113: the full name "Vehicle and Property damage verification for Insurance claims" (the name students see) was written into the heading of `Problem_Statement_Descriptions.docx` and the "PS Title" cell of `Problem_Statement_Index.xlsx` (row 114), both copies in `data/input`. One heading and one cell changed; everything else was compared and is identical. Originals in Downloads are untouched. This case no longer needs the partial-title rule: with the two PS-018 and PS-113 changes plus the Pricing Bot alias, every problem name in the 1,058-row dashboard finds its problem by exact title.
- `data/input/Problem_Statement_Index.xlsx`, row 76 (PS-075): title changed from "Persoanlized Insurance" to "Personalized Insurance" (the Word file already said that). One cell changed. The index and the Word file now agree on all 218 titles. The old spelling is kept as a confirmed alias in `config/problem_aliases.json` in case the platform still shows it to students.

## Manual grades: replaced (project owner, 2026-12-24)
- The three earlier manual-grade files are no longer used and are gone (they were not in Downloads any more when checked; nothing in the project depended on them). The owner will supply new manual grades.
- Nothing in the evaluation depends on manual grades. They are used only by the accuracy step, which waits for the new files. The loader matches the file's question columns to the rubric questions by NAME, so any column order works; a column that is not a rubric question is skipped with a note, and a rubric question with no column is simply not compared. For the best Assignment 3 comparison the new file should have the new rubric's four questions: User Persona Clarity, User Understanding & Empathy, User Journey Mapping, Pain Point Identification.
- The decision to keep the Assignment 3 Accept guide at 3 good-or-above is still open (3 of 4 or 2 of 4).

## Rubric updated again (project owner, 2026-12-24)
- The updated `rubrick draft 2 H.docx` (251,019 bytes, saved 24 Dec 00:45) replaced the copy in `data/input/rubric_draft_2.docx` and was imported. Changes in it: the Rubric status, Submission mode and Buddy review rows were removed from every assignment's top table (only "Course session" stays; none of those rows was ever used by the program); the page-limit lines were removed from the required deliverables of Assignment 1 (5 pages) and Assignment 2 (4 pages), so the AI is no longer told to check page length for those; the general line "Assignment 2 is explicitly individual field research" was removed from the continuity section (the program still treats Assignment 2 as individual work through its own setting).
- 24 Dec 00:56: the owner removed the Assignment 3 page-limit line as well (re-imported). None of the three assignments now carries a page-length check. This was the only change in that save.
- The questions, review points, stronger-performance and common-gaps text are unchanged for all three assignments. The system prompt is unchanged.

## Assignment 2 is team work (project owner, 2026-12-24)
- Assignment 2 is judged on the team's submission, like Assignments 1 and 3. The AI is no longer told to evaluate only the submitting student's own document; the "Individual work" paragraph is gone from its task, and the feedback is addressed to the team. Supersedes the earlier decision that Assignment 2 is individual field research. The setting lives in `scripts/import_instruction_docs.py` (ASSIGNMENT_FACTS) and is written into `config/rubrics/v2/assignment_2.json`.
- The submission key and the rows are unchanged: each student's row is still evaluated on its own. Rows of the same team with the same link are evaluated separately (the link is not part of the key).

## First full run discarded, next run starts fresh (project owner, 2026-12-24)
- A first run of the 74-row pool on both models was done and then deleted at the owner's request: nothing from it is reused (database, reports, logs and the downloaded PDFs were all removed). Observed in it: Luna evaluated 74 of 74; Gemini evaluated 59 and 15 failed with "429 RESOURCE_EXHAUSTED" (a per-minute quota) at 3 evaluations at a time.
- Because of that, the retry is now patient: 6 attempts, and when the provider says it is busy or we are going too fast it waits 10, 20, 40 then 60 seconds (ordinary hiccups still wait 2, 4, 8). Same for the OpenAI path. For the next Gemini run use `--workers 2` (or 1) to stay under the limit.
- The next run starts with step 1: download the 74 PDFs again.

## One comparison workbook (project owner request, 2026-12-24)
- `python -m tf_eval comparison --workbook <input> --manual <manual file> --models <model> <model>` writes `data/output/comparison/Manual_vs_Gemini_vs_Luna_<time>.xlsx`, built like the team's example file `Manual_vs_Gemini_vs_Luna_Comparison.xlsx`: one sheet per assignment with Manual | Gemini | Luna side by side for every question, the feedback and the Accepted / Re-Submit status (colour-coded), plus Analysis, Deviations (where a model's decision differs from the mentors', with the manual feedback and each model's reason), Score Data and Decision Data.
- Added a Summary sheet (first sheet): decisions per assignment, time, cost in rupees (and an estimate for 10,000), and which model is closer on each measure. Also a Time & Cost sheet.
- Every figure is computed from the database and the manual file (static values, no hand-typed text). The example file's hand-written "my reading of the written feedback" section is not reproduced because it was a person's reading.

## Web interface (project owner request, 2026-12-24)
- A local Flask app in `webapp/`, one user on this computer, no login yet. It only calls the existing engine, database and export writers.
- Mentor corrections go in a new `reviews` table, one row per review; the AI's saved answer is never edited. The last review of a submission is the one that counts, and earlier ones stay.
- The review queue is: any flag except LIMITATIONS, or the models giving different decisions. LIMITATIONS is shown on the submission as a note but does not queue it, because the model writes one on most submissions (105 of 148 saved evaluations) and the queue would hold nearly everything.
- The cost estimate before a run is: submissions without a saved result for that model × the average tokens of that model's earlier evaluations, priced from `config/pricing.json`. It is marked rough when it borrows another model's tokens. A changed rubric or instructions would make saved results stale; the estimate does not detect that (the run itself does).
- API keys are only checked for presence; the app never reads them out or shows them.
- One run at a time, in a background thread. Stop lets the submissions already in progress finish.
- Not built: logins and roles (add before anyone else uses it), uploading a new rubric or instructions document (still done with `scripts/import_instruction_docs.py`).

## Still undecided
- None right now.
