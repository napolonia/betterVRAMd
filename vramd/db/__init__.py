"""Persistence services for betterVRAMd."""

from vramd.db.attachments import (
    AttachmentNotFoundError,
    AttachmentStore,
    AttachmentStoreError,
)
from vramd.db.pdf import (\n    MAX_PDF_EXTRACTED_TEXT_BYTES,\n    MAX_PDF_SOURCE_BYTES,\n    MAX_PDF_PAGES,\n    PDFExtractionError,\n    PDFExtractionUnavailableError,\n    extract_pdf_text,\n)\nfrom vramd.db.library import (
    MAX_LIBRARY_FILE_BYTES,
    LibraryFileNotFoundError,
    LibraryStore,
    LibraryStoreError,
)
from vramd.db.database import (
    ConversationDatabase,
    ConversationDatabaseError,
    ConversationNotFoundError,
)

__all__ = [
    "AttachmentNotFoundError",
    "AttachmentStore",
    "AttachmentStoreError",
    "ConversationDatabase",
    "ConversationDatabaseError",
    "ConversationNotFoundError",
    "MAX_LIBRARY_FILE_BYTES",\n    "MAX_PDF_EXTRACTED_TEXT_BYTES",\n    "MAX_PDF_SOURCE_BYTES",\n    "MAX_PDF_PAGES",\n    "PDFExtractionError",\n    "PDFExtractionUnavailableError",\n    "extract_pdf_text",
    "LibraryFileNotFoundError",
    "LibraryStore",
    "LibraryStoreError",
]
