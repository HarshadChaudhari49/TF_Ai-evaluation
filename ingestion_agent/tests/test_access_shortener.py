from ingestion_agent.access import shortener_adapter
from ingestion_agent.access.status import AccessCheckResult, MANUAL_REVIEW_REQUIRED, NOT_FOUND

from .access_fakes import FakeTransport, ok, redirect

SHORT_URL = "https://go.fliplink.me/view/ABC123"
RESOLVED_URL = "https://drive.google.com/file/d/ZZZZZZZZZZ9999/view"


def test_shortener_resolves_and_redispatches_to_the_real_platform() -> None:
    t = FakeTransport()
    t.set("HEAD", SHORT_URL, redirect(302, RESOLVED_URL))
    # http.probe() follows the whole chain itself, so it also issues a HEAD
    # against the resolved destination before returning - script that too.
    t.set("HEAD", RESOLVED_URL, ok(200, {}))

    calls = []

    def fake_redispatch(resolved_url: str) -> AccessCheckResult:
        calls.append(resolved_url)
        return AccessCheckResult(resolved_url, resolved_url, "google_drive", "ACCESSIBLE_PUBLIC",
                                  200, False, "drive_uc_export", None, None, None)

    result = shortener_adapter.check(SHORT_URL, transport=t, redispatch=fake_redispatch)
    assert calls == [RESOLVED_URL]
    assert result.original_url == SHORT_URL
    assert result.resolved_url == RESOLVED_URL
    assert result.platform == "google_drive"
    assert result.access_status == "ACCESSIBLE_PUBLIC"
    assert result.download_method == "drive_uc_export"


def test_shortener_with_no_redirect_is_manual_review() -> None:
    t = FakeTransport()
    t.set("HEAD", SHORT_URL, ok(200, {}))
    result = shortener_adapter.check(SHORT_URL, transport=t, redispatch=None)
    assert result.access_status == MANUAL_REVIEW_REQUIRED
    assert result.error_code == "NO_REDIRECT_RESOLVED"


def test_shortener_dead_link() -> None:
    t = FakeTransport()
    t.set("HEAD", SHORT_URL, ok(404, {}))
    result = shortener_adapter.check(SHORT_URL, transport=t, redispatch=None)
    assert result.access_status == NOT_FOUND


def test_shortener_blocks_redirect_to_private_ip_via_shared_ssrf_guard() -> None:
    """The redirect-following itself (inside http.probe) already revalidates
    every hop, so a shortener leading to a private address is blocked before
    shortener_adapter even sees a distinct final_url."""
    t = FakeTransport()
    t.set("HEAD", SHORT_URL, redirect(302, "http://169.254.169.254/latest/meta-data/"))
    result = shortener_adapter.check(SHORT_URL, transport=t, redispatch=None)
    assert result.access_status == "ACCESS_CHECK_FAILED"
    assert result.error_code == "UNSAFE_DESTINATION"
