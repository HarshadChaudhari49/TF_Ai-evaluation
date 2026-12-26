"""Read a submission workbook into plain text rows.

Independent implementation: locates the header row by its anchor column rather
than requiring an exact column order, so a reordered (but still complete) export
still ingests instead of hard-failing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import openpyxl

from . import columns as C


class WorkbookReadError(ValueError):
    """The workbook could not be opened or no usable header row was found."""


@dataclass(frozen=True)
class SourceRow:
    row_number: int  # 1-based Excel row, kept only for provenance/traceability
    values: dict[str, str]  # every known column as text; missing/empty cells are ""
    non_text_id_cells: tuple[str, ...] = ()  # ID_COLUMNS whose source cell was not a string

    def get(self, column: str) -> str:
        return self.values.get(column, "")


@dataclass(frozen=True)
class SourceTable:
    path: Path
    sheet_name: str
    header_row: int  # 1-based
    column_map: dict[str, int]  # column name -> 0-based cell index, as actually found
    missing_required: tuple[str, ...]  # required columns absent from this header
    unrecognized_headers: tuple[str, ...]  # header cells that don't match any known column
    rows: list[SourceRow] = field(default_factory=list)


def _to_text(value: object) -> tuple[str, bool]:
    """Return (text, was_non_text_cell). Whole-number floats lose the trailing '.0'."""
    if value is None:
        return "", False
    if isinstance(value, str):
        return value, False
    if isinstance(value, bool):
        return str(value), True
    if isinstance(value, int):
        return str(value), True
    if isinstance(value, float):
        return (str(int(value)) if value.is_integer() else repr(value)), True
    if isinstance(value, (datetime, date)):
        return value.isoformat(), True
    return str(value), True


def _find_header_row(all_rows: list[tuple], anchor: str, max_scan: int) -> int | None:
    for i, row in enumerate(all_rows[:max_scan]):
        if row and anchor in row:
            return i
    return None


def read_source_table(path: str | Path, sheet: str | None = None, max_header_scan: int = 15) -> SourceTable:
    path = Path(path)
    if not path.exists():
        raise WorkbookReadError(f"workbook not found: {path}")

    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as e:  # corrupt file, wrong format, etc.
        raise WorkbookReadError(f"could not open workbook: {type(e).__name__}: {e}") from e

    try:
        ws = wb[sheet] if sheet else wb.worksheets[0]
        all_rows = list(ws.iter_rows(values_only=True))
        sheet_name = ws.title
    finally:
        wb.close()

    header_idx = _find_header_row(all_rows, C.HEADER_ANCHOR, max_header_scan)
    if header_idx is None:
        raise WorkbookReadError(
            f"no header row containing {C.HEADER_ANCHOR!r} found in the first {max_header_scan} rows"
        )

    header = tuple(C.HEADER_ALIASES.get(h, h) for h in ("" if h is None else str(h).strip() for h in all_rows[header_idx]))
    known_columns = {
        C.STUDENT_NAME, C.STUDENT_EMAIL, C.STUDENT_ID, C.STUDENT_PHONE, C.STUDENT_PROFILE,
        C.GENDER, C.ORG, C.COHORT, C.TFSPOC, C.PS_NAME, C.PS_ID, C.TEAM_NAME, C.STATUS,
        C.STAGE, C.SUBMISSION_NAME, C.SUBMITTED_FILE, C.SUBMITTED_LINK, C.COMMENTS,
    }
    column_map = {name: idx for idx, name in enumerate(header) if name in known_columns}
    missing_required = tuple(c for c in C.REQUIRED if c not in column_map)
    unrecognized = tuple(name for name in header if name and name not in known_columns)

    rows: list[SourceRow] = []
    for offset, raw in enumerate(all_rows[header_idx + 1:], start=header_idx + 2):
        raw = tuple(raw or ())
        raw = raw + (None,) * (len(header) - len(raw))
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in raw):
            continue  # fully blank row (common at the end of a platform export)

        values: dict[str, str] = {}
        non_text_ids: list[str] = []
        for name, idx in column_map.items():
            text, was_non_text = _to_text(raw[idx])
            values[name] = text
            if was_non_text and name in C.ID_COLUMNS:
                non_text_ids.append(name)
        rows.append(SourceRow(row_number=offset, values=values, non_text_id_cells=tuple(non_text_ids)))

    return SourceTable(
        path=path, sheet_name=sheet_name, header_row=header_idx + 1, column_map=column_map,
        missing_required=missing_required, unrecognized_headers=unrecognized, rows=rows,
    )
