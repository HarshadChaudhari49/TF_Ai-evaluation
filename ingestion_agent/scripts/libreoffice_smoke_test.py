"""Pre-execution smoke test for Stage 3C: confirm the now-installed
LibreOffice can actually convert a real Office document to PDF end-to-end,
using a synthetic, minimal, valid DOCX (built in-memory here - not a real
submission, never claimed to be one).
"""

from __future__ import annotations

import sys
import zipfile
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ingestion_agent.download import pdf_conversion  # noqa: E402
from ingestion_agent.download import pdf_validation  # noqa: E402
from ingestion_agent.download import file_signatures  # noqa: E402

_CONTENT_TYPES = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

_RELS = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

_DOCUMENT_XML = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body>
<w:p><w:r><w:t>Stage 3C LibreOffice smoke test - synthetic document, not a real submission.</w:t></w:r></w:p>
</w:body>
</w:document>"""


def build_synthetic_docx() -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES)
        zf.writestr("_rels/.rels", _RELS)
        zf.writestr("word/document.xml", _DOCUMENT_XML)
    return buf.getvalue()


def main() -> None:
    soffice = pdf_conversion.find_libreoffice()
    print(f"find_libreoffice() -> {soffice}")
    if not soffice:
        print("RESULT: LibreOffice not found - smoke test skipped.")
        return

    docx_bytes = build_synthetic_docx()
    detected = file_signatures.detect(docx_bytes)
    print(f"detected file type: {detected.file_type} ({detected.detail})")
    assert detected.file_type == file_signatures.DOCX

    result = pdf_conversion.convert(docx_bytes, detected.file_type)
    print(f"conversion status: {result.status}, method: {result.method}")
    if result.status != pdf_conversion.SUCCESS:
        print(f"RESULT: FAILED - {result.error_detail}")
        return

    validation = pdf_validation.validate(result.pdf_bytes)
    print(f"validation status: {validation.status}, pages: {validation.page_count}, size: {validation.file_size_bytes}")
    print(f"RESULT: {'PASSED' if validation.is_valid else 'FAILED'}")


if __name__ == "__main__":
    main()
