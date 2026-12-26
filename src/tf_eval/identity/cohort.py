"""Academic year from the platform's cohort label, for the rubric's cohort calibration."""

from __future__ import annotations

import re

# "SoE-2", "SoF-1", "TMSL-3", or just "2": the digit 1, 2 or 3 is the academic year (confirmed by the project owner)
_LABEL = re.compile(r"^\s*(?:[A-Za-z][A-Za-z0-9 ]*-\s*)?([1-3])\s*$")

YEAR_NAMES = {1: "1st year (beginner expectations)", 2: "2nd year (intermediate expectations)",
              3: "3rd year (advanced expectations)"}


def cohort_year(label: str) -> int | None:
    """1, 2 or 3 when the label is '<name>-<year>' or just '<year>'. Anything else is unknown: the year is never guessed."""
    m = _LABEL.match(label or "")
    return int(m.group(1)) if m else None
