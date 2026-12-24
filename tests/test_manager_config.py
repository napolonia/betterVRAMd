"""Tests for safe, session-only runtime configuration updates."""


import pytest

from vramd.core.config import VRAMdConfig
from vramd.core.manager import ManagerState, VRAMdManager


@pytest.fixture
def manager(tmp_path):
    config = VRAMdConfig(
        gpu_enabled=False,
        model_directory=tmp_path / "models",
        registry_file=tmp_path / "registry.json",
        cache_directory=tmp_path / "cache",
        log_directory=tmp_path / "logs",
    )
    instance = VRAMdManager(config)
    instance.state = ManagerState.RUNNING
    return instance


def test_runtime_config_update_validates_and_propagates_shared_settings(manager):
    updated = manager.update_config({
        "context_size": 4096,
        "gpu_offload": 0.25,
        "threads": 8,
        "max_vram_mb": 2200,
    })

    assert updated["context_size"] == 4096
    assert updated["gpu_offload"] == 0.25
    assert manager.memory_estimator.context_size == 4096
    assert manager.lifecycle.config is manager.config
    assert manager.lifecycle.worker.config is manager.config
    assert manager.metadata_inspector.config is manager.config
    assert manager.budget_calculator.config is manager.config


def test_runtime_config_update_controls_sleeping_worker_retention(manager):
    updated = manager.update_config({"max_retained_sleeping_workers": 0})

    assert updated["max_retained_sleeping_workers"] == 0
    assert manager.config.max_retained_sleeping_workers == 0
    assert manager.lifecycle.config.max_retained_sleeping_workers == 0

    with pytest.raises(ValueError):
        manager.update_config({"max_retained_sleeping_workers": -1})

    assert manager.config.max_retained_sleeping_workers == 0


def test_runtime_config_update_rejects_unknown_settings(manager):
    with pytest.raises(ValueError, match="not editable"):
        manager.update_config({"api_port": 9000})


def test_runtime_config_update_rejects_invalid_values_without_partial_changes(manager):
    previous = manager.config

    with pytest.raises(ValueError):
        manager.update_config({"context_size": 128, "threads": 8})

    assert manager.config is previous
    assert manager.config.context_size == 2048
    assert manager.config.threads == 4


def test_runtime_config_update_requires_model_and_cache_unloaded(manager):
    manager.lifecycle._active_model = "demo"

    with pytest.raises(RuntimeError, match="Unload the active model"):
        manager.update_config({"context_size": 4096})


def test_runtime_config_update_rejects_a_tracked_worker(manager):
    manager.lifecycle.worker._process = object()

    with pytest.raises(RuntimeError, match="Unload the active model"):
        manager.update_config({"threads": 8})


def test_runtime_config_update_rejects_queued_requests(manager, monkeypatch):
    monkeypatch.setattr(
        manager.scheduler,
        "get_status",
        lambda: {"queued": 1, "running": 0},
    )

    with pytest.raises(RuntimeError, match="queued or running"):
        manager.update_config({"threads": 8})


def test_estimate_safety_multiplier_is_runtime_editable_and_propagated(manager):
    updated = manager.update_config({"estimate_safety_multiplier": 1.0})

    assert updated["estimate_safety_multiplier"] == 1.0
    assert manager.config.estimate_safety_multiplier == 1.0
    assert manager.memory_estimator.safety_margin == 1.0

    with pytest.raises(ValueError, match="estimate_safety_multiplier"):
        manager.update_config({"estimate_safety_multiplier": 0.99})

    assert manager.config.estimate_safety_multiplier == 1.0
    assert manager.memory_estimator.safety_margin == 1.0


def test_gpu_budget_overcommit_is_a_session_only_runtime_setting(manager):
    assert manager.config.allow_gpu_overcommit is False

    updated = manager.update_config({"allow_gpu_overcommit": True})

    assert updated["allow_gpu_overcommit"] is True
    assert manager.config.allow_gpu_overcommit is True
    assert manager.lifecycle.config.allow_gpu_overcommit is True

    with pytest.raises(ValueError):
        manager.update_config({"allow_gpu_overcommit": "not-a-boolean"})

    assert manager.config.allow_gpu_overcommit is True



def test_message_summary_strategy_is_opt_in_and_requires_worker_restart(manager):
    assert manager.config.context_message_summaries_enabled is False

    with pytest.raises(ValueError, match="not editable"):
        manager.update_config({"context_message_summaries_enabled": True})

    assert manager.config.context_message_summaries_enabled is False

def test_sleep_before_unload_is_runtime_editable_and_propagated(manager):
    assert manager.config.sleep_before_unload is False

    updated = manager.update_config({"sleep_before_unload": True})

    assert updated["sleep_before_unload"] is True
    assert manager.config.sleep_before_unload is True
    assert manager.lifecycle.config.sleep_before_unload is True

    with pytest.raises(ValueError):
        manager.update_config({"sleep_before_unload": "not-a-boolean"})

    assert manager.config.sleep_before_unload is True
