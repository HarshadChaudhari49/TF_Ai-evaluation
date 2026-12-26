"""Submission identity: a stable key for 'one student's submission for one assignment',
independent of where the row happens to sit in a given export.
"""

from __future__ import annotations

import hashlib
import re
from typing import NamedTuple

from . import columns as C
from .excel_reader import SourceRow

_SUBMISSION_OR_SESSION = re.compile(r"\b(?:submission|session)\s*(\d+)\b", re.IGNORECASE)
_INTRO_UNNUMBERED = re.compile(r"introduction to design thinking", re.IGNORECASE)


def normalize(text: str) -> str:
    """Trim, collapse inner whitespace, case-fold. For matching only; source text is untouched."""
    return re.sub(r"\s+", " ", text).strip().casefold()


def parse_assignment_number(submission_name: str) -> int | None:
    """'Submission 3: ...' / 'Session 3: ...' -> 3. The un-numbered intro name -> 1. Else None."""
    m = _SUBMISSION_OR_SESSION.search(submission_name)
    if m:
        return int(m.group(1))
    if _INTRO_UNNUMBERED.search(submission_name):
        return 1
    return None


class SubmissionKey(NamedTuple):
    team_name: str
    ps_id: str
    ps_name: str
    student_id: str
    assignment_number: int | None

    @property
    def digest(self) -> str:
        """Short, filename-safe fingerprint of the key."""
        raw = "\x1f".join(str(part) for part in self)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def student_part(student_id: str, student_name: str) -> str:
    """The student's id; when blank, "name:<student name>". Must match tf_eval.identity.submission_key.student_part."""
    sid = normalize(student_id)
    if sid:
        return sid
    name = normalize(student_name)
    return f"name:{name}" if name else ""


def submission_key(row: SourceRow) -> SubmissionKey:
    return SubmissionKey(
        team_name=normalize(row.get(C.TEAM_NAME)),
        ps_id=normalize(row.get(C.PS_ID)),
        ps_name=normalize(row.get(C.PS_NAME)),
        student_id=student_part(row.get(C.STUDENT_ID), row.get(C.STUDENT_NAME)),
        assignment_number=parse_assignment_number(row.get(C.SUBMISSION_NAME)),
    )
