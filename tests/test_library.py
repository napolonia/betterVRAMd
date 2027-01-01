"""Tests for managed Library document storage and HTTP routes."""
import base64
import json
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from vramd.api.server import BetterVRAMdAPI
from vramd.core.config import DEFAULT_CONFIG, VRAMdConfig, load_config
from vramd.db import LibraryFileNotFoundError, LibraryStore, LibraryStoreError


def _manager(directory: Path):
    config = SimpleNamespace(
        api_host="127.0.0.1",
        api_port=0,
        api_authentication=False,
        api_api_key_file=None,
        library_directory=directory / "library",
    )
    return SimpleNamespace(config=config, library_store=LibraryStore(config.library_directory))


def _request(base, path, *, method="GET", payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            content_type = response.headers.get("Content-Type", "")
            body = response.read()
            if content_type.startswith("application/json"):
                return response.status, json.loads(body)
            return response.status, body
    except urllib.error.HTTPError as error:
        body = error.read()
        return error.code, json.loads(body)


@pytest.fixture
def library_api(tmp_path):
    manager = _manager(tmp_path)
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    # This fixture exercises API routes with the embedded compatibility
    # runtime, not the application-manager-owned persistent Runtime Owner.
    api._toolbox_lifecycle_owner = api._get_toolbox_application_runtime()
    api.start()
    host, port = api.address
    yield manager, f"http://{host}:{port}"
    api.stop()


def test_library_store_persists_metadata_and_verified_content(tmp_path):
    directory = tmp_path / "library"
    store = LibraryStore(directory)
    source = b"# Notes\nA local document.\n"
    metadata = store.save_file("notes.md", "text/markdown", source)

    reopened = LibraryStore(directory)
    restored, data = reopened.get_file(metadata["id"])
    listing = reopened.list_files()

    assert data == source
    assert restored == metadata
    assert listing["data"] == [metadata]
    assert listing["pagination"]["total"] == 1
    assert (directory / "files").stat().st_mode & 0o077 == 0


@pytest.mark.parametrize(
    ("filename", "mime_type", "data"),
    [
        ("../secret.txt", "text/plain", b"secret"),
        ("..\\secret.txt", "text/plain", b"secret"),
        ("script.py", "text/plain", b"print('no')"),
        ("notes.md", "text/plain", b"# markdown"),
        ("notes.txt", "text/plain", b"\xff"),
        ("notes.txt", "text/plain", b"hello\x00world"),
        ("document.pdf", "application/pdf", b"not a PDF"),
        ("empty.txt", "text/plain", b""),
    ],
)
def test_library_store_rejects_unsafe_or_mismatched_files(
    tmp_path, filename, mime_type, data
):
    store = LibraryStore(tmp_path / "library")
    with pytest.raises(ValueError):
        store.save_file(filename, mime_type, data)


def test_library_store_detects_missing_or_tampered_content(tmp_path):
    store = LibraryStore(tmp_path / "library")
    metadata = store.save_file("notes.txt", "text/plain", b"original")
    path = store.files_directory / (metadata["id"] + ".bin")
    path.write_bytes(b"tampered")
    with pytest.raises(LibraryStoreError, match="integrity"):
        store.get_file(metadata["id"])
    assert store.delete_file(metadata["id"])
    assert not store.delete_file(metadata["id"])
    with pytest.raises(LibraryFileNotFoundError):
        store.get_file(metadata["id"])


def test_library_http_upload_list_read_download_and_delete(library_api):
    manager, base = library_api
    data = b"Library text document\n"
    status, uploaded = _request(
        base,
        "/v1/library",
        method="POST",
        payload={
            "filename": "guide.txt",
            "mime_type": "text/plain",
            "data_base64": base64.b64encode(data).decode("ascii"),
        },
    )
    assert status == 200
    file_id = uploaded["data"]["id"]
    assert uploaded["data"]["filename"] == "guide.txt"

    status, listing = _request(base, "/v1/library")
    assert status == 200
    assert listing["data"][0]["id"] == file_id

    status, details = _request(base, f"/v1/library/{file_id}")
    assert status == 200
    assert details["data"]["sha256"] == uploaded["data"]["sha256"]

    request = urllib.request.Request(base + f"/v1/library/{file_id}/content")
    with urllib.request.urlopen(request, timeout=5) as response:
        assert response.headers["Content-Type"] == "text/plain"
        assert response.read() == data

    status, deleted = _request(base, f"/v1/library/{file_id}", method="DELETE")
    assert status == 200
    assert deleted["deleted_file"] == file_id
    assert manager.library_store.list_files()["pagination"]["total"] == 0


def test_library_http_listing_supports_pagination_and_validates_bounds(library_api):
    manager, base = library_api
    for name in ("first.txt", "second.txt", "third.txt"):
        manager.library_store.save_file(name, "text/plain", name.encode())

    status, page = _request(base, "/v1/library?limit=2&offset=1")
    assert status == 200
    expected = manager.library_store.list_files(limit=2, offset=1)
    assert page["data"] == expected["data"]
    assert page["pagination"] == {
        "limit": 2, "offset": 1, "total": 3, "has_more": False,
    }

    status, payload = _request(base, "/v1/library?limit=0")
    assert status == 400
    assert payload["error"]["code"] == "invalid_request"

    status, payload = _request(base, "/v1/library?offset=-1")
    assert status == 400
    assert payload["error"]["code"] == "invalid_request"


def test_library_http_rejects_invalid_base64_and_unknown_files(library_api):
    _, base = library_api
    status, payload = _request(
        base,
        "/v1/library",
        method="POST",
        payload={
            "filename": "bad.txt",
            "mime_type": "text/plain",
            "data_base64": "%%%invalid%%%",
        },
    )
    assert status == 400
    assert payload["error"]["code"] == "invalid_request"

    status, payload = _request(base, "/v1/library/" + "a" * 32)
    assert status == 404
    assert payload["error"]["code"] == "not_found"


def test_library_directory_configuration_defaults_outside_checkout(monkeypatch):
    monkeypatch.delenv("VRAMD_LIBRARY_DIRECTORY", raising=False)
    expected = Path.home() / ".local/share/vramd/library"
    assert VRAMdConfig().library_directory == expected
    assert load_config(DEFAULT_CONFIG).library_directory == expected


def test_manager_owns_library_store_lazily(tmp_path):
    from vramd.core.manager import VRAMdManager

    directory = tmp_path / "state" / "library"
    config = VRAMdConfig(
        model_directory=tmp_path / "models",
        registry_file=tmp_path / "state" / "models.json",
        conversation_database_file=tmp_path / "state" / "conversations.sqlite3",
        attachment_directory=tmp_path / "state" / "attachments",
        library_directory=directory,
        log_directory=tmp_path / "logs",
        gpu_enabled=False,
    )
    manager = VRAMdManager(config)
    assert not directory.exists()
    store = manager.library_store
    assert store.directory == directory
    assert store.database_file.is_file()
    assert manager.library_store is store


@pytest.mark.parametrize(
    ("method", "path", "payload", "expected_code"),
    [
        ("GET", "/v1/library", None, "library_listing_failed"),
        ("GET", "/v1/library/file-id", None, "library_read_failed"),
        ("GET", "/v1/library/file-id/content", None, "library_read_failed"),
        (
            "POST",
            "/v1/library",
            {
                "filename": "notes.txt",
                "mime_type": "text/plain",
                "data_base64": base64.b64encode(b"notes").decode("ascii"),
            },
            "library_upload_failed",
        ),
        ("DELETE", "/v1/library/file-id", None, "library_delete_failed"),
    ],
)
def test_library_storage_failures_have_actionable_error_codes(
    library_api, method, path, payload, expected_code
):
    manager, base = library_api

    class BrokenLibrary:
        def __getattr__(self, name):
            def fail(*args, **kwargs):
                raise LibraryStoreError("private storage detail")
            return fail

    manager.library_store = BrokenLibrary()
    status, response = _request(
        base, path, method=method, payload=payload
    )

    assert status == 500
    assert response["error"]["code"] == expected_code
    assert "private storage detail" not in response["error"]["message"]
