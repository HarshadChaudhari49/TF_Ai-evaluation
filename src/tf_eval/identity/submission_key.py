"""The key that identifies one submission, stable across re-exports of the workbook.

Decided: Team Name + PS ID + PS Name + Student Unique id + submission number.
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


def submission_key(row: SourceRow) -> SubmissionKey:
    return SubmissionKey(
        team_name=normalize(row.get(C.TEAM_NAME)),
        ps_id=normalize(row.get(C.PS_ID)),
        ps_name=normalize(row.get(C.PS_NAME)),
        student_id=normalize(row.get(C.STUDENT_ID)),
        submission_no=assignment_number(row.get(C.SUBMISSION_NAME)),
    )
