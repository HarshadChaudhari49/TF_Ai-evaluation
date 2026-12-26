"""Minimal state tracking, as a foundation for the resumability work planned for a
later stage. Stage 1 only records that a submission was ingested in a given run;
it does not yet implement resume/retry logic.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ingested_submissions (
    run_id           TEXT NOT NULL,
    submission_key   TEXT NOT NULL,
    source_file      TEXT NOT NULL,
    source_row       INTEGER NOT NULL,
    is_usable        INTEGER NOT NULL,
    ingested_at      TEXT NOT NULL,
    PRIMARY KEY (run_id, submission_key)
);
CREATE INDEX IF NOT EXISTS idx_ingested_submissions_key ON ingested_submissions (submission_key);
"""


class IngestionStore:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def record(
        self, run_id: str, submission_key: str, source_file: str, source_row: int,
        is_usable: bool, ingested_at: str,
    ) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO ingested_submissions "
            "(run_id, submission_key, source_file, source_row, is_usable, ingested_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, submission_key, source_file, source_row, int(is_usable), ingested_at),
        )

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "IngestionStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.commit()
        self.close()
