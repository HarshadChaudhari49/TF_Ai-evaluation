from ingestion_agent.access import google_adapter
from ingestion_agent.access.status import (
    ACCESSIBLE_EXPORT_REQUIRED, ACCESSIBLE_PUBLIC, INVALID_URL, LOGIN_REQUIRED,
    MANUAL_REVIEW_REQUIRED, NOT_FOUND, RESTRICTED,
)

from .access_fakes import FakeTransport, ok, redirect

DRIVE_URL = "https://drive.google.com/file/d/ABCDEFGHIJ1234/view"
DRIVE_DIRECT = "https://drive.google.com/uc?export=download&id=ABCDEFGHIJ1234"
DOC_URL = "https://docs.google.com/document/d/ABCDEFGHIJ1234/edit"
DOC_EXPORT = "https://docs.google.com/document/d/ABCDEFGHIJ1234/export?format=pdf"
SLIDES_URL = "https://docs.google.com/presentation/d/ABCDEFGHIJ1234/edit"
SLIDES_EXPORT = "https://docs.google.com/presentation/d/ABCDEFGHIJ1234/export?format=pdf"
SHEETS_URL = "https://docs.google.com/spreadsheets/d/ABCDEFGHIJ1234/edit"
SHEETS_EXPORT = "https://docs.google.com/spreadsheets/d/ABCDEFGHIJ1234/export?format=xlsx"


def test_drive_file_publicly_downloadable() -> None:
    t = FakeTransport()
    t.set("GET", DRIVE_DIRECT, ok(200, {"Content-Type": "application/pdf"}, body=b"%PDF-1.4"))
    result = google_adapter.check(DRIVE_URL, transport=t)
    assert result.access_status == ACCESSIBLE_PUBLIC
    assert result.download_method == "drive_uc_export"
    assert not result.authentication_required


def test_drive_file_restricted_returns_access_denied_html_with_200() -> None:
    t = FakeTransport()
    t.set("GET", DRIVE_DIRECT, ok(200, {"Content-Type": "text/html"}, body=b"<html>You need access</html>"))
    result = google_adapter.check(DRIVE_URL, transport=t)
    assert result.access_status == RESTRICTED
    assert result.authentication_required


def test_drive_file_redirects_to_signin() -> None:
    t = FakeTransport()
    t.set("GET", DRIVE_DIRECT, redirect(302, "https://accounts.google.com/signin?continue=..."))
    t.set("GET", "https://accounts.google.com/signin?continue=...",
          ok(200, {"Content-Type": "text/html"}, body=b"<html>sign in</html>"))
    result = google_adapter.check(DRIVE_URL, transport=t)
    assert result.access_status == LOGIN_REQUIRED
    assert result.authentication_required


def test_drive_file_not_found() -> None:
    t = FakeTransport()
    t.set("GET", DRIVE_DIRECT, ok(404, {}))
    result = google_adapter.check(DRIVE_URL, transport=t)
    assert result.access_status == NOT_FOUND


def test_drive_large_file_virus_scan_interstitial_is_manual_review() -> None:
    t = FakeTransport()
    t.set("GET", DRIVE_DIRECT, ok(200, {"Content-Type": "text/html"}, body=b"Google Drive can't scan this file for viruses."))
    result = google_adapter.check(DRIVE_URL, transport=t)
    assert result.access_status == MANUAL_REVIEW_REQUIRED
    assert result.error_code == "VIRUS_SCAN_INTERSTITIAL"


def test_invalid_drive_url() -> None:
    result = google_adapter.check("https://drive.google.com/not-a-real-pattern", transport=FakeTransport())
    assert result.access_status == INVALID_URL


def test_folder_link_is_manual_review_without_any_probe() -> None:
    t = FakeTransport()
    result = google_adapter.check("https://drive.google.com/drive/folders/ABCDEFGHIJ1234", transport=t)
    assert result.access_status == MANUAL_REVIEW_REQUIRED
    assert t.calls == []


def test_google_doc_export_required() -> None:
    t = FakeTransport()
    t.set("GET", DOC_EXPORT, ok(200, {"Content-Type": "application/pdf"}, body=b"%PDF-1.4"))
    result = google_adapter.check(DOC_URL, transport=t)
    assert result.access_status == ACCESSIBLE_EXPORT_REQUIRED
    assert result.download_method == "docs_export_pdf"
    assert result.platform == "google_docs"


def test_google_slides_export_required() -> None:
    t = FakeTransport()
    t.set("GET", SLIDES_EXPORT, ok(200, {"Content-Type": "application/pdf"}, body=b"%PDF-1.4"))
    result = google_adapter.check(SLIDES_URL, transport=t)
    assert result.access_status == ACCESSIBLE_EXPORT_REQUIRED
    assert result.download_method == "slides_export_pdf"
    assert result.platform == "google_slides"


def test_google_sheets_export_required() -> None:
    t = FakeTransport()
    t.set("GET", SHEETS_EXPORT, ok(200, {"Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}))
    result = google_adapter.check(SHEETS_URL, transport=t)
    assert result.access_status == ACCESSIBLE_EXPORT_REQUIRED
    assert result.download_method == "sheets_export_xlsx"
    assert result.platform == "google_sheets"


def test_google_doc_export_denied() -> None:
    t = FakeTransport()
    t.set("GET", DOC_EXPORT, ok(200, {"Content-Type": "text/html"}, body=b"You need access"))
    result = google_adapter.check(DOC_URL, transport=t)
    assert result.access_status == RESTRICTED
