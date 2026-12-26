from pathlib import Path

from ingestion_agent.pipeline import run_stage1
from ingestion_agent.settings import Settings


def _settings(tmp_path: Path, source: Path) -> Settings:
    return Settings(
        source_workbook=source,
        output_dir=tmp_path / "output",
        state_dir=tmp_path / "state",
        own_platform_host="technoindia.talentfarm.ai",
    )


def test_stage1_against_mini_workbook(tmp_path: Path, mini_workbook: Path) -> None:
    settings = _settings(tmp_path, mini_workbook)
    summary, records = run_stage1(settings)

    assert summary.total_rows == 8
    # row 3 (missing link) and row 4 (no URL found) are blocking
    assert summary.blocked_rows == 2
    assert summary.usable_rows == 6
    assert summary.duplicate_submission_keys == 1

    jsonl_files = list(settings.output_dir.glob("*.jsonl"))
    summary_files = list(settings.output_dir.glob("*_summary.json"))
    assert len(jsonl_files) == 1
    assert len(summary_files) == 1

    db_path = settings.state_dir / "ingestion.db"
    assert db_path.exists()


def test_stage1_flags_platform_self_link(tmp_path: Path, mini_workbook: Path) -> None:
    settings = _settings(tmp_path, mini_workbook)
    _summary, records = run_stage1(settings)
    grace = next(r for r in records if r.student_name == "Grace")
    assert grace.primary_platform == "platform_self"
    assert any(i.code == "LINK_POINTS_TO_PLATFORM_ITSELF" for i in grace.validation_issues)


def test_stage1_is_deterministic_across_runs(tmp_path: Path, mini_workbook: Path) -> None:
    settings = _settings(tmp_path, mini_workbook)
    summary1, records1 = run_stage1(settings)
    summary2, records2 = run_stage1(settings)
    keys1 = sorted(r.submission_key for r in records1)
    keys2 = sorted(r.submission_key for r in records2)
    assert keys1 == keys2
    assert summary1.platform_distribution == summary2.platform_distribution
