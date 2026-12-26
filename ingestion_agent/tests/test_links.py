from ingestion_agent.links import (
    GITHUB, GOOGLE_DOCS, GOOGLE_DRIVE, LINK_SHORTENER, OTHER, PLATFORM_SELF,
    classify_cell, classify_url, extract_urls,
)


def test_extract_single_url() -> None:
    assert extract_urls("see https://drive.google.com/file/d/X/view please") == [
        "https://drive.google.com/file/d/X/view"
    ]


def test_extract_concatenated_urls_without_separator() -> None:
    text = "https://github.com/octocat/Hello-Worldhttps://drive.google.com/file/d/Z/view"
    urls = extract_urls(text)
    assert urls == ["https://github.com/octocat/Hello-World", "https://drive.google.com/file/d/Z/view"]


def test_extract_no_url() -> None:
    assert extract_urls("not a url at all") == []
    assert extract_urls("") == []


def test_classify_known_hosts() -> None:
    assert classify_url("https://drive.google.com/file/d/X/view") == GOOGLE_DRIVE
    assert classify_url("https://docs.google.com/document/d/X/edit") == GOOGLE_DOCS
    assert classify_url("https://github.com/octocat/Hello-World") == GITHUB


def test_classify_shortener_hosts() -> None:
    assert classify_url("https://go.fliplink.me/view/ABC") == LINK_SHORTENER
    assert classify_url("https://cool-wave-119.linkyhost.page") == LINK_SHORTENER


def test_classify_unknown_host_is_other() -> None:
    assert classify_url("https://example.com/doc.pdf") == OTHER


def test_classify_platform_self() -> None:
    assert classify_url("https://technoindia.talentfarm.ai/", own_platform_host="technoindia.talentfarm.ai") == PLATFORM_SELF


def test_classify_cell_picks_real_document_over_shortener_as_primary() -> None:
    links = classify_cell("https://go.fliplink.me/view/ABC https://drive.google.com/file/d/X/view")
    assert len(links) == 2
    primary = next(l for l in links if l.is_primary)
    assert primary.platform == GOOGLE_DRIVE


def test_classify_cell_empty() -> None:
    assert classify_cell("") == []
