"""Integration check against the real submission workbook (APPROVED ASS.xlsx).

This is the acceptance test the ingestion/validation/classification/identity
logic is meant to satisfy. It makes no network calls and performs no
downloading or evaluation - only parsing, validation and classification, all
local and free - so running it against the full 1,058-row workbook is safe.

Skips cleanly if the workbook isn't present (e.g. a clean checkout without it).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ingestion_agent.pipeline import run_stage1
from ingestion_agent.settings import PROJECT_ROOT, Settings

REAL_WORKBOOK = PROJECT_ROOT / "APPROVED ASS.xlsx"

pytestmark = pytest.mark.skipif(not REAL_WORKBOOK.exists(), reason="real workbook not present in this checkout")


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        source_workbook=REAL_WORKBOOK,
        output_dir=tmp_path / "output",
        state_dir=tmp_path / "state",
        own_platform_host="technoindia.talentfarm.ai",
    )


def test_real_workbook_row_count(tmp_path: Path) -> None:
    summary, records = run_stage1(_settings(tmp_path))
    assert summary.total_rows == 1058
    assert len(records) == 1058


def test_real_workbook_required_fields_fully_populated(tmp_path: Path) -> None:
    summary, _records = run_stage1(_settings(tmp_path))
    assert summary.issue_code_counts.get("MISSING_REQUIRED_FIELD", 0) == 0


def test_real_workbook_platform_distribution_is_mostly_drive_and_docs(tmp_path: Path) -> None:
    summary, _records = run_stage1(_settings(tmp_path))
    drive_and_docs = summary.platform_distribution.get("google_drive", 0) + summary.platform_distribution.get("google_docs", 0)
    assert drive_and_docs / summary.total_rows > 0.95


def test_real_workbook_every_row_is_usable_or_has_a_reason(tmp_path: Path) -> None:
    _summary, records = run_stage1(_settings(tmp_path))
    for rec in records:
        if not rec.is_usable:
            assert any(i.blocking for i in rec.validation_issues)
