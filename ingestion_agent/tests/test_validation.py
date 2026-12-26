from ingestion_agent import columns as C
from ingestion_agent.excel_reader import SourceRow
from ingestion_agent.identity import submission_key
from ingestion_agent.links import classify_cell
from ingestion_agent.validation import (
    LINK_POINTS_TO_PLATFORM_ITSELF, MISSING_REQUIRED_FIELD, MULTIPLE_URLS_IN_LINK_CELL,
    NO_URL_IN_LINK_CELL, UNPARSEABLE_ASSIGNMENT_NUMBER, find_duplicate_keys, validate_row,
)


def _row(**values: str) -> SourceRow:
    base = {C.TEAM_NAME: "Team A", C.PS_ID: "ps-1", C.PS_NAME: "PS One", C.STUDENT_ID: "1001",
            C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking",
            C.SUBMITTED_LINK: "https://drive.google.com/file/d/X/view"}
    base.update(values)
    return SourceRow(row_number=1, values=base)


def _validate(row: SourceRow, own_platform_host: str = "technoindia.talentfarm.ai"):
    key = submission_key(row)
    links = classify_cell(row.get(C.SUBMITTED_LINK), own_platform_host)
    return validate_row(row, key, links)


def test_clean_row_has_no_issues() -> None:
    assert _validate(_row()) == []


def test_missing_required_field() -> None:
    issues = _validate(_row(**{C.PS_NAME: ""}))
    assert any(i.code == MISSING_REQUIRED_FIELD and i.field == C.PS_NAME for i in issues)
    assert any(i.blocking for i in issues)


def test_a_missing_team_name_does_not_block_the_row() -> None:
    assert not any(i.blocking for i in _validate(_row(**{C.TEAM_NAME: ""})))


def test_no_url_in_link_cell() -> None:
    issues = _validate(_row(**{C.SUBMITTED_LINK: "not a url"}))
    assert any(i.code == NO_URL_IN_LINK_CELL for i in issues)
    assert any(i.blocking for i in issues)


def test_multiple_urls_in_link_cell_is_non_blocking() -> None:
    cell = "https://github.com/octocat/Hello-Worldhttps://drive.google.com/file/d/Z/view"
    issues = _validate(_row(**{C.SUBMITTED_LINK: cell}))
    matches = [i for i in issues if i.code == MULTIPLE_URLS_IN_LINK_CELL]
    assert len(matches) == 1
    assert not matches[0].blocking


def test_link_to_platform_itself_is_flagged() -> None:
    issues = _validate(_row(**{C.SUBMITTED_LINK: "https://technoindia.talentfarm.ai/"}))
    assert any(i.code == LINK_POINTS_TO_PLATFORM_ITSELF for i in issues)


def test_unparseable_assignment_number() -> None:
    issues = _validate(_row(**{C.SUBMISSION_NAME: "Some Unrelated Stage"}))
    assert any(i.code == UNPARSEABLE_ASSIGNMENT_NUMBER for i in issues)


def test_find_duplicate_keys() -> None:
    rows = [_row(**{C.STUDENT_ID: "1001"}), _row(**{C.STUDENT_ID: "1001"}), _row(**{C.STUDENT_ID: "1002"})]
    keyed = [(r, submission_key(r)) for r in rows]
    dupes = find_duplicate_keys(keyed)
    assert len(dupes) == 1
    assert list(dupes.values())[0] == [1, 1]  # both synthetic rows report row_number=1
