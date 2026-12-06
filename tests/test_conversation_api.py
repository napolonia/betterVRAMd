"""Mock-only HTTP tests for persistent conversation endpoints."""
import json
import urllib.error
import urllib.request

import pytest

from vramd.api.server import BetterVRAMdAPI
from vramd.db import AttachmentStore, ConversationDatabase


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


@pytest.fixture
def conversation_api(tmp_path):
    manager = ConversationManager(tmp_path)
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api.start()
    host, port = api.address
    yield manager, f"http://{host}:{port}"
    api.stop()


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

    status, detail = call(base, f"/v1/conversations/{conversation_id}")
    assert status == 200
    assert detail["data"]["messages"] == []

    status, deleted = call(base, f"/v1/conversations/{conversation_id}", method="DELETE")
    assert status == 200
    assert deleted["deleted_conversation"] == conversation_id
    assert manager.conversation_database.list_conversations()["pagination"]["total"] == 0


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
