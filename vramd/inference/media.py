"""Bounded local image input helpers for multimodal inference."""

from __future__ import annotations

import base64
import hashlib
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from collections.abc import Mapping, Sequence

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
    width: int = field(init=False)
    height: int = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.path, Path):
            raise TypeError("ImageInput.path must be a Path.")
        if not isinstance(self.data, bytes) or not self.data:
            raise TypeError("ImageInput.data must be non-empty bytes.")
        if len(self.data) > DEFAULT_MAX_IMAGE_BYTES:
            raise ImageInputError("ImageInput exceeds the per-image byte limit.")
        detected = _detect_image_mime(self.data)
        if self.mime_type != detected:
            raise ImageInputError("ImageInput MIME type does not match its image data.")
        width, height, animated = _image_dimensions(self.data, detected)
        if animated:
            raise ImageInputError("Animated PNG and WebP images are not supported.")
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "height", height)

    @property
    def size_bytes(self) -> int:
        return len(self.data)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    def to_message_part(self) -> dict[str, object]:
        """Return a path-only internal part so scheduler history stores no image bytes."""
        return {
            "type": "image_file",
            "path": str(self.path),
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "width": self.width,
            "height": self.height,
        }


def _detect_image_mime(data: bytes) -> str:
    for signature, mime_type in _IMAGE_SIGNATURES:
        if data.startswith(signature):
            if mime_type == "image/png":
                if len(data) < 45 or data[12:16] != b"IHDR" or data[-8:-4] != b"IEND":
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


def _image_dimensions(data: bytes, mime_type: str) -> tuple[int, int, bool]:
    """Read encoded pixel dimensions without decoding image pixels."""
    animated = False
    if mime_type == "image/png":
        if len(data) < 24 or int.from_bytes(data[8:12], "big") != 13:
            raise ImageInputError("PNG image has an invalid IHDR chunk.")
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        position = 8
        while position + 12 <= len(data):
            chunk_length = int.from_bytes(data[position:position + 4], "big")
            chunk_type = data[position + 4:position + 8]
            chunk_end = position + 12 + chunk_length
            if chunk_end > len(data):
                raise ImageInputError("PNG image contains a truncated chunk.")
            if chunk_type == b"acTL":
                animated = True
            if chunk_type == b"IEND":
                break
            position = chunk_end
    elif mime_type == "image/jpeg":
        position = 2
        width = height = 0
        start_of_frame = {
            0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
            0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
        }
        while position < len(data):
            if data[position] != 0xFF:
                raise ImageInputError("JPEG image has an invalid marker sequence.")
            while position < len(data) and data[position] == 0xFF:
                position += 1
            if position >= len(data):
                break
            marker = data[position]
            position += 1
            if marker in {0xD9, 0xDA}:
                break
            if marker == 0x01 or 0xD0 <= marker <= 0xD8:
                continue
            if position + 2 > len(data):
                raise ImageInputError("JPEG image has a truncated segment header.")
            segment_length = int.from_bytes(data[position:position + 2], "big")
            if segment_length < 2 or position + segment_length > len(data):
                raise ImageInputError("JPEG image has an invalid segment length.")
            if marker in start_of_frame:
                segment = data[position + 2:position + segment_length]
                if len(segment) < 6:
                    raise ImageInputError("JPEG image has a truncated frame header.")
                height = int.from_bytes(segment[1:3], "big")
                width = int.from_bytes(segment[3:5], "big")
                components = segment[5]
                if components < 1 or len(segment) < 6 + 3 * components:
                    raise ImageInputError("JPEG image has an invalid frame component table.")
                break
            position += segment_length
        if not width or not height:
            raise ImageInputError("JPEG image has no supported frame-dimension header.")
    elif mime_type == "image/webp":
        if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
            raise ImageInputError("WebP image has an invalid RIFF header.")
        riff_end = int.from_bytes(data[4:8], "little") + 8
        position = 12
        width = height = 0
        while position + 8 <= min(riff_end, len(data)):
            chunk_type = data[position:position + 4]
            chunk_size = int.from_bytes(data[position + 4:position + 8], "little")
            chunk_start = position + 8
            chunk_end = chunk_start + chunk_size
            if chunk_end > riff_end or chunk_end > len(data):
                raise ImageInputError("WebP image contains a truncated chunk.")
            chunk = data[chunk_start:chunk_end]
            if chunk_type == b"VP8X":
                if len(chunk) < 10:
                    raise ImageInputError("WebP extended header is truncated.")
                animated = bool(chunk[0] & 0x02)
                width = 1 + int.from_bytes(chunk[4:7], "little")
                height = 1 + int.from_bytes(chunk[7:10], "little")
                break
            if chunk_type == b"VP8L":
                if len(chunk) < 5 or chunk[0] != 0x2F:
                    raise ImageInputError("WebP lossless header is invalid.")
                bits = int.from_bytes(chunk[1:5], "little")
                width = 1 + (bits & 0x3FFF)
                height = 1 + ((bits >> 14) & 0x3FFF)
                break
            if chunk_type == b"VP8 ":
                if (
                    len(chunk) < 10
                    or chunk[3:6] != b"\x9d\x01\x2a"
                ):
                    raise ImageInputError("WebP lossy frame header is invalid.")
                width = int.from_bytes(chunk[6:8], "little") & 0x3FFF
                height = int.from_bytes(chunk[8:10], "little") & 0x3FFF
                break
            position = chunk_end + (chunk_size & 1)
        if not width or not height:
            raise ImageInputError("WebP image has no supported frame-dimension header.")
    else:
        raise ImageInputError("Unsupported image format for dimension extraction.")

    if (
        isinstance(width, bool) or isinstance(height, bool)
        or not 1 <= width <= 0xFFFFFFFF
        or not 1 <= height <= 0xFFFFFFFF
    ):
        raise ImageInputError("Image dimensions are invalid.")
    return width, height, animated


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
    if any(image.size_bytes > DEFAULT_MAX_IMAGE_BYTES for image in normalized):
        raise ImageInputError("An image exceeds the per-image byte limit.")
    total = sum(image.size_bytes for image in normalized)
    if total > max_total_bytes:
        raise ImageInputError(
            f"Combined image size is {total} bytes; limit is {max_total_bytes} bytes."
        )
    return normalized


def normalize_message_content(content: object) -> str | tuple[dict[str, object], ...]:
    """Validate text or the private path-only multimodal message representation."""
    if isinstance(content, str):
        if not content.strip():
            raise ValueError("Message content cannot be empty.")
        return content
    if isinstance(content, (str, bytes)) or not isinstance(content, Sequence) or not content:
        raise ValueError("Message content must be non-empty text or typed content parts.")

    normalized: list[dict[str, object]] = []
    for part in content:
        if not isinstance(part, Mapping):
            raise TypeError("Every message content part must be a mapping.")
        part_type = part.get("type")
        if part_type == "text":
            text = part.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Text content parts must contain non-empty text.")
            normalized.append({"type": "text", "text": text})
        elif part_type == "image_file":
            path = part.get("path")
            mime_type = part.get("mime_type")
            size_bytes = part.get("size_bytes")
            sha256 = part.get("sha256")
            width = part.get("width")
            height = part.get("height")
            if not isinstance(path, str) or not path.strip():
                raise ValueError("Image content parts require a non-empty local path.")
            if mime_type not in {"image/jpeg", "image/png", "image/webp"}:
                raise ValueError("Image content part has an unsupported MIME type.")
            if (
                isinstance(size_bytes, bool)
                or not isinstance(size_bytes, int)
                or not 1 <= size_bytes <= DEFAULT_MAX_IMAGE_BYTES
            ):
                raise ValueError("Image content part has an invalid byte size.")
            if (
                not isinstance(sha256, str)
                or len(sha256) != 64
                or any(char not in "0123456789abcdef" for char in sha256)
            ):
                raise ValueError("Image content part has an invalid SHA-256 digest.")
            if (
                isinstance(width, bool) or not isinstance(width, int)
                or isinstance(height, bool) or not isinstance(height, int)
                or not 1 <= width <= 0xFFFFFFFF
                or not 1 <= height <= 0xFFFFFFFF
            ):
                raise ValueError("Image content part has invalid pixel dimensions.")
            normalized.append({
                "type": "image_file",
                "path": path,
                "mime_type": mime_type,
                "size_bytes": size_bytes,
                "sha256": sha256,
                "width": width,
                "height": height,
            })
        else:
            raise ValueError(f"Unsupported message content part type: {part_type!r}.")
    if not any(part["type"] == "image_file" for part in normalized):
        raise ValueError("Typed content parts must include a supported local image.")
    return tuple(normalized)


@dataclass(frozen=True, slots=True)
class ImageWorkloadDescriptor:
    """Small, payload-free summary of normalized image parts in one request."""

    image_count: int
    total_bytes: int
    mime_types: frozenset[str]
    max_pixels_per_image: int
    total_pixels: int


def describe_image_workload(
    messages: Sequence[Mapping[str, object] | tuple[str, object]],
) -> ImageWorkloadDescriptor | None:
    """Summarize normalized image metadata without opening or decoding files."""
    if isinstance(messages, (str, bytes)) or not isinstance(messages, Sequence):
        raise TypeError("messages must be a sequence of message mappings.")

    image_parts: list[Mapping[str, object]] = []
    for message in messages:
        if isinstance(message, Mapping):
            content = message.get("content")
        elif (
            isinstance(message, (tuple, list))
            and len(message) == 2
            and isinstance(message[0], str)
        ):
            content = message[1]
        else:
            raise TypeError("Every message must be a mapping or (role, content) pair.")
        if isinstance(content, str):
            continue
        if isinstance(content, (str, bytes)) or not isinstance(content, Sequence):
            continue
        for part in content:
            if not isinstance(part, Mapping) or part.get("type") != "image_file":
                continue
            size_bytes = part.get("size_bytes")
            mime_type = part.get("mime_type")
            width = part.get("width")
            height = part.get("height")
            if (
                isinstance(size_bytes, bool)
                or not isinstance(size_bytes, int)
                or not 1 <= size_bytes <= DEFAULT_MAX_IMAGE_BYTES
                or mime_type not in {"image/jpeg", "image/png", "image/webp"}
                or isinstance(width, bool) or not isinstance(width, int)
                or isinstance(height, bool) or not isinstance(height, int)
                or not 1 <= width <= 0xFFFFFFFF
                or not 1 <= height <= 0xFFFFFFFF
            ):
                raise ImageInputError(
                    "Image request metadata is invalid; resubmit the image."
                )
            image_parts.append(part)

    if not image_parts:
        return None
    if len(image_parts) > DEFAULT_MAX_IMAGES:
        raise ImageInputError(
            f"At most {DEFAULT_MAX_IMAGES} images are allowed per request."
        )
    total_bytes = sum(int(part["size_bytes"]) for part in image_parts)
    pixel_counts = [int(part["width"]) * int(part["height"]) for part in image_parts]
    if total_bytes > DEFAULT_MAX_TOTAL_IMAGE_BYTES:
        raise ImageInputError(
            "Combined image size exceeds the request limit."
        )
    return ImageWorkloadDescriptor(
        image_count=len(image_parts),
        total_bytes=total_bytes,
        mime_types=frozenset(str(part["mime_type"]) for part in image_parts),
        max_pixels_per_image=max(pixel_counts),
        total_pixels=sum(pixel_counts),
    )


def message_contains_images(content: str | Sequence[Mapping[str, object]]) -> bool:
    """Return whether normalized message content contains local image parts."""
    return (
        not isinstance(content, str)
        and any(
            isinstance(part, Mapping) and part.get("type") == "image_file"
            for part in content
        )
    )
