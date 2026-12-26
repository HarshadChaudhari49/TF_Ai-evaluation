"""Input validation for one row and for the sheet as a whole.

Issues are split into blocking (the row cannot be carried forward safely) and
informational (worth surfacing, not worth stopping on).
"""

from __future__ import annotations

from dataclasses import dataclass

from . import columns as C
from .excel_reader import SourceRow
from .identity import SubmissionKey
from .links import ClassifiedLink, PLATFORM_SELF

MISSING_REQUIRED_FIELD = "MISSING_REQUIRED_FIELD"
NO_URL_IN_LINK_CELL = "NO_URL_IN_LINK_CELL"
MULTIPLE_URLS_IN_LINK_CELL = "MULTIPLE_URLS_IN_LINK_CELL"
LINK_POINTS_TO_PLATFORM_ITSELF = "LINK_POINTS_TO_PLATFORM_ITSELF"
UNPARSEABLE_ASSIGNMENT_NUMBER = "UNPARSEABLE_ASSIGNMENT_NUMBER"
DUPLICATE_SUBMISSION_KEY = "DUPLICATE_SUBMISSION_KEY"

# Issues that mean the row has no usable link / identity and should not be
# carried into later stages (access checking, download, ...).
BLOCKING = frozenset({MISSING_REQUIRED_FIELD, NO_URL_IN_LINK_CELL})


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    field: str | None
    detail: str

    @property
    def blocking(self) -> bool:
        return self.code in BLOCKING


def validate_row(
    row: SourceRow, key: SubmissionKey, links: list[ClassifiedLink],
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    for field in C.missing_values(row.get):
        issues.append(ValidationIssue(MISSING_REQUIRED_FIELD, field, f"{field!r} is empty"))

    if row.get(C.SUBMITTED_LINK).strip():
        if not links:
            issues.append(ValidationIssue(NO_URL_IN_LINK_CELL, C.SUBMITTED_LINK,
                                           "cell has text but no http(s) URL could be extracted"))
        elif len(links) > 1:
            issues.append(ValidationIssue(MULTIPLE_URLS_IN_LINK_CELL, C.SUBMITTED_LINK,
                                           f"{len(links)} URLs found; primary chosen by platform priority"))
        primary = next((link_ for link_ in links if link_.is_primary), None)
        if primary is not None and primary.platform == PLATFORM_SELF:
            issues.append(ValidationIssue(LINK_POINTS_TO_PLATFORM_ITSELF, C.SUBMITTED_LINK,
                                           "link points back to the platform's own site, not a submitted document"))

    if key.assignment_number is None:
        issues.append(ValidationIssue(UNPARSEABLE_ASSIGNMENT_NUMBER, C.SUBMISSION_NAME,
                                       f"could not infer an assignment number from {row.get(C.SUBMISSION_NAME)!r}"))

    return issues


def find_duplicate_keys(keyed_rows: list[tuple[SourceRow, SubmissionKey]]) -> dict[str, list[int]]:
    """Submission-key digests that appear on more than one row, mapped to their row numbers."""
    by_digest: dict[str, list[int]] = {}
    for row, key in keyed_rows:
        by_digest.setdefault(key.digest, []).append(row.row_number)
    return {digest: rows for digest, rows in by_digest.items() if len(rows) > 1}
