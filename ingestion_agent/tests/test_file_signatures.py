import zipfile
from io import BytesIO

from ingestion_agent.download import file_signatures as fs


def _zip_with(*paths: str) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for p in paths:
            zf.writestr(p, "x")
    return buf.getvalue()


def test_pdf_signature() -> None:
    assert fs.detect(b"%PDF-1.4\n...").file_type == fs.PDF


def test_docx_signature() -> None:
    data = _zip_with("word/document.xml", "[Content_Types].xml")
    assert fs.detect(data).file_type == fs.DOCX


def test_pptx_signature() -> None:
    data = _zip_with("ppt/presentation.xml")
    assert fs.detect(data).file_type == fs.PPTX


def test_xlsx_signature() -> None:
    data = _zip_with("xl/workbook.xml")
    assert fs.detect(data).file_type == fs.XLSX


def test_unrecognised_zip() -> None:
    data = _zip_with("some/random/file.txt")
    assert fs.detect(data).file_type == fs.ZIP_UNKNOWN


def test_malformed_zip_magic_bytes() -> None:
    result = fs.detect(b"PK\x03\x04" + b"not actually a valid zip stream")
    assert result.file_type == fs.ZIP_UNKNOWN


def test_ole_compound_signature() -> None:
    data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100
    assert fs.detect(data).file_type == fs.OLE_COMPOUND


def test_png_signature() -> None:
    assert fs.detect(b"\x89PNG\r\n\x1a\n" + b"rest").file_type == fs.PNG


def test_jpeg_signature() -> None:
    assert fs.detect(b"\xff\xd8\xff\xe0" + b"rest").file_type == fs.JPEG


def test_gif_signature() -> None:
    assert fs.detect(b"GIF89a" + b"rest").file_type == fs.GIF


def test_bmp_signature() -> None:
    assert fs.detect(b"BM" + b"rest").file_type == fs.BMP


def test_webp_signature() -> None:
    assert fs.detect(b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"rest").file_type == fs.WEBP


def test_html_heuristic() -> None:
    assert fs.detect(b"<!DOCTYPE html><html><body>hi</body></html>").file_type == fs.HTML
    assert fs.detect(b"  <html><body>hi</body></html>").file_type == fs.HTML


def test_txt_heuristic() -> None:
    assert fs.detect(b"Just some plain ASCII text, nothing special.").file_type == fs.TXT


def test_empty_file() -> None:
    assert fs.detect(b"").file_type == fs.EMPTY


def test_unknown_binary() -> None:
    assert fs.detect(bytes(range(256))).file_type == fs.UNKNOWN


def test_detection_ignores_claimed_extension_or_content_type() -> None:
    """detect() only ever looks at bytes - this is the whole point of the
    module. A PDF mislabelled as .txt is still detected as PDF."""
    data = b"%PDF-1.4\n fake content claiming to be a .txt file"
    assert fs.detect(data).file_type == fs.PDF
