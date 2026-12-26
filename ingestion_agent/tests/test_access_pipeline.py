from pathlib import Path

from ingestion_agent import access_pipeline
from ingestion_agent.records import IngestedSubmission, LinkRecord
from ingestion_agent.settings import Settings


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        source_workbook=tmp_path / "unused.xlsx",
        output_dir=tmp_path / "output",
        state_dir=tmp_path / "state",
        own_platform_host="technoindia.talentfarm.ai",
    )


def _submission(row: int, key: str, url: str, usable: bool = True) -> IngestedSubmission:
    return IngestedSubmission(
        source_file="unused.xlsx", source_row=row, submission_key=key, student_id=f"s{row}",
        student_name=f"Student {row}", team_name=f"Team {row}", ps_id="ps-1", ps_name="PS One",
        submission_name="Submission 1: Introduction to Design Thinking", assignment_number=1,
        raw_link_cell=url, links=[LinkRecord(url=url, platform="google_drive", is_primary=True)] if url else [],
        primary_platform="google_drive" if url else None, non_text_id_cells=[], validation_issues=[],
        is_usable=usable, ingested_at=IngestedSubmission.now(),
    )


def test_select_batch_respects_batch_size(tmp_path: Path) -> None:
    submissions = [_submission(i, f"key{i}", f"https://drive.google.com/file/d/X{i}X/view") for i in range(10)]
    import ingestion_agent.access_store as access_store
    with access_store.AccessStore(tmp_path / "access.db") as store:
        batch, skipped = access_pipeline.select_batch(submissions, 5, store, force=False)
    assert len(batch) == 5
    assert skipped == 0


def test_select_batch_excludes_unusable_and_linkless(tmp_path: Path) -> None:
    submissions = [
        _submission(1, "k1", "https://drive.google.com/file/d/X1X/view"),
        _submission(2, "k2", "", usable=False),
        _submission(3, "k3", "https://drive.google.com/file/d/X3X/view"),
    ]
    import ingestion_agent.access_store as access_store
    with access_store.AccessStore(tmp_path / "access.db") as store:
        batch, skipped = access_pipeline.select_batch(submissions, None, store, force=False)
    assert {s.source_row for s in batch} == {1, 3}


def test_run_stage2_writes_outputs_and_persists_state(tmp_path: Path, monkeypatch) -> None:
    submissions = [_submission(i, f"key{i}", f"https://drive.google.com/file/d/X{i}X/view") for i in range(3)]
    settings = _settings(tmp_path)

    from ingestion_agent.access.status import AccessCheckResult

    def fake_check_url(url, *, own_platform_host="", transport=None):
        return AccessCheckResult(url, url, "google_drive", "ACCESSIBLE_PUBLIC", 200, False,
                                  "drive_uc_export", None, None, None)

    monkeypatch.setattr(access_pipeline, "check_url", fake_check_url)

    summary, records = access_pipeline.run_stage2(settings, submissions, batch_size=10, max_concurrency=2)
    assert summary.checked == 3
    assert summary.eligible_for_checking == 3
    assert summary.status_counts == {"ACCESSIBLE_PUBLIC": 3}
    assert len(list(settings.output_dir.glob("stage2_*.jsonl"))) == 1
    assert len(list(settings.output_dir.glob("stage2_*_summary.json"))) == 1
    assert (settings.state_dir / "access.db").exists()
    assert [r.source_row for r in records] == [0, 1, 2]  # written in source-row order


def test_run_stage2_skips_already_checked_on_second_run(tmp_path: Path, monkeypatch) -> None:
    submissions = [_submission(i, f"key{i}", f"https://drive.google.com/file/d/X{i}X/view") for i in range(5)]
    settings = _settings(tmp_path)

    from ingestion_agent.access.status import AccessCheckResult

    def fake_check_url(url, *, own_platform_host="", transport=None):
        return AccessCheckResult(url, url, "google_drive", "ACCESSIBLE_PUBLIC", 200, False,
                                  "drive_uc_export", None, None, None)

    monkeypatch.setattr(access_pipeline, "check_url", fake_check_url)

    summary1, _ = access_pipeline.run_stage2(settings, submissions, batch_size=3)
    assert summary1.checked == 3
    assert summary1.skipped_already_checked == 0

    summary2, records2 = access_pipeline.run_stage2(settings, submissions, batch_size=10)
    assert summary2.checked == 2  # only the 2 not covered by the first run
    assert summary2.skipped_already_checked == 3


def test_run_stage2_force_rechecks_everything(tmp_path: Path, monkeypatch) -> None:
    submissions = [_submission(i, f"key{i}", f"https://drive.google.com/file/d/X{i}X/view") for i in range(3)]
    settings = _settings(tmp_path)

    from ingestion_agent.access.status import AccessCheckResult

    def fake_check_url(url, *, own_platform_host="", transport=None):
        return AccessCheckResult(url, url, "google_drive", "ACCESSIBLE_PUBLIC", 200, False,
                                  "drive_uc_export", None, None, None)

    monkeypatch.setattr(access_pipeline, "check_url", fake_check_url)

    access_pipeline.run_stage2(settings, submissions, batch_size=10)
    summary2, _ = access_pipeline.run_stage2(settings, submissions, batch_size=10, force=True)
    assert summary2.checked == 3
    assert summary2.skipped_already_checked == 0


def test_one_failing_link_does_not_abort_the_batch(tmp_path: Path, monkeypatch) -> None:
    submissions = [_submission(i, f"key{i}", f"https://drive.google.com/file/d/X{i}X/view") for i in range(4)]
    settings = _settings(tmp_path)

    from ingestion_agent.access.status import AccessCheckResult

    def flaky_check_url(url, *, own_platform_host="", transport=None):
        if url.endswith("X2X/view"):
            raise RuntimeError("adapter bug")
        return AccessCheckResult(url, url, "google_drive", "ACCESSIBLE_PUBLIC", 200, False,
                                  "drive_uc_export", None, None, None)

    monkeypatch.setattr(access_pipeline, "check_url", flaky_check_url)

    summary, records = access_pipeline.run_stage2(settings, submissions, batch_size=10, max_concurrency=2)
    assert summary.checked == 4  # all 4 produced a record, including the one that raised
    assert summary.failed_unexpectedly == 1
    failed = [r for r in records if r.error_code == "UNEXPECTED_EXCEPTION"]
    assert len(failed) == 1
    assert failed[0].access_status == "ACCESS_CHECK_FAILED"
