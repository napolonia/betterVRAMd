"""Deterministic failure and recovery tests for mock runtime primitives."""

import pytest

from vramd.inference.base import BackendUnavailableError
from tools.mock_runtime import MockModelProfile, SimulatedWorker


def test_simulated_worker_startup_failure_is_one_shot_and_recoverable():
    worker = SimulatedWorker(
        MockModelProfile(name="mock-start-retry", fail_start_attempts=1)
    )

    with pytest.raises(RuntimeError, match="simulated worker startup failure"):
        worker.start("/tmp/mock-start-retry.gguf", gpu_layers=2)

    assert not worker.is_running
    assert worker.process is None

    backend = worker.start("/tmp/mock-start-retry.gguf", gpu_layers=2)

    assert worker.is_running
    assert worker.backend is backend
    assert backend.is_ready()


def test_simulated_worker_wake_failure_can_be_retried_without_recreating_worker():
    worker = SimulatedWorker(
        MockModelProfile(name="mock-wake-retry", fail_wake_attempts=1)
    )
    backend = worker.start("/tmp/mock-wake-retry.gguf", gpu_layers=2)
    worker.sleep_model()

    with pytest.raises(RuntimeError, match="simulated worker wake failure"):
        worker.wake_model()

    assert worker.is_running
    assert worker.is_asleep
    assert not backend.is_ready()

    worker.wake_model()

    assert worker.is_running
    assert not worker.is_asleep
    assert backend.is_ready()


def test_simulated_inference_failure_is_one_shot_and_recoverable():
    worker = SimulatedWorker(
        MockModelProfile(
            name="mock-inference-retry",
            response="Recovered response.",
            fail_inference_attempts=1,
        )
    )
    backend = worker.start("/tmp/mock-inference-retry.gguf", gpu_layers=2)
    messages = [{"role": "user", "content": "Please respond."}]

    with pytest.raises(BackendUnavailableError, match="simulated inference failure"):
        backend.generate_messages(messages)

    result = backend.generate_messages(messages)

    assert result.text == "Recovered response."
    assert backend.is_ready()


def test_quarantined_simulated_worker_stays_unusable_until_stopped():
    worker = SimulatedWorker(MockModelProfile(name="mock-quarantine"))
    worker.start("/tmp/mock-quarantine.gguf", gpu_layers=2)

    worker.quarantine("scripted failure")

    assert worker.is_quarantined
    assert not worker.is_running
    with pytest.raises(RuntimeError, match="quarantined"):
        worker.start("/tmp/mock-quarantine.gguf", gpu_layers=2)

    worker.stop()
    assert worker.process is None
    assert worker.model_state == "unloaded"
    with pytest.raises(RuntimeError, match="quarantined"):
        worker.start("/tmp/mock-quarantine.gguf", gpu_layers=2)
