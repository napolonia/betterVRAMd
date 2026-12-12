"""Tests for the isolated manual mock-runtime launcher."""

import json
import urllib.request
from urllib.parse import quote

import pytest

from tools.mock_runtime.launcher import start_mock_runtime


def test_manual_mock_runtime_is_isolated_and_serves_the_real_webui(tmp_path):
    session = start_mock_runtime(tmp_path / "session", model_count=3)

    try:
        assert session.url.startswith("http://127.0.0.1:")
        assert session.manager.config.model_directory == tmp_path / "session" / "models"
        for path in (
            session.manager.config.cache_directory,
            session.manager.config.log_directory,
            session.manager.config.registry_file,
            session.manager.config.conversation_database_file,
            session.manager.config.attachment_directory,
            session.manager.config.library_directory,
            session.manager.config.runtime_directory,
        ):
            assert path.is_relative_to(tmp_path / "session")

        with urllib.request.urlopen(session.url + "/", timeout=5) as response:
            assert response.status == 200
            assert b"betterVRAMd" in response.read()

        with urllib.request.urlopen(session.url + "/v1/models", timeout=5) as response:
            models = json.loads(response.read().decode("utf-8"))["data"]
        assert {item["name"] for item in models} == {
            "mock-model-01", "mock-model-02", "mock-model-03"
        }
        assert {
            item["name"]: item["mmproj_compatibility"] for item in models
        } == {
            "mock-model-01": "structurally_compatible_unverified",
            "mock-model-02": "none",
            "mock-model-03": "definite_mismatch",
        }

        with urllib.request.urlopen(
            session.url + "/v1/models/discover?directory=" + quote(str(session.manager.config.model_directory)),
            timeout=5,
        ) as response:
            discovered = json.loads(response.read().decode("utf-8"))["data"]
        assert {
            item["name"]: item["mmproj_compatibility"] for item in discovered
        }["mock-model-03"] == "definite_mismatch"

        preview_path = session.manager.model_registry.models["mock-model-03"].mmproj_path
        with urllib.request.urlopen(
            session.url + "/v1/models/mock-model-03/projector-preview?path=" + quote(str(preview_path)),
            timeout=5,
        ) as response:
            preview = json.loads(response.read().decode("utf-8"))["data"]
        assert preview["mmproj_compatibility"] == "definite_mismatch"
        assert preview["mmproj_compatibility_reasons"]

        # Load out of registration order: each worker must still receive the
        # profile belonging to the requested model, not factory creation order.
        session.manager.load_model("mock-model-02")
        worker = session.manager.lifecycle.worker_pool.get("mock-model-02")
        assert worker.profile.name == "mock-model-02"
        session.manager.load_model("mock-model-01")
        worker = session.manager.lifecycle.worker_pool.get("mock-model-01")
        assert worker.profile.name == "mock-model-01"
    finally:
        session.stop()

    assert session.api.address is None
    assert session.manager.state.value == "stopped"


def test_constrained_mock_scenario_reports_zero_safe_gpu_budget(tmp_path):
    session = start_mock_runtime(
        tmp_path / "constrained", model_count=2, scenario="constrained"
    )
    try:
        budget = session.manager.get_resource_budget()
        assert budget.allocatable_vram_mb == 0
        assert budget.gpu_allowed is False
        assert session.manager.get_resource_status()["gpu"]["gpu_utilization_percent"] == 96
    finally:
        session.stop()


def test_failure_scenario_profiles_have_deterministic_inference_failure(tmp_path):
    session = start_mock_runtime(
        tmp_path / "failure", model_count=1, scenario="failure"
    )
    try:
        assert session.profiles[0].fail_inference_attempts == 1
    finally:
        session.stop()



def test_manual_profiles_use_visible_paced_generation(tmp_path):
    session = start_mock_runtime(
        tmp_path / "paced",
        model_count=2,
    )
    try:
        assert all(profile.chunk_delay_seconds == 0.12 for profile in session.profiles)
        assert all(len(profile.response) >= 250 for profile in session.profiles)
        assert all(len(profile.reasoning) >= 80 for profile in session.profiles)
    finally:
        session.stop()


@pytest.mark.parametrize("policy", ["drain_active", "fair"])
def test_mock_launcher_applies_scheduler_policy_only_to_session(tmp_path, policy):
    session = start_mock_runtime(
        tmp_path / policy,
        model_count=2,
        scheduler_policy=policy,
    )
    try:
        assert session.manager.config.scheduler_model_selection_policy == policy
        assert session.manager.scheduler.model_selection_policy == policy
    finally:
        session.stop()


def test_mock_launcher_rejects_unknown_scheduler_policy(tmp_path):
    with pytest.raises(ValueError, match="scheduler_policy"):
        start_mock_runtime(tmp_path / "invalid", scheduler_policy="weighted")


def test_mock_launcher_registers_projectors_and_passes_them_to_workers(tmp_path):
    session = start_mock_runtime(tmp_path / "projectors", model_count=4)
    try:
        models = session.manager.model_registry.models
        assert models["mock-model-01"].mmproj_path.name == "mmproj-mock-model-01.gguf"
        assert models["mock-model-02"].mmproj_path is None
        assert models["mock-model-03"].mmproj_path.name == "mmproj-mock-model-03.gguf"
        assert models["mock-model-04"].mmproj_path.name == "mmproj-mock-model-04.gguf"

        compatible = session.manager.lifecycle.inspect_model("mock-model-01")
        mismatch = session.manager.lifecycle.inspect_model("mock-model-03")
        unverified = session.manager.lifecycle.inspect_model("mock-model-04")
        assert compatible["mmproj_compatibility"] == "structurally_compatible_unverified"
        assert mismatch["mmproj_compatibility"] == "definite_mismatch"
        assert unverified["mmproj_compatibility"] == "unverified"

        session.manager.load_model("mock-model-01")
        worker = session.manager.lifecycle.worker_pool.get("mock-model-01")
        assert worker.mmproj_path == models["mock-model-01"].mmproj_path
        session.manager.load_model("mock-model-02")
        session.manager.load_model("mock-model-01")
        retained_worker = session.manager.lifecycle.worker_pool.get("mock-model-01")
        assert retained_worker is worker
        assert retained_worker.mmproj_path == models["mock-model-01"].mmproj_path

        session.manager.load_model("mock-model-04")
        unverified_worker = session.manager.lifecycle.worker_pool.get("mock-model-04")
        assert unverified_worker.mmproj_path == models["mock-model-04"].mmproj_path
    finally:
        session.stop()


def test_mock_projector_can_be_attached_changed_and_removed_only_when_unloaded(tmp_path):
    session = start_mock_runtime(tmp_path / "projector-edit", model_count=2)
    model_directory = session.manager.config.model_directory
    first = model_directory / "mmproj-custom-projector-a.gguf"
    second = model_directory / "mmproj-custom-projector-b.gguf"
    first.write_bytes(b"placeholder projector A")
    second.write_bytes(b"placeholder projector B")
    try:
        model = session.manager.lifecycle.set_model_projector("mock-model-02", str(first))
        assert model.mmproj_path == first.resolve()
        assert session.manager.lifecycle.inspect_model("mock-model-02")["mmproj_compatibility"] == "unverified"

        session.manager.load_model("mock-model-02")
        worker = session.manager.lifecycle.worker_pool.get("mock-model-02")
        assert worker.mmproj_path == first.resolve()
        with pytest.raises(RuntimeError, match="Unload the active worker"):
            session.manager.lifecycle.set_model_projector("mock-model-02", str(second))

        session.manager.unload_model("mock-model-02")
        changed = session.manager.lifecycle.set_model_projector("mock-model-02", str(second))
        assert changed.mmproj_path == second.resolve()

        removed = session.manager.lifecycle.set_model_projector("mock-model-02", None)
        assert removed.mmproj_path is None
        assert session.manager.lifecycle.inspect_model("mock-model-02")["mmproj_compatibility"] == "none"
    finally:
        session.stop()



def test_mock_incompatible_projector_uses_real_force_preflight_rule(tmp_path):
    session = start_mock_runtime(tmp_path / "mismatch", model_count=3)
    try:
        with pytest.raises(RuntimeError, match="compatibility preflight failed"):
            session.manager.load_model("mock-model-03")
        assert session.manager.load_model("mock-model-03", force=True) == "mock-model-03"
        worker = session.manager.lifecycle.worker_pool.get("mock-model-03")
        assert worker.mmproj_path.name == "mmproj-mock-model-03.gguf"
    finally:
        session.stop()



def test_projector_compatibility_metadata_is_cached_between_model_list_refreshes(tmp_path):
    session = start_mock_runtime(tmp_path / "metadata-cache", model_count=4)
    try:
        inspector = session.manager.metadata_inspector
        original_inspect = inspector.inspect
        calls = []

        def counted_inspect(path):
            calls.append(str(path))
            return original_inspect(path)

        inspector.inspect = counted_inspect
        first = session.manager.list_models()
        first_call_count = len(calls)
        second = session.manager.list_models()

        # Startup now prepares and persists metadata before the mock server
        # becomes available, so ordinary list refreshes perform no inspection.
        assert first_call_count == 0
        assert len(calls) == first_call_count
        assert {
            item["name"]: item["mmproj_compatibility"] for item in second
        }["mock-model-04"] == "unverified"
    finally:
        session.stop()
