import base64
import subprocess
from unittest.mock import patch

import pymupdf
import pytest

from ingestion_agent.download import file_signatures as fs
from ingestion_agent.download import pdf_conversion as conv

_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_pdf_passthrough_needs_no_conversion() -> None:
    result = conv.convert(b"%PDF-1.4 whatever", fs.PDF)
    assert result.status == conv.NOT_NEEDED
    assert result.pdf_bytes == b"%PDF-1.4 whatever"


def test_image_conversion_produces_valid_pdf() -> None:
    result = conv.convert(_TINY_PNG, fs.PNG)
    assert result.status == conv.SUCCESS
    assert result.method == "pymupdf_image"
    doc = pymupdf.open(stream=result.pdf_bytes, filetype="pdf")
    assert doc.page_count == 1
    doc.close()


def test_text_conversion_produces_valid_pdf() -> None:
    text = b"Line one.\nLine two.\nThis is a plain text submission."
    result = conv.convert(text, fs.TXT)
    assert result.status == conv.SUCCESS
    assert result.method == "pymupdf_text"
    doc = pymupdf.open(stream=result.pdf_bytes, filetype="pdf")
    assert doc.page_count >= 1
    doc.close()


def test_long_text_paginates() -> None:
    text = (b"word " * 2000)  # long enough to need more than one page at 3000 chars/page
    result = conv.convert(text, fs.TXT)
    assert result.status == conv.SUCCESS
    doc = pymupdf.open(stream=result.pdf_bytes, filetype="pdf")
    assert doc.page_count >= 2
    doc.close()


def test_invalid_utf8_text_fails_cleanly() -> None:
    result = conv.convert(b"\xff\xfe not valid utf-8 \x80\x81", fs.TXT)
    assert result.status == conv.FAILED


def test_unsupported_bmp_image_is_explicit_not_silent() -> None:
    """bmp is a recognised image type but wasn't empirically verified for
    this pilot (only png/jpeg/gif were) - must say so, not silently guess."""
    result = conv.convert(b"BM" + b"\x00" * 50, fs.BMP)
    assert result.status == conv.UNSUPPORTED_FORMAT
    assert "not verified" in result.error_detail.lower()


def test_unknown_type_is_unsupported() -> None:
    result = conv.convert(b"\x01\x02\x03", fs.UNKNOWN)
    assert result.status == conv.UNSUPPORTED_FORMAT


def test_office_format_without_libreoffice_is_explicit_not_silent() -> None:
    with patch.object(conv, "find_libreoffice", return_value=None):
        result = conv.convert(b"PK\x03\x04fake docx bytes", fs.DOCX, libreoffice_path=None)
    assert result.status == conv.NO_CONVERTER_AVAILABLE
    assert "libreoffice" in result.error_detail.lower()
    assert "install" in result.error_detail.lower()


def test_office_format_with_mocked_libreoffice_success(tmp_path) -> None:
    def fake_run(cmd, capture_output, timeout, check):
        # simulate soffice writing input.pdf next to input.docx in --outdir
        outdir = cmd[cmd.index("--outdir") + 1]
        (__import__("pathlib").Path(outdir) / "input.pdf").write_bytes(b"%PDF-1.4 converted")
        return subprocess.CompletedProcess(cmd, 0)

    with patch.object(conv, "find_libreoffice", return_value="/usr/bin/soffice"), \
         patch.object(conv.subprocess, "run", side_effect=fake_run):
        result = conv.convert(b"PK\x03\x04fake docx bytes", fs.DOCX)
    assert result.status == conv.SUCCESS
    assert result.method == "libreoffice_headless"
    assert result.pdf_bytes == b"%PDF-1.4 converted"


def test_office_format_libreoffice_timeout(tmp_path) -> None:
    def fake_run(cmd, capture_output, timeout, check):
        raise subprocess.TimeoutExpired(cmd, timeout)

    with patch.object(conv, "find_libreoffice", return_value="/usr/bin/soffice"), \
         patch.object(conv.subprocess, "run", side_effect=fake_run):
        result = conv.convert(b"PK\x03\x04fake pptx bytes", fs.PPTX)
    assert result.status == conv.FAILED
    assert "did not finish" in result.error_detail.lower()


def test_office_format_libreoffice_nonzero_exit() -> None:
    def fake_run(cmd, capture_output, timeout, check):
        raise subprocess.CalledProcessError(1, cmd, stderr=b"soffice: conversion error")

    with patch.object(conv, "find_libreoffice", return_value="/usr/bin/soffice"), \
         patch.object(conv.subprocess, "run", side_effect=fake_run):
        result = conv.convert(b"PK\x03\x04fake xlsx bytes", fs.XLSX)
    assert result.status == conv.FAILED
    assert "exited" in result.error_detail.lower()
