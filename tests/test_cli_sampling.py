from types import SimpleNamespace

from tf_eval.cli import _pick_rows
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow


def row(n, cohort, email="a@x.com"):
    vals = {c: "" for c in C.SOURCE_COLUMNS}
    vals.update({C.COHORT: cohort, C.STUDENT_EMAIL: email, C.STUDENT_ID: str(n), C.PS_NAME: "P", C.PS_ID: "ab12",
                 C.TEAM_NAME: "T", C.SUBMITTED_LINK: "https://drive.google.com/file/d/abcdefghij/view",
                 C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking"})
    return SourceRow(row_number=n, values=vals)


def args(**kw):
    base = dict(row=None, assignment=1, n=5, seed=1, per_cohort=None)
    base.update(kw)
    return SimpleNamespace(**base)


ROWS = [row(i, "SoE-1") for i in range(10)] + [row(20 + i, "SoF-2") for i in range(10)] + [row(40 + i, "TMSL-3") for i in range(3)]
TABLE = SimpleNamespace(rows=ROWS)


def test_per_cohort_takes_n_from_each_program_and_all_of_a_small_one():
    picked = _pick_rows(TABLE, args(per_cohort=4))
    programs = [r.get(C.COHORT).split("-")[0] for r in picked]
    assert programs.count("SoE") == 4 and programs.count("SoF") == 4 and programs.count("TMSL") == 3


def test_per_cohort_is_repeatable_and_seed_changes_the_sample():
    a = [r.row_number for r in _pick_rows(TABLE, args(per_cohort=4))]
    assert a == [r.row_number for r in _pick_rows(TABLE, args(per_cohort=4))]
    assert a != [r.row_number for r in _pick_rows(TABLE, args(per_cohort=4, seed=2))]


def test_platform_test_accounts_are_never_picked():
    table = SimpleNamespace(rows=[row(1, "SoE-1", "candidate01xsof1@talentfarm.ai"), row(2, "SoE-1")])
    assert [r.row_number for r in _pick_rows(table, args(per_cohort=5))] == [2]


def test_console_can_print_emoji_team_names_without_crashing(monkeypatch):
    import io
    import sys

    from tf_eval.cli import make_console_safe

    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")  # what a Windows redirect looks like
    monkeypatch.setattr(sys, "stdout", console)
    make_console_safe()
    print("team 🚀 rocket")  # would raise UnicodeEncodeError on a cp1252 console
    sys.stdout.flush()
    assert b"team" in raw.getvalue()


def test_rows_missing_a_required_field_are_never_picked():
    broken = row(99, "SoE-1")
    broken.values[C.STUDENT_ID] = ""
    table = SimpleNamespace(rows=[row(1, "SoE-1"), broken])
    assert [r.row_number for r in _pick_rows(table, args(assignment=1))] == [1]
    assert [r.row_number for r in _pick_rows(table, args(all=True))] == [1]


def test_all_takes_every_usable_row_of_every_rubric_assignment_in_file_order():
    a2 = row(5, "SoE-1")
    a2.values[C.SUBMISSION_NAME] = "Submission 2: Mind Map & Empathy"
    a9 = row(6, "SoE-1")
    a9.values[C.SUBMISSION_NAME] = "Submission 9: Pitch Workshop"  # no rubric yet
    table = SimpleNamespace(rows=[row(7, "SoE-1"), a2, a9])
    assert [r.row_number for r in _pick_rows(table, args(all=True))] == [7, 5]
