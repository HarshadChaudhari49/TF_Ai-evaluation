"""Data-quality checks on the imported rows. Pure functions: rows in, findings out."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from tf_eval.access.links import classify_url, extract_urls
from tf_eval.identity.assignments import assignment_number
from tf_eval.identity.submission_key import submission_key
from tf_eval.identity.team import team_key, usable_team_name

from . import columns as C
from .excel_reader import SourceRow

ERROR, WARNING, INFO = "error", "warning", "info"
_PS_ID_FORMAT = re.compile(r"[0-9a-f]{4}", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    message: str
    rows: tuple[int, ...]  # Excel row numbers


def _is_test_account(row: SourceRow) -> bool:
    email = row.get(C.STUDENT_EMAIL).lower()
    return email.endswith("@talentfarm.ai") or row.get(C.STUDENT_NAME).lower().startswith("candidate")


def run_checks(rows: list[SourceRow]) -> list[Finding]:
    findings: list[Finding] = []
    add = lambda sev, code, msg, rs: findings.append(Finding(sev, code, msg, tuple(rs)))

    # --- per-row checks ---
    for r in rows:
        missing = C.missing_values(r.get)
        if missing:
            add(ERROR, "MISSING_REQUIRED", f"Missing: {', '.join(missing)}", [r.row_number])
        elif not r.get(C.STUDENT_ID).strip():
            add(INFO, "STUDENT_ID_BLANK", "Student Unique id is blank; the student name identifies the submission", [r.row_number])
        if not usable_team_name(r.get(C.TEAM_NAME)):
            add(INFO, "TEAM_NAME_BLANK", 'Team name is blank or an Excel error value; the feedback will say "your team"', [r.row_number])

        ps_id = r.get(C.PS_ID).strip()
        if ps_id and not _PS_ID_FORMAT.fullmatch(ps_id):
            add(WARNING, "PS_ID_BAD_FORMAT",
                f"PS ID {ps_id!r} is not 4 hex characters; Excel may have altered it", [r.row_number])

        if assignment_number(r.get(C.SUBMISSION_NAME)) is None:
            add(ERROR, "UNKNOWN_ASSIGNMENT", f"Unrecognised Submission Name: {r.get(C.SUBMISSION_NAME)!r}",
                [r.row_number])

        link = r.get(C.SUBMITTED_LINK)
        urls = extract_urls(link)
        if link.strip() and not urls:
            add(ERROR, "LINK_NOT_URL", f"Not a URL: {link[:80]!r}", [r.row_number])
        elif len(urls) > 1:
            add(WARNING, "MULTIPLE_URLS", f"{len(urls)} URLs in one cell", [r.row_number])

        if _is_test_account(r):
            add(WARNING, "TEST_ACCOUNT", "Looks like a platform test account; do not score", [r.row_number])

    # --- cross-row checks ---
    ps_names: dict[str, set[str]] = defaultdict(set)
    ps_rows: dict[str, list[int]] = defaultdict(list)
    team_ps: dict[str, set[str]] = defaultdict(set)
    team_rows: dict[str, list[int]] = defaultdict(list)
    per_assignment: dict[tuple, list[SourceRow]] = defaultdict(list)
    link_teams: dict[str, set] = defaultdict(set)
    link_rows: dict[str, list[int]] = defaultdict(list)

    for r in rows:
        k = team_key(r)
        ps_names[k.ps_id].add(k.ps_name)
        ps_rows[k.ps_id].append(r.row_number)
        team_ps[k.team_name].add(k.ps_id)
        team_rows[k.team_name].append(r.row_number)
        per_assignment[(k, assignment_number(r.get(C.SUBMISSION_NAME)))].append(r)
        for u in extract_urls(r.get(C.SUBMITTED_LINK)):
            link_teams[u].add(k)
            link_rows[u].append(r.row_number)

    for ps_id, names in ps_names.items():
        if ps_id and len(names) > 1:
            add(WARNING, "PS_ID_MULTIPLE_NAMES",
                f"PS ID {ps_id!r} appears with different names: {sorted(names)}", ps_rows[ps_id])

    for team, ps_ids in team_ps.items():
        if team and len(ps_ids) > 1:
            add(INFO, "TEAM_NAME_MULTIPLE_PS",
                f"Team name {team!r} used with {len(ps_ids)} different PS IDs (may be different teams)",
                team_rows[team])

    for (k, num), group in per_assignment.items():
        if len(group) > 1:
            add(INFO, "REPEATED_SUBMISSION",
                f"Team {k.team_name!r} has {len(group)} rows for assignment {num} (resubmission or several submitters)",
                [g.row_number for g in group])

    for url, teams in link_teams.items():
        if len(teams) > 1:
            add(WARNING, "LINK_SHARED_ACROSS_TEAMS",
                f"Same link used by {len(teams)} different teams: {url[:90]}", link_rows[url])

    by_key: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        by_key[submission_key(r).digest].append(r.row_number)
    for digest, nums in by_key.items():
        if len(nums) > 1:
            add(WARNING, "DUPLICATE_SUBMISSION_KEY",
                "Rows share the same submission key (team + PS + student + submission no); only one can be evaluated",
                nums)

    return findings


def summarize_links(rows: list[SourceRow]) -> dict[str, int]:
    """Count rows by link kind (google_drive, google_docs, github, other, none)."""
    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        urls = extract_urls(r.get(C.SUBMITTED_LINK))
        counts[classify_url(urls[0]) if urls else "none"] += 1
    return dict(counts)
