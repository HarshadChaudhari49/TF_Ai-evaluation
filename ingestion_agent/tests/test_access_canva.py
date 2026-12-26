from ingestion_agent.access import canva_adapter
from ingestion_agent.access.status import LOGIN_REQUIRED, MANUAL_REVIEW_REQUIRED, NOT_FOUND

from .access_fakes import FakeTransport, ok

URL = "https://canva.link/abc123"


def test_canva_login_marker_detected() -> None:
    t = FakeTransport()
    t.set("GET", URL, ok(200, {"Content-Type": "text/html"}, body=b"<html>Log in to Canva to view this design</html>"))
    result = canva_adapter.check(URL, transport=t)
    assert result.access_status == LOGIN_REQUIRED


def test_canva_default_is_manual_review_not_a_false_public_claim() -> None:
    t = FakeTransport()
    t.set("GET", URL, ok(200, {"Content-Type": "text/html"}, body=b"<html><div id='root'></div></html>"))
    result = canva_adapter.check(URL, transport=t)
    assert result.access_status == MANUAL_REVIEW_REQUIRED
    assert result.error_code == "JS_RENDERED_PAGE"


def test_canva_not_found() -> None:
    t = FakeTransport()
    t.set("GET", URL, ok(404, {}))
    result = canva_adapter.check(URL, transport=t)
    assert result.access_status == NOT_FOUND
