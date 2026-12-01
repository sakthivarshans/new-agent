import pymupdf
import pytest

from app.services.pdf_inspector import PdfError, compress_ranges, inspect_pdf, parse_page_range


def test_page_count_and_text_layers(sample_pdf):
    info = inspect_pdf(sample_pdf)
    assert info.page_count == 4
    assert info.scanned_pages == [3]           # blank page has no text layer
    assert info.to_dict()["document_kind"] == "mixed"


def test_not_a_pdf(tmp_path):
    f = tmp_path / "x.pdf"; f.write_bytes(b"hello world")
    with pytest.raises(PdfError) as e:
        inspect_pdf(f)
    assert e.value.code == "invalid_pdf"


def test_corrupted_pdf(tmp_path):
    f = tmp_path / "x.pdf"; f.write_bytes(b"%PDF-1.4\n garbage garbage")
    with pytest.raises(PdfError):
        inspect_pdf(f)


def test_password_protected(tmp_path, sample_pdf):
    out = tmp_path / "enc.pdf"
    d = pymupdf.open(sample_pdf)
    d.save(out, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    with pytest.raises(PdfError) as e:
        inspect_pdf(out)
    assert e.value.code == "password_protected"


def test_too_many_pages(sample_pdf):
    with pytest.raises(PdfError) as e:
        inspect_pdf(sample_pdf, max_pages=2)
    assert e.value.code == "too_many_pages"


def test_page_ranges():
    assert parse_page_range("all", 5) == [1, 2, 3, 4, 5]
    assert parse_page_range("1-2,4,9", 5) == [1, 2, 4]
    assert compress_ranges([1, 2, 3, 5, 7, 8]) == "1-3,5,7-8"
    with pytest.raises(PdfError):
        parse_page_range("9-12", 5)
    with pytest.raises(PdfError):
        parse_page_range("a-b", 5)
