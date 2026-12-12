import base64

import pytest

from vramd.inference.media import (
    ImageInputError,
    image_to_data_url,
    describe_image_workload,
    load_image,
    normalize_message_content,
    validate_image_inputs,
)

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
)


def write_png(path, data=PNG_1X1):
    path.write_bytes(data)
    return path


def test_load_image_detects_png_from_content_not_filename(tmp_path):
    path = write_png(tmp_path / "photo.bin")

    image = load_image(path)

    assert image.mime_type == "image/png"
    assert image.data == PNG_1X1
    assert image.size_bytes == len(PNG_1X1)
    assert image.to_message_part() == {
        "type": "image_file",
        "path": str(path),
        "mime_type": "image/png",
        "size_bytes": len(PNG_1X1),
        "sha256": image.sha256,
        "width": 1,
        "height": 1,
    }


def test_image_to_data_url_uses_detected_mime_type(tmp_path):
    image = load_image(write_png(tmp_path / "image.png"))

    assert image_to_data_url(image).startswith("data:image/png;base64,")
    assert image_to_data_url(image).endswith(base64.b64encode(PNG_1X1).decode("ascii"))


def test_load_image_rejects_oversized_file_before_reading(tmp_path):
    path = write_png(tmp_path / "large.png", PNG_1X1 + b"x" * 10)

    with pytest.raises(ImageInputError, match="limit is"):
        load_image(path, max_bytes=len(PNG_1X1))


def test_load_image_rejects_empty_and_truncated_files(tmp_path):
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    truncated = tmp_path / "truncated.jpg"
    truncated.write_bytes(b"\xff\xd8\xff\xe0")

    with pytest.raises(ImageInputError, match="empty"):
        load_image(empty)
    with pytest.raises(ImageInputError, match="truncated"):
        load_image(truncated)


def test_load_image_rejects_unsupported_signature(tmp_path):
    path = tmp_path / "image.png"
    path.write_bytes(b"not an image")

    with pytest.raises(ImageInputError, match="Unsupported image format"):
        load_image(path)


def test_load_image_rejects_symlink_when_supported(tmp_path):
    target = write_png(tmp_path / "target.png")
    link = tmp_path / "link.png"
    link.symlink_to(target)

    with pytest.raises(ImageInputError, match="Cannot open image"):
        load_image(link)


def test_validate_image_inputs_enforces_count_and_aggregate_size(tmp_path):
    image = load_image(write_png(tmp_path / "image.png"))

    with pytest.raises(ImageInputError, match="At most 1"):
        validate_image_inputs([image, image], max_images=1)
    with pytest.raises(ImageInputError, match="Combined image size"):
        validate_image_inputs([image], max_total_bytes=image.size_bytes - 1)


def test_normalize_message_content_preserves_text_and_image_order():
    content = normalize_message_content([
        {"type": "text", "text": "describe this"},
        {
            "type": "image_file",
            "path": "/tmp/image.png",
            "mime_type": "image/png",
            "size_bytes": 68,
            "sha256": "0" * 64,
            "width": 1,
            "height": 1,
        },
        {"type": "text", "text": "focus on the background"},
    ])

    assert [part["type"] for part in content] == ["text", "image_file", "text"]


def test_normalize_message_content_rejects_invalid_image_parts():
    with pytest.raises(ValueError, match="unsupported MIME"):
        normalize_message_content([{
            "type": "image_file",
            "path": "/tmp/image.svg",
            "mime_type": "image/svg+xml",
            "size_bytes": 12,
        }])


def test_load_image_detects_jpeg_and_webp_signatures(tmp_path):
    jpeg = tmp_path / "photo.jpg"
    jpeg.write_bytes(bytes.fromhex("ffd8 ffc0 000b 08 0001 0001 01 01 11 00 ffd9"))
    webp = tmp_path / "photo.webp"
    webp_payload = b"\x2f\x00\x00\x00\x00"  # VP8L 1x1 dimensions
    webp_chunk = b"VP8L" + len(webp_payload).to_bytes(4, "little") + webp_payload
    webp_body = b"WEBP" + webp_chunk + b"\x00"
    webp.write_bytes(b"RIFF" + len(webp_body).to_bytes(4, "little") + webp_body)

    assert load_image(jpeg).mime_type == "image/jpeg"
    assert load_image(webp).mime_type == "image/webp"
    assert (load_image(jpeg).width, load_image(jpeg).height) == (1, 1)
    assert (load_image(webp).width, load_image(webp).height) == (1, 1)



def test_animated_webp_is_rejected_before_admission(tmp_path):
    payload = b"\x02" + b"\x00" * 9
    chunk = b"VP8X" + len(payload).to_bytes(4, "little") + payload
    body = b"WEBP" + chunk
    path = tmp_path / "animated.webp"
    path.write_bytes(b"RIFF" + len(body).to_bytes(4, "little") + body)

    with pytest.raises(ImageInputError, match="Animated"):
        load_image(path)


def test_normalize_message_content_requires_image_fingerprint():
    with pytest.raises(ValueError, match="SHA-256"):
        normalize_message_content([{
            "type": "image_file",
            "path": "/tmp/image.png",
            "mime_type": "image/png",
            "size_bytes": 68,
        }])


def test_normalize_message_content_rejects_text_only_typed_parts():
    with pytest.raises(ValueError, match="must include a supported local image"):
        normalize_message_content([{"type": "text", "text": "plain text"}])



def test_describe_image_workload_summarizes_normalized_parts_without_payload():
    messages = [
        {"role": "user", "content": [
            {"type": "text", "text": "describe these"},
            {
                "type": "image_file",
                "path": "/tmp/a.jpg",
                "mime_type": "image/jpeg",
                "size_bytes": 123,
                "sha256": "a" * 64,
                "width": 10,
                "height": 20,
            },
            {
                "type": "image_file",
                "path": "/tmp/b.png",
                "mime_type": "image/png",
                "size_bytes": 456,
                "sha256": "b" * 64,
                "width": 30,
                "height": 40,
            },
        ]},
    ]

    descriptor = describe_image_workload(messages)

    assert descriptor.image_count == 2
    assert descriptor.total_bytes == 579
    assert descriptor.mime_types == frozenset({"image/jpeg", "image/png"})
    assert descriptor.max_pixels_per_image == 1200
    assert descriptor.total_pixels == 1400



def test_image_dimensions_are_extracted_for_png_jpeg_and_webp(tmp_path):
    png = load_image(write_png(tmp_path / "image.png"))
    jpeg_path = tmp_path / "image.jpg"
    jpeg_path.write_bytes(bytes.fromhex("ffd8 ffc0 000b 08 0001 0001 01 01 11 00 ffd9"))
    webp_path = tmp_path / "image.webp"
    payload = b"\x2f\x00\x00\x00\x00"
    chunk = b"VP8L" + len(payload).to_bytes(4, "little") + payload
    webp_body = b"WEBP" + chunk + b"\x00"
    webp_path.write_bytes(b"RIFF" + len(webp_body).to_bytes(4, "little") + webp_body)

    assert (png.width, png.height) == (1, 1)
    assert (load_image(jpeg_path).width, load_image(jpeg_path).height) == (1, 1)
    assert (load_image(webp_path).width, load_image(webp_path).height) == (1, 1)


def test_image_metadata_without_dimensions_is_rejected():
    with pytest.raises(ValueError, match="pixel dimensions"):
        normalize_message_content([{
            "type": "image_file", "path": "/tmp/image.jpg",
            "mime_type": "image/jpeg", "size_bytes": 10, "sha256": "0" * 64,
        }])


def test_describe_image_workload_returns_none_for_text_only_messages():
    assert describe_image_workload([
        {"role": "user", "content": "plain text"},
        {"role": "assistant", "content": [{"type": "text", "text": "reply"}]},
    ]) is None


def test_describe_image_workload_rejects_invalid_image_metadata():
    with pytest.raises(ImageInputError, match="metadata is invalid"):
        describe_image_workload([{
            "role": "user",
            "content": [{
                "type": "image_file",
                "mime_type": "image/jpeg",
                "size_bytes": 0,
            }],
        }])
