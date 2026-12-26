from ingestion_agent.access import direct_adapter
from ingestion_agent.access.status import ACCESSIBLE_PUBLIC, MANUAL_REVIEW_REQUIRED, NOT_FOUND, TEMPORARILY_UNAVAILABLE

from .access_fakes import FakeTransport, ok

PDF_URL = "https://example.org/sample-assignment.pdf"
HTML_URL = "https://example.org/landing-page"


def test_direct_pdf_link_is_public() -> None:
    t = FakeTransport()
    t.set("GET", PDF_URL, ok(200, {"Content-Type": "application/pdf"}, body=b"%PDF-1.4"))
    result = direct_adapter.check(PDF_URL, transport=t)
    assert result.access_status == ACCESSIBLE_PUBLIC
    assert result.download_method == "direct_http"


def test_html_viewer_page_is_not_classified_as_a_successful_download() -> None:
    t = FakeTransport()
    t.set("GET", HTML_URL, ok(200, {"Content-Type": "text/html"}, body=b"<html>hello</html>"))
    result = direct_adapter.check(HTML_URL, transport=t)
    assert result.access_status == MANUAL_REVIEW_REQUIRED
    assert result.error_code == "HTML_PAGE_NOT_DOCUMENT"


def test_404() -> None:
    t = FakeTransport()
    t.set("GET", PDF_URL, ok(404, {}))
    result = direct_adapter.check(PDF_URL, transport=t)
    assert result.access_status == NOT_FOUND


def test_persistent_5xx_is_temporarily_unavailable() -> None:
    t = FakeTransport()
    t.set("GET", PDF_URL, ok(503, {}), ok(503, {}), ok(503, {}))
    result = direct_adapter.check(PDF_URL, transport=t)
    assert result.access_status == TEMPORARILY_UNAVAILABLE
