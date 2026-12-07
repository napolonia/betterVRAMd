"""Bounded text extraction for explicitly attached Library PDFs.

PDFs are parsed only when a user explicitly attaches one to chat. This module
does not index documents or perform OCR.
"""
from __future__ import annotations

from io import BytesIO

MAX_PDF_SOURCE_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 100
MAX_PDF_EXTRACTED_TEXT_BYTES = 128 * 1024


class PDFExtractionError(ValueError):
    """A PDF cannot be safely or usefully converted to bounded text."""


class PDFExtractionUnavailableError(PDFExtractionError):
    """The optional pypdf dependency is not installed."""


def extract_pdf_text(
    data: bytes,
    *,
    max_pages: int = MAX_PDF_PAGES,
    max_text_bytes: int = MAX_PDF_EXTRACTED_TEXT_BYTES,
) -> str:
    """Extract bounded text from a PDF byte string.

    Input size is bounded by LibraryStore before this function is called.
    Page count and UTF-8 output are bounded here. Image-only/scanned PDFs are
    rejected rather than silently returning empty context; OCR is not provided.
    """
    if not isinstance(data, bytes) or not data:
        raise PDFExtractionError("The PDF is empty or invalid.")
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise ValueError("max_pages must be a positive integer.")
    if (
        isinstance(max_text_bytes, bool)
        or not isinstance(max_text_bytes, int)
        or max_text_bytes < 1
    ):
        raise ValueError("max_text_bytes must be a positive integer.")
    if len(data) > MAX_PDF_SOURCE_BYTES:
        raise PDFExtractionError(
            f"The PDF exceeds the {MAX_PDF_SOURCE_BYTES // (1024 * 1024)} MiB source limit."
        )
    if not data.startswith(b"%PDF-"):
        raise PDFExtractionError("The file does not have a valid PDF signature.")

    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise PDFExtractionUnavailableError(
            "PDF text extraction requires the optional pypdf dependency. "
            "Install it with: pip install -r requirements-pdf.txt"
        ) from exc

    try:
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise PDFExtractionError("Password-protected PDFs cannot be attached.")
        page_count = len(reader.pages)
        if page_count < 1:
            raise PDFExtractionError("The PDF contains no pages.")
        if page_count > max_pages:
            raise PDFExtractionError(
                f"The PDF has {page_count} pages; the limit is {max_pages} pages."
            )

        extracted: list[str] = []
        total_bytes = 0
        for page_number, page in enumerate(reader.pages, start=1):
            try:
                text = page.extract_text()
            except Exception as exc:
                raise PDFExtractionError(
                    f"Text extraction failed on PDF page {page_number}."
                ) from exc
            if not isinstance(text, str):
                text = ""
            text = text.strip()
            if not text:
                continue
            encoded_size = len(text.encode("utf-8"))
            separator_size = 1 if extracted else 0
            if total_bytes + separator_size + encoded_size > max_text_bytes:
                raise PDFExtractionError(
                    f"Extracted PDF text exceeds the {max_text_bytes // 1024} KiB attachment limit."
                )
            extracted.append(text)
            total_bytes += separator_size + encoded_size

        result = "\n".join(extracted).strip()
        if not result:
            raise PDFExtractionError(
                "No selectable text was found in this PDF. Scanned/image-only PDFs require OCR, which is not supported."
            )
        return result
    except PDFExtractionError:
        raise
    except Exception as exc:
        raise PDFExtractionError(
            "The PDF is malformed or could not be read."
        ) from exc
