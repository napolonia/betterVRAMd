"""Mock-only tests for the manager-backed HTTP API.

The tests bind only to an ephemeral loopback port and never load a model.
"""
import base64
from dataclasses import replace
from contextlib import contextmanager, nullcontext
import json
import zipfile
import io
import logging
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from vramd.api.server import (
    BetterVRAMdAPI,
    _continuation_generation_options,
    _fresh_retry_conversation_context,
    _conversation_context_client_message_ids,
)
from vramd.api import server as api_server_module
from vramd.plugins import integration_process_runtime as integration_process_runtime_module
from vramd.core.config import load_config
from vramd.inference.base import (
    InferenceCancelledError,
    InferenceRequestError,
    InferenceResult,
    InferenceToolCall,
)
from vramd.core.scheduler import InferenceRequest, RequestStatus
from vramd.db import ConversationDatabase
from vramd.context.source_manifest import _message_fingerprint
from vramd.plugins import PluginConfigStore, PluginRegistry
from vramd.plugins.components import ComponentRef, resolve_components
from vramd.plugins.action_authorization import ActionAuthorizationError
from vramd.plugins.integration_config import IntegrationConfigStore, ResolvedIntegrationCredentials
from vramd.plugins.integrations import IntegrationInstanceRef
from vramd.plugins.tool_availability import ToolAvailabilityStore
from vramd.plugins.tool_summary_preferences import ToolSummaryPreferenceStore
from vramd.plugins.runtime_service import PluginRuntimeServiceError
from vramd.plugins.installation_manager_state import (
    InstallationManagerStateStore,
    manager_graph_snapshot_digest,
)
from vramd.plugins.installation_manager_plans import build_uninstall_preview_plan
from vramd.plugins.package_management import PackageManagementService


class FakeManager:
    def __init__(self):
        self.config = SimpleNamespace(
            api_host="127.0.0.1",
            api_port=0,
            api_authentication=False,
            api_api_key_file=None,
        )
        self.run_calls = []
        self.executed = threading.Event()
        self.default_model = "demo"
        self.startup_initialization_updates = []
        self.startup_initialization_options_updates = []
        self.status = {
            "state": "running",
            "active_model": None,
            "retained_models": 2,
            "workers": {
                "demo": {"state": "sleeping", "running": True, "sleeping": True},
                "other": {"state": "awake", "running": True, "sleeping": False},
            },
        }

    def get_status(self):
        return self.status

    def set_model_startup_initialization(self, name, enabled, options=None):
        self.startup_initialization_updates.append((name, enabled))
        self.startup_initialization_options_updates.append(options)
        return {
            "name": name,
            "startup_initialize": enabled,
            "startup_initialization_options": dict(options or {}),
            "startup_initialization_status": {
                "status": "scheduled" if enabled else "disabled"
            },
        }

    def get_resource_status(self):
        return {"system": {"available_ram_mb": 2048}, "gpu": None}

    def get_resource_budget(self):
        return {"max_ram_mb": 4096, "max_vram_mb": 1800}

    def discover_models(self, directory=None):
        self.discovered_directory = directory
        self.registered_models = []
        return [{"name": "demo", "filename": "demo.gguf", "path": "/models/demo.gguf", "size_bytes": 1234, "mmproj_path": None, "registered": False}]

    def browse_projector_files(self, name, directory=None):
        self.projector_browser_model = name
        self.projector_browser_directory = directory
        return {
            "current": directory or "/models",
            "parent": directory or "/models",
            "directories": [{"name": "nested", "path": "/models/nested"}],
            "files": [{"name": "mmproj-demo.gguf", "path": "/models/mmproj-demo.gguf"}],
        }

    def list_models(self):
        return [{
            "name": "demo",
            "is_default": True,
            "chat_capabilities": {
                "supports_reasoning_channel": True,
                "supports_thinking_toggle": True,
            },
        }]

    def get_queue_status(self):
        return {"queued": 0, "running": 0}

    def get_request(self, request_id):
        requests = getattr(self, "requests", [])
        for request in requests:
            if getattr(request, "request_id", None) == request_id:
                return request
        raise KeyError(f"Unknown request: {request_id}")

    def list_requests(self):
        return getattr(self, "requests", [])

    def get_config(self):
        return {"api_api_key_file": "/private/key", "server_api_key_file": "/private/server"}

    def update_config(self, updates):
        allowed = {
            "gpu_offload", "context_size", "threads", "max_vram_mb",
            "reasoning_budget_tokens", "reasoning_answer_reserve_tokens",
            "reasoning_transition_reserve_tokens", "minimum_free_vram_mb", "max_ram_mb", "memory_reserve_mb",
            "runtime_overhead_reserve_mb", "estimate_safety_multiplier", "max_retained_sleeping_workers",
            "worker_startup_timeout_seconds",
            "worker_request_timeout_seconds",
        }
        unknown = set(updates) - allowed
        if unknown:
            raise ValueError("Configuration settings are not editable: " + ", ".join(sorted(unknown)))
        self.updated_config = dict(updates)
        return {
            "context_size": updates.get("context_size", 2048),
            "api_api_key_file": "/private/key",
            "server_api_key_file": "/private/server",
        }

    def get_model_info(self, name):
        if name != "demo":
            raise KeyError(name)
        return {"name": name, "path": "/models/demo.gguf"}

    def estimate_model_memory(self, name, gpu=None, *, context_size=2048, parallel_requests=1, kv_cache_placement=None):
        return {
            "mode": "hybrid",
            "gpu_layers": 8,
            "total_layers": 32,
            "estimated_ram_mb": 2048,
            "estimated_vram_mb": 1500,
            "feasible": True,
            "warnings": [],
        }

    def inspect_model(self, name):
        return {"name": name, "architecture": "mock"}

    def get_default_model(self):
        return self.default_model

    def get_inference_model(self):
        return self.status.get("active_model") or self.get_default_model()

    def submit_request(self, **kwargs):
        return {"request_id": 7, **kwargs}

    def set_model_projector(self, name, path):
        self.projector_update = (name, path)
        return SimpleNamespace(name=name, mmproj_path=Path(path) if path else None)

    def sleep_model(self, name):
        self.slept = name
        return True

    def unload_model(self, name=None):
        self.unloaded = name
        return name

    def unload_all_models(self):
        self.unloaded_all = True

    def unregister_model(self, name):
        self.unregistered = name

    def cancel_request(self, request_id):
        self.cancelled = request_id
        return getattr(self, "cancel_outcome", None)

    def retry_request(self, request_id, on_submitted=None, tools=None):
        self.retried = request_id
        self.retried_tools = tools
        request = SimpleNamespace(
            request_id=88,
            model_name="demo",
            status="queued",
        )
        if callable(on_submitted):
            on_submitted(request)
        return {"request_id": 88, "model_name": "demo", "status": "queued"}

    def execute_next(self, *, on_token=None, on_event=None, on_request_started=None, prepare_request=None):
        self.executed.set()
        return None

    def run(self, **kwargs):
        self.run_calls.append(kwargs)
        on_request_started = kwargs.get("on_request_started")
        if callable(on_request_started):
            on_request_started(7)
        on_event = kwargs.get("on_event")
        on_token = kwargs.get("on_token")
        if callable(on_event):
            on_event("content", "mock ")
            on_event("content", "answer")
        elif callable(on_token):
            on_token("mock ")
            on_token("answer")
        return InferenceResult(
            text="mock answer",
            prompt_tokens=4,
            completion_tokens=2,
            reasoning_tokens=1,
            finish_reason="stop",
            generation_tokens_per_second=27.5,
        )


@pytest.fixture(autouse=True)
def isolate_runtime_owner_attachment(monkeypatch):
    """Keep API adapter tests in-process unless a test explicitly injects an owner.

    Persistent-owner process startup and authenticated IPC are covered by the
    dedicated Runtime Owner tests. Most API tests exercise HTTP/runtime adapter
    behavior and must not spawn or attach to the developer's persistent owner.
    """
    original = BetterVRAMdAPI._get_toolbox_lifecycle_owner

    def in_process_unless_explicit(api):
        local_owner = getattr(api, "_toolbox_lifecycle_owner", None)
        if local_owner is not None:
            return local_owner
        if getattr(api, "_toolbox_runtime_owner", None) is not None:
            return original(api)
        return api._get_toolbox_application_runtime()

    monkeypatch.setattr(
        BetterVRAMdAPI,
        "_get_toolbox_lifecycle_owner",
        in_process_unless_explicit,
    )


@pytest.fixture
def api_server(tmp_path):
    manager = FakeManager()
    manager.conversation_database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    # This fixture exercises API adapters against the in-process application
    # runtime. Persistent-owner attachment is covered by dedicated IPC tests.
    api._toolbox_lifecycle_owner = api._get_toolbox_application_runtime()
    # Keep API tests isolated from the developer's real Toolbox preferences.
    api.plugin_tool_availability_store = ToolAvailabilityStore(tmp_path / "tool-availability.sqlite3")
    api.plugin_tool_summary_preferences = ToolSummaryPreferenceStore(
        tmp_path / "tool-summary-preferences.sqlite3"
    )
    api.start()
    host, port = api.address
    yield manager, api, f"http://{host}:{port}"
    api.stop()


def test_api_startup_uses_shared_package_recovery_before_tool_auto_start(monkeypatch):
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api._toolbox_lifecycle_owner = api._get_toolbox_application_runtime()
    events = []

    def recover(service):
        events.append((
            "recover",
            service.state_store,
            service.registry,
            service.plugin_root,
            service.config_store,
        ))
        return []

    monkeypatch.setattr(PackageManagementService, "recover", recover)
    monkeypatch.setattr(
        api,
        "start_auto_start_tools",
        lambda: events.append(("tool_auto_start",)),
    )

    class StopBeforeServerBind(Exception):
        pass

    def stop_after_startup_recovery():
        events.append(("conversation_reconciliation",))
        raise StopBeforeServerBind

    monkeypatch.setattr(api, "_reconcile_conversation_turns", stop_after_startup_recovery)

    with pytest.raises(StopBeforeServerBind):
        api._start_locked()

    assert [event[0] for event in events] == [
        "recover",
        "conversation_reconciliation",
    ]
    _, state_store, registry, plugin_root, config_store = events[0]
    assert state_store is api.installation_manager_state_store
    assert registry is api.plugin_registry
    assert plugin_root == api.plugin_root
    assert config_store is api.plugin_config_store



def test_api_runs_tool_auto_start_only_after_listener_and_workers_are_live(monkeypatch):
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    observed = []

    def auto_start():
        assert api._server is not None
        assert api._thread is not None and api._thread.is_alive()
        observed.append(api.address)

    monkeypatch.setattr(api, "start_auto_start_tools", auto_start)
    api.start()
    try:
        assert observed == [api.address]
    finally:
        api.stop()


def test_api_test_lifecycle_adapter_uses_local_runtime_by_default():
    api = BetterVRAMdAPI(FakeManager(), port=0, queue_worker=False)

    assert api._get_toolbox_lifecycle_owner() is api._get_toolbox_application_runtime()


def test_api_test_lifecycle_adapter_preserves_explicit_owner_injection():
    owner = SimpleNamespace(start_auto_start_tools=lambda: None)
    api = BetterVRAMdAPI(
        FakeManager(),
        port=0,
        queue_worker=False,
        toolbox_runtime_owner=owner,
    )

    assert api._get_toolbox_lifecycle_owner() is owner


def request_json(url, *, method="GET", payload=None, headers=None, include_headers=False):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            result = (response.status, json.loads(response.read()))
            return (*result, dict(response.headers)) if include_headers else result
    except urllib.error.HTTPError as exc:
        result = (exc.code, json.loads(exc.read()))
        return (*result, dict(exc.headers)) if include_headers else result


def test_application_shutdown_endpoint_requests_graceful_exit(api_server):
    _, api, base = api_server

    status, payload = request_json(
        base + "/v1/app/shutdown", method="POST", payload={}
    )

    assert status == 200
    assert payload["status"] == "shutting_down"
    assert api._shutdown_requested.is_set()


def test_application_shutdown_endpoint_rejects_options(api_server):
    _, api, base = api_server

    status, payload = request_json(
        base + "/v1/app/shutdown", method="POST", payload={"force": True}
    )

    assert status == 400
    assert "does not accept" in payload["error"]["message"]
    assert not api._shutdown_requested.is_set()


def test_application_restart_endpoint_requests_clean_restart_when_idle(api_server):
    _, api, base = api_server

    status, payload = request_json(
        base + "/v1/app/restart", method="POST", payload={}
    )

    assert status == 200
    assert payload["status"] == "restarting"
    assert api.restart_requested
    assert api._shutdown_requested.is_set()
    assert api._stopping


def test_application_restart_rejects_pending_inference_without_stopping(api_server):
    manager, api, base = api_server
    manager.get_queue_status = lambda: {"queued": 1, "running": 0}

    status, payload = request_json(
        base + "/v1/app/restart", method="POST", payload={}
    )

    assert status == 409
    assert "queued or running" in payload["error"]["message"]
    assert not api.restart_requested
    assert not api._shutdown_requested.is_set()
    assert not api._stopping


def test_application_restart_rejects_request_options(api_server):
    _, api, base = api_server

    status, payload = request_json(
        base + "/v1/app/restart", method="POST", payload={"force": True}
    )

    assert status == 400
    assert "does not accept" in payload["error"]["message"]
    assert not api.restart_requested
    assert not api._shutdown_requested.is_set()


def test_health_and_status_endpoints(api_server):
    manager, api, base = api_server

    assert request_json(base + "/health") == (200, {"status": "ok"})
    assert request_json(base + "/v1/status") == (200, manager.status)
    progress_status, progress_payload = request_json(base + "/v1/models/load/status")
    assert progress_status == 200
    assert progress_payload["data"]["status"] == "idle"
    assert progress_payload["data"]["stage"] == "idle"


def test_model_load_progress_can_be_polled_while_load_request_is_running(api_server):
    manager, _, base = api_server
    entered = threading.Event()
    release = threading.Event()
    response = {}

    def blocking_load(name=None, gpu=None, force=False, progress_callback=None):
        if callable(progress_callback):
            progress_callback("loading_model", "Waiting for llama.cpp model readiness.")
        entered.set()
        release.wait(timeout=2)
        return name

    manager.load_model = blocking_load

    def submit_load():
        response["result"] = request_json(
            base + "/v1/models/load",
            method="POST",
            payload={"name": "demo"},
        )

    thread = threading.Thread(target=submit_load)
    thread.start()
    try:
        assert entered.wait(timeout=2)
        status, payload = request_json(base + "/v1/models/load/status")
        assert status == 200
        assert payload["data"]["status"] == "running"
        assert payload["data"]["stage"] == "loading_model"
        assert payload["data"]["model"] == "demo"
        assert "readiness" in payload["data"]["message"]

        duplicate_status, duplicate_payload = request_json(
            base + "/v1/models/load",
            method="POST",
            payload={"name": "other"},
        )
        assert duplicate_status == 409
        assert duplicate_payload["error"]["code"] == "model_load_in_progress"
        current_status, current_payload = request_json(base + "/v1/models/load/status")
        assert current_status == 200
        assert current_payload["data"]["model"] == "demo"
        assert current_payload["data"]["status"] == "running"
    finally:
        release.set()
        thread.join(timeout=3)

    assert not thread.is_alive()
    assert response["result"] == (200, {"loaded_model": "demo"})
    status, payload = request_json(base + "/v1/models/load/status")
    assert payload["data"]["status"] == "completed"
    assert payload["data"]["stage"] == "ready"


def test_model_load_endpoint_forwards_advanced_runtime_options(api_server):
    manager, api, base = api_server
    captured = {}
    manager.lifecycle = SimpleNamespace(
        get_parallel_capacity=lambda name: 3,
    )
    api._ensure_queue_worker_capacity = lambda capacity: captured.update(
        queue_capacity=capacity
    )

    def load_model(
        name=None,
        gpu=None,
        force=False,
        context_size=None,
        parallel_requests=None,
        kv_cache_placement=None,
        progress_callback=None,
    ):
        captured.update({
            "name": name,
            "gpu": gpu,
            "force": force,
            "context_size": context_size,
            "parallel_requests": parallel_requests,
            "kv_cache_placement": kv_cache_placement,
        })
        return name

    manager.load_model = load_model
    status, payload = request_json(
        base + "/v1/models/load",
        method="POST",
        payload={
            "name": "demo",
            "gpu": 0.65,
            "context_size": 8192,
            "parallel_requests": 3,
            "kv_cache_placement": "ram",
        },
    )

    assert status == 200
    assert payload == {"loaded_model": "demo"}
    assert captured == {
        "name": "demo",
        "gpu": 0.65,
        "force": False,
        "context_size": 8192,
        "parallel_requests": 3,
        "kv_cache_placement": "ram",
        "queue_capacity": 3,
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("context_size", True),
        ("context_size", 8192.5),
        ("context_size", 511),
        ("parallel_requests", True),
        ("parallel_requests", 2.5),
        ("parallel_requests", 0),
        ("kv_cache_placement", "invalid"),
    ],
)
def test_model_load_endpoint_rejects_non_integer_runtime_options(
    api_server, field, value
):
    _, _, base = api_server
    status, payload = request_json(
        base + "/v1/models/load",
        method="POST",
        payload={"name": "demo", field: value},
    )

    assert status == 400
    assert field in payload["error"]["message"]


def test_request_id_is_returned_and_propagated_to_error_payload(api_server):
    _, _, base = api_server

    status, payload, headers = request_json(
        base + "/v1/status",
        headers={"X-Request-ID": "client-trace_42"},
        include_headers=True,
    )
    assert status == 200
    assert headers["X-Request-ID"] == "client-trace_42"

    status, payload, headers = request_json(
        base + "/missing",
        headers={"X-Request-ID": "invalid request id"},
        include_headers=True,
    )
    assert status == 404
    request_id = headers["X-Request-ID"]
    assert re.fullmatch(r"[0-9a-f]{32}", request_id)
    assert payload["error"]["request_id"] == request_id


def test_status_endpoint_exposes_retained_workers(api_server):
    manager, _, base = api_server

    status, payload = request_json(base + "/v1/status")

    assert status == 200
    assert payload["retained_models"] == 2
    assert payload["workers"]["demo"]["state"] == "sleeping"
    assert payload["workers"]["other"]["state"] == "awake"


def test_resource_model_queue_and_config_endpoints(api_server):
    manager, api, base = api_server

    assert request_json(base + "/v1/resources")[0] == 200
    assert request_json(base + "/v1/resource-budget")[1]["max_vram_mb"] == 1800
    model_list = request_json(base + "/v1/models")[1]["data"]
    assert model_list[0]["name"] == "demo"
    assert model_list[0]["chat_capabilities"]["supports_thinking_toggle"] is True
    assert request_json(base + "/v1/models/demo")[1]["name"] == "demo"
    estimate = request_json(base + "/v1/models/demo/estimate")[1]
    assert estimate["estimated_vram_mb"] == 1500
    assert request_json(base + "/v1/models/demo/inspect")[1]["architecture"] == "mock"
    api._worker_last_error = "private scheduler traceback and filesystem details"
    api._worker_last_error_code = "queue_worker_execution_failed"
    api._worker_last_error_at = 123.0
    queue = request_json(base + "/v1/queue")[1]
    assert queue["queued"] == 0
    assert queue["worker_enabled"] is False
    assert queue["worker_running"] is False
    assert queue["worker_error"] == (
        "Queue worker encountered an unexpected error. Check the application logs."
    )
    assert "private scheduler traceback" not in queue["worker_error"]
    assert queue["worker_error_code"] == "queue_worker_execution_failed"
    assert queue["worker_error_at"] == 123.0
    assert request_json(base + "/v1/requests")[1]["data"] == []
    config = request_json(base + "/v1/config")[1]
    assert config["api_api_key_file"] == "/private/key"
    assert "server_api_key_file" not in config


def test_model_estimate_endpoint_forwards_kv_cache_placement(api_server):
    manager, _, base = api_server
    captured = {}

    def estimate_model_memory(
        name, gpu=None, *, context_size=2048, parallel_requests=1,
        kv_cache_placement=None,
    ):
        captured.update(
            name=name,
            gpu=gpu,
            context_size=context_size,
            parallel_requests=parallel_requests,
            kv_cache_placement=kv_cache_placement,
        )
        return {
            "estimated_vram_mb": 100,
            "estimated_ram_mb": 200,
            "kv_cache_placement": kv_cache_placement,
        }

    manager.estimate_model_memory = estimate_model_memory
    status, payload = request_json(
        base + "/v1/models/demo/estimate?kv_cache_placement=ram"
    )

    assert status == 200
    assert payload["kv_cache_placement"] == "ram"
    assert captured["kv_cache_placement"] == "ram"


def test_model_startup_initialization_endpoint_rejects_invalid_kv_cache_placement(api_server):
    _, _, base = api_server
    status, payload = request_json(
        base + "/v1/models/demo/startup-initialization",
        method="POST",
        payload={"enabled": True, "kv_cache_placement": "invalid"},
    )

    assert status == 400
    assert "kv_cache_placement" in payload["error"]["message"]


def test_request_history_exposes_execution_phase_and_cleanup_diagnostics(api_server):
    manager, _, base = api_server
    manager.requests = [
        InferenceRequest(
            request_id=12,
            model_name="demo",
            prompt="hello",
            status=RequestStatus.FAILED,
            phase="finished",
            failure_phase="generating",
            error="generation failed; cleanup also failed",
            cleanup_error="worker shutdown incomplete",
            result=InferenceResult(
                text="partial answer",
                reasoning_text="partial thought",
            ),
        )
    ]

    status, payload = request_json(base + "/v1/requests")

    assert status == 200
    request = payload["data"][0]
    assert request["status"] == "failed"
    assert request["phase"] == "finished"
    assert request["failure_phase"] == "generating"
    assert request["cleanup_error"] == "worker shutdown incomplete"
    assert request["result"]["text"] == "partial answer"
    assert request["result"]["reasoning_text"] == "partial thought"


def test_chat_model_resolution_falls_back_to_default_when_no_model_is_active(api_server):
    manager, _, base = api_server
    manager.status["active_model"] = None
    manager.default_model = "demo"

    status, payload = request_json(
        base + "/v1/chat/completions",
        method="POST",
        payload={"messages": [{"role": "user", "content": "Use the default"}]},
    )

    assert status == 200
    assert payload["model"] == "demo"
    assert manager.run_calls[0]["model"] == "demo"


def test_chat_completion_prefers_active_model_over_default(api_server):
    manager, _, base = api_server
    manager.default_model = "demo"
    manager.status["active_model"] = "other"

    status, payload = request_json(
        base + "/v1/chat/completions",
        method="POST",
        payload={"messages": [{"role": "user", "content": "Use the loaded model"}]},
    )

    assert status == 200
    assert payload["model"] == "other"
    assert manager.run_calls[0]["model"] == "other"


def test_streaming_chat_completion_prefers_active_model_over_default(api_server):
    manager, _, base = api_server
    manager.default_model = "demo"
    manager.status["active_model"] = "other"

    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps({
            "messages": [{"role": "user", "content": "Use the loaded model"}],
            "stream": True,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        chunks = [
            json.loads(line[6:])
            for line in response.read().decode("utf-8").splitlines()
            if line.startswith("data: ") and line[6:] != "[DONE]"
        ]

    assert chunks
    assert chunks[0]["model"] == "other"
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"
    assert chunks[-1]["choices"] == []
    assert chunks[-1]["usage"] == {
        "prompt_tokens": 4,
        "completion_tokens": 2,
        "reasoning_tokens": 1,
        "total_tokens": 6,
    }
    assert chunks[-1]["timings"]["predicted_per_second"] == 27.5
    assert manager.run_calls[0]["model"] == "other"


def test_chat_completion_delegates_to_manager_and_formats_response(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/chat/completions",
        method="POST",
        payload={
            "messages": [
                {"role": "user", "content": "Hello"},
            ],
            "max_tokens": 24,
        },
    )

    assert status == 200
    assert payload["choices"][0]["message"] == {
        "role": "assistant",
        "content": "mock answer",
    }
    assert payload["usage"]["total_tokens"] == 6
    assert payload["usage"]["reasoning_tokens"] == 1
    assert payload["timings"]["predicted_per_second"] == 27.5
    assert manager.run_calls[0]["messages"] == [
        {"role": "user", "content": "Hello"},
    ]
    assert manager.run_calls[0]["max_tokens"] == 24
    assert manager.run_calls[0]["thinking"] is None


@pytest.mark.parametrize(
    ("route", "manager_method", "error", "expected_status", "error_code"),
    [
        ("/v1/models", "list_models", TypeError("broken model snapshot"), 500, "model_listing_failed"),
        ("/v1/requests", "list_requests", ValueError("broken request snapshot"), 500, "request_history_failed"),
        ("/v1/requests/123", "get_request", KeyError("missing request"), 404, "request_lookup_failed"),
        ("/v1/config", "get_config", TypeError("broken config snapshot"), 500, "configuration_read_failed"),
        ("/v1/status", "get_status", RuntimeError("broken status snapshot"), 500, "manager_status_failed"),
    ],
)
def test_read_only_api_operations_return_domain_error_codes(
    api_server, route, manager_method, error, expected_status, error_code
):
    manager, _, base = api_server

    def fail(*args, **kwargs):
        raise error

    setattr(manager, manager_method, fail)
    status, payload = request_json(base + route)

    assert status == expected_status
    assert payload["error"]["code"] == error_code


def test_default_model_lookup_failure_is_sanitized(api_server):
    manager, _, base = api_server

    def fail_lookup():
        raise TypeError("private default-model registry details")

    manager.get_default_model = fail_lookup
    status, payload = request_json(
        base + "/v1/requests",
        method="POST",
        payload={"prompt": "hello"},
    )

    assert status == 500
    assert payload["error"]["code"] == "default_model_lookup_failed"
    assert payload["error"]["message"] == (
        "The operation failed. Check the application logs."
    )
    assert "private default-model registry details" not in json.dumps(payload)


def test_non_streaming_default_model_lookup_failure_prevents_inference(api_server):
    manager, _, base = api_server

    def fail_lookup():
        raise TypeError("private completion default-model registry details")

    manager.get_default_model = fail_lookup
    status, payload = request_json(
        base + "/v1/chat/completions",
        method="POST",
        payload={"messages": [{"role": "user", "content": "hello"}]},
    )

    assert status == 500
    assert payload["error"]["code"] == "default_model_lookup_failed"
    assert payload["error"]["message"] == (
        "The operation failed. Check the application logs."
    )
    assert "private completion default-model registry details" not in json.dumps(payload)
    assert manager.run_calls == []


@pytest.mark.parametrize("default_model", [None, ""])
def test_streaming_completion_rejects_missing_default_model_before_sse(api_server, default_model):
    manager, _, base = api_server
    manager.default_model = default_model

    status, payload = request_json(
        base + "/v1/chat/completions",
        method="POST",
        payload={
            "messages": [{"role": "user", "content": "hello"}],
            "stream": True,
        },
    )

    assert status == 400
    assert payload["error"]["message"] == (
        "A registered model or default model is required."
    )
    assert manager.run_calls == []


def test_streaming_default_model_lookup_failure_is_sanitized(api_server):
    manager, _, base = api_server

    def fail_lookup():
        raise TypeError("private streaming default-model registry details")

    manager.get_default_model = fail_lookup
    status, payload = request_json(
        base + "/v1/chat/completions",
        method="POST",
        payload={
            "messages": [{"role": "user", "content": "hello"}],
            "stream": True,
        },
    )

    assert status == 500
    assert payload["error"]["code"] == "default_model_lookup_failed"
    assert payload["error"]["message"] == (
        "The operation failed. Check the application logs."
    )
    assert "private streaming default-model registry details" not in json.dumps(payload)
    assert manager.run_calls == []


def test_unhandled_route_type_errors_are_internal_and_sanitized(api_server):
    manager, _, base = api_server

    class BrokenQueue(dict):
        def update(self, *args, **kwargs):
            raise TypeError("private queue snapshot implementation details")

    manager.get_queue_status = lambda: BrokenQueue()
    status, payload = request_json(base + "/v1/queue")

    assert status == 500
    assert payload["error"]["code"] == "internal_error"
    assert payload["error"]["message"] == "Internal server error"
    assert "private queue snapshot implementation details" not in json.dumps(payload)


def test_non_streaming_inference_errors_are_sanitized(api_server):
    manager, _, base = api_server

    def fail_run(**kwargs):
        manager.run_calls.append(kwargs)
        raise RuntimeError("private backend exception details")

    manager.run = fail_run
    status, payload = request_json(
        base + "/v1/chat/completions",
        method="POST",
        payload={"messages": [{"role": "user", "content": "Hello"}]},
    )

    assert status == 500
    assert payload["error"]["code"] == "inference_failed"
    assert payload["error"]["message"] == (
        "Inference request failed. Check the application logs."
    )
    assert "private backend exception details" not in json.dumps(payload)


def test_non_streaming_typed_context_failures_preserve_safe_code_and_details(api_server):
    manager, _, base = api_server

    def fail_run(**kwargs):
        error = RuntimeError("private native context failure")
        error.code = "context_budget_exceeded"
        error.details = {"required_tokens": 1400, "available_tokens": 1024}
        raise error

    manager.run = fail_run
    status, payload = request_json(
        base + "/v1/chat/completions",
        method="POST",
        payload={"messages": [{"role": "user", "content": "Hello"}]},
    )

    assert status == 400
    assert payload["error"]["code"] == "context_budget_exceeded"
    assert payload["error"]["details"] == {
        "required_tokens": 1400,
        "available_tokens": 1024,
    }
    assert payload["error"]["message"] == (
        "The current request and protected context exceed the usable model input budget "
        "after eligible historical turns were compacted. Shorten the request, reduce attached content, "
        "or adjust the context/max-token settings."
    )
    assert "private native context failure" not in json.dumps(payload)


def test_request_details_include_typed_context_failure_and_content_free_diagnostics(api_server):
    manager, _, base = api_server
    manager.requests = [
        InferenceRequest(
            request_id=91,
            model_name="demo",
            status=RequestStatus.FAILED,
            error="context budget exceeded",
            error_code="context_budget_exceeded",
            error_details={"required_tokens": 1400, "available_tokens": 1024},
            result=InferenceResult(
                text="",
                context_diagnostics={
                    "mode": "managed",
                    "outcome": "rejected",
                    "error_code": "context_budget_exceeded",
                    "summary": {
                        "attempted": 1,
                        "accepted": 0,
                        "rejected": 1,
                        "covered_sources": 0,
                    },
                },
            ),
        )
    ]

    status, payload = request_json(base + "/v1/requests/91")

    assert status == 200
    assert payload["error_code"] == "context_budget_exceeded"
    assert payload["error_details"] == {
        "required_tokens": 1400,
        "available_tokens": 1024,
    }
    assert payload["result"]["context_diagnostics"]["summary"] == {
        "attempted": 1,
        "accepted": 0,
        "rejected": 1,
        "covered_sources": 0,
    }


def test_chat_completion_returns_model_emitted_reasoning_separately(api_server):
    manager, _, base = api_server
    def run(**kwargs):
        manager.run_calls.append(kwargs)
        return InferenceResult(
            text="Final answer",
            reasoning_text="Explicit model-emitted reasoning",
            finish_reason="stop",
        )

    manager.run = run

    status, payload = request_json(
        base + "/v1/chat/completions",
        method="POST",
        payload={
            "messages": [{"role": "user", "content": "Question"}],
            "thinking": True,
        },
    )

    assert status == 200
    assert payload["choices"][0]["message"] == {
        "role": "assistant",
        "content": "Final answer",
        "reasoning_content": "Explicit model-emitted reasoning",
    }
    assert manager.run_calls[0]["thinking"] is True


@pytest.mark.parametrize(
    ("messages", "error_fragment"),
    [
        ([{"role": "tool", "content": "result"}], "unsupported role"),
        ([{"role": ["user"], "content": "hello"}], "unsupported role"),
        ([{"role": "user", "content": [{"type": "text", "text": "hello", "extra": True}]}], "Text parts must contain only"),
        ([{"role": "user", "content": "hello", "name": "client"}], "Messages must contain only"),
        ([{"role": "user"}], "Messages must contain only"),
        (["not an object"], "must be an object"),
    ],
)
def test_chat_completion_rejects_unsupported_message_shapes(api_server, messages, error_fragment):
    status, payload = request_json(
        api_server[2] + "/v1/chat/completions",
        method="POST",
        payload={"messages": messages},
    )

    assert status == 400
    assert error_fragment in payload["error"]["message"]
    assert api_server[0].run_calls == []


def test_queued_chat_rejects_multimodal_message_content(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/requests",
        method="POST",
        payload={"messages": [{"role": "user", "content": [{"type": "image"}]}]},
    )

    assert status == 400
    assert "Unsupported content part" in payload["error"]["message"]


def test_completion_endpoint_supports_plain_prompt(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/completions",
        method="POST",
        payload={"prompt": "Hello"},
    )

    assert status == 200
    assert payload["choices"][0]["text"] == "mock answer"
    assert manager.run_calls[0]["prompt"] == "Hello"


@pytest.mark.parametrize(
    ("path", "payload", "message"),
    [
        ("/v1/chat/completions", {"messages": []}, "'messages'"),
        ("/v1/completions", {"prompt": ""}, "'prompt'"),
        ("/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}], "stop": 3}, "'stop'"),
        ("/v1/completions", {"prompt": "hello", "thinking": True}, "thinking"),
    ],
)
def test_invalid_completion_payload_returns_bad_request(api_server, path, payload, message):
    status, response = request_json(
        api_server[2] + path,
        method="POST",
        payload=payload,
    )

    assert status == 400
    assert message in response["error"]["message"]
    assert api_server[0].run_calls == []


@pytest.mark.parametrize(
    ("option", "value", "error_fragment"),
    [
        ("max_tokens", 0, "positive integer"),
        ("max_tokens", True, "positive integer"),
        ("temperature", float("nan"), "finite non-negative"),
        ("temperature", 10 ** 1000, "finite non-negative"),
        ("temperature", -0.1, "finite non-negative"),
        ("top_p", 0, "between 0.01 and 1"),
        ("top_p", 0.001, "between 0.01 and 1"),
        ("top_p", 1.1, "between 0.01 and 1"),
        ("top_k", -1, "non-negative integer"),
        ("top_k", True, "non-negative integer"),
        ("top_k", 1.5, "non-negative integer"),
        ("timeout", 0, "positive finite"),
        ("force", "yes", "boolean"),
        ("stop", [""], "non-empty strings"),
        ("thinking", "yes", "boolean"),
        ("thinking", None, "boolean"),
        ("reasoning_budget_tokens", -1, "non-negative integer"),
        ("reasoning_budget_tokens", True, "non-negative integer"),
    ],
)
def test_completion_rejects_invalid_generation_options(api_server, option, value, error_fragment):
    status, payload = request_json(
        api_server[2] + "/v1/chat/completions",
        method="POST",
        payload={"messages": [{"role": "user", "content": "Hello"}], option: value},
    )

    assert status == 400
    assert error_fragment in payload["error"]["message"]
    assert api_server[0].run_calls == []


def test_saved_continuation_options_accept_unset_thinking_preference():
    options = _continuation_generation_options({
        "max_tokens": 64,
        "temperature": 0.7,
        "top_p": 0.95,
        "top_k": 23,
        "stop": None,
        "timeout": None,
        "force": False,
        "thinking": None,
        "reasoning_budget_tokens": 73,
    })

    assert options["max_tokens"] == 64
    assert options["thinking"] is None
    assert options["reasoning_budget_tokens"] == 73
    assert options["top_k"] == 23


def test_completion_generation_options_preserve_reasoning_budget():
    options = api_server_module._generation_options({
        "reasoning_budget_tokens": 91,
    })

    assert options["reasoning_budget_tokens"] == 91
    assert options["top_k"] == 40
    assert api_server_module._generation_options({"top_k": 23})["top_k"] == 23


def test_unknown_endpoint_returns_not_found(api_server):
    status, payload = request_json(api_server[2] + "/not-a-route")

    assert status == 404
    assert payload["error"]["code"] == "not_found"
    assert payload["error"]["message"] == "Endpoint not found."


def test_bearer_authentication_rejects_missing_and_accepts_valid_token(tmp_path):
    token_file = tmp_path / "api-key"
    token_file.write_text("test-secret\n", encoding="utf-8")
    manager = FakeManager()
    manager.config.api_authentication = True
    manager.config.api_api_key_file = token_file
    api = BetterVRAMdAPI(manager, manager.config, port=0)
    api.start()
    try:
        base = f"http://{api.address[0]}:{api.address[1]}"
        status, unauthorized = request_json(base + "/health")
        assert status == 401
        assert unauthorized["error"]["code"] == "unauthorized"
        status, payload = request_json(
            base + "/health",
            headers={"Authorization": "Bearer test-secret"},
        )
        assert status == 200
        assert payload == {"status": "ok"}
    finally:
        api.stop()


def test_authentication_requires_a_configured_key_file():
    manager = FakeManager()
    manager.config.api_authentication = True

    with pytest.raises(ValueError, match="api_api_key_file"):
        BetterVRAMdAPI(manager, manager.config)

def test_request_submission_uses_manager_scheduler(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/requests",
        method="POST",
        payload={"prompt": "queued prompt"},
    )

    assert status == 200
    assert payload["data"]["request_id"] == 7
    assert payload["data"]["model_name"] == "demo"
    assert payload["data"]["prompt"] == "queued prompt"
    assert payload["data"]["priority"] == 0
    assert api._queue_generation == 1


def test_request_submission_accepts_integer_priority(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/requests",
        method="POST",
        payload={"prompt": "urgent prompt", "priority": 3},
    )
    assert status == 200
    assert payload["data"]["priority"] == 3


@pytest.mark.parametrize("priority", [True, 1.5, "high"])
def test_request_submission_rejects_non_integer_priority(api_server, priority):
    status, payload = request_json(
        api_server[2] + "/v1/requests",
        method="POST",
        payload={"prompt": "invalid priority", "priority": priority},
    )
    assert status == 400
    assert "'priority' must be an integer" in payload["error"]["message"]


def test_model_sleep_endpoint_uses_manager_and_preserves_retained_state(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/models/sleep",
        method="POST",
        payload={"name": "demo"},
    )

    assert status == 200
    assert payload == {"sleeping_model": "demo", "retained": True}
    assert manager.slept == "demo"


def test_model_sleep_endpoint_requires_model_name(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/models/sleep",
        method="POST",
        payload={},
    )

    assert status == 400
    assert "'name' must be a non-empty string" in payload["error"]["message"]


def test_model_unload_without_name_recovers_orphan_worker(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/models/unload",
        method="POST",
        payload={},
    )

    assert status == 200
    assert payload == {"unloaded_model": None}
    assert manager.unloaded is None


def test_model_unload_all_endpoint_releases_every_retained_worker(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/models/unload",
        method="POST",
        payload={"all": True},
    )

    assert status == 200
    assert payload == {"unloaded_all_models": True}
    assert manager.unloaded_all is True


def test_model_unload_all_endpoint_requires_boolean_flag(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/models/unload",
        method="POST",
        payload={"all": "yes"},
    )

    assert status == 400
    assert "'all' must be a boolean" in payload["error"]["message"]


def test_model_unregistration_uses_manager(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/models/demo",
        method="DELETE",
    )

    assert status == 200
    assert payload == {"unregistered_model": "demo"}
    assert manager.unregistered == "demo"


@pytest.mark.parametrize(
    ("path", "payload", "expected_object", "choice_field"),
    [
        (
            "/v1/chat/completions",
            {"messages": [{"role": "user", "content": "Hello"}], "stream": True},
            "chat.completion.chunk",
            "delta",
        ),
        (
            "/v1/completions",
            {"prompt": "Hello", "stream": True},
            "text_completion",
            "text",
        ),
    ],
)
def test_streaming_completion_emits_sse_chunks(
    api_server, path, payload, expected_object, choice_field
):
    request = urllib.request.Request(
        api_server[2] + path,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        body = response.read().decode("utf-8")
        assert response.status == 200
        assert response.headers.get_content_type() == "text/event-stream"
        assert response.headers.get("Transfer-Encoding") == "chunked"
        assert re.fullmatch(r"[0-9a-f]{32}", response.headers.get("X-Request-ID", ""))

    data_lines = [
        line[6:]
        for line in body.splitlines()
        if line.startswith("data: ")
    ]
    assert data_lines[-1] == "[DONE]"
    chunks = [json.loads(line) for line in data_lines[:-1]]
    assert chunks
    assert all(chunk["object"] == expected_object for chunk in chunks)
    assert all(chunk["id"] == chunks[0]["id"] for chunk in chunks)
    assert chunks[0]["model"] == "demo"
    assert api_server[0].run_calls[0]["model"] == chunks[0]["model"]
    callback_name = "on_event" if path == "/v1/chat/completions" else "on_token"
    assert callable(api_server[0].run_calls[0].get(callback_name))
    assert callable(api_server[0].run_calls[0].get("on_request_started"))

    streamed = [
        chunk["choices"][0][choice_field]
        for chunk in chunks[1:-2]
    ]
    if choice_field == "delta":
        assert streamed == [{"content": "mock "}, {"content": "answer"}]
        assert chunks[0]["choices"][0]["delta"] == {"role": "assistant"}
        assert chunks[-2]["choices"][0]["delta"] == {}
    else:
        assert streamed == ["mock ", "answer"]
        assert chunks[-2]["choices"][0]["text"] == ""
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"


def test_demo_model_streams_chat_without_calling_inference_backend(api_server):
    manager, _, base = api_server
    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps({
            "model": "bettervramd-demo",
            "messages": [{"role": "user", "content": "Can I test the chat UI?"}],
            "stream": True,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )

    with urllib.request.urlopen(request, timeout=3) as response:
        body = response.read().decode("utf-8")
        assert response.status == 200
        assert response.headers.get_content_type() == "text/event-stream"

    data_lines = [
        line[6:] for line in body.splitlines() if line.startswith("data: ")
    ]
    assert data_lines[-1] == "[DONE]"
    chunks = [json.loads(line) for line in data_lines[:-1]]
    submitted_events = [
        (index, chunk)
        for index, chunk in enumerate(chunks)
        if chunk.get("object") == "bettervramd.request"
        and chunk.get("type") == "submitted"
    ]
    first_content_index = next(
        index for index, chunk in enumerate(chunks)
        if chunk.get("choices")
        and chunk["choices"][0].get("delta", {}).get("content")
    )
    assert len(submitted_events) == 1
    assert submitted_events[0][1]["request_id"].isdigit()
    assert submitted_events[0][0] < first_content_index
    content = "".join(
        chunk["choices"][0]["delta"].get("content", "")
        for chunk in chunks
        if chunk.get("choices") and chunk["choices"][0].get("delta")
    )
    assert "Demo mode is active" in content
    assert "Can I test the chat UI?" in content
    assert all(chunk.get("model") == "bettervramd-demo" for chunk in chunks if "model" in chunk)
    assert manager.run_calls == []


def test_demo_model_is_available_in_chat_picker_but_not_model_management():
    root = Path(__file__).resolve().parents[1]
    script = (root / "vramd" / "web" / "app.js").read_text(encoding="utf-8")

    assert 'picker.add(new Option("Demo model (simulated, no loading)", "bettervramd-demo"))' in script
    assert 'modelCapabilitiesByName.set("bettervramd-demo"' in script


def test_streaming_completion_handles_cancellation_without_error_log(api_server, caplog):
    manager, _, base_url = api_server

    def cancel_run(**kwargs):
        manager.run_calls.append(kwargs)
        raise InferenceCancelledError("private cancellation detail")

    manager.run = cancel_run
    request = urllib.request.Request(
        base_url + "/v1/chat/completions",
        data=json.dumps({
            "messages": [{"role": "user", "content": "Hello"}],
            "stream": True,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with caplog.at_level(logging.ERROR, logger="vramd.api.server"):
        with urllib.request.urlopen(request, timeout=3) as response:
            request_id = response.headers["X-Request-ID"]
            body = response.read().decode("utf-8")

    data_lines = [
        line[6:]
        for line in body.splitlines()
        if line.startswith("data: ")
    ]
    assert data_lines[-1] == "[DONE]"
    assert json.loads(data_lines[-2]) == {
        "error": {
            "code": "request_cancelled",
            "message": "Inference request was cancelled.",
            "request_id": request_id,
        }
    }
    assert "private cancellation detail" not in body
    assert "Streaming API inference failed" not in caplog.text


def test_streaming_completion_reports_generation_errors_as_sse(api_server):
    manager, _, base_url = api_server

    def fail_run(**kwargs):
        manager.run_calls.append(kwargs)
        raise RuntimeError("mock generation failure")

    manager.run = fail_run
    request = urllib.request.Request(
        base_url + "/v1/chat/completions",
        data=json.dumps({
            "messages": [{"role": "user", "content": "Hello"}],
            "stream": True,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        request_id = response.headers["X-Request-ID"]
        body = response.read().decode("utf-8")

    data_lines = [
        line[6:]
        for line in body.splitlines()
        if line.startswith("data: ")
    ]
    assert data_lines[-1] == "[DONE]"
    error = json.loads(data_lines[-2])
    assert error["error"] == {
        "code": "inference_failed",
        "message": "Inference request failed. Check the application logs.",
        "request_id": request_id,
    }
    assert "mock generation failure" not in body


def test_streaming_typed_context_failures_preserve_safe_code_and_details(api_server):
    manager, _, base_url = api_server

    def fail_run(**kwargs):
        error = RuntimeError("private native context failure")
        error.code = "context_budget_exceeded"
        error.details = {"required_tokens": 1400, "available_tokens": 1024}
        raise error

    manager.run = fail_run
    request = urllib.request.Request(
        base_url + "/v1/chat/completions",
        data=json.dumps({
            "messages": [{"role": "user", "content": "Hello"}],
            "stream": True,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        request_id = response.headers["X-Request-ID"]
        body = response.read().decode("utf-8")

    data_lines = [
        line[6:]
        for line in body.splitlines()
        if line.startswith("data: ")
    ]
    assert data_lines[-1] == "[DONE]"
    error = json.loads(data_lines[-2])
    assert error["error"] == {
        "code": "context_budget_exceeded",
        "message": (
            "The current request and protected context exceed the usable model input budget "
            "after eligible historical turns were compacted. Shorten the request, reduce attached content, "
            "or adjust the context/max-token settings."
        ),
        "request_id": request_id,
        "details": {"required_tokens": 1400, "available_tokens": 1024},
    }
    assert "private native context failure" not in body


def test_queued_stream_reconstructs_typed_context_failure(api_server):
    manager, api, _ = api_server
    request_id = 93
    failed_request = SimpleNamespace(
        request_id=request_id,
        turn_id=None,
        status=RequestStatus.FAILED,
        error="context budget exceeded",
        error_code="context_budget_exceeded",
        error_details={"required_tokens": 1400, "available_tokens": 1024},
        result=InferenceResult(
            text="",
            context_diagnostics={"mode": "managed", "outcome": "rejected"},
        ),
    )

    def submit_request(*, on_submitted, **_kwargs):
        request = SimpleNamespace(request_id=request_id, turn_id=None)
        on_submitted(request)
        return request

    manager.submit_request = submit_request
    api._wake_queue_workers = lambda: api._publish_stream_event(
        request_id,
        {"type": "completed", "request": failed_request},
    )

    with pytest.raises(InferenceRequestError) as captured:
        api._run_queued_stream(
            model_name="demo",
            prompt="prompt",
            messages=None,
            options={},
            priority=0,
            on_request_started=lambda _request_id: None,
            on_token=lambda _token: None,
            on_event=lambda _channel, _token: None,
            on_progress=lambda _stage, _message: None,
            is_disconnected=lambda: False,
            write_keepalive=lambda: True,
            write_submitted=lambda _request_id: True,
        )

    assert captured.value.code == "context_budget_exceeded"
    assert captured.value.details == {
        "required_tokens": 1400,
        "available_tokens": 1024,
    }
    assert captured.value.context_diagnostics == {
        "mode": "managed",
        "outcome": "rejected",
    }


def test_stream_flag_must_be_boolean(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/chat/completions",
        method="POST",
        payload={
            "messages": [{"role": "user", "content": "Hello"}],
            "stream": "true",
        },
    )
    assert status == 400
    assert "'stream' must be a boolean" in payload["error"]["message"]
    assert api_server[0].run_calls == []

def test_api_authentication_key_path_loads_from_toml(tmp_path):
    config_file = tmp_path / "config.toml"
    key_file = tmp_path / "api-key"
    config_file.write_text(
        "[api]\nenabled = true\nauthentication = true\n"
        f'api_key_file = "{key_file}"\n',
        encoding="utf-8",
    )

    config = load_config(config_file)

    assert config.api_enabled is True
    assert config.api_authentication is True
    assert config.api_api_key_file == key_file

def test_get_request_endpoint_returns_one_request_snapshot(api_server):
    manager, api, base = api_server
    manager.requests = [
        InferenceRequest(
            request_id=17, model_name="demo", prompt="hello",
            status=RequestStatus.RUNNING, phase="generating",
        )
    ]
    status, payload = request_json(base + "/v1/requests/17")
    assert status == 200
    assert payload["request_id"] == 17
    assert payload["model_name"] == "demo"
    assert payload["status"] == "running"
    assert payload["phase"] == "generating"


@pytest.mark.parametrize("request_path", [
    "/v1/requests/nope", "/v1/requests/-1", "/v1/requests/+1",
    "/v1/requests/1/extra"
])
def test_get_request_endpoint_rejects_invalid_ids(api_server, request_path):
    status, payload = request_json(api_server[2] + request_path)
    assert status == 400
    assert "request ID" in payload["error"]["message"]


def test_get_request_endpoint_returns_404_for_unknown_request(api_server):
    status, payload = request_json(api_server[2] + "/v1/requests/999")
    assert status == 404
    assert "Unknown request" in payload["error"]["message"]


def test_request_lookup_and_history_expose_linked_conversation_turn(api_server, tmp_path):
    manager, _, base = api_server
    database = ConversationDatabase(tmp_path / "request-links.sqlite3")
    manager.conversation_database = database
    conversation = database.create_conversation("Linked request")
    user_message = database.append_message(
        conversation["id"], "user", "Original prompt",
        client_message_id="client-linked",
    )
    database.link_message_to_request(conversation["id"], user_message["id"], 42)
    manager.requests = [
        SimpleNamespace(
            request_id=42,
            status="failed",
            created_at=10,
            model_name="demo",
        )
    ]

    status, detail = request_json(base + "/v1/requests/42")
    assert status == 200
    assert detail["conversation_id"] == conversation["id"]
    assert detail["conversation_message_id"] == user_message["id"]

    status, history = request_json(base + "/v1/requests")
    assert status == 200
    assert history["data"][0]["conversation_id"] == conversation["id"]
    assert history["data"][0]["conversation_message_id"] == user_message["id"]


def test_request_cancellation_route_accepts_empty_body(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/requests/42/cancel",
        method="POST",
        payload={},
    )

    assert status == 200
    assert payload == {"cancelled": 42}
    assert manager.cancelled == 42


def test_request_cancellation_route_reports_active_cancellation_request(api_server):
    manager, api, base = api_server
    manager.cancel_outcome = "requested"

    status, payload = request_json(
        base + "/v1/requests/42/cancel",
        method="POST",
        payload={},
    )

    assert status == 200
    assert payload == {"cancellation_requested": 42}
    assert manager.cancelled == 42


def test_regeneration_context_drops_previous_attempt_tool_protocol_state():
    original_protocol = [
        {"role": "assistant", "content": None, "tool_calls": [{"id": "old-call"}]},
        {"role": "tool", "tool_call_id": "old-call", "content": "old-result"},
    ]
    original = {
        "conversation_id": "conversation-1",
        "current_client_message_id": "user-1",
        "client_message_ids": ["user-1"],
        "image_context_attachment_ids": None,
        "completed_tool_protocol_messages": original_protocol,
        "pending_native_tool_protocol_calls": {"event-1": {"id": "pending-call"}},
        "tool_protocol_messages": original_protocol,
        "base_message_count": 3,
        "tool_rounds": [{"tool_calls": [{"id": "old-call"}]}],
        "resumed_tool_outcomes": [{"tool_call_id": "old-call"}],
    }

    first_retry = _fresh_retry_conversation_context(original)
    assert first_retry == {
        "conversation_id": "conversation-1",
        "current_client_message_id": "user-1",
        "client_message_ids": ["user-1"],
        "image_context_attachment_ids": None,
    }
    assert original["completed_tool_protocol_messages"] == original_protocol

    # Repeated regenerations each receive the same clean conversation scope.
    second_retry = _fresh_retry_conversation_context(first_retry)
    assert second_retry == first_retry
    assert second_retry is not first_retry


def test_completed_assistant_message_summary_is_persisted_with_canonical_message(api_server, tmp_path):
    manager, api, _base = api_server
    database = ConversationDatabase(tmp_path / "assistant-message-summary.sqlite3")
    manager.conversation_database = database
    conversation = database.create_conversation("Assistant summary")
    user_message = database.append_message(
        conversation["id"], "user", "Original prompt",
        client_message_id="assistant-summary-user",
    )
    database.link_message_to_request(
        conversation["id"], user_message["id"], 421
    )

    api._persist_conversation_request(
        InferenceRequest(
            request_id=421,
            model_name="test-model",
            status=RequestStatus.COMPLETED,
            result=InferenceResult(
                text="The actual final assistant answer.",
                message_summary="A compact summary of the final answer.",
            ),
        )
    )

    messages = database.get_conversation(conversation["id"])["messages"]
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assistant_message = messages[-1]
    fingerprint = _message_fingerprint(assistant_message)
    assert database.get_message_summary(
        assistant_message["id"], fingerprint
    ) == "A compact summary of the final answer."


def test_tool_call_request_is_not_persisted_as_an_incomplete_assistant_answer(api_server, tmp_path):
    manager, api, _base = api_server
    database = ConversationDatabase(tmp_path / "tool-intermediate.sqlite3")
    manager.conversation_database = database
    conversation = database.create_conversation("Tool continuation")
    user_message = database.append_message(
        conversation["id"], "user", "Use the echo tool",
        client_message_id="tool-turn-user",
    )
    database.link_message_to_request(conversation["id"], user_message["id"], 420)

    api._persist_conversation_request(
        InferenceRequest(
            request_id=420,
            model_name="test-model",
            status=RequestStatus.COMPLETED,
            result=InferenceResult(
                text="",
                finish_reason="tool_calls",
                tool_calls=(
                    InferenceToolCall(
                        id="call-1", name="test_tool_echo", arguments={"message": "hello"}
                    ),
                ),
            ),
        )
    )

    saved = database.get_conversation(conversation["id"])["messages"]
    assert [message["role"] for message in saved] == ["user"]


def test_request_retry_route_requeues_existing_request(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/requests/42/retry",
        method="POST",
        payload={},
    )

    assert status == 200
    assert payload["data"]["request_id"] == 88
    assert manager.retried == 42
    assert api._queue_generation == 1


def test_request_retry_relinks_existing_conversation_turn_and_context(api_server, tmp_path):
    manager, api, base = api_server
    database = ConversationDatabase(tmp_path / "retry-conversations.sqlite3")
    manager.conversation_database = database
    conversation = database.create_conversation("Retry conversation")
    user_message = database.append_message(
        conversation["id"],
        "user",
        "Original prompt",
        client_message_id="client-original",
        generation_options={"model": "demo", "max_tokens": 123},
        retry_context={
            "client_message_ids": ["client-original"],
            "image_context_attachment_ids": None,
        },
    )
    database.link_message_to_request(conversation["id"], user_message["id"], 42)
    database.append_assistant_response(
        conversation["id"],
        {"status": "failed", "error": "temporary failure", "partial_text": ""},
        request_id=42,
    )
    status, payload = request_json(
        base + "/v1/requests/42/retry",
        method="POST",
        payload={},
    )

    assert status == 200
    assert payload["data"]["request_id"] == 88
    retried_user_message = database.get_message_by_request(88)
    assert retried_user_message["id"] == user_message["id"]
    assert retried_user_message["client_message_id"] == "client-original"
    assert database.get_message_by_request(42)["id"] == user_message["id"]
    assert api._queued_conversation_contexts[88] == {
        "conversation_id": conversation["id"],
        "current_client_message_id": "client-original",
        "client_message_ids": ["client-original"],
        "image_context_attachment_ids": None,
    }
    assert payload["conversation_id"] == conversation["id"]
    api._persist_conversation_request(
        InferenceRequest(
            request_id=88,
            model_name="demo",
            status=RequestStatus.COMPLETED,
            result=InferenceResult(text="Recovered answer"),
        )
    )
    messages = database.get_conversation(conversation["id"])["messages"]
    assert [message["role"] for message in messages] == [
        "user", "assistant", "assistant",
    ]
    assert messages[1]["content"]["status"] == "failed"
    assert messages[2]["content"] == "Recovered answer"


def test_request_retry_drops_previous_attempt_tool_state(api_server, tmp_path):
    manager, api, base = api_server
    database = ConversationDatabase(tmp_path / "retry-clears-tool-state.sqlite3")
    manager.conversation_database = database
    conversation = database.create_conversation("Retry Tool state")
    user_message = database.append_message(
        conversation["id"],
        "user",
        "Original prompt",
        client_message_id="client-original",
        retry_context={
            "client_message_ids": ["client-original"],
            "image_context_attachment_ids": None,
        },
    )
    database.link_message_to_request(conversation["id"], user_message["id"], 42)
    database.append_assistant_response(
        conversation["id"],
        {"status": "failed", "error": "temporary failure", "partial_text": ""},
        request_id=42,
    )
    api._queued_conversation_contexts[42] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": "client-original",
        "client_message_ids": ["client-original"],
        "tool_protocol_messages": [{"role": "tool", "content": "stale result"}],
        "completed_tool_protocol_messages": [{"role": "tool", "content": "stale result"}],
        "pending_native_tool_protocol_calls": {"call-old": {}},
        "base_message_count": 99,
    }

    status, _payload = request_json(
        base + "/v1/requests/42/retry",
        method="POST",
        payload={},
    )

    assert status == 200
    assert api._queued_conversation_contexts[88] == {
        "conversation_id": conversation["id"],
        "current_client_message_id": "client-original",
        "client_message_ids": ["client-original"],
    }


def test_request_retry_requires_persisted_context_when_memory_snapshot_is_missing(api_server, tmp_path):
    manager, api, base = api_server
    database = ConversationDatabase(tmp_path / "retry-without-context.sqlite3")
    manager.conversation_database = database
    conversation = database.create_conversation("Retry without context")
    user_message = database.append_message(
        conversation["id"],
        "user",
        "Original prompt",
        client_message_id="client-original",
    )
    database.link_message_to_request(conversation["id"], user_message["id"], 42)
    database.append_assistant_response(
        conversation["id"],
        {"status": "failed", "error": "temporary failure", "partial_text": ""},
        request_id=42,
    )

    status, _payload = request_json(
        base + "/v1/requests/42/retry",
        method="POST",
        payload={},
    )

    assert status == 409
    assert getattr(manager, "retried", None) is None
    assert api._queue_generation == 0


@pytest.mark.parametrize("request_path", [
    "/v1/requests/nope/retry", "/v1/requests/-1/retry",
    "/v1/requests/+1/retry",
])
def test_request_retry_route_rejects_invalid_ids(api_server, request_path):
    status, payload = request_json(
        api_server[2] + request_path,
        method="POST",
        payload={},
    )
    assert status == 400
    assert "request ID" in payload["error"]["message"]


def test_api_shutdown_cleanup_leaves_persistent_runtime_owner_untouched(tmp_path, monkeypatch):
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)

    class _PersistentStateStore:
        path = tmp_path / "installation_manager.json"

    class _StopSpy:
        def __init__(self):
            self.calls = 0

        def stop_all(self):
            self.calls += 1

    spy = _StopSpy()
    api.installation_manager_state_store = _PersistentStateStore()
    api._toolbox_runtime_owner = object()
    api.plugin_runtime_service = spy
    api.integration_connections = spy
    api.managed_service_runtime = spy
    integration_process_stops = []
    monkeypatch.setattr(
        api, "stop_all_integration_processes",
        lambda: integration_process_stops.append(True),
    )

    api._stop_in_process_toolbox_runtime(reason="test API shutdown")

    assert spy.calls == 0
    assert integration_process_stops == []


@pytest.mark.parametrize(
    "failed_thread_name",
    ["bettervramd-api", "bettervramd-api-queue-1"],
)
def test_api_start_rolls_back_when_thread_start_fails(monkeypatch, failed_thread_name):
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    original_start = threading.Thread.start

    def fail_selected_thread(thread):
        if thread.name == failed_thread_name:
            raise RuntimeError("simulated thread startup failure")
        return original_start(thread)

    monkeypatch.setattr(threading.Thread, "start", fail_selected_thread)
    with pytest.raises(RuntimeError, match="simulated thread startup failure"):
        api.start()

    assert api.address is None
    assert api._server is None
    assert api._thread is None
    assert api._worker_thread is None

    # The same API instance must be restartable after startup rollback.
    monkeypatch.setattr(threading.Thread, "start", original_start)
    api.start()
    try:
        assert api.address is not None
    finally:
        api.stop()


def test_api_starts_queue_consumers_for_configured_parallel_capacity():
    manager = FakeManager()
    manager.config.worker_max_parallel_requests = 3
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    entered = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    calls = {"count": 0}

    def execute_next(**_callbacks):
        with lock:
            calls["count"] += 1
            if calls["count"] >= 3:
                entered.set()
        release.wait(timeout=2)
        return None

    manager.execute_next = execute_next
    api.start()
    try:
        api._wake_queue_workers()
        assert entered.wait(timeout=2)
        assert len(api._worker_threads) == 3
        assert calls["count"] >= 3
    finally:
        release.set()
        api.stop()


def test_queue_worker_wakes_after_request_submission():
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    api.start()
    try:
        base = f"http://{api.address[0]}:{api.address[1]}"
        status, _ = request_json(
            base + "/v1/requests",
            method="POST",
            payload={"prompt": "queued prompt"},
        )
        assert status == 200
        assert manager.executed.wait(timeout=2)
    finally:
        api.stop()

def test_queue_worker_retains_unexpected_execution_error(api_server):
    manager, api, _ = api_server
    failed = threading.Event()

    def fail_execution(**_callbacks):
        failed.set()
        raise RuntimeError("scheduler execution path failed")

    manager.execute_next = fail_execution
    api._worker_stop.clear()
    api._queue_wakeup.set()
    worker = threading.Thread(target=api._run_queue_worker, daemon=True)
    worker.start()
    try:
        assert failed.wait(timeout=2)
        assert api._worker_last_error == "scheduler execution path failed"
        assert api._worker_last_error_code == "queue_worker_execution_failed"
        assert api._worker_last_error_at is not None
    finally:
        api._worker_stop.set()
        api._queue_wakeup.set()
        worker.join(timeout=2)

    assert not worker.is_alive()


def test_queue_worker_does_not_report_execution_error_after_shutdown():
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    entered = threading.Event()
    release = threading.Event()

    def blocked_execution(**_callbacks):
        entered.set()
        assert release.wait(timeout=2)
        raise RuntimeError("manager is stopping")

    manager.execute_next = blocked_execution
    api._queue_wakeup.set()
    worker = threading.Thread(target=api._run_queue_worker, daemon=True)
    worker.start()
    try:
        assert entered.wait(timeout=2)
        api._worker_stop.set()
        release.set()
        worker.join(timeout=2)
    finally:
        api._worker_stop.set()
        api._queue_wakeup.set()
        release.set()
        worker.join(timeout=2)

    assert not worker.is_alive()
    assert api._worker_last_error is None
    assert api._worker_last_error_code is None
    assert api._worker_last_error_at is None


def test_queue_worker_retries_after_unexpected_error_without_new_submission():
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    attempts = 0
    recovered = threading.Event()

    def fail_once_then_poll(**_callbacks):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("temporary scheduler failure")
        api._worker_stop.set()
        recovered.set()
        return None

    manager.execute_next = fail_once_then_poll
    api._queue_wakeup.set()
    worker = threading.Thread(target=api._run_queue_worker, daemon=True)
    worker.start()
    try:
        assert recovered.wait(timeout=3)
        worker.join(timeout=2)
    finally:
        api._worker_stop.set()
        api._queue_wakeup.set()
        worker.join(timeout=2)

    assert not worker.is_alive()
    assert attempts == 2
    assert api._worker_last_error is None
    assert api._worker_last_error_code is None
    assert api._worker_last_error_at is None


def test_static_web_assets_are_served_with_security_headers(api_server):
    import urllib.request

    base = api_server[2]
    with urllib.request.urlopen(base + "/", timeout=3) as response:
        html = response.read().decode("utf-8")
        assert response.status == 200
        assert "betterVRAMd" in html
        assert 'href="/assets/favicon.svg?v=2"' in html
        assert 'id="ram-budget"' in html
        assert 'id="vram-budget"' in html
        assert 'id="config-form"' in html
        assert 'id="config-retained-workers"' in html
        assert 'id="queue-summary"' in html
        assert 'id="manager-error"' in html
        assert 'id="view-tools"' in html
        assert 'id="toolbox-settings"' in html
        assert 'id="toolbox-auto-start-enabled"' in html
        assert 'id="toolbox-global-tool-list"' in html
        assert 'id="toolbox-manage"' in html
        assert 'id="toolbox-plugin-list"' in html
        assert 'id="chat-tools-list"' in html
        assert 'id="load-older-requests"' in html
        assert 'src="/assets/vendor/markdown-it.min.js" defer' in html
        assert 'src="/assets/vendor/purify.min.js" defer' in html
        assert 'src="/assets/markdown-renderer.js" defer' in html
        assert 'src="/assets/request-history.js" defer' in html
        assert 'src="/assets/chat-context.js" defer' in html
        assert 'src="/assets/model-selection.js" defer' in html
        assert 'src="/assets/streaming.js" defer' in html
        assert 'src="/assets/composer-editor.bundle.js" defer' in html
        assert 'src="/assets/message-actions.js" defer' in html
        assert 'src="/assets/confirmation-dialog.js" defer' in html
        assert "<script>" not in html
        assert "Content-Security-Policy" in response.headers
        assert "img-src 'self' data: blob:" in response.headers["Content-Security-Policy"]
        assert response.headers["X-Content-Type-Options"] == "nosniff"

    with urllib.request.urlopen(base + "/assets/favicon.svg?v=2", timeout=3) as response:
        icon = response.read().decode("utf-8")
        assert response.status == 200
        assert response.headers["Content-Type"].startswith("image/svg+xml")
        assert response.headers["Cache-Control"] == "no-store"
        assert '<rect width="64" height="64" rx="14" fill="#86efac"/>' in icon
        assert '<path d="M15 13L32 51L49 13"' in icon

    with urllib.request.urlopen(base + "/assets/composer-editor.bundle.js", timeout=3) as response:
        bundle = response.read().decode("utf-8")
        assert response.status == 200
        assert "betterVRAMdComposer" in bundle
        assert "bootstrapTextareaMarkdown" in bundle
        assert "script-src 'self'" in response.headers["Content-Security-Policy"]
        assert "unsafe-inline" not in response.headers["Content-Security-Policy"]

    with urllib.request.urlopen(base + "/assets/app.js", timeout=3) as response:
        script = response.read().decode("utf-8")
        assert response.status == 200
        assert 'api("/v1/requests"' in script
        assert 'api("/v1/requests/"' in script
        assert "streamChatCompletion" in script
        assert "event.__betterVRAMdSyntheticEnter" in script
        assert "betterVRAMdConsumeSSE" in script
        assert 'renderer.render(markdownNode, content)' in script
        assert "createStreamRenderer(assistantContent)" in script
        assert "streamedMarkdownRenderer.flush(streamedAnswer)" in script
        assert "messageCopyText(content)" in script
        assert "role === \"user\" ? \"YOU\"" not in script
        assert "assistantNodes.setCopyText(streamedAnswer)" in script
        assert "assistantNodes.setCompletionStats" in script
        assert "usage: completion?.usage" in script
        assert "timings: completion?.timings" in script
        assert "Tokens unavailable" in script
        assert "Speed unavailable" in script
        assert "betterVRAMdMessageActions?.createCopyButton" in script
        assert 'node.setAttribute("role", "group")' in script
        assert '"Your message"' in script and '"Assistant response"' in script
        assert "activeChatRequests" in script
        assert "cancelChatRequest(request)" in script
        assert "abortChatRequest(request)" in script
        assert "insertAssistantAfterUser" in script
        assert "attachActiveChatRequests(conversationId)" in script
        assert "clientMessageId: saved.client_message_id || null" in script
        assert "userNode.after(request.assistantNodes.node)" in script
        assert "setChatRequestComposerReady(request)" in script
        assert "findRunningChatRequest(" in script
        assert "requestsForConversation(" in script
        assert "const branchContextClientMessageIds = branchTurn" in script
        assert "{context_client_message_ids: branchContextClientMessageIds}" in script
        assert 'const requestMessages = [{role: "user", content: message}]' in script
        assert "prepareChatContext" not in script
        assert "priority," in script
        assert "scheduler-backed streamed chat" in script
        assert 'stream: false' not in script
        assert "Browser streaming chat uses the synchronous inference path" not in script
        assert 'actionButton("Retry", "retry", String(request.request_id)' in script
        assert 'actionButton("Continue", "continue", String(request.request_id)' in script
        assert "restoreConversation(request)" in script
        assert "buildConversationFromRequest(request)" in script
        assert "await ensureActiveConversation(" in script
        assert "message || (submittedImages.length" in script
        assert "conversation_content: persistedContent" in script
        assert "loadSavedConversation" in script
        assert "fetchConversationAttachmentDataUrl" in script
        assert "renameConversation" in script
        assert "deleteConversation" in script
        assert '"/" + action' in script
        assert "queue.worker_running" in script
        html = (Path(__file__).parents[1] / "vramd/web/index.html").read_text()
        assert 'id="chat-max-tokens-percent"' in html
        assert 'id="chat-reasoning-budget-percent"' in html
        assert 'id="chat-top-k"' in html
        assert 'id="chat-reset-defaults"' in html
        assert "Reset this chat and model" in html
        assert "saved defaults" not in html.lower()
        assert "Save current settings as global defaults" not in html
        assert "Apply saved defaults to next request" not in html
        assert 'type="number" min="0" max="2" step="0.01"' in html
        assert "top_p: topP" in script
        assert 'top_k: Number(byId("chat-top-k").value)' in script
        assert 'id="chat-priority-wrap"' in (Path(__file__).parents[1] / "vramd/web/index.html").read_text()
        assert 'byId("chat-priority-wrap").hidden = true' in script
        assert 'id="chat-cancel"' not in (Path(__file__).parents[1] / "vramd/web/index.html").read_text()
        assert "resource-budget" in script
        assert "window.mergeRequestHistory(requestRows, requests.data || [])" in script
        assert 'actionButton("Inspect", "inspect", name)' in script
        assert 'model.mmproj_path ? "Change projector" : "Set projector"' in script
        assert '"projector"' in script
        assert '"/projector"' in script
        assert 'function renderModels(models, status = {})' in script
        assert (
            "active\n"
            "        || model.cached\n"
            "        || model.worker_retained\n"
            "        || state === \"cleanup_required\"" in script
        )
        assert "projectorButton.disabled = Boolean(" in script
        assert 'Switch to this' in script
        assert "function getAwakeModelName(status = {})" in script
        assert 'awakeModel ? "Switch to this" : "Load model"' in script
        assert 'state === "sleeping" ? "Selected · asleep" : "Active selection"' in script
        assert 'actionButton("Awake", "load", name, "primary")' in script
        assert 'actionButton("Sleep", "sleep", name, "primary")' in script
        assert '"/v1/models/sleep"' in script
        assert '"load", "sleep", "unload", "remove", "projector"' in script
        assert 'const previousName = action === "load" ? getAwakeModelName(latestStatus) : null;' in script
        assert "async function refreshTopbar()" in script
        topbar_refresh = script.split("async function refreshTopbar()", 1)[1].split("function refresh(", 1)[0]
        assert 'api("/v1/queue")' in topbar_refresh
        assert 'api("/v1/status")' in topbar_refresh
        assert "updateModelResidencyIndicators(latestStatus)" in topbar_refresh
        assert "refreshInProgress" not in topbar_refresh.split("try {", 1)[0]
        assert "hasRunningChatRequest() ? 1 : 0" in script
        assert '"Awake · generating"' in script
        assert 'const scheduler = latestQueue || status.scheduler || {};' in script
        assert 'void refreshTopbar();' in script
        assert 'byId("models-load-body").querySelectorAll("button[data-action]")' in script
        assert 'if (action === "close-details")' in script
        assert 'let modelActionInProgress = false' in script
        assert 'if (!button) return' in script
        assert 'if (branchCreationInProgress)' in script
        assert 'if (modelActionInProgress) return' in script
        assert '"/inspect"' in script
        assert '"/v1/config"' in script
        assert 'method: "PATCH"' in script
        assert 'config.max_retained_sleeping_workers ?? 2' in script
        assert 'max_retained_sleeping_workers: Number(byId("config-retained-workers").value)' in script
        assert 'function renderQueue(queue)' in script
        assert 'queue.worker_error' in script
        assert 'status.last_error' in script
        assert 'function renderConfig(config, status, queue' in script
        assert 'id="recover-worker"' in html
        assert 'id="chat-status"' in html
        assert 'recoverButton.hidden = !(status.worker_cleanup_required && !status.active_model)' in script
        assert 'id="chat-context-note"' in html
        assert 'let modelActionInProgress = false' in script
        assert 'messages: requestMessages' in script
        assert 'chatContextSize = Math.max(512, number(latestConfig.context_size) || 2048)' in script
        assert 'byId("chat-status").textContent = "Submitting request to scheduler…"' in script
        assert 'aria-busy", "true"' in script
        html_ids = set(re.findall(r'\bid="([^"]+)"', html))
        script_ids = set(re.findall(r'byId\("([^"]+)"\)', script))
        assert script_ids <= html_ids


def test_request_history_helper_asset_is_served(api_server):
    base = api_server[2]
    with urllib.request.urlopen(base + "/assets/request-history.js", timeout=3) as response:
        source = response.read().decode("utf-8")
        assert response.status == 200
        assert "function mergeRequestHistory" in source
        assert "module.exports = { mergeRequestHistory, buildConversationFromRequest }" in source
        assert "function buildConversationFromRequest" in source


def test_model_selection_helper_asset_is_served(api_server):
    base = api_server[2]
    with urllib.request.urlopen(base + "/assets/model-selection.js", timeout=3) as response:
        source = response.read().decode("utf-8")
        assert response.status == 200
        assert "javascript" in response.headers["Content-Type"].lower()
        assert "preferredNewChatModel" in source


def test_chat_context_helper_asset_is_served(api_server):
    base = api_server[2]
    with urllib.request.urlopen(base + "/assets/chat-context.js", timeout=3) as response:
        source = response.read().decode("utf-8")
        assert response.status == 200
        assert "function appendFailedTurn" in source
        assert "function insertAssistantAfterUser" in source
        assert "prepareChatContext" not in source


def test_message_actions_helper_asset_is_served(api_server):
    base = api_server[2]
    with urllib.request.urlopen(base + "/assets/message-actions.js", timeout=3) as response:
        source = response.read().decode("utf-8")
        assert response.status == 200
        assert "betterVRAMdMessageActions" in source
        assert "function createCopyButton" in source
        assert 'button.setAttribute("aria-label", label)' in source
        assert 'button.title = label' in source


def test_confirmation_dialog_helper_asset_is_served(api_server):
    base = api_server[2]
    with urllib.request.urlopen(base + "/assets/confirmation-dialog.js", timeout=3) as response:
        source = response.read().decode("utf-8")
        assert response.status == 200
        assert "betterVRAMdConfirmation" in source
        assert "function createConfirmationDialog" in source
        assert 'event.key === "Escape"' in source


def test_streaming_helper_asset_is_served(api_server):
    base = api_server[2]
    with urllib.request.urlopen(base + "/assets/streaming.js", timeout=3) as response:
        source = response.read().decode("utf-8")
        assert response.status == 200
        assert "betterVRAMdConsumeSSE" in source
        assert "response.body.getReader" in source


def test_markdown_renderer_and_vendor_assets_are_served(api_server):
    base = api_server[2]
    assets = {
        "/assets/markdown-renderer.js": "betterVRAMdMarkdownRenderer",
        "/assets/vendor/markdown-it.min.js": "markdown-it 14.3.1",
        "/assets/vendor/purify.min.js": "DOMPurify 3.4.17",
    }
    for path, marker in assets.items():
        with urllib.request.urlopen(base + path, timeout=3) as response:
            source = response.read().decode("utf-8")
            assert response.status == 200
            assert marker in source


def test_static_web_shell_is_public_but_api_still_requires_auth(tmp_path):
    token_file = tmp_path / "api-key"
    token_file.write_text("test-secret\n", encoding="utf-8")
    manager = FakeManager()
    manager.config.api_authentication = True
    manager.config.api_api_key_file = token_file
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api.start()
    try:
        base = f"http://{api.address[0]}:{api.address[1]}"
        with urllib.request.urlopen(base + "/", timeout=3) as response:
            assert response.status == 200
        assert request_json(base + "/v1/status")[0] == 401
    finally:
        api.stop()


def test_config_schema_covers_non_secret_fields_and_marks_runtime_editability(api_server):
    from vramd.core.config import CONFIG_RUNTIME_EDITABLE_FIELDS, VRAMdConfig

    status, payload = request_json(api_server[2] + "/v1/config/schema")

    assert status == 200
    fields = payload["data"]
    names = {field["name"] for field in fields}
    expected = set(VRAMdConfig.model_fields)
    assert names == expected
    assert "api_api_key_file" in names
    assert {field["name"] for field in fields if field["editable"]} == CONFIG_RUNTIME_EDITABLE_FIELDS
    assert all(field["group"] and field["label"] and field["disposition"] for field in fields)
    assert all("default" in field and isinstance(field["constraints"], dict) for field in fields)
    assert all(isinstance(field["persisted"], bool) for field in fields)
    defaults = {field["name"]: field["default"] for field in fields}
    assert defaults["supported_formats"] == ["gguf"]
    assert isinstance(defaults["model_directory"], str)
    assert defaults["llama_fit_params"] is None
    assert defaults["api_api_key_file"] is None
    assert all(field["disposition"] == "session_only" for field in fields if field["editable"])
    assert all(field["disposition"] in {"restart_required", "internal"} for field in fields if not field["editable"])


def test_persistent_config_endpoint_saves_restart_required_overrides(api_server, tmp_path, monkeypatch):
    import json
    import vramd.core.config as config_module

    monkeypatch.setattr(
        config_module,
        "USER_CONFIG_OVERRIDE_FILE",
        tmp_path / "bettervramd" / "config-overrides.json",
    )
    status, payload = request_json(
        api_server[2] + "/v1/config/persist",
        method="POST",
        payload={"settings": {"api_port": 9000, "max_vram_mb": 2400}},
    )

    assert status == 200
    assert payload["restart_required"] is True
    assert payload["data"] == {"api_port": 9000, "max_vram_mb": 2400}
    assert "Restart betterVRAMd" in payload["message"]
    stored = json.loads(config_module.USER_CONFIG_OVERRIDE_FILE.read_text())
    assert stored == {"api_port": 9000, "max_vram_mb": 2400}


def test_persistent_config_endpoint_rejects_runtime_or_internal_fields(api_server, tmp_path, monkeypatch):
    import vramd.core.config as config_module

    path = tmp_path / "config-overrides.json"
    monkeypatch.setattr(config_module, "USER_CONFIG_OVERRIDE_FILE", path)
    status, payload = request_json(
        api_server[2] + "/v1/config/persist",
        method="POST",
        payload={"settings": {"project_root": "/tmp"}},
    )

    assert status == 400
    assert "cannot be persisted" in payload["error"]["message"]
    assert not path.exists()


def test_persistent_config_reset_endpoint_removes_only_selected_overrides(
    api_server, tmp_path, monkeypatch
):
    import json
    import vramd.core.config as config_module

    path = tmp_path / "config-overrides.json"
    monkeypatch.setattr(config_module, "USER_CONFIG_OVERRIDE_FILE", path)
    from vramd.core.config import save_user_config_overrides
    save_user_config_overrides(
        {"api_port": 9000, "max_vram_mb": 2400}, path
    )

    status, payload = request_json(
        api_server[2] + "/v1/config/persist/reset",
        method="POST",
        payload={"settings": ["api_port"]},
    )

    assert status == 200
    assert payload["reset"] == ["api_port"]
    assert payload["data"] == {"max_vram_mb": 2400}
    assert payload["restart_required"] is True
    assert "base TOML values" in payload["message"]
    assert json.loads(path.read_text(encoding="utf-8")) == {"max_vram_mb": 2400}
    _, schema = request_json(api_server[2] + "/v1/config/schema")
    persisted = {field["name"]: field["persisted"] for field in schema["data"]}
    assert persisted["api_port"] is False
    assert persisted["max_vram_mb"] is True


def test_persistent_config_reset_endpoint_rejects_internal_fields(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/config/persist/reset",
        method="POST",
        payload={"settings": ["project_root"]},
    )

    assert status == 400
    assert "cannot be reset" in payload["error"]["message"]


def test_runtime_config_patch_delegates_to_manager(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/config",
        method="PATCH",
        payload={
            "context_size": 4096,
            "gpu_offload": "auto",
            "max_retained_sleeping_workers": 0,
            "estimate_safety_multiplier": 1.0,
        },
    )

    assert status == 200
    assert payload == {
        "data": {"context_size": 4096},
        "scope": "runtime_session",
    }
    assert manager.updated_config == {
        "context_size": 4096,
        "gpu_offload": "auto",
        "max_retained_sleeping_workers": 0,
        "estimate_safety_multiplier": 1.0,
    }


def test_runtime_config_patch_rejects_unknown_settings(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/config",
        method="PATCH",
        payload={"api_port": 9000},
    )

    assert status == 400
    assert "not editable" in payload["error"]["message"]


def test_request_list_is_paginated_newest_first(api_server):
    manager, api, base = api_server
    manager.requests = [
        {"request_id": index, "created_at": float(index)}
        for index in range(1, 6)
    ]

    status, payload = request_json(base + "/v1/requests?limit=2&offset=1")

    assert status == 200
    assert [item["request_id"] for item in payload["data"]] == [4, 3]
    assert payload["pagination"] == {
        "limit": 2, "offset": 1, "total": 5, "has_more": True
    }


def test_request_list_uses_request_id_as_stable_timestamp_tiebreaker(api_server):
    manager, _, base = api_server
    manager.requests = [
        {"request_id": 11, "created_at": 100.0},
        {"request_id": 14, "created_at": 100.0},
        {"request_id": 12, "created_at": 100.0},
        {"request_id": 13, "created_at": 100.0},
    ]

    first_status, first_page = request_json(
        base + "/v1/requests?limit=2&offset=0"
    )
    second_status, second_page = request_json(
        base + "/v1/requests?limit=2&offset=2"
    )

    assert first_status == second_status == 200
    assert [item["request_id"] for item in first_page["data"]] == [14, 13]
    assert [item["request_id"] for item in second_page["data"]] == [12, 11]
    assert first_page["pagination"]["has_more"] is True
    assert second_page["pagination"]["has_more"] is False


@pytest.mark.parametrize(
    "query",
    ["limit=0", "limit=201", "limit=nope", "offset=-1", "limit=1&limit=2"],
)
def test_request_list_rejects_invalid_pagination(api_server, query):
    status, payload = request_json(api_server[2] + "/v1/requests?" + query)

    assert status == 400
    message = payload["error"]["message"]
    assert any(part in message for part in ("integer", "between", "at least", "once"))


def test_model_projector_patch_updates_or_clears_association(api_server):
    manager, api, base = api_server

    status, payload = request_json(
        base + "/v1/models/demo/projector",
        method="PATCH",
        payload={"path": "/models/mmproj-demo.gguf"},
    )
    assert status == 200
    assert payload == {
        "model": "demo",
        "mmproj_path": "/models/mmproj-demo.gguf",
    }
    assert manager.projector_update == ("demo", "/models/mmproj-demo.gguf")

    status, payload = request_json(
        base + "/v1/models/demo/projector",
        method="PATCH",
        payload={"path": None},
    )
    assert status == 200
    assert payload == {"model": "demo", "mmproj_path": None}
    assert manager.projector_update == ("demo", None)


def test_model_projector_patch_requires_path_field(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/models/demo/projector",
        method="PATCH",
        payload={},
    )
    assert status == 400
    assert "'path' field is required" in payload["error"]["message"]


def test_model_projector_patch_rejects_invalid_path_type(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/models/demo/projector",
        method="PATCH",
        payload={"path": 42},
    )
    assert status == 400
    assert "'path'" in payload["error"]["message"]

def test_queue_worker_pool_expands_to_loaded_model_capacity():
    api = BetterVRAMdAPI(FakeManager(), port=0, queue_worker=True)
    api._server = object()

    api._ensure_queue_worker_capacity(3)

    assert api._worker_parallelism == 3
    assert len(api._worker_threads) == 3
    assert api._worker_thread is api._worker_threads[0]

    api._worker_stop.set()
    api._wake_queue_workers()
    for worker in api._worker_threads:
        worker.join(timeout=2)
    assert all(not worker.is_alive() for worker in api._worker_threads)


def test_queue_worker_clears_error_after_successful_empty_poll():
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    api._worker_last_error = "previous worker failure"
    api._worker_last_error_code = "queue_worker_execution_failed"
    api._worker_last_error_at = 123.0

    def empty_poll(**_callbacks):
        api._worker_stop.set()
        manager.executed.set()
        return None

    manager.execute_next = empty_poll
    api._queue_wakeup.set()
    worker = threading.Thread(target=api._run_queue_worker, daemon=True)
    worker.start()
    try:
        assert manager.executed.wait(timeout=2)
        worker.join(timeout=2)
    finally:
        api._worker_stop.set()
        api._queue_wakeup.set()
        worker.join(timeout=2)

    assert not worker.is_alive()
    assert api._worker_last_error is None
    assert api._worker_last_error_code is None
    assert api._worker_last_error_at is None


def test_api_stop_waits_for_active_handlers_before_stopping_queue_worker():
    manager = FakeManager()
    entered = threading.Event()
    release = threading.Event()
    response = {}

    def blocked_status():
        entered.set()
        assert release.wait(timeout=5)
        return manager.status

    manager.get_status = blocked_status
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    api.start()
    base = f"http://{api.address[0]}:{api.address[1]}"

    request_thread = threading.Thread(
        target=lambda: response.setdefault(
            "result", request_json(base + "/v1/status")
        )
    )
    request_thread.start()
    try:
        assert entered.wait(timeout=2)

        stop_thread = threading.Thread(target=api.stop)
        stop_thread.start()
        with api._request_condition:
            assert api._request_condition.wait_for(
                lambda: api._stopping, timeout=2
            )

        # The HTTP listener has been shut down, but the active handler still
        # owns the request. The queue worker must remain available until it
        # has finished.
        assert stop_thread.is_alive()
        assert not api._worker_stop.is_set()
    finally:
        release.set()

    request_thread.join(timeout=3)
    stop_thread.join(timeout=3)

    assert not request_thread.is_alive()
    assert not stop_thread.is_alive()
    assert response["result"] == (200, manager.status)
    assert api._active_requests == 0
    assert api._worker_thread is None


def test_api_stop_retains_live_queue_worker_and_prevents_duplicate_start():
    class StuckThread:
        def __init__(self):
            self.alive = True
            self.join_called = False

        def is_alive(self):
            return self.alive

        def join(self, timeout=None):
            self.join_called = True

    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    stuck_worker = StuckThread()
    api._worker_thread = stuck_worker

    api.stop()

    assert stuck_worker.join_called
    assert api._worker_thread is stuck_worker
    with pytest.raises(RuntimeError, match="still stopping"):
        api.start()

    stuck_worker.alive = False
    api.start()
    try:
        assert api.address is not None
        assert api._worker_thread is not stuck_worker
    finally:
        api.stop()



def test_api_start_waits_for_an_in_progress_stop_then_restarts(monkeypatch):
    manager = FakeManager()
    entered = threading.Event()
    release = threading.Event()
    request_result = {}
    manager.get_status = lambda: (
        entered.set(),
        release.wait(timeout=5),
        manager.status,
    )[-1]

    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    # This test covers lifecycle-lock serialization, not the independent
    # Installation Manager recovery and conversation-reconciliation work
    # performed during a normal application startup. Keep those startup
    # operations out of the concurrency timing window.
    monkeypatch.setattr(api, "_recover_installation_manager_state", lambda: None)
    monkeypatch.setattr(api, "_reconcile_conversation_turns", lambda: None)
    monkeypatch.setattr(api, "start_auto_start_tools", lambda: None)
    api.start()
    base = f"http://{api.address[0]}:{api.address[1]}"
    request_thread = threading.Thread(
        target=lambda: request_result.setdefault(
            "result", request_json(base + "/v1/status")
        )
    )
    request_thread.start()
    assert entered.wait(timeout=2)

    stop_thread = threading.Thread(target=api.stop)
    stop_thread.start()
    with api._request_condition:
        assert api._request_condition.wait_for(
            lambda: api._stopping, timeout=2
        )

    start_finished = threading.Event()
    start_thread = threading.Thread(
        target=lambda: (api.start(), start_finished.set())
    )
    start_thread.start()
    try:
        # A concurrent restart must wait for stop() to release ownership of
        # the previous listener and queue worker.
        assert not start_finished.wait(timeout=0.1)
    finally:
        release.set()

    request_thread.join(timeout=3)
    stop_thread.join(timeout=3)
    # Allow time for the serialized listener and queue-worker restart,
    # without including unrelated application recovery work in this test.
    assert start_finished.wait(timeout=10)
    start_thread.join(timeout=1)

    assert not request_thread.is_alive()
    assert not stop_thread.is_alive()
    assert not start_thread.is_alive()
    assert request_result["result"] == (200, manager.status)
    assert start_finished.is_set()
    assert api.address is not None
    assert api._thread is not None and api._thread.is_alive()
    assert api._worker_thread is not None and api._worker_thread.is_alive()
    api.stop()


def test_queue_worker_diagnostics_are_read_as_one_locked_snapshot():
    api = BetterVRAMdAPI(FakeManager(), port=0, queue_worker=False)
    entered = threading.Event()
    result = {}

    def read_diagnostics():
        result["value"] = api._queue_worker_diagnostics()
        entered.set()

    with api._worker_state_lock:
        api._worker_last_error = "worker failed"
        api._worker_last_error_code = "queue_worker_execution_failed"
        api._worker_last_error_at = 123.0
        reader = threading.Thread(target=read_diagnostics)
        reader.start()
        assert not entered.wait(timeout=0.1)

    reader.join(timeout=2)
    assert not reader.is_alive()
    assert result["value"] == ("worker failed", "queue_worker_execution_failed", 123.0)


def test_api_rejects_new_requests_after_shutdown_admission_closes(api_server):
    manager, api, base = api_server
    with api._request_condition:
        api._stopping = True

    status, payload = request_json(base + "/v1/status")

    assert status == 503
    assert "shutting down" in payload["error"]["message"]
    assert api._active_requests == 0


def test_stalled_request_body_times_out_and_does_not_block_shutdown(api_server, monkeypatch):
    _, api, _ = api_server
    monkeypatch.setattr(type(api._server), "client_timeout_seconds", 1.0)
    host, port = api.address
    client = socket.create_connection((host, port), timeout=2)
    client.settimeout(2)
    client.sendall(
        b"POST /v1/requests HTTP/1.1\r\n"
        b"Host: localhost\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: 100\r\n"
        b"Connection: close\r\n\r\n"
        b"{"
    )
    poll_interval = threading.Event()
    for _ in range(50):
        if api._active_requests == 1:
            break
        poll_interval.wait(0.01)
    assert api._active_requests == 1
    stopper = threading.Thread(target=api.stop)
    stopper.start()
    stopper.join(timeout=2)
    assert not stopper.is_alive(), "stalled client prevented graceful API shutdown"
    try:
        response = client.recv(4096)
        assert b"408 Request Timeout" in response
        assert b"Timed out while reading request body." in response
    finally:
        client.close()

    with api._request_condition:
        assert api._request_condition.wait_for(
            lambda: api._active_requests == 0, timeout=2
        )


@pytest.mark.parametrize(
    ("framing_headers", "expected_status"),
    [
        (b"Content-Length: 1\r\nContent-Length: 1\r\n", 400),
        (b"Transfer-Encoding: chunked\r\n", 501),
    ],
)
def test_api_rejects_ambiguous_or_unsupported_request_framing(
    api_server, framing_headers, expected_status
):
    _, api, _ = api_server
    host, port = api.address
    client = socket.create_connection((host, port), timeout=2)
    client.settimeout(2)
    client.sendall(
        b"POST /v1/requests HTTP/1.1\r\n"
        b"Host: localhost\r\n"
        b"Content-Type: application/json\r\n"
        + framing_headers
        + b"Connection: close\r\n\r\n"
    )
    try:
        response = bytearray()
        while chunk := client.recv(4096):
            response.extend(chunk)
    finally:
        client.close()

    assert re.match(
        rb"HTTP/1\.[01] " + str(expected_status).encode("ascii") + rb" ",
        bytes(response),
    )
    with api._request_condition:
        assert api._request_condition.wait_for(
            lambda: api._active_requests == 0, timeout=2
        )


def test_client_disconnect_during_handler_does_not_leak_active_request(api_server):
    manager, api, _ = api_server
    entered = threading.Event()
    release = threading.Event()

    def blocked_status():
        entered.set()
        assert release.wait(timeout=3)
        return manager.status

    manager.get_status = blocked_status
    host, port = api.address
    client = socket.create_connection((host, port), timeout=2)
    client.sendall(
        b"GET /v1/status HTTP/1.1\r\n"
        b"Host: localhost\r\n"
        b"Connection: close\r\n\r\n"
    )
    try:
        assert entered.wait(timeout=2)
        client.close()
        release.set()
        with api._request_condition:
            assert api._request_condition.wait_for(
                lambda: api._active_requests == 0, timeout=2
            )
    finally:
        release.set()
        client.close()


PNG_1X1_BASE64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
)


def test_non_streaming_chat_accepts_bounded_image_data_url(api_server):
    manager, _, base = api_server
    status, payload = request_json(
        base + "/v1/chat/completions",
        method="POST",
        payload={
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": "Describe this image."},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/png;base64," + PNG_1X1_BASE64,
                            "detail": "auto",
                        },
                    },
                    {"type": "text", "text": "Keep it brief."},
                ],
            }],
        },
    )

    assert status == 200
    parts = manager.run_calls[0]["messages"][0]["content"]
    assert [part["type"] for part in parts] == ["text", "image_file", "text"]
    image = parts[1]
    assert image["mime_type"] == "image/png"
    assert image["size_bytes"] == 68
    assert len(image["sha256"]) == 64
    assert not Path(image["path"]).exists()
    assert "base64" not in repr(manager.run_calls[0]["messages"])


@pytest.mark.parametrize(
    ("url", "error_fragment"),
    [
        ("https://example.com/image.png", "remote image URLs are disabled"),
        ("data:image/png;base64,%%%not-base64%%%", "invalid base64"),
        (
            "data:image/jpeg;base64," + PNG_1X1_BASE64,
            "declares image/jpeg but contains image/png",
        ),
    ],
)
def test_non_streaming_chat_rejects_unsafe_image_data_urls(
    api_server, url, error_fragment
):
    status, payload = request_json(
        api_server[2] + "/v1/chat/completions",
        method="POST",
        payload={
            "messages": [{
                "role": "user",
                "content": [{
                    "type": "image_url",
                    "image_url": {"url": url},
                }],
            }],
        },
    )
    assert status == 400
    assert error_fragment in payload["error"]["message"]
    assert api_server[0].run_calls == []


def test_streaming_chat_accepts_and_stages_image_input(api_server):
    manager, _, base = api_server
    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps({
            "stream": True,
            "messages": [{
                "role": "user",
                "content": [{
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/png;base64," + PNG_1X1_BASE64,
                    },
                }],
            }],
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )

    with urllib.request.urlopen(request, timeout=5) as response:
        body = response.read().decode("utf-8")

    assert "data: [DONE]" in body
    image = manager.run_calls[0]["messages"][0]["content"][0]
    assert image["type"] == "image_file"
    assert image["mime_type"] == "image/png"
    assert not Path(image["path"]).exists()


def test_image_detail_must_be_a_supported_string(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/chat/completions",
        method="POST",
        payload={
            "messages": [{
                "role": "user",
                "content": [{
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/png;base64," + PNG_1X1_BASE64,
                        "detail": ["auto"],
                    },
                }],
            }],
        },
    )
    assert status == 400
    assert "valid image_url object" in payload["error"]["message"]
    assert api_server[0].run_calls == []



def test_sse_disconnect_cancellation_is_scoped_to_its_request_id(api_server):
    manager, _, _ = api_server
    entered = threading.Event()
    release = threading.Event()
    cancelled = threading.Event()

    def blocked_run(**kwargs):
        manager.run_calls.append(kwargs)
        entered.set()
        # Simulate the manager waiting for its operation lock before it can
        # report the request ID to the SSE handler.
        assert release.wait(timeout=3)
        kwargs["on_request_started"](7)
        kwargs["on_event"]("content", "late token")
        return InferenceResult(
            text="late token",
            prompt_tokens=1,
            completion_tokens=1,
            finish_reason="stop",
        )

    def cancel_request(request_id):
        manager.cancelled = request_id
        cancelled.set()
        return "requested"

    def cancel_active_request():
        raise AssertionError("SSE disconnect must not use global cancellation")

    manager.run = blocked_run
    manager.cancel_request = cancel_request
    manager.cancel_active_request = cancel_active_request

    host, port = api_server[1].address
    client = socket.create_connection((host, port), timeout=2)
    client.settimeout(2)
    body = json.dumps({
        "messages": [{"role": "user", "content": "Hello"}],
        "stream": True,
    }).encode("utf-8")
    client.sendall(
        b"POST /v1/chat/completions HTTP/1.1\r\n"
        b"Host: localhost\r\n"
        b"Content-Type: application/json\r\n"
        + f"Content-Length: {len(body)}\r\n".encode("ascii")
        + b"Connection: close\r\n\r\n"
        + body
    )

    headers = bytearray()
    try:
        while b"\r\n\r\n" not in headers:
            headers.extend(client.recv(4096))
        assert b"200 OK" in headers
        assert entered.wait(timeout=2)
        client.shutdown(socket.SHUT_RDWR)
        client.close()
        release.set()
        assert cancelled.wait(timeout=2), "disconnect did not request cancellation"
    finally:
        release.set()
        client.close()

    assert manager.cancelled == 7



def test_chat_completion_sse_keeps_reasoning_and_answer_deltas_separate(api_server):
    manager, _, base_url = api_server

    def stream_run(**kwargs):
        manager.run_calls.append(kwargs)
        kwargs["on_event"]("thinking", "model reasoning")
        kwargs["on_event"]("content", "final answer")
        return InferenceResult(
            text="final answer",
            reasoning_text="model reasoning",
            finish_reason="stop",
        )

    manager.run = stream_run
    request = urllib.request.Request(
        base_url + "/v1/chat/completions",
        data=json.dumps({
            "messages": [{"role": "user", "content": "Question"}],
            "thinking": True,
            "stream": True,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        body = response.read().decode("utf-8")

    events = [
        json.loads(line[6:])
        for line in body.splitlines()
        if line.startswith("data: {")
    ]
    deltas = [
        choice["delta"]
        for event in events
        for choice in event.get("choices", [])
        if choice.get("delta")
    ]
    assert {"reasoning_content": "model reasoning"} in deltas
    assert {"content": "final answer"} in deltas
    assert manager.run_calls[0]["thinking"] is True


def test_model_discovery_endpoint_lists_candidates_without_registering(api_server):
    manager, _, base = api_server

    status, payload = request_json(
        base + "/v1/models/discover?directory=%2Ftmp%2Fmodel%20files"
    )

    assert status == 200
    assert payload["data"][0]["filename"] == "demo.gguf"
    assert manager.discovered_directory == "/tmp/model files"
    assert manager.registered_models == []


def test_projector_file_browser_endpoint_lists_gguf_and_folders(api_server):
    manager, _, base = api_server

    status, payload = request_json(
        base + "/v1/models/demo/projector-files?directory=%2Fmodels%2Fprojectors"
    )

    assert status == 200
    assert payload["data"]["files"] == [
        {"name": "mmproj-demo.gguf", "path": "/models/mmproj-demo.gguf"}
    ]
    assert payload["data"]["directories"] == [
        {"name": "nested", "path": "/models/nested"}
    ]
    assert manager.projector_browser_model == "demo"
    assert manager.projector_browser_directory == "/models/projectors"


def test_projector_file_browser_endpoint_rejects_multiple_directory_values(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/models/demo/projector-files?directory=%2Fone&directory=%2Ftwo"
    )

    assert status == 400
    assert "at most one" in payload["error"]["message"]


def test_model_discovery_endpoint_rejects_multiple_directory_values(api_server):
    status, payload = request_json(
        api_server[2] + "/v1/models/discover?directory=%2Fone&directory=%2Ftwo"
    )

    assert status == 400
    assert "at most one" in payload["error"]["message"]



def test_manager_operation_errors_include_domain_specific_codes(api_server):
    manager, _, base = api_server

    def fail_discovery(directory=None):
        raise RuntimeError("discovery backend unavailable")

    manager.discover_models = fail_discovery
    status, payload = request_json(base + "/v1/models/discover")
    assert status == 409
    assert payload["error"]["code"] == "model_discovery_failed"
    assert payload["error"]["message"] == "discovery backend unavailable"


def test_model_registration_errors_include_domain_specific_codes(api_server):
    manager, _, base = api_server

    def fail_registration(path, mmproj_path=None):
        raise FileNotFoundError("model file does not exist")

    manager.register_model = fail_registration
    status, payload = request_json(
        base + "/v1/models",
        method="POST",
        payload={"path": "/models/missing.gguf"},
    )
    assert status == 404
    assert payload["error"]["code"] == "model_registration_failed"
    assert payload["error"]["message"] == "model file does not exist"


def test_model_loading_errors_include_domain_specific_codes(api_server):
    manager, _, base = api_server

    def fail_load(name=None, gpu=None, force=False, progress_callback=None):
        if callable(progress_callback):
            progress_callback("loading_model", "Waiting for model readiness.")
        raise RuntimeError("worker failed to start")

    manager.load_model = fail_load
    status, payload = request_json(
        base + "/v1/models/load",
        method="POST",
        payload={"name": "demo"},
    )
    assert status == 409
    assert payload["error"]["code"] == "model_load_failed"
    assert payload["error"]["message"] == "worker failed to start"
    progress_status, progress_payload = request_json(base + "/v1/models/load/status")
    assert progress_status == 200
    assert progress_payload["data"]["status"] == "failed"
    assert progress_payload["data"]["stage"] == "failed"
    assert progress_payload["data"]["error"]["code"] == "model_load_failed"



@pytest.mark.parametrize(
    ("route", "manager_method", "error_code"),
    [
        ("/v1/resources", "get_resource_status", "resource_monitoring_failed"),
        ("/v1/resource-budget", "get_resource_budget", "resource_budget_calculation_failed"),
        ("/v1/queue", "get_queue_status", "scheduler_status_failed"),
        ("/v1/status", "get_status", "manager_status_failed"),
    ],
)
def test_operational_status_errors_include_domain_specific_codes(
    api_server, route, manager_method, error_code
):
    manager, _, base = api_server

    def fail():
        raise RuntimeError("simulated operational failure")

    setattr(manager, manager_method, fail)
    status, payload = request_json(base + route)

    assert status == 500
    assert payload["error"]["code"] == error_code
    assert payload["error"]["message"] == (
        "The operation failed. Check the application logs."
    )


@pytest.mark.parametrize(
    ("route", "manager_method", "error"),
    [
        ("/v1/resources", "get_resource_status", ValueError("invalid telemetry")),
        ("/v1/resource-budget", "get_resource_budget", KeyError("available_ram_mb")),
        ("/v1/queue", "get_queue_status", TypeError("invalid scheduler snapshot")),
        ("/v1/status", "get_status", KeyError("manager_state")),
    ],
)
def test_operational_snapshot_faults_are_internal_errors(
    api_server, route, manager_method, error
):
    manager, _, base = api_server

    def fail():
        raise error

    setattr(manager, manager_method, fail)
    status, payload = request_json(base + route)

    assert status == 500
    assert payload["error"]["code"] == {
        "/v1/resources": "resource_monitoring_failed",
        "/v1/resource-budget": "resource_budget_calculation_failed",
        "/v1/queue": "scheduler_status_failed",
        "/v1/status": "manager_status_failed",
    }[route]
    assert payload["error"]["message"] == (
        "The operation failed. Check the application logs."
    )



def test_reasoning_only_length_stream_is_marked_incomplete(api_server):
    manager, _, base_url = api_server

    def stream_run(**kwargs):
        manager.run_calls.append(kwargs)
        kwargs["on_event"]("thinking", "unfinished reasoning")
        return InferenceResult(
            text="",
            reasoning_text="unfinished reasoning",
            finish_reason="length",
        )

    manager.run = stream_run
    request = urllib.request.Request(
        base_url + "/v1/chat/completions",
        data=json.dumps({
            "messages": [{"role": "user", "content": "Question"}],
            "thinking": True,
            "stream": True,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        body = response.read().decode("utf-8")

    events = [
        json.loads(line[6:])
        for line in body.splitlines()
        if line.startswith("data: {")
    ]
    assert any(
        choice.get("delta", {}).get("incomplete") is True
        for event in events
        for choice in event.get("choices", [])
    )


def test_reasoning_only_non_stream_response_is_marked_incomplete(api_server):
    manager, _, base_url = api_server
    manager.run = lambda **kwargs: InferenceResult(
        text="",
        reasoning_text="unfinished reasoning",
        finish_reason="length",
    )

    status, payload = request_json(
        base_url + "/v1/chat/completions",
        method="POST",
        payload={
            "messages": [{"role": "user", "content": "Question"}],
            "thinking": True,
            "stream": False,
        },
    )

    assert status == 200
    message = payload["choices"][0]["message"]
    assert message["content"] == ""
    assert message["incomplete"] is True
    assert message["incomplete_reason"] == "no_final_answer"


def test_reasoning_only_persistent_turn_is_saved_as_incomplete(api_server):
    _, api, _ = api_server
    saved = []

    class Database:
        def append_message(self, *args, **kwargs):
            saved.append((args, kwargs))

    api._finish_persistent_conversation_turn(
        {
            "database": Database(),
            "request_id": 12,
            "user_message": {"conversation_id": "conversation"},
            "client_message_id": "client-turn",
        },
        status="completed",
        result=InferenceResult(
            text="",
            reasoning_text="unfinished reasoning",
            finish_reason="length",
        ),
    )

    assert saved[0][0][1] == "assistant"
    assert saved[0][0][2]["status"] == "incomplete"
    assert "reasoning_content" not in saved[0][0][2]


def test_streaming_chat_submits_to_scheduler_and_relays_worker_events():
    class QueuedStreamingManager(FakeManager):
        def __init__(self):
            super().__init__()
            self.pending = []
            self.pending_lock = threading.Lock()
            self.submitted_priority = None
            self.image_path = None

        def submit_request(self, model_name, prompt=None, *, on_submitted=None, **kwargs):
            image_parts = kwargs["messages"][0]["content"]
            self.image_path = next(
                part["path"] for part in image_parts if part.get("type") == "image_file"
            )
            assert Path(self.image_path).exists()
            request = SimpleNamespace(
                request_id=41,
                model_name=model_name,
                status=RequestStatus.QUEUED,
                **kwargs,
            )
            self.submitted_priority = kwargs.pop("priority", None)
            with self.pending_lock:
                self.pending.append(request)
            if callable(on_submitted):
                on_submitted(request)
            return request

        def execute_next(self, *, on_token=None, on_event=None, on_request_started=None, prepare_request=None):
            with self.pending_lock:
                request = self.pending.pop(0) if self.pending else None
            if request is None:
                return None
            assert Path(self.image_path).exists()
            if callable(on_request_started):
                on_request_started(request.request_id)
            if callable(prepare_request):
                prepare_request(request)
            if callable(on_event):
                on_event("thinking", "model reasoning")
                on_event("content", "queued answer")
            result = InferenceResult(
                text="queued answer",
                reasoning_text="model reasoning",
                prompt_tokens=3,
                completion_tokens=2,
                finish_reason="stop",
            )
            return SimpleNamespace(
                request_id=request.request_id,
                model_name=request.model_name,
                status=RequestStatus.COMPLETED,
                result=result,
                error=None,
            )

    manager = QueuedStreamingManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    api.start()
    host, port = api.address
    request = urllib.request.Request(
        f"http://{host}:{port}/v1/chat/completions",
        data=json.dumps({
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": "Question"},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/png;base64," + PNG_1X1_BASE64,
                        },
                    },
                ],
            }],
            "thinking": True,
            "priority": 1,
            "stream": True,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            body = response.read().decode("utf-8")
        generation_after_response = api._queue_generation
    finally:
        api.stop()

    events = [
        json.loads(line[6:])
        for line in body.splitlines()
        if line.startswith("data: {")
    ]
    deltas = [
        choice["delta"]
        for event in events
        for choice in event.get("choices", [])
        if choice.get("delta")
    ]
    assert {"reasoning_content": "model reasoning"} in deltas
    assert {"content": "queued answer"} in deltas
    assert any(
        event.get("object") == "bettervramd.request"
        and event.get("type") == "submitted"
        and event.get("request_id") == "41"
        for event in events
    )
    assert any(
        event.get("object") == "bettervramd.request"
        and event.get("type") == "started"
        and event.get("request_id") == "41"
        for event in events
    )
    assert manager.submitted_priority == 1
    assert generation_after_response > 0
    assert manager.run_calls == []
    assert not Path(manager.image_path).exists()



def test_default_stream_context_selects_full_history_through_current_turn():
    messages = [
        {"role": "user", "client_message_id": "first"},
        {"role": "assistant", "content": "First answer"},
        {"role": "user", "client_message_id": "second"},
        {"role": "assistant", "content": "Second answer"},
        {"role": "user", "client_message_id": "current"},
        {"role": "user", "client_message_id": "later"},
    ]

    assert _conversation_context_client_message_ids(messages, "current") == [
        "first", "second", "current",
    ]


def test_default_stream_context_appends_current_turn_before_it_is_persisted():
    messages = [
        {"role": "user", "client_message_id": "first"},
        {"role": "assistant", "content": "First answer"},
    ]

    assert _conversation_context_client_message_ids(messages, "current") == [
        "first", "current",
    ]


def test_queued_conversation_context_is_refreshed_from_database_before_execution(
    tmp_path,
):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Queued context")
    first = database.append_message(
        conversation["id"], "user", "First prompt", client_message_id="client-first"
    )
    database.link_message_to_request(conversation["id"], first["id"], 51)
    current = database.append_message(
        conversation["id"], "user", "Current prompt", client_message_id="client-current"
    )
    database.link_message_to_request(conversation["id"], current["id"], 52)
    database.append_assistant_response(
        conversation["id"], "First answer", request_id=51
    )

    config = SimpleNamespace(
        api_host="127.0.0.1",
        api_port=0,
        api_authentication=False,
        api_api_key_file=None,
    )
    manager = SimpleNamespace(
        config=config,
        conversation_database=database,
        attachment_store=object(),
        library_store=None,
    )
    api = BetterVRAMdAPI(manager, config, queue_worker=False)
    request = SimpleNamespace(
        request_id=52,
        messages=(("system", "Keep answers concise"), ("user", "stale snapshot")),
        structured_messages=(
            {"role": "system", "content": "Keep answers concise"},
            {"role": "user", "content": "stale snapshot"},
        ),
        native_model_turn=True,
    )
    api._queued_conversation_contexts[52] = {
        "conversation_id": conversation["id"],
        "current_client_message_id": "client-current",
        "client_message_ids": ["client-first", "client-current"],
        "tool_protocol_messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": "transient-call"}],
            },
            {
                "role": "tool",
                "tool_call_id": "transient-call",
                "content": "transient result",
            },
        ],
    }

    api._prepare_queued_conversation_context(request)

    assert request.messages == (
        ("system", "Keep answers concise"),
        ("user", "First prompt"),
        ("assistant", "First answer"),
        ("user", "Current prompt"),
        ("assistant", None),
        ("tool", "transient result"),
    )
    assert request.structured_messages == (
        {"role": "system", "content": "Keep answers concise"},
        {"role": "user", "content": "First prompt"},
        {"role": "assistant", "content": "First answer"},
        {"role": "user", "content": "Current prompt"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "transient-call"}]},
        {"role": "tool", "tool_call_id": "transient-call", "content": "transient result"},
    )
    assert request.conversation_id == conversation["id"]
    assert request.context_source["schema_version"] == 1
    assert [item["message_id"] for item in request.context_source["messages"]] == [
        first["id"], database.get_conversation(conversation["id"])["messages"][1]["id"], current["id"]
    ]
    assert request.context_source["messages"][-1]["selection_kind"] == "current_user"
    assert request.context_source["dependencies"] == []
    assert 52 in api._queued_conversation_contexts
    assert api._queued_conversation_contexts[52]["current_client_message_id"] == "client-current"




def test_streamed_chat_context_is_refreshed_before_worker_submission(tmp_path):
    database = ConversationDatabase(tmp_path / "streamed-context.sqlite3")
    conversation = database.create_conversation("Streamed context")
    first = database.append_message(
        conversation["id"], "user", "First prompt", client_message_id="stream-first"
    )
    database.link_message_to_request(conversation["id"], first["id"], 61)
    current = database.append_message(
        conversation["id"], "user", "Current prompt", client_message_id="stream-current"
    )
    database.link_message_to_request(conversation["id"], current["id"], 62)
    tool_protocol = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "stream-call-61",
                "type": "function",
                "function": {
                    "name": "tool_previous",
                    "arguments": '{"message":"previous"}',
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "stream-call-61",
            "content": '{"message":"previous"}',
        },
    ]
    database.append_assistant_response(
        conversation["id"], "First answer", request_id=61,
        tool_protocol=tool_protocol,
    )

    config = SimpleNamespace(
        api_host="127.0.0.1",
        api_port=0,
        api_authentication=False,
        api_api_key_file=None,
    )
    manager = SimpleNamespace(
        config=config,
        conversation_database=database,
        attachment_store=object(),
        library_store=None,
    )
    api = BetterVRAMdAPI(manager, config, queue_worker=False)
    context = {
        "conversation_id": conversation["id"],
        "current_client_message_id": "stream-current",
        "client_message_ids": ["stream-first", "stream-current"],
    }

    messages = api._refresh_streamed_conversation_messages(
        [
            {"role": "system", "content": "Keep answers concise"},
            {"role": "user", "content": "stale frontend snapshot"},
        ],
        context,
    )

    assert messages == [
        {"role": "system", "content": "Keep answers concise"},
        {"role": "user", "content": "First prompt"},
        tool_protocol[0],
        tool_protocol[1],
        {"role": "assistant", "content": "First answer"},
        {"role": "user", "content": "Current prompt"},
    ]
    assert not api._queued_conversation_contexts


def test_native_tool_protocol_is_persisted_with_the_assistant_response(tmp_path):
    database = ConversationDatabase(tmp_path / "native-tool-protocol.sqlite3")
    conversation = database.create_conversation("Native Tool protocol")
    user = database.append_message(
        conversation["id"], "user", "Call Echo", client_message_id="native-tool-turn"
    )
    database.link_message_to_request(conversation["id"], user["id"], 81)

    config = SimpleNamespace(
        api_host="127.0.0.1",
        api_port=0,
        api_authentication=False,
        api_api_key_file=None,
    )
    manager = SimpleNamespace(
        config=config,
        conversation_database=database,
    )
    api = BetterVRAMdAPI(manager, config, queue_worker=False)
    api._queued_conversation_contexts[81] = {
        "completed_tool_protocol_messages": [],
        "pending_native_tool_protocol_calls": {},
    }
    api._record_native_tool_protocol_call(
        81,
        InferenceToolCall(
            id="native-call-81",
            name="tool_ephemeral_name",
            arguments={"message": "hello"},
        ),
        '{"message":"hello"}',
    )

    api._persist_conversation_request(SimpleNamespace(
        request_id=81,
        status="completed",
        result=InferenceResult(text="Echo returned hello."),
        error=None,
    ))

    saved = database.get_conversation(conversation["id"])["messages"][1]
    assert saved["content"] == "Echo returned hello."
    assert [item["role"] for item in saved["tool_protocol"]] == ["assistant", "tool"]
    assert saved["tool_protocol"][0]["tool_calls"][0]["id"] == "native-call-81"
    assert saved["tool_protocol"][1]["tool_call_id"] == "native-call-81"


def test_approved_native_tool_result_completes_saved_protocol_pair(tmp_path):
    config = SimpleNamespace(
        api_host="127.0.0.1",
        api_port=0,
        api_authentication=False,
        api_api_key_file=None,
    )
    manager = SimpleNamespace(config=config)
    api = BetterVRAMdAPI(manager, config, queue_worker=False)
    event_id = "a" * 32
    api._queued_conversation_contexts[82] = {
        "completed_tool_protocol_messages": [],
        "pending_native_tool_protocol_calls": {
            event_id: {
                "id": "approved-call-82",
                "name": "tool_ephemeral_name",
                "arguments": {"message": "approved"},
            },
        },
    }

    api._complete_pending_native_tool_protocol_call(
        {"request_id": "82"},
        event_id,
        '{"message":"approved"}',
    )

    protocol = api._queued_conversation_contexts[82]["completed_tool_protocol_messages"]
    assert [item["role"] for item in protocol] == ["assistant", "tool"]
    assert protocol[0]["tool_calls"][0]["id"] == "approved-call-82"
    assert protocol[1] == {
        "role": "tool",
        "tool_call_id": "approved-call-82",
        "content": '{"message":"approved"}',
    }
    assert not api._queued_conversation_contexts[82]["pending_native_tool_protocol_calls"]


def test_saved_context_summary_api_returns_only_read_only_summary_fields(
    api_server, tmp_path, monkeypatch
):
    manager, _, base = api_server
    database = ConversationDatabase(tmp_path / "conversation-summary.sqlite3")
    manager.conversation_database = database
    conversation = database.create_conversation("Summary inspection")

    status, empty = request_json(
        base + f"/v1/conversations/{conversation['id']}/summary"
    )
    assert status == 200
    assert empty["data"] is None

    saved = {
        "artifact": {
            "summary": "The project has two archive locations.",
            "key_facts": ["Archive A is in Faro.", "Archive B is in Porto."],
            "uncertainties": ["The review owner is unconfirmed."],
            "source_identity": {"private": "must not be exposed"},
        },
        "source_manifest": {"private": "must not be exposed"},
        "timeline_generation": 3,
        "coverage_message_count": 4,
        "coverage_end_position": 8,
        "created_at": 100.0,
        "updated_at": 110.0,
    }
    original_get_context_summary = database.get_context_summary
    monkeypatch.setattr(
        database,
        "get_context_summary",
        lambda conversation_id: (
            saved if conversation_id == conversation["id"]
            else original_get_context_summary(conversation_id)
        ),
    )

    status, response = request_json(
        base + f"/v1/conversations/{conversation['id']}/summary"
    )
    assert status == 200
    assert response["data"] == {
        "summary": "The project has two archive locations.",
        "key_facts": ["Archive A is in Faro.", "Archive B is in Porto."],
        "uncertainties": ["The review owner is unconfirmed."],
        "covered_message_count": 4,
        "usage": None,
        "created_at": 100.0,
        "updated_at": 110.0,
    }
    assert "source_manifest" not in response["data"]
    assert "source_identity" not in response["data"]

    status, missing = request_json(
        base + "/v1/conversations/missing-summary/summary"
    )
    assert status == 404
    assert missing["error"]["message"] == "Conversation not found."


def test_conversation_pin_patch_is_durable_and_validates(api_server, tmp_path):
    manager, api, base = api_server
    database_file = tmp_path / "conversations.sqlite3"
    manager.conversation_database = ConversationDatabase(database_file)
    conversation = manager.conversation_database.create_conversation("Pin me")

    status, pinned = request_json(
        base + "/v1/conversations/" + conversation["id"],
        method="PATCH",
        payload={"pinned": True},
    )
    assert status == 200
    assert pinned["data"]["pinned"] is True

    status, listing = request_json(base + "/v1/conversations")
    assert status == 200
    assert listing["data"][0]["id"] == conversation["id"]
    assert listing["data"][0]["pinned"] is True

    status, unpinned = request_json(
        base + "/v1/conversations/" + conversation["id"],
        method="PATCH",
        payload={"pinned": False},
    )
    assert status == 200
    assert unpinned["data"]["pinned"] is False

    status, invalid = request_json(
        base + "/v1/conversations/" + conversation["id"],
        method="PATCH",
        payload={"pinned": "yes"},
    )
    assert status == 400



def test_conversation_activity_snapshot_groups_pending_requests_by_conversation(
    api_server, tmp_path
):
    manager, _, base = api_server
    database = ConversationDatabase(tmp_path / "conversation-activity.sqlite3")
    manager.conversation_database = database
    working_chat = database.create_conversation("Working chat")
    queued_chat = database.create_conversation("Queued chat")
    terminal_chat = database.create_conversation("Terminal chat")

    database.append_message(
        working_chat["id"], "user", "First prompt", request_id=101
    )
    database.append_message(
        working_chat["id"], "user", "Second prompt", request_id=102
    )
    database.append_message(
        queued_chat["id"], "user", "Waiting prompt", request_id=103
    )
    database.append_message(
        terminal_chat["id"], "user", "Finished prompt", request_id=104
    )

    manager.requests = [
        InferenceRequest(101, "demo", status=RequestStatus.RUNNING),
        InferenceRequest(102, "demo", status=RequestStatus.QUEUED),
        InferenceRequest(103, "demo", status=RequestStatus.QUEUED),
        InferenceRequest(104, "demo", status=RequestStatus.COMPLETED),
    ]

    status, payload = request_json(base + "/v1/conversations/activity")

    assert status == 200
    assert payload["data"] == {
        working_chat["id"]: {"queued": 1, "running": 1, "status": "working"},
        queued_chat["id"]: {"queued": 1, "running": 0, "status": "queued"},
    }


def test_sidebar_activity_indicators_are_accessible_and_respect_reduced_motion():
    root = Path(__file__).resolve().parents[1]
    script = (root / "vramd" / "web" / "app.js").read_text(encoding="utf-8")
    styles = (root / "vramd" / "web" / "style.css").read_text(encoding="utf-8")

    assert 'api("/v1/conversations/activity")' in script
    assert 'activity?.running > 0' in script
    assert 'activity?.queued > 0 ? "queued" : null' in script
    assert 'setAttribute("aria-label", activityLabel)' in script
    assert 'sidebar-activity-indicator is-' in script
    assert '@media (prefers-reduced-motion: reduce)' in styles
    assert '.sidebar-activity-indicator.is-working .ui-icon { animation: none; }' in styles


def test_message_summary_catalog_includes_tool_call_json_before_result(api_server):
    manager, _, base = api_server
    conversation = manager.conversation_database.create_conversation("Tool call catalog")
    event = manager.conversation_database.create_tool_event(
        conversation["id"],
        "sample.plugin",
        "sample_tool",
        "lookup",
        request_id=71,
        arguments={"query": "open"},
        tool_call_id="call-catalog-1",
        tool_name="lookup_records",
    )

    status, payload = request_json(
        base + "/v1/conversations/" + conversation["id"] + "/message-summaries"
    )

    assert status == 200
    assert payload["data"]["tool_calls"][0]["tool_event_id"] == event["id"]
    assert payload["data"]["tool_calls"][0]["call"]["function"] == {
        "name": "lookup_records",
        "arguments": {"query": "open"},
    }
    assert payload["data"]["tool_calls"][0]["tool_status"] == "pending"
    assert "tool_results" not in payload["data"]


def test_message_summary_catalog_has_no_tool_call_records_for_a_chat_without_tool_calls(api_server):
    manager, _, base = api_server
    conversation = manager.conversation_database.create_conversation("No Tool calls")

    status, payload = request_json(
        base + "/v1/conversations/" + conversation["id"] + "/message-summaries"
    )

    assert status == 200
    assert payload["data"]["tool_calls"] == []
    assert "tool_results" not in payload["data"]


def test_context_summary_inspection_is_read_only_from_chat_and_history():
    root = Path(__file__).resolve().parents[1]
    markup = (root / "vramd" / "web" / "index.html").read_text(encoding="utf-8")
    script = (root / "vramd" / "web" / "app.js").read_text(encoding="utf-8")
    styles = (root / "vramd" / "web" / "style.css").read_text(encoding="utf-8")

    assert 'id="chat-summary-open"' in markup
    assert 'id="context-summary-modal"' in markup
    assert 'id="context-summary-close"' in markup
    assert 'id="context-summary-open"' not in markup
    assert 'dataset.summaryConversation = conversation.id' in script
    assert 'button[data-summary-conversation]' in script
    assert '"/message-summaries"' in script
    assert 'Read-only view of derived summaries.' in script
    assert 'Tool-call JSON summaries' in script
    assert 'context-tool-result-summary-section' not in script
    assert 'if (toolCalls.length)' in script
    assert 'api("/v1/conversations/" + encodeURIComponent(conversationId) + "/summary")' not in script
    assert '.context-summary-dialog' in styles
    assert 'generate_summary' not in script


def test_sidebar_pin_controls_are_accessible_and_grouped():
    root = Path(__file__).resolve().parents[1]
    markup = (root / "vramd" / "web" / "index.html").read_text(encoding="utf-8")
    script = (root / "vramd" / "web" / "app.js").read_text(encoding="utf-8")
    styles = (root / "vramd" / "web" / "style.css").read_text(encoding="utf-8")

    assert 'aria-controls="sidebar-current-chats"' in markup
    assert 'id="sidebar-current-chats"' in markup
    assert 'data-pin-conversation' in script
    assert 'setAttribute("aria-label", (pinned ? "Unpin " : "Pin ")' in script
    assert 'setAttribute("aria-pressed", String(pinned))' in script
    assert '.sidebar-recent-row:focus-within .sidebar-recent-pin' in styles
    assert 'pinPath.setAttribute("d", "M12 17v5")' in script
    assert 'pinBody.setAttribute("d", "M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z")' in script
    assert 'classList.toggle("is-pinned", pinned)' in script
    assert '.sidebar-recent-pin.is-pinned { color: #86efac; }' in styles


def test_model_registration_progress_is_pollable_and_duplicate_submissions_are_rejected(api_server):
    manager, _, base = api_server
    entered = threading.Event()
    release = threading.Event()

    def register_model(path, mmproj_path=None, progress_callback=None):
        if callable(progress_callback):
            progress_callback({
                "stage": "inspecting_model",
                "progress": None,
                "message": "Reading model GGUF metadata.",
            })
        entered.set()
        release.wait(timeout=3)
        if callable(progress_callback):
            progress_callback({
                "stage": "hashing_model",
                "progress": 75,
                "message": "Verifying model file integrity (75%).",
            })
        return SimpleNamespace(name="registered-demo")

    manager.register_model = register_model
    try:
        status, payload = request_json(
            base + "/v1/models/register",
            method="POST",
            payload={"path": "/models/demo.gguf"},
        )
        assert status == 200
        assert payload["data"]["status"] == "running"
        assert entered.wait(timeout=2)

        progress_status, progress_payload = request_json(
            base + "/v1/models/register/status"
        )
        assert progress_status == 200
        assert progress_payload["data"]["stage"] == "inspecting_model"
        assert "metadata" in progress_payload["data"]["message"]

        duplicate_status, duplicate_payload = request_json(
            base + "/v1/models/register",
            method="POST",
            payload={"path": "/models/other.gguf"},
        )
        assert duplicate_status == 409
        assert duplicate_payload["error"]["code"] == "model_registration_in_progress"
    finally:
        release.set()

    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        progress_status, progress_payload = request_json(
            base + "/v1/models/register/status"
        )
        if progress_payload["data"]["status"] == "completed":
            break
        time.sleep(0.02)

    assert progress_status == 200
    assert progress_payload["data"]["status"] == "completed"
    assert progress_payload["data"]["model"] == "registered-demo"



def test_model_calibration_endpoint_invokes_shared_manager_workflow(api_server):
    manager, _, base = api_server
    calls = []
    manager.calibrate_model = lambda name: (
        calls.append(name)
        or {
            "model": name,
            "status": "active",
            "profile_id": "auto-fixture",
            "experimental": True,
        }
    )

    status, payload = request_json(
        base + "/v1/models/vision-model/calibrate",
        method="POST",
        payload={},
    )

    assert status == 200
    assert payload["data"]["status"] == "active"
    assert payload["data"]["profile_id"] == "auto-fixture"
    assert calls == ["vision-model"]



def test_streaming_regenerate_rebuilds_saved_turn_after_scheduler_restart(tmp_path):
    manager = FakeManager()
    database = ConversationDatabase(tmp_path / "restart-regenerate.sqlite3")
    manager.conversation_database = database
    manager.attachment_store = object()
    conversation = database.create_conversation("Restart regeneration")

    prior = database.append_message(
        conversation["id"], "user", "Earlier selected prompt",
        client_message_id="client-prior",
    )
    database.link_message_to_request(conversation["id"], prior["id"], 41)
    database.append_assistant_response(
        conversation["id"], "Earlier selected answer", request_id=41
    )
    current = database.append_message(
        conversation["id"],
        "user",
        "Original prompt with an image-free attachment context",
        client_message_id="client-current",
        generation_options={
            "model": "qwen-test",
            "max_tokens": 777,
            "temperature": 0.4,
            "top_p": 0.85,
            "thinking": True,
            "stop": ["END"],
            "timeout": 42.5,
            "force": True,
        },
        retry_context={
            "client_message_ids": ["client-prior", "client-current"],
            "image_context_attachment_ids": None,
        },
    )
    database.link_message_to_request(conversation["id"], current["id"], 42)
    database.append_assistant_response(
        conversation["id"], "Original answer", request_id=42
    )
    later = database.append_message(
        conversation["id"], "user", "Later unrelated prompt",
        client_message_id="client-later",
    )
    database.link_message_to_request(conversation["id"], later["id"], 43)
    database.append_assistant_response(
        conversation["id"], "Later unrelated answer", request_id=43
    )

    submitted = {}

    def submit_request(**kwargs):
        # The real scheduler rejects an empty message list before the queue
        # worker can rebuild the persisted conversation context.
        assert kwargs["messages"]
        assert any(message.get("role") == "user" for message in kwargs["messages"])
        request = SimpleNamespace(
            request_id=88,
            model_name=kwargs["model_name"],
            status=RequestStatus.QUEUED,
            messages=tuple(
                (message["role"], message["content"])
                for message in (kwargs.get("messages") or [])
            ),
            max_tokens=kwargs["max_tokens"],
            temperature=kwargs["temperature"],
            top_p=kwargs["top_p"],
            stop=kwargs["stop"],
            timeout=kwargs["timeout"],
            force=kwargs["force"],
            thinking=kwargs["thinking"],
            result=None,
            error=None,
        )
        submitted.update(kwargs)
        manager.requests = [request]
        kwargs["on_submitted"](request)
        return request

    manager.submit_request = submit_request

    def execute_next(*, on_token=None, on_event=None, on_request_started=None, prepare_request=None):
        request = getattr(manager, "requests", [None])[0]
        if request is None or request.status != RequestStatus.QUEUED:
            return None
        prepare_request(request)
        manager.prepared_messages = request.messages
        request.status = RequestStatus.RUNNING
        on_request_started(request.request_id)
        on_event("thinking", "Recovered reasoning")
        on_event("content", "Regenerated answer")
        request.result = InferenceResult(
            text="Regenerated answer",
            prompt_tokens=8,
            completion_tokens=3,
            finish_reason="stop",
            generation_tokens_per_second=20.0,
        )
        request.status = RequestStatus.COMPLETED
        return request

    manager.execute_next = execute_next
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=True)
    api.start()
    host, port = api.address
    request = urllib.request.Request(
        f"http://{host}:{port}/v1/requests/42/retry/stream",
        data=json.dumps({
            "model": "alternate-chat-model",
            "max_tokens": 333,
            "temperature": 0.2,
            "top_p": 0.9,
            "thinking": False,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            stream = response.read().decode("utf-8")
    finally:
        api.stop()

    assert "Regenerated answer" in stream
    assert "Recovered reasoning" in stream
    assert submitted["model_name"] == "alternate-chat-model"
    assert submitted["max_tokens"] == 333
    assert submitted["temperature"] == 0.2
    assert submitted["top_p"] == 0.9
    assert submitted["stop"] == ["END"]
    assert submitted["timeout"] == 42.5
    assert submitted["force"] is True
    assert submitted["thinking"] is False
    assert manager.prepared_messages == (
        ("user", "Earlier selected prompt"),
        ("assistant", "Earlier selected answer"),
        ("user", "Original prompt with an image-free attachment context"),
    )
    assert database.get_message_by_request(88)["id"] == current["id"]
    saved_messages = database.get_conversation(conversation["id"])["messages"]
    assert any(message["content"] == "Later unrelated prompt" for message in saved_messages)
    assert any(message["content"] == "Later unrelated answer" for message in saved_messages)



def test_model_startup_initialization_preference_endpoint(api_server):
    manager, _, base = api_server

    status, payload = request_json(
        base + "/v1/models/demo/startup-initialization",
        method="POST",
        payload={"enabled": True},
    )

    assert status == 200
    assert payload["data"]["startup_initialize"] is True
    assert manager.startup_initialization_updates == [("demo", True)]


def test_model_startup_initialization_endpoint_accepts_per_model_advanced_options(api_server):
    manager, _, base = api_server

    status, payload = request_json(
        base + "/v1/models/demo/startup-initialization",
        method="POST",
        payload={
            "enabled": True,
            "gpu": 0.65,
            "context_size": 4096,
            "parallel_requests": 2,
            "kv_cache_placement": "ram",
        },
    )

    assert status == 200
    assert payload["data"]["startup_initialization_options"] == {
        "gpu": 0.65, "context_size": 4096, "parallel_requests": 2, "kv_cache_placement": "ram",
    }
    assert manager.startup_initialization_updates == [("demo", True)]
    assert manager.startup_initialization_options_updates == [{
        "gpu": 0.65, "context_size": 4096, "parallel_requests": 2, "kv_cache_placement": "ram",
    }]


def test_model_startup_initialization_endpoint_rejects_invalid_advanced_options(api_server):
    _, _, base = api_server

    status, payload = request_json(
        base + "/v1/models/demo/startup-initialization",
        method="POST",
        payload={"enabled": True, "context_size": 256},
    )

    assert status == 400
    assert "context_size" in payload["error"]["message"]


def test_model_startup_initialization_endpoint_requires_boolean(api_server):
    _, _, base = api_server

    status, payload = request_json(
        base + "/v1/models/demo/startup-initialization",
        method="POST",
        payload={"enabled": 1},
    )

    assert status == 400
    assert "boolean" in payload["error"]["message"]


def _plugin_package_bytes(plugin_id="sample.plugin", version="1.0.0"):
    manifest = {
        "manifest_version": 1,
        "plugin": {"id": plugin_id, "name": "Sample Plugin", "version": version},
        "components": [{
            "id": "search",
            "type": "tool",
            "name": "Search",
            "description": "Search the web",
            "dependencies": [],
            "actions": [{
                "id": "query",
                "name": "Search query",
                "description": "Run a search",
                "permissions": ["network.search"],
            }],
        }],
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest).encode("utf-8"))
        archive.writestr("payload/readme.txt", b"Package payload")
    return buffer.getvalue()


def _install_plugin_package(base, package_bytes):
    return request_json(
        base + "/v1/plugins/install",
        method="POST",
        payload={"package_base64": base64.b64encode(package_bytes).decode("ascii")},
    )


def test_plugin_inventory_api_delegates_to_injected_runtime_owner(api_server):
    _, api, base = api_server

    class Owner:
        def __init__(self):
            self.calls = []

        def list_installed_plugins(self):
            self.calls.append(("list",))
            return {
                "plugins": [{"id": "owner.plugin", "status": "installed"}],
                "orphans": [{"name": "orphan", "status": "orphan"}],
            }

        def get_installed_plugin(self, plugin_id):
            self.calls.append(("get", plugin_id))
            return {"id": plugin_id, "status": "installed"}

    local_owner = api._toolbox_lifecycle_owner
    owner = Owner()
    api._toolbox_lifecycle_owner = None
    api._toolbox_runtime_owner = owner
    try:
        status, listing = request_json(base + "/v1/plugins")
        assert status == 200
        assert listing == {
            "data": [{"id": "owner.plugin", "status": "installed"}],
            "orphans": [{"name": "orphan", "status": "orphan"}],
        }

        status, detail = request_json(base + "/v1/plugins/owner.plugin")
        assert status == 200
        assert detail == {"data": {"id": "owner.plugin", "status": "installed"}}
        assert owner.calls == [("list",), ("get", "owner.plugin")]
    finally:
        api._toolbox_lifecycle_owner = local_owner
        api._toolbox_runtime_owner = None


def test_plugin_api_installs_registers_lists_and_looks_up_package(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")

    status, empty = request_json(base + "/v1/plugins")
    assert status == 200
    assert empty == {"data": [], "orphans": []}

    status, installed = _install_plugin_package(base, _plugin_package_bytes())
    assert status == 200
    assert installed["data"]["id"] == "sample.plugin"
    assert installed["data"]["version"] == "1.0.0"
    assert installed["data"]["status"] == "installed"

    status, listing = request_json(base + "/v1/plugins")
    assert status == 200
    assert len(listing["data"]) == 1
    assert listing["data"][0]["id"] == "sample.plugin"
    assert listing["data"][0]["status"] == "installed"
    assert listing["data"][0]["manifest"]["plugin"]["name"] == "Sample Plugin"
    assert listing["orphans"] == []

    status, detail = request_json(base + "/v1/plugins/sample.plugin")
    assert status == 200
    assert detail["data"]["id"] == "sample.plugin"
    assert detail["data"]["manifest"]["plugin"]["version"] == "1.0.0"
    assert (api.plugin_root / "sample.plugin" / "payload" / "readme.txt").read_bytes() == b"Package payload"


def test_plugin_install_sse_relays_owner_progress_and_completion(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")

    request = urllib.request.Request(
        base + "/v1/plugins/install/stream",
        data=json.dumps({
            "package_base64": base64.b64encode(_plugin_package_bytes()).decode("ascii")
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        received = []
        while True:
            line = response.readline()
            if not line:
                break
            received.append(line.decode("utf-8"))
            if line in {b"\\n", b"\\r\\n"} and "event: complete" in "".join(received):
                break
        stream = "".join(received)

    assert "event: progress" in stream
    assert "Validating the package manifest and contents" in stream
    assert "event: complete" in stream
    assert "sample.plugin" in stream
    assert api.plugin_registry.get_entry("sample.plugin") is not None


def test_plugin_api_updates_installed_package_and_preserves_install_timestamp(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")

    status, installed = _install_plugin_package(base, _plugin_package_bytes(version="1.0.0"))
    assert status == 200
    installed_at = installed["data"]["installed_at"]

    status, updated = request_json(
        base + "/v1/plugins/sample.plugin/package",
        method="PUT",
        payload={"package_base64": base64.b64encode(
            _plugin_package_bytes(version="1.1.0")
        ).decode("ascii")},
    )

    assert status == 200
    assert updated["data"]["id"] == "sample.plugin"
    assert updated["data"]["version"] == "1.1.0"
    assert updated["data"]["installed_at"] == installed_at
    assert updated["data"]["status"] == "updated"
    assert updated["data"]["cleanup_pending"] is False
    assert (api.plugin_root / "sample.plugin" / "payload" / "readme.txt").read_bytes() == b"Package payload"
    assert api.plugin_registry.get_entry("sample.plugin").plugin_version == "1.1.0"


def test_plugin_api_update_rejects_mismatched_and_non_newer_packages(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    assert _install_plugin_package(base, _plugin_package_bytes(version="1.0.0"))[0] == 200

    wrong_id_status, wrong_id = request_json(
        base + "/v1/plugins/sample.plugin/package",
        method="PUT",
        payload={"package_base64": base64.b64encode(
            _plugin_package_bytes(plugin_id="other.plugin", version="2.0.0")
        ).decode("ascii")},
    )
    assert wrong_id_status == 400
    assert wrong_id["error"]["code"] == "plugin_id_mismatch"

    old_status, old = request_json(
        base + "/v1/plugins/sample.plugin/package",
        method="PUT",
        payload={"package_base64": base64.b64encode(
            _plugin_package_bytes(version="1.0.0")
        ).decode("ascii")},
    )
    assert old_status == 409
    assert old["error"]["code"] == "version_not_newer"
    assert api.plugin_registry.get_entry("sample.plugin").plugin_version == "1.0.0"


def test_plugin_api_update_rejects_unknown_request_fields(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    assert _install_plugin_package(base, _plugin_package_bytes(version="1.0.0"))[0] == 200

    status, payload = request_json(
        base + "/v1/plugins/sample.plugin/package",
        method="PUT",
        payload={"package_base64": "AA==", "force": True},
    )

    assert status == 400
    assert "package_base64" in payload["error"]["message"]
    assert api.plugin_registry.get_entry("sample.plugin").plugin_version == "1.0.0"


def test_plugin_api_reads_and_replaces_isolated_configuration(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    api.plugin_config_store = PluginConfigStore(tmp_path / "plugin-config", api.plugin_registry)

    status, installed = _install_plugin_package(base, _plugin_package_bytes())
    assert status == 200
    other_status, _other_installed = _install_plugin_package(
        base, _plugin_package_bytes(plugin_id="other")
    )
    assert other_status == 200

    status, empty = request_json(base + "/v1/plugins/sample.plugin/config")
    assert status == 200
    assert empty == {"data": {}}

    status, saved = request_json(
        base + "/v1/plugins/sample.plugin/config",
        method="PUT",
        payload={"theme": "green", "enabled": True},
    )
    assert status == 200
    assert saved == {"data": {"theme": "green", "enabled": True}}

    status, other = request_json(
        base + "/v1/plugins/other/config",
        method="PUT",
        payload={"theme": "blue"},
    )
    assert status == 200
    assert other == {"data": {"theme": "blue"}}

    status, loaded = request_json(base + "/v1/plugins/sample.plugin/config")
    assert status == 200
    assert loaded == {"data": {"theme": "green", "enabled": True}}
    assert "green" not in (tmp_path / "plugin-config" / "other" / "config.json").read_text(encoding="utf-8")


def test_plugin_api_configuration_requires_registered_plugin_and_object(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    api.plugin_config_store = PluginConfigStore(tmp_path / "plugin-config", api.plugin_registry)

    status, missing = request_json(
        base + "/v1/plugins/missing/config",
        method="PUT",
        payload={"setting": True},
    )
    assert status == 404
    assert missing["error"]["code"] == "not_registered"

    status, invalid = request_json(
        base + "/v1/plugins/missing/config",
        method="PUT",
        payload=[],
    )
    assert status == 400
    assert "JSON object" in invalid["error"]["message"]


def test_plugin_api_uninstalls_registered_package(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    api.installation_manager_state_store = InstallationManagerStateStore(
        tmp_path / "installation-manager.json"
    )

    status, installed = _install_plugin_package(base, _plugin_package_bytes())
    assert status == 200
    assert (api.plugin_root / "sample.plugin").is_dir()

    status, removed = request_json(base + "/v1/plugins/sample.plugin", method="DELETE")
    assert status == 200
    assert removed["data"] == {
        "id": "sample.plugin",
        "status": "removed",
        "cleanup_pending": False,
        "cleanup_name": None,
        "data_policy": "retain",
        "configuration_cleanup": "retained",
        "credentials_cleanup": "retained",
    }
    assert not (api.plugin_root / "sample.plugin").exists()
    assert api.plugin_registry.get_entry("sample.plugin") is None
    manager_state = api.installation_manager_state_store.read_state()
    assert manager_state["providers"] == []
    assert manager_state["consumers"] == []
    removal_operation = next(
        item for item in manager_state["operations"]
        if item["operation_type"] == "remove"
    )
    assert removal_operation["phase"] == "complete"
    assert removal_operation["commit_marker"] is True

    status, listing = request_json(base + "/v1/plugins")
    assert status == 200
    assert listing["data"] == []


def test_plugin_api_rejects_duplicate_and_invalid_package_uploads(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")

    package = _plugin_package_bytes()
    assert _install_plugin_package(base, package)[0] == 200

    status, duplicate = _install_plugin_package(base, package)
    assert status == 409
    assert duplicate["error"]["code"] == "already_registered"

    status, invalid = _install_plugin_package(base, b"not a zip")
    assert status == 400
    assert invalid["error"]["code"] == "invalid_zip"


def test_plugin_api_has_no_placeholder_mutation_or_activation_routes(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    api.installation_manager_state_store = InstallationManagerStateStore(
        tmp_path / "installation-manager.json"
    )
    api.plugin_config_store = PluginConfigStore(
        tmp_path / "plugin-config", registry=api.plugin_registry
    )

    status, old_create = request_json(
        base + "/v1/plugins",
        method="POST",
        payload={"id": "sample.plugin", "name": "Sample"},
    )
    assert status == 404

    status, patch = request_json(
        base + "/v1/plugins/sample.plugin",
        method="PATCH",
        payload={"enabled": True},
    )
    assert status == 404

    status, delete = request_json(base + "/v1/plugins/sample.plugin", method="DELETE")
    assert status == 404

    assert not api.plugin_root.exists()
    assert api.plugin_registry.list_entries() == []


def test_plugin_api_explicit_delete_policy_removes_configuration(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    api.installation_manager_state_store = InstallationManagerStateStore(
        tmp_path / "installation-manager.json"
    )
    api.plugin_config_store = PluginConfigStore(
        tmp_path / "plugin-config", registry=api.plugin_registry
    )

    status, _ = _install_plugin_package(base, _plugin_package_bytes())
    assert status == 200
    status, _ = request_json(
        base + "/v1/plugins/sample.plugin/config",
        method="PUT",
        payload={"setting": "preserve-unless-explicit"},
    )
    assert status == 200

    status, removed = request_json(
        base + "/v1/plugins/sample.plugin",
        method="DELETE",
        payload={"data_policy": "delete"},
    )
    assert status == 200
    assert removed["data"]["data_policy"] == "delete"
    assert removed["data"]["configuration_cleanup"] == "complete"
    assert removed["data"]["credentials_cleanup"] in {"complete", "failed"}
    assert not (tmp_path / "plugin-config" / "sample.plugin").exists()
    assert api.plugin_registry.get_entry("sample.plugin") is None


def test_plugin_api_rejects_unknown_uninstall_data_policy(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")

    assert _install_plugin_package(base, _plugin_package_bytes())[0] == 200
    status, error = request_json(
        base + "/v1/plugins/sample.plugin",
        method="DELETE",
        payload={"data_policy": "purge-everything"},
    )
    assert status == 400
    assert (api.plugin_root / "sample.plugin").is_dir()
    assert api.plugin_registry.get_entry("sample.plugin") is not None



def test_plugin_sandbox_policy_api_persists_global_defaults_and_plugin_overrides(api_server, tmp_path):
    _, api, base = api_server
    from vramd.plugins.sandbox_policy_store import SandboxPolicyStore

    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    api.plugin_sandbox_policy_store = SandboxPolicyStore(
        tmp_path / "config" / "sandbox-policy.json"
    )
    assert _install_plugin_package(base, _plugin_package_bytes())[0] == 200

    status, initial = request_json(base + "/v1/plugins/sandbox-policy")
    assert status == 200
    assert initial["data"]["global_defaults"] == {}
    assert initial["data"]["plugin_overrides"] == {}
    assert initial["data"]["filesystem_baseline"] == [
        {"scope": "installed package", "access": "read-only"},
        {"scope": "trusted application and Python runtime", "access": "read-only"},
        {"scope": "private plugin data", "access": "read-write"},
        {"scope": "private plugin workspace", "access": "read-write"},
        {"scope": "host workspace and other host paths", "access": "denied"},
    ]

    status, global_saved = request_json(
        base + "/v1/plugins/sandbox-policy",
        method="PUT",
        payload={"global_defaults": {
            "network_access": True,
            "process_execution": True,
            "environment_variables": ["LANG"],
            "resource_limits": {"open_files": 256, "cpu_seconds": 60},
        }},
    )
    assert status == 200
    assert global_saved["data"]["global_defaults"] == {
        "network_access": True,
        "process_execution": True,
        "environment_variables": ["LANG"],
        "resource_limits": {"open_files": 256, "cpu_seconds": 60},
    }

    status, plugin_saved = request_json(
        base + "/v1/plugins/sample.plugin/sandbox-policy",
        method="PUT",
        payload={"overrides": {"network_access": False}},
    )
    assert status == 200
    assert plugin_saved["data"] == {
        "plugin_id": "sample.plugin",
        "overrides": {"network_access": False},
    }

    status, snapshot = request_json(base + "/v1/plugins/sandbox-policy")
    assert status == 200
    assert snapshot["data"]["global_defaults"]["network_access"] is True
    assert snapshot["data"]["plugin_overrides"]["sample.plugin"] == {
        "network_access": False
    }

    status, cleared = request_json(
        base + "/v1/plugins/sample.plugin/sandbox-policy",
        method="DELETE",
        payload={},
    )
    assert status == 200
    assert cleared["data"] == {"plugin_id": "sample.plugin", "cleared": True}
    assert api.plugin_sandbox_policy_store.get_plugin_overrides("sample.plugin").network_access is None


def test_plugin_sandbox_policy_api_rejects_unregistered_and_unsupported_settings(api_server, tmp_path):
    _, api, base = api_server
    from vramd.plugins.sandbox_policy_store import SandboxPolicyStore

    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    api.plugin_sandbox_policy_store = SandboxPolicyStore(
        tmp_path / "config" / "sandbox-policy.json"
    )

    status, missing = request_json(
        base + "/v1/plugins/missing/sandbox-policy",
        method="PUT",
        payload={"overrides": {"network_access": True}},
    )
    assert status == 404
    assert missing["error"]["code"] == "not_registered"

    status, unsupported = request_json(
        base + "/v1/plugins/sandbox-policy",
        method="PUT",
        payload={"global_defaults": {"device_access": True}},
    )
    assert status == 400
    assert unsupported["error"]["code"] == "invalid_sandbox_policy"

    status, malformed = request_json(
        base + "/v1/plugins/sandbox-policy",
        method="PUT",
        payload={"global_defaults": {"network_access": "yes"}},
    )
    assert status == 400
    assert malformed["error"]["code"] == "invalid_sandbox_policy"


def test_plugin_runtime_api_is_disabled_by_default(api_server, tmp_path):
    _, api, base = api_server
    api.plugin_root = tmp_path / "plugins"
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")

    status, runtime = request_json(base + "/v1/plugins/runtime")
    assert status == 200
    assert runtime["data"]["enabled"] is False
    assert runtime["data"]["available"] is False
    assert runtime["data"]["plugins"] == {}

    status, error = request_json(
        base + "/v1/plugins/sample.plugin/start", method="POST", payload={}
    )
    assert status == 404
    assert error["error"]["code"] == "plugin_not_installed"

    status, state = request_json(base + "/v1/plugins/sample.plugin/runtime")
    assert status == 200
    assert state["data"]["state"] == "stopped"


def test_plugin_runtime_api_rejects_start_options(api_server):
    _, api, base = api_server

    status, error = request_json(
        base + "/v1/plugins/sample.plugin/start",
        method="POST",
        payload={"command": ["/bin/sh"]},
    )

    assert status == 400
    assert error["error"]["code"] == "invalid_request"



def test_plugin_runtime_api_routes_start_stop_and_status(api_server):
    _, api, base = api_server

    class RuntimeStub:
        def snapshot(self):
            return {"enabled": True, "available": True, "plugins": {}}

        def start(self, plugin_id):
            return {"plugin_id": plugin_id, "state": "running", "pid": 1234}

        def stop(self, plugin_id):
            return {"plugin_id": plugin_id, "state": "stopped", "pid": None}

        def status(self, plugin_id):
            return {"plugin_id": plugin_id, "state": "running", "pid": 1234}

        def stop_all(self):
            pass

    api.plugin_runtime_service = RuntimeStub()
    # Component packages are started/stopped through their declared Tool
    # Integration graph; the legacy runtime service remains the status source
    # for this focused HTTP routing test.
    api.start_plugin_components = api.plugin_runtime_service.start
    api.stop_plugin_components = api.plugin_runtime_service.stop

    status, started = request_json(
        base + "/v1/plugins/sample.plugin/start", method="POST", payload={}
    )
    assert status == 200
    assert started["data"]["state"] == "running"

    status, current = request_json(base + "/v1/plugins/sample.plugin/runtime")
    assert status == 200
    assert current["data"]["pid"] == 1234

    status, stopped = request_json(
        base + "/v1/plugins/sample.plugin/stop", method="POST", payload={}
    )
    assert status == 200
    assert stopped["data"]["state"] == "stopped"



def test_plugin_package_mutations_are_blocked_while_runtime_is_active(api_server):
    _, api, base = api_server

    class ActiveRuntimeStub:
        @contextmanager
        def mutation_guard(self, plugin_id, *, stop_if_active=False):
            raise PluginRuntimeServiceError(
                "Stop the plugin before changing its installed package.",
                code="plugin_active",
            )
            yield

        def stop_all(self):
            pass

    api.plugin_runtime_service = ActiveRuntimeStub()

    status, update_error = request_json(
        base + "/v1/plugins/sample.plugin/package",
        method="PUT",
        payload={"package_base64": base64.b64encode(_plugin_package_bytes()).decode("ascii")},
    )
    assert status == 409
    assert update_error["error"]["code"] == "plugin_active"

    status, uninstall_error = request_json(
        base + "/v1/plugins/sample.plugin",
        method="DELETE",
        payload={},
    )
    assert status == 409
    assert uninstall_error["error"]["code"] == "plugin_active"


def test_plugin_approval_api_delegates_listing_to_runtime_owner_adapter(api_server, monkeypatch):
    _manager, api, base = api_server
    calls = []

    def list_approvals(scope_type, scope_id):
        calls.append((scope_type, scope_id))
        return [{"plugin_id": "sample.plugin", "component_id": "sample_tool"}]

    monkeypatch.setattr(api, "list_plugin_approvals", list_approvals)
    status, payload = request_json(
        base + "/v1/plugins/approvals?scope_type=global&scope_id=default"
    )

    assert status == 200
    assert payload["data"] == [
        {"plugin_id": "sample.plugin", "component_id": "sample_tool"}
    ]
    assert calls == [("global", "default")]


def test_plugin_approval_api_reviews_chat_scope_and_revokes_exact_action(api_server, tmp_path):
    manager, api, base = api_server
    manager.conversation_database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = manager.conversation_database.create_conversation("Approval scope")
    scope_id = conversation["id"]

    status, listed = request_json(
        base + f"/v1/plugins/approvals?scope_type=chat&scope_id={scope_id}"
    )
    assert status == 200
    assert listed["data"] == []

    status, revoked = request_json(
        base + "/v1/plugins/approvals/revoke",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "action_id": "run",
            "scope_type": "chat",
            "scope_id": scope_id,
        },
    )
    assert status == 200
    assert revoked["data"] == {"revoked": False}

    status, missing = request_json(
        base + "/v1/plugins/approvals?scope_type=chat&scope_id=missing-chat"
    )
    assert status == 404
    assert missing["error"]["message"] == "Conversation not found."


def test_confirmed_tool_cancellation_persists_cancelled_terminal_event(api_server, tmp_path, monkeypatch):
    from vramd.db import ConversationDatabase
    from vramd.plugins.action_authorization import ActionAuthorizationError, ActionExecutionContext

    manager, api, _base = api_server
    database = ConversationDatabase(tmp_path / "confirmed-cancel.sqlite3")
    manager.conversation_database = database
    conversation = database.create_conversation("Confirmed cancellation")
    api.plugin_tool_availability.require_available = lambda *_args: None

    class Authorization:
        def invoke(self, runtime, *_args, **_kwargs):
            return runtime.invoke_action()

    api.plugin_action_authorization = Authorization()

    def cancelled_dispatch(*_args, **_kwargs):
        raise ActionAuthorizationError(
            "The MCP server confirmed cancellation.", code="tool_operation_cancelled"
        )

    monkeypatch.setattr(api, "_invoke_declared_tool_action", cancelled_dispatch)

    with pytest.raises(ActionAuthorizationError, match="confirmed cancellation"):
        api.invoke_plugin_action(
            "sample.plugin",
            "sample_tool",
            "read",
            {"path": "README.md"},
            ActionExecutionContext("chat", conversation["id"], True, True),
        )

    event = database.list_tool_events(conversation["id"])[0]
    assert event["status"] == "cancelled"
    assert event["error"]["code"] == "user_cancelled"


def test_running_tool_activity_publishes_durable_event_id_before_dispatch_returns(api_server):
    _manager, api, _base = api_server
    published = []
    api._register_tool_activity_callback(91, "call-live-91", published.append)

    api._publish_tool_operation_started(
        request_id=91,
        tool_call_id="call-live-91",
        tool_name="lookup_records",
        plugin_id="sample.plugin",
        component_id="sample_tool",
        action_id="read",
        arguments={"path": "README.md"},
        tool_event_id="f" * 32,
    )

    assert published == [{
        "activity_id": "91:call-live-91",
        "tool_call_id": "call-live-91",
        "request_id": "91",
        "name": "lookup_records",
        "plugin_id": "sample.plugin",
        "action_id": "read",
        "arguments": {"path": "README.md"},
        "status": "running",
        "tool_event_id": "f" * 32,
    }]
    api._unregister_tool_activity_callback(91, "call-live-91")


def test_plugin_operation_cancel_api_requires_exact_active_conversation_event(api_server, tmp_path):
    from vramd.db import ConversationDatabase

    manager, api, base = api_server
    manager.conversation_database = ConversationDatabase(tmp_path / "cancel-events.sqlite3")
    conversation = manager.conversation_database.create_conversation("Cancelable Tool")
    event = manager.conversation_database.create_tool_event(
        conversation["id"],
        "sample.plugin",
        "sample_tool",
        "read",
        arguments={"path": "README.md"},
        status="running",
    )
    requested = []
    api._register_tool_operation(
        event["id"], conversation["id"], "sample.plugin", "sample_tool", "read",
        lambda: requested.append(event["id"]),
    )

    status, result = request_json(
        base + "/v1/plugins/operations/cancel",
        method="POST",
        payload={
            "conversation_id": conversation["id"],
            "tool_event_id": event["id"],
        },
    )

    assert status == 200
    assert result["data"] == {
        "tool_event_id": event["id"],
        "conversation_id": conversation["id"],
        "cancel_requested": True,
    }
    assert requested == [event["id"]]
    # Cancellation is only a request. The durable event stays running until
    # the execution host confirms that it has stopped.
    assert manager.conversation_database.get_tool_event(event["id"])["status"] == "running"

    status, error = request_json(
        base + "/v1/plugins/operations/cancel",
        method="POST",
        payload={
            "conversation_id": "another-conversation",
            "tool_event_id": event["id"],
        },
    )
    assert status == 409
    assert error["error"]["code"] == "tool_operation_not_active"


def test_force_quit_terminal_event_is_interrupted_after_execution_stops(api_server, tmp_path, monkeypatch):
    from vramd.db import ConversationDatabase
    from vramd.plugins.action_authorization import ActionExecutionContext

    manager, api, _base = api_server
    database = ConversationDatabase(tmp_path / "force-quit-terminal.sqlite3")
    manager.conversation_database = database
    conversation = database.create_conversation("Force quit terminal outcome")
    api.plugin_tool_availability.require_available = lambda *_args: None

    class Authorization:
        def invoke(self, runtime, *_args, **_kwargs):
            return runtime.invoke_action()

    api.plugin_action_authorization = Authorization()

    def force_quit_dispatch(*_args, operation_id=None, **_kwargs):
        api._force_quit_requested_tool_events.add(operation_id)
        raise RuntimeError("The execution process was force-quit.")

    monkeypatch.setattr(api, "_invoke_declared_tool_action", force_quit_dispatch)

    with pytest.raises(RuntimeError, match="force-quit"):
        api.invoke_plugin_action(
            "sample.plugin",
            "sample_tool",
            "read",
            {"path": "README.md"},
            ActionExecutionContext("chat", conversation["id"], True, True),
        )

    event = database.list_tool_events(conversation["id"])[0]
    assert event["status"] == "interrupted"
    assert event["error"]["code"] == "user_force_quit"


def test_plugin_operation_force_quit_api_requires_exact_active_conversation_event(api_server, tmp_path):
    from vramd.db import ConversationDatabase

    manager, api, base = api_server
    manager.conversation_database = ConversationDatabase(tmp_path / "force-quit-events.sqlite3")
    conversation = manager.conversation_database.create_conversation("Force quit Tool")
    event = manager.conversation_database.create_tool_event(
        conversation["id"],
        "sample.plugin",
        "sample_tool",
        "read",
        arguments={"path": "README.md"},
        status="running",
    )
    requested = []
    api._register_tool_operation(
        event["id"], conversation["id"], "sample.plugin", "sample_tool", "read",
        lambda: None,
        lambda: requested.append(event["id"]),
    )

    status, result = request_json(
        base + "/v1/plugins/operations/force-quit",
        method="POST",
        payload={
            "conversation_id": conversation["id"],
            "tool_event_id": event["id"],
        },
    )

    assert status == 200
    assert result["data"]["force_quit"] is True
    assert requested == [event["id"]]
    assert manager.conversation_database.get_tool_event(event["id"])["status"] == "running"


def test_plugin_approval_resolution_rejects_client_action_overrides(api_server):
    _, _, base = api_server
    status, error = request_json(
        base + "/v1/plugins/approvals/resolve",
        method="POST",
        payload={
            "request_id": "approval-id",
            "tool_event_id": "a" * 32,
            "decision": "allow_once",
            "plugin_id": "attacker.plugin",
            "action_id": "attacker_action",
            "arguments": {"path": "/private"},
        },
    )
    assert status == 400
    assert "requires request_id" in error["error"]["message"].lower()


def test_api_approval_mutation_adapters_delegate_to_injected_runtime_owner():
    calls = []
    owner = SimpleNamespace(
        approve_plugin_action_once=lambda request_id: (
            calls.append(("approve_once", request_id)) or "token-1"
        ),
        remember_plugin_action=lambda request_id: (
            calls.append(("remember", request_id)) or {"remembered": True}
        ),
        revoke_plugin_approval=lambda *args: (
            calls.append(("revoke", *args)) or True
        ),
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.approve_plugin_action_once("request-1") == "token-1"
    assert api.remember_plugin_action("request-1") == {"remembered": True}
    assert api.revoke_plugin_approval(
        "sample.plugin", "sample_tool", "run", "global", "default"
    ) is True
    assert calls == [
        ("approve_once", "request-1"),
        ("remember", "request-1"),
        ("revoke", "sample.plugin", "sample_tool", "run", "global", "default"),
    ]


def test_plugin_approval_mutation_routes_delegate_to_runtime_owner_adapters(api_server, monkeypatch):
    _manager, api, base = api_server
    calls = []
    monkeypatch.setattr(
        api, "approve_plugin_action_once",
        lambda request_id: calls.append(("approve_once", request_id)) or "token-1",
    )
    monkeypatch.setattr(
        api, "remember_plugin_action",
        lambda request_id: calls.append(("remember", request_id)) or {"remembered": True},
    )
    monkeypatch.setattr(
        api, "revoke_plugin_approval",
        lambda *args: calls.append(("revoke", *args)) or True,
    )

    status, approved = request_json(
        base + "/v1/plugins/approvals/approve-once",
        method="POST", payload={"request_id": "request-1"},
    )
    assert status == 200
    assert approved["data"] == {"approval_token": "token-1"}

    status, remembered = request_json(
        base + "/v1/plugins/approvals/remember",
        method="POST", payload={"request_id": "request-1"},
    )
    assert status == 200
    assert remembered["data"] == {"remembered": True}

    status, revoked = request_json(
        base + "/v1/plugins/approvals/revoke",
        method="POST",
        payload={
            "plugin_id": "sample.plugin", "component_id": "sample_tool",
            "action_id": "run", "scope_type": "global", "scope_id": "default",
        },
    )
    assert status == 200
    assert revoked["data"] == {"revoked": True}
    assert calls == [
        ("approve_once", "request-1"),
        ("remember", "request-1"),
        ("revoke", "sample.plugin", "sample_tool", "run", "global", "default"),
    ]


def test_plugin_approval_api_rejects_unknown_pending_requests(api_server):
    _, _, base = api_server
    status, error = request_json(
        base + "/v1/plugins/approvals/approve-once",
        method="POST",
        payload={"request_id": "not-a-real-request"},
    )
    assert status == 404
    assert error["error"]["code"] == "approval_request_expired"


def test_plugin_tool_availability_api_persists_global_and_chat_state(api_server, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from vramd.plugins.tool_availability import ToolAvailabilityService, ToolAvailabilityStore

    manager, api, base = api_server
    manager.conversation_database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation_a = manager.conversation_database.create_conversation("Tool chat A")
    conversation_b = manager.conversation_database.create_conversation("Tool chat B")
    manifest = {
        "plugin": {"id": "sample.plugin", "name": "Sample"},
        "components": [{"id": "sample_tool", "type": "tool", "name": "Sample Tool", "dependencies": []}],
    }
    availability = ToolAvailabilityService(
        ToolAvailabilityStore(tmp_path / "tool-availability.sqlite3"),
        lambda plugin_id: manifest if plugin_id == "sample.plugin" else {},
    )
    api.plugin_tool_availability = availability
    api._toolbox_context.tool_availability = availability
    api._toolbox_application.context.tool_availability = availability
    assert availability.review("sample.plugin", "sample_tool")["plugin_id"] == "sample.plugin"
    monkeypatch.setattr(
        api._toolbox_context,
        "discover_plugins",
        lambda *_args: SimpleNamespace(plugins=(SimpleNamespace(
            status="installed",
            manifest=manifest,
            entry=SimpleNamespace(plugin_id="sample.plugin"),
        ),)),
    )

    status, initial = request_json(base + "/v1/plugins/tools")
    assert status == 200
    assert len(initial["data"]) == 1
    assert initial["data"][0]["global_enabled"] is False
    assert initial["data"][0]["any_chat_authorized"] is False

    status, authorized = request_json(
        base + "/v1/plugins/tools/any-chat-authorization",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "enabled": True,
        },
    )
    assert status == 200
    assert authorized["data"]["any_chat_authorized"] is True
    assert authorized["data"]["global_enabled"] is False

    status, after_authorization = request_json(base + "/v1/plugins/tools")
    assert status == 200
    assert after_authorization["data"][0]["any_chat_authorized"] is True

    status, enabled = request_json(
        base + "/v1/plugins/tools/availability",
        method="POST",
        payload={"plugin_id": "sample.plugin", "component_id": "sample_tool", "enabled": True},
    )
    assert status == 200
    assert enabled["data"]["global_enabled"] is True

    status, deactivated = request_json(
        base + "/v1/plugins/tools/availability",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "conversation_id": conversation_a["id"],
            "active": False,
        },
    )
    assert status == 200
    assert deactivated["data"]["available"] is False

    status, missing_chat = request_json(
        base + "/v1/plugins/tools/availability",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "conversation_id": "missing-chat",
            "active": False,
        },
    )
    assert status == 404
    assert missing_chat["error"]["code"] == "conversation_not_found"

    status, chat_a = request_json(
        base + f"/v1/plugins/tools?conversation_id={conversation_a['id']}"
    )
    assert status == 200
    assert chat_a["data"][0]["available"] is False

    status, chat_b = request_json(
        base + f"/v1/plugins/tools?conversation_id={conversation_b['id']}"
    )
    assert status == 200
    assert chat_b["data"][0]["available"] is True
    assert chat_b["data"][0]["any_chat_authorized"] is True

    status, disabled = request_json(
        base + "/v1/plugins/tools/any-chat-authorization",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "enabled": False,
        },
    )
    assert status == 200
    assert disabled["data"]["any_chat_authorized"] is False
    assert disabled["data"]["global_enabled"] is True

    status, cleared = request_json(
        base + "/v1/plugins/tools/availability",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "conversation_id": conversation_a["id"],
            "active": None,
        },
    )
    assert status == 200
    assert cleared["data"]["chat_override"] is None
    assert cleared["data"]["available"] is True


def test_plugin_tool_availability_api_rejects_chat_enable_when_global_disabled(api_server, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from vramd.plugins.tool_availability import ToolAvailabilityService, ToolAvailabilityStore

    manager, api, base = api_server
    manager.conversation_database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = manager.conversation_database.create_conversation("Disabled tool")
    manifest = {
        "plugin": {"id": "sample.plugin", "name": "Sample"},
        "components": [{"id": "sample_tool", "type": "tool", "dependencies": []}],
    }
    api.plugin_tool_availability = ToolAvailabilityService(
        ToolAvailabilityStore(tmp_path / "tool-availability.sqlite3"),
        lambda plugin_id: manifest if plugin_id == "sample.plugin" else {},
    )
    monkeypatch.setattr(
        "vramd.api.server.discover_installed_plugins",
        lambda *_args: SimpleNamespace(plugins=(SimpleNamespace(
            status="installed",
            manifest=manifest,
            entry=SimpleNamespace(plugin_id="sample.plugin"),
        ),)),
    )

    status, error = request_json(
        base + "/v1/plugins/tools/availability",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "conversation_id": conversation["id"],
            "active": True,
        },
    )
    assert status == 409
    assert error["error"]["code"] == "tool_globally_disabled"

    status, missing = request_json(
        base + "/v1/plugins/tools/availability",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "conversation_id": "missing-chat",
            "active": False,
        },
    )
    assert status == 404
    assert missing["error"]["message"] == "Conversation not found."


def test_plugin_action_dispatch_checks_tool_availability_before_approval(api_server):
    from vramd.plugins.action_authorization import ActionAuthorizationError, ActionExecutionContext

    _manager, api, _base = api_server

    class AvailabilityGate:
        def require_available(self, *_args):
            raise ActionAuthorizationError("Tool is disabled.", code="tool_not_available")

    class AuthorizationStub:
        called = False

        def invoke(self, *_args, **_kwargs):
            self.called = True
            return {"ok": True}

    authorization = AuthorizationStub()
    api.plugin_tool_availability = AvailabilityGate()
    api.plugin_action_authorization = authorization

    with pytest.raises(ActionAuthorizationError) as error:
        api.invoke_plugin_action(
            "sample.plugin",
            "sample_tool",
            "run",
            {},
            ActionExecutionContext("chat", "chat-a", True, True),
        )
    assert error.value.code == "tool_not_available"
    assert authorization.called is False


def test_declared_tool_action_dispatches_to_its_mcp_integration():
    api = object.__new__(BetterVRAMdAPI)
    manifests = {
        "sample.plugin": {
            "components": [{
                "id": "web-search",
                "type": "tool",
                "actions": [{
                    "id": "search",
                    "input_schema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                    "integration": {
                        "plugin_id": "sample.plugin",
                        "component_id": "search-mcp",
                        "tool": "web_search",
                    },
                }],
            }, {
                "id": "search-mcp",
                "type": "integration",
                "integration_type": "mcp.stdio",
            }]
        },
    }
    api._resolve_installed_plugin_manifest = lambda plugin_id: manifests[plugin_id]

    class Connections:
        calls = []

        def bind_instance(self, *_args):
            pass

        def call_tool(self, *args, **_kwargs):
            self.calls.append(args)
            return {"content": [{"type": "text", "text": "found"}]}

    @contextmanager
    def lease_instance(_catalog, _instance_ref):
        yield

    api.integration_connections = Connections()
    api.integration_config_store = SimpleNamespace(
        resolve_effective_config=lambda *_args, **_kwargs: {},
        effective_config_fingerprint=lambda _config: (
            "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"
        ),
        lease_instance=lease_instance,
    )
    # The catalog/selection path is covered by its dedicated Integration
    # configuration tests. This test isolates the final MCP dispatch boundary.
    api._resolve_tool_integration_instance = lambda **_kwargs: (object(), object())
    response = api._invoke_declared_tool_action(
        "sample.plugin", "web-search", "search", {"query": "hello"}
    )

    assert response == {
        "ok": True,
        "result": {"content": [{"type": "text", "text": "found"}]},
    }
    assert api.integration_connections.calls == [
        ("sample.plugin", "search-mcp", "web_search", {"query": "hello"})
    ]


def _integration_selection_api(tmp_path, *, cardinality="multiple"):
    tool_ref = ComponentRef("consumer.plugin", "web-search")
    integration_ref = ComponentRef("provider.plugin", "search")
    provider = SimpleNamespace(
        entry=SimpleNamespace(plugin_id="provider.plugin"),
        status="installed",
        manifest={
            "plugin": {"id": "provider.plugin", "name": "Provider"},
            "components": [{
                "id": "search",
                "type": "integration",
                "name": "Search",
                "integration_type": "web.search",
                "dependencies": [],
            }],
        },
    )
    consumer = SimpleNamespace(
        entry=SimpleNamespace(plugin_id="consumer.plugin"),
        status="installed",
        manifest={
            "plugin": {"id": "consumer.plugin", "name": "Consumer"},
            "components": [{
                "id": "web-search",
                "type": "tool",
                "name": "Web Search",
                "dependencies": [{
                    "plugin_id": integration_ref.plugin_id,
                    "component_id": integration_ref.component_id,
                }],
                "actions": [],
            }],
        },
    )
    catalog = resolve_components(
        SimpleNamespace(plugins=(provider, consumer)),
        enabled_components=[tool_ref, integration_ref],
    )
    api = BetterVRAMdAPI.__new__(BetterVRAMdAPI)
    api._build_integration_component_catalog = lambda: catalog
    api._resolve_installed_plugin_manifest = lambda _plugin_id: {
        "components": [{
            "id": "search",
            "type": "integration",
            "provides": [{
                "kind": "integration",
                "instances": {"cardinality": cardinality},
            }],
        }]
    }
    api.integration_config_store = IntegrationConfigStore(tmp_path / "integrations.json")
    return api, catalog, tool_ref, integration_ref


def test_multiple_cardinality_integration_requires_selection_when_multiple_instances_exist(tmp_path):
    api, catalog, _tool_ref, integration_ref = _integration_selection_api(tmp_path)
    personal = IntegrationInstanceRef(integration_ref, "personal")
    work = IntegrationInstanceRef(integration_ref, "work")
    api.integration_config_store.put_instance(catalog, personal, "web.search")
    api.integration_config_store.put_instance(catalog, work, "web.search")

    with pytest.raises(ActionAuthorizationError) as error:
        api._resolve_tool_integration_instance(
            tool_plugin_id="consumer.plugin",
            tool_component_id="web-search",
            integration_plugin_id="provider.plugin",
            integration_component_id="search",
            conversation_id=None,
        )

    assert getattr(error.value, "code", None) == "integration_selection_required"


def test_multiple_cardinality_integration_uses_global_and_chat_instance_selections(tmp_path):
    api, catalog, tool_ref, integration_ref = _integration_selection_api(tmp_path)
    personal = IntegrationInstanceRef(integration_ref, "personal")
    work = IntegrationInstanceRef(integration_ref, "work")
    api.integration_config_store.put_instance(catalog, personal, "web.search")
    api.integration_config_store.put_instance(catalog, work, "web.search")
    api.integration_config_store.set_selection(
        catalog, tool=tool_ref, integration=integration_ref, instance=personal
    )
    api.integration_config_store.set_selection(
        catalog, tool=tool_ref, integration=integration_ref,
        instance=work, chat_id="chat-work",
    )

    common = {
        "tool_plugin_id": "consumer.plugin",
        "tool_component_id": "web-search",
        "integration_plugin_id": "provider.plugin",
        "integration_component_id": "search",
    }
    _resolved_catalog, selected_global = api._resolve_tool_integration_instance(
        **common, conversation_id="chat-personal"
    )
    _resolved_catalog, selected_chat = api._resolve_tool_integration_instance(
        **common, conversation_id="chat-work"
    )

    assert selected_global == personal
    assert selected_chat == work


def test_single_cardinality_integration_still_rejects_multiple_instances(tmp_path):
    api, catalog, _tool_ref, integration_ref = _integration_selection_api(
        tmp_path, cardinality="single"
    )
    api.integration_config_store.put_instance(
        catalog, IntegrationInstanceRef(integration_ref, "first"), "web.search"
    )
    api.integration_config_store.put_instance(
        catalog, IntegrationInstanceRef(integration_ref, "second"), "web.search"
    )

    with pytest.raises(ActionAuthorizationError) as error:
        api._resolve_tool_integration_instance(
            tool_plugin_id="consumer.plugin",
            tool_component_id="web-search",
            integration_plugin_id="provider.plugin",
            integration_component_id="search",
            conversation_id=None,
        )

    assert getattr(error.value, "code", None) == "integration_instance_cardinality_invalid"


def test_declared_tool_action_rejects_arguments_before_mcp_dispatch():
    api = object.__new__(BetterVRAMdAPI)
    api._resolve_installed_plugin_manifest = lambda _plugin_id: {
        "components": [{
            "id": "web-search",
            "type": "tool",
            "actions": [{
                "id": "search",
                "input_schema": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                    "additionalProperties": False,
                },
                "integration": {
                    "plugin_id": "sample.plugin",
                    "component_id": "search-mcp",
                    "tool": "web_search",
                },
            }],
        }, {
            "id": "search-mcp",
            "type": "integration",
            "integration_type": "mcp.stdio",
        }]
    }

    class Connections:
        called = False

        def call_tool(self, *_args):
            self.called = True
            return {}

    api.integration_connections = Connections()
    from vramd.plugins.action_authorization import ActionAuthorizationError

    with pytest.raises(ActionAuthorizationError) as error:
        api._invoke_declared_tool_action(
            "sample.plugin", "web-search", "search", {"unexpected": True}
        )
    assert error.value.code == "tool_arguments_invalid"
    assert api.integration_connections.called is False


def test_retired_direct_plugin_invocation_endpoint_is_not_exposed(api_server):
    _, _, base = api_server
    status, payload = request_json(
        base + "/v1/plugins/actions/invoke",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "action_id": "run",
            "arguments": {},
        },
    )
    assert status == 404
    assert payload["error"]["message"] == "Endpoint not found."


def test_api_start_marks_incomplete_tool_events_interrupted(tmp_path):
    manager = FakeManager()
    manager.conversation_database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = manager.conversation_database.create_conversation("Interrupted Tool")
    event = manager.conversation_database.create_tool_event(
        conversation["id"],
        "sample.plugin",
        "sample_tool",
        "read",
        status="running",
        arguments={"path": "README.md"},
    )
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api.start()
    try:
        restored = manager.conversation_database.get_conversation(conversation["id"])
        saved = next(item for item in restored["tool_events"] if item["id"] == event["id"])
        assert saved["status"] == "interrupted"
        assert saved["error"]["code"] == "interrupted"
    finally:
        api.stop()



def test_chat_continuation_stream_rejects_client_supplied_context(api_server):
    _, _, base = api_server

    status, error = request_json(
        base + "/v1/chat/continuations/stream",
        method="POST",
        payload={
            "continuation_handle": "h" * 43,
            "conversation_id": "conversation-a",
            "stream": True,
            "messages": [{"role": "user", "content": "attacker-controlled"}],
        },
    )

    assert status == 400
    assert "requires only" in error["error"]["message"]


def test_chat_continuation_stream_accepts_exact_handoff_payload(api_server):
    _, api, base = api_server
    # Exercise the route's real request-shape checks, then let the missing
    # single-use handle fail at the continuation store boundary.
    api._worker_enabled = True

    status, error = request_json(
        base + "/v1/chat/continuations/stream",
        method="POST",
        payload={
            "continuation_handle": "h" * 43,
            "conversation_id": "conversation-a",
            "stream": True,
        },
    )

    assert status == 409
    assert error["error"]["code"] == "chat_continuation_unavailable"



def test_model_tool_dispatch_saves_the_original_call_identity(api_server, monkeypatch):
    from vramd.inference.base import InferenceToolCall
    from vramd.plugins.model_tool_catalog import ModelToolBinding, ModelToolCatalog

    manager, api, _base = api_server
    conversation = manager.conversation_database.create_conversation("Tool call dispatch")
    request_id = 744
    call = InferenceToolCall(
        id="call-json-dispatch",
        name="trusted-tool-name",
        arguments={"query": "open"},
    )
    api._queued_tool_catalogs[request_id] = ModelToolCatalog(
        definitions=(),
        _bindings={
            "trusted-tool-name": ModelToolBinding(
                plugin_id="sample.plugin",
                component_id="sample_tool",
                action_id="lookup",
            )
        },
    )
    api._queued_conversation_contexts[request_id] = {
        "conversation_id": conversation["id"],
        "functional_test_mode": False,
    }
    dispatched = []
    monkeypatch.setattr(
        api,
        "invoke_plugin_action",
        lambda *args, **kwargs: (
            dispatched.append((args, kwargs))
            or {"ok": True, "result": {"matches": 1}, "tool_event_id": "d" * 32}
        ),
    )

    outcomes = api.dispatch_model_tool_calls(request_id, [call])

    assert outcomes[0]["tool_call_id"] == "call-json-dispatch"
    assert dispatched[0][1]["tool_call_id"] == "call-json-dispatch"
    assert dispatched[0][1]["tool_name"] == "trusted-tool-name"


def test_native_worker_tool_call_dispatches_and_delivers_result(api_server, monkeypatch):
    _manager, api, _base = api_server
    submitted = []
    activity = []
    api._live_worker_turns.register_turn(
        request_id="41",
        turn_id="turn-native-41",
        submit_tool_result=submitted.append,
    )
    dispatched = []

    def dispatch(request_id, calls):
        dispatched.append((request_id, calls))
        return [{
            "tool_call_id": calls[0].id,
            "status": "completed",
            "result": {"temperature": 18},
            "tool_event_id": "a" * 32,
        }]

    monkeypatch.setattr(api, "dispatch_model_tool_calls", dispatch)
    api._handle_native_worker_tool_call(
        41,
        {
            "type": "tool_call",
            "turn_id": "turn-native-41",
            "sequence": 1,
            "tool_call_id": "call-weather",
            "name": "weather_lookup",
            "arguments": {"city": "Faro"},
        },
        lambda channel, payload: activity.append((channel, payload)),
    )

    assert dispatched[0][0] == 41
    assert dispatched[0][1][0].id == "call-weather"
    assert submitted == [{
        "turn_id": "turn-native-41",
        "tool_call_id": "call-weather",
        "status": "completed",
        "content": '{"temperature":18}',
        "summary_enabled": False,
        "tool_event_id": "a" * 32,
    }]
    assert [item[0] for item in activity] == ["tool_activity", "tool_activity"]
    assert [item[1]["status"] for item in activity] == ["running", "completed"]
    assert activity[0][1]["activity_id"] == activity[1][1]["activity_id"]
    assert activity[0][1]["turn_id"] == "turn-native-41"
    assert activity[1][1]["tool_event_id"] == "a" * 32


def test_native_worker_tool_call_registers_pending_approval(api_server, monkeypatch):
    _manager, api, _base = api_server
    submitted = []
    activity = []
    api._live_worker_turns.register_turn(
        request_id="42",
        turn_id="turn-native-42",
        submit_tool_result=submitted.append,
    )
    approval = {"request_id": "approval-42", "scope": "chat"}

    monkeypatch.setattr(
        api,
        "dispatch_model_tool_calls",
        lambda _request_id, calls: [{
            "tool_call_id": calls[0].id,
            "status": "awaiting_approval",
            "approval_request": approval,
            "tool_event_id": "b" * 32,
        }],
    )
    api._handle_native_worker_tool_call(
        42,
        {
            "type": "tool_call",
            "turn_id": "turn-native-42",
            "tool_call_id": "call-approved",
            "name": "file_read",
            "arguments": {"path": "notes.txt"},
        },
        lambda channel, payload: activity.append((channel, payload)),
    )

    assert submitted == []
    assert api._live_worker_turns.pending_approval_count("turn-native-42") == 1
    assert [item[1]["status"] for item in activity] == ["running", "awaiting_approval"]
    assert activity[0][1]["activity_id"] == activity[1][1]["activity_id"]
    assert activity[1][1]["approval_request"] == approval
    assert api._live_worker_turns.deliver_approval_result(
        request_id="approval-42",
        tool_event_id="b" * 32,
        status="completed",
        content='{"ok":true}',
    )
    assert submitted == [{
        "turn_id": "turn-native-42",
        "tool_call_id": "call-approved",
        "status": "completed",
        "content": '{"ok":true}',
        "summary_enabled": False,
        "tool_event_id": "b" * 32,
    }]


def test_native_worker_approval_resolution_reports_live_turn_resume(api_server, monkeypatch):
    _manager, api, _base = api_server
    tool_event_id = "c" * 32
    turn_id = "turn-native-approval"
    event = {
        "id": tool_event_id,
        "conversation_id": "native-approval-chat",
        "status": "awaiting_approval",
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "action_id": "read",
        "arguments": {"path": "notes.txt"},
        "request_id": "43",
    }

    class ApprovalDatabase:
        def get_tool_event(self, event_id):
            assert event_id == tool_event_id
            return dict(event)

        def update_tool_event(self, _scope_id, event_id, status, *, error=None):
            assert event_id == tool_event_id
            event["status"] = status
            if error is not None:
                event["error"] = error
            return dict(event)

    _manager.conversation_database = ApprovalDatabase()
    api.plugin_tool_availability.require_available = lambda *_args: None
    api.plugin_action_authorization.approve_once_for_context = lambda *_args: "approval-token"
    delivered = []
    api._live_worker_turns.register_turn(
        request_id="43",
        turn_id=turn_id,
        submit_tool_result=delivered.append,
    )
    api._live_worker_turns.register_approval(
        request_id="43",
        approval_request_id="approval-43",
        tool_event_id=tool_event_id,
        turn_id=turn_id,
        tool_call_id="call-approval-43",
    )

    def invoke(*_args, **_kwargs):
        event["status"] = "completed"
        return {"ok": True, "result": {"read": "contents"}}

    monkeypatch.setattr(api, "invoke_plugin_action", invoke)
    resolved = api.resolve_plugin_approval("approval-43", tool_event_id, "allow_once")

    assert resolved["worker_turn_resumed"] is True
    assert "continuation_handle" not in resolved
    assert delivered == [{
        "turn_id": turn_id,
        "tool_call_id": "call-approval-43",
        "status": "completed",
        "content": '{"read":"contents"}',
        "summary_enabled": False,
        "tool_event_id": tool_event_id,
    }]


def test_pending_approval_lazily_attaches_persistent_runtime_owner(api_server, monkeypatch):
    _manager, api, _base = api_server
    tool_event_id = "d" * 32
    calls = []
    resolved_event = {
        "id": tool_event_id,
        "conversation_id": "approval-after-restart",
        "status": "completed",
    }

    class Owner:
        def resolve_tool_approval(self, request_id, event_id, decision):
            calls.append((request_id, event_id, decision))
            return {
                "status": "completed",
                "outcome": {
                    "ok": True,
                    "status": "completed",
                    "result": {"resumed": True},
                },
                "tool_event": dict(resolved_event),
            }

    api.installation_manager_state_store = SimpleNamespace(
        path="runtime-owner-state.json"
    )
    api._toolbox_lifecycle_owner = None
    api._toolbox_runtime_owner = None
    owner = Owner()
    monkeypatch.setattr(api, "_get_toolbox_runtime_owner", lambda: owner)

    resolved = api.resolve_plugin_approval(
        "approval-after-restart", tool_event_id, "allow_once"
    )

    assert calls == [("approval-after-restart", tool_event_id, "allow_once")]
    assert resolved["status"] == "completed"
    assert resolved["outcome"]["result"] == {"resumed": True}


def test_tool_cancellation_lazily_attaches_persistent_runtime_owner(api_server, monkeypatch):
    _manager, api, _base = api_server
    calls = []

    class Owner:
        def cancel_tool_action(self, conversation_id, event_id):
            calls.append((conversation_id, event_id))
            return {"cancelled": True}

    api.installation_manager_state_store = SimpleNamespace(
        path="runtime-owner-state.json"
    )
    api._toolbox_lifecycle_owner = None
    api._toolbox_runtime_owner = None
    owner = Owner()
    monkeypatch.setattr(api, "_get_toolbox_runtime_owner", lambda: owner)
    api._tool_operation_control = SimpleNamespace(
        cancel_plugin_action=lambda *_args: pytest.fail(
            "API-local cancellation control must not be used"
        )
    )

    result = api.cancel_plugin_action("conversation-after-restart", "a" * 32)

    assert calls == [("conversation-after-restart", "a" * 32)]
    assert result == {"cancelled": True}


def test_tool_force_quit_lazily_attaches_persistent_runtime_owner(api_server, monkeypatch):
    _manager, api, _base = api_server
    calls = []

    class Owner:
        def force_quit_tool_action(self, conversation_id, event_id):
            calls.append((conversation_id, event_id))
            return {"force_quit": True}

    api.installation_manager_state_store = SimpleNamespace(
        path="runtime-owner-state.json"
    )
    api._toolbox_lifecycle_owner = None
    api._toolbox_runtime_owner = None
    owner = Owner()
    monkeypatch.setattr(api, "_get_toolbox_runtime_owner", lambda: owner)
    api._tool_operation_control = SimpleNamespace(
        force_quit_plugin_action=lambda *_args: pytest.fail(
            "API-local Force Quit control must not be used"
        )
    )

    result = api.force_quit_plugin_action("conversation-after-restart", "b" * 32)

    assert calls == [("conversation-after-restart", "b" * 32)]
    assert result == {"force_quit": True}


def test_toolbox_auto_start_settings_api_reads_and_persists_master_switch(api_server, tmp_path):
    from vramd.plugins.tool_availability import ToolAvailabilityStore

    _manager, api, base = api_server
    api.plugin_tool_availability_store = ToolAvailabilityStore(tmp_path / "tool-availability.sqlite3")

    status, initial = request_json(base + "/v1/plugins/settings")
    assert status == 200
    assert initial["data"] == {"auto_start_enabled": False}

    status, enabled = request_json(
        base + "/v1/plugins/settings",
        method="POST",
        payload={"auto_start_enabled": True},
    )
    assert status == 200
    assert enabled["data"] == {"auto_start_enabled": True}

    status, persisted = request_json(base + "/v1/plugins/settings")
    assert status == 200
    assert persisted["data"] == {"auto_start_enabled": True}

    status, error = request_json(
        base + "/v1/plugins/settings",
        method="POST",
        payload={"auto_start_enabled": "true"},
    )
    assert status == 400
    assert "boolean" in error["error"]["message"]



def test_native_worker_tool_call_passes_effective_summary_preference(api_server, monkeypatch):
    from types import SimpleNamespace

    _manager, api, _base = api_server
    submitted = []
    api._live_worker_turns.register_turn(
        request_id="43",
        turn_id="turn-native-43",
        submit_tool_result=submitted.append,
    )
    api._queued_tool_catalogs[43] = SimpleNamespace(
        resolve=lambda function_name: (
            SimpleNamespace(plugin_id="sample.plugin", component_id="sample_tool")
            if function_name == "trusted-tool-name" else None
        )
    )
    inventory = [{
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "summary_enabled": True,
    }]
    monkeypatch.setattr(api, "list_plugin_tools", lambda *_args: inventory)
    monkeypatch.setattr(
        api, "dispatch_model_tool_calls",
        lambda _request_id, calls: [{
            "tool_call_id": calls[0].id,
            "status": "completed",
            "result": {"value": "result"},
        }],
    )

    api._handle_native_worker_tool_call(
        43,
        {
            "type": "tool_call",
            "turn_id": "turn-native-43",
            "tool_call_id": "call-enabled",
            "name": "trusted-tool-name",
            "arguments": {},
        },
        lambda *_args: None,
    )

    assert submitted[0]["summary_enabled"] is True
    inventory[0]["summary_enabled"] = False
    assert api._tool_result_summary_enabled("sample.plugin", "sample_tool") is False
    inventory[0]["summary_enabled"] = True
    assert api._tool_result_summary_enabled("sample.plugin", "sample_tool") is True


def test_tool_summary_preference_without_manifest_field_defaults_disabled(api_server, monkeypatch):
    _manager, api, _base = api_server
    inventory = [{
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "summary_enabled": False,
    }]
    monkeypatch.setattr(api, "list_plugin_tools", lambda *_args: inventory)

    assert api._tool_result_summary_enabled("sample.plugin", "sample_tool") is False
    inventory[0]["summary_enabled"] = True
    assert api._tool_result_summary_enabled("sample.plugin", "sample_tool") is True



def test_tool_summary_preference_api_resolves_manifest_default_and_user_override(api_server, monkeypatch):
    _manager, api, base = api_server
    manifest = {
        "plugin": {"id": "sample.plugin", "name": "Sample"},
        "components": [{
            "id": "sample_tool",
            "type": "tool",
            "name": "Sample Tool",
            "summary_enabled": True,
        }],
    }
    monkeypatch.setattr(
        api._toolbox_context,
        "discover_plugins",
        lambda *_args: SimpleNamespace(plugins=(SimpleNamespace(
            status="installed",
            manifest=manifest,
            entry=SimpleNamespace(plugin_id="sample.plugin"),
        ),)),
    )

    status, overridden = request_json(
        base + "/v1/plugins/tools/summary-preference",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "summary_enabled": False,
        },
    )
    assert status == 200
    assert overridden["data"] == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "summary_enabled_default": True,
        "summary_enabled_override": False,
        "summary_enabled": False,
    }

    status, restored = request_json(
        base + "/v1/plugins/tools/summary-preference",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "summary_enabled": None,
        },
    )
    assert status == 200
    assert restored["data"]["summary_enabled_default"] is True
    assert restored["data"]["summary_enabled_override"] is None
    assert restored["data"]["summary_enabled"] is True

    status, invalid = request_json(
        base + "/v1/plugins/tools/summary-preference",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "summary_enabled": "true",
        },
    )
    assert status == 400
    assert "boolean or null" in invalid["error"]["message"]


def test_tool_list_exposes_manifest_default_effective_value_and_override(api_server, monkeypatch):
    _manager, api, base = api_server
    manifest = {
        "plugin": {"id": "sample.plugin", "name": "Sample"},
        "components": [{
            "id": "sample_tool",
            "type": "tool",
            "name": "Sample Tool",
            "summary_enabled": True,
        }],
    }
    installed = SimpleNamespace(
        status="installed",
        entry=SimpleNamespace(plugin_id="sample.plugin"),
        manifest=manifest,
    )
    monkeypatch.setattr(
        api._toolbox_context,
        "discover_plugins",
        lambda *_args: SimpleNamespace(plugins=(installed,)),
    )
    api.plugin_tool_availability = SimpleNamespace(
        review=lambda *_args: {
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "any_chat_authorized": False,
            "global_enabled": True,
            "dependencies_ready": True,
            "dependency_details": [],
            "integration_selection_ready": True,
            "integration_selection_required": False,
            "integration_selection_status": "not_required",
            "runtime_ready": True,
            "effective_global_selection_available": True,
            "effective_global_available": True,
            "availability_reasons": [],
        }
    )
    api._toolbox_context.tool_availability = api.plugin_tool_availability
    api.plugin_tool_summary_preferences.set_override(
        "sample.plugin", "sample_tool", False
    )

    status, response = request_json(base + "/v1/plugins/tools")

    assert status == 200
    assert response["data"] == [{
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "any_chat_authorized": False,
        "global_enabled": True,
        "dependencies_ready": True,
        "dependency_details": [],
        "integration_selection_ready": True,
        "integration_selection_required": False,
        "integration_selection_status": "not_required",
        "runtime_ready": True,
        "effective_global_selection_available": True,
        "effective_global_available": True,
        "availability_reasons": [],
        "runtime_required": False,
        "name": "Sample Tool",
        "plugin_name": "Sample",
        "summary_enabled_default": True,
        "summary_enabled_override": False,
        "summary_enabled": False,
    }]


def test_plugin_component_readiness_api_exposes_blocker_chain(api_server, monkeypatch):
    _manager, api, base = api_server
    tool_ref = ComponentRef("sample.plugin", "sample_tool")
    integration_ref = ComponentRef("sample.plugin", "sample_integration")
    service_ref = ComponentRef("sample.plugin", "sample_service")
    components = [
        {"id": "sample_tool", "type": "tool", "name": "Sample Tool",
         "dependencies": [{"plugin_id": "sample.plugin", "component_id": "sample_integration"}]},
        {"id": "sample_integration", "type": "integration", "name": "Sample Integration",
         "dependencies": [{"plugin_id": "sample.plugin", "component_id": "sample_service"}]},
        {"id": "sample_service", "type": "service", "name": "Sample Service", "dependencies": []},
    ]
    catalog = resolve_components(
        SimpleNamespace(plugins=(SimpleNamespace(
            status="installed",
            entry=SimpleNamespace(plugin_id="sample.plugin"),
            manifest={"plugin": {"name": "Sample"}, "components": components},
        ),)),
        enabled_components=[tool_ref, integration_ref, service_ref],
    )
    monkeypatch.setattr(api, "_build_integration_component_catalog", lambda: catalog)

    status, response = request_json(base + "/v1/plugins/components")

    assert status == 200
    tool_state = next(
        item for item in response["data"]
        if item["plugin_id"] == "sample.plugin" and item["component_id"] == "sample_tool"
    )
    integration_state = tool_state["dependencies"][0]
    service_state = integration_state["dependencies"][0]
    assert tool_state["status"] == "blocked"
    assert integration_state["status"] == "blocked"
    assert service_state["status"] == "blocked"
    assert service_state["error"] == "service_not_running"


def test_application_startup_autostarts_each_eligible_tool_and_continues_after_failure(api_server, monkeypatch):
    _manager, api, _base = api_server
    plugins = (
        SimpleNamespace(
            status="installed",
            entry=SimpleNamespace(plugin_id="first.plugin"),
            manifest={"components": [
                {"id": "first.tool", "type": "tool"},
                {"id": "second.tool", "type": "tool"},
                {"id": "first.integration", "type": "integration"},
            ]},
        ),
        SimpleNamespace(
            status="installed",
            entry=SimpleNamespace(plugin_id="failing.plugin"),
            manifest={"components": [{"id": "failing.tool", "type": "tool"}]},
        ),
        SimpleNamespace(
            status="installed",
            entry=SimpleNamespace(plugin_id="last.plugin"),
            manifest={"components": [{"id": "last.tool", "type": "tool"}]},
        ),
        SimpleNamespace(
            status="installed",
            entry=SimpleNamespace(plugin_id="idle.plugin"),
            manifest={"components": [{"id": "idle.tool", "type": "tool"}]},
        ),
        SimpleNamespace(
            status="installed",
            entry=SimpleNamespace(plugin_id="disabled.plugin"),
            manifest={"components": [{"id": "disabled.tool", "type": "tool"}]},
        ),
        SimpleNamespace(
            status="broken",
            entry=SimpleNamespace(plugin_id="broken.plugin"),
            manifest={"components": [{"id": "broken.tool", "type": "tool"}]},
        ),
    )
    monkeypatch.setattr(
        "vramd.api.server.discover_installed_plugins",
        lambda *_args: SimpleNamespace(plugins=plugins),
    )

    class SettingsStore:
        def get_auto_start_enabled(self):
            return True

    class AvailabilityService:
        def review(self, plugin_id, _component_id):
            # Mirrors the installation-aware availability service. In
            # particular, Auto-start must not read the store's "default"
            # installation row directly.
            return {"global_enabled": plugin_id != "disabled.plugin"}

    class ConfigStore:
        configs = {
            "first.plugin": {"bettervramd_auto_start_tools": {
                "first.tool": True, "second.tool": True,
            }},
            "failing.plugin": {"bettervramd_auto_start_tools": {"failing.tool": True}},
            "last.plugin": {"bettervramd_auto_start_tools": {"last.tool": True}},
            "idle.plugin": {"bettervramd_auto_start_tools": {"idle.tool": False}},
            "disabled.plugin": {"bettervramd_auto_start_tools": {"disabled.tool": True}},
            "broken.plugin": {"bettervramd_auto_start_tools": {"broken.tool": True}},
        }

        def get_config(self, plugin_id):
            return self.configs[plugin_id]

    class Runtime:
        def __init__(self):
            self.started = []

        def is_active(self, _plugin_id):
            return False

        def start(self, plugin_id, *, tool_component_ids=None):
            self.started.append((plugin_id, tool_component_ids))
            if (
                plugin_id == "failing.plugin"
                or (plugin_id == "first.plugin" and tool_component_ids == ["second.tool"])
            ):
                raise RuntimeError("fixture startup failure")

        def stop_all(self):
            return None

    runtime = Runtime()
    api.plugin_tool_availability_store = SettingsStore()
    api.plugin_tool_availability = AvailabilityService()
    api.plugin_config_store = ConfigStore()
    api.plugin_runtime_service = runtime
    # Auto-start is owned by ToolboxApplicationRuntime. Replace its narrow
    # startup capability directly rather than patching the API compatibility
    # adapter, which must not regain ownership of the callback.
    application_runtime = api._get_toolbox_application_runtime()
    application_runtime.start_tool_components = runtime.start

    api.start_auto_start_tools()

    assert runtime.started == [
        ("first.plugin", ["first.tool"]),
        ("first.plugin", ["second.tool"]),
        ("failing.plugin", ["failing.tool"]),
        ("last.plugin", ["last.tool"]),
    ]
    assert api._component_plugin_start_failures["first.plugin"] == (
        "Auto-start failures: second.tool: fixture startup failure"
    )


def test_application_startup_skips_plugins_when_global_autostart_is_disabled(api_server, monkeypatch):
    _manager, api, _base = api_server

    class SettingsStore:
        def get_auto_start_enabled(self):
            return False

    def unexpected_discovery(*_args):
        raise AssertionError("plugin discovery must not run while Auto-start is disabled")

    monkeypatch.setattr("vramd.api.server.discover_installed_plugins", unexpected_discovery)
    api.plugin_tool_availability_store = SettingsStore()
    api.start_auto_start_tools()


def test_api_stop_releases_managed_service_processes():
    class FakeManagedServiceRuntime:
        def __init__(self):
            self.stop_calls = 0

        def stop_all(self):
            self.stop_calls += 1

    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api._toolbox_lifecycle_owner = api._get_toolbox_application_runtime()
    runtime = FakeManagedServiceRuntime()
    api.managed_service_runtime = runtime

    api.stop()

    assert runtime.stop_calls == 1


def test_api_startup_recovers_committed_plugin_removal(tmp_path):
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api.plugin_root = tmp_path / "plugins"
    api.plugin_root.mkdir()
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    api.plugin_registry.register_installation("sample.plugin", "1.0.0")
    package = api.plugin_root / "sample.plugin"
    package.mkdir()
    (package / "payload.txt").write_text("package", encoding="utf-8")
    api.installation_manager_state_store = InstallationManagerStateStore(
        tmp_path / "installation-manager.json"
    )

    graph = api.installation_manager_state_store.read_state()
    plan = build_uninstall_preview_plan(
        package_id="sample.plugin",
        state_snapshot={
            key: graph[key]
            for key in ("providers", "consumers", "resources", "user_intents")
        },
    )
    operation = api.installation_manager_state_store.create_operation_from_plan(plan)
    api.installation_manager_state_store.transition_operation(
        operation["operation_id"], "applying"
    )
    quarantine = api.plugin_root / ".bvrplugin-uninstall-sample.plugin-recovery"
    package.rename(quarantine)
    info = quarantine.lstat()
    identity = [info.st_dev, info.st_ino, __import__("stat").S_IFMT(info.st_mode)]
    api.installation_manager_state_store.commit_remove_operation(
        operation["operation_id"],
        remove_consumer_edge_ids=[],
        expected_graph_digest=manager_graph_snapshot_digest(graph),
        commit_step={
            "step_id": "manager_graph_remove_commit",
            "action": "commit_manager_dependency_graph_removal",
            "resource_ids": [],
            "status": "completed",
            "result": {
                "package_id": "sample.plugin",
                "quarantine_path": str(quarantine),
                "quarantine_identity": identity,
                "data_policy": "retain",
            },
            "compensation": None,
        },
    )

    api._recover_installation_manager_state()

    assert api.plugin_registry.get_entry("sample.plugin") is None
    assert not quarantine.exists()
    recovered = next(
        item for item in api.installation_manager_state_store.read_state()["operations"]
        if item["operation_id"] == operation["operation_id"]
    )
    assert recovered["phase"] == "complete"


def test_api_startup_defers_credential_cleanup_when_secret_service_is_unavailable(
    tmp_path, caplog
):
    from vramd.plugins.credentials import PluginCredentialError

    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api.plugin_root = tmp_path / "plugins"
    api.plugin_root.mkdir()
    api.plugin_registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    api.plugin_registry.register_installation("sample.plugin", "1.0.0")
    package = api.plugin_root / "sample.plugin"
    package.mkdir()
    (package / "payload.txt").write_text("package", encoding="utf-8")
    api.installation_manager_state_store = InstallationManagerStateStore(
        tmp_path / "installation-manager.json"
    )

    cleanup_calls = {"config": 0, "credentials": 0}

    class ConfigStore:
        def _delete_plugin_config_after_uninstall(self, _plugin_id):
            cleanup_calls["config"] += 1
            return None

    class UnavailableCredentialStore:
        def _delete_plugin_credentials_after_uninstall(self, _plugin_id):
            cleanup_calls["credentials"] += 1
            raise PluginCredentialError(
                "secure_store_unavailable",
                "Native Secret Service is unavailable.",
            )

    api.plugin_config_store = ConfigStore()
    api.plugin_credential_store = UnavailableCredentialStore()

    graph = api.installation_manager_state_store.read_state()
    plan = build_uninstall_preview_plan(
        package_id="sample.plugin",
        state_snapshot={
            key: graph[key]
            for key in ("providers", "consumers", "resources", "user_intents")
        },
        data_policy="delete",
    )
    operation = api.installation_manager_state_store.create_operation_from_plan(plan)
    api.installation_manager_state_store.transition_operation(
        operation["operation_id"], "applying"
    )
    quarantine = api.plugin_root / ".bvrplugin-uninstall-sample.plugin-recovery"
    package.rename(quarantine)
    info = quarantine.lstat()
    identity = [info.st_dev, info.st_ino, __import__("stat").S_IFMT(info.st_mode)]
    api.installation_manager_state_store.commit_remove_operation(
        operation["operation_id"],
        remove_consumer_edge_ids=[],
        expected_graph_digest=manager_graph_snapshot_digest(graph),
        commit_step={
            "step_id": "manager_graph_remove_commit",
            "action": "commit_manager_dependency_graph_removal",
            "resource_ids": [],
            "status": "completed",
            "result": {
                "package_id": "sample.plugin",
                "quarantine_path": str(quarantine),
                "quarantine_identity": identity,
                "data_policy": "delete",
            },
            "compensation": None,
        },
    )

    with caplog.at_level("WARNING", logger="vramd.api.server"):
        api._recover_installation_manager_state()

    recovered = next(
        item for item in api.installation_manager_state_store.read_state()["operations"]
        if item["operation_id"] == operation["operation_id"]
    )
    assert recovered["phase"] == "cleanup_pending"
    assert recovered["pending_work"]
    assert "Credential cleanup for sample.plugin remains pending" in caplog.text
    assert "ERROR" not in caplog.text
    assert api.plugin_registry.get_entry("sample.plugin") is None
    assert not quarantine.exists()

    # A subsequent install may reuse the same plugin id while credential
    # cleanup for the old uninstall remains pending. Replaying that old
    # operation must not unregister the replacement.
    replacement_package = tmp_path / "replacement.bvrplugin"
    replacement_package.write_bytes(_plugin_package_bytes(version="2.0.0"))
    installed = PackageManagementService(
        registry=api.plugin_registry,
        plugin_root=api.plugin_root,
        state_store=api.installation_manager_state_store,
    ).install_package(replacement_package)
    assert installed["id"] == "sample.plugin"
    assert installed["version"] == "2.0.0"
    replacement = api.plugin_root / "sample.plugin"
    assert (replacement / "payload" / "readme.txt").read_bytes() == b"Package payload"
    # Simulate the old recovery bug, which removed this newly installed
    # package's registry entry while leaving its package directory in place.
    assert api.plugin_registry.unregister_installation("sample.plugin")
    with caplog.at_level("WARNING", logger="vramd.api.server"):
        api._recover_installation_manager_state()
    assert api.plugin_registry.get_entry("sample.plugin").plugin_version == "2.0.0"
    assert (replacement / "payload" / "readme.txt").read_bytes() == b"Package payload"
    assert cleanup_calls == {"config": 1, "credentials": 1}
    assert "old credential/configuration cleanup was superseded and retained" in caplog.text
    recovered = next(
        item for item in api.installation_manager_state_store.read_state()["operations"]
        if item["operation_id"] == operation["operation_id"]
    )
    assert recovered["phase"] == "complete"
    assert recovered["pending_work"] == []
    assert recovered["outcome"] == "package_removal_cleanup_superseded_by_reinstall"

    # A subsequent startup must not retry or warn about the superseded cleanup.
    caplog.clear()
    with caplog.at_level("WARNING", logger="vramd.api.server"):
        api._recover_installation_manager_state()
    assert "superseded and retained" not in caplog.text
    assert cleanup_calls == {"config": 1, "credentials": 1}
    assert api.plugin_registry.get_entry("sample.plugin").plugin_version == "2.0.0"
    assert (replacement / "payload" / "readme.txt").read_bytes() == b"Package payload"


def test_api_launches_integration_after_service_and_injects_provider_endpoint(
    tmp_path, monkeypatch
):
    import sys
    from types import SimpleNamespace

    import vramd.api.server as api_server_module
    from vramd.plugins.integration_process import spawn_bubblewrap_integration

    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    api.plugin_registry = PluginRegistry(tmp_path / "registry.json")
    api.installation_manager_state_store = InstallationManagerStateStore(
        tmp_path / "installation-manager.json"
    )
    package_root = tmp_path / "web-search"
    package_root.mkdir()
    (package_root / "integration.py").write_text("pass\n", encoding="utf-8")
    manifest_path = (
        Path(__file__).resolve().parents[1]
        / "packages" / "web-search" / "manifest.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    provider_root = tmp_path / "provider-environment"
    bin_directory = provider_root / "bin"
    purelib = provider_root / "lib" / "python3.14" / "site-packages"
    platlib = provider_root / "lib64" / "python3.14" / "site-packages"
    bin_directory.mkdir(parents=True)
    purelib.mkdir(parents=True)
    platlib.mkdir(parents=True)
    provider_environment = SimpleNamespace(
        path=provider_root,
        python_executable=bin_directory / "python",
        purelib=purelib,
        platlib=platlib,
    )
    api.plugin_root = tmp_path
    installed = SimpleNamespace(
        status="installed",
        entry=SimpleNamespace(plugin_id="web.search", install_dir="web-search"),
        manifest=manifest,
    )
    monkeypatch.setattr(
        integration_process_runtime_module,
        "discover_installed_plugins",
        lambda *_args, **_kwargs: SimpleNamespace(plugins=[installed]),
    )
    state = {
        "providers": [{
            "installation_id": "prv_web_search_engine",
            "provider_id": "org.bettervramd.web-search.engine",
            "kind": "service",
            "lifecycle_state": "installed",
            "verification_status": "verified",
        }, {
            "installation_id": "prv_web_search_integration_python",
            "provider_id": "org.bettervramd.web-search.integration-python",
            "kind": "python-runtime",
            "lifecycle_state": "installed",
            "verification_status": "verified",
        }],
        "consumers": [],
        "resources": [],
    }
    monkeypatch.setattr(
        api.installation_manager_state_store,
        "read_state",
        lambda: state,
    )
    monkeypatch.setattr(
        integration_process_runtime_module,
        "resolve_integration_python_provider",
        lambda **_kwargs: SimpleNamespace(environment=provider_environment),
    )
    service_calls = []
    api._managed_component_runtime.start_service_dependencies = (
        lambda plugin_id, component_id, *_identity: {
            "prv_web_search_engine": "http://127.0.0.1:8123"
        }
    )
    api._managed_component_runtime.stop_service_dependencies = (
        lambda plugin_id, component_id, *_identity: service_calls.append((plugin_id, component_id))
    )

    class Launcher:
        def __init__(self):
            self.environment = None
            self.policy = None
            self.spec = None
            self.credential_names = ()

        def launch(self, spec, policy, *, environment=None, credentials=None):
            self.spec = spec
            self.policy = policy
            self.environment = dict(environment or {})
            self.credential_names = credentials.names
            credentials.close()
            return spawn_bubblewrap_integration((
                sys.executable, "-u", "-c", "import time; time.sleep(60)"
            ))

    launcher = Launcher()
    api._managed_service_launcher = launcher

    instance_ref = IntegrationInstanceRef(
        ComponentRef("web.search", "searxng-mcp"), "primary"
    )
    api.plugin_credential_store = object()
    api._integration_component_catalog.build = lambda: object()
    api.integration_config_store.list_instances_for_component = (
        lambda _catalog, _component: (
            SimpleNamespace(
                instance=SimpleNamespace(ref=instance_ref),
                credential_bindings=(("api_token", "opaque-reference"),),
            ),
        )
    )
    api.integration_config_store.resolve_credentials = (
        lambda _catalog, ref, _store: ResolvedIntegrationCredentials(
            {"api_token": bytearray(b"private-smoke-secret")},
            instance_ref=ref,
        )
    )
    effective_config = {"endpoint": "https://one.example", "options": {"timeout": 3}}
    fingerprint = IntegrationConfigStore.effective_config_fingerprint(effective_config)
    process = api.start_integration_process(
        "web.search", "searxng-mcp", instance_ref, effective_config, fingerprint
    )

    assert f"web.search/searxng-mcp/primary/{fingerprint}" in api._managed_integration_processes
    assert process.poll() is None
    assert launcher.credential_names == ("api_token",)
    assert "private-smoke-secret" not in repr(launcher.environment)
    assert launcher.environment == {
        "BETTER_VRAMD_INTEGRATION_CONFIG": (
            '{"endpoint":"https://one.example","options":{"timeout":3}}'
        ),
        "BETTER_VRAMD_SERVICE_ENDPOINTS": (
            '{"org.bettervramd.web-search.engine":"http://127.0.0.1:8123"}'
        )
    }
    assert launcher.spec.provider_environment_root == str(provider_root)
    assert launcher.spec.dependency_root is None
    assert launcher.policy.filesystem == ()
    assert launcher.policy.network_access is True
    assert launcher.policy.environment_variables == (
        "BETTER_VRAMD_INTEGRATION_CONFIG",
        "BETTER_VRAMD_SERVICE_ENDPOINTS",
    )

    with api.integration_mutation_guard("web.search"):
        assert process.poll() is not None
        with pytest.raises(RuntimeError, match="package is being updated or removed"):
            api.start_integration_process("web.search", "searxng-mcp")

    assert service_calls == [("web.search", "searxng-mcp")]


def test_api_shutdown_stops_integration_processes_before_managed_services():
    manager = FakeManager()
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    # The test owns an embedded runtime explicitly; production Runtime Owner
    # shutdown remains delegated to the application manager.
    api._toolbox_lifecycle_owner = api._get_toolbox_application_runtime()
    events = []

    class FakeManagedServiceRuntime:
        def stop_all(self):
            events.append("service")

    api.managed_service_runtime = FakeManagedServiceRuntime()
    api._managed_integration_processes["web.search/searxng-mcp"] = SimpleNamespace(
        stop=lambda: events.append("integration")
    )

    api.stop()

    assert events == ["integration", "service"]



def test_tool_dependency_review_reports_blocked_service_chain(tmp_path):
    api = BetterVRAMdAPI.__new__(BetterVRAMdAPI)
    tool = {
        "id": "web-search",
        "type": "tool",
        "dependencies": [{"plugin_id": "web.search", "component_id": "searxng-mcp"}],
    }
    components = [
        tool,
        {
            "id": "searxng-mcp",
            "type": "integration",
            "dependencies": [{"plugin_id": "web.search", "component_id": "searxng-engine"}],
        },
        {"id": "searxng-engine", "type": "service", "dependencies": []},
    ]
    refs = [
        ComponentRef("web.search", "web-search"),
        ComponentRef("web.search", "searxng-mcp"),
        ComponentRef("web.search", "searxng-engine"),
    ]
    catalog = resolve_components(
        SimpleNamespace(plugins=(SimpleNamespace(
            status="installed",
            entry=SimpleNamespace(plugin_id="web.search"),
            manifest={"plugin": {"name": "Web Search"}, "components": components},
        ),)),
        enabled_components=refs,
    )
    api._build_integration_component_catalog = lambda: catalog
    api.integration_config_store = SimpleNamespace(
        resolve_selection=lambda *_args, **_kwargs: SimpleNamespace(
            status="blocked", source=None, selected=None, error="Service is not running."
        )
    )

    result = api._tool_dependency_review("web.search", "web-search", tool, None)

    assert result["ready"] is False
    assert result["activation_ready"] is True
    assert result["selection_ready"] is False
    assert result["selection_required"] is True
    assert result["selection_status"] == "blocked"
    integration = result["details"][0]
    assert integration["name"] == "searxng-mcp"
    assert integration["status"] == "blocked"
    assert integration["blockers"][0]["component_id"] == "searxng-engine"
    assert integration["blockers"][0]["error"] == "service_not_running"
    assert integration["selection"]["status"] == "blocked"


def test_tool_dependency_review_reports_missing_and_cyclic_components(tmp_path):
    api = BetterVRAMdAPI.__new__(BetterVRAMdAPI)
    tool = {
        "id": "sample-tool",
        "type": "tool",
        "dependencies": [{"plugin_id": "sample.plugin", "component_id": "missing-integration"}],
    }
    missing_catalog = resolve_components(
        SimpleNamespace(plugins=(SimpleNamespace(
            status="installed",
            entry=SimpleNamespace(plugin_id="sample.plugin"),
            manifest={"plugin": {"name": "Sample"}, "components": [tool]},
        ),)),
        enabled_components=[ComponentRef("sample.plugin", "sample-tool")],
    )
    api._build_integration_component_catalog = lambda: missing_catalog
    api.integration_config_store = SimpleNamespace(resolve_selection=lambda *_args, **_kwargs: None)

    missing = api._tool_dependency_review("sample.plugin", "sample-tool", tool, None)
    assert missing["ready"] is False
    assert missing["activation_ready"] is False
    assert missing["details"][0]["status"] == "missing"
    assert missing["details"][0]["error"] == "dependency_missing"

    integration = {
        "id": "sample-integration",
        "type": "integration",
        "dependencies": [{"plugin_id": "sample.plugin", "component_id": "sample-tool"}],
    }
    cyclic_tool = {
        **tool,
        "dependencies": [{"plugin_id": "sample.plugin", "component_id": "sample-integration"}],
    }
    refs = [
        ComponentRef("sample.plugin", "sample-tool"),
        ComponentRef("sample.plugin", "sample-integration"),
    ]
    cyclic_catalog = resolve_components(
        SimpleNamespace(plugins=(SimpleNamespace(
            status="installed",
            entry=SimpleNamespace(plugin_id="sample.plugin"),
            manifest={"plugin": {"name": "Sample"}, "components": [cyclic_tool, integration]},
        ),)),
        enabled_components=refs,
    )
    api._build_integration_component_catalog = lambda: cyclic_catalog
    api.integration_config_store = SimpleNamespace(
        resolve_selection=lambda *_args, **_kwargs: SimpleNamespace(
            status="blocked", source=None, selected=None, error="Dependency cycle."
        )
    )

    cyclic = api._tool_dependency_review("sample.plugin", "sample-tool", cyclic_tool, None)
    assert cyclic["ready"] is False
    assert cyclic["activation_ready"] is False
    assert cyclic["details"][0]["status"] == "blocked"
    assert cyclic["details"][0]["blockers"][0]["error"] == "dependency_cycle"
    assert cyclic["selection_status"] == "blocked"


def test_tool_dependency_review_requires_a_resolved_integration_instance(tmp_path):
    api = BetterVRAMdAPI.__new__(BetterVRAMdAPI)
    tool = {
        "id": "web-search",
        "type": "tool",
        "dependencies": [{"plugin_id": "web.search", "component_id": "searxng-mcp"}],
    }
    components = [
        tool,
        {"id": "searxng-mcp", "type": "integration", "dependencies": []},
    ]
    refs = [
        ComponentRef("web.search", "web-search"),
        ComponentRef("web.search", "searxng-mcp"),
    ]
    catalog = resolve_components(
        SimpleNamespace(plugins=(SimpleNamespace(
            status="installed",
            entry=SimpleNamespace(plugin_id="web.search"),
            manifest={"plugin": {"name": "Web Search"}, "components": components},
        ),)),
        enabled_components=refs,
    )
    api._build_integration_component_catalog = lambda: catalog
    selection = {"status": "selection_required"}
    api.integration_config_store = SimpleNamespace(
        resolve_selection=lambda *_args, **_kwargs: SimpleNamespace(
            status=selection["status"],
            source="automatic" if selection["status"] == "selected" else None,
            selected=SimpleNamespace(instance_id="default") if selection["status"] == "selected" else None,
            error=None if selection["status"] == "selected" else "Choose a connection.",
        )
    )

    unresolved = api._tool_dependency_review("web.search", "web-search", tool, "chat-a")
    assert unresolved["ready"] is True
    assert unresolved["selection_ready"] is False
    assert unresolved["selection_required"] is True
    assert unresolved["selection_status"] == "selection_required"
    assert unresolved["details"][0]["selection"]["status"] == "selection_required"

    selection["status"] = "selected"
    resolved = api._tool_dependency_review("web.search", "web-search", tool, "chat-a")
    assert resolved["ready"] is True
    assert resolved["selection_ready"] is True
    assert resolved["selection_required"] is True
    assert resolved["selection_status"] == "selected"
    assert resolved["details"][0]["selection"]["instance_id"] == "default"


def test_component_plugin_start_connects_the_selected_integration_before_reporting_running(monkeypatch, tmp_path):
    api = BetterVRAMdAPI.__new__(BetterVRAMdAPI)
    api.plugin_registry = object()
    api.plugin_root = tmp_path
    calls = []
    service_calls = []
    lifecycle_calls = []
    startup_order = []
    def start_runtime(plugin_id):
        lifecycle_calls.append(("runtime_start", plugin_id))
        startup_order.append("tool_runtime")
        return {"plugin_id": plugin_id, "state": "running", "pid": 4321}

    api.plugin_runtime_service = SimpleNamespace(
        start=start_runtime,
        stop=lambda plugin_id: (
            lifecycle_calls.append(("runtime_stop", plugin_id))
            or {"plugin_id": plugin_id, "state": "stopped"}
        ),
    )
    instance_ref = IntegrationInstanceRef(
        ComponentRef("web.search", "searxng-mcp"), "default"
    )
    def connect_integration(*args, **kwargs):
        calls.append(("connect", args, kwargs))
        startup_order.append("integration")
        return SimpleNamespace(tools=[{"name": "web_search"}]), True

    def start_service(plugin_id, component_id, *_identity):
        service_calls.append(("start", plugin_id, component_id))
        startup_order.append("service")
        return {}

    api.integration_connections = SimpleNamespace(
        connect_with_status=connect_integration,
        stop=lambda *args, **kwargs: calls.append(("stop", args, kwargs)),
    )
    api.start_integration_service_dependencies = start_service
    api.stop_integration_service_dependencies = (
        lambda plugin_id, component_id, *_identity: service_calls.append(
            ("stop", plugin_id, component_id)
        )
    )
    resolver_calls = []
    api._resolve_tool_integration_instance = lambda **kwargs: (
        resolver_calls.append(kwargs) or (object(), instance_ref)
    )
    api._resolve_installed_plugin_manifest = lambda _plugin_id: {
        "components": [{
            "id": "searxng-mcp", "type": "integration",
            "adapter_type": "mcp.stdio",
        }]
    }
    api.integration_config_store = SimpleNamespace(
        resolve_effective_config=lambda *_args, **_kwargs: {"engines": ["python"]},
        effective_config_fingerprint=lambda _config: "a" * 64,
        lease_instance=lambda *_args, **_kwargs: nullcontext(),
    )
    api.integration_adapters = SimpleNamespace(
        resolve=lambda _adapter: SimpleNamespace(
            adapter=object(), execution_mode="managed_process"
        )
    )
    manifest = {
        "plugin": {"id": "web.search"},
        "runtime": {"kind": "python", "entrypoint": "plugin.py"},
        "components": [
            {
                "id": "web-search", "type": "tool",
                "actions": [{
                    "id": "search",
                    "integration": {
                        "plugin_id": "web.search",
                        "component_id": "searxng-mcp",
                        "tool": "web_search",
                    },
                }],
            },
            {"id": "searxng-mcp", "type": "integration", "runtime": {"kind": "python", "entrypoint": "integration.py"}},
            {"id": "searxng-engine", "type": "service", "runtime": {"kind": "python", "entrypoint": "service.py"}},
        ],
    }
    installed = SimpleNamespace(
        status="installed", entry=SimpleNamespace(plugin_id="web.search"),
        manifest=manifest,
    )
    monkeypatch.setattr(
        api_server_module, "discover_installed_plugins",
        lambda _registry, _root: SimpleNamespace(plugins=[installed]),
    )

    result = api.start_plugin_components(
        "web.search",
        tool_component_ids=["web-search"],
        conversation_id="chat-1",
        integration_selections=[{
            "tool_plugin_id": "web.search",
            "tool_component_id": "web-search",
            "integration_plugin_id": "web.search",
            "integration_component_id": "searxng-mcp",
            "instance_id": "default",
        }],
    )

    assert result["state"] == "running"
    assert result["components"] == [{
        "plugin_id": "web.search",
        "component_id": "searxng-mcp",
        "state": "ready",
        "activation": "started",
        "instance_id": "default",
    }]
    assert service_calls == [("start", "web.search", "searxng-mcp")]
    assert resolver_calls[0]["conversation_id"] == "chat-1"
    assert resolver_calls[0]["instance_override_id"] == "default"
    assert len(calls) == 1
    assert calls[0][0] == "connect"
    assert calls[0][1] == ("web.search", "searxng-mcp")
    assert calls[0][2]["instance_ref"] == instance_ref
    assert calls[0][2]["config"] == {"engines": ["python"]}
    assert lifecycle_calls == [("runtime_start", "web.search")]
    assert startup_order == ["service", "integration", "tool_runtime"]

    stopped = api.stop_plugin_components("web.search")
    assert stopped["state"] == "stopped"
    assert lifecycle_calls == [
        ("runtime_start", "web.search"),
        ("runtime_stop", "web.search"),
    ]
    assert calls[1][0] == "stop"
    assert service_calls == [
        ("start", "web.search", "searxng-mcp"),
        ("stop", "web.search", "searxng-mcp"),
    ]


def test_component_plugin_start_fails_and_rolls_back_when_no_integration_is_selected(monkeypatch, tmp_path):
    api = BetterVRAMdAPI.__new__(BetterVRAMdAPI)
    api.plugin_registry = object()
    api.plugin_root = tmp_path
    calls = []
    service_calls = []
    api.integration_connections = SimpleNamespace(
        connect=lambda *_args, **_kwargs: calls.append("unexpected connect"),
        stop=lambda *_args, **_kwargs: calls.append("unexpected stop"),
    )
    api.start_integration_service_dependencies = lambda plugin_id, component_id: (
        service_calls.append(("start", plugin_id, component_id)) or {}
    )
    api.stop_integration_service_dependencies = lambda plugin_id, component_id: (
        service_calls.append(("stop", plugin_id, component_id))
    )
    api._resolve_tool_integration_instance = lambda **_kwargs: (
        (_ for _ in ()).throw(RuntimeError("No enabled Integration connection is selected."))
    )
    manifest = {
        "components": [{
            "id": "tool", "type": "tool",
            "actions": [{
                "id": "a",
                "integration": {"plugin_id": "web.search", "component_id": "search"},
            }],
        }],
    }
    installed = SimpleNamespace(
        status="installed", entry=SimpleNamespace(plugin_id="web.search"),
        manifest=manifest,
    )
    monkeypatch.setattr(
        api_server_module, "discover_installed_plugins",
        lambda _registry, _root: SimpleNamespace(plugins=[installed]),
    )

    with pytest.raises(RuntimeError, match="No enabled Integration connection"):
        api.start_plugin_components("web.search")

    assert calls == []
    assert service_calls == [
        ("start", "web.search", "search"),
        ("stop", "web.search", "search"),
    ]
    assert api._component_plugin_start_failures["web.search"] == (
        "No enabled Integration connection is selected."
    )



def test_manual_summary_generation_uses_scheduler_request_and_persists_full_canonical_history(
    api_server, tmp_path, monkeypatch
):
    manager, api, base = api_server
    database = ConversationDatabase(tmp_path / "manual-summary.sqlite3")
    conversation = database.create_conversation()
    first = database.append_message(
        conversation["id"],
        "user",
        "The archive is stored in Faro.",
        client_message_id="manual-user-1",
    )
    second = database.append_message(
        conversation["id"],
        "assistant",
        "The archive location is Faro.",
        client_message_id="assistant-manual-user-1",
    )
    irregular = database.append_message(
        conversation["id"],
        "assistant",
        {"status": "failed", "error": "Interrupted after a partial response."},
        tool_protocol=[
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "manual-history-call",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": "{}"},
                }],
            },
            {
                "role": "tool",
                "tool_call_id": "manual-history-call",
                "content": "The persisted historical Tool result.",
            },
        ],
    )
    unanswered = database.append_message(
        conversation["id"],
        "user",
        "A historical user message with no assistant response.",
        client_message_id="manual-unanswered-user",
    )
    manager.conversation_database = database
    manager.attachment_store = object()
    manager.library_store = None
    manager.model_registry = SimpleNamespace(models={"alpha": object()})
    manager.get_inference_model = lambda: "alpha"
    manager.config.context_size = 2048
    manager.config.context_safety_margin_percent = 5.0
    manager.lifecycle = SimpleNamespace(get_model_context_size=lambda name: 4096)
    api._worker_enabled = True
    captured = {}
    summary_output_budgets = []

    def fake_run_queued_stream(**kwargs):
        captured.update(kwargs)
        summary_output_budgets.append(kwargs["options"]["max_tokens"])
        assert kwargs["native_model_turn"] is False
        assert kwargs["options"]["native_model_turn"] is False
        assert kwargs["options"]["summary_generation"] is True
        assert kwargs["options"]["summary_context_capacity"] == 4096
        assert kwargs["options"]["summary_max_input_tokens"] == 3379
        request_id = 731
        kwargs["on_request_started"](request_id)
        kwargs["write_submitted"](request_id)
        kwargs["on_event"]("request_started", str(request_id))
        kwargs["on_progress"](
            "summary_model_generation",
            "The scheduled model Worker is generating the summary.",
        )
        return InferenceResult(
            text=(
                "CONTEXT\nThe archive is stored in Faro.\n\n"
                "RETAIN\n- The archive location is Faro."
            ),
            prompt_tokens=147,
            completion_tokens=32,
            history_tokens=12480,
            summary_tokens=310,
            finish_reason="stop",
        )

    monkeypatch.setattr(api, "_run_queued_stream", fake_run_queued_stream)
    request = urllib.request.Request(
        base + "/v1/conversations/" + conversation["id"] + "/summary/generate/stream",
        data=json.dumps({"model": "alpha", "max_tokens": 512}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        body = response.read().decode()

    events = [
        json.loads(line[6:])
        for line in body.splitlines()
        if line.startswith("data: ") and line[6:] != "[DONE]"
    ]
    completed = next(
        event for event in events
        if event.get("object") == "bettervramd.summary"
        and event.get("type") == "complete"
    )
    assert completed["data"]["summary"] == "The archive is stored in Faro."
    assert completed["data"]["covered_message_count"] == 4
    assert completed["data"]["usage"] == {
        "prompt_tokens": 147,
        "completion_tokens": 32,
        "reasoning_tokens": None,
        "total_tokens": 179,
        "max_output_tokens": 512,
        "history_tokens": 12480,
        "summary_tokens": 310,
        "summary_token_scope": "complete_generated_text",
        "compression_percent": 97.5,
    }
    # Map calls use the reduced intermediate budget; the final reduce
    # call uses the requested 512-token output budget.
    assert 128 in summary_output_budgets
    assert 512 in summary_output_budgets
    assert captured["options"]["summary_generation"] is True
    assert "The archive is stored in Faro." in captured["options"]["summary_history_text"]
    assert "The archive location is Faro." in captured["options"]["summary_history_text"]
    assert "Interrupted after a partial response." in captured["options"]["summary_history_text"]
    assert "manual-history-call" in captured["options"]["summary_history_text"]
    assert "The persisted historical Tool result." in captured["options"]["summary_history_text"]
    assert "A historical user message with no assistant response." in captured["options"]["summary_history_text"]
    assert captured["native_model_turn"] is False

    saved = database.get_context_summary(conversation["id"])
    assert saved is not None
    assert saved["artifact"]["summary"] == "The archive is stored in Faro."
    assert saved["artifact"]["usage"]["history_tokens"] == 12480
    assert saved["artifact"]["usage"]["summary_tokens"] == 310
    assert saved["artifact"]["usage"]["summary_token_scope"] == "complete_generated_text"
    assert saved["artifact"]["usage"]["compression_percent"] == 97.5
    summary_status, summary_payload = request_json(
        base + "/v1/conversations/" + conversation["id"] + "/summary"
    )
    assert summary_status == 200
    assert summary_payload["data"]["usage"]["history_tokens"] == 12480
    assert summary_payload["data"]["usage"]["summary_tokens"] == 310
    assert summary_payload["data"]["usage"]["summary_token_scope"] == "complete_generated_text"
    assert summary_payload["data"]["usage"]["compression_percent"] == 97.5
    assert [entry["message_id"] for entry in saved["source_manifest"]["messages"]] == [
        first["id"], second["id"], irregular["id"], unanswered["id"]
    ]
    assert len(database.get_conversation(conversation["id"])["messages"]) == 4


def test_terminal_api_returns_only_entries_after_the_requested_cursor(api_server):
    _manager, _api, base = api_server
    buffer = api_server_module.get_console_log_buffer()
    buffer.clear()
    for number in range(1, 4):
        buffer.emit(logging.LogRecord(
            "vramd.test", logging.INFO, "test_api_server.py", 1,
            "terminal line %d", (number,), None,
        ))

    # The process-wide cursor is monotonic and clear() only empties retained
    # entries. Use the first emitted entry's actual ID rather than assuming
    # that the cursor resets to zero between tests.
    first_cursor = buffer.read_after()["entries"][0]["id"]
    status, payload = request_json(
        base + f"/v1/system/terminal?after={first_cursor}"
    )

    assert status == 200
    messages = [entry["message"] for entry in payload["data"]["entries"]]
    assert len(messages) == 2
    assert messages[0].endswith("terminal line 2")
    assert messages[1].endswith("terminal line 3")
    assert payload["data"]["next_cursor"] == payload["data"]["entries"][-1]["id"]
    assert payload["data"]["enabled"] is True


def test_managed_logs_api_lists_known_files_and_returns_a_bounded_tail(api_server, tmp_path):
    _manager, api, base = api_server
    log_directory = tmp_path / "managed-logs"
    log_directory.mkdir()
    api.config.log_directory = log_directory
    api.config.log_backup_count = 2
    (log_directory / "vramd.log").write_text("first\nsecond\nthird\n", encoding="utf-8")
    (log_directory / "llama-server.log").write_text("worker started\n", encoding="utf-8")
    (log_directory / "vramd.log.1").write_text("rotated\n", encoding="utf-8")
    (log_directory / "unmanaged.txt").write_text("not exposed\n", encoding="utf-8")

    status, listing = request_json(base + "/v1/system/logs")
    assert status == 200
    assert {item["name"] for item in listing["data"]["files"]} == {
        "vramd.log", "llama-server.log", "vramd.log.1",
    }

    status, tail = request_json(base + "/v1/system/logs/vramd.log?lines=2")
    assert status == 200
    assert tail["data"]["content"] == "second\nthird"
    assert tail["data"]["line_count"] == 2

    status, error = request_json(base + "/v1/system/logs/unmanaged.txt")
    assert status == 404
    assert "not found" in error["error"]["message"].lower()


def test_managed_logs_api_does_not_follow_symlinked_log_files(api_server, tmp_path):
    _manager, api, base = api_server
    log_directory = tmp_path / "managed-logs"
    log_directory.mkdir()
    outside = tmp_path / "outside.log"
    outside.write_text("private content\n", encoding="utf-8")
    api.config.log_directory = log_directory
    api.config.log_backup_count = 1
    (log_directory / "vramd.log.1").symlink_to(outside)

    status, listing = request_json(base + "/v1/system/logs")
    assert status == 200
    assert listing["data"]["files"] == []

    status, error = request_json(base + "/v1/system/logs/vramd.log.1")
    assert status == 404


def _configure_integration_instance_api(api, tmp_path, monkeypatch, *, cardinality="multiple", blocked=False, config_schema=None):
    plugin_id = "sample.plugin"
    integration_id = "search"
    tool_id = "web-search"
    integration_ref = ComponentRef(plugin_id, integration_id)
    dependency = (
        [{"plugin_id": "missing.plugin", "component_id": "missing-service"}]
        if blocked else []
    )
    components = [
        {
            "id": integration_id,
            "type": "integration",
            "name": "Search Integration",
            "description": "Integration API fixture",
            "integration_type": "mcp.stdio",
            "adapter_type": "http.api",
            "config_schema": config_schema or {},
            "dependencies": dependency,
            "provides": [{
                "id": "sample.search",
                "kind": "integration",
                "instances": {"cardinality": cardinality, "sharing": "shared"},
            }],
        },
        {
            "id": tool_id,
            "type": "tool",
            "name": "Search Tool",
            "description": "Tool API fixture",
            "dependencies": [{
                "plugin_id": plugin_id,
                "component_id": integration_id,
            }],
            "actions": [],
        },
    ]
    installed = SimpleNamespace(
        status="installed",
        entry=SimpleNamespace(plugin_id=plugin_id),
        manifest={
            "plugin": {"id": plugin_id, "name": "Sample"},
            "components": components,
        },
    )
    discovery = SimpleNamespace(plugins=(installed,))
    # The Integration runtime catalogue and API authorization/configuration
    # resolver both perform installed-plugin discovery through their own
    # module boundary. Keep both seams on the same fixture discovery result.
    monkeypatch.setattr(
        integration_process_runtime_module,
        "discover_installed_plugins",
        lambda *_args: discovery,
    )
    monkeypatch.setattr(
        api_server_module,
        "discover_installed_plugins",
        lambda *_args: discovery,
    )
    api.plugin_registry = object()
    api.plugin_root = tmp_path
    api.managed_service_runtime = None
    api.integration_config_store = IntegrationConfigStore(
        tmp_path / "integrations.json"
    )
    return (
        api._build_integration_component_catalog(),
        ComponentRef(plugin_id, tool_id),
        integration_ref,
        plugin_id,
        integration_id,
    )


def test_integration_instance_api_create_inspect_update_and_remove(api_server, tmp_path, monkeypatch):
    _manager, api, base = api_server
    catalog, tool_ref, integration_ref, plugin_id, component_id = (
        _configure_integration_instance_api(api, tmp_path, monkeypatch)
    )
    collection_url = base + "/v1/plugins/integrations/instances"
    instance_url = collection_url + f"/{plugin_id}/{component_id}/personal"
    created = request_json(
        collection_url,
        method="POST",
        payload={
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_id": "personal",
            "config": {"region": "eu"},
        },
    )
    assert created[0] == 200
    assert created[1]["data"]["integration_type"] == "mcp.stdio"
    assert created[1]["data"]["adapter_type"] == "http.api"
    assert created[1]["data"]["config"] == {"region": "eu"}
    assert "credential_bindings" not in created[1]["data"]

    ref = IntegrationInstanceRef(integration_ref, "personal")

    class CredentialStore:
        def retrieve_secret(self, _plugin_id, _reference):
            return b"secret-value"

    api.integration_config_store.bind_credential(
        ref, "api_key", "bvr1_" + "A" * 32, CredentialStore()
    )
    api.integration_config_store.set_selection(
        catalog, tool=tool_ref, integration=integration_ref, instance=ref
    )
    api.integration_config_store.set_selection(
        catalog, tool=tool_ref, integration=integration_ref,
        instance=ref, chat_id="chat-work",
    )

    listed = request_json(collection_url)
    assert listed[0] == 200
    assert [item["instance_id"] for item in listed[1]["data"]] == ["personal"]
    assert listed[1]["data"][0]["adapter_type"] == "http.api"
    inspected = request_json(instance_url)
    assert inspected[0] == 200
    assert inspected[1]["data"]["config"] == {"region": "eu"}
    assert inspected[1]["data"]["adapter_type"] == "http.api"
    assert "credential_bindings" not in inspected[1]["data"]
    assert "A" * 32 not in json.dumps(inspected[1])

    updated = request_json(
        instance_url,
        method="PUT",
        payload={"config": {"region": "us"}, "enabled": False},
    )
    assert updated[0] == 200
    assert updated[1]["data"]["config"] == {"region": "us"}
    assert updated[1]["data"]["adapter_type"] == "http.api"
    assert updated[1]["data"]["enabled"] is False
    stored = api.integration_config_store.list_instances_for_component(
        catalog, integration_ref
    )[0]
    assert stored.credential_bindings == (("api_key", "bvr1_" + "A" * 32),)

    removed = request_json(instance_url, method="DELETE")
    assert removed[0] == 200
    assert removed[1]["data"] == {
        "removed": True,
        "selections_cleared": True,
    }
    assert request_json(instance_url)[0] == 404
    assert api.integration_config_store.resolve_selection(
        catalog, tool=tool_ref, integration=integration_ref
    ).status == "unavailable"
    assert api.integration_config_store.resolve_selection(
        catalog, tool=tool_ref, integration=integration_ref, chat_id="chat-work"
    ).status == "unavailable"


def test_integration_chat_config_overlay_api_reads_merges_and_resets_paths(
    api_server, tmp_path, monkeypatch
):
    manager, api, base = api_server
    _catalog, _tool_ref, _integration_ref, plugin_id, component_id = (
        _configure_integration_instance_api(
            api, tmp_path, monkeypatch,
            config_schema={
                "type": "object",
                "properties": {
                    "region": {"type": "string"},
                    "headers": {
                        "type": "object",
                        "properties": {
                            "accept": {"type": "string"},
                            "language": {"type": "string"},
                        },
                        "additionalProperties": False,
                    },
                },
                "additionalProperties": False,
            },
        )
    )
    collection_url = base + "/v1/plugins/integrations/instances"
    instance_url = collection_url + f"/{plugin_id}/{component_id}/personal"
    created = request_json(
        collection_url,
        method="POST",
        payload={
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_id": "personal",
            "config": {
                "region": "eu",
                "headers": {"accept": "application/json", "language": "en"},
            },
        },
    )
    assert created[0] == 200

    class CredentialStore:
        def retrieve_secret(self, _plugin_id, _reference):
            return b"overlay-api-secret"

    api.integration_config_store.bind_credential(
        IntegrationInstanceRef(ComponentRef(plugin_id, component_id), "personal"),
        "api_token",
        "bvr1_" + "B" * 32,
        CredentialStore(),
    )
    conversation = manager.conversation_database.create_conversation("Overlay API")
    other_conversation = manager.conversation_database.create_conversation("Other overlay API")
    overlay_url = instance_url + "/config-overlay?conversation_id=" + conversation["id"]

    initial = request_json(overlay_url)
    assert initial[0] == 200
    assert initial[1]["data"]["overlay"] == {}
    assert initial[1]["data"]["config_schema"]["properties"]
    assert initial[1]["data"]["effective_config"] == {
        "region": "eu",
        "headers": {"accept": "application/json", "language": "en"},
    }
    assert "overlay-api-secret" not in json.dumps(initial[1])
    assert "B" * 32 not in json.dumps(initial[1])
    assert "credential_bindings" not in initial[1]["data"]

    saved = request_json(
        instance_url + "/config-overlay",
        method="PUT",
        payload={
            "conversation_id": conversation["id"],
            "overlay": {"region": "us", "headers": {"language": "fr"}},
        },
    )
    assert saved[0] == 200
    assert saved[1]["data"]["overlay"] == {
        "region": "us", "headers": {"language": "fr"}
    }
    assert saved[1]["data"]["effective_config"] == {
        "region": "us",
        "headers": {"accept": "application/json", "language": "fr"},
    }

    other = request_json(
        instance_url + "/config-overlay?conversation_id=" + other_conversation["id"]
    )
    assert other[0] == 200
    assert other[1]["data"]["overlay"] == {}
    assert other[1]["data"]["effective_config"]["region"] == "eu"

    path_reset = request_json(
        instance_url + "/config-overlay",
        method="DELETE",
        payload={"conversation_id": conversation["id"], "path": ["headers", "language"]},
    )
    assert path_reset[0] == 200
    assert path_reset[1]["data"]["cleared"] is True
    assert path_reset[1]["data"]["effective_config"]["headers"] == {
        "accept": "application/json", "language": "en"
    }

    whole_reset = request_json(
        instance_url + "/config-overlay",
        method="DELETE",
        payload={"conversation_id": conversation["id"]},
    )
    assert whole_reset[0] == 200
    assert whole_reset[1]["data"]["cleared"] is True
    assert whole_reset[1]["data"]["effective_config"] == {
        "region": "eu",
        "headers": {"accept": "application/json", "language": "en"},
    }

    invalid_reset_path = request_json(
        instance_url + "/config-overlay",
        method="DELETE",
        payload={"conversation_id": conversation["id"], "path": None},
    )
    assert invalid_reset_path[0] == 400

    missing_chat = request_json(
        instance_url + "/config-overlay?conversation_id=missing-chat"
    )
    assert missing_chat[0] == 404


def test_integration_instance_api_enforces_manifest_cardinality_and_component_type(
    api_server, tmp_path, monkeypatch
):
    _manager, api, base = api_server
    _catalog, _tool_ref, _integration_ref, plugin_id, component_id = (
        _configure_integration_instance_api(
            api, tmp_path, monkeypatch, cardinality="single"
        )
    )
    collection_url = base + "/v1/plugins/integrations/instances"
    first = request_json(
        collection_url,
        method="POST",
        payload={
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_id": "primary",
        },
    )
    assert first[0] == 200
    second = request_json(
        collection_url,
        method="POST",
        payload={
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_id": "secondary",
        },
    )
    assert second[0] == 409
    wrong_type = request_json(
        collection_url,
        method="POST",
        payload={
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_id": "other",
            "integration_type": "different.type",
        },
    )
    assert wrong_type[0] == 400
    unknown = request_json(
        collection_url,
        method="POST",
        payload={
            "plugin_id": plugin_id,
            "component_id": "missing",
            "instance_id": "other",
        },
    )
    assert unknown[0] == 404


def test_integration_instance_api_manages_connections_while_blocked_and_guards_active_mutation(
    api_server, tmp_path, monkeypatch
):
    _manager, api, base = api_server
    _catalog, tool_ref, integration_ref, plugin_id, component_id = (
        _configure_integration_instance_api(
            api, tmp_path, monkeypatch, blocked=True
        )
    )
    collection_url = base + "/v1/plugins/integrations/instances"
    created_blocked = request_json(
        collection_url,
        method="POST",
        payload={
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_id": "blocked",
        },
    )
    assert created_blocked[0] == 200

    listed_blocked = request_json(
        collection_url + f"?plugin_id={plugin_id}&component_id={component_id}"
    )
    assert listed_blocked[0] == 200
    assert listed_blocked[1]["readiness"]["status"] == "blocked"
    assert [item["instance_id"] for item in listed_blocked[1]["data"]] == ["blocked"]

    selection_endpoint = base + "/v1/plugins/integrations/selections"
    selection_payload = {
        "tool_plugin_id": tool_ref.plugin_id,
        "tool_component_id": tool_ref.component_id,
        "integration_plugin_id": integration_ref.plugin_id,
        "integration_component_id": integration_ref.component_id,
        "instance_id": "blocked",
    }
    selected = request_json(selection_endpoint, method="POST", payload=selection_payload)
    assert selected[0] == 200
    selections = request_json(selection_endpoint)
    assert selections[0] == 200
    selection = selections[1]["data"][0]
    assert selection["effective_selection"]["status"] == "blocked"
    assert selection["effective_selection"]["instance_id"] == "blocked"
    assert [item["instance_id"] for item in selection["instances"]] == ["blocked"]

    catalog, _tool_ref, integration_ref, plugin_id, component_id = (
        _configure_integration_instance_api(api, tmp_path, monkeypatch)
    )
    created = request_json(
        collection_url,
        method="POST",
        payload={
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_id": "active",
        },
    )
    assert created[0] == 200
    instance_url = collection_url + f"/{plugin_id}/{component_id}/active"
    ref = IntegrationInstanceRef(integration_ref, "active")
    with api.integration_config_store.lease_instance(catalog, ref):
        update = request_json(
            instance_url,
            method="PUT",
            payload={"config": {"region": "eu"}, "enabled": True},
        )
        remove = request_json(instance_url, method="DELETE")
    assert update[0] == 409
    assert remove[0] == 409


def test_integration_selection_api_supports_global_defaults_chat_overrides_and_reset(
    api_server, tmp_path, monkeypatch
):
    manager, api, base = api_server
    catalog, tool_ref, integration_ref, plugin_id, component_id = (
        _configure_integration_instance_api(api, tmp_path, monkeypatch)
    )
    personal = IntegrationInstanceRef(integration_ref, "personal")
    work = IntegrationInstanceRef(integration_ref, "work")
    api.integration_config_store.put_instance(catalog, personal, "mcp.stdio")
    api.integration_config_store.put_instance(catalog, work, "mcp.stdio")
    conversation = manager.conversation_database.create_conversation("Integration selection")

    endpoint = base + "/v1/plugins/integrations/selections"
    identity = {
        "tool_plugin_id": tool_ref.plugin_id,
        "tool_component_id": tool_ref.component_id,
        "integration_plugin_id": integration_ref.plugin_id,
        "integration_component_id": integration_ref.component_id,
    }

    status, initial = request_json(endpoint)
    assert status == 200
    assert len(initial["data"]) == 1
    assert initial["data"][0]["integration"]["integration_type"] == "mcp.stdio"
    assert initial["data"][0]["integration"]["adapter_type"] == "http.api"
    assert initial["data"][0]["global_selection"]["status"] == "selection_required"
    assert initial["data"][0]["effective_selection"]["status"] == "selection_required"
    assert [item["instance_id"] for item in initial["data"][0]["instances"]] == [
        "personal", "work"
    ]

    status, saved_global = request_json(
        endpoint,
        method="POST",
        payload={**identity, "instance_id": "personal"},
    )
    assert status == 200
    assert saved_global["data"] == {
        "saved": True,
        "instance_id": "personal",
        "source": "global",
        "conversation_id": None,
    }

    status, saved_chat = request_json(
        endpoint,
        method="POST",
        payload={
            **identity,
            "instance_id": "work",
            "conversation_id": conversation["id"],
        },
    )
    assert status == 200
    assert saved_chat["data"]["source"] == "chat"

    status, chat_view = request_json(
        endpoint + "?conversation_id=" + conversation["id"]
    )
    assert status == 200
    selection = chat_view["data"][0]
    assert selection["global_selection"]["instance_id"] == "personal"
    assert selection["effective_selection"]["instance_id"] == "work"
    assert selection["effective_selection"]["source"] == "chat"
    assert selection["chat_override_active"] is True

    status, cleared = request_json(
        endpoint,
        method="DELETE",
        payload={**identity, "conversation_id": conversation["id"]},
    )
    assert status == 200
    assert cleared["data"]["cleared"] is True

    status, reset_view = request_json(
        endpoint + "?conversation_id=" + conversation["id"]
    )
    assert status == 200
    reset = reset_view["data"][0]
    assert reset["effective_selection"]["instance_id"] == "personal"
    assert reset["effective_selection"]["source"] == "global"
    assert reset["chat_override_active"] is False


def test_integration_selection_api_remains_readable_when_dependency_is_blocked(
    api_server, tmp_path, monkeypatch
):
    _manager, api, base = api_server
    catalog, _tool_ref, integration_ref, _plugin_id, _component_id = (
        _configure_integration_instance_api(api, tmp_path, monkeypatch)
    )
    api.integration_config_store.put_instance(
        catalog, IntegrationInstanceRef(integration_ref, "saved"), "mcp.stdio"
    )
    blocked_catalog = replace(
        catalog,
        resolutions=tuple(
            replace(resolution, status="blocked", error="service_not_running")
            if resolution.component.ref == integration_ref else resolution
            for resolution in catalog.resolutions
        ),
    )
    api._build_integration_component_catalog = lambda: blocked_catalog

    status, response = request_json(
        base + "/v1/plugins/integrations/selections"
    )

    assert status == 200
    assert len(response["data"]) == 1
    selection = response["data"][0]
    assert selection["integration"]["status"] == "blocked"
    assert selection["integration"]["error"] == "service_not_running"
    assert [item["instance_id"] for item in selection["instances"]] == ["saved"]
    assert selection["global_selection"]["status"] == "blocked"
    assert selection["effective_selection"]["status"] == "blocked"


def test_integration_selection_api_rejects_disabled_or_undeclared_instances(
    api_server, tmp_path, monkeypatch
):
    _manager, api, base = api_server
    catalog, tool_ref, integration_ref, _plugin_id, _component_id = (
        _configure_integration_instance_api(api, tmp_path, monkeypatch)
    )
    disabled = IntegrationInstanceRef(integration_ref, "disabled")
    api.integration_config_store.put_instance(
        catalog, disabled, "mcp.stdio", enabled=False
    )
    status, response = request_json(
        base + "/v1/plugins/integrations/selections",
        method="POST",
        payload={
            "tool_plugin_id": tool_ref.plugin_id,
            "tool_component_id": tool_ref.component_id,
            "integration_plugin_id": integration_ref.plugin_id,
            "integration_component_id": integration_ref.component_id,
            "instance_id": "disabled",
        },
    )
    assert status == 409
    assert response["error"]["code"] == "invalid_selection"


def test_conversation_delete_cleans_integration_config_overlays(api_server, monkeypatch):
    manager, api, base = api_server
    conversation = manager.conversation_database.create_conversation("Overlay cleanup")
    manager.attachment_store = SimpleNamespace(
        delete_conversation=manager.conversation_database.delete_conversation
    )
    cleaned = []
    api.integration_config_store = SimpleNamespace(
        clear_chat_config_overlays=lambda chat_id: cleaned.append(chat_id) or 2
    )

    status, payload = request_json(
        base + "/v1/conversations/" + conversation["id"],
        method="DELETE",
    )

    assert status == 200
    assert payload == {"deleted_conversation": conversation["id"]}
    assert cleaned == [conversation["id"]]


def test_conversation_delete_succeeds_when_integration_overlay_cleanup_fails(api_server):
    manager, api, base = api_server
    conversation = manager.conversation_database.create_conversation("Overlay cleanup failure")
    manager.attachment_store = SimpleNamespace(
        delete_conversation=manager.conversation_database.delete_conversation
    )

    def fail_cleanup(_chat_id):
        raise OSError("integration store unavailable")

    api.integration_config_store = SimpleNamespace(
        clear_chat_config_overlays=fail_cleanup
    )

    status, payload = request_json(
        base + "/v1/conversations/" + conversation["id"],
        method="DELETE",
    )

    assert status == 200
    assert payload == {"deleted_conversation": conversation["id"]}




def test_tool_settings_replace_invalid_model_arguments_with_configured_defaults():
    # Older installed manifests can have permissive action schemas. The
    # Tool-settings schema remains the source of allowed configured values.
    tool_component = {
        "config_schema": {
            "properties": {
                "default_engines": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["google", "bing", "duckduckgo"]},
                    "x-bettervramd-action-argument": "engines",
                },
                "default_language": {
                    "type": "string",
                    "maxLength": 16,
                    "x-bettervramd-action-argument": "language",
                },
            }
        }
    }
    action = {
        "input_schema": {
            "type": "object",
            "properties": {
                "engines": {"type": "array", "items": {"type": "string"}},
                "language": {"type": "string"},
            },
        }
    }

    resolved = BetterVRAMdAPI._apply_tool_component_settings(
        {
            "query": "python",
            "engines": ["python"],
            "language": "python",
        },
        tool_component,
        {
            "default_engines": ["google"],
            "default_language": "en",
        },
        action,
    )

    assert resolved == {
        "query": "python",
        "engines": ["google"],
        "language": "en",
    }


def test_tool_component_settings_read_package_config_from_runtime_owner():
    owner_calls = []

    class LocalConfigStore:
        def get_config(self, _plugin_id):
            raise AssertionError("API-local PluginConfigStore must not be read")

    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = SimpleNamespace(
        get_plugin_config=lambda plugin_id: (
            owner_calls.append(plugin_id) or {"timeout": 30}
        )
    )
    api._toolbox_lifecycle_owner = None
    api.plugin_config_store = LocalConfigStore()

    component = {
        "config_schema": {
            "type": "object",
            "properties": {
                "timeout": {"type": "integer", "default": 10},
            },
        }
    }

    assert api._resolve_tool_component_settings(
        "sample.plugin", component
    ) == {"timeout": 30}
    assert owner_calls == ["sample.plugin"]


def test_tool_settings_preserve_valid_model_search_overrides():
    tool_component = {
        "config_schema": {
            "properties": {
                "default_engines": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["google", "bing", "duckduckgo"]},
                    "x-bettervramd-action-argument": "engines",
                },
                "default_language": {
                    "type": "string",
                    "maxLength": 16,
                    "x-bettervramd-action-argument": "language",
                },
            }
        }
    }
    action = {
        "input_schema": {
            "type": "object",
            "properties": {
                "engines": {"type": "array", "items": {"type": "string"}},
                "language": {"type": "string"},
            },
        }
    }

    resolved = BetterVRAMdAPI._apply_tool_component_settings(
        {
            "query": "python",
            "engines": ["duckduckgo"],
            "language": "pt-PT",
        },
        tool_component,
        {
            "default_engines": ["google"],
            "default_language": "en",
        },
        action,
    )

    assert resolved == {
        "query": "python",
        "engines": ["duckduckgo"],
        "language": "pt-PT",
    }


def _force_shutdown_api_fixture(monkeypatch, *, active_operations=None):
    target_ref = ComponentRef("target.package", "service")
    dependent_tool = ComponentRef("dependent.package", "tool")
    dependent_integration = ComponentRef("dependent.package", "integration")
    records = [
        SimpleNamespace(ref=target_ref, dependencies=(), component_type="service"),
        SimpleNamespace(ref=dependent_tool, dependencies=(target_ref,), component_type="tool"),
        SimpleNamespace(ref=dependent_integration, dependencies=(target_ref,), component_type="integration"),
    ]
    resolutions = {
        record.ref: SimpleNamespace(component=SimpleNamespace(component_type=record.component_type))
        for record in records
    }
    catalog = SimpleNamespace(components=records, get=lambda ref: resolutions.get(ref))
    installed = SimpleNamespace(
        status="installed",
        entry=SimpleNamespace(plugin_id="target.package"),
        manifest={"components": [{"id": "service", "type": "service"}]},
    )
    monkeypatch.setattr(
        api_server_module,
        "discover_installed_plugins",
        lambda *_args, **_kwargs: SimpleNamespace(plugins=[installed]),
    )

    owner = object.__new__(BetterVRAMdAPI)
    owner.plugin_registry = object()
    owner.plugin_root = Path("/unused")
    owner.manager = SimpleNamespace(
        conversation_database=SimpleNamespace(
            get_tool_event=lambda _operation_id: {"status": "interrupted"}
        )
    )
    owner._build_integration_component_catalog = lambda: catalog
    owner._tool_operations_lock = threading.RLock()
    owner._active_tool_operations = dict(active_operations or {})
    owner._component_service_consumers_started = set()
    owner.integration_connections = SimpleNamespace(stop=lambda *_args: None)
    owner.stop_integration_service_dependencies = lambda *_args: None
    owner.stop_plugin_components = lambda plugin_id: {
        "plugin_id": plugin_id, "state": "stopped"
    }
    return owner, dependent_tool, dependent_integration


def test_force_shutdown_interrupts_dependent_operations_and_stops_dependent_integrations(monkeypatch):
    operation_id = "a" * 32
    ready = threading.Event()
    ready.set()
    completed = threading.Event()
    active = {
        operation_id: {
            "conversation_id": "conversation-1",
            "plugin_id": "dependent.package",
            "component_id": "tool",
            "process_scope": "integration",
            "ready": ready,
            "completed": completed,
            "force_quit": lambda: None,
        }
    }
    owner, _tool_ref, integration_ref = _force_shutdown_api_fixture(
        monkeypatch, active_operations=active
    )
    forced = []
    stopped_integrations = []
    target_stops = []
    owner.force_quit_plugin_action = lambda _conversation_id, event_id: (
        forced.append(event_id), completed.set()
    )
    owner.integration_connections.stop = lambda plugin_id, component_id: (
        stopped_integrations.append((plugin_id, component_id))
    )
    owner.stop_integration_service_dependencies = lambda plugin_id, component_id: None
    owner.stop_plugin_components = lambda plugin_id: (
        target_stops.append(plugin_id) or {"plugin_id": plugin_id, "state": "stopped"}
    )

    result = owner.force_shutdown_plugin_components("target.package")

    assert forced == [operation_id]
    assert stopped_integrations == [(integration_ref.plugin_id, integration_ref.component_id)]
    assert target_stops == ["target.package"]
    assert result["force_shutdown"] is True
    assert result["interrupted_operations"] == [operation_id]
    assert result["stopped_dependent_integrations"] == ["dependent.package/integration"]


def test_force_shutdown_refuses_to_kill_a_shared_native_runtime_with_unrelated_active_work(monkeypatch):
    affected_id = "b" * 32
    unrelated_id = "c" * 32
    active = {}
    for operation_id, component_id in ((affected_id, "tool"), (unrelated_id, "other_tool")):
        ready = threading.Event()
        ready.set()
        active[operation_id] = {
            "conversation_id": "conversation-1",
            "plugin_id": "dependent.package",
            "component_id": component_id,
            "process_scope": "plugin",
            "ready": ready,
            "completed": threading.Event(),
            "force_quit": lambda: None,
        }
    owner, _tool_ref, _integration_ref = _force_shutdown_api_fixture(
        monkeypatch, active_operations=active
    )
    forced = []
    stopped = []
    owner.force_quit_plugin_action = lambda *_args: forced.append(True)
    owner.stop_plugin_components = lambda plugin_id: (
        stopped.append(plugin_id) or {"plugin_id": plugin_id, "state": "stopped"}
    )

    with pytest.raises(RuntimeError, match="unrelated active Tool operations"):
        owner.force_shutdown_plugin_components("target.package")

    assert forced == []
    assert stopped == []


def test_force_shutdown_does_not_bypass_a_remaining_integration_lease(monkeypatch):
    owner, _tool_ref, integration_ref = _force_shutdown_api_fixture(monkeypatch)
    stopped = []
    owner.integration_connections.stop = lambda *_args: (
        stopped.append("integration"), (_ for _ in ()).throw(RuntimeError("active lease"))
    )
    owner.stop_plugin_components = lambda plugin_id: (
        stopped.append("target"), {"plugin_id": plugin_id, "state": "stopped"}
    )

    with pytest.raises(RuntimeError, match="active lease"):
        owner.force_shutdown_plugin_components("target.package")

    assert stopped == ["integration"]


def test_tool_operation_registry_completion_signal_is_set_on_unregister():
    owner = object.__new__(BetterVRAMdAPI)
    owner._tool_operations_lock = threading.RLock()
    owner._active_tool_operations = {}
    owner._register_tool_operation(
        "d" * 32, "conversation-1", "example.package", "tool", "run",
        lambda: None, lambda: None, process_scope="integration",
    )
    active = owner._active_tool_operations["d" * 32]
    assert active["process_scope"] == "integration"
    assert active["ready"].is_set() is False
    assert active["completed"].is_set() is False

    owner._publish_tool_operation_started(
        request_id=None,
        tool_call_id=None,
        tool_name="Tool action",
        plugin_id="example.package",
        component_id="tool",
        action_id="run",
        arguments={},
        tool_event_id="d" * 32,
    )
    assert active["ready"].is_set() is True

    owner._unregister_tool_operation("d" * 32)

    assert active["ready"].is_set() is True
    assert active["completed"].is_set() is True


def test_tool_operation_registration_is_blocked_during_dependent_force_shutdown():
    owner = object.__new__(BetterVRAMdAPI)
    owner._tool_operations_lock = threading.RLock()
    owner._active_tool_operations = {}
    owner._force_shutdown_components = {ComponentRef("example.package", "tool")}

    with pytest.raises(ActionAuthorizationError, match="being force-shut down"):
        owner._register_tool_operation(
            "e" * 32, "conversation-1", "example.package", "tool", "run",
            lambda: None, lambda: None,
        )

    assert owner._active_tool_operations == {}


def test_force_shutdown_refuses_multiple_active_operations_sharing_one_execution_process(monkeypatch):
    active = {}
    for operation_id in ("f" * 32, "1" * 32):
        ready = threading.Event()
        ready.set()
        active[operation_id] = {
            "conversation_id": "conversation-1",
            "plugin_id": "dependent.package",
            "component_id": "tool",
            "process_scope": "integration",
            "process_identity": "integration:provider/search/default:" + "a" * 64,
            "ready": ready,
            "completed": threading.Event(),
            "force_quit": lambda: None,
        }
    owner, _tool_ref, _integration_ref = _force_shutdown_api_fixture(
        monkeypatch, active_operations=active
    )
    forced = []
    owner.force_quit_plugin_action = lambda *_args: forced.append(True)

    with pytest.raises(RuntimeError, match="multiple active Tool operations"):
        owner.force_shutdown_plugin_components("target.package")

    assert forced == []
    assert owner._force_shutdown_components == set()



def test_api_exposes_the_single_runtime_graph_and_its_shared_state(tmp_path):
    manager = FakeManager()
    manager.conversation_database = ConversationDatabase(tmp_path / "runtime-graph.sqlite3")
    api = BetterVRAMdAPI(manager, manager.config, port=0, queue_worker=False)
    graph = api._integration_runtime_graph

    assert api._integration_process_state is graph.process_state
    assert api._managed_integration_processes is graph.process_state.processes
    assert api._managed_integration_processes_lock is graph.process_state.lock
    assert api._managed_component_runtime is graph.managed_component_runtime
    assert api._integration_component_catalog is graph.integration_component_catalog
    assert api._integration_process_runtime is graph.integration_process_runtime
    assert api.integration_connections is graph.integration_connections
    assert api.integration_adapters is graph.integration_adapters
    assert api.plugin_runtime_service is graph.plugin_runtime_service
    assert api._toolbox_application_runtime is graph.toolbox_application_runtime
    assert api._toolbox_application_runtime.tool_operations_lock is api._tool_operations_lock
    assert api._toolbox_application_runtime.active_tool_operations is api._active_tool_operations
    assert api._toolbox_application_runtime.force_shutdown_components is api._force_shutdown_components
    runtime = api._get_toolbox_application_runtime()
    delegated = []
    runtime.start_plugin_components = lambda plugin_id, **kwargs: (
        delegated.append((plugin_id, kwargs)) or {"started": True}
    )
    assert runtime.start_tool_components(
        "sample.plugin", tool_component_ids=["search"]
    ) == {"started": True}
    assert delegated == [
        ("sample.plugin", {"tool_component_ids": ["search"]})
    ]


def test_toolbox_runtime_accessor_preserves_application_context_capabilities(api_server):
    manager, api, _base = api_server
    application = api._toolbox_application
    context = api._toolbox_context
    runtime_graph = api._integration_runtime_graph
    runtime = api._toolbox_application_runtime
    control = context.tool_operation_control

    assert application.context is context
    assert application.runtime_graph is runtime_graph
    assert context.runtime_graph is runtime_graph

    assert control.database_provider.__closure__ is None
    assert control._database() is manager.conversation_database

    api._get_toolbox_application_runtime()

    assert runtime.get_auto_start_enabled.__self__ is context
    assert runtime.get_plugin_config.__self__ is context
    assert runtime.review_tool_availability.__self__ is context
    assert runtime.resolve_plugin_manifest.__self__ is context
    assert runtime.discover_plugins.__self__ is context
    assert runtime.force_quit_tool_operation.__self__ is control
    assert runtime.read_tool_event.__self__ is control
    assert runtime.stop_integration_connection.__self__ is context
    assert runtime.stop_package_components.__self__ is context

def test_api_toolbox_settings_delegate_to_injected_runtime_owner():
    calls = []
    owner = SimpleNamespace(
        get_toolbox_settings=lambda: {"auto_start_enabled": False},
        set_auto_start_enabled=lambda enabled: (
            calls.append(enabled) or {"auto_start_enabled": enabled}
        ),
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.get_toolbox_settings() == {"auto_start_enabled": False}
    assert api.set_toolbox_auto_start_enabled(True) == {
        "auto_start_enabled": True
    }
    assert calls == [True]

def test_api_global_tool_availability_delegates_to_injected_runtime_owner():
    calls = []
    owner = SimpleNamespace(
        set_tool_global_availability=lambda plugin_id, component_id, enabled: (
            calls.append((plugin_id, component_id, enabled))
            or {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "global_enabled": enabled,
            }
        )
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.set_tool_global_availability(
        "sample.plugin", "sample_tool", True
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "global_enabled": True,
    }
    assert calls == [("sample.plugin", "sample_tool", True)]


def test_api_chat_tool_availability_delegates_to_injected_runtime_owner():
    calls = []
    owner = SimpleNamespace(
        set_tool_chat_availability=lambda plugin_id, component_id, conversation_id, active: (
            calls.append((plugin_id, component_id, conversation_id, active))
            or {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "conversation_id": conversation_id,
                "chat_override": active,
            }
        )
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.set_tool_chat_availability(
        "sample.plugin", "sample_tool", "chat-1", False
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "conversation_id": "chat-1",
        "chat_override": False,
    }
    assert calls == [
        ("sample.plugin", "sample_tool", "chat-1", False)
    ]

    with pytest.raises(ValueError, match="boolean or null"):
        api.set_tool_chat_availability(
            "sample.plugin", "sample_tool", "chat-1", 1
        )


def test_api_any_chat_authorization_delegates_to_injected_runtime_owner():
    calls = []
    owner = SimpleNamespace(
        set_tool_any_chat_authorization=lambda plugin_id, component_id, enabled: (
            calls.append((plugin_id, component_id, enabled))
            or {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "any_chat_authorized": enabled,
            }
        )
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.set_tool_any_chat_authorization(
        "sample.plugin", "sample_tool", True
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "any_chat_authorized": True,
    }
    assert calls == [("sample.plugin", "sample_tool", True)]

    import pytest
    with pytest.raises(ValueError, match="must be a boolean"):
        api.set_tool_any_chat_authorization(
            "sample.plugin", "sample_tool", 1
        )


def test_api_tool_summary_preference_delegates_to_injected_runtime_owner():
    calls = []
    owner = SimpleNamespace(
        set_tool_summary_preference=lambda plugin_id, component_id, enabled: (
            calls.append((plugin_id, component_id, enabled))
            or {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "summary_enabled_default": True,
                "summary_enabled_override": enabled,
                "summary_enabled": True if enabled is None else enabled,
            }
        )
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.set_tool_summary_preference(
        "sample.plugin", "sample_tool", None
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "summary_enabled_default": True,
        "summary_enabled_override": None,
        "summary_enabled": True,
    }
    assert calls == [("sample.plugin", "sample_tool", None)]

    import pytest
    with pytest.raises(ValueError, match="boolean or null"):
        api.set_tool_summary_preference(
            "sample.plugin", "sample_tool", "true"
        )


def test_api_tool_auto_start_preference_delegates_to_injected_runtime_owner():
    calls = []
    owner = SimpleNamespace(
        set_tool_auto_start_preference=lambda plugin_id, component_id, enabled: (
            calls.append((plugin_id, component_id, enabled))
            or {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "auto_start": enabled,
            }
        )
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.set_tool_auto_start_preference(
        "sample.plugin", "sample_tool", True
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "auto_start": True,
    }
    assert calls == [("sample.plugin", "sample_tool", True)]

    import pytest
    with pytest.raises(ValueError, match="must be a boolean"):
        api.set_tool_auto_start_preference(
            "sample.plugin", "sample_tool", 1
        )


def test_tool_auto_start_api_updates_only_reserved_preference_through_owner(
    api_server, tmp_path, monkeypatch
):
    from types import SimpleNamespace
    from vramd.plugins.configuration import PluginConfigStore
    from vramd.plugins.registry import PluginRegistry

    _manager, api, base = api_server
    api.plugin_registry = PluginRegistry(tmp_path / "installed_plugins.json")
    api.plugin_registry.register_installation("sample.plugin", "1.0.0")
    api.plugin_config_store = PluginConfigStore(
        tmp_path / "plugin-config", api.plugin_registry
    )
    api.plugin_config_store.set_config("sample.plugin", {
        "theme": "dark",
        "bettervramd_auto_start_tools": {"existing_tool": True},
        "provider_settings": {"endpoint": "https://example.test"},
    })
    manifest = {
        "plugin": {"id": "sample.plugin", "name": "Sample"},
        "components": [
            {"id": "sample_tool", "type": "tool"},
            {"id": "sample_service", "type": "service"},
        ],
    }
    monkeypatch.setattr(
        api._toolbox_context,
        "discover_plugins",
        lambda *_args: SimpleNamespace(plugins=(SimpleNamespace(
            status="installed",
            manifest=manifest,
            entry=SimpleNamespace(plugin_id="sample.plugin"),
        ),)),
    )

    status, result = request_json(
        base + "/v1/plugins/tools/auto-start",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "enabled": False,
        },
    )

    assert status == 200
    assert result["data"] == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "auto_start": False,
    }
    assert api.plugin_config_store.get_config("sample.plugin") == {
        "theme": "dark",
        "bettervramd_auto_start_tools": {
            "existing_tool": True,
            "sample_tool": False,
        },
        "provider_settings": {"endpoint": "https://example.test"},
    }


def test_tool_auto_start_api_rejects_extra_fields(api_server):
    _manager, _api, base = api_server

    status, error = request_json(
        base + "/v1/plugins/tools/auto-start",
        method="POST",
        payload={
            "plugin_id": "missing.plugin",
            "component_id": "tool",
            "enabled": True,
            "conversation_id": "chat-1",
        },
    )

    assert status == 400
    assert "requires plugin_id" in error["error"]["message"]


def test_tool_auto_start_api_rejects_non_tool_component(api_server, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from vramd.plugins.registry import PluginRegistry

    _manager, api, base = api_server
    api.plugin_registry = PluginRegistry(tmp_path / "installed_plugins.json")
    api.plugin_registry.register_installation("sample.plugin", "1.0.0")
    manifest = {
        "plugin": {"id": "sample.plugin", "name": "Sample"},
        "components": [{"id": "sample_service", "type": "service"}],
    }
    monkeypatch.setattr(
        api._toolbox_context,
        "discover_plugins",
        lambda *_args: SimpleNamespace(plugins=(SimpleNamespace(
            status="installed",
            manifest=manifest,
            entry=SimpleNamespace(plugin_id="sample.plugin"),
        ),)),
    )

    status, error = request_json(
        base + "/v1/plugins/tools/auto-start",
        method="POST",
        payload={
            "plugin_id": "sample.plugin",
            "component_id": "sample_service",
            "enabled": True,
        },
    )

    assert status == 404
    assert error["error"]["code"] == "unknown_plugin_component"


def test_api_sandbox_policy_adapters_delegate_to_injected_runtime_owner():
    calls = []
    owner = SimpleNamespace(
        get_sandbox_policy=lambda: (
            calls.append(("get",))
            or {"global_defaults": {}, "plugin_overrides": {}}
        ),
        set_global_sandbox_policy_defaults=lambda value: (
            calls.append(("global", value)) or {"global_defaults": value}
        ),
        set_plugin_sandbox_policy_overrides=lambda plugin_id, value: (
            calls.append(("plugin", plugin_id, value))
            or {"plugin_id": plugin_id, "overrides": value}
        ),
        clear_plugin_sandbox_policy_overrides=lambda plugin_id: (
            calls.append(("clear", plugin_id))
            or {"plugin_id": plugin_id, "cleared": True}
        ),
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.get_sandbox_policy() == {
        "global_defaults": {}, "plugin_overrides": {}
    }
    assert api.set_global_sandbox_policy_defaults(
        {"network_access": True}
    ) == {"global_defaults": {"network_access": True}}
    assert api.set_plugin_sandbox_policy_overrides(
        "sample.plugin", {"process_execution": False}
    ) == {
        "plugin_id": "sample.plugin",
        "overrides": {"process_execution": False},
    }
    assert api.clear_plugin_sandbox_policy_overrides("sample.plugin") == {
        "plugin_id": "sample.plugin", "cleared": True
    }
    assert calls == [
        ("get",),
        ("global", {"network_access": True}),
        ("plugin", "sample.plugin", {"process_execution": False}),
        ("clear", "sample.plugin"),
    ]


def test_api_integration_instance_adapters_delegate_to_injected_runtime_owner():
    calls = []
    owner = SimpleNamespace(
        list_integration_instances=lambda plugin_id=None, component_id=None: (
            calls.append(("list", plugin_id, component_id))
            or {"data": [], "readiness": None}
        ),
        get_integration_instance=lambda plugin_id, component_id, instance_id: (
            calls.append(("get", plugin_id, component_id, instance_id))
            or {"instance_id": instance_id}
        ),
        create_integration_instance=lambda *args: (
            calls.append(("create", *args)) or {"created": True}
        ),
        update_integration_instance=lambda *args: (
            calls.append(("update", *args)) or {"updated": True}
        ),
        remove_integration_instance=lambda *args: (
            calls.append(("remove", *args)) or {"removed": True}
        ),
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None
    config = {"region": "eu"}

    assert api.list_integration_instances() == {"data": [], "readiness": None}
    assert api.get_integration_instance(
        "sample.plugin", "sample.integration", "personal"
    ) == {"instance_id": "personal"}
    assert api.create_integration_instance(
        "sample.plugin", "sample.integration", "personal", config, True
    ) == {"created": True}
    assert api.update_integration_instance(
        "sample.plugin", "sample.integration", "personal", config, False
    ) == {"updated": True}
    assert api.remove_integration_instance(
        "sample.plugin", "sample.integration", "personal"
    ) == {"removed": True}
    assert [call[0] for call in calls] == [
        "list", "get", "create", "update", "remove"
    ]


def test_chat_integration_selection_and_overlay_routes_delegate_to_runtime_owner(
    api_server, monkeypatch
):
    manager, api, base = api_server
    conversation = manager.conversation_database.create_conversation("Owner delegation")
    calls = []
    monkeypatch.setattr(
        api, "list_global_integration_selections",
        lambda conversation_id=None: (
            calls.append(("list", conversation_id)) or {"data": []}
        ),
    )
    monkeypatch.setattr(
        api, "set_chat_integration_selection",
        lambda *args: calls.append(("selection_set", *args)) or {"saved": True},
    )
    monkeypatch.setattr(
        api, "clear_chat_integration_selection",
        lambda *args: calls.append(("selection_clear", *args)) or {"cleared": True},
    )
    monkeypatch.setattr(
        api, "get_chat_integration_config_overlay",
        lambda *args: calls.append(("overlay_get", *args)) or {"overlay": {}},
    )
    monkeypatch.setattr(
        api, "put_chat_integration_config_overlay",
        lambda *args: calls.append(("overlay_put", *args)) or {"overlay": args[-1]},
    )
    monkeypatch.setattr(
        api, "clear_chat_integration_config_overlay",
        lambda *args, **kwargs: (
            calls.append(("overlay_clear", *args, kwargs)) or {"cleared": True}
        ),
    )

    endpoint = base + "/v1/plugins/integrations/selections"
    identity = {
        "tool_plugin_id": "sample.tool",
        "tool_component_id": "search",
        "integration_plugin_id": "sample.integration",
        "integration_component_id": "provider",
    }
    chat_id = conversation["id"]
    assert request_json(endpoint + "?conversation_id=" + chat_id)[0] == 200
    assert request_json(
        endpoint, method="POST",
        payload={**identity, "instance_id": "personal", "conversation_id": chat_id},
    )[0] == 200
    assert request_json(
        endpoint, method="DELETE",
        payload={**identity, "conversation_id": chat_id},
    )[0] == 200

    instance_url = (
        base + "/v1/plugins/integrations/instances/"
        "sample.plugin/sample.integration/personal/config-overlay"
    )
    assert request_json(instance_url + "?conversation_id=" + chat_id)[0] == 200
    assert request_json(
        instance_url, method="PUT",
        payload={"conversation_id": chat_id, "overlay": {"region": "eu"}},
    )[0] == 200
    assert request_json(
        instance_url, method="DELETE",
        payload={"conversation_id": chat_id, "path": ["headers", "accept"]},
    )[0] == 200

    assert calls == [
        ("list", chat_id),
        ("selection_set", "sample.tool", "search", "sample.integration", "provider", "personal", chat_id),
        ("selection_clear", "sample.tool", "search", "sample.integration", "provider", chat_id),
        ("overlay_get", "sample.plugin", "sample.integration", "personal", chat_id),
        ("overlay_put", "sample.plugin", "sample.integration", "personal", chat_id, {"region": "eu"}),
        ("overlay_clear", "sample.plugin", "sample.integration", "personal", chat_id, {"path": ("headers", "accept")}),
    ]


def test_api_global_integration_selection_adapters_delegate_to_injected_runtime_owner():
    calls = []
    owner = SimpleNamespace(
        list_global_integration_selections=lambda *args: (
            calls.append(("list", *args)) or {"data": []}
        ),
        set_global_integration_selection=lambda *args: (
            calls.append(("set", *args)) or {"saved": True}
        ),
        clear_global_integration_selection=lambda *args: (
            calls.append(("clear", *args)) or {"cleared": True}
        ),
        set_chat_integration_selection=lambda *args: (
            calls.append(("chat_set", *args)) or {"saved": True}
        ),
        clear_chat_integration_selection=lambda *args: (
            calls.append(("chat_clear", *args)) or {"cleared": True}
        ),
        get_chat_integration_config_overlay=lambda *args: (
            calls.append(("overlay_get", *args)) or {"overlay": {}}
        ),
        put_chat_integration_config_overlay=lambda *args: (
            calls.append(("overlay_put", *args)) or {"overlay": dict(args[-1])}
        ),
        clear_chat_integration_config_overlay=lambda *args, **kwargs: (
            calls.append(("overlay_clear", *args, kwargs)) or {"cleared": True}
        ),
        clear_chat_integration_config_overlays=lambda *args: (
            calls.append(("overlay_clear_conversation", *args)) or {"removed": 2}
        ),
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.list_global_integration_selections() == {"data": []}
    assert api.list_global_integration_selections("chat-1") == {"data": []}
    assert api.set_global_integration_selection(
        "sample.tool", "search", "sample.integration", "provider", "personal"
    ) == {"saved": True}
    assert api.clear_global_integration_selection(
        "sample.tool", "search", "sample.integration", "provider"
    ) == {"cleared": True}
    assert api.set_chat_integration_selection(
        "sample.tool", "search", "sample.integration", "provider", "work", "chat-1"
    ) == {"saved": True}
    assert api.clear_chat_integration_selection(
        "sample.tool", "search", "sample.integration", "provider", "chat-1"
    ) == {"cleared": True}
    assert api.get_chat_integration_config_overlay(
        "sample.plugin", "sample.integration", "personal", "chat-1"
    ) == {"overlay": {}}
    assert api.put_chat_integration_config_overlay(
        "sample.plugin", "sample.integration", "personal", "chat-1", {"region": "eu"}
    ) == {"overlay": {"region": "eu"}}
    assert api.clear_chat_integration_config_overlay(
        "sample.plugin", "sample.integration", "personal", "chat-1",
        path=("headers", "accept"),
    ) == {"cleared": True}
    assert api.clear_chat_integration_config_overlays("chat-1") == {"removed": 2}
    assert calls == [
        ("list",),
        ("list", "chat-1"),
        ("set", "sample.tool", "search", "sample.integration", "provider", "personal"),
        ("clear", "sample.tool", "search", "sample.integration", "provider"),
        ("chat_set", "sample.tool", "search", "sample.integration", "provider", "work", "chat-1"),
        ("chat_clear", "sample.tool", "search", "sample.integration", "provider", "chat-1"),
        ("overlay_get", "sample.plugin", "sample.integration", "personal", "chat-1"),
        ("overlay_put", "sample.plugin", "sample.integration", "personal", "chat-1", {"region": "eu"}),
        ("overlay_clear", "sample.plugin", "sample.integration", "personal", "chat-1", ("headers", "accept"), {}),
        ("overlay_clear_conversation", "chat-1"),
    ]


def test_api_plugin_config_adapters_delegate_to_injected_runtime_owner():
    calls = []
    config = {"timeout": 30, "bettervramd_auto_start_tools": {"sample_tool": True}}
    owner = SimpleNamespace(
        get_plugin_config=lambda plugin_id: (
            calls.append(("get", plugin_id)) or dict(config)
        ),
        set_plugin_config=lambda plugin_id, value: (
            calls.append(("set", plugin_id, dict(value))) or dict(value)
        ),
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.get_plugin_config("sample.plugin") == config
    assert api.set_plugin_config("sample.plugin", config) == config
    assert calls == [
        ("get", "sample.plugin"),
        ("set", "sample.plugin", config),
    ]

def test_api_component_catalog_adapter_delegates_to_injected_runtime_owner():
    calls = []
    catalog = [{"plugin_id": "sample.plugin", "component_id": "sample.tool"}]
    owner = SimpleNamespace(
        list_component_catalog=lambda: calls.append(("list",)) or catalog
    )
    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = owner
    api._toolbox_lifecycle_owner = None

    assert api.list_component_catalog() == catalog
    assert calls == [("list",)]



def test_plugin_tool_inventory_api_delegates_to_injected_runtime_owner(api_server):
    _, api, base = api_server

    class Owner:
        def __init__(self):
            self.calls = []

        def list_plugin_tools(self, conversation_id=None):
            self.calls.append(conversation_id)
            return [{"plugin_id": "owner.plugin", "conversation_id": conversation_id}]

    local_owner = api._toolbox_lifecycle_owner
    owner = Owner()
    api._toolbox_lifecycle_owner = None
    api._toolbox_runtime_owner = owner
    try:
        status, listing = request_json(base + "/v1/plugins/tools")
        assert status == 200
        assert listing == {
            "data": [{"plugin_id": "owner.plugin", "conversation_id": None}]
        }

        status, scoped = request_json(
            base + "/v1/plugins/tools?conversation_id=chat-123"
        )
        assert status == 200
        assert scoped == {
            "data": [{"plugin_id": "owner.plugin", "conversation_id": "chat-123"}]
        }
        assert owner.calls == [None, "chat-123"]
    finally:
        api._toolbox_lifecycle_owner = local_owner
        api._toolbox_runtime_owner = None

def test_chat_model_tool_catalog_is_built_by_runtime_owner(api_server, monkeypatch):
    from vramd.plugins.model_tool_catalog import ModelToolBinding

    _manager, api, _base = api_server
    snapshot = {
        "definitions": [{
            "type": "function",
            "function": {
                "name": "tool_opaque",
                "description": "Lookup: test",
                "parameters": {"type": "object"},
            },
        }],
        "bindings": {
            "tool_opaque": {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "action_id": "lookup",
            }
        },
    }

    class Owner:
        def build_model_tool_catalog(self, conversation_id):
            assert conversation_id == "chat-123"
            return snapshot

    # Mark this fixture as using the persistent-owner path. The default
    # api_server fixture intentionally exercises the embedded compatibility
    # seam, which dispatches through the local Toolbox application.
    api.installation_manager_state_store = SimpleNamespace(path="runtime-owner-state.json")
    # The fixture also injects a lifecycle owner for its embedded compatibility
    # path. Clear it so this test exercises the persistent Runtime Owner branch.
    api._toolbox_lifecycle_owner = None
    api._toolbox_runtime_owner = None
    monkeypatch.setattr(api, "_get_toolbox_runtime_owner", lambda: Owner())
    monkeypatch.setattr(
        "vramd.api.server.discover_installed_plugins",
        lambda *_args: (_ for _ in ()).throw(AssertionError("API must not discover Plugins")),
    )

    catalog = api._build_chat_tool_catalog("chat-123")

    assert list(catalog.definitions) == snapshot["definitions"]
    binding = catalog.resolve("tool_opaque")
    assert isinstance(binding, ModelToolBinding)
    assert (binding.plugin_id, binding.component_id, binding.action_id) == (
        "sample.plugin", "sample_tool", "lookup"
    )
