"""Find and classify the URLs a student submitted."""

from __future__ import annotations

import re
from urllib.parse import urlparse

_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

# Order matters only for readability; matching is by host.
_HOST_KIND = {
    "drive.google.com": "google_drive",
    "docs.google.com": "google_docs",
    "github.com": "github",
}


def extract_urls(text: str) -> list[str]:
    """All URLs in a cell. Handles two URLs concatenated without a separator."""
    # Split before every later 'http' so "…/viewhttps://…" becomes two URLs.
    spaced = re.sub(r"(?<=.)(https?://)", r" \1", text)
    return _URL.findall(spaced)


def classify_url(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return _HOST_KIND.get(host, "other")
