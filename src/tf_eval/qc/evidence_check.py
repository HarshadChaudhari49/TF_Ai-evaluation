"""Mechanical check: does every quote the AI cites as evidence really appear in the submission?

This does not judge the rating. It only catches invented or misquoted evidence, which is the
most damaging failure of an evidence-based evaluator. Only quoted text is checked; page
pointers such as "slide 4: empathy map has only SAY filled" are left to a human or a later check.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MIN_QUOTE_CHARS = 12  # shorter fragments are too generic to prove anything

_QUOTE_PATTERNS = (
    re.compile(r"“([^”]+)”"),            # “curly double”
    re.compile(r'"([^"]+)"'),                            # "straight double"
    re.compile(r"‘([^’]+)’"),            # ‘curly single’
    re.compile(r"(?<![\w])'([^']+?)'(?![\w])"),          # 'straight single' (not apostrophes)
)
_ELLIPSIS = re.compile(r"\.{2,}|…")


def normalize(text: str) -> str:
    """Lowercase, unify quotes and dashes, drop bullets/hyphenation, collapse whitespace."""
    t = text.casefold()
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = t.replace("–", "-").replace("—", "-").replace(" ", " ")
    t = re.sub(r"-\s*\n\s*", "", t)  # words split across lines by hyphenation
    t = re.sub(r"[•●▪‣⁃]", " ", t)  # bullet glyphs
    t = re.sub(r"[^\w\s']", " ", t)  # punctuation does not matter for "is this the same text"
    return re.sub(r"\s+", " ", t).strip()


def extract_quotes(evidence: str) -> list[str]:
    """Quoted fragments of at least MIN_QUOTE_CHARS characters. Ellipses split a quote in parts."""
    found: list[str] = []
    for pat in _QUOTE_PATTERNS:
        for m in pat.finditer(evidence):
            for part in _ELLIPSIS.split(m.group(1)):
                if len(normalize(part)) >= MIN_QUOTE_CHARS:
                    found.append(part.strip())
    return found


@dataclass(frozen=True)
class QuoteCheck:
    quote: str
    found: bool


_LABEL_SPLIT = re.compile(r":\s+|\s+-\s+")


def _quote_found(quote: str, haystack: str) -> bool:
    """Exact match, or every long part of a 'Label: text' quote appears (headings often sit between)."""
    if normalize(quote) in haystack:
        return True
    parts = [p for p in _LABEL_SPLIT.split(quote) if len(normalize(p)) >= MIN_QUOTE_CHARS]
    return len(parts) > 1 and all(normalize(p) in haystack for p in parts)


def check_quotes(evidence: str, submission_text: str) -> list[QuoteCheck]:
    haystack = normalize(submission_text)
    return [QuoteCheck(q, _quote_found(q, haystack)) for q in extract_quotes(evidence)]


def pdf_text(pdf: bytes) -> str:
    """All text in a PDF (needs the optional `pymupdf` package). Images are not read."""
    import pymupdf

    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return "\n".join(page.get_text() for page in doc)
