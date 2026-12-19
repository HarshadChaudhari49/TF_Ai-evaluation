"""Map the platform's inconsistent Submission Name spellings to an assignment number."""

from __future__ import annotations

import re

_NUMBERED = re.compile(r"^\s*(?:submission|session)\s*(\d+)\b", re.IGNORECASE)
_INTRO = re.compile(r"^\s*introduction to design thinking", re.IGNORECASE)


def assignment_number(submission_name: str) -> int | None:
    """'Submission 3: ...' and 'Session 3: ...' -> 3. The un-numbered intro name -> 1. Else None."""
    m = _NUMBERED.match(submission_name)
    if m:
        return int(m.group(1))
    if _INTRO.match(submission_name):
        return 1
    return None
