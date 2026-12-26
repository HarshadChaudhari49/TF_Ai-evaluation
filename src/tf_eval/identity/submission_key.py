"""The key that identifies one submission, stable across re-exports of the workbook.

Decided: Team Name + PS ID + PS Name + Student Unique id + submission number.
If the student id is blank, the student name stands in for it (so a working submission is never dropped for a blank id).
The Excel row number is NOT part of it (rows move between exports); it is kept only as provenance.
"""

from __future__ import annotations

import hashlib
from typing import NamedTuple

from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow

from .assignments import assignment_number
from .team import normalize


class SubmissionKey(NamedTuple):
    team_name: str
    ps_id: str
    ps_name: str
    student_id: str
    submission_no: int | None

    @property
    def digest(self) -> str:
        """Short, filename-safe fingerprint of the key."""
        raw = "\x1f".join(str(part) for part in self)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def student_part(student_id: str, student_name: str) -> str:
    """The student's id; when it is blank, "name:<student name>" so the submission still has its own key."""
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
        submission_no=assignment_number(row.get(C.SUBMISSION_NAME)),
    )
