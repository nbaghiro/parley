import pytest

from app.extract import MAX_PAGES, Unreadable, extract
from tests.helpers import pdf_bytes


def test_pdf_text_and_pages() -> None:
    found = extract("jd.pdf", pdf_bytes([["Line one", "Line (two)"], ["Page two"]]))
    assert found.pages == 2
    assert found.content_type == "application/pdf"
    assert found.text == "Line one\nLine (two)\n\nPage two"


def test_a_pdf_is_known_by_its_bytes_whatever_its_name() -> None:
    assert extract("upload", pdf_bytes([["Hello"]])).content_type == "application/pdf"


def test_text_is_cleaned() -> None:
    found = extract("jd.txt", b"  \r\nTitle  \r\n\r\n\r\n\r\nBody\n\n")
    assert found.text == "Title\n\nBody"
    assert found.pages == 1


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("a.pdf", b"", "This file is empty."),
        ("a.docx", b"PK\x03\x04", "Parley can read PDFs, text files and CSV exports."),
        ("a.pdf", pdf_bytes([[]]), "It may be a scan"),
        # A small file whose content stream inflates past pypdf's decompression limit.
        ("bomb.pdf", pdf_bytes([["x"]], inflate_to=200_000_000), "This PDF couldn't be read."),
    ],
)
def test_unreadable(name: str, data: bytes, message: str) -> None:
    with pytest.raises(Unreadable, match=message):
        extract(name, data)


def test_a_pdf_over_the_page_cap_is_refused_before_extraction() -> None:
    with pytest.raises(Unreadable, match=f"over {MAX_PAGES} pages"):
        extract("book.pdf", pdf_bytes([["x"]] * (MAX_PAGES + 1)))
