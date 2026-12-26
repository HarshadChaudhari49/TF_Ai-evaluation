import openpyxl
import pytest

from tf_eval.access.links import classify_url, extract_urls
from tf_eval.identity.assignments import assignment_number
from tf_eval.importing import columns as C
from tf_eval.importing.checks import run_checks
from tf_eval.importing.excel_reader import HeaderMismatch, read_source_table


def make_workbook(path, data_rows, header=C.SOURCE_COLUMNS):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Mentor Dashboard"])
    ws.append([h or None for h in header])
    for r in data_rows:
        ws.append(r)
    wb.save(path)


def row(**kw):
    base = {c: "" for c in C.SOURCE_COLUMNS}
    base.update({
        C.STUDENT_NAME: "A", C.STUDENT_EMAIL: "a@x.com", C.STUDENT_ID: "1",
        C.PS_NAME: "Crop Monitoring", C.PS_ID: "fc98", C.TEAM_NAME: "Team One",
        C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking",
        C.SUBMITTED_FILE: "https://platform/", C.SUBMITTED_LINK: "https://drive.google.com/file/d/abc/view",
    })
    base.update(kw)
    return [base[c] or None for c in C.SOURCE_COLUMNS]


def codes(findings):
    return {f.code for f in findings}


def test_reader_keeps_all_columns_as_text_and_flags_numeric_ids(tmp_path):
    p = tmp_path / "w.xlsx"
    make_workbook(p, [row(**{C.PS_ID: 7092, C.STUDENT_ID: 7521.0})])
    t = read_source_table(p)
    assert t.title == "Mentor Dashboard"
    r = t.rows[0]
    assert r.row_number == 3
    assert r.get(C.PS_ID) == "7092" and r.get(C.STUDENT_ID) == "7521"
    assert set(r.non_text_cells) == {C.PS_ID, C.STUDENT_ID}
    assert tuple(r.values) == C.SOURCE_COLUMNS  # original column order kept


def test_text_ids_are_not_altered(tmp_path):
    p = tmp_path / "w.xlsx"
    make_workbook(p, [row(**{C.PS_ID: "1e60"}), row(**{C.PS_ID: "0674"})])
    ids = [r.get(C.PS_ID) for r in read_source_table(p).rows]
    assert ids == ["1e60", "0674"]


def test_header_mismatch_raises(tmp_path):
    p = tmp_path / "w.xlsx"
    header = tuple(c for c in C.SOURCE_COLUMNS if c != C.TEAM_NAME)  # a column an evaluation needs
    make_workbook(p, [], header=header)
    with pytest.raises(HeaderMismatch):
        read_source_table(p)


def test_short_header_with_all_required_columns_is_accepted(tmp_path):
    p = tmp_path / "w.xlsx"
    short = (C.STUDENT_NAME, C.STUDENT_ID, C.COHORT, C.PS_NAME, C.PS_ID, C.TEAM_NAME, C.SUBMISSION_NAME, "Submitted Link")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(list(short))
    ws.append(["A B", "7", "SoE-2", "Crop Monitoring", "fc98", "Team X", "Submission 1: Introduction to Design Thinking", "https://drive.google.com/file/d/abcdefghij/view"])
    wb.save(p)
    t = read_source_table(p)
    assert len(t.rows) == 1 and t.rows[0].get(C.SUBMITTED_LINK).startswith("https://") and t.rows[0].get(C.COMMENTS) == ""


@pytest.mark.parametrize("name,expected", [
    ("Submission 3: Synthesizing Research, Persona & User Journey", 3),
    ("Session 3: Synthesizing Research, Persona & User Journey", 3),
    ("Introduction to Design Thinking Submission", 1),
    ("Submission 2: Mind Map & Empathy", 2),
    ("Something else", None),
])
def test_assignment_number(name, expected):
    assert assignment_number(name) == expected


def test_extract_urls_splits_concatenated_urls():
    text = "https://github.com/a/bhttps://github.com/a/b"
    assert extract_urls(text) == ["https://github.com/a/b", "https://github.com/a/b"]
    assert classify_url("https://docs.google.com/document/d/1") == "google_docs"
    assert classify_url("https://1drv.ms/x") == "other"


def test_checks_flag_expected_problems(tmp_path):
    p = tmp_path / "w.xlsx"
    make_workbook(p, [
        row(),
        row(**{C.STUDENT_ID: "2", C.PS_NAME: "Other Problem"}),  # same PS id, different name
        row(**{C.STUDENT_NAME: "Candidate01 .", C.STUDENT_EMAIL: "c@talentfarm.ai", C.TEAM_NAME: "T2"}),
        row(**{C.SUBMISSION_NAME: "Bogus", C.TEAM_NAME: "T3", C.PS_ID: "z1", C.SUBMITTED_LINK: "not a url"}),
        row(**{C.TEAM_NAME: "T4", C.PS_ID: "q9", C.PS_NAME: "Q", C.SUBMITTED_LINK: ""}),
    ])
    found = codes(run_checks(read_source_table(p).rows))
    assert {"PS_ID_MULTIPLE_NAMES", "TEST_ACCOUNT", "UNKNOWN_ASSIGNMENT", "LINK_NOT_URL",
            "MISSING_REQUIRED", "LINK_SHARED_ACROSS_TEAMS"} <= found


def test_same_team_other_submitter_is_not_a_new_team(tmp_path):
    p = tmp_path / "w.xlsx"
    make_workbook(p, [
        row(**{C.STUDENT_ID: "1"}),
        row(**{C.STUDENT_ID: "2", C.SUBMISSION_NAME: "Submission 2: Mind Map & Empathy",
               C.SUBMITTED_LINK: "https://drive.google.com/file/d/zzz/view"}),
    ])
    found = codes(run_checks(read_source_table(p).rows))
    assert "REPEATED_SUBMISSION" not in found and "PS_ID_MULTIPLE_NAMES" not in found


def test_corrupted_ps_id_is_flagged(tmp_path):
    p = tmp_path / "w.xlsx"
    make_workbook(p, [row(**{C.PS_ID: 674}), row(**{C.PS_ID: "0674", C.TEAM_NAME: "T9"})])
    findings = run_checks(read_source_table(p).rows)
    bad = [f for f in findings if f.code == "PS_ID_BAD_FORMAT"]
    assert len(bad) == 1 and bad[0].rows == (3,)
