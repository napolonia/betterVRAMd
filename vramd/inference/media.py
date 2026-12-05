"""Bounded local image input helpers for multimodal inference."""

from __future__ import annotations

import base64
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from collections.abc import Sequence

DEFAULT_MAX_IMAGE_BYTES = 8 * 1024 * 1024
DEFAULT_MAX_IMAGES = 4
DEFAULT_MAX_TOTAL_IMAGE_BYTES = 16 * 1024 * 1024

_IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)


class ImageInputError(ValueError):
    """Raised when a local image cannot be safely accepted."""


@dataclass(frozen=True, slots=True)
class ImageInput:
    """Validated image bytes; repr intentionally omits the potentially large payload."""

    path: Path
    mime_type: str
    data: bytes = field(repr=False)

    @property
    def size_bytes(self) -> int:
        return len(self.data)

    def to_message_part(self) -> dict[str, object]:
        """Return a path-only internal part so scheduler history stores no image bytes."""
        return {
            "type": "image_file",
            "path": str(self.path),
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
        }


def _detect_image_mime(data: bytes) -> str:
    for signature, mime_type in _IMAGE_SIGNATURES:
        if data.startswith(signature):
            if mime_type == "image/png":
                if len(data) < 33 or data[12:16] != b"IHDR":
                    raise ImageInputError("PNG image is truncated or has no IHDR header.")
            elif len(data) < 4 or not data.endswith(b"\xff\xd9"):
                raise ImageInputError("JPEG image is truncated or has no end marker.")
            return mime_type

    if (
        len(data) >= 16
        and data[:4] == b"RIFF"
        and data[8:12] == b"WEBP"
    ):
        declared_size = int.from_bytes(data[4:8], "little") + 8
        if declared_size != len(data) or len(data) < 20:
            raise ImageInputError("WebP image is truncated or has an invalid RIFF length.")
        return "image/webp"

    raise ImageInputError("Unsupported image format; supported formats are JPEG, PNG and WebP.")


def load_image(
    path: str | Path,
    *,
    max_bytes: int = DEFAULT_MAX_IMAGE_BYTES,
) -> ImageInput:
    """Read one regular local image with a strict byte limit and signature checks."""
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes < 1:
        raise ValueError("max_bytes must be a positive integer.")
    try:
        source = Path(path).expanduser()
    except (TypeError, ValueError) as exc:
        raise ImageInputError(f"Invalid image path: {path!r}") from exc

    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(source, flags)
    except OSError as exc:
        raise ImageInputError(f"Cannot open image '{source}': {exc.strerror or exc}") from exc

    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ImageInputError(f"Image path is not a regular file: '{source}'.")
        if metadata.st_size <= 0:
            raise ImageInputError(f"Image file is empty: '{source}'.")
        if metadata.st_size > max_bytes:
            raise ImageInputError(
                f"Image '{source}' is {metadata.st_size} bytes; limit is {max_bytes} bytes."
            )

        chunks = []
        remaining = max_bytes + 1
        while remaining:
            chunk = os.read(descriptor, min(1024 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
    finally:
        os.close(descriptor)

    if len(data) > max_bytes:
        raise ImageInputError(f"Image '{source}' exceeds the {max_bytes}-byte limit.")
    if len(data) != metadata.st_size:
        raise ImageInputError(f"Image '{source}' changed while it was being read.")

    mime_type = _detect_image_mime(data)
    return ImageInput(path=source, mime_type=mime_type, data=data)


def image_to_data_url(image: ImageInput) -> str:
    """Encode a validated image as a MIME-correct base64 data URL."""
    if not isinstance(image, ImageInput):
        raise TypeError("image must be an ImageInput.")
    encoded = base64.b64encode(image.data).decode("ascii")
    return f"data:{image.mime_type};base64,{encoded}"


def validate_image_inputs(
    images: Sequence[ImageInput],
    *,
    max_images: int = DEFAULT_MAX_IMAGES,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_IMAGE_BYTES,
) -> tuple[ImageInput, ...]:
    """Enforce image count and aggregate decoded-byte limits."""
    if isinstance(images, (str, bytes)) or not isinstance(images, Sequence):
        raise TypeError("images must be a sequence of ImageInput values.")
    if not isinstance(max_images, int) or isinstance(max_images, bool) or max_images < 1:
        raise ValueError("max_images must be a positive integer.")
    if (
        not isinstance(max_total_bytes, int)
        or isinstance(max_total_bytes, bool)
        or max_total_bytes < 1
    ):
        raise ValueError("max_total_bytes must be a positive integer.")
    normalized = tuple(images)
    if len(normalized) > max_images:
        raise ImageInputError(f"At most {max_images} images are allowed per request.")
    if any(not isinstance(image, ImageInput) for image in normalized):
        raise TypeError("Every image must be an ImageInput.")
    total = sum(image.size_bytes for image in normalized)
    if total > max_total_bytes:
        raise ImageInputError(
            f"Combined image size is {total} bytes; limit is {max_total_bytes} bytes."
        )
    return normalized
