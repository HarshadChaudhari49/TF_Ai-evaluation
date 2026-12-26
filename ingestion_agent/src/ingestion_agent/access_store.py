"""Persisted Stage 2 state: the last known access-check result per submission,
so a repeated run does not re-check a submission unless asked to. Separate
table from Stage 1's `ingested_submissions` - same database file, since both
are just local bookkeeping for this one agent.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS access_checks (
    submission_key          TEXT PRIMARY KEY,
    source_row              INTEGER NOT NULL,
    original_url            TEXT NOT NULL,
    access_status           TEXT NOT NULL,
    checked_at               TEXT NOT NULL,
    last_run_id              TEXT NOT NULL,
    record_json              TEXT NOT NULL
);
"""


class AccessStore:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def already_checked(self, submission_key: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM access_checks WHERE submission_key = ?", (submission_key,)
        ).fetchone()
        return row is not None

    def get(self, submission_key: str) -> str | None:
        """Return the stored record's JSON, if any."""
        row = self._conn.execute(
            "SELECT record_json FROM access_checks WHERE submission_key = ?", (submission_key,)
        ).fetchone()
        return row[0] if row else None

    def record(self, run_id: str, submission_key: str, source_row: int, original_url: str,
               access_status: str, checked_at: str, record_json: str) -> None:
        self._conn.execute(
            "INSERT INTO access_checks (submission_key, source_row, original_url, access_status, "
            "checked_at, last_run_id, record_json) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(submission_key) DO UPDATE SET "
            "source_row=excluded.source_row, original_url=excluded.original_url, "
            "access_status=excluded.access_status, checked_at=excluded.checked_at, "
            "last_run_id=excluded.last_run_id, record_json=excluded.record_json",
            (submission_key, source_row, original_url, access_status, checked_at, run_id, record_json),
        )

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "AccessStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.commit()
        self.close()
