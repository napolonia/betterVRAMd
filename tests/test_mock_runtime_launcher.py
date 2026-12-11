"""Tests for the isolated manual mock-runtime launcher."""

import json
import urllib.request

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



def test_manual_profiles_use_visible_paced_generation():
    session = start_mock_runtime(
        __import__("pathlib").Path("/tmp/mock-runtime-paced-test"),
        model_count=2,
    )
    try:
        assert all(profile.chunk_delay_seconds == 0.15 for profile in session.profiles)
        assert all(len(profile.response) >= 250 for profile in session.profiles)
        assert all(len(profile.reasoning) >= 80 for profile in session.profiles)
    finally:
        session.stop()
