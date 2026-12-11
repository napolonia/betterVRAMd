"""Tests for the detachable in-process mock worker foundation."""

from time import monotonic

from vramd.inference.base import InferenceCancelledError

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



def test_simulated_backend_honors_chunk_delay_and_reports_elapsed_time():
    profile = MockModelProfile(
        name="mock-paced",
        response="A response long enough to span multiple chunks.",
        chunk_delay_seconds=0.02,
    )
    backend = SimulatedWorker(profile).start("/tmp/mock-paced.gguf", gpu_layers=1)
    started_at = monotonic()

    result = backend.generate_messages(
        [{"role": "user", "content": "Test pacing."}],
        reasoning_channel=True,
        thinking=True,
    )

    elapsed = monotonic() - started_at
    assert elapsed >= 0.06
    assert result.total_duration_seconds >= 0.06
    assert result.generation_tokens_per_second > 0


def test_simulated_backend_cancellation_interrupts_chunk_delay():
    profile = MockModelProfile(
        name="mock-cancellable",
        response="A long response that would normally take several paced chunks.",
        chunk_delay_seconds=1.0,
    )
    backend = SimulatedWorker(profile).start("/tmp/mock-cancellable.gguf", gpu_layers=1)
    emitted = []

    try:
        backend.generate_messages(
            [{"role": "user", "content": "Cancel promptly."}],
            on_event=lambda channel, chunk: (
                emitted.append(chunk),
                backend.cancel_active(),
            ) if channel == "content" else None,
        )
    except InferenceCancelledError:
        pass
    else:
        raise AssertionError("paced simulated inference ignored cancellation")

    assert len(emitted) == 1


def test_simulated_backend_reports_supported_and_unsupported_template_capabilities():
    supported = SimulatedWorker(
        MockModelProfile(name="mock-supported")
    ).start("/tmp/mock-supported.gguf", gpu_layers=1)
    unsupported = SimulatedWorker(
        MockModelProfile(
            name="mock-unsupported",
            supports_reasoning=False,
            supports_thinking_toggle=False,
            supports_reasoning_budget=False,
        )
    ).start("/tmp/mock-unsupported.gguf", gpu_layers=1)
    budget_unsupported = SimulatedWorker(
        MockModelProfile(
            name="mock-no-budget",
            supports_reasoning=True,
            supports_reasoning_budget=False,
        )
    ).start("/tmp/mock-no-budget.gguf", gpu_layers=1)

    assert supported.get_chat_capabilities() == {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": True,
    }
    assert unsupported.get_chat_capabilities() == {
        "supports_reasoning_channel": False,
        "supports_thinking_toggle": False,
        "supports_reasoning_budget": False,
    }
    assert budget_unsupported.get_chat_capabilities() == {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": False,
    }
