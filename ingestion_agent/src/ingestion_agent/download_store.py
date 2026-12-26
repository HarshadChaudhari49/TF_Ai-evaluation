"""Persisted Stage 3 state: the last known download/conversion/validation
result per submission, in its own database file (`downloads.db`) - separate
from Stage 1's `ingestion.db` and Stage 2's `access.db`, same pattern as
every stage so far. Lets a repeat run skip what's already done (duplicate
protection) and lets an interrupted run resume (only the not-yet-recorded
remainder gets processed next time).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS downloads (
    submission_key   TEXT PRIMARY KEY,
    source_row       INTEGER NOT NULL,
    download_status  TEXT NOT NULL,
    conversion_status TEXT NOT NULL,
    validation_status TEXT NOT NULL,
    recorded_at      TEXT NOT NULL,
    last_run_id      TEXT NOT NULL,
    record_json      TEXT NOT NULL
);
"""


class DownloadStore:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def already_processed(self, submission_key: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM downloads WHERE submission_key = ?", (submission_key,)
        ).fetchone()
        return row is not None

    def record(self, run_id: str, submission_key: str, source_row: int, download_status: str,
               conversion_status: str, validation_status: str, recorded_at: str, record_json: str) -> None:
        self._conn.execute(
            "INSERT INTO downloads (submission_key, source_row, download_status, conversion_status, "
            "validation_status, recorded_at, last_run_id, record_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(submission_key) DO UPDATE SET "
            "source_row=excluded.source_row, download_status=excluded.download_status, "
            "conversion_status=excluded.conversion_status, validation_status=excluded.validation_status, "
            "recorded_at=excluded.recorded_at, last_run_id=excluded.last_run_id, record_json=excluded.record_json",
            (submission_key, source_row, download_status, conversion_status, validation_status,
             recorded_at, run_id, record_json),
        )

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "DownloadStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.commit()
        self.close()
