from ingestion_agent.download import http_download as dl
from ingestion_agent.download.http_download import RawDownloadResponse


class FakeDownloadTransport:
    def __init__(self) -> None:
        self._queues: dict[str, list] = {}
        self.calls: list[str] = []

    def set(self, url: str, *items) -> None:
        self._queues[url] = list(items)

    def __call__(self, url: str, timeout: float, max_bytes: int) -> RawDownloadResponse:
        self.calls.append(url)
        queue = self._queues.get(url)
        if not queue:
            raise AssertionError(f"no scripted response for {url}")
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    def call_count(self, url: str) -> int:
        return sum(1 for c in self.calls if c == url)


def ok(status=200, headers=None, location=None, data=b"", truncated=False) -> RawDownloadResponse:
    return RawDownloadResponse(status=status, headers=headers or {}, location=location, data=data, truncated=truncated)


def redirect(status, location) -> RawDownloadResponse:
    return RawDownloadResponse(status=status, headers={"Location": location}, location=location, data=b"", truncated=False)


def test_successful_download() -> None:
    t = FakeDownloadTransport()
    t.set("https://example.org/file.pdf", ok(200, {"Content-Type": "application/pdf"}, data=b"%PDF-1.4 fake"))
    result = dl.download("https://example.org/file.pdf", transport=t)
    assert result.ok
    assert result.status == 200
    assert result.data == b"%PDF-1.4 fake"


def test_download_follows_redirect() -> None:
    t = FakeDownloadTransport()
    t.set("https://example.org/a", redirect(302, "https://example.org/b"))
    t.set("https://example.org/b", ok(200, {}, data=b"content"))
    result = dl.download("https://example.org/a", transport=t)
    assert result.ok
    assert result.final_url == "https://example.org/b"


def test_download_404() -> None:
    t = FakeDownloadTransport()
    t.set("https://example.org/missing.pdf", ok(404, {}))
    result = dl.download("https://example.org/missing.pdf", transport=t)
    assert result.ok  # the HTTP exchange succeeded; it's a 404 response
    assert result.status == 404


def test_download_403() -> None:
    t = FakeDownloadTransport()
    t.set("https://example.org/restricted.pdf", ok(403, {}))
    result = dl.download("https://example.org/restricted.pdf", transport=t)
    assert result.ok
    assert result.status == 403


def test_download_retries_429_then_succeeds() -> None:
    t = FakeDownloadTransport()
    t.set("https://example.org/busy.pdf", ok(429, {}), ok(200, {}, data=b"ok"))
    result = dl.download("https://example.org/busy.pdf", transport=t, max_retries=2)
    assert result.ok
    assert result.status == 200
    assert t.call_count("https://example.org/busy.pdf") == 2


def test_download_retries_500_then_gives_up() -> None:
    t = FakeDownloadTransport()
    t.set("https://example.org/broken.pdf", ok(500, {}), ok(500, {}), ok(500, {}))
    result = dl.download("https://example.org/broken.pdf", transport=t, max_retries=2)
    assert result.ok  # still a real HTTP exchange, just a persistent 500
    assert result.status == 500
    assert t.call_count("https://example.org/broken.pdf") == 3


def test_download_retries_transient_exception() -> None:
    t = FakeDownloadTransport()
    t.set("https://example.org/flaky.pdf", ConnectionError("reset"), ok(200, {}, data=b"ok"))
    result = dl.download("https://example.org/flaky.pdf", transport=t, max_retries=2)
    assert result.ok
    assert result.attempts == 2


def test_download_ssrf_blocked() -> None:
    t = FakeDownloadTransport()
    result = dl.download("http://127.0.0.1/secret", transport=t)
    assert not result.ok
    assert result.error == "UnsafeDestination"
    assert t.calls == []


def test_download_truncated_file_is_reported_not_silently_cut() -> None:
    t = FakeDownloadTransport()
    t.set("https://example.org/huge.pdf", ok(200, {}, data=b"", truncated=True))
    result = dl.download("https://example.org/huge.pdf", max_bytes=100, transport=t)
    assert not result.ok
    assert result.error == "FileTooLarge"


def test_download_too_many_redirects() -> None:
    t = FakeDownloadTransport()
    for i in range(6):
        t.set(f"https://example.org/{i}", redirect(302, f"https://example.org/{i+1}"))
    result = dl.download("https://example.org/0", transport=t, max_redirects=5)
    assert not result.ok
    assert result.error == "TooManyRedirects"
