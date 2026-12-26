from pathlib import Path

from ingestion_agent import columns as C
from ingestion_agent.excel_reader import WorkbookReadError, read_source_table


def test_reads_all_data_rows(mini_workbook: Path) -> None:
    table = read_source_table(mini_workbook)
    assert len(table.rows) == 8
    assert not table.missing_required


def test_row_numbers_are_provenance_only(mini_workbook: Path) -> None:
    table = read_source_table(mini_workbook)
    # header is row 2 (row 1 is the title), so first data row is row 3
    assert table.rows[0].row_number == 3
    assert table.rows[-1].row_number == 10


def test_numeric_student_id_flagged_non_text(mini_workbook: Path) -> None:
    table = read_source_table(mini_workbook)
    row = table.rows[0]
    assert row.get(C.STUDENT_ID) == "1001"
    assert C.STUDENT_ID in row.non_text_id_cells


def test_missing_header_raises(tmp_path: Path) -> None:
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.append(("just", "some", "random", "columns"))
    path = tmp_path / "bad.xlsx"
    wb.save(path)
    try:
        read_source_table(path)
        assert False, "expected WorkbookReadError"
    except WorkbookReadError:
        pass


def test_missing_file_raises(tmp_path: Path) -> None:
    try:
        read_source_table(tmp_path / "does_not_exist.xlsx")
        assert False, "expected WorkbookReadError"
    except WorkbookReadError:
        pass
