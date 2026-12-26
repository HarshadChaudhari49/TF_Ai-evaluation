from ingestion_agent.access import onedrive_adapter
from ingestion_agent.access.status import ACCESSIBLE_PUBLIC, LOGIN_REQUIRED, MANUAL_REVIEW_REQUIRED

from .access_fakes import FakeTransport, ok, redirect

URL = "https://1drv.ms/b/c/abc123/XYZ"


def test_onedrive_reachable_non_html_is_public() -> None:
    t = FakeTransport()
    t.set("GET", URL, ok(200, {"Content-Type": "application/pdf"}, body=b"%PDF-1.4"))
    result = onedrive_adapter.check(URL, transport=t)
    assert result.access_status == ACCESSIBLE_PUBLIC


def test_onedrive_login_redirect() -> None:
    t = FakeTransport()
    t.set("GET", URL, redirect(302, "https://login.microsoftonline.com/common/oauth2/authorize?x=1"))
    t.set("GET", "https://login.microsoftonline.com/common/oauth2/authorize?x=1", ok(200, {"Content-Type": "text/html"}))
    result = onedrive_adapter.check(URL, transport=t)
    assert result.access_status == LOGIN_REQUIRED
    assert result.authentication_required


def test_onedrive_html_viewer_page_is_manual_review_not_public() -> None:
    t = FakeTransport()
    t.set("GET", URL, ok(200, {"Content-Type": "text/html"}, body=b"<html>viewer</html>"))
    result = onedrive_adapter.check(URL, transport=t)
    assert result.access_status == MANUAL_REVIEW_REQUIRED
    assert result.error_code == "VIEWER_PAGE"
