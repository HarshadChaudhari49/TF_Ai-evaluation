from pathlib import Path

import pymupdf

from ingestion_agent import download_pipeline as dp
from ingestion_agent.download.http_download import DownloadResult
from ingestion_agent.download_settings import DownloadSettings
from ingestion_agent.records import IngestedSubmission, LinkRecord


def _settings(tmp_path: Path) -> DownloadSettings:
    return DownloadSettings(
        output_dir=tmp_path / "output", state_dir=tmp_path / "state", download_dir=tmp_path / "downloads",
        libreoffice_path=None, max_download_bytes=60_000_000,
    )


def _submission(row: int, key: str, usable: bool = True) -> IngestedSubmission:
    url = f"https://drive.google.com/file/d/X{row}X/view"
    return IngestedSubmission(
        source_file="unused.xlsx", source_row=row, submission_key=key, student_id=f"s{row}",
        student_name=f"Student {row}", team_name=f"Team {row}", ps_id="ps-1", ps_name="PS One",
        submission_name="Submission 1: Introduction to Design Thinking", assignment_number=1,
        raw_link_cell=url, links=[LinkRecord(url=url, platform="google_drive", is_primary=True)],
        primary_platform="google_drive", non_text_id_cells=[], validation_issues=[],
        is_usable=usable, ingested_at=IngestedSubmission.now(),
    )


def _access_record(key: str, row: int, status: str, resolved: str | None = None) -> dict:
    return {
        "schema_version": "access.v1", "submission_key": key, "source_row": row,
        "original_url": f"https://drive.google.com/file/d/X{row}X/view", "normalized_url": "",
        "platform": "google_drive", "access_status": status, "http_status": 200,
        "authentication_required": False, "download_method": "drive_uc_export",
        "resolved_url": resolved or f"https://drive.usercontent.google.com/download?id=X{row}X",
        "checked_at": "2026-01-01T00:00:00+00:00",
        "error_code": None, "error_detail": None,
    }


def _real_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def test_effective_download_url_rederives_fresh_docs_export_instead_of_stale_signed_url() -> None:
    """Confirmed against real data: Stage 2's cached resolved_url for a Docs/
    Slides/Sheets export is a short-lived signed link that can expire before
    Stage 3 runs. The stable export endpoint must be re-derived from
    original_url instead of trusting the cached signed one."""
    access = {
        "original_url": "https://docs.google.com/presentation/d/ABCDEFGHIJ1234567890/edit?usp=sharing",
        "download_method": "slides_export_pdf",
        "resolved_url": "https://doc-00-expired-signed-url.googleusercontent.com/export/abc/xyz/123456/token?format=pdf",
    }
    url = dp._effective_download_url(access)
    assert url == "https://docs.google.com/presentation/d/ABCDEFGHIJ1234567890/export?format=pdf"


def test_effective_download_url_keeps_drive_resolved_url_as_is() -> None:
    """Drive's cached resolved_url does not have the expiry problem (confirmed
    in the pilot: all 18 Drive downloads succeeded using it as-is) - no
    re-derivation needed or done for drive_uc_export."""
    access = {
        "original_url": "https://drive.google.com/file/d/ABCDEFGHIJ1234567890/view",
        "download_method": "drive_uc_export",
        "resolved_url": "https://drive.usercontent.google.com/download?id=ABCDEFGHIJ1234567890&export=download",
    }
    url = dp._effective_download_url(access)
    assert url == access["resolved_url"]


def test_select_eligible_excludes_non_eligible_statuses() -> None:
    subs = [_submission(1, "k1"), _submission(2, "k2"), _submission(3, "k3"), _submission(4, "k4")]
    access = {
        "k1": _access_record("k1", 1, "ACCESSIBLE_PUBLIC"),
        "k2": _access_record("k2", 2, "MANUAL_REVIEW_REQUIRED"),
        "k3": _access_record("k3", 3, "LOGIN_REQUIRED"),
        "k4": _access_record("k4", 4, "RESTRICTED"),
    }
    eligible = dp.select_eligible(subs, access)
    assert [s.submission_key for s, _ in eligible] == ["k1"]


def test_process_one_refuses_ineligible_status_without_any_network_call(tmp_path, monkeypatch) -> None:
    called = []
    monkeypatch.setattr(dp.http_download, "download", lambda *a, **k: called.append(1) or DownloadResult(True, 200, "", {}, b"%PDF-"))
    settings = _settings(tmp_path)
    sub = _submission(1, "k1")
    access = _access_record("k1", 1, "MANUAL_REVIEW_REQUIRED")
    rec = dp._process_one(sub, access, settings)
    assert rec.download_status == "SKIPPED_NOT_ELIGIBLE"
    assert called == []


def test_process_one_successful_pdf_passthrough(tmp_path, monkeypatch) -> None:
    pdf_bytes = _real_pdf_bytes()
    monkeypatch.setattr(dp.http_download, "download",
                         lambda *a, **k: DownloadResult(True, 200, "https://final", {"Content-Type": "application/pdf"}, pdf_bytes))
    settings = _settings(tmp_path)
    sub = _submission(1, "k1")
    access = _access_record("k1", 1, "ACCESSIBLE_PUBLIC")
    rec = dp._process_one(sub, access, settings)

    assert rec.download_status == "SUCCESS"
    assert rec.detected_file_type == "pdf"
    assert rec.conversion_status == "NOT_NEEDED"
    assert rec.validation_status == "VALID"
    assert rec.pdf_page_count == 1
    assert rec.final_pdf_path is not None
    assert Path(rec.final_pdf_path).read_bytes() == pdf_bytes
    assert Path(rec.original_file_path).exists()
    # identity carried through unchanged
    assert rec.student_id == "s1" and rec.team_name == "Team 1" and rec.ps_id == "ps-1"


def test_process_one_image_gets_converted(tmp_path, monkeypatch) -> None:
    import base64
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
    monkeypatch.setattr(dp.http_download, "download",
                         lambda *a, **k: DownloadResult(True, 200, "https://final", {"Content-Type": "image/png"}, png))
    settings = _settings(tmp_path)
    rec = dp._process_one(_submission(1, "k1"), _access_record("k1", 1, "ACCESSIBLE_PUBLIC"), settings)

    assert rec.detected_file_type == "png"
    assert rec.conversion_status == "SUCCESS"
    assert rec.validation_status == "VALID"
    assert rec.converted_pdf_path is not None
    assert rec.final_pdf_path is not None
    assert Path(rec.original_file_path).read_bytes() == png  # original preserved unmodified


def test_process_one_unsupported_format_is_explicit(tmp_path, monkeypatch) -> None:
    # invalid UTF-8 (no null byte, so it doesn't short-circuit on that check
    # alone) and no recognised magic bytes: falls through to UNKNOWN.
    monkeypatch.setattr(dp.http_download, "download",
                         lambda *a, **k: DownloadResult(True, 200, "https://final", {}, b"\x80\x81\x82\x83\xfe\xff"))
    settings = _settings(tmp_path)
    rec = dp._process_one(_submission(1, "k1"), _access_record("k1", 1, "ACCESSIBLE_PUBLIC"), settings)

    assert rec.download_status == "SUCCESS"  # the download itself worked
    assert rec.detected_file_type == "unknown"
    assert rec.conversion_status == "UNSUPPORTED_FORMAT"
    assert rec.validation_status == "NOT_ATTEMPTED"
    assert rec.final_pdf_path is None
    assert rec.error_code == "UNSUPPORTED_FORMAT"


def test_process_one_empty_download_is_explicit(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(dp.http_download, "download",
                         lambda *a, **k: DownloadResult(True, 200, "https://final", {}, b""))
    settings = _settings(tmp_path)
    rec = dp._process_one(_submission(1, "k1"), _access_record("k1", 1, "ACCESSIBLE_PUBLIC"), settings)
    assert rec.detected_file_type == "empty"
    assert rec.conversion_status == "UNSUPPORTED_FORMAT"


def test_process_one_corrupted_pdf_fails_validation_not_silently_accepted(tmp_path, monkeypatch) -> None:
    corrupted = b"%PDF-1.4\n" + b"\x00" * 200  # right magic bytes, unparseable body
    monkeypatch.setattr(dp.http_download, "download",
                         lambda *a, **k: DownloadResult(True, 200, "https://final", {}, corrupted))
    settings = _settings(tmp_path)
    rec = dp._process_one(_submission(1, "k1"), _access_record("k1", 1, "ACCESSIBLE_PUBLIC"), settings)
    assert rec.conversion_status == "NOT_NEEDED"
    assert rec.validation_status == "INVALID_UNPARSEABLE"
    assert rec.final_pdf_path is None  # never promoted to final.pdf despite passing the magic-byte check


def test_process_one_download_failure_skips_conversion_and_validation(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(dp.http_download, "download",
                         lambda *a, **k: DownloadResult(False, None, "", {}, b"", error="TimeoutError", error_detail="timed out"))
    settings = _settings(tmp_path)
    rec = dp._process_one(_submission(1, "k1"), _access_record("k1", 1, "ACCESSIBLE_PUBLIC"), settings)
    assert rec.download_status == "FAILED"
    assert rec.conversion_status == "SKIPPED_DOWNLOAD_FAILED"
    assert rec.validation_status == "NOT_ATTEMPTED"
    assert rec.error_code == "TimeoutError"


def test_duplicate_submission_protection_and_resume(tmp_path, monkeypatch) -> None:
    pdf_bytes = _real_pdf_bytes()
    monkeypatch.setattr(dp.http_download, "download",
                         lambda *a, **k: DownloadResult(True, 200, "https://final", {}, pdf_bytes))
    settings = _settings(tmp_path)
    subs = [_submission(i, f"k{i}") for i in range(5)]
    access = {f"k{i}": _access_record(f"k{i}", i, "ACCESSIBLE_PUBLIC") for i in range(5)}

    summary1, records1 = dp.run_stage3(settings, subs, access, batch_size=3)
    assert summary1.checked == 3
    assert summary1.skipped_already_checked == 0

    # simulates resuming after an interruption: same inputs, new run - only the
    # remainder gets processed, nothing already-done is repeated (no duplicates)
    summary2, records2 = dp.run_stage3(settings, subs, access, batch_size=10)
    assert summary2.checked == 2
    assert summary2.skipped_already_checked == 3

    keys1 = {r.submission_key for r in records1}
    keys2 = {r.submission_key for r in records2}
    assert not (keys1 & keys2)  # zero overlap: nothing processed twice
    assert keys1 | keys2 == {f"k{i}" for i in range(5)}


def test_one_failure_does_not_abort_the_batch(tmp_path, monkeypatch) -> None:
    def flaky(url, *a, **k):
        if "X2X" in url:
            raise RuntimeError("simulated bug")
        return DownloadResult(True, 200, "https://final", {}, _real_pdf_bytes())

    monkeypatch.setattr(dp.http_download, "download", flaky)
    settings = _settings(tmp_path)
    subs = [_submission(i, f"k{i}") for i in range(4)]
    access = {f"k{i}": _access_record(f"k{i}", i, "ACCESSIBLE_PUBLIC") for i in range(4)}

    summary, records = dp.run_stage3(settings, subs, access, batch_size=10)
    assert summary.checked == 4
    assert summary.failed_unexpectedly == 1
    failed = [r for r in records if r.error_code == "UNEXPECTED_EXCEPTION"]
    assert len(failed) == 1


def test_identity_fields_preserved_through_pipeline(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(dp.http_download, "download",
                         lambda *a, **k: DownloadResult(True, 200, "https://final", {}, _real_pdf_bytes()))
    settings = _settings(tmp_path)
    sub = _submission(7, "unique-key-7")
    access = _access_record("unique-key-7", 7, "ACCESSIBLE_PUBLIC")
    rec = dp._process_one(sub, access, settings)
    assert rec.submission_key == "unique-key-7"
    assert rec.source_row == 7
    assert rec.student_id == "s7"
    assert rec.student_name == "Student 7"
    assert rec.team_name == "Team 7"
    assert rec.ps_id == "ps-1"
    assert rec.ps_name == "PS One"
