"""Managed local file storage for the Library workspace.

The first Library stage stores bounded text, Markdown and PDF files as opaque
documents. It deliberately does not extract, index, embed or send their content
to inference; retrieval is a separate capability.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

MAX_LIBRARY_FILE_BYTES = 10 * 1024 * 1024
SUPPORTED_LIBRARY_TYPES = {
    ".txt": ("text/plain",),
    ".md": ("text/markdown",),
    ".markdown": ("text/markdown",),
    ".pdf": ("application/pdf",),
    ".jpg": ("image/jpeg",),
    ".jpeg": ("image/jpeg",),
    ".png": ("image/png",),
    ".webp": ("image/webp",),
}


class LibraryStoreError(Exception):
    """Base error for managed Library operations."""


class LibraryFileNotFoundError(LibraryStoreError):
    """Raised when a Library document does not exist."""


class LibraryStore:
    """Persist user-selected documents outside the source checkout."""

    def __init__(self, directory: Path | str):
        self.directory = Path(directory).expanduser()
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.directory.is_symlink() or not self.directory.is_dir():
            raise LibraryStoreError("Library storage path must be a real directory.")
        self.directory = self.directory.resolve()
        self.files_directory = self.directory / "files"
        self.files_directory.mkdir(mode=0o700, exist_ok=True)
        if self.files_directory.is_symlink() or not self.files_directory.is_dir():
            raise LibraryStoreError("Library file storage path is unsafe.")
        os.chmod(self.directory, 0o700)
        os.chmod(self.files_directory, 0o700)
        self.database_file = self.directory / "library.sqlite3"
        self._initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_file, timeout=10.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS library_files (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    extension TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL CHECK(size_bytes > 0 AND size_bytes <= ?),
                    sha256 TEXT NOT NULL CHECK(length(sha256) = 64),
                    storage_key TEXT NOT NULL UNIQUE,
                    created_at REAL NOT NULL
                )
                """.replace("<= ?", f"<= {MAX_LIBRARY_FILE_BYTES}")
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS library_files_created "
                "ON library_files(created_at DESC, id)"
            )

    @staticmethod
    def _validate_filename(filename: str) -> tuple[str, str, str]:
        if not isinstance(filename, str):
            raise ValueError("Filename must be a string.")
        filename = filename.strip()
        if (
            not filename or len(filename) > 200
            or filename in {".", ".."}
            or "/" in filename or "\\" in filename
            or any(ord(char) < 32 or ord(char) == 127 for char in filename)
        ):
            raise ValueError("Filename must be a simple name of 1 to 200 characters.")
        extension = Path(filename).suffix.lower()
        allowed = SUPPORTED_LIBRARY_TYPES.get(extension)
        if allowed is None:
            raise ValueError("Supported Library files are TXT, Markdown, PDF, JPEG, PNG and WebP.")
        return filename, extension, allowed[0]

    @staticmethod
    def _validate_content(mime_type: str, expected_mime: str, data: bytes) -> None:
        if mime_type != expected_mime:
            raise ValueError("File type does not match its filename extension.")
        if not isinstance(data, bytes) or not data or len(data) > MAX_LIBRARY_FILE_BYTES:
            raise ValueError(f"File must contain between 1 and {MAX_LIBRARY_FILE_BYTES} bytes.")
        if mime_type == "application/pdf":
            if not data.startswith(b"%PDF-"):
                raise ValueError("The uploaded file does not have a valid PDF signature.")
        elif mime_type.startswith("image/"):
            signatures = {
                "image/jpeg": data.startswith(b"\\xff\\xd8\\xff"),
                "image/png": data.startswith(b"\\x89PNG\\r\\n\\x1a\\n"),
                "image/webp": (
                    len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
                ),
            }
            if not signatures.get(mime_type, False):
                raise ValueError("The uploaded image does not have a valid file signature.")
        else:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError("Text and Markdown files must use UTF-8 encoding.") from exc
            if any(ord(char) == 0 for char in text):
                raise ValueError("Text and Markdown files cannot contain NUL characters.")

    def _file_path(self, storage_key: str) -> Path:
        if (
            not isinstance(storage_key, str) or len(storage_key) != 36
            or not storage_key.endswith(".bin")
            or any(char not in "0123456789abcdef" for char in storage_key[:32])
        ):
            raise LibraryStoreError("Invalid Library storage key.")
        return self.files_directory / storage_key

    @staticmethod
    def _metadata(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "filename": row["filename"],
            "extension": row["extension"],
            "mime_type": row["mime_type"],
            "size_bytes": row["size_bytes"],
            "sha256": row["sha256"],
            "created_at": row["created_at"],
        }

    def save_file(self, filename: str, mime_type: str, data: bytes) -> dict[str, Any]:
        filename, extension, expected_mime = self._validate_filename(filename)
        self._validate_content(mime_type, expected_mime, data)
        file_id = uuid.uuid4().hex
        storage_key = f"{file_id}.bin"
        target = self._file_path(storage_key)
        temporary = self.files_directory / f".{uuid.uuid4().hex}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(temporary, flags, 0o600)
        try:
            view = memoryview(data)
            offset = 0
            while offset < len(view):
                written = os.write(descriptor, view[offset:])
                if written <= 0:
                    raise OSError("Unable to write Library file.")
                offset += written
            os.fsync(descriptor)
        except Exception:
            os.close(descriptor)
            temporary.unlink(missing_ok=True)
            raise
        else:
            os.close(descriptor)
        digest = hashlib.sha256(data).hexdigest()
        created_at = time.time()
        try:
            os.replace(temporary, target)
            with self._connection() as connection:
                connection.execute(
                    """
                    INSERT INTO library_files(
                        id, filename, extension, mime_type, size_bytes,
                        sha256, storage_key, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (file_id, filename, extension, mime_type, len(data),
                     digest, storage_key, created_at),
                )
        except Exception:
            temporary.unlink(missing_ok=True)
            target.unlink(missing_ok=True)
            raise
        return {
            "id": file_id, "filename": filename, "extension": extension,
            "mime_type": mime_type, "size_bytes": len(data),
            "sha256": digest, "created_at": created_at,
        }

    def list_files(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ValueError("Library limit must be between 1 and 200.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("Library offset must be a non-negative integer.")
        with self._connection() as connection:
            total = connection.execute("SELECT COUNT(*) FROM library_files").fetchone()[0]
            rows = connection.execute(
                "SELECT * FROM library_files ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return {
            "data": [self._metadata(row) for row in rows],
            "pagination": {
                "limit": limit, "offset": offset, "total": total,
                "has_more": offset + len(rows) < total,
            },
        }

    def get_metadata(self, file_id: str) -> dict[str, Any]:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM library_files WHERE id = ?", (file_id,)
            ).fetchone()
        if row is None:
            raise LibraryFileNotFoundError("Library file not found.")
        return self._metadata(row)

    def get_file(self, file_id: str) -> tuple[dict[str, Any], bytes]:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM library_files WHERE id = ?", (file_id,)
            ).fetchone()
        if row is None:
            raise LibraryFileNotFoundError("Library file not found.")
        metadata = self._metadata(row)
        path = self._file_path(row["storage_key"])
        descriptor = os.open(
            path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_size != metadata["size_bytes"]:
                raise LibraryStoreError("Stored Library file metadata does not match its file.")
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
        if (
            len(data) != metadata["size_bytes"]
            or hashlib.sha256(data).hexdigest() != metadata["sha256"]
        ):
            raise LibraryStoreError("Stored Library file failed its integrity check.")
        return metadata, data

    def delete_file(self, file_id: str) -> bool:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT storage_key FROM library_files WHERE id = ?", (file_id,)
            ).fetchone()
            if row is None:
                return False
            connection.execute("DELETE FROM library_files WHERE id = ?", (file_id,))
        try:
            self._file_path(row["storage_key"]).unlink(missing_ok=True)
        except OSError:
            # Metadata deletion is authoritative; orphan cleanup can be added later.
            pass
        return True
