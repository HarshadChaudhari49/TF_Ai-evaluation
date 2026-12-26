import pymupdf

from ingestion_agent.download import pdf_validation as pv


def _real_pdf_bytes(pages: int = 1) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), "hello")
    data = doc.tobytes()
    doc.close()
    return data


def test_valid_pdf_passes_every_check() -> None:
    result = pv.validate(_real_pdf_bytes())
    assert result.is_valid
    assert result.status == pv.VALID
    assert result.page_count == 1
    assert result.file_size_bytes > 0


def test_valid_multi_page_pdf_reports_correct_page_count() -> None:
    result = pv.validate(_real_pdf_bytes(pages=3))
    assert result.is_valid
    assert result.page_count == 3


def test_empty_file_is_invalid() -> None:
    result = pv.validate(b"")
    assert not result.is_valid
    assert result.status == pv.INVALID_EMPTY_FILE


def test_wrong_magic_bytes_is_invalid() -> None:
    result = pv.validate(b"this is not a pdf at all")
    assert not result.is_valid
    assert result.status == pv.INVALID_MAGIC_BYTES


def test_corrupted_pdf_with_valid_magic_bytes_is_unparseable() -> None:
    """Starts with the right magic bytes but is garbage after - a real
    corruption scenario (e.g. a truncated or interrupted download)."""
    data = b"%PDF-1.4\n" + b"\x00" * 500  # no valid xref/trailer at all
    result = pv.validate(data)
    assert not result.is_valid
    assert result.status == pv.INVALID_UNPARSEABLE


def test_truncated_real_pdf_is_unparseable() -> None:
    """A real PDF cut off partway through download - missing its trailer/xref."""
    full = _real_pdf_bytes()
    truncated = full[: len(full) // 2]
    result = pv.validate(truncated)
    assert not result.is_valid
    assert result.status in (pv.INVALID_UNPARSEABLE, pv.INVALID_MAGIC_BYTES)
