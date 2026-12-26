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


_EXCEL_ERROR = re.compile(r"^#(n/a|ref!|value!|name\?|div/0!|null!|num!)$", re.IGNORECASE)


def usable_team_name(name: str) -> str:
    """The team name to show the AI, or "" when it is blank or an Excel error value such as #N/A (a failed lookup).
    The submission key still uses the cell exactly as written; this only decides what the feedback is addressed to."""
    name = (name or "").strip()
    return "" if not name or _EXCEL_ERROR.match(name) else name
