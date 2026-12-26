"""Find and classify the URLs in a submitted-link cell.

Classification here is host/path pattern matching only - no network calls. Resolving
a shortener or confirming a host actually serves a document is the job of the later
Access Checking stage, not this one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

# Platform taxonomy. Order below also sets priority when a cell has multiple URLs.
GOOGLE_DRIVE = "google_drive"
GOOGLE_DOCS = "google_docs"
GOOGLE_SHEETS = "google_sheets"
GOOGLE_SLIDES = "google_slides"
ONEDRIVE = "onedrive"
GITHUB = "github"
CANVA = "canva"
GEMINI_SHARE = "gemini_share"
PLATFORM_SELF = "platform_self"
LINK_SHORTENER = "link_shortener"
OTHER = "other"

_PRIORITY = (
    GOOGLE_DRIVE, GOOGLE_DOCS, GOOGLE_SHEETS, GOOGLE_SLIDES, ONEDRIVE, GITHUB,
    CANVA, GEMINI_SHARE, LINK_SHORTENER, OTHER, PLATFORM_SELF,
)

# Hosts known to be URL shorteners/redirectors: the destination is opaque until resolved.
_SHORTENER_HOSTS = {"fliplink.me", "go.fliplink.me", "linkjar.cc", "bit.ly", "tinyurl.com", "t.co"}
_SHORTENER_SUFFIXES = (".linkyhost.page",)


def extract_urls(text: str) -> list[str]:
    """All URLs in a cell. Handles two URLs concatenated without a separator."""
    if not text:
        return []
    spaced = re.sub(r"(?<=.)(https?://)", r" \1", text)
    return _URL_RE.findall(spaced)


def classify_url(url: str, own_platform_host: str = "") -> str:
    host = (urlparse(url).hostname or "").lower()
    path = urlparse(url).path.lower()

    if own_platform_host and host == own_platform_host:
        return PLATFORM_SELF
    if host == "drive.google.com":
        return GOOGLE_DRIVE
    if host == "docs.google.com":
        if "/spreadsheets/" in path:
            return GOOGLE_SHEETS
        if "/presentation/" in path:
            return GOOGLE_SLIDES
        return GOOGLE_DOCS
    if host in {"1drv.ms", "onedrive.live.com"}:
        return ONEDRIVE
    if host in {"github.com", "raw.githubusercontent.com", "gist.github.com"}:
        return GITHUB
    if host in {"canva.link", "canva.com"} or host.endswith(".canva.com"):
        return CANVA
    if host in {"share.gemini.google", "gemini.google.com"}:
        return GEMINI_SHARE
    if host in _SHORTENER_HOSTS or any(host.endswith(suf) for suf in _SHORTENER_SUFFIXES):
        return LINK_SHORTENER
    return OTHER


@dataclass(frozen=True)
class ClassifiedLink:
    url: str
    platform: str
    is_primary: bool


def classify_cell(text: str, own_platform_host: str = "") -> list[ClassifiedLink]:
    """Extract + classify every URL in a cell, marking exactly one as primary.

    Primary is chosen by platform priority (a real document host beats a shortener
    or a self-referential platform link), then by position for ties.
    """
    urls = extract_urls(text)
    if not urls:
        return []
    platforms = [classify_url(u, own_platform_host) for u in urls]
    primary_idx = min(range(len(urls)), key=lambda i: _PRIORITY.index(platforms[i]))
    return [
        ClassifiedLink(url=u, platform=p, is_primary=(i == primary_idx))
        for i, (u, p) in enumerate(zip(urls, platforms))
    ]
