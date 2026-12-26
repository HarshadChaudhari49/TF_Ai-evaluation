from ingestion_agent.identity import normalize, parse_assignment_number, submission_key
from ingestion_agent.excel_reader import SourceRow
from ingestion_agent import columns as C


def test_normalize_collapses_whitespace_and_casefolds() -> None:
    assert normalize("  Team   Alpha  ") == "team alpha"
    assert normalize("TEAM") == normalize("team")


def test_parse_assignment_number_numbered() -> None:
    assert parse_assignment_number("Submission 1: Introduction to Design Thinking") == 1
    assert parse_assignment_number("Submission 5: Concept Selection") == 5


def test_parse_assignment_number_session_variant() -> None:
    assert parse_assignment_number("Session 3: Synthesizing Research, Persona & User Journey") == 3


def test_parse_assignment_number_unnumbered_intro() -> None:
    assert parse_assignment_number("Introduction to Design Thinking Submission") == 1


def test_parse_assignment_number_unparseable() -> None:
    assert parse_assignment_number("Some Unrelated Stage Name") is None


def _row(**values: str) -> SourceRow:
    base = {C.TEAM_NAME: "Team A", C.PS_ID: "ps-1", C.PS_NAME: "PS One", C.STUDENT_ID: "1001",
            C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking"}
    base.update(values)
    return SourceRow(row_number=1, values=base)


def test_submission_key_stable_across_whitespace_and_case() -> None:
    k1 = submission_key(_row(**{C.TEAM_NAME: "Team A"}))
    k2 = submission_key(_row(**{C.TEAM_NAME: "  team   a  "}))
    assert k1.digest == k2.digest


def test_submission_key_differs_on_student() -> None:
    k1 = submission_key(_row(**{C.STUDENT_ID: "1001"}))
    k2 = submission_key(_row(**{C.STUDENT_ID: "1002"}))
    assert k1.digest != k2.digest
