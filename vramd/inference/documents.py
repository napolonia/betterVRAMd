"""Bounded local document input for interactive CLI chat."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from vramd.db import (
    MAX_LIBRARY_FILE_BYTES,
    MAX_PDF_EXTRACTED_TEXT_BYTES,
    extract_pdf_text,
)


MAX_CHAT_DOCUMENTS = 4
MAX_CHAT_DOCUMENT_TEXT_BYTES = MAX_PDF_EXTRACTED_TEXT_BYTES
_SUPPORTED_TEXT_TYPES = {".txt", ".md", ".markdown"}


class DocumentInputError(ValueError):
    """Raised when a local chat document cannot be safely attached."""


def load_document(path: str | Path) -> dict[str, object]:
    """Read one bounded local text/Markdown/PDF file and return extracted text."""
    try:
        source = Path(path).expanduser()
    except (TypeError, ValueError) as exc:
        raise DocumentInputError(f"Invalid document path: {path!r}") from exc

    extension = source.suffix.lower()
    if extension not in _SUPPORTED_TEXT_TYPES | {".pdf"}:
        raise DocumentInputError(
            "Supported chat documents are .txt, .md, .markdown and text-based .pdf files."
        )

    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(source, flags)
    except OSError as exc:
        raise DocumentInputError(
            f"Cannot open document '{source}': {exc.strerror or exc}"
        ) from exc

    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise DocumentInputError(f"Document path is not a regular file: '{source}'.")
        if metadata.st_size <= 0:
            raise DocumentInputError(f"Document is empty: '{source}'.")
        if metadata.st_size > MAX_LIBRARY_FILE_BYTES:
            raise DocumentInputError(
                f"Document is {metadata.st_size} bytes; the source limit is "
                f"{MAX_LIBRARY_FILE_BYTES} bytes."
            )
        chunks = []
        remaining = MAX_LIBRARY_FILE_BYTES + 1
        while remaining:
            chunk = os.read(descriptor, min(1024 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
    finally:
        os.close(descriptor)

    if len(data) != metadata.st_size:
        raise DocumentInputError(f"Document '{source}' changed while it was being read.")

    if extension == ".pdf":
        try:
            content_text = extract_pdf_text(
                data, max_text_bytes=MAX_CHAT_DOCUMENT_TEXT_BYTES
            )
        except ValueError as exc:
            raise DocumentInputError(str(exc)) from exc
    else:
        try:
            content_text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DocumentInputError("Text and Markdown files must use UTF-8 encoding.") from exc
        if "\x00" in content_text:
            raise DocumentInputError("Text and Markdown files cannot contain NUL characters.")
        if len(content_text.encode("utf-8")) > MAX_CHAT_DOCUMENT_TEXT_BYTES:
            raise DocumentInputError(
                "Extracted document text exceeds the 128 KiB chat attachment limit."
            )
        if not content_text.strip():
            raise DocumentInputError("Document contains no text.")

    return {
        "filename": source.name,
        "content_text": content_text,
        "size_bytes": len(data),
        "content_text_size_bytes": len(content_text.encode("utf-8")),
    }
