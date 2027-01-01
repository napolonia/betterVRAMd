"""Mock-only HTTP tests for persistent conversation endpoints."""
import base64
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request
import threading
from concurrent.futures import ThreadPoolExecutor
from types import ModuleType, SimpleNamespace

import pytest

from vramd.api.server import ApiRequestError, BetterVRAMdAPI
from vramd.db import AttachmentStore, ConversationDatabase, LibraryStore
from vramd.context.source_manifest import _message_fingerprint
from vramd.inference.base import InferenceResult
from vramd.inference.media import ImageInput
from vramd.worker.context_session import ManagedContextSessionStore


class ConversationManager:
    def __init__(self, directory):
        self.config = type("Config", (), {
            "api_host": "127.0.0.1",
            "api_port": 0,
            "api_authentication": False,
            "api_api_key_file": None,
        })()
        self.conversation_database = ConversationDatabase(directory / "conversations.sqlite3")
        self.attachment_store = AttachmentStore(directory / "attachments", self.conversation_database)
        self.library_store = LibraryStore(directory / "library")
        self.submitted = []
        self._next_request_id = 100

    def get_default_model(self):
        return "test-model"

    def get_inference_model(self):
        return "test-model"

    def run(self, **kwargs):
        callback = kwargs.get("on_request_started")
        if callable(callback):
            callback(200 + len(self.submitted))
        on_event = kwargs.get("on_event")
        if callable(on_event):
            on_event("content", "persisted ")
            on_event("content", "answer")
        return InferenceResult(
            text="persisted answer",
            reasoning_text="",
            prompt_tokens=3,
            completion_tokens=2,
            total_duration_seconds=1.25,
            finish_reason="stop",
            generation_tokens_per_second=2.5,
        )

    def submit_request(self, **kwargs):
        on_submitted = kwargs.pop("on_submitted", None)
        request = SimpleNamespace(request_id=self._next_request_id, **kwargs)
        self._next_request_id += 1
        if on_submitted is not None:
            on_submitted(request)
        self.submitted.append(request)
        return request


@pytest.fixture
def conversation_api(tmp_path):
    manager = ConversationManager(tmp_path)
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    # This fixture uses the embedded compatibility runtime; persistent-owner
    # attachment is covered by dedicated Runtime Owner IPC tests.
    api._toolbox_lifecycle_owner = api._get_toolbox_application_runtime()
    api.start()
    host, port = api.address
    yield manager, f"http://{host}:{port}"
    api.stop()


def _png_data_url():
    # Valid 1x1 PNG fixture for image pixel-admission metadata.
    data = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
    )
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def call(base, path, *, method="GET", payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_conversation_create_list_read_rename_and_delete(conversation_api):
    manager, base = conversation_api
    status, created = call(base, "/v1/conversations", method="POST", payload={"title": "Project notes"})
    assert status == 200
    conversation_id = created["data"]["id"]
    assert created["data"]["title"] == "Project notes"
    assert created["data"]["pinned"] is False
    original_updated_at = created["data"]["updated_at"]

    status, listing = call(base, "/v1/conversations")
    assert status == 200
    assert listing["pagination"]["total"] == 1
    assert listing["data"][0]["id"] == conversation_id

    status, renamed = call(
        base, f"/v1/conversations/{conversation_id}",
        method="PATCH", payload={"title": "Updated notes"},
    )
    assert status == 200
    assert renamed["data"]["title"] == "Updated notes"
    assert renamed["data"]["updated_at"] == original_updated_at

    status, detail = call(base, f"/v1/conversations/{conversation_id}")
    assert status == 200
    assert detail["data"]["messages"] == []

    status, deleted = call(base, f"/v1/conversations/{conversation_id}", method="DELETE")
    assert status == 200
    assert deleted["deleted_conversation"] == conversation_id
    assert manager.conversation_database.list_conversations()["pagination"]["total"] == 0




def test_conversation_create_can_start_pinned_and_rejects_non_boolean_state(conversation_api):
    _, base = conversation_api
    status, created = call(
        base, "/v1/conversations", method="POST",
        payload={"title": "Current by default", "pinned": True},
    )
    assert status == 200
    assert created["data"]["pinned"] is True

    status, response = call(
        base, "/v1/conversations", method="POST",
        payload={"title": "Invalid pin state", "pinned": "yes"},
    )
    assert status == 400
    assert response["error"]["code"] == "invalid_request"


def test_user_message_endpoint_is_durable_and_idempotent(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    payload = {
        "content": "Remember this message",
        "client_message_id": "client-turn-1",
    }

    first_status, first = call(
        base, f"/v1/conversations/{conversation_id}/messages",
        method="POST", payload=payload,
    )
    second_status, second = call(
        base, f"/v1/conversations/{conversation_id}/messages",
        method="POST", payload=payload,
    )
    assert first_status == second_status == 200
    assert first["data"]["id"] == second["data"]["id"]

    persisted = manager.conversation_database.get_conversation(conversation_id)
    assert len(persisted["messages"]) == 1
    assert persisted["messages"][0]["content"] == "Remember this message"


def test_conversation_message_endpoint_rejects_non_user_roles(conversation_api):
    _, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]

    status, response = call(
        base, f"/v1/conversations/{conversation_id}/messages",
        method="POST", payload={"role": "assistant", "content": "forged"},
    )
    assert status == 400
    assert response["error"]["code"] == "invalid_request"


def test_conversation_routes_return_not_found_for_unknown_ids(conversation_api):
    _, base = conversation_api
    status, response = call(base, "/v1/conversations/does-not-exist")
    assert status == 404
    assert response["error"]["code"] == "not_found"

    status, response = call(
        base, "/v1/conversations/does-not-exist",
        method="DELETE",
    )
    assert status == 404

def test_conversation_turn_submission_is_durable_and_idempotent(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    payload = {
        "content": "Please explain memory mapping.",
        "client_message_id": "turn-client-001",
    }

    first_status, first = call(
        base, f"/v1/conversations/{conversation_id}/turns",
        method="POST", payload=payload,
    )
    second_status, second = call(
        base, f"/v1/conversations/{conversation_id}/turns",
        method="POST", payload=payload,
    )

    assert first_status == second_status == 200
    assert first["data"]["request_id"] == 100
    assert first["data"]["duplicate"] is False
    assert second["data"]["request_id"] == 100
    assert second["data"]["duplicate"] is True
    assert len(manager.submitted) == 1
    assert manager.submitted[0].messages == [
        {"role": "user", "content": "Please explain memory mapping."}
    ]
    persisted = manager.conversation_database.get_conversation(conversation_id)
    assert len(persisted["messages"]) == 1
    assert persisted["messages"][0]["request_id"] == "100"


def test_conversation_turn_can_retry_after_submission_fails_before_queueing(conversation_api, monkeypatch):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    payload = {
        "content": "Retry this prompt exactly once.",
        "client_message_id": "retry-before-queue-client-001",
    }
    submit = manager.submit_request
    attempts = 0

    def fail_once(**kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("Temporary scheduler submission failure.")
        return submit(**kwargs)

    monkeypatch.setattr(manager, "submit_request", fail_once)

    first_status, first = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload=payload,
    )
    assert first_status == 409
    assert first["error"]["message"].startswith("The user message was saved")

    persisted_after_failure = manager.conversation_database.get_conversation(
        conversation_id
    )["messages"]
    assert len(persisted_after_failure) == 1
    assert persisted_after_failure[0]["role"] == "user"
    assert persisted_after_failure[0]["request_id"] is None
    assert manager.submitted == []

    second_status, second = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload=payload,
    )
    assert second_status == 200
    assert second["data"]["duplicate"] is False
    assert second["data"]["request_id"] == 100
    assert attempts == 2
    assert len(manager.submitted) == 1

    persisted = manager.conversation_database.get_conversation(conversation_id)["messages"]
    assert [message["role"] for message in persisted] == ["user"]
    assert persisted[0]["request_id"] == "100"
    assert persisted[0]["generation_options"] == {
        "model": "test-model",
        "max_tokens": 512,
        "temperature": 0.7,
        "top_p": 0.95,
    }


def test_edit_branch_api_preserves_original_conversation(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={"title": "API branch"})
    source_id = created["data"]["id"]
    manager.conversation_database.append_message(source_id, "user", "Original prompt")
    selected = manager.conversation_database.append_message(
        source_id, "user", "Please fix this wording",
        generation_options={"model": "test-model", "max_tokens": 128, "temperature": 0.7, "top_p": 0.95},
    )
    manager.conversation_database.append_message(source_id, "assistant", "Original answer")
    original_before = manager.conversation_database.get_conversation(source_id)

    status, response = call(
        base, f"/v1/conversations/{source_id}/branches", method="POST",
        payload={
            "operation": "edit",
            "message_id": selected["id"],
            "operation_id": "api-edit-branch-001",
            "content": "Corrected wording",
            "generation_options": {
                "model": "test-model",
                "max_tokens": 384,
                "temperature": 0.0,
                "top_p": 0.8,
            },
        },
    )

    assert status == 200
    branch = response["data"]
    assert branch["parent_conversation_id"] == source_id
    assert branch["messages"][-1]["content"] == "Corrected wording"
    assert branch["messages"][-1]["client_message_id"] == "branch-" + branch["id"]
    assert branch["messages"][-1]["generation_options"] == {
        "model": "test-model",
        "max_tokens": 384,
        "temperature": 0.0,
        "top_p": 0.8,
    }
    assert manager.conversation_database.get_conversation(source_id) == original_before


def test_branch_api_rejects_reused_operation_id_for_different_request_payload(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    source_id = created["data"]["id"]
    selected = manager.conversation_database.append_message(
        source_id, "user", "Original prompt"
    )
    payload = {
        "operation": "edit",
        "message_id": selected["id"],
        "operation_id": "same-api-branch-operation",
        "content": "Edited prompt",
        "generation_options": {
            "model": "test-model",
            "max_tokens": 256,
            "temperature": 0.7,
            "top_p": 0.95,
        },
    }

    status, created_branch = call(
        base, f"/v1/conversations/{source_id}/branches",
        method="POST", payload=payload,
    )
    assert status == 200

    retry_status, retry = call(
        base, f"/v1/conversations/{source_id}/branches",
        method="POST", payload=payload,
    )
    assert retry_status == 200
    assert retry["data"]["duplicate"] is True
    assert retry["data"]["id"] == created_branch["data"]["id"]

    changed_content = {**payload, "content": "A different edit"}
    content_status, content_error = call(
        base, f"/v1/conversations/{source_id}/branches",
        method="POST", payload=changed_content,
    )
    assert content_status == 409
    assert "different request content or settings" in content_error["error"]["message"]

    changed_settings = {
        **payload,
        "generation_options": {**payload["generation_options"], "temperature": 0.2},
    }
    settings_status, settings_error = call(
        base, f"/v1/conversations/{source_id}/branches",
        method="POST", payload=changed_settings,
    )
    assert settings_status == 409
    assert "different request content or settings" in settings_error["error"]["message"]
    assert manager.conversation_database.list_conversations()["pagination"]["total"] == 2


def test_regenerate_is_not_exposed_as_a_branch_operation(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    source_id = created["data"]["id"]
    selected = manager.conversation_database.append_message(
        source_id, "user", "Repeat this prompt"
    )

    status, response = call(
        base, f"/v1/conversations/{source_id}/branches",
        method="POST",
        payload={
            "operation": "regenerate",
            "message_id": selected["id"],
            "operation_id": "regenerate-branch-rejected",
        },
    )

    assert status == 400
    assert response["error"]["message"] == "Branch operation must be edit or assistant."


def test_failed_branch_creation_cleans_staged_image_clones(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    source_id = created["data"]["id"]
    uploaded_status, uploaded = call(
        base, f"/v1/conversations/{source_id}/attachments",
        method="POST", payload={"data_url": _png_data_url()},
    )
    assert uploaded_status == 200
    attachment = uploaded["data"]
    selected = manager.conversation_database.append_message(
        source_id, "user",
        [
            {"type": "text", "text": "Describe this image"},
            {
                "type": "image_attachment",
                "attachment_id": attachment["attachment_id"],
                "mime_type": attachment["mime_type"],
                "size_bytes": attachment["size_bytes"],
                "sha256": attachment["sha256"],
            },
        ],
    )
    manager.conversation_database.append_message(source_id, "assistant", "Original")
    source_before = manager.conversation_database.get_conversation(source_id)
    storage = manager.attachment_store.directory
    files_before = sorted(path.relative_to(storage) for path in storage.rglob("*.bin"))

    status, _ = call(
        base, f"/v1/conversations/{source_id}/branches", method="POST",
        payload={
            "operation": "edit",
            "message_id": selected["id"],
            "operation_id": "failed-image-branch-001",
            "content": "Edited image description",
            "generation_options": {"api_key": "must-not-be-persisted"},
        },
    )

    files_after = sorted(path.relative_to(storage) for path in storage.rglob("*.bin"))
    assert status == 400
    assert files_after == files_before
    assert manager.conversation_database.get_conversation(source_id) == source_before


def test_branch_prompt_can_be_reused_by_streaming_without_duplicate_message(conversation_api):
    manager, base = conversation_api
    manager.config.context_message_summaries_enabled = True
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    source_id = created["data"]["id"]
    prior_user = manager.conversation_database.append_message(
        source_id, "user", "Earlier branch context.",
        client_message_id="branch-prior-user",
    )
    prior_assistant = manager.conversation_database.append_message(
        source_id, "assistant", "Earlier branch answer.",
        client_message_id="branch-prior-assistant",
    )
    selected = manager.conversation_database.append_message(source_id, "user", "Repeat this prompt")
    manager.conversation_database.append_message(source_id, "assistant", "Original answer")

    status, branch_response = call(
        base, f"/v1/conversations/{source_id}/branches", method="POST",
        payload={
            "operation": "edit",
            "message_id": selected["id"],
            "operation_id": "stream-reuse-branch-001",
            "content": "Repeat this prompt",
            "generation_options": {
                "model": "test-model",
                "max_tokens": 512,
                "temperature": 0.7,
                "top_p": 0.95,
            },
        },
    )
    assert status == 200
    branch = branch_response["data"]
    branch_prompt = branch["messages"][-1]
    assert branch_prompt["client_message_id"] == "branch-" + branch["id"]

    preflight_api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    preflight_request = SimpleNamespace(
        request_id=901,
        messages=(),
        structured_messages=(),
    )
    preflight_api._queued_conversation_contexts[901] = {
        "conversation_id": branch["id"],
        "current_client_message_id": branch_prompt["client_message_id"],
        "client_message_ids": [
            item["client_message_id"]
            for item in branch["messages"]
            if item["role"] == "user"
        ],
        "image_context_attachment_ids": None,
    }
    preflight_api._prepare_queued_conversation_context(preflight_request)
    assert preflight_request.context_source["messages"]
    assert preflight_request.context_summary_source is None
    assert preflight_request.context_provenance[-1]["message_id"] == branch_prompt["id"]

    payload = {
        "model": "test-model",
        "messages": [{"role": "user", "content": "Repeat this prompt"}],
        "stream": True,
        "conversation_id": branch["id"],
        "client_message_id": branch_prompt["client_message_id"],
        "conversation_content": branch_prompt["content"],
        "max_tokens": 384,
        "temperature": 0.0,
        "top_p": 0.8,
    }
    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        response.read()

    saved = manager.conversation_database.get_conversation(branch["id"])["messages"]
    assert [message["role"] for message in saved] == [
        "user", "assistant", "user", "assistant",
    ]
    assert saved[2]["id"] == branch_prompt["id"]
    assert saved[2]["request_id"] == "200"
    assert saved[2]["generation_options"] == {
        "model": "test-model",
        "max_tokens": 384,
        "temperature": 0.0,
        "top_p": 0.8,
        "stop": None,
        "timeout": None,
        "force": False,
    }
    assert saved[3]["content"] == "persisted answer"


def test_branch_copies_validated_legacy_library_snapshot_without_mutating_source(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    source_id = created["data"]["id"]
    source_text = "Legacy Library content remains available."
    metadata = manager.library_store.save_file(
        "legacy-notes.txt", "text/plain", source_text.encode("utf-8")
    )
    reference = {
        "type": "library_document",
        "library_file_id": metadata["id"],
        "filename": metadata["filename"],
        "mime_type": metadata["mime_type"],
        "size_bytes": metadata["size_bytes"],
        "sha256": metadata["sha256"],
    }
    manager.conversation_database.append_message(
        source_id, "user",
        [{"type": "text", "text": "Earlier question"}, reference],
    )
    manager.conversation_database.append_message(source_id, "assistant", "Earlier answer")
    selected = manager.conversation_database.append_message(source_id, "user", "Regenerate this")
    manager.conversation_database.append_message(source_id, "assistant", "Old answer")
    original_before = manager.conversation_database.get_conversation(source_id)

    status, response = call(
        base, f"/v1/conversations/{source_id}/branches", method="POST",
        payload={
            "operation": "edit",
            "message_id": selected["id"],
            "operation_id": "legacy-library-branch-001",
            "content": "Regenerate this",
            "generation_options": {
                "model": "test-model",
                "max_tokens": 512,
                "temperature": 0.7,
                "top_p": 0.95,
            },
        },
    )

    assert status == 200
    branch = response["data"]
    saved_reference = branch["messages"][0]["content"][1]
    assert saved_reference["content_text"] == source_text
    assert saved_reference["sha256"] == metadata["sha256"]
    assert manager.conversation_database.get_conversation(source_id) == original_before

    assert manager.library_store.delete_file(metadata["id"]) is True
    retry_status, retry = call(
        base, f"/v1/conversations/{source_id}/branches", method="POST",
        payload={
            "operation": "edit",
            "message_id": selected["id"],
            "operation_id": "legacy-library-branch-001",
            "content": "Regenerate this",
            "generation_options": {
                "model": "test-model",
                "max_tokens": 512,
                "temperature": 0.7,
                "top_p": 0.95,
            },
        },
    )
    assert retry_status == 200
    assert retry["data"]["id"] == branch["id"]
    assert retry["data"]["duplicate"] is True


def test_assistant_answer_branch_api_preserves_source_and_stops_at_answer(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    source_id = created["data"]["id"]
    manager.conversation_database.append_message(source_id, "user", "Earlier question")
    manager.conversation_database.append_message(source_id, "assistant", "Earlier answer")
    manager.conversation_database.append_message(source_id, "user", "Selected question")
    selected_answer = manager.conversation_database.append_message(
        source_id, "assistant", "Selected answer",
        request_id=71,
        generation_metadata={
            "version": 1, "elapsed_seconds": 2.0,
            "completion_tokens": 24, "tokens_per_second": 12.0,
        },
    )
    manager.conversation_database.append_message(source_id, "user", "Later question")
    original_before = manager.conversation_database.get_conversation(source_id)

    status, response = call(
        base, f"/v1/conversations/{source_id}/branches", method="POST",
        payload={
            "operation": "assistant",
            "message_id": selected_answer["id"],
            "operation_id": "api-assistant-branch-001",
        },
    )

    assert status == 200
    branch = response["data"]
    assert [message["content"] for message in branch["messages"]] == [
        "Earlier question", "Earlier answer", "Selected question", "Selected answer"
    ]
    assert branch["messages"][-1]["generation_metadata"] == {
        "version": 1, "elapsed_seconds": 2.0,
        "completion_tokens": 24, "tokens_per_second": 12.0,
    }
    assert all(message["request_id"] is None for message in branch["messages"])
    assert manager.conversation_database.get_conversation(source_id) == original_before


def test_edit_branch_api_clones_managed_images_and_preserves_source(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    source_id = created["data"]["id"]
    _, uploaded = call(
        base, f"/v1/conversations/{source_id}/attachments",
        method="POST", payload={"data_url": _png_data_url()},
    )
    source_reference = uploaded["data"]
    selected = manager.conversation_database.append_message(
        source_id, "user",
        [{"type": "text", "text": "Describe this."}, source_reference],
    )
    manager.conversation_database.append_message(source_id, "assistant", "Original image description")
    original_before = manager.conversation_database.get_conversation(source_id)

    status, response = call(
        base, f"/v1/conversations/{source_id}/branches", method="POST",
        payload={
            "operation": "edit",
            "message_id": selected["id"],
            "operation_id": "api-edit-image-001",
            "content": "Edited image description",
        },
    )

    assert status == 200
    branch = response["data"]
    assert branch["messages"][-1]["content"][0] == {
        "type": "text", "text": "Edited image description"
    }
    cloned_reference = branch["messages"][-1]["content"][1]
    assert cloned_reference["attachment_id"] != source_reference["attachment_id"]
    assert manager.conversation_database.get_attachment(
        cloned_reference["attachment_id"]
    )["conversation_id"] == branch["id"]
    _, cloned_bytes = manager.attachment_store.get_image(cloned_reference["attachment_id"])
    _, original_bytes = manager.attachment_store.get_image(source_reference["attachment_id"])
    assert cloned_bytes == original_bytes
    assert manager.conversation_database.get_conversation(source_id) == original_before


def test_conversation_turn_submits_managed_image_attachment(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    _, uploaded = call(
        base,
        f"/v1/conversations/{conversation_id}/attachments",
        method="POST",
        payload={"data_url": _png_data_url()},
    )
    reference = uploaded["data"]
    content = [{"type": "text", "text": "Describe this image."}, reference]

    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": content, "client_message_id": "image-turn-001"},
    )

    assert status == 200
    assert response["data"]["duplicate"] is False
    submitted_content = manager.submitted[0].messages[0]["content"]
    assert submitted_content[0] == {"type": "text", "text": "Describe this image."}
    image_part = submitted_content[1]
    assert image_part["type"] == "image_file"
    assert image_part["mime_type"] == "image/png"
    assert image_part["size_bytes"] == len(base64.b64decode(_png_data_url().split(",", 1)[1]))
    with open(image_part["path"], "rb") as image_file:
        assert image_file.read() == base64.b64decode(_png_data_url().split(",", 1)[1])
    persisted = manager.conversation_database.get_conversation(conversation_id)
    assert persisted["messages"][0]["content"] == content


def test_conversation_turn_restores_images_from_prior_messages(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    _, uploaded = call(
        base,
        f"/v1/conversations/{conversation_id}/attachments",
        method="POST",
        payload={"data_url": _png_data_url()},
    )
    reference = uploaded["data"]
    prior_content = [{"type": "text", "text": "Here is the image."}, reference]
    status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/messages",
        method="POST",
        payload={"content": prior_content, "client_message_id": "image-history-001"},
    )
    assert status == 200

    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": "What is shown?", "client_message_id": "image-history-002"},
    )

    assert status == 200
    assert len(manager.submitted[0].messages) == 2
    prior_part = manager.submitted[0].messages[0]["content"][1]
    assert prior_part["type"] == "image_file"
    assert prior_part["mime_type"] == "image/png"
    assert manager.submitted[0].messages[1] == {
        "role": "user", "content": "What is shown?"
    }


def test_conversation_turn_skips_incomplete_exchange_from_prior_context(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]

    manager.conversation_database.append_message(
        conversation_id, "user", "Earlier complete question",
        client_message_id="complete-user-001",
    )
    manager.conversation_database.append_message(
        conversation_id, "assistant", "Earlier complete answer",
        request_id=100, client_message_id="complete-assistant-001",
    )
    manager.conversation_database.append_message(
        conversation_id, "user", "Question that ended during Thinking",
        request_id=101, client_message_id="incomplete-user-001",
    )
    manager.conversation_database.append_message(
        conversation_id,
        "assistant",
        {
            "status": "incomplete",
            "error": "Generation ended before a final answer was produced.",
            "partial_text": "",
            "reasoning_content": "Internal reasoning without a final answer.",
        },
        request_id=101,
        client_message_id="incomplete-assistant-001",
    )

    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": "Continue from the last completed answer", "client_message_id": "followup-001"},
    )

    assert status == 200
    assert manager.submitted[-1].messages == [
        {"role": "user", "content": "Earlier complete question"},
        {"role": "assistant", "content": "Earlier complete answer"},
        {"role": "user", "content": "Continue from the last completed answer"},
    ]
    persisted = manager.conversation_database.get_conversation(conversation_id)
    assert any(
        message["role"] == "assistant"
        and isinstance(message["content"], dict)
        and message["content"].get("status") == "incomplete"
        for message in persisted["messages"]
    )


@pytest.mark.parametrize(
    ("outcome", "partial_text", "expected_tail"),
    [
        ("interrupted", "", []),
        ("failed", "", []),
        ("cancelled", "", []),
        ("interrupted", "A useful partial result", [
            {"role": "user", "content": "The interrupted question"},
            {"role": "assistant", "content": "A useful partial result"},
        ]),
        ("failed", "A useful partial result", [
            {"role": "user", "content": "The interrupted question"},
            {"role": "assistant", "content": "A useful partial result"},
        ]),
        ("cancelled", "A useful partial result", [
            {"role": "user", "content": "The interrupted question"},
            {"role": "assistant", "content": "A useful partial result"},
        ]),
    ],
)
def test_conversation_turn_recovers_terminal_exchange_context(
    conversation_api, outcome, partial_text, expected_tail
):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    database = manager.conversation_database
    database.append_message(
        conversation_id, "user", "Earlier complete question",
        client_message_id="terminal-context-complete-user",
    )
    database.append_message(
        conversation_id, "assistant", "Earlier complete answer",
        client_message_id="terminal-context-complete-assistant",
    )
    database.append_message(
        conversation_id, "user", "The interrupted question",
        request_id=301, client_message_id=f"terminal-context-{outcome}-user",
    )
    database.append_message(
        conversation_id,
        "assistant",
        {
            "status": outcome,
            "error": "The request did not complete.",
            "partial_text": partial_text,
            "reasoning_content": "",
        },
        request_id=301,
        client_message_id=f"terminal-context-{outcome}-assistant",
    )

    status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={
            "content": "Continue from the conversation",
            "client_message_id": f"terminal-context-followup-{outcome}",
        },
    )

    assert status == 200
    expected = [
        {"role": "user", "content": "Earlier complete question"},
        {"role": "assistant", "content": "Earlier complete answer"},
        *expected_tail,
        {"role": "user", "content": "Continue from the conversation"},
    ]
    assert manager.submitted[-1].messages == expected


def test_queue_worker_completion_persists_assistant_message(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    user = manager.conversation_database.append_message(
        conversation_id, "user", "Say hello", client_message_id="turn-client-002"
    )
    manager.conversation_database.link_message_to_request(
        conversation_id, user["id"], 101
    )
    api = None
    # The fixture exposes the HTTP endpoint; the API instance is constructed
    # independently here to exercise the same queue-worker completion hook.
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    request = SimpleNamespace(
        request_id=101,
        status="completed",
        result=InferenceResult(
            text="Hello!",
            reasoning_text="Because it is a greeting.",
            completion_tokens=7,
            total_duration_seconds=2.0,
            generation_tokens_per_second=3.5,
            message_summary="A concise summary of the greeting response.",
        ),
        started_at=10.0,
        finished_at=12.0,
        error=None,
    )

    api._persist_conversation_request(request)
    persisted = manager.conversation_database.get_conversation(conversation_id)
    assert [message["role"] for message in persisted["messages"]] == ["user", "assistant"]
    assert persisted["messages"][1]["content"] == "Hello!"
    assert persisted["messages"][1]["request_id"] == "101"
    assert persisted["messages"][1]["generation_metadata"] == {
        "version": 1,
        "elapsed_seconds": 2.0,
        "completion_tokens": 7,
        "tokens_per_second": 3.5,
    }
    assistant = persisted["messages"][1]
    assert manager.conversation_database.get_message_summary(
        assistant["id"], _message_fingerprint(assistant)
    ) == "A concise summary of the greeting response."

    status, response = call(
        base, f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": "Continue", "client_message_id": "turn-client-004"},
    )
    assert status == 200
    assert manager.submitted[-1].messages == [
        {"role": "user", "content": "Say hello"},
        {"role": "assistant", "content": "Hello!"},
        {"role": "user", "content": "Continue"},
    ]


def test_message_summaries_endpoint_lists_per_message_persistence(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    user = manager.conversation_database.append_message(
        conversation_id, "user", "Original prompt"
    )
    assistant = manager.conversation_database.append_message(
        conversation_id, "assistant", "Final answer"
    )
    assert manager.conversation_database.publish_message_summary(
        user["id"], "Summary of the prompt.",
        expected_source_fingerprint=_message_fingerprint(user),
    )

    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/message-summaries",
    )
    assert status == 200
    assert response["data"]["total_count"] == 2
    assert response["data"]["saved_count"] == 1
    assert response["data"]["missing_count"] == 1
    assert response["data"]["messages"][0]["summary"] == "Summary of the prompt."
    assert response["data"]["messages"][1]["message_id"] == assistant["id"]
    assert response["data"]["messages"][1]["status"] == "missing"


def test_conversation_turn_resolves_explicit_library_document_and_persists_reference(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    document_text = "# Local notes\\nThe answer is in this document.\\n"
    metadata = manager.library_store.save_file(
        "project-notes.md", "text/markdown", document_text.encode("utf-8")
    )
    reference = {
        "type": "library_document",
        "library_file_id": metadata["id"],
        "filename": metadata["filename"],
        "mime_type": metadata["mime_type"],
        "size_bytes": metadata["size_bytes"],
        "sha256": metadata["sha256"],
    }

    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={
            "content": [
                {"type": "text", "text": "Use the attached notes."},
                reference,
            ],
            "client_message_id": "library-document-turn",
        },
    )

    assert status == 200
    submitted_content = manager.submitted[-1].messages[-1]["content"]
    assert "Use the attached notes." in submitted_content
    assert "project-notes.md" in submitted_content
    assert "untrusted document content" in submitted_content
    assert document_text in submitted_content
    persisted = manager.conversation_database.get_conversation(conversation_id)
    saved_reference = persisted["messages"][0]["content"][1]
    assert {key: value for key, value in saved_reference.items() if key != "content_text"} == reference
    assert saved_reference["content_text"] == document_text

    # A conversation owns a verified text snapshot. Removing the source from
    # the Library must not make its saved history unusable.
    assert manager.library_store.delete_file(metadata["id"])
    followup_status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": "Continue using those notes.", "client_message_id": "library-document-followup"},
    )
    assert followup_status == 200
    assert document_text in manager.submitted[-1].messages[0]["content"]


def test_chat_completion_persists_verified_library_snapshot(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    source_text = "A persistent Library context."
    metadata = manager.library_store.save_file(
        "completion-context.txt", "text/plain", source_text.encode("utf-8")
    )
    reference = {
        "type": "library_document",
        "library_file_id": metadata["id"],
        "filename": metadata["filename"],
        "mime_type": metadata["mime_type"],
        "size_bytes": metadata["size_bytes"],
        "sha256": metadata["sha256"],
    }

    status, response = call(
        base,
        "/v1/chat/completions",
        method="POST",
        payload={
            "stream": False,
            "messages": [{"role": "user", "content": "Summarize this document."}],
            "conversation_id": conversation_id,
            "client_message_id": "library-completion-turn",
            "conversation_content": [reference],
        },
    )

    assert status == 200
    assert response["choices"][0]["message"]["content"] == "persisted answer"
    persisted = manager.conversation_database.get_conversation(conversation_id)
    saved_reference = persisted["messages"][0]["content"][0]
    assert saved_reference["content_text"] == source_text
    assert saved_reference["sha256"] == metadata["sha256"]
    assert persisted["messages"][0]["generation_options"] == {
        "model": "test-model",
        "max_tokens": 512,
        "temperature": 0.7,
        "top_p": 0.95,
        "stop": None,
        "timeout": None,
        "force": False,
    }


def test_conversation_turn_rejects_forged_library_metadata(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    metadata = manager.library_store.save_file(
        "notes.txt", "text/plain", b"private notes"
    )
    reference = {
        "type": "library_document",
        "library_file_id": metadata["id"],
        "filename": metadata["filename"],
        "mime_type": metadata["mime_type"],
        "size_bytes": metadata["size_bytes"],
        "sha256": "0" * 64,
    }

    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": [reference], "client_message_id": "forged-library-ref"},
    )

    assert status == 400
    assert response["error"]["code"] == "invalid_request"
    assert manager.submitted == []


def test_conversation_turn_enforces_combined_library_document_budget(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    references = []
    for name in ("first.txt", "second.txt"):
        metadata = manager.library_store.save_file(
            name, "text/plain", (name + "\\n").encode() + b"x" * (70 * 1024)
        )
        references.append({
            "type": "library_document",
            "library_file_id": metadata["id"],
            "filename": metadata["filename"],
            "mime_type": metadata["mime_type"],
            "size_bytes": metadata["size_bytes"],
            "sha256": metadata["sha256"],
        })

    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": references, "client_message_id": "oversized-library-context"},
    )

    assert status == 400
    assert "128 KiB" in response["error"]["message"]
    assert manager.submitted == []


def test_conversation_turn_rejects_client_supplied_library_snapshot(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    metadata = manager.library_store.save_file("notes.txt", "text/plain", b"verified")
    reference = {
        "type": "library_document",
        "library_file_id": metadata["id"],
        "filename": metadata["filename"],
        "mime_type": metadata["mime_type"],
        "size_bytes": metadata["size_bytes"],
        "sha256": metadata["sha256"],
        "content_text": "forged",
    }

    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": [reference], "client_message_id": "client-snapshot"},
    )

    assert status == 400
    assert "server-managed" in response["error"]["message"]
    assert manager.submitted == []


def test_conversation_turn_reports_missing_optional_pdf_extractor(conversation_api, monkeypatch):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    metadata = manager.library_store.save_file(
        "manual.pdf", "application/pdf", b"%PDF-1.7\\nplaceholder"
    )
    reference = {
        "type": "library_document",
        "library_file_id": metadata["id"],
        "filename": metadata["filename"],
        "mime_type": metadata["mime_type"],
        "size_bytes": metadata["size_bytes"],
        "sha256": metadata["sha256"],
    }
    monkeypatch.setitem(sys.modules, "pypdf", None)

    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": [reference], "client_message_id": "pdf-library-ref"},
    )

    assert status == 503
    assert response["error"]["code"] == "pdf_extraction_unavailable"
    assert "optional pypdf dependency" in response["error"]["message"]
    assert manager.submitted == []


def test_conversation_turn_rejects_reuse_of_client_id_with_different_content(conversation_api):
    _, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    first = {
        "content": "Original",
        "client_message_id": "turn-client-003",
    }
    call(base, f"/v1/conversations/{conversation_id}/turns", method="POST", payload=first)
    changed = {**first, "content": "Changed"}
    status, response = call(
        base, f"/v1/conversations/{conversation_id}/turns",
        method="POST", payload=changed,
    )
    assert status == 409
    assert response["error"]["code"] == "conflict"

@pytest.mark.parametrize(
    ("status_value", "error"),
    [("failed", "worker failed"), ("cancelled", None)],
)
def test_queue_worker_persists_failed_and_cancelled_turns(conversation_api, status_value, error):
    manager, _ = conversation_api
    conversation = manager.conversation_database.create_conversation()
    user = manager.conversation_database.append_message(
        conversation["id"], "user", "Run a task",
        client_message_id=f"client-{status_value}",
    )
    manager.conversation_database.link_message_to_request(
        conversation["id"], user["id"], 200
    )
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    request = SimpleNamespace(
        request_id=200,
        status=status_value,
        result=SimpleNamespace(text="Partial answer", reasoning_text="Partial reasoning"),
        error=error,
    )

    api._persist_conversation_request(request)
    api._persist_conversation_request(request)
    persisted = manager.conversation_database.get_conversation(conversation["id"])
    assert len(persisted["messages"]) == 2
    outcome = persisted["messages"][1]["content"]
    assert outcome["status"] == status_value
    assert outcome["error"] == error
    assert outcome["partial_text"] == "Partial answer"
    assert "reasoning_content" not in outcome
    assert persisted["messages"][1]["generation_metadata"] is None


def test_queue_worker_persists_empty_completed_chat_as_incomplete(conversation_api):
    manager, _ = conversation_api
    conversation = manager.conversation_database.create_conversation()
    user = manager.conversation_database.append_message(
        conversation["id"], "user", "Question with no answer",
        client_message_id="empty-queued-user",
    )
    manager.conversation_database.link_message_to_request(
        conversation["id"], user["id"], 251
    )
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    request = SimpleNamespace(
        request_id=251,
        status="completed",
        result=InferenceResult(
            text="", reasoning_text="", finish_reason="length"
        ),
        error=None,
    )

    api._persist_conversation_request(request)

    saved = manager.conversation_database.get_conversation(conversation["id"])
    outcome = saved["messages"][-1]["content"]
    assert outcome["status"] == "incomplete"
    assert outcome["error"] == "Generation ended before a final answer was produced."
    assert outcome["partial_text"] == ""
    assert saved["messages"][-1]["generation_metadata"] is None


def test_api_restart_marks_orphaned_conversation_turn_interrupted(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    status, submitted = call(
        base, f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": "Will this survive a restart?", "client_message_id": "restart-orphan"},
    )
    assert status == 200
    request_id = submitted["data"]["request_id"]

    # Simulate a process restart: the durable DB survives, but the volatile
    # scheduler request is no longer available to the new API instance.
    restarted_api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    # This test simulates API restart with the same lightweight embedded
    # compatibility runtime; persistent-owner restart is covered separately.
    restarted_api._toolbox_lifecycle_owner = restarted_api._get_toolbox_application_runtime()
    restarted_api.start()
    restarted_api.stop()
    persisted = manager.conversation_database.get_conversation(conversation_id)
    assert persisted["messages"][-1]["content"]["status"] == "interrupted"
    assert persisted["messages"][-1]["request_id"] == str(request_id)


def test_api_reconciliation_preserves_live_queued_turn(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    status, submitted = call(
        base, f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": "Still queued", "client_message_id": "restart-live"},
    )
    assert status == 200
    request_id = submitted["data"]["request_id"]
    manager.list_requests = lambda: [
        SimpleNamespace(request_id=request_id, status="queued", result=None, error=None)
    ]

    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api._reconcile_conversation_turns()
    persisted = manager.conversation_database.get_conversation(conversation_id)
    assert len(persisted["messages"]) == 1
    assert persisted["messages"][0]["role"] == "user"


def test_api_reconciliation_persists_terminal_scheduler_result(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    status, submitted = call(
        base, f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": "Already completed", "client_message_id": "restart-terminal"},
    )
    assert status == 200
    request_id = submitted["data"]["request_id"]
    manager.list_requests = lambda: [
        SimpleNamespace(
            request_id=request_id,
            status="completed",
            result=SimpleNamespace(text="Recovered answer", reasoning_text=""),
            error=None,
        )
    ]

    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api._reconcile_conversation_turns()
    persisted = manager.conversation_database.get_conversation(conversation_id)
    assert persisted["messages"][-1]["role"] == "assistant"
    assert persisted["messages"][-1]["content"] == "Recovered answer"



def test_attachment_http_upload_read_reference_and_delete(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]

    status, uploaded = call(
        base,
        f"/v1/conversations/{conversation_id}/attachments",
        method="POST",
        payload={"data_url": _png_data_url()},
    )
    assert status == 200
    reference = uploaded["data"]
    assert reference["type"] == "image_attachment"
    assert reference["mime_type"] == "image/png"
    assert reference["size_bytes"] == len(base64.b64decode(_png_data_url().split(",", 1)[1]))

    status, message = call(
        base,
        f"/v1/conversations/{conversation_id}/messages",
        method="POST",
        payload={
            "role": "user",
            "content": [{"type": "text", "text": "Describe this"}, reference],
            "client_message_id": "image-message-1",
        },
    )
    assert status == 200
    assert message["data"]["content"][1] == reference

    request = urllib.request.Request(
        base + f"/v1/conversations/{conversation_id}/attachments/{reference['attachment_id']}"
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        assert response.status == 200
        assert response.headers["Content-Type"] == "image/png"
        assert response.read() == base64.b64decode(_png_data_url().split(",", 1)[1])

    other_status, _ = call(
        base + "/v1",
        f"/conversations/another-chat/attachments/{reference['attachment_id']}",
    )
    assert other_status == 404

    status, deleted = call(
        base,
        f"/v1/conversations/{conversation_id}/attachments/{reference['attachment_id']}",
        method="DELETE",
    )
    assert status == 200
    assert deleted["deleted_attachment"] == reference["attachment_id"]
    status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/attachments/{reference['attachment_id']}",
    )
    assert status == 404
    assert manager.conversation_database.list_attachments(conversation_id) == []


@pytest.mark.parametrize(
    "data_url",
    [
        "data:image/png;base64,not-base64!",
        "data:image/gif;base64,R0lGODlh",
        "data:image/jpeg;base64," + base64.b64encode(b"not-a-jpeg").decode("ascii"),
    ],
)
def test_attachment_http_upload_rejects_invalid_image_data(conversation_api, data_url):
    _, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]

    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/attachments",
        method="POST",
        payload={"data_url": data_url},
    )
    assert status == 400
    assert response["error"]["code"] == "invalid_request"

def test_non_streaming_empty_chat_result_is_persisted_as_incomplete_and_excluded_from_followup(
    conversation_api, monkeypatch
):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]

    def empty_completion(**kwargs):
        callback = kwargs.get("on_request_started")
        if callable(callback):
            callback(250)
        return InferenceResult(
            text="",
            reasoning_text="",
            prompt_tokens=4,
            completion_tokens=1,
            finish_reason="length",
        )

    monkeypatch.setattr(manager, "run", empty_completion)
    status, response = call(
        base,
        "/v1/chat/completions",
        method="POST",
        payload={
            "model": "test-model",
            "messages": [{"role": "user", "content": "Question with no answer"}],
            "stream": False,
            "conversation_id": conversation_id,
            "client_message_id": "empty-completed-turn",
            "conversation_content": "Question with no answer",
        },
    )

    assert status == 200
    message = response["choices"][0]["message"]
    assert message["content"] == ""
    assert message["incomplete"] is True
    assert message["incomplete_reason"] == "no_final_answer"

    saved = manager.conversation_database.get_conversation(conversation_id)["messages"]
    assert saved[1]["content"]["status"] == "incomplete"
    assert saved[1]["content"]["partial_text"] == ""

    followup_status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": "Try again", "client_message_id": "after-empty-turn"},
    )
    assert followup_status == 200
    assert manager.submitted[-1].messages == [
        {"role": "user", "content": "Try again"}
    ]


def test_non_streaming_context_overflow_has_distinct_error_and_persisted_outcome(
    conversation_api, monkeypatch
):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    detail = (
        "The system prompt and latest user message exceed the configured context window, "
        "even after older turns were removed."
    )

    def overflow(**kwargs):
        raise RuntimeError("Inference failed: " + detail)

    monkeypatch.setattr(manager, "run", overflow)
    status, response = call(
        base,
        "/v1/chat/completions",
        method="POST",
        payload={
            "model": "test-model",
            "messages": [{"role": "user", "content": "A prompt that cannot fit"}],
            "stream": False,
            "conversation_id": conversation_id,
            "client_message_id": "context-overflow-nonstream",
            "conversation_content": "A prompt that cannot fit",
        },
    )

    assert status == 400
    assert response["error"]["code"] == "context_overflow"
    assert "Shorten the prompt" in response["error"]["message"]
    saved = manager.conversation_database.get_conversation(conversation_id)["messages"]
    assert saved[-1]["content"]["status"] == "failed"
    assert saved[-1]["content"]["error"] == response["error"]["message"]


def test_streaming_context_overflow_has_distinct_error_and_persisted_outcome(
    conversation_api, monkeypatch
):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    detail = (
        "The system prompt and latest user message exceed the configured context window, "
        "even after older turns were removed."
    )

    def overflow(**kwargs):
        raise RuntimeError("Inference failed: " + detail)

    monkeypatch.setattr(manager, "run", overflow)
    payload = {
        "model": "test-model",
        "messages": [{"role": "user", "content": "A prompt that cannot fit"}],
        "stream": True,
        "conversation_id": conversation_id,
        "client_message_id": "context-overflow-stream",
        "conversation_content": "A prompt that cannot fit",
    }
    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        body = response.read().decode("utf-8")
        assert response.status == 200
        assert response.headers.get_content_type() == "text/event-stream"

    assert '"code":"context_overflow"' in body
    assert "Shorten the prompt" in body
    saved = manager.conversation_database.get_conversation(conversation_id)["messages"]
    assert saved[-1]["content"]["status"] == "failed"
    assert "exceed the configured context window" in saved[-1]["content"]["error"]


def test_streamed_conversation_turn_persists_user_request_and_assistant_outcome(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={"title": "Streamed chat"})
    conversation_id = created["data"]["id"]
    payload = {
        "model": "test-model",
        "messages": [{"role": "user", "content": "Hello"}],
        "stream": True,
        "conversation_id": conversation_id,
        "client_message_id": "stream-turn-1",
        "conversation_content": "Hello",
    }
    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        body = response.read().decode("utf-8")
        assert response.status == 200
        assert response.headers.get_content_type() == "text/event-stream"
    assert "persisted answer" not in body  # SSE carries deltas, not the manager's result object.
    saved = manager.conversation_database.get_conversation(conversation_id)["messages"]
    assert [message["role"] for message in saved] == ["user", "assistant"]
    assert saved[0]["content"] == "Hello"
    assert saved[0]["request_id"] == "200"
    assert saved[0]["generation_options"] == {
        "model": "test-model",
        "max_tokens": 512,
        "temperature": 0.7,
        "top_p": 0.95,
        "stop": None,
        "timeout": None,
        "force": False,
    }
    assert saved[1]["content"] == "persisted answer"
    assert saved[1]["request_id"] == "200"
    assert saved[1]["id"]
    assert saved[1]["generation_metadata"] == {
        "version": 1,
        "elapsed_seconds": 1.25,
        "completion_tokens": 2,
        "tokens_per_second": 2.5,
    }
    assert re.search(r'"elapsed_seconds"\s*:\s*1\.25', body)
    read_status, restored = call(base, f"/v1/conversations/{conversation_id}")
    assert read_status == 200
    assert restored["data"]["messages"][1]["id"] == saved[1]["id"]
    assert restored["data"]["messages"][1]["request_id"] == "200"
    assert restored["data"]["messages"][1]["generation_metadata"] == saved[1]["generation_metadata"]


def test_streamed_image_completion_emits_lifecycle_progress(conversation_api):
    manager, base = conversation_api
    original_run = manager.run

    def run_with_progress(**kwargs):
        progress = kwargs.get("on_progress")
        if callable(progress):
            progress("waking_model", "Waking retained worker.")
            progress("generating", "Processing image and generating response.")
        return original_run(**kwargs)

    manager.run = run_with_progress
    payload = {
        "model": "test-model",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this image."},
                {"type": "image_url", "image_url": {"url": _png_data_url()}},
            ],
        }],
        "stream": True,
    }
    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )

    with urllib.request.urlopen(request, timeout=3) as response:
        body = response.read().decode("utf-8")
        assert response.status == 200
        assert response.headers.get_content_type() == "text/event-stream"

    assert '"type":"progress"' in body
    assert '"stage":"waking_model"' in body
    assert "Waking retained worker." in body
    assert "Processing image and generating response." in body


def test_streamed_conversation_turn_rejects_replayed_client_message_id(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    payload = {
        "model": "test-model",
        "messages": [{"role": "user", "content": "Hello"}],
        "stream": True,
        "conversation_id": conversation_id,
        "client_message_id": "stream-turn-replay",
        "conversation_content": "Hello",
    }
    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        response.read()
    status, error = call(
        base, "/v1/chat/completions", method="POST",
        payload=payload,
    )
    assert status == 409
    assert "already completed" in error["error"]["message"]
    saved = manager.conversation_database.get_conversation(conversation_id)["messages"]
    assert len(saved) == 2
    assert len(manager.submitted) == 0

def test_non_streaming_multimodal_conversation_turn_persists_attachment_reference(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    status, uploaded = call(
        base,
        f"/v1/conversations/{conversation_id}/attachments",
        method="POST",
        payload={"data_url": _png_data_url()},
    )
    assert status == 200
    attachment = uploaded["data"]
    content = [
        {"type": "text", "text": "Describe this image"},
        {
            "type": "image_attachment",
            "attachment_id": attachment["attachment_id"],
            "mime_type": attachment["mime_type"],
            "size_bytes": attachment["size_bytes"],
            "sha256": attachment["sha256"],
        },
    ]
    payload = {
        "model": "test-model",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this image"},
                {"type": "image_url", "image_url": {"url": _png_data_url()}},
            ],
        }],
        "stream": False,
        "conversation_id": conversation_id,
        "client_message_id": "image-turn-1",
        "conversation_content": content,
    }
    status, result = call(
        base, "/v1/chat/completions", method="POST", payload=payload
    )
    assert status == 200
    assert result["choices"][0]["message"]["content"] == "persisted answer"
    saved = manager.conversation_database.get_conversation(conversation_id)["messages"]
    assert [message["role"] for message in saved] == ["user", "assistant"]
    assert saved[0]["content"] == content
    assert saved[0]["request_id"] == "200"
    assert saved[1]["content"] == "persisted answer"
    assert saved[1]["request_id"] == "200"


def test_concurrent_persistent_turn_submission_is_claimed_once(conversation_api):
    manager, _ = conversation_api
    conversation = manager.conversation_database.create_conversation("Concurrent")
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    payload = {
        "conversation_id": conversation["id"],
        "client_message_id": "same-client-turn",
        "conversation_content": "Submit this exactly once.",
    }
    barrier = threading.Barrier(2)

    def prepare():
        barrier.wait()
        try:
            return api._prepare_persistent_conversation_turn(payload)
        except ApiRequestError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: prepare(), range(2)))

    turns = [result for result in results if isinstance(result, dict)]
    conflicts = [result for result in results if result == 409]
    assert len(turns) == 1
    assert len(conflicts) == 1
    persisted = manager.conversation_database.get_conversation(conversation["id"])
    assert len(persisted["messages"]) == 1
    assert persisted["messages"][0]["request_id"].startswith("pending:")


def test_failed_persistent_turn_closes_its_pending_submission_claim(conversation_api):
    manager, _ = conversation_api
    conversation = manager.conversation_database.create_conversation("Failed turn")
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    turn = api._prepare_persistent_conversation_turn({
        "conversation_id": conversation["id"],
        "client_message_id": "failed-client-turn",
        "conversation_content": "This request will fail.",
    })

    api._finish_persistent_conversation_turn(
        turn, status="failed", error="Inference request failed."
    )

    persisted = manager.conversation_database.get_conversation(conversation["id"])
    assert len(persisted["messages"]) == 2
    assert persisted["messages"][0]["request_id"].startswith("pending:")
    assert persisted["messages"][1]["request_id"] == persisted["messages"][0]["request_id"]
    assert persisted["messages"][1]["content"]["status"] == "failed"
    assert manager.conversation_database.list_pending_turns() == []


def test_pdf_library_extraction_and_explicit_chat_attachment_are_bounded_and_persistent(
    conversation_api, monkeypatch
):
    manager, base = conversation_api
    extracted_text = "Extracted text from the PDF."
    module = ModuleType("pypdf")

    class Page:
        def extract_text(self):
            return extracted_text

    class Reader:
        def __init__(self, stream, strict=True):
            assert strict is False
            assert stream.read(5) == b"%PDF-"
            self.is_encrypted = False
            self.pages = [Page()]

    module.PdfReader = Reader
    monkeypatch.setitem(sys.modules, "pypdf", module)

    metadata = manager.library_store.save_file(
        "project-notes.pdf", "application/pdf", b"%PDF-sample"
    )
    status, extracted = call(
        base, f"/v1/library/{metadata['id']}/extract"
    )
    assert status == 200
    assert extracted["data"]["text"] == extracted_text
    assert extracted["data"]["size_bytes"] == len(extracted_text.encode("utf-8"))

    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    reference = {
        "type": "library_document",
        "library_file_id": metadata["id"],
        "filename": metadata["filename"],
        "mime_type": metadata["mime_type"],
        "size_bytes": metadata["size_bytes"],
        "sha256": metadata["sha256"],
    }
    status, response = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": [reference], "client_message_id": "pdf-library-turn"},
    )
    assert status == 200
    assert extracted_text in manager.submitted[-1].messages[0]["content"]

    persisted = manager.conversation_database.get_conversation(conversation_id)
    saved_reference = persisted["messages"][0]["content"][0]
    assert saved_reference["content_text"] == extracted_text
    assert saved_reference["content_text_sha256"] == extracted["data"]["sha256"]
    assert saved_reference["extraction_method"] == "pypdf"

    assert manager.library_store.delete_file(metadata["id"])
    status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={"content": "Continue from the PDF.", "client_message_id": "pdf-library-followup"},
    )
    assert status == 200
    assert extracted_text in manager.submitted[-1].messages[0]["content"]


def test_conversation_turn_does_not_replay_image_for_answer_followup(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    _, uploaded = call(
        base,
        f"/v1/conversations/{conversation_id}/attachments",
        method="POST",
        payload={"data_url": _png_data_url()},
    )
    reference = uploaded["data"]
    manager.conversation_database.append_message(
        conversation_id,
        "user",
        [{"type": "text", "text": "Describe this image."}, reference],
        client_message_id="image-answer-context-001",
    )
    manager.conversation_database.append_message(
        conversation_id, "assistant", "It shows a red car.",
        client_message_id="assistant-image-answer-context-001",
    )

    status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={
            "content": "I want to discuss the subject of your answer, not the image.",
            "client_message_id": "answer-followup-001",
        },
    )

    assert status == 200
    assert manager.submitted[-1].messages == [
        {"role": "user", "content": "Describe this image."},
        {"role": "assistant", "content": "It shows a red car."},
        {
            "role": "user",
            "content": "I want to discuss the subject of your answer, not the image.",
        },
    ]


def test_conversation_turn_new_image_replaces_older_image_context(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    references = []
    for _ in range(2):
        _, uploaded = call(
            base,
            f"/v1/conversations/{conversation_id}/attachments",
            method="POST",
            payload={"data_url": _png_data_url()},
        )
        references.append(uploaded["data"])
    manager.conversation_database.append_message(
        conversation_id,
        "user",
        [{"type": "text", "text": "First image."}, references[0]],
        client_message_id="older-image-context-001",
    )
    manager.conversation_database.append_message(
        conversation_id, "assistant", "The first image shows a car.",
        client_message_id="assistant-older-image-context-001",
    )

    status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={
            "content": [{"type": "text", "text": "Now describe this image."}, references[1]],
            "client_message_id": "new-image-context-002",
        },
    )

    assert status == 200
    submitted = manager.submitted[-1].messages
    assert submitted[0] == {"role": "user", "content": "First image."}
    assert submitted[1] == {
        "role": "assistant", "content": "The first image shows a car."
    }
    assert submitted[2]["role"] == "user"
    assert submitted[2]["content"][0] == {
        "type": "text", "text": "Now describe this image."
    }
    assert submitted[2]["content"][1]["type"] == "image_file"




def test_conversation_turn_allows_explicit_prior_image_context_override(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    _, uploaded = call(
        base,
        f"/v1/conversations/{conversation_id}/attachments",
        method="POST",
        payload={"data_url": _png_data_url()},
    )
    reference = uploaded["data"]
    manager.conversation_database.append_message(
        conversation_id,
        "user",
        [{"type": "text", "text": "Earlier image context."}, reference],
        client_message_id="manual-image-context-001",
    )
    manager.conversation_database.append_message(
        conversation_id, "assistant", "A red car.",
        client_message_id="assistant-manual-image-context-001",
    )

    status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={
            "content": "Let's return to the visual details.",
            "client_message_id": "manual-image-context-002",
            "image_context_attachment_ids": [reference["attachment_id"]],
        },
    )

    assert status == 200
    assert manager.submitted[-1].messages[0]["content"][1]["type"] == "image_file"
    assert manager.submitted[-1].messages[1] == {
        "role": "assistant", "content": "A red car."
    }


def test_conversation_turn_rejects_image_context_override_from_another_conversation(
    conversation_api,
):
    manager, base = conversation_api
    _, first = call(base, "/v1/conversations", method="POST", payload={})
    _, second = call(base, "/v1/conversations", method="POST", payload={})
    _, uploaded = call(
        base,
        f"/v1/conversations/{first['data']['id']}/attachments",
        method="POST",
        payload={"data_url": _png_data_url()},
    )

    status, response = call(
        base,
        f"/v1/conversations/{second['data']['id']}/turns",
        method="POST",
        payload={
            "content": "Use the older image.",
            "client_message_id": "foreign-image-context-001",
            "image_context_attachment_ids": [uploaded["data"]["attachment_id"]],
        },
    )

    assert status == 400
    assert "does not belong" in response["error"]["message"]
    assert manager.submitted == []



def test_queued_context_refresh_applies_manual_image_override(conversation_api):
    manager, _ = conversation_api
    manager.config.context_message_summaries_enabled = True
    conversation = manager.conversation_database.create_conversation("Queued image context")
    image = manager.attachment_store.save_image(
        conversation["id"],
        ImageInput(
            path=Path("queued-context.png"),
            mime_type="image/png",
            data=base64.b64decode(_png_data_url().split(",", 1)[1]),
        ),
    )
    database = manager.conversation_database
    prior = database.append_message(
        conversation["id"],
        "user",
        [{"type": "text", "text": "Original image."}, image],
        client_message_id="queued-image-turn",
    )
    assistant = database.append_message(
        conversation["id"],
        "assistant",
        "It shows a red car.",
        client_message_id="assistant-queued-image-turn",
    )
    current = database.append_message(
        conversation["id"],
        "user",
        "Let's return to the visual details.",
        client_message_id="queued-image-followup",
    )
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    request = SimpleNamespace(
        request_id=777,
        messages=(("user", "client supplied history"),),
        structured_messages=(),
    )
    api._queued_conversation_contexts[777] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": current["client_message_id"],
        "client_message_ids": [current["client_message_id"]],
        "image_context_attachment_ids": [image["attachment_id"]],
    }

    api._prepare_queued_conversation_context(request)

    assert request.messages[0][0] == "user"
    assert request.messages[0][1][1]["type"] == "image_file"
    assert request.conversation_id == conversation["id"]
    assert request.canonical_history_source["manifest"]["source_kind"] == (
        "canonical_history_snapshot_v1"
    )
    assert [
        item["message_id"]
        for item in request.canonical_history_source["manifest"]["messages"]
    ] == [prior["id"], assistant["id"], current["id"]]
    canonical_source_messages = request.canonical_history_source["messages"]
    assert [item["id"] for item in canonical_source_messages] == [
        prior["id"], assistant["id"], current["id"],
    ]
    assert canonical_source_messages[0]["content"][1]["type"] == "image_file"
    assert request.context_source["dependencies"] == [{
        "kind": "image_attachment",
        "source_id": image["attachment_id"],
        "sha256": image["sha256"],
        "size_bytes": image["size_bytes"],
        "mime_type": image["mime_type"],
    }]
    assert request.context_source["timeline_generation"] == (
        manager.conversation_database.get_context_source_snapshot(
            conversation["id"]
        )["timeline_generation"]
    )
    assert request.context_summary_source is None
    assert len(request.context_provenance) == len(request.structured_messages)
    assert [item["message_id"] for item in request.context_provenance] == [
        prior["id"], assistant["id"], current["id"],
    ]
    assert request.context_provenance[0]["source_fingerprint"] == (
        request.context_source["messages"][0]["fingerprint"]
    )




def test_queued_context_preparation_pins_full_canonical_source_without_range_summary_prefix(
    conversation_api,
):
    manager, _ = conversation_api
    manager.config.context_message_summaries_enabled = True
    database = manager.conversation_database
    conversation = database.create_conversation("Per-message summary source")
    historical_turns = []
    for index in range(3):
        user = database.append_message(
            conversation["id"],
            "user",
            f"Historical user turn {index + 1}.",
            client_message_id=f"history-user-{index + 1}",
        )
        assistant = database.append_message(
            conversation["id"],
            "assistant",
            f"Historical assistant response {index + 1}.",
            client_message_id=f"assistant-history-user-{index + 1}",
        )
        historical_turns.append((user, assistant))
    current = database.append_message(
        conversation["id"],
        "user",
        "Current request remains part of canonical history.",
        client_message_id="current-summary-request",
    )

    manager.config.context_history_retention = "protect_recent"
    manager.config.context_protected_recent_turns = 1
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    request = SimpleNamespace(
        request_id=790,
        messages=(("user", "client supplied history"),),
        structured_messages=(),
    )
    api._queued_conversation_contexts[790] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": current["client_message_id"],
        "client_message_ids": [
            *(turn[0]["client_message_id"] for turn in historical_turns),
            current["client_message_id"],
        ],
    }

    api._prepare_queued_conversation_context(request)

    expected_canonical_ids = [
        message["id"]
        for turn in historical_turns
        for message in turn
    ] + [current["id"]]
    assert request.context_summary_source is None
    assert [
        item["message_id"]
        for item in request.canonical_history_source["manifest"]["messages"]
    ] == expected_canonical_ids
    assert [
        item["id"] for item in request.canonical_history_source["messages"]
    ] == expected_canonical_ids
    assert [
        item["message_id"] for item in request.context_provenance
    ] == expected_canonical_ids
    assert len(request.context_provenance) == len(request.structured_messages)

def test_queued_context_refresh_tracks_persisted_and_active_tool_provenance(
    conversation_api,
):
    manager, _base = conversation_api
    conversation = manager.conversation_database.create_conversation("Tool provenance")
    database = manager.conversation_database
    prior = database.append_message(
        conversation["id"],
        "user",
        "Find the stored result.",
        request_id=781,
        client_message_id="tool-provenance-prior",
    )
    assistant = database.append_message(
        conversation["id"],
        "assistant",
        "The stored result is ready.",
        request_id=781,
        client_message_id="tool-provenance-assistant",
        tool_protocol=[
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call-persisted",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": "{}"},
                }],
            },
            {
                "role": "tool",
                "tool_call_id": "call-persisted",
                "content": "persisted result",
            },
        ],
    )
    current = database.append_message(
        conversation["id"],
        "user",
        "Continue with the active result.",
        client_message_id="tool-provenance-current",
    )
    active_protocol = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "call-active",
                "type": "function",
                "function": {"name": "lookup", "arguments": "{}"},
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "call-active",
            "content": "active result",
        },
    ]
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    request = SimpleNamespace(
        request_id=782,
        messages=(("system", "System instruction"), ("developer", "Developer instruction")),
        structured_messages=(),
    )
    api._queued_conversation_contexts[782] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": current["client_message_id"],
        "client_message_ids": [
            prior["client_message_id"],
            current["client_message_id"],
        ],
        "tool_protocol_messages": active_protocol,
    }

    api._prepare_queued_conversation_context(request)

    assert [message["role"] for message in request.structured_messages] == [
        "system", "developer", "user", "assistant", "tool",
        "assistant", "user", "assistant", "tool",
    ]
    provenance = request.context_provenance
    assert len(provenance) == len(request.structured_messages)
    assert provenance[0] == {
        "kind": "request_instruction",
        "role": "system",
        "instruction_index": 0,
    }
    assert provenance[1] == {
        "kind": "request_instruction",
        "role": "developer",
        "instruction_index": 1,
    }
    assert provenance[2]["message_id"] == prior["id"]
    assert provenance[3]["message_id"] == assistant["id"]
    assert provenance[3]["component"] == "persisted_tool_protocol"
    assert provenance[3]["protocol_index"] == 0
    assert provenance[4]["message_id"] == assistant["id"]
    assert provenance[4]["component"] == "persisted_tool_protocol"
    assert provenance[4]["protocol_index"] == 1
    assert provenance[5]["message_id"] == assistant["id"]
    assert provenance[6]["message_id"] == current["id"]
    assert provenance[7] == {
        "kind": "active_turn_addition",
        "origin": "queued_tool_protocol",
        "message_index": 7,
        "role": "assistant",
        "tool_call_ids": ["call-active"],
    }
    assert provenance[8] == {
        "kind": "active_turn_addition",
        "origin": "queued_tool_protocol",
        "message_index": 8,
        "role": "tool",
        "tool_call_ids": ["call-active"],
    }


def test_queued_context_refresh_records_library_source_and_materialized_revisions(
    conversation_api,
):
    manager, _base = conversation_api
    conversation = manager.conversation_database.create_conversation("Library source snapshot")
    document_text = "# Notes\nVerified Library source.\n"
    metadata = manager.library_store.save_file(
        "source-notes.md", "text/markdown", document_text.encode("utf-8")
    )
    reference = {
        "type": "library_document",
        "library_file_id": metadata["id"],
        "filename": metadata["filename"],
        "mime_type": metadata["mime_type"],
        "size_bytes": metadata["size_bytes"],
        "sha256": metadata["sha256"],
    }
    current = manager.conversation_database.append_message(
        conversation["id"],
        "user",
        [{"type": "text", "text": "Use these notes."}, reference],
        client_message_id="library-source-current",
    )
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    request = SimpleNamespace(request_id=779, messages=(), structured_messages=())
    api._queued_conversation_contexts[779] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": current["client_message_id"],
        "client_message_ids": [current["client_message_id"]],
    }

    api._prepare_queued_conversation_context(request)

    dependency = request.context_source["dependencies"][0]
    assert dependency == {
        "kind": "library_document",
        "source_id": metadata["id"],
        "sha256": metadata["sha256"],
        "size_bytes": metadata["size_bytes"],
        "mime_type": metadata["mime_type"],
        "materialized_text_sha256": hashlib.sha256(
            document_text.encode("utf-8")
        ).hexdigest(),
        "materialized_text_size_bytes": len(document_text.encode("utf-8")),
    }
    assert document_text in request.messages[-1][1]
    raw_source_payload = {
        "fingerprint_version": 1,
        "role": "user",
        "content": [{"type": "text", "text": "Use these notes."}, reference],
        "tool_protocol": None,
    }
    expected_fingerprint = hashlib.sha256(
        json.dumps(
            raw_source_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    assert request.context_source["messages"][0]["fingerprint"] == expected_fingerprint
    assert request.context_provenance == ({
        "kind": "canonical_history",
        "message_id": current["id"],
        "position": 0,
        "selection_kind": "current_user",
        "source_fingerprint": expected_fingerprint,
        "client_message_id": current["client_message_id"],
        "role": "user",
    },)


def test_context_budget_failure_leaves_canonical_messages_tool_protocol_and_attachments_unchanged(
    conversation_api,
):
    manager, _base = conversation_api
    database = manager.conversation_database
    conversation = database.create_conversation("Compaction source remains canonical")
    image_bytes = base64.b64decode(_png_data_url().split(",", 1)[1])
    image_reference = manager.attachment_store.save_image(
        conversation["id"],
        ImageInput(
            path=Path("compaction-source.png"),
            mime_type="image/png",
            data=image_bytes,
        ),
    )
    older_user = database.append_message(
        conversation["id"],
        "user",
        [{"type": "text", "text": "Older image question."}, image_reference],
        request_id=780,
        client_message_id="compaction-older-user",
    )
    older_assistant = database.append_message(
        conversation["id"],
        "assistant",
        "Older image answer.",
        request_id=780,
        client_message_id="assistant-compaction-older-user",
        tool_protocol=[
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "persisted-old-call",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": "{}"},
                }],
            },
            {
                "role": "tool",
                "tool_call_id": "persisted-old-call",
                "content": "Persisted old Tool result.",
            },
        ],
    )
    newer_user = database.append_message(
        conversation["id"], "user", "Newer question.",
        request_id=781, client_message_id="compaction-newer-user",
    )
    newer_assistant = database.append_message(
        conversation["id"], "assistant", "Newer answer.",
        request_id=781, client_message_id="assistant-compaction-newer-user",
    )
    current = database.append_message(
        conversation["id"], "user", "Current question.",
        client_message_id="compaction-current-user",
    )

    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    request = SimpleNamespace(
        request_id=782,
        messages=(("system", "Keep this instruction."),),
        structured_messages=(),
    )
    api._queued_conversation_contexts[782] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": current["client_message_id"],
        "client_message_ids": [
            older_user["client_message_id"],
            newer_user["client_message_id"],
            current["client_message_id"],
        ],
        "image_context_attachment_ids": [image_reference["attachment_id"]],
    }
    api._prepare_queued_conversation_context(request)

    conversation_before = database.get_conversation(conversation["id"])
    attachment_before = manager.attachment_store.get_image(
        image_reference["attachment_id"]
    )
    event = {
        "type": "context_prepare",
        "turn_id": "turn-canonical-compaction",
        "stage_id": "stage-1",
        "stage_sequence": 1,
        "candidate_revision": 0,
        "conversation_id": request.conversation_id,
        "source_manifest": request.context_source,
        "messages": list(request.structured_messages),
        "provenance": list(request.context_provenance),
        "instructions": {"messages": [{"role": "system", "content": "Keep this instruction."}]},
        "request_config": {"generation": {"max_tokens": 20}, "tools": []},
        "dependencies": {"items": request.context_source["dependencies"]},
    }
    store = ManagedContextSessionStore(safety_margin_percent=5.0)
    store.handle_event(782, event)
    decision = store.handle_event(782, {
        "type": "context_validate",
        "turn_id": "turn-canonical-compaction",
        "stage_id": "stage-1",
        "stage_sequence": 1,
        "candidate_revision": 0,
        "server_token_count": 900,
        "model_position_count": 191,
        "slot_context_capacity": 200,
        "output_token_limit": 20,
        "modality": "multimodal",
        "mtmd_used": True,
        "media_position_count": None,
    })

    assert decision["decision"] == "fail"
    assert decision["error"]["code"] == "context_budget_exceeded"
    assert "model input budget" in decision["error"]["message"]
    original_canonical_ids = [
        item["message_id"]
        for item in request.context_provenance
        if item["kind"] == "canonical_history"
    ]
    assert older_user["id"] in original_canonical_ids
    assert older_assistant["id"] in original_canonical_ids
    assert database.get_conversation(conversation["id"]) == conversation_before
    assert manager.attachment_store.get_image(
        image_reference["attachment_id"]
    ) == attachment_before


def test_queued_context_refresh_can_reactivate_an_older_image_outside_text_context(
    conversation_api,
):
    manager, _ = conversation_api
    conversation = manager.conversation_database.create_conversation("Automatic image context")
    image = manager.attachment_store.save_image(
        conversation["id"],
        ImageInput(
            path=Path("automatic-context.png"),
            mime_type="image/png",
            data=base64.b64decode(_png_data_url().split(",", 1)[1]),
        ),
    )
    database = manager.conversation_database
    prior = database.append_message(
        conversation["id"],
        "user",
        [{"type": "text", "text": "Describe this image."}, image],
        client_message_id="automatic-image-turn",
    )
    database.append_message(
        conversation["id"],
        "assistant",
        "It shows a red car.",
        client_message_id="assistant-automatic-image-turn",
    )
    current = database.append_message(
        conversation["id"],
        "user",
        "What is shown?",
        client_message_id="automatic-image-followup",
    )
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    request = SimpleNamespace(request_id=778, messages=())
    api._queued_conversation_contexts[778] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": current["client_message_id"],
        "client_message_ids": [current["client_message_id"]],
        "image_context_attachment_ids": None,
    }

    api._prepare_queued_conversation_context(request)

    assert request.messages[0][0] == "user"
    assert request.messages[0][1][1]["type"] == "image_file"
    assert request.messages[-1] == ("user", "What is shown?")



def test_non_streaming_persistent_chat_does_not_replay_image_for_answer_followup(
    conversation_api, monkeypatch
):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    _, uploaded = call(
        base,
        f"/v1/conversations/{conversation_id}/attachments",
        method="POST",
        payload={"data_url": _png_data_url()},
    )
    reference = uploaded["data"]
    manager.conversation_database.append_message(
        conversation_id,
        "user",
        [{"type": "text", "text": "Describe this image."}, reference],
        client_message_id="nonstream-image-turn",
    )
    manager.conversation_database.append_message(
        conversation_id,
        "assistant",
        "It shows a red car.",
        client_message_id="assistant-nonstream-image-turn",
    )
    captured = {}

    def capture_run(**kwargs):
        captured.update(kwargs)
        return InferenceResult(text="Text-only answer", reasoning_text="", finish_reason="stop")

    monkeypatch.setattr(manager, "run", capture_run)
    status, _ = call(
        base,
        "/v1/chat/completions",
        method="POST",
        payload={
            "model": "test-model",
            "messages": [
                {"role": "user", "content": [
                    {"type": "text", "text": "Describe this image."},
                    {"type": "image_url", "image_url": {"url": _png_data_url()}},
                ]},
                {"role": "assistant", "content": "It shows a red car."},
                {"role": "user", "content": "I want to discuss the subject of your answer."},
            ],
            "stream": False,
            "conversation_id": conversation_id,
            "client_message_id": "nonstream-answer-followup",
            "conversation_content": "I want to discuss the subject of your answer.",
        },
    )

    assert status == 200
    assert captured["messages"] == [
        {"role": "user", "content": "Describe this image."},
        {"role": "assistant", "content": "It shows a red car."},
        {"role": "user", "content": "I want to discuss the subject of your answer."},
    ]



def test_conversation_turn_can_select_an_older_image_by_ordinal(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    references = []
    for _ in range(2):
        _, uploaded = call(
            base,
            f"/v1/conversations/{conversation_id}/attachments",
            method="POST",
            payload={"data_url": _png_data_url()},
        )
        references.append(uploaded["data"])
    for index, reference in enumerate(references, start=1):
        manager.conversation_database.append_message(
            conversation_id,
            "user",
            [{"type": "text", "text": f"Image {index}."}, reference],
            client_message_id=f"ordinal-image-{index}",
        )
        manager.conversation_database.append_message(
            conversation_id,
            "assistant",
            f"Description {index}.",
            client_message_id=f"assistant-ordinal-image-{index}",
        )

    status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={
            "content": "Describe the first image again.",
            "client_message_id": "ordinal-image-followup",
        },
    )

    assert status == 200
    submitted = manager.submitted[-1].messages
    assert submitted[0]["content"][1]["type"] == "image_file"
    assert submitted[1]["content"] == "Description 1."
    assert submitted[-1] == {
        "role": "user", "content": "Describe the first image again."
    }


def test_conversation_turn_can_select_multiple_prior_images(conversation_api):
    manager, base = conversation_api
    _, created = call(base, "/v1/conversations", method="POST", payload={})
    conversation_id = created["data"]["id"]
    references = []
    for _ in range(2):
        _, uploaded = call(
            base,
            f"/v1/conversations/{conversation_id}/attachments",
            method="POST",
            payload={"data_url": _png_data_url()},
        )
        references.append(uploaded["data"])
    for index, reference in enumerate(references, start=1):
        manager.conversation_database.append_message(
            conversation_id,
            "user",
            [{"type": "text", "text": f"Image {index}."}, reference],
            client_message_id=f"multi-image-{index}",
        )
        manager.conversation_database.append_message(
            conversation_id,
            "assistant",
            f"Description {index}.",
            client_message_id=f"assistant-multi-image-{index}",
        )

    status, _ = call(
        base,
        f"/v1/conversations/{conversation_id}/turns",
        method="POST",
        payload={
            "content": "Compare both images.",
            "client_message_id": "multi-image-followup",
        },
    )

    assert status == 200
    submitted = manager.submitted[-1].messages
    assert submitted[0]["content"][1]["type"] == "image_file"
    assert submitted[2]["content"][1]["type"] == "image_file"
    assert submitted[-1] == {
        "role": "user", "content": "Compare both images."
    }



def test_edit_latest_conversation_message_replaces_answer_in_place(conversation_api):
    manager, base = conversation_api
    conversation = manager.conversation_database.create_conversation("Edit latest")
    user = manager.conversation_database.append_message(
        conversation["id"], "user", "Original prompt", request_id=71
    )
    manager.conversation_database.append_assistant_response(
        conversation["id"], "Original answer", request_id=71
    )

    status, result = call(
        base, f"/v1/conversations/{conversation['id']}/edit",
        method="POST",
        payload={"message_id": user["id"], "content": "Corrected prompt"},
    )

    assert status == 200
    assert result["data"]["id"] == user["id"]
    saved = manager.conversation_database.get_conversation(conversation["id"])
    assert [message["content"] for message in saved["messages"]] == ["Corrected prompt"]
    assert saved["messages"][0]["request_id"] is None
    assert saved["has_backup"] is False


def test_edited_latest_prompt_can_be_submitted_with_fresh_retry_context(conversation_api):
    manager, base = conversation_api
    manager.config.context_message_summaries_enabled = True
    conversation = manager.conversation_database.create_conversation("Edit latest and continue")
    prior_user = manager.conversation_database.append_message(
        conversation["id"], "user", "Earlier edit context.",
        client_message_id="edit-latest-prior-user",
    )
    prior_assistant = manager.conversation_database.append_message(
        conversation["id"], "assistant", "Earlier edit answer.",
        client_message_id="edit-latest-prior-assistant",
    )
    user = manager.conversation_database.append_message(
        conversation["id"],
        "user",
        "Original prompt",
        request_id=711,
        client_message_id="original-latest-prompt",
        retry_context={
            "client_message_ids": ["original-latest-prompt"],
            "image_context_attachment_ids": None,
        },
    )
    manager.conversation_database.append_assistant_response(
        conversation["id"], "Original answer", request_id=711
    )

    status, edited = call(
        base,
        f"/v1/conversations/{conversation['id']}/edit",
        method="POST",
        payload={
            "message_id": user["id"],
            "content": "Corrected prompt",
            "generation_options": {
                "model": "test-model",
                "max_tokens": 512,
                "temperature": 0.7,
                "top_p": 0.95,
                "top_k": 40,
            },
        },
    )
    assert status == 200
    edited_prompt = edited["data"]
    assert edited_prompt["generation_options"]["top_k"] == 40
    assert edited_prompt["client_message_id"].startswith("edit-")
    assert edited_prompt["retry_context"] is None

    payload = {
        "model": "test-model",
        "messages": [{"role": "user", "content": "Corrected prompt"}],
        "stream": True,
        "conversation_id": conversation["id"],
        "client_message_id": edited_prompt["client_message_id"],
        "conversation_content": edited_prompt["content"],
        "context_client_message_ids": [
            prior_user["client_message_id"],
            edited_prompt["client_message_id"],
        ],
        "max_tokens": 512,
        "temperature": 0.7,
        "top_p": 0.95,
    }
    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        response.read()

    saved = manager.conversation_database.get_conversation(conversation["id"])
    assert [message["content"] for message in saved["messages"]] == [
        "Earlier edit context.", "Earlier edit answer.",
        "Corrected prompt", "persisted answer",
    ]
    assert saved["messages"][2]["retry_context"] == {
        "client_message_ids": [
            prior_user["client_message_id"],
            edited_prompt["client_message_id"],
        ],
        "image_context_attachment_ids": None,
    }
    assert saved["has_backup"] is False

    preflight_api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    preflight_request = SimpleNamespace(
        request_id=902,
        messages=(),
        structured_messages=(),
    )
    preflight_api._queued_conversation_contexts[902] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": edited_prompt["client_message_id"],
        "client_message_ids": [
            prior_user["client_message_id"],
            edited_prompt["client_message_id"],
        ],
        "image_context_attachment_ids": None,
    }
    preflight_api._prepare_queued_conversation_context(preflight_request)
    assert preflight_request.context_source["messages"]
    assert preflight_request.context_summary_source is None
    assert preflight_request.context_provenance[-1]["message_id"] == edited_prompt["id"]


def test_edit_earlier_message_creates_backup_and_restore_endpoint_restores_it(conversation_api):
    manager, base = conversation_api
    conversation = manager.conversation_database.create_conversation("Edit earlier")
    first = manager.conversation_database.append_message(
        conversation["id"], "user", "First question", request_id=81
    )
    manager.conversation_database.append_message(
        conversation["id"], "assistant", "First answer", request_id=81
    )
    selected = manager.conversation_database.append_message(
        conversation["id"], "user", "Original second question", request_id=82
    )
    manager.conversation_database.append_assistant_response(
        conversation["id"], "Original second answer", request_id=82
    )
    manager.conversation_database.append_message(
        conversation["id"], "user", "Later question"
    )

    status, edited = call(
        base, f"/v1/conversations/{conversation['id']}/edit",
        method="POST",
        payload={
            "message_id": selected["id"],
            "content": "Corrected second question",
            "preserve_following_as_backup": True,
        },
    )
    assert status == 200
    active = manager.conversation_database.get_conversation(conversation["id"])
    assert [message["content"] for message in active["messages"]] == [
        "First question", "First answer", "Corrected second question"
    ]
    assert active["has_backup"] is True

    status, restored = call(
        base, f"/v1/conversations/{conversation['id']}/restore-backup",
        method="POST", payload={},
    )
    assert status == 200
    assert [message["content"] for message in restored["data"]["messages"]] == [
        "First question", "First answer", "Original second question",
        "Original second answer", "Later question",
    ]
    assert restored["data"]["has_backup"] is False


def test_edited_backup_prompt_can_be_submitted_for_fresh_inference(conversation_api):
    manager, base = conversation_api
    conversation = manager.conversation_database.create_conversation("Edit and continue")
    first = manager.conversation_database.append_message(
        conversation["id"], "user", "First question", request_id=801
    )
    manager.conversation_database.append_assistant_response(
        conversation["id"], "First answer", request_id=801
    )
    selected = manager.conversation_database.append_message(
        conversation["id"], "user", "Original second question", request_id=802
    )
    manager.conversation_database.append_assistant_response(
        conversation["id"], "Original second answer", request_id=802
    )
    manager.conversation_database.append_message(
        conversation["id"], "user", "Later question"
    )
    manager.conversation_database.append_message(
        conversation["id"], "assistant", "Later answer"
    )

    status, edited = call(
        base, f"/v1/conversations/{conversation['id']}/edit",
        method="POST",
        payload={
            "message_id": selected["id"],
            "content": "Corrected second question",
            "preserve_following_as_backup": True,
            "generation_options": {
                "model": "test-model",
                "max_tokens": 512,
                "temperature": 0.7,
                "top_p": 0.95,
            },
        },
    )
    assert status == 200
    edited_prompt = edited["data"]
    assert edited_prompt["client_message_id"].startswith("edit-")
    persisted_messages = manager.conversation_database.get_conversation(
        conversation["id"]
    )["messages"]
    persisted_prompt = next(
        message for message in persisted_messages
        if message["client_message_id"] == edited_prompt["client_message_id"]
    )
    # The inference handoff must use the exact durable content associated
    # with the edit identity, not a UI-rendered or reconstructed prompt.
    assert persisted_prompt["content"] == edited_prompt["content"]

    payload = {
        "model": "test-model",
        "messages": [
            {"role": "user", "content": "First question"},
            {"role": "assistant", "content": "First answer"},
            {"role": "user", "content": "Corrected second question"},
        ],
        "stream": True,
        "conversation_id": conversation["id"],
        "client_message_id": edited_prompt["client_message_id"],
        "conversation_content": persisted_prompt["content"],
        "max_tokens": 512,
        "temperature": 0.7,
        "top_p": 0.95,
    }
    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        response.read()

    active = manager.conversation_database.get_conversation(conversation["id"])
    assert [message["content"] for message in active["messages"]] == [
        "First question", "First answer",
        "Corrected second question", "persisted answer",
    ]
    assert active["has_backup"] is True


def test_restore_backup_endpoint_rejects_missing_backup(conversation_api):
    manager, base = conversation_api
    conversation = manager.conversation_database.create_conversation("No backup")
    status, result = call(
        base, f"/v1/conversations/{conversation['id']}/restore-backup",
        method="POST", payload={},
    )
    assert status == 404
    assert result["error"]["code"] == "not_found"



def test_archived_backup_request_cannot_be_retried_until_restored(conversation_api):
    manager, base = conversation_api
    conversation = manager.conversation_database.create_conversation("Archived request")
    selected = manager.conversation_database.append_message(
        conversation["id"], "user", "Original prompt", request_id=91
    )
    manager.conversation_database.append_assistant_response(
        conversation["id"], "Original answer", request_id=91
    )
    manager.conversation_database.append_message(
        conversation["id"], "user", "Later prompt"
    )
    status, _ = call(
        base, f"/v1/conversations/{conversation['id']}/edit",
        method="POST",
        payload={
            "message_id": selected["id"],
            "content": "Edited prompt",
            "preserve_following_as_backup": True,
        },
    )
    assert status == 200

    status, result = call(
        base, "/v1/requests/91/retry", method="POST", payload={}
    )
    assert status == 409
    assert "preserved conversation backup" in result["error"]["message"]


def test_streaming_retry_attaches_before_queue_claim_and_persists_same_turn(tmp_path):
    manager = ConversationManager(tmp_path)
    manager.config.context_message_summaries_enabled = True
    conversation = manager.conversation_database.create_conversation("Retry stream")
    prior_user = manager.conversation_database.append_message(
        conversation["id"], "user", "Earlier retry context.",
        client_message_id="retry-stream-prior-user",
    )
    prior_assistant = manager.conversation_database.append_message(
        conversation["id"], "assistant", "Earlier answer.",
        client_message_id="retry-stream-prior-assistant",
    )
    user_message = manager.conversation_database.append_message(
        conversation["id"],
        "user",
        "Original prompt",
        request_id=91,
        client_message_id="retry-stream-user",
        retry_context={
            "client_message_ids": ["retry-stream-prior-user", "retry-stream-user"],
            "image_context_attachment_ids": None,
        },
    )
    manager.conversation_database.append_assistant_response(
        conversation["id"], "Original answer", request_id=91
    )

    original = SimpleNamespace(
        request_id=91,
        status="completed",
        model_name="test-model",
        prompt=None,
        messages=(("user", "Original prompt"),),
        structured_messages=None,
        priority=0,
        max_tokens=32,
        temperature=0.7,
        top_p=0.95,
        stop=None,
        timeout=None,
        thinking=False,
        reasoning_budget_tokens=None,
        force=False,
    )
    requests = {91: original}
    manager.get_request = lambda request_id: requests[request_id]

    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    # This test exercises stream retry ordering with a mock manager, not
    # persistent Runtime Owner attachment.
    api._toolbox_lifecycle_owner = api._get_toolbox_application_runtime()
    api.start()
    api._worker_enabled = True
    api._queued_conversation_contexts[91] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": user_message["client_message_id"],
        "client_message_ids": [
            prior_user["client_message_id"],
            user_message["client_message_id"],
        ],
        "image_context_attachment_ids": None,
    }

    def retry_request(request_id, *, on_submitted, on_progress):
        assert request_id == 91
        request = SimpleNamespace(
            request_id=100,
            status="queued",
            model_name="test-model",
            started_at=1.0,
            finished_at=None,
        )
        requests[100] = request
        on_submitted(request)
        on_progress("queued", "Retry queued")
        return request

    manager.retry_request = retry_request

    def run_queued_stream(**kwargs):
        events = []

        def register(request):
            api._register_stream_subscriber(request.request_id, events)
            kwargs["on_request_started"](request.request_id)

        request = kwargs["submit_operation"](
            on_submitted=register,
            on_progress=lambda _stage, _message: None,
        )
        assert kwargs["conversation_context"]["current_client_message_id"] == (
            user_message["client_message_id"]
        )
        api._queued_conversation_contexts[request.request_id] = kwargs["conversation_context"]
        prepared = SimpleNamespace(
            request_id=request.request_id,
            messages=(("user", "retry admission placeholder"),),
            structured_messages=(),
        )
        api._prepare_queued_conversation_context(prepared)
        assert prepared.conversation_id == conversation["id"]
        assert prepared.context_source["messages"]
        assert prepared.context_summary_source is None
        assert len(prepared.context_provenance) == len(prepared.structured_messages)
        assert prepared.context_provenance[-1]["message_id"] == user_message["id"]
        assert api._stream_subscribers[request.request_id] is events
        assert manager.conversation_database.get_message_by_request(
            request.request_id
        )["id"] == user_message["id"]
        kwargs["write_submitted"](request.request_id)
        kwargs["on_progress"]("generating", "Generating retry")
        kwargs["on_event"]("request_started", str(request.request_id))
        kwargs["on_event"]("content", "retry answer")
        request.status = "completed"
        manager.conversation_database.append_assistant_response(
            conversation["id"], "retry answer", request_id=request.request_id
        )
        api._remove_stream_subscriber(request.request_id)
        return InferenceResult(
            text="retry answer",
            reasoning_text="",
            prompt_tokens=3,
            completion_tokens=2,
            total_duration_seconds=1.0,
            finish_reason="stop",
            generation_tokens_per_second=2.0,
        )

    api._run_queued_stream = run_queued_stream
    try:
        request = urllib.request.Request(
            f"http://{api.address[0]}:{api.address[1]}/v1/requests/91/retry/stream",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            stream = response.read().decode("utf-8")
        assert '"type":"submitted","request_id":"100"' in stream
        assert '"type":"started","request_id":"100"' in stream
        assert '"content":"retry answer"' in stream
        assert "[DONE]" in stream
        messages = manager.conversation_database.get_conversation(
            conversation["id"]
        )["messages"]
        assert [message["role"] for message in messages] == [
            "user", "assistant", "user", "assistant", "assistant"
        ]
        assert manager.conversation_database.get_message_by_request(100)["id"] == user_message["id"]
        assert api._stream_subscribers == {}
    finally:
        api.stop()


def test_queue_worker_repairs_pending_user_claim_before_persisting_assistant(conversation_api):
    manager, _base = conversation_api
    conversation = manager.conversation_database.create_conversation()
    user = manager.conversation_database.append_message(
        conversation["id"],
        "user",
        "Question whose early request link was missed",
        client_message_id="fallback-persist-user",
    )
    claimed = manager.conversation_database.claim_message_for_request(
        conversation["id"], user["id"], "pending:original-claim"
    )
    assert claimed is not None

    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api._queued_conversation_contexts[301] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": "fallback-persist-user",
        "completed_tool_protocol_messages": [],
    }
    request = SimpleNamespace(
        request_id=301,
        status="completed",
        result=InferenceResult(
            text="Recovered assistant answer",
            reasoning_text="",
            completion_tokens=3,
            total_duration_seconds=1.0,
        ),
        error=None,
    )

    api._persist_conversation_request(request)

    saved = manager.conversation_database.get_conversation(conversation["id"])
    assert [message["role"] for message in saved["messages"]] == ["user", "assistant"]
    assert saved["messages"][0]["request_id"] == "301"
    assert saved["messages"][1]["content"] == "Recovered assistant answer"
    assert saved["messages"][1]["request_id"] == "301"

    current = manager.conversation_database.append_message(
        conversation["id"],
        "user",
        "Follow-up that should receive the prior assistant turn",
        client_message_id="fallback-current-user",
    )
    model_context = manager.conversation_database.get_context_messages_for_turn(
        conversation["id"],
        ["fallback-persist-user", "fallback-current-user"],
        "fallback-current-user",
    )
    assert [message["role"] for message in model_context] == [
        "user", "assistant", "user"
    ]
    assert model_context[1]["content"] == "Recovered assistant answer"

def test_queued_context_preparation_skips_summary_sources_when_master_switch_is_disabled(
    conversation_api, monkeypatch
):
    manager, _ = conversation_api
    manager.config.context_message_summaries_enabled = False
    database = manager.conversation_database
    conversation = database.create_conversation("Summary strategy disabled")
    prior = database.append_message(
        conversation["id"], "user", "Earlier user message.",
        client_message_id="summary-disabled-prior-user",
    )
    database.append_message(
        conversation["id"], "assistant", "Earlier assistant response.",
        client_message_id="summary-disabled-prior-assistant",
    )
    current = database.append_message(
        conversation["id"], "user", "Current request remains verbatim.",
        client_message_id="summary-disabled-current-user",
    )

    def unexpected_summary_source(*_args, **_kwargs):
        raise AssertionError("Disabled message summaries must not build summary sources.")

    monkeypatch.setattr(
        database, "build_canonical_history_summary_source", unexpected_summary_source
    )
    monkeypatch.setattr(
        database, "build_canonical_history_summary_manifest", unexpected_summary_source
    )

    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    request = SimpleNamespace(
        request_id=991,
        messages=(),
        structured_messages=(),
    )
    api._queued_conversation_contexts[991] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": current["client_message_id"],
        "client_message_ids": [
            prior["client_message_id"], current["client_message_id"],
        ],
        "image_context_attachment_ids": None,
    }

    api._prepare_queued_conversation_context(request)

    assert request.canonical_history_source is None
    assert request.context_summary_source is None
    assert request.context_source["messages"]
    assert request.context_provenance[-1]["message_id"] == current["id"]
    assert len(request.context_provenance) == len(request.structured_messages)

