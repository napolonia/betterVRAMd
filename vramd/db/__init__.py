"""Persistence services for betterVRAMd."""

from vramd.db.attachments import (
    AttachmentNotFoundError,
    AttachmentStore,
    AttachmentStoreError,
)
from vramd.db.pdf import (
    MAX_PDF_EXTRACTED_TEXT_BYTES,
    MAX_PDF_SOURCE_BYTES,
    MAX_PDF_PAGES,
    PDFExtractionError,
    PDFExtractionUnavailableError,
    extract_pdf_text,
)\nfrom vramd.db.library import (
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
    "MAX_LIBRARY_FILE_BYTES",
    "MAX_PDF_EXTRACTED_TEXT_BYTES",
    "MAX_PDF_SOURCE_BYTES",
    "MAX_PDF_PAGES",
    "PDFExtractionError",
    "PDFExtractionUnavailableError",
    "extract_pdf_text",
    "LibraryFileNotFoundError",
    "LibraryStore",
    "LibraryStoreError",
]
