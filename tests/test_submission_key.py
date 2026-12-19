from dataclasses import replace

import pytest

from tf_eval.identity.submission_key import submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.checks import run_checks
from tf_eval.importing.excel_reader import SourceRow, read_source_table
from tf_eval.settings import DEFAULT_INPUT


def make(row_number=3, **over):
    vals = {c: "" for c in C.SOURCE_COLUMNS}
    vals.update({
        C.TEAM_NAME: "Team X", C.PS_ID: "fc98", C.PS_NAME: "Crop Monitoring", C.STUDENT_ID: "101",
        C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking",
        C.SUBMITTED_LINK: "https://drive.google.com/file/d/aaaaaaaaaa/view",
    })
    vals.update(over)
    return SourceRow(row_number=row_number, values=vals)


def test_key_ignores_the_excel_row_number():
    assert submission_key(make(row_number=3)).digest == submission_key(make(row_number=900)).digest


def test_key_ignores_case_spacing_and_the_link():
    a = submission_key(make())
    b = submission_key(make(**{C.TEAM_NAME: "  team   X ", C.SUBMITTED_LINK: "https://other.example/new"}))
    assert a.digest == b.digest


def test_key_changes_with_each_decided_part():
    base = submission_key(make()).digest
    assert submission_key(make(**{C.TEAM_NAME: "Team Y"})).digest != base
    assert submission_key(make(**{C.PS_ID: "aaaa"})).digest != base
    assert submission_key(make(**{C.PS_NAME: "Other"})).digest != base
    assert submission_key(make(**{C.STUDENT_ID: "102"})).digest != base
    assert submission_key(make(**{C.SUBMISSION_NAME: "Submission 2: Mind Map & Empathy"})).digest != base


def test_both_spellings_of_the_same_submission_number_give_one_key():
    a = submission_key(make(**{C.SUBMISSION_NAME: "Submission 3: Synthesizing Research, Persona & User Journey"}))
    b = submission_key(make(**{C.SUBMISSION_NAME: "Session 3: Synthesizing Research, Persona & User Journey"}))
    assert a.digest == b.digest


def test_two_rows_with_the_same_key_are_reported():
    found = {f.code for f in run_checks([make(row_number=3), make(row_number=4)])}
    assert "DUPLICATE_SUBMISSION_KEY" in found
    assert "DUPLICATE_SUBMISSION_KEY" not in {f.code for f in run_checks([make(3), make(4, **{C.STUDENT_ID: "102"})])}


@pytest.mark.skipif(not DEFAULT_INPUT.exists(), reason="real workbook not present")
def test_key_is_unique_across_the_real_workbook():
    rows = read_source_table(DEFAULT_INPUT).rows
    digests = [submission_key(r).digest for r in rows]
    assert len(set(digests)) == len(rows)
    # shifting every row number must not change a single key
    shifted = [replace(r, row_number=r.row_number + 500) for r in rows]
    assert digests == [submission_key(r).digest for r in shifted]
