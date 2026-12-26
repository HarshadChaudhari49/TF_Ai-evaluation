from ingestion_agent.access import http_utils as http

from .access_fakes import FakeTransport, ok, redirect


def test_probe_simple_success() -> None:
    t = FakeTransport()
    t.set("GET", "https://example.org/doc.pdf", ok(200, {"Content-Type": "application/pdf"}, body=b"%PDF-1.4"))
    result = http.probe("https://example.org/doc.pdf", transport=t)
    assert result.ok
    assert result.status == 200
    assert result.final_url == "https://example.org/doc.pdf"
    assert result.redirect_chain == ("https://example.org/doc.pdf",)


def test_probe_follows_redirect_to_final_response() -> None:
    t = FakeTransport()
    t.set("GET", "https://example.org/a", redirect(302, "https://example.org/b"))
    t.set("GET", "https://example.org/b", ok(200, {"Content-Type": "text/html"}, body=b"<html></html>"))
    result = http.probe("https://example.org/a", transport=t)
    assert result.ok
    assert result.final_url == "https://example.org/b"
    assert result.redirect_chain == ("https://example.org/a", "https://example.org/b")


def test_probe_blocks_ssrf_to_loopback_literal() -> None:
    t = FakeTransport()  # never called: blocked before any transport call
    result = http.probe("http://127.0.0.1/admin", transport=t)
    assert not result.ok
    assert result.error == "UnsafeDestination"
    assert t.calls == []


def test_probe_blocks_ssrf_redirect_to_private_ip() -> None:
    t = FakeTransport()
    t.set("GET", "https://example.org/a", redirect(302, "http://10.0.0.5/secret"))
    result = http.probe("https://example.org/a", transport=t)
    assert not result.ok
    assert result.error == "UnsafeDestination"
    # the first (safe) hop was reached; the unsafe second hop was never requested
    assert t.calls == [("GET", "https://example.org/a")]


def test_probe_blocks_ssrf_redirect_to_link_local_metadata_endpoint() -> None:
    t = FakeTransport()
    t.set("GET", "https://example.org/a", redirect(302, "http://169.254.169.254/latest/meta-data/"))
    result = http.probe("https://example.org/a", transport=t)
    assert not result.ok
    assert result.error == "UnsafeDestination"


def test_probe_rejects_non_http_scheme() -> None:
    t = FakeTransport()
    result = http.probe("ftp://example.org/file", transport=t)
    assert not result.ok
    assert result.error == "UnsafeDestination"
    assert t.calls == []


def test_probe_too_many_redirects() -> None:
    t = FakeTransport()
    t.set("GET", "https://example.org/0", redirect(302, "https://example.org/1"))
    t.set("GET", "https://example.org/1", redirect(302, "https://example.org/2"))
    t.set("GET", "https://example.org/2", redirect(302, "https://example.org/3"))
    t.set("GET", "https://example.org/3", redirect(302, "https://example.org/4"))
    t.set("GET", "https://example.org/4", redirect(302, "https://example.org/5"))
    t.set("GET", "https://example.org/5", redirect(302, "https://example.org/6"))
    result = http.probe("https://example.org/0", transport=t, max_redirects=5)
    assert not result.ok
    assert result.error == "TooManyRedirects"


def test_probe_retries_transient_exception_then_succeeds() -> None:
    t = FakeTransport()
    t.set("GET", "https://example.org/flaky", ConnectionError("reset"), ok(200, {}, body=b"ok"))
    result = http.probe("https://example.org/flaky", transport=t, max_retries=2)
    assert result.ok
    assert result.status == 200
    assert result.attempts == 2


def test_probe_gives_up_after_max_retries_on_exception() -> None:
    t = FakeTransport()
    t.set("GET", "https://example.org/dead", ConnectionError("a"), ConnectionError("b"), ConnectionError("c"))
    result = http.probe("https://example.org/dead", transport=t, max_retries=2)
    assert not result.ok
    assert result.error == "ConnectionError"
    assert t.call_count("GET", "https://example.org/dead") == 3


def test_probe_retries_transient_status_then_succeeds() -> None:
    t = FakeTransport()
    t.set("GET", "https://example.org/busy", ok(503, {}), ok(200, {}, body=b"ok"))
    result = http.probe("https://example.org/busy", transport=t, max_retries=2)
    assert result.ok
    assert result.status == 200
    assert t.call_count("GET", "https://example.org/busy") == 2


def test_probe_does_not_retry_permanent_404() -> None:
    t = FakeTransport()
    t.set("GET", "https://example.org/missing", ok(404, {}))
    result = http.probe("https://example.org/missing", transport=t, max_retries=2)
    assert result.ok  # the HTTP exchange succeeded; it's just a 404
    assert result.status == 404
    assert t.call_count("GET", "https://example.org/missing") == 1


def test_probe_sanitizes_unescaped_space_in_redirect_location() -> None:
    """Confirmed against a real OneDrive response in Stage 2B: a server can send
    a Location header with a raw, un-escaped space (e.g. inside an embedded
    filename) that http.client's real transport would reject outright."""
    t = FakeTransport()
    t.set("GET", "https://example.org/a", redirect(302, "https://example.org/b?file=My File.pptx"))
    t.set("GET", "https://example.org/b?file=My%20File.pptx", ok(200, {}, body=b"ok"))
    result = http.probe("https://example.org/a", transport=t)
    assert result.ok
    assert result.final_url == "https://example.org/b?file=My%20File.pptx"


def test_probe_timeout_reported_as_transient_failure() -> None:
    t = FakeTransport()
    t.set("GET", "https://example.org/slow", TimeoutError("timed out"), TimeoutError("timed out"), TimeoutError("timed out"))
    result = http.probe("https://example.org/slow", transport=t, max_retries=2)
    assert not result.ok
    assert result.error == "TimeoutError"
