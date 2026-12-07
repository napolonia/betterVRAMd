import sys
from types import ModuleType, SimpleNamespace

import pytest

from vramd.db.pdf import (
    PDFExtractionError,
    extract_pdf_text,
)


def _install_reader(monkeypatch, pages, *, encrypted=False):
    class Reader:
        def __init__(self, stream, strict=True):
            assert strict is False
            assert stream.read(5) == b"%PDF-"
            self.pages = pages
            self.is_encrypted = encrypted

    module = ModuleType("pypdf")
    module.PdfReader = Reader
    monkeypatch.setitem(sys.modules, "pypdf", module)


def test_pdf_extraction_combines_page_text_within_limits(monkeypatch):
    _install_reader(
        monkeypatch,
        [SimpleNamespace(extract_text=lambda: " First page "),
         SimpleNamespace(extract_text=lambda: "Second page")],
    )

    assert extract_pdf_text(b"%PDF-test") == "First page\nSecond page"


def test_pdf_extraction_rejects_page_count_over_limit(monkeypatch):
    _install_reader(
        monkeypatch,
        [SimpleNamespace(extract_text=lambda: "page")] * 3,
    )

    with pytest.raises(PDFExtractionError, match="limit is 2 pages"):
        extract_pdf_text(b"%PDF-test", max_pages=2)


def test_pdf_extraction_rejects_encrypted_documents(monkeypatch):
    _install_reader(monkeypatch, [], encrypted=True)

    with pytest.raises(PDFExtractionError, match="Password-protected"):
        extract_pdf_text(b"%PDF-test")


def test_pdf_extraction_rejects_scanned_or_empty_text_documents(monkeypatch):
    _install_reader(
        monkeypatch,
        [SimpleNamespace(extract_text=lambda: "  ")],
    )

    with pytest.raises(PDFExtractionError, match="No selectable text"):
        extract_pdf_text(b"%PDF-test")


def test_pdf_extraction_rejects_extracted_text_over_limit(monkeypatch):
    _install_reader(
        monkeypatch,
        [SimpleNamespace(extract_text=lambda: "x" * 20)],
    )

    with pytest.raises(PDFExtractionError, match="exceeds"):
        extract_pdf_text(b"%PDF-test", max_text_bytes=10)


def test_pdf_extraction_reports_page_specific_parser_failure(monkeypatch):
    def fail():
        raise RuntimeError("private parser detail")

    _install_reader(monkeypatch, [SimpleNamespace(extract_text=fail)])

    with pytest.raises(PDFExtractionError, match="page 1"):
        extract_pdf_text(b"%PDF-test")


@pytest.mark.parametrize("data", [b"", b"not a pdf"])
def test_pdf_extraction_rejects_invalid_signatures(data):
    with pytest.raises(PDFExtractionError, match="signature|empty"):
        extract_pdf_text(data)


def test_pdf_extraction_rejects_source_over_limit(monkeypatch):
    from vramd.db.pdf import MAX_PDF_SOURCE_BYTES

    with pytest.raises(PDFExtractionError, match="source limit"):
        extract_pdf_text(b"%PDF-" + b"x" * MAX_PDF_SOURCE_BYTES)
