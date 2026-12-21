from types import SimpleNamespace

from vramd.api.server import BetterVRAMdAPI
from vramd.inference.base import InferenceResult, InferenceToolCall
from vramd.plugins.model_tool_catalog import (
    ModelToolBinding,
    ModelToolCatalog,
)


class FakeManager:
    def __init__(self):
        self.config = SimpleNamespace(
            api_host="127.0.0.1",
            api_port=0,
            api_authentication=False,
            api_api_key_file=None,
        )
        self.scheduler = SimpleNamespace(history_limit=8)


def test_queued_chat_submission_keeps_catalog_private_and_returns_structured_calls():
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, queue_worker=False)
    definition = {
        "type": "function",
        "function": {
            "name": "tool_opaque123",
            "description": "Lookup: Look up a value.",
            "parameters": {"type": "object", "properties": {}},
        },
    }
    catalog = ModelToolCatalog(
        definitions=(definition,),
        _bindings={
            "tool_opaque123": ModelToolBinding(
                plugin_id="sample.plugin",
                component_id="lookup",
                action_id="read",
            )
        },
    )
    captured = {}
    submitted = SimpleNamespace(request_id=1234)

    def submit_request(**kwargs):
        captured.update(kwargs)
        kwargs["on_submitted"](submitted)
        completed = SimpleNamespace(
            status="completed",
            result=InferenceResult(
                text="",
                finish_reason="tool_calls",
                tool_calls=(
                    InferenceToolCall(
                        id="call-1",
                        name="tool_opaque123",
                        arguments={"key": "value"},
                    ),
                ),
            ),
        )
        api._publish_stream_event(
            submitted.request_id,
            {"type": "completed", "request": completed},
        )
        return submitted

    manager.submit_request = submit_request

    result = api._run_queued_stream(
        model_name="test-model",
        prompt=None,
        messages=[{"role": "user", "content": "Look this up"}],
        options={},
        priority=0,
        on_request_started=lambda _request_id: None,
        conversation_context={
            "conversation_id": "chat-1",
            # This protocol-only fixture intentionally has no persistent-turn
            # selection metadata, so it does not require conversation stores.
        },
        tool_catalog=catalog,
        on_token=lambda _token: None,
        on_event=lambda _channel, _token: None,
        on_progress=lambda _stage, _message: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert captured["tools"] == [definition]
    assert captured["native_model_turn"] is True
    assert "tool_catalog" not in captured
    assert api._queued_tool_catalogs[submitted.request_id] is catalog
    assert api._queued_conversation_contexts[submitted.request_id]["conversation_id"] == "chat-1"
    assert result.tool_calls[0].name == "tool_opaque123"
    assert dict(result.tool_calls[0].arguments) == {"key": "value"}


def test_retry_can_replace_old_tool_definitions_with_fresh_empty_snapshot():
    from vramd.core.manager import VRAMdManager

    old_definition = {
        "type": "function",
        "function": {
            "name": "tool_from_old_install",
            "parameters": {"type": "object"},
        },
    }
    original = SimpleNamespace(
        status=SimpleNamespace(value="completed"),
        model_name="test-model",
        prompt=None,
        messages=(("user", "Retry this"),),
        priority=0,
        max_tokens=64,
        temperature=0.7,
        top_p=0.95,
        stop=None,
        timeout=None,
        thinking=None,
        reasoning_budget_tokens=None,
        force=False,
        native_model_turn=False,
        tools=(old_definition,),
    )
    manager = object.__new__(VRAMdManager)
    manager.scheduler = SimpleNamespace(get_request=lambda _request_id: original)
    manager.submit_request = lambda **kwargs: kwargs

    retried = manager.retry_request(7, tools=[])

    assert retried["tools"] == []
    assert retried["messages"] == [{"role": "user", "content": "Retry this"}]
