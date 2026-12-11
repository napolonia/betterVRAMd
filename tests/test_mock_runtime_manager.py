"""Manager-level tests for the disposable multi-model mock runtime."""

from pathlib import Path
import json
import urllib.request


from vramd.api.server import BetterVRAMdAPI
from vramd.core.config import VRAMdConfig
from vramd.core.dependencies import ManagerDependencies
from vramd.core.manager import VRAMdManager
from tools.mock_runtime import (
    MockModelProfile,
    MockResourceTelemetry,
    SimulatedGPUMonitor,
    SimulatedMetadataInspector,
    SimulatedSystemMonitor,
    SimulatedWorkerFactory,
    UnavailableLlamaCppEstimator,
)


def _make_manager(tmp_path, profiles, telemetry=None):
    model_directory = tmp_path / "models"
    model_directory.mkdir()
    config = VRAMdConfig(
        project_root=tmp_path,
        model_directory=model_directory,
        cache_directory=tmp_path / "cache",
        log_directory=tmp_path / "logs",
        registry_file=tmp_path / "registry" / "models.json",
        conversation_database_file=tmp_path / "db" / "conversations.sqlite3",
        attachment_directory=tmp_path / "attachments",
        library_directory=tmp_path / "library",
        runtime_directory=tmp_path / "runtime",
        config_directory=tmp_path / "config",
        llama_cpp_directory=tmp_path / "llama.cpp",
        llama_cli=tmp_path / "llama.cpp" / "llama-cli",
        llama_server=tmp_path / "llama.cpp" / "llama-server",
        gpu_enabled=True,
        gpu_offload="max",
        max_vram_mb=4096,
        minimum_free_vram_mb=256,
        max_ram_mb=8192,
        memory_reserve_mb=512,
        runtime_overhead_reserve_mb=0,
        context_size=512,
        logging_enabled=False,
        file_logging=False,
        console_logging=False,
    )
    factory = SimulatedWorkerFactory(profiles)
    telemetry = telemetry or MockResourceTelemetry()
    manager = VRAMdManager(
        config,
        dependencies=ManagerDependencies(
            worker_factory=factory,
            metadata_inspector=SimulatedMetadataInspector(profiles),
            llama_cpp_estimator=UnavailableLlamaCppEstimator(),
            system_monitor=SimulatedSystemMonitor(telemetry),
            gpu_monitor=SimulatedGPUMonitor(telemetry),
        ),
    )
    return manager, factory, model_directory


def test_real_manager_loads_and_retains_multiple_simulated_models(tmp_path):
    profiles = [
        MockModelProfile(name="mock-alpha", response="Alpha says hello."),
        MockModelProfile(name="mock-beta", response="Beta says hello."),
    ]
    manager, factory, model_directory = _make_manager(tmp_path, profiles)
    alpha_path = model_directory / "mock-alpha.gguf"
    beta_path = model_directory / "mock-beta.gguf"
    alpha_path.write_bytes(b"placeholder alpha GGUF fixture")
    beta_path.write_bytes(b"placeholder beta GGUF fixture")

    try:
        manager.start()
        manager.lifecycle.register_model(str(alpha_path))
        manager.lifecycle.register_model(str(beta_path))

        assert manager.load_model("mock-alpha", gpu="max") == "mock-alpha"
        alpha_worker = manager.lifecycle.worker_pool.get("mock-alpha")
        assert alpha_worker is not None
        assert alpha_worker.is_running
        assert not alpha_worker.is_asleep

        assert manager.load_model("mock-beta", gpu="max") == "mock-beta"
        beta_worker = manager.lifecycle.worker_pool.get("mock-beta")
        assert beta_worker is not None
        assert beta_worker is not alpha_worker
        assert beta_worker.is_running
        assert not beta_worker.is_asleep
        assert alpha_worker.is_running
        assert alpha_worker.is_asleep

        # The real manager and scheduler can execute against the simulated backend.
        request = manager.submit_request(
            model_name="mock-beta",
            messages=[{"role": "user", "content": "Say hello."}],
            max_tokens=64,
        )
        result = manager.execute_next()
        assert result.request_id == request.request_id
        assert result.result.text == "Beta says hello."

        # Switching back wakes the retained worker and sleeps the other one.
        assert manager.load_model("mock-alpha", gpu="max") == "mock-alpha"
        assert alpha_worker.is_running
        assert not alpha_worker.is_asleep
        assert beta_worker.is_running
        assert beta_worker.is_asleep

        manager.unload_model("mock-beta")
        assert not beta_worker.is_running
        assert manager.lifecycle.worker_pool.get("mock-beta") is None
        assert alpha_worker.is_running

        assert len(factory.created) == 2
        assert manager.model_registry.models.keys() == {"mock-alpha", "mock-beta"}
    finally:
        manager.stop()

    assert manager.lifecycle.worker_pool.models() == ()
    assert manager.ram_cache.list_cached() == []
    assert alpha_worker.process is None
    assert beta_worker.process is None



def test_real_manager_queue_cancellation_and_cross_model_dispatch(tmp_path):
    profiles = [
        MockModelProfile(name="mock-alpha", response="Alpha completed."),
        MockModelProfile(name="mock-beta", response="Beta completed."),
    ]
    manager, _factory, model_directory = _make_manager(tmp_path, profiles)
    alpha_path = model_directory / "mock-alpha.gguf"
    beta_path = model_directory / "mock-beta.gguf"
    alpha_path.write_bytes(b"placeholder alpha GGUF fixture")
    beta_path.write_bytes(b"placeholder beta GGUF fixture")

    try:
        manager.start()
        manager.lifecycle.register_model(str(alpha_path))
        manager.lifecycle.register_model(str(beta_path))
        manager.load_model("mock-alpha", gpu="max")

        alpha_first = manager.submit_request(model_name="mock-alpha", prompt="first")
        alpha_cancelled = manager.submit_request(model_name="mock-alpha", prompt="cancel me")
        beta_request = manager.submit_request(model_name="mock-beta", prompt="other model")

        assert manager.cancel_request(alpha_cancelled.request_id) == "cancelled"
        assert manager.get_request(alpha_cancelled.request_id).status.value == "cancelled"
        assert manager.get_queue_status()["queued"] == 2

        first_result = manager.execute_next()
        assert first_result.request_id == alpha_first.request_id
        assert first_result.status.value == "completed"

        # The real manager switches the active worker before dispatching beta.
        beta_result = manager.execute_next()
        assert beta_result.request_id == beta_request.request_id
        assert beta_result.status.value == "completed"
        assert beta_result.result.text == "Beta completed."
        assert manager.get_queue_status()["queued"] == 0
        assert manager.get_queue_status()["cancelled"] == 1
        assert manager.get_queue_status()["completed"] == 2
    finally:
        manager.stop()


def test_real_manager_cooperatively_cancels_mock_generation_and_keeps_partial_output(tmp_path):
    partial_response = "First chunk then the rest of the response."
    profiles = [
        MockModelProfile(name="mock-alpha", response=partial_response),
    ]
    manager, _factory, model_directory = _make_manager(tmp_path, profiles)
    alpha_path = model_directory / "mock-alpha.gguf"
    alpha_path.write_bytes(b"placeholder alpha GGUF fixture")

    try:
        manager.start()
        manager.lifecycle.register_model(str(alpha_path))
        manager.load_model("mock-alpha", gpu="max")
        request = manager.submit_request(
            model_name="mock-alpha",
            messages=[{"role": "user", "content": "Start a response."}],
        )
        cancellation_results = []

        def cancel_after_first_content_chunk(channel, _chunk):
            if channel == "content" and not cancellation_results:
                cancellation_results.append(
                    manager.cancel_request(request.request_id)
                )

        result = manager.execute_next(on_event=cancel_after_first_content_chunk)

        assert cancellation_results == ["requested"]
        assert result.request_id == request.request_id
        assert result.status.value == "cancelled"
        assert result.result.text == partial_response[:12]
        assert result.result.text
        assert manager.get_queue_status()["cancelled"] == 1
    finally:
        manager.stop()



def test_real_manager_monitoring_and_resource_budget_follow_simulated_telemetry(tmp_path):
    profiles = [MockModelProfile(name="mock-alpha")]
    healthy = MockResourceTelemetry(
        total_ram_mb=16384,
        available_ram_mb=12000,
        total_swap_mb=4096,
        available_swap_mb=3500,
        total_vram_mb=4096,
        used_vram_mb=1024,
        gpu_name="Mock GPU Healthy",
        gpu_utilization_percent=37,
        temperature_c=48,
    )
    manager, _factory, _model_directory = _make_manager(
        tmp_path, profiles, telemetry=healthy
    )

    try:
        manager.start()

        status = manager.get_resource_status()
        assert status["system"]["available_ram_mb"] == 12000
        assert status["system"]["used_ram_mb"] == 4384
        assert status["gpu"]["device_name"] == "Mock GPU Healthy"
        assert status["gpu"]["used_vram_mb"] == 1024
        assert status["gpu"]["free_vram_mb"] == 3072
        assert status["gpu"]["gpu_utilization_percent"] == 37
        assert status["gpu"]["temperature_c"] == 48

        budget = manager.get_resource_budget()
        assert budget.available_vram_mb == 3072
        assert budget.allocatable_vram_mb == 2816
        assert budget.allocatable_ram_mb == 8192
        assert budget.gpu_allowed is True

        # Change only the deterministic provider snapshot. The real manager
        # and budget calculator must immediately report constrained capacity.
        manager.system_monitor.telemetry = MockResourceTelemetry(
            total_ram_mb=16384,
            available_ram_mb=400,
            total_swap_mb=4096,
            available_swap_mb=1024,
            total_vram_mb=4096,
            used_vram_mb=3900,
            gpu_name="Mock GPU Constrained",
            gpu_utilization_percent=96,
            temperature_c=81,
        )
        manager.gpu_monitor.telemetry = manager.system_monitor.telemetry

        constrained_status = manager.get_resource_status()
        assert constrained_status["system"]["available_ram_mb"] == 400
        assert constrained_status["gpu"]["free_vram_mb"] == 196
        assert constrained_status["gpu"]["gpu_utilization_percent"] == 96
        assert constrained_status["gpu"]["temperature_c"] == 81

        constrained_budget = manager.get_resource_budget()
        assert constrained_budget.allocatable_ram_mb == 0
        assert constrained_budget.allocatable_vram_mb == 0
        assert constrained_budget.gpu_allowed is False
        assert "Insufficient available system RAM." in constrained_budget.warnings
        assert "Insufficient safe GPU memory." in constrained_budget.warnings
    finally:
        manager.stop()



def test_real_api_exposes_mock_models_queue_monitoring_and_resource_budget(tmp_path):
    profiles = [
        MockModelProfile(name="mock-alpha", response="Alpha API response."),
        MockModelProfile(name="mock-beta", response="Beta API response."),
    ]
    telemetry = MockResourceTelemetry(
        available_ram_mb=10000,
        total_vram_mb=4096,
        used_vram_mb=1200,
        gpu_name="Mock API GPU",
        gpu_utilization_percent=42,
        temperature_c=51,
    )
    manager, _factory, model_directory = _make_manager(
        tmp_path, profiles, telemetry=telemetry
    )
    for profile in profiles:
        (model_directory / f"{profile.name}.gguf").write_bytes(
            f"placeholder {profile.name}".encode()
        )

    api = BetterVRAMdAPI(manager, host="127.0.0.1", port=0, queue_worker=True)
    try:
        manager.start()
        for profile in profiles:
            manager.lifecycle.register_model(
                str(model_directory / f"{profile.name}.gguf")
            )
        api.start()
        host, port = api.address
        base_url = f"http://{host}:{port}"

        def get_json(path):
            with urllib.request.urlopen(base_url + path, timeout=5) as response:
                assert response.status == 200
                return json.loads(response.read().decode("utf-8"))

        models = get_json("/v1/models")["data"]
        assert {item["name"] for item in models} == {"mock-alpha", "mock-beta"}

        status = get_json("/v1/status")
        assert status["state"] == "running"
        assert status["registered_models"] == 2

        resources = get_json("/v1/resources")
        assert resources["gpu"]["device_name"] == "Mock API GPU"
        assert resources["gpu"]["used_vram_mb"] == 1200
        assert resources["gpu"]["gpu_utilization_percent"] == 42
        assert resources["system"]["available_ram_mb"] == 10000

        budget = get_json("/v1/resource-budget")
        assert budget["allocatable_vram_mb"] == 2640
        assert budget["gpu_allowed"] is True

        queue = get_json("/v1/queue")
        assert queue["queued"] == 0
        assert queue["running"] == 0
        assert queue["worker_enabled"] is True
        assert queue["worker_running"] is True
    finally:
        api.stop()
        manager.stop()


def test_real_manager_only_forwards_reasoning_budget_when_mock_template_supports_it(tmp_path):
    profiles = [
        MockModelProfile(
            name="mock-supported-budget",
            response="Supported final answer.",
            supports_reasoning=True,
            supports_thinking_toggle=True,
            supports_reasoning_budget=True,
        ),
        MockModelProfile(
            name="mock-no-budget",
            response="Reasoning without budget support.",
            supports_reasoning=True,
            supports_reasoning_budget=False,
        ),
        MockModelProfile(
            name="mock-no-reasoning",
            response="Final-only fallback answer.",
            supports_reasoning=False,
            supports_thinking_toggle=False,
            supports_reasoning_budget=False,
        ),
    ]
    manager, _factory, model_directory = _make_manager(tmp_path, profiles)

    try:
        manager.start()
        for profile in profiles:
            manager.lifecycle.register_model(
                str(model_directory / f"{profile.name}.gguf")
            )
            (model_directory / f"{profile.name}.gguf").write_bytes(
                f"placeholder {profile.name}".encode()
            )

        supported = manager.submit_request(
            model_name="mock-supported-budget",
            messages=[{"role": "user", "content": "Use supported reasoning."}],
            thinking=True,
            max_tokens=512,
        )
        supported_result = manager.execute_next()
        assert supported_result.request_id == supported.request_id
        supported_backend = manager.lifecycle.backend
        assert supported_backend.get_chat_capabilities()["supports_reasoning_budget"] is True
        assert supported_backend.last_reasoning_channel is True
        assert supported_backend.last_thinking is True
        assert supported_backend.last_reasoning_budget_tokens == 256

        no_budget = manager.submit_request(
            model_name="mock-no-budget",
            messages=[{"role": "user", "content": "Use reasoning without a budget."}],
            thinking=True,
            max_tokens=512,
        )
        no_budget_result = manager.execute_next()
        assert no_budget_result.request_id == no_budget.request_id
        no_budget_backend = manager.lifecycle.backend
        assert no_budget_backend.get_chat_capabilities()["supports_reasoning_channel"] is True
        assert no_budget_backend.get_chat_capabilities()["supports_reasoning_budget"] is False
        assert no_budget_backend.last_reasoning_channel is True
        assert no_budget_backend.last_reasoning_budget_tokens is None

        no_reasoning = manager.submit_request(
            model_name="mock-no-reasoning",
            messages=[{"role": "user", "content": "Use safe final-only fallback."}],
            thinking=None,
            max_tokens=512,
        )
        no_reasoning_result = manager.execute_next()
        assert no_reasoning_result.request_id == no_reasoning.request_id
        no_reasoning_backend = manager.lifecycle.backend
        assert no_reasoning_backend.get_chat_capabilities()["supports_reasoning_channel"] is False
        assert no_reasoning_backend.get_chat_capabilities()["supports_reasoning_budget"] is False
        assert no_reasoning_backend.last_reasoning_channel is False
        assert no_reasoning_backend.last_reasoning_budget_tokens is None
        assert no_reasoning_result.result.text == "Final-only fallback answer."
    finally:
        manager.stop()


def test_real_manager_and_api_persist_reasoning_only_mock_completion_as_incomplete(tmp_path):
    profile = MockModelProfile(
        name="mock-reasoning-only",
        response="",
        reasoning="A deterministic reasoning trace with no final answer.",
        finish_reason="length",
        supports_reasoning=True,
        supports_thinking_toggle=True,
        supports_reasoning_budget=True,
    )
    manager, _factory, model_directory = _make_manager(tmp_path, [profile])
    model_path = model_directory / "mock-reasoning-only.gguf"
    model_path.write_bytes(b"placeholder reasoning-only model")

    try:
        manager.start()
        manager.lifecycle.register_model(str(model_path))
        conversation = manager.conversation_database.create_conversation()
        user_message = manager.conversation_database.append_message(
            conversation["id"],
            "user",
            "Produce a thought but no final answer.",
            client_message_id="mock-reasoning-only-user",
        )
        request = manager.submit_request(
            model_name=profile.name,
            messages=[{"role": "user", "content": "Produce a thought but no final answer."}],
            thinking=True,
            max_tokens=512,
        )
        manager.conversation_database.link_message_to_request(
            conversation["id"], user_message["id"], request.request_id
        )
        completed = manager.execute_next()
        assert completed.request_id == request.request_id
        assert completed.status.value == "completed"
        assert completed.result.text == ""
        assert completed.result.reasoning_text == profile.reasoning
        assert completed.result.finish_reason == "length"

        api = BetterVRAMDAPI(manager, manager.config, port=0, queue_worker=False)
        api._persist_conversation_request(manager.get_request(request.request_id))

        saved = manager.conversation_database.get_conversation(conversation["id"])
        outcome = saved["messages"][-1]["content"]
        assert outcome["status"] == "incomplete"
        assert outcome["error"] == "Generation ended before a final answer was produced."
        assert outcome["partial_text"] == ""
        assert outcome["reasoning_content"] == profile.reasoning
        assert saved["messages"][-1]["generation_metadata"] is None
    finally:
        manager.stop()
