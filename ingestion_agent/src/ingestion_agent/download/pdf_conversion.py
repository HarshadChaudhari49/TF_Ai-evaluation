"""Convert a downloaded, non-PDF file into PDF bytes. Never touches the
original bytes the caller holds - always returns new PDF bytes (or a clear
failure), leaving what to do with the original entirely to the caller
(download_pipeline.py writes the original to disk unchanged, separately).

Two real conversion paths, chosen by what was actually available in this
environment (checked before writing this module - see
docs/STAGE_3_PILOT_REPORT.md): PyMuPDF itself handles images and plain text
natively, so no extra dependency was needed for those. DOCX/PPTX/XLSX and
the legacy OLE formats (.doc/.ppt/.xls) need a real layout-rendering engine;
LibreOffice (headless, via subprocess) is the standard reliable local tool
for that, but it is NOT installed in this environment. Rather than silently
skip those formats, conversion for them is implemented against LibreOffice
and will work the moment it's installed - until then it fails with a clear,
actionable NO_CONVERTER_AVAILABLE status, never a guess.

To enable Office-format conversion: install LibreOffice
(https://www.libreoffice.org/download/) and either put `soffice` on PATH or
set the INGESTION_LIBREOFFICE_PATH environment variable to its full path.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from .file_signatures import GIF, IMAGE_TYPES, JPEG, OFFICE_TYPES, PDF, PNG, TXT, ZIP_UNKNOWN

NOT_NEEDED = "NOT_NEEDED"
SUCCESS = "SUCCESS"
FAILED = "FAILED"
UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
NO_CONVERTER_AVAILABLE = "NO_CONVERTER_AVAILABLE"

_PYMUPDF_IMAGE_FILETYPE = {PNG: "png", JPEG: "jpeg", GIF: "gif"}  # bmp/webp are also supported by PyMuPDF in practice,
# but only verified empirically for these three before this pilot - see the report.

LIBREOFFICE_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class ConversionResult:
    status: str
    method: str | None
    pdf_bytes: bytes | None
    error_detail: str = ""


def find_libreoffice() -> str | None:
    env_path = os.environ.get("INGESTION_LIBREOFFICE_PATH")
    if env_path and Path(env_path).is_file():
        return env_path
    found = shutil.which("soffice")
    if found:
        return found
    for candidate in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ):
        if Path(candidate).is_file():
            return candidate
    return None


def convert(data: bytes, file_type: str, *, libreoffice_path: str | None = None) -> ConversionResult:
    if file_type == PDF:
        return ConversionResult(NOT_NEEDED, None, data)

    if file_type in _PYMUPDF_IMAGE_FILETYPE:
        return _convert_image(data, file_type)

    if file_type in IMAGE_TYPES:  # a recognised image type PyMuPDF support wasn't verified for in this pilot
        return ConversionResult(UNSUPPORTED_FORMAT, None, None,
                                 f"{file_type} image conversion not verified in this pilot (see report); "
                                 "only png/jpeg/gif were empirically confirmed")

    if file_type == TXT:
        return _convert_text(data)

    if file_type in OFFICE_TYPES or file_type == ZIP_UNKNOWN:
        return _convert_via_libreoffice(data, file_type, libreoffice_path)

    return ConversionResult(UNSUPPORTED_FORMAT, None, None, f"no conversion path implemented for {file_type!r}")


def _convert_image(data: bytes, file_type: str) -> ConversionResult:
    try:
        img_doc = pymupdf.open(stream=data, filetype=_PYMUPDF_IMAGE_FILETYPE[file_type])
        try:
            pdf_bytes = img_doc.convert_to_pdf()
        finally:
            img_doc.close()
    except Exception as e:
        return ConversionResult(FAILED, "pymupdf_image", None, f"{type(e).__name__}: {e}")
    return ConversionResult(SUCCESS, "pymupdf_image", pdf_bytes)


def _convert_text(data: bytes, chars_per_page: int = 3000) -> ConversionResult:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        return ConversionResult(FAILED, "pymupdf_text", None, f"not valid UTF-8 text: {e}")

    try:
        doc = pymupdf.open()
        rect = pymupdf.Rect(50, 50, 545, 792)
        pages = [text[i:i + chars_per_page] for i in range(0, len(text), chars_per_page)] or [""]
        for chunk in pages:
            page = doc.new_page()
            page.insert_textbox(rect, chunk, fontsize=10)
        pdf_bytes = doc.tobytes()
        doc.close()
    except Exception as e:
        return ConversionResult(FAILED, "pymupdf_text", None, f"{type(e).__name__}: {e}")
    return ConversionResult(SUCCESS, "pymupdf_text", pdf_bytes)


_EXT_BY_TYPE = {"docx": ".docx", "pptx": ".pptx", "xlsx": ".xlsx", "ole_compound": ".doc", "zip_unknown": ".zip"}


def _convert_via_libreoffice(data: bytes, file_type: str, libreoffice_path: str | None) -> ConversionResult:
    soffice = libreoffice_path or find_libreoffice()
    if not soffice:
        return ConversionResult(
            NO_CONVERTER_AVAILABLE, "libreoffice_headless", None,
            "LibreOffice is not installed in this environment. Install it from "
            "https://www.libreoffice.org/download/ and either put `soffice` on PATH "
            "or set INGESTION_LIBREOFFICE_PATH to its full path, then re-run conversion.",
        )

    ext = _EXT_BY_TYPE.get(file_type, ".bin")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_path = tmp_path / f"input{ext}"
        in_path.write_bytes(data)
        try:
            subprocess.run(
                [soffice, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(tmp_path), str(in_path)],
                capture_output=True, timeout=LIBREOFFICE_TIMEOUT_SECONDS, check=True,
            )
        except subprocess.TimeoutExpired:
            return ConversionResult(FAILED, "libreoffice_headless", None,
                                     f"LibreOffice did not finish within {LIBREOFFICE_TIMEOUT_SECONDS}s")
        except subprocess.CalledProcessError as e:
            detail = e.stderr.decode("utf-8", "ignore")[:500] if e.stderr else str(e)
            return ConversionResult(FAILED, "libreoffice_headless", None, f"LibreOffice exited {e.returncode}: {detail}")

        out_path = tmp_path / "input.pdf"
        if not out_path.exists():
            return ConversionResult(FAILED, "libreoffice_headless", None,
                                     "LibreOffice reported success but produced no output file")
        return ConversionResult(SUCCESS, "libreoffice_headless", out_path.read_bytes())
