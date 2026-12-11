"""Tests for the detachable in-process mock worker foundation."""

from tools.mock_runtime import (
    MockModelProfile,
    SimulatedWorker,
    SimulatedWorkerFactory,
)


def test_simulated_worker_implements_load_sleep_wake_and_unload_contract():
    profile = MockModelProfile(name="mock-alpha", response="Alpha response")
    worker = SimulatedWorker(profile)
    progress = []

    backend = worker.start(
        model_path="/isolated/mock-alpha.gguf",
        gpu_layers=4,
        progress_callback=lambda stage, detail: progress.append((stage, detail)),
    )

    assert worker.is_running
    assert not worker.is_asleep
    assert worker.process is not None
    assert worker.process.pid is None
    assert worker.backend is backend
    assert backend.is_ready()
    assert progress[0][0] == "loading_model"

    worker.sleep_model()
    assert worker.is_running
    assert worker.is_asleep
    assert not backend.is_ready()

    worker.wake_model()
    assert worker.is_running
    assert not worker.is_asleep
    assert backend.is_ready()

    worker.stop()
    assert not worker.is_running
    assert worker.process is None
    assert worker.backend is None
    assert worker.model_state == "unloaded"


def test_simulated_backend_streams_deterministic_content_and_reasoning():
    profile = MockModelProfile(
        name="mock-reasoning",
        response="A deterministic answer.",
        reasoning="A deterministic thought.",
    )
    worker = SimulatedWorker(profile)
    backend = worker.start("/tmp/mock-reasoning.gguf", gpu_layers=2)
    events = []
    tokens = []

    result = backend.generate_messages(
        [{"role": "user", "content": "Explain the test."}],
        reasoning_channel=True,
        thinking=True,
        on_event=lambda channel, chunk: events.append((channel, chunk)),
        on_token=tokens.append,
    )

    assert result.text == "A deterministic answer."
    assert result.reasoning_text == "A deterministic thought."
    assert "".join(chunk for channel, chunk in events if channel == "reasoning") == result.reasoning_text
    assert "".join(chunk for channel, chunk in events if channel == "content") == result.text
    assert "".join(tokens) == result.text

    worker.sleep_model()
    try:
        backend.generate("This must not run while asleep.")
    except RuntimeError:
        pass
    else:
        raise AssertionError("sleeping backend unexpectedly accepted inference")


def test_simulated_worker_factory_creates_distinct_profiled_workers():
    factory = SimulatedWorkerFactory([
        MockModelProfile(name="mock-alpha"),
        MockModelProfile(name="mock-beta"),
    ])

    first = factory()
    second = factory()

    assert first is not second
    assert first.profile.name == "mock-alpha"
    assert second.profile.name == "mock-beta"
    assert factory.created == [first, second]
