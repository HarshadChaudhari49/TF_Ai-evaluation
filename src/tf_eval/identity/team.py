"""Team identity: PS ID + PS Name + Team Name. Student Unique id is the submitter, never the team."""

from __future__ import annotations

import re
from typing import NamedTuple

from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow


def normalize(text: str) -> str:
    """Trim, collapse inner whitespace, case-fold. For matching only; source values stay untouched."""
    return re.sub(r"\s+", " ", text).strip().casefold()


class TeamKey(NamedTuple):
    ps_id: str
    ps_name: str
    team_name: str


def team_key(row: SourceRow) -> TeamKey:
    return TeamKey(
        ps_id=normalize(row.get(C.PS_ID)),
        ps_name=normalize(row.get(C.PS_NAME)),
        team_name=normalize(row.get(C.TEAM_NAME)),
    )
