"""Read the mentor-dashboard workbook into text-only rows, preserving the source layout."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import openpyxl

from . import columns as C


class HeaderMismatch(ValueError):
    """The workbook header is missing a column the evaluation needs, or has a column we do not know."""


@dataclass(frozen=True)
class SourceRow:
    row_number: int  # 1-based Excel row, for traceability
    values: dict[str, str]  # every column as text; empty cells are ""
    non_text_cells: tuple[str, ...] = ()  # columns whose Excel cell was not text

    def get(self, column: str) -> str:
        return self.values.get(column, "")


@dataclass(frozen=True)
class SourceTable:
    path: Path
    title: str  # the title row above the header, kept for output fidelity
    header_row: int
    rows: list[SourceRow]


def _to_text(value) -> tuple[str, bool]:
    """Return (text, was_non_text). Whole-number floats lose the trailing '.0'."""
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


def read_source_table(path: str | Path, sheet: str | None = None, max_header_scan: int = 10) -> SourceTable:
    path = Path(path)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet else wb.worksheets[0]
        all_rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()

    header_idx = next(
        (i for i, r in enumerate(all_rows[:max_header_scan]) if C.STUDENT_NAME in (r or ())), None
    )
    if header_idx is None:
        raise HeaderMismatch(f"No header row containing '{C.STUDENT_NAME}' in the first {max_header_scan} rows")

    header = tuple(C.HEADER_ALIASES.get(h, h) for h in ("" if h is None else str(h).strip() for h in all_rows[header_idx]))
    # The full export has 19 columns; a shorter list (for example the 8-column common pool) is fine as long as
    # it has every column an evaluation needs. A column we do not know is still an error: it may be a renamed one.
    missing = [c for c in C.REQUIRED if c not in header]
    extra = [c for c in header if c not in C.SOURCE_COLUMNS]
    if missing or extra:
        raise HeaderMismatch(f"Header differs from expected. Missing required: {missing}; unexpected: {extra}")

    title = next((str(c) for r in all_rows[:header_idx] for c in (r or ()) if c), "")

    rows: list[SourceRow] = []
    for offset, raw in enumerate(all_rows[header_idx + 1:], start=header_idx + 2):
        raw = tuple(raw or ())
        raw = raw + (None,) * (len(header) - len(raw))
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in raw):
            continue
        values: dict[str, str] = {}
        non_text: list[str] = []
        for col, cell in zip(header, raw):
            text, was_non_text = _to_text(cell)
            values[col] = text
            if was_non_text and col in C.ID_COLUMNS:
                non_text.append(col)
        rows.append(SourceRow(row_number=offset, values=values, non_text_cells=tuple(non_text)))

    return SourceTable(path=path, title=title, header_row=header_idx + 1, rows=rows)
