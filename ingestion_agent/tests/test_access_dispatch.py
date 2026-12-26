from ingestion_agent.access.dispatch import check_url
from ingestion_agent.access.status import MANUAL_REVIEW_REQUIRED, UNSUPPORTED_PLATFORM
from ingestion_agent.links import classify_cell

from .access_fakes import FakeTransport, ok


def test_dispatch_routes_drive_to_google_adapter() -> None:
    t = FakeTransport()
    t.set("GET", "https://drive.google.com/uc?export=download&id=ABCDEFGHIJ1234",
          ok(200, {"Content-Type": "application/pdf"}, body=b"%PDF-1.4"))
    result = check_url("https://drive.google.com/file/d/ABCDEFGHIJ1234/view", transport=t)
    assert result.platform == "google_drive"
    assert result.access_status == "ACCESSIBLE_PUBLIC"


def test_dispatch_routes_github_to_github_adapter() -> None:
    t = FakeTransport()
    t.set("GET", "https://api.github.com/repos/octocat/Hello-World", ok(200, {}))
    result = check_url("https://github.com/octocat/Hello-World", transport=t)
    assert result.platform == "github"


def test_dispatch_platform_self_short_circuits_without_any_probe() -> None:
    t = FakeTransport()
    result = check_url("https://technoindia.talentfarm.ai/", own_platform_host="technoindia.talentfarm.ai", transport=t)
    assert result.access_status == MANUAL_REVIEW_REQUIRED
    assert result.error_code == "PLATFORM_SELF_LINK"
    assert t.calls == []


def test_dispatch_unsupported_scheme_short_circuits() -> None:
    t = FakeTransport()
    result = check_url("ftp://example.org/file", transport=t)
    assert result.access_status == UNSUPPORTED_PLATFORM
    assert t.calls == []


def test_dispatch_unknown_platform_falls_back_to_direct_adapter() -> None:
    t = FakeTransport()
    t.set("GET", "https://my-college-portal.example.edu/submission.pdf",
          ok(200, {"Content-Type": "application/pdf"}, body=b"%PDF-1.4"))
    result = check_url("https://my-college-portal.example.edu/submission.pdf", transport=t)
    assert result.platform == "other"
    assert result.access_status == "ACCESSIBLE_PUBLIC"


def test_dispatch_checks_only_the_primary_url_from_a_multi_url_cell() -> None:
    """Stage 1 already decided which of several URLs in one cell is primary
    (e.g. a real document host beats a link shortener); Stage 2 only checks
    that one, not every URL in the cell."""
    cell = "https://go.fliplink.me/view/ABC https://drive.google.com/file/d/ABCDEFGHIJ1234/view"
    links = classify_cell(cell)
    primary = next(l for l in links if l.is_primary)
    assert primary.url == "https://drive.google.com/file/d/ABCDEFGHIJ1234/view"

    t = FakeTransport()
    t.set("GET", "https://drive.google.com/uc?export=download&id=ABCDEFGHIJ1234",
          ok(200, {"Content-Type": "application/pdf"}, body=b"%PDF-1.4"))
    result = check_url(primary.url, transport=t)
    assert result.platform == "google_drive"
    assert result.access_status == "ACCESSIBLE_PUBLIC"
