import pytest

from tf_eval.access.drive import FOLDER, UNSUPPORTED, export_url, fetch_public, sniff_kind

FID = "1RXyb5ocdg5aCdLGK26s0Ct18kNQtI3AW"


@pytest.mark.parametrize("url,kind,direct", [
    (f"https://drive.google.com/file/d/{FID}/view?usp=sharing", "file",
     f"https://drive.google.com/uc?export=download&id={FID}"),
    (f"https://drive.google.com/open?id={FID}&usp=drive_copy", "file",
     f"https://drive.google.com/uc?export=download&id={FID}"),
    (f"https://docs.google.com/document/d/{FID}/edit?usp=sharing", "document",
     f"https://docs.google.com/document/d/{FID}/export?format=pdf"),
    (f"https://docs.google.com/presentation/d/{FID}/edit?usp=sharing&ouid=1", "presentation",
     f"https://docs.google.com/presentation/d/{FID}/export?format=pdf"),
])
def test_export_url(url, kind, direct):
    assert export_url(url) == (kind, direct)


def test_folder_and_unsupported_make_no_network_call():
    assert fetch_public(f"https://drive.google.com/drive/folders/{FID}").status == FOLDER
    assert fetch_public("https://1drv.ms/b/abc").status == UNSUPPORTED
    assert export_url("https://github.com/a/b") is None


def test_sniff_kind():
    zip_magic = bytes([0x50, 0x4B, 0x03, 0x04])
    assert sniff_kind(b"%PDF-1.7 ...") == "pdf"
    assert sniff_kind(zip_magic + b"ppt/slides/slide1.xml") == "pptx"
    assert sniff_kind(zip_magic + b"word/document.xml") == "docx"
    assert sniff_kind(bytes([0xFF, 0xD8, 0xFF, 0xE0])) == "jpeg"
    assert sniff_kind(b"hello") == "unknown"
