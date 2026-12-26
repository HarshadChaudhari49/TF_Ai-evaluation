from ingestion_agent.access import github_adapter
from ingestion_agent.access.status import (
    ACCESSIBLE_PUBLIC, INVALID_URL, NOT_FOUND, RESTRICTED, TEMPORARILY_UNAVAILABLE,
)

from .access_fakes import FakeTransport, ok

REPO_URL = "https://github.com/octocat/Hello-World"
API_URL = "https://api.github.com/repos/octocat/Hello-World"
BLOB_URL = "https://github.com/octocat/Hello-World/blob/master/README.md"
RAW_URL = "https://raw.githubusercontent.com/octocat/Hello-World/master/README.md"


def test_public_repo() -> None:
    t = FakeTransport()
    t.set("GET", API_URL, ok(200, {"Content-Type": "application/json"}, body=b'{"id": 1}'))
    result = github_adapter.check(REPO_URL, transport=t)
    assert result.access_status == ACCESSIBLE_PUBLIC
    assert result.download_method == "github_api_repo"


def test_repo_404_is_ambiguous_but_reported_as_not_found() -> None:
    t = FakeTransport()
    t.set("GET", API_URL, ok(404, {}))
    result = github_adapter.check(REPO_URL, transport=t)
    assert result.access_status == NOT_FOUND
    assert "ambiguous" in result.error_detail.lower()


def test_repo_403_with_rate_limit_headers_is_temporarily_unavailable_not_restricted() -> None:
    """GitHub signals its own rate limit via X-RateLimit-Remaining: 0 - this
    must never be mistaken for a genuine permission error (confirmed as a
    real-world misclassification in Stage 2B/2C)."""
    t = FakeTransport()
    t.set("GET", API_URL, ok(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1797869375"}))
    result = github_adapter.check(REPO_URL, transport=t)
    assert result.access_status == TEMPORARILY_UNAVAILABLE
    assert result.error_code == "RATE_LIMITED"
    assert not result.authentication_required
    assert "rate limit" in result.error_detail.lower()


def test_repo_403_with_rate_limit_message_in_body_is_temporarily_unavailable() -> None:
    """Covers the secondary/abuse rate limit, which doesn't always zero out
    X-RateLimit-Remaining but does say so in the response body."""
    t = FakeTransport()
    t.set("GET", API_URL, ok(403, {}, body=b'{"message": "API rate limit exceeded for 1.2.3.4."}'))
    result = github_adapter.check(REPO_URL, transport=t)
    assert result.access_status == TEMPORARILY_UNAVAILABLE
    assert result.error_code == "RATE_LIMITED"


def test_repo_403_without_rate_limit_signal_is_genuinely_restricted() -> None:
    """A 403 with quota remaining and no rate-limit message is a real
    permission/abuse-detection block, not quota exhaustion."""
    t = FakeTransport()
    t.set("GET", API_URL, ok(403, {"X-RateLimit-Remaining": "42"}, body=b'{"message": "Forbidden"}'))
    result = github_adapter.check(REPO_URL, transport=t)
    assert result.access_status == RESTRICTED
    assert result.authentication_required
    assert result.error_code != "RATE_LIMITED"


def test_repo_403_with_no_rate_limit_headers_at_all_is_restricted() -> None:
    """No X-RateLimit-Remaining header present and no rate-limit wording in
    the body: treated as genuinely restricted, not assumed to be quota."""
    t = FakeTransport()
    t.set("GET", API_URL, ok(403, {}))
    result = github_adapter.check(REPO_URL, transport=t)
    assert result.access_status == RESTRICTED
    assert result.error_code != "RATE_LIMITED"


def test_blob_url_checked_via_raw_head() -> None:
    t = FakeTransport()
    t.set("HEAD", RAW_URL, ok(200, {"Content-Type": "text/plain"}))
    result = github_adapter.check(BLOB_URL, transport=t)
    assert result.access_status == ACCESSIBLE_PUBLIC
    assert result.download_method == "github_raw"


def test_raw_url_not_found() -> None:
    t = FakeTransport()
    t.set("HEAD", RAW_URL, ok(404, {}))
    result = github_adapter.check(RAW_URL, transport=t)
    assert result.access_status == NOT_FOUND


def test_malformed_github_url() -> None:
    result = github_adapter.check("https://github.com/just-a-user", transport=FakeTransport())
    assert result.access_status == INVALID_URL


def test_rate_limit_signal_helper_directly() -> None:
    from ingestion_agent.access.http_utils import ProbeResult

    exhausted = ProbeResult(True, 403, API_URL, {"X-RateLimit-Remaining": "0"}, b"", (API_URL,))
    limited, detail = github_adapter.rate_limit_signal(exhausted)
    assert limited and "rate limit" in detail.lower()

    not_limited = ProbeResult(True, 403, API_URL, {"X-RateLimit-Remaining": "10"}, b'{"message":"Forbidden"}', (API_URL,))
    limited, _ = github_adapter.rate_limit_signal(not_limited)
    assert not limited

    body_signal = ProbeResult(True, 403, API_URL, {}, b"rate limit exceeded for your IP", (API_URL,))
    limited, _ = github_adapter.rate_limit_signal(body_signal)
    assert limited
