"""The results database: one SQLite file that is the record of every submission, link attempt and evaluation.

Rules:
- Nothing is overwritten. A new evaluation of the same submission (same model, prompt and context) becomes the current one
  and the older one stays in the table with is_current = 0.
- The whole evaluation record is kept as JSON in evaluations.raw_json (audit copy and the source the exports read), and the
  ratings are also stored one per row so they can be queried.
- Excel files are exports. They can be deleted and rebuilt from this database at any time.
"""

from __future__ import annotations

import glob
import json
import os
import re
import sqlite3
import threading
from collections import Counter
from datetime import datetime
from pathlib import Path

from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow
from tf_eval.outputs.saved_results import SavedResult

SCHEMA_VERSION = 1

DDL = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS submissions (
    key             TEXT PRIMARY KEY,          -- submission key digest (team + PS + student + submission number)
    assignment      INTEGER,
    student_id      TEXT, student_name TEXT, cohort TEXT, team_name TEXT,
    ps_id           TEXT, ps_name TEXT, submission_name TEXT, link TEXT, comments TEXT,
    source_row      INTEGER,                   -- where it sat in the last imported Excel file (provenance only)
    first_seen      TEXT NOT NULL, last_seen TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attempts (          -- what happened each time we tried: skipped, failed, evaluated
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_key  TEXT NOT NULL REFERENCES submissions(key),
    at              TEXT NOT NULL,
    stage           TEXT NOT NULL,
    status          TEXT NOT NULL,
    note            TEXT NOT NULL DEFAULT '',
    model           TEXT
);
CREATE INDEX IF NOT EXISTS attempts_by_submission ON attempts(submission_key, id);

CREATE TABLE IF NOT EXISTS evaluations (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_key    TEXT NOT NULL REFERENCES submissions(key),
    model             TEXT NOT NULL,
    prompt_version    TEXT NOT NULL,
    rubric_set        TEXT NOT NULL DEFAULT '',
    context_hash      TEXT NOT NULL DEFAULT '',  -- changes when the problem description given to the model changes
    is_current        INTEGER NOT NULL DEFAULT 1,
    evaluated_at      TEXT NOT NULL,
    decision          TEXT, decision_reason TEXT,
    platform_alignment TEXT, alignment_note TEXT, evidence_limitations TEXT,
    student_feedback  TEXT, remark TEXT,
    seconds           REAL, input_tokens INTEGER, output_tokens INTEGER, attempts INTEGER,
    text_chars        INTEGER, quotes_checked INTEGER, quotes_found INTEGER, missing_quotes TEXT,
    raw_json          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS evaluations_lookup ON evaluations(submission_key, model, prompt_version, context_hash, is_current);

CREATE TABLE IF NOT EXISTS ratings (
    evaluation_id   INTEGER NOT NULL REFERENCES evaluations(id),
    question        TEXT NOT NULL,             -- q1, q2 ... (numbered like the official sheet)
    rating          TEXT NOT NULL,
    evidence        TEXT, reasoning TEXT,
    PRIMARY KEY (evaluation_id, question)
);

CREATE TABLE IF NOT EXISTS reviews (            -- a mentor's check of one submission; the AI's own answer is never changed
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_key  TEXT NOT NULL REFERENCES submissions(key),
    at              TEXT NOT NULL,
    reviewer        TEXT NOT NULL DEFAULT '',
    based_on_model  TEXT NOT NULL DEFAULT '',   -- which model's answer the mentor was looking at
    decision        TEXT,                       -- ACCEPT / RESUBMIT, or NULL when the mentor left it unchanged
    ratings_json    TEXT NOT NULL DEFAULT '{}', -- {"q1": "Good", ...}: only the questions the mentor changed
    note            TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS reviews_by_submission ON reviews(submission_key, id);
"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Store:
    """Thread-safe: the evaluator runs several submissions in parallel and they all write here."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.executescript(DDL)
            if self._db.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 0:
                self._db.execute("INSERT INTO schema_version(version) VALUES (?)", (SCHEMA_VERSION,))
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- writing ----
    def upsert_submission(self, row: SourceRow, key: str, assignment: int | None) -> None:
        now = _now()
        with self._lock, self._db:
            self._db.execute(
                """INSERT INTO submissions(key, assignment, student_id, student_name, cohort, team_name, ps_id, ps_name,
                       submission_name, link, comments, source_row, first_seen, last_seen)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(key) DO UPDATE SET assignment=excluded.assignment, student_id=excluded.student_id,
                       student_name=excluded.student_name, cohort=excluded.cohort, team_name=excluded.team_name,
                       ps_id=excluded.ps_id, ps_name=excluded.ps_name, submission_name=excluded.submission_name,
                       link=excluded.link, comments=excluded.comments, source_row=excluded.source_row,
                       last_seen=excluded.last_seen""",
                (key, assignment, row.get(C.STUDENT_ID), row.get(C.STUDENT_NAME), row.get(C.COHORT), row.get(C.TEAM_NAME),
                 row.get(C.PS_ID), row.get(C.PS_NAME), row.get(C.SUBMISSION_NAME), row.get(C.SUBMITTED_LINK),
                 row.get(C.COMMENTS), row.row_number, now, now),
            )

    def record_attempt(self, key: str, stage: str, status: str, note: str = "", model: str | None = None) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO attempts(submission_key, at, stage, status, note, model) VALUES (?,?,?,?,?,?)",
                             (key, _now(), stage, status, note, model))

    def save_evaluation(self, key: str, data: dict, context_hash: str = "", rubric_set: str = "",
                        evaluated_at: str | None = None) -> int:
        """Store one finished evaluation as the current one; any earlier one for the same model/prompt/context is kept."""
        r, u = data["result"], data["usage"]
        with self._lock, self._db:
            self._db.execute(
                "UPDATE evaluations SET is_current=0 WHERE submission_key=? AND model=? AND prompt_version=? AND context_hash=?",
                (key, data["model"], data["prompt_version"], context_hash))
            cur = self._db.execute(
                """INSERT INTO evaluations(submission_key, model, prompt_version, rubric_set, context_hash, evaluated_at, decision,
                       decision_reason, platform_alignment, alignment_note, evidence_limitations, student_feedback, remark,
                       seconds, input_tokens, output_tokens, attempts, text_chars, quotes_checked, quotes_found,
                       missing_quotes, raw_json)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, data["model"], data["prompt_version"], rubric_set, context_hash, evaluated_at or _now(),
                 r.get("decision"), r.get("decision_reason"), r.get("platform_alignment"), r.get("alignment_note"),
                 json.dumps(r.get("evidence_limitations", [])), r.get("student_feedback"), r.get("remark"),
                 u.get("seconds"), u.get("input_tokens"), u.get("output_tokens"), u.get("attempts"),
                 data.get("text_chars"), data.get("quotes_checked"), data.get("quotes_found"),
                 json.dumps(data.get("missing_quotes", [])), json.dumps(data)))
            eid = cur.lastrowid
            self._db.executemany(
                "INSERT INTO ratings(evaluation_id, question, rating, evidence, reasoning) VALUES (?,?,?,?,?)",
                [(eid, c["id"], c["rating"], c.get("evidence"), c.get("reasoning")) for c in r["criteria"]])
        return eid

    def add_review(self, key: str, reviewer: str, based_on_model: str, decision: str | None, ratings: dict[str, str],
                   note: str) -> int:
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT INTO reviews(submission_key, at, reviewer, based_on_model, decision, ratings_json, note) VALUES (?,?,?,?,?,?,?)",
                (key, _now(), reviewer, based_on_model, decision, json.dumps(ratings), note))
            return cur.lastrowid

    def reviews(self, key: str | None = None) -> list[dict]:
        """Every review, oldest first; the last one for a submission is the one that counts."""
        sql = "SELECT * FROM reviews" + (" WHERE submission_key=?" if key else "") + " ORDER BY id"
        with self._lock:
            rows = self._db.execute(sql, (key,) if key else ()).fetchall()
        return [{**dict(r), "ratings": json.loads(r["ratings_json"])} for r in rows]

    def attempts_for(self, key: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT at, stage, status, note, model FROM attempts WHERE submission_key=? ORDER BY id DESC",
                                    (key,)).fetchall()
        return [dict(r) for r in rows]

    def models(self) -> list[str]:
        with self._lock:
            return [r[0] for r in self._db.execute("SELECT DISTINCT model FROM evaluations ORDER BY model").fetchall()]

    def average_usage(self, model: str) -> tuple[float, float, float] | None:
        """(input tokens, output tokens, seconds) of an average current evaluation by this model, or None if it has none."""
        with self._lock:
            r = self._db.execute("SELECT AVG(input_tokens), AVG(output_tokens), AVG(seconds) FROM evaluations "
                                 "WHERE model=? AND is_current=1", (model,)).fetchone()
        return None if r[0] is None else (r[0], r[1], r[2])

    def evaluated_keys(self, model: str, prompt_version: str) -> set[str]:
        with self._lock:
            rows = self._db.execute("SELECT DISTINCT submission_key FROM evaluations WHERE model=? AND prompt_version=? AND is_current=1",
                                    (model, prompt_version)).fetchall()
        return {r[0] for r in rows}

    # ---- reading ----
    def find_evaluation(self, key: str, model: str, prompt_version: str, context_hash: str = "") -> dict | None:
        with self._lock:
            row = self._db.execute(
                """SELECT raw_json FROM evaluations WHERE submission_key=? AND model=? AND prompt_version=?
                   AND context_hash=? AND is_current=1 ORDER BY id DESC LIMIT 1""",
                (key, model, prompt_version, context_hash)).fetchone()
        return json.loads(row["raw_json"]) if row else None

    def saved_results(self, model: str, prompt_version: str) -> dict[str, SavedResult]:
        """The current evaluation of every submission for one model and prompt version."""
        with self._lock:
            rows = self._db.execute(
                """SELECT e.submission_key, e.raw_json, e.evaluated_at, s.assignment FROM evaluations e
                   JOIN submissions s ON s.key = e.submission_key
                   WHERE e.model=? AND e.prompt_version=? AND e.is_current=1 ORDER BY e.id""",
                (model, prompt_version)).fetchall()
        return {r["submission_key"]: SavedResult(r["submission_key"], int(r["assignment"] or 0), json.loads(r["raw_json"]),
                                                 r["evaluated_at"][:16]) for r in rows}

    def latest_attempts(self) -> dict[str, tuple[str, str]]:
        """key -> (status, note) of the most recent attempt that did not produce an evaluation."""
        with self._lock:
            rows = self._db.execute(
                "SELECT submission_key, status, note FROM attempts WHERE status != 'evaluated' ORDER BY id").fetchall()
        return {r["submission_key"]: (r["status"], r["note"]) for r in rows}

    def known_problem_ids(self) -> list[tuple[str, str]]:
        """(platform problem id, problem name) for every submission seen so far, so a later slip can be resolved."""
        with self._lock:
            rows = self._db.execute("SELECT DISTINCT ps_id, ps_name FROM submissions WHERE ps_id != '' AND ps_name != ''").fetchall()
        return [(r["ps_id"], r["ps_name"]) for r in rows]

    def counts(self) -> dict:
        with self._lock:
            q = lambda sql: self._db.execute(sql).fetchall()
            return {
                "submissions": q("SELECT COUNT(*) c FROM submissions")[0]["c"],
                "attempts": q("SELECT COUNT(*) c FROM attempts")[0]["c"],
                "evaluations (all)": q("SELECT COUNT(*) c FROM evaluations")[0]["c"],
                "current by model and prompt": {f"{r['model']} / {r['prompt_version']}": r["c"] for r in q(
                    "SELECT model, prompt_version, COUNT(*) c FROM evaluations WHERE is_current=1 GROUP BY model, prompt_version")},
            }

    # ---- importing saved JSON results from the earlier file-based cache ----
    def import_cache_dir(self, cache_dir: str | Path, rows: list[SourceRow] | None = None) -> Counter:
        """Load old per-submission JSON results. Pass the input workbook's rows to also fill in student and team details."""
        from tf_eval.identity.assignments import assignment_number
        from tf_eval.identity.submission_key import submission_key

        by_key = {submission_key(r).digest: r for r in rows or []}
        counts: Counter = Counter()
        for f in sorted(glob.glob(str(Path(cache_dir) / "a*_*.json"))):
            d = json.load(open(f, encoding="utf-8"))
            key = d["submission_key"]["digest"]
            ctx = (m.group(1) if (m := re.search(r"_p([0-9a-f]{6,12})\.json$", f)) else "")
            if self.find_evaluation(key, d["model"], d["prompt_version"], ctx):
                counts["already in the database"] += 1
                continue
            row = by_key.get(key)
            if row is None:  # no workbook row: keep what the saved key itself knows
                k = d["submission_key"]
                row = SourceRow(d.get("row", 0), {C.TEAM_NAME: k["team_name"], C.PS_ID: k["ps_id"], C.PS_NAME: k["ps_name"],
                                                  C.STUDENT_ID: k["student_id"]})
                counts["imported without student details"] += 1
            self.upsert_submission(row, key, int(re.match(r"a(\d+)_", os.path.basename(f)).group(1)))
            self.save_evaluation(key, d, ctx, "imported", datetime.fromtimestamp(os.path.getmtime(f)).strftime("%Y-%m-%d %H:%M:%S"))
            counts["imported"] += 1
        return counts
