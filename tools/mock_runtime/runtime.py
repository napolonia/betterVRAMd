"""Deterministic, in-process runtime primitives for disposable development tests.

This module is deliberately outside the production package. It creates no
subprocesses, opens no model weights, and makes no CUDA or NVML calls.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Any, Callable, Literal, Mapping, Sequence

from vramd.inference.base import (
    BackendUnavailableError,
    InferenceBackend,
    InferenceCancelledError,
    InferenceRequestError,
    InferenceResult,
)


@dataclass(frozen=True)
class MockModelProfile:
    """Synthetic identity and resource hints for one simulated model."""

    name: str
    tensor_bytes: int = 256 * 1024 * 1024
    block_count: int = 8
    simulated_vram_mb: float = 384.0
    simulated_ram_mb: float = 256.0
    response: str = "This is a deterministic simulated response."
    reasoning: str = "Mock reasoning trace."
    supports_reasoning: bool = True
    supports_thinking_toggle: bool = True
    supports_reasoning_budget: bool = True
    finish_reason: str = "stop"
    fail_start_attempts: int = 0
    fail_wake_attempts: int = 0
    fail_inference_attempts: int = 0
    chunk_delay_seconds: float = 0.0
    projector_status: Literal["none", "compatible", "mismatch", "unverified"] = "none"
    projector_embedding_length: int = 32


class _InProcessProcessSentinel:
    """Non-OS marker used to represent a retained in-process worker."""

    pid = None


class SimulatedInferenceBackend(InferenceBackend):
    """Small deterministic backend implementing the production interface."""

    def __init__(self, profile: MockModelProfile):
        self.profile = profile
        self._ready = True
        self._inference_failures_remaining = max(0, profile.fail_inference_attempts)
        self._cancel_event = Event()
        self.last_reasoning_channel = False
        self.last_thinking: bool | None = None
        self.last_reasoning_budget_tokens: int | None = None

    def get_chat_capabilities(self) -> dict[str, bool]:
        """Report deterministic template capabilities for the selected profile."""
        supports_reasoning = bool(self.profile.supports_reasoning)
        return {
            "supports_reasoning_channel": supports_reasoning,
            "supports_thinking_toggle": (
                supports_reasoning and bool(self.profile.supports_thinking_toggle)
            ),
            "supports_reasoning_budget": (
                supports_reasoning and bool(self.profile.supports_reasoning_budget)
            ),
        }

    def cancel_active(self) -> bool:
        """Accept a cooperative cancellation request for the active generation."""
        self._cancel_event.set()
        return True

    def _check_cancelled(self) -> None:
        if self._cancel_event.is_set():
            self._cancel_event.clear()
            raise InferenceCancelledError("Deterministic simulated inference cancellation.")

    def _wait_between_chunks(self) -> None:
        delay = max(0.0, float(self.profile.chunk_delay_seconds))
        if delay and self._cancel_event.wait(delay):
            self._check_cancelled()
        self._check_cancelled()

    def _check_inference(self) -> None:
        if not self._ready:
            raise BackendUnavailableError("Simulated backend is asleep.")
        if self._inference_failures_remaining:
            self._inference_failures_remaining -= 1
            raise BackendUnavailableError("Deterministic simulated inference failure.")

    def is_ready(self) -> bool:
        return self._ready

    def generate(
        self,
        prompt: str,
        *,
        max_tokens: int = 512,
        temperature: float = 0.7,
        top_p: float = 0.95,
        stop: Sequence[str] | None = None,
        timeout: float | None = None,
        on_token: Callable[[str], None] | None = None,
    ) -> InferenceResult:
        self._cancel_event.clear()
        self._check_inference()
        started_at = monotonic()
        if not isinstance(prompt, str):
            raise TypeError("prompt must be a string")
        text = self.profile.response
        if stop:
            endings = [text.find(marker) for marker in stop if marker and marker in text]
            if endings:
                text = text[: min(endings)]
        chunks = [text[index:index + 12] for index in range(0, len(text), 12)]
        for chunk in chunks:
            if on_token is not None:
                on_token(chunk)
            self._wait_between_chunks()
        elapsed = max(monotonic() - started_at, 0.000001)
        completion_tokens = len(text.split())
        return InferenceResult(
            text=text,
            prompt_tokens=max(1, len(prompt.split())),
            completion_tokens=completion_tokens,
            total_duration_seconds=elapsed,
            finish_reason=self.profile.finish_reason,
            generation_tokens_per_second=completion_tokens / elapsed,
        )

    def generate_messages(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        max_tokens: int = 512,
        temperature: float = 0.7,
        top_p: float = 0.95,
        stop: Sequence[str] | None = None,
        timeout: float | None = None,
        thinking: bool | None = None,
        reasoning_channel: bool = False,
        reasoning_budget_tokens: int | None = None,
        on_token: Callable[[str], None] | None = None,
        on_event: Callable[[str, str], None] | None = None,
    ) -> InferenceResult:
        self._cancel_event.clear()
        self.last_reasoning_channel = bool(reasoning_channel)
        self.last_thinking = thinking
        self.last_reasoning_budget_tokens = reasoning_budget_tokens
        self._check_inference()
        started_at = monotonic()
        if not messages:
            raise ValueError("messages cannot be empty")
        if reasoning_channel and not self.profile.supports_reasoning:
            raise InferenceRequestError("This mock profile has no reasoning channel.")

        reasoning = self.profile.reasoning if reasoning_channel and thinking is not False else ""
        answer = self.profile.response
        if stop:
            endings = [answer.find(marker) for marker in stop if marker and marker in answer]
            if endings:
                answer = answer[: min(endings)]

        def emit(channel: str, value: str) -> None:
            for index in range(0, len(value), 12):
                chunk = value[index:index + 12]
                if on_event is not None:
                    on_event(channel, chunk)
                if channel == "content" and on_token is not None:
                    on_token(chunk)
                self._wait_between_chunks()

        if reasoning:
            emit("reasoning", reasoning)
        emit("content", answer)
        prompt_text = " ".join(str(item.get("content", "")) for item in messages)
        elapsed = max(monotonic() - started_at, 0.000001)
        completion_tokens = len(answer.split())
        return InferenceResult(
            text=answer,
            prompt_tokens=max(1, len(prompt_text.split())),
            completion_tokens=completion_tokens,
            total_duration_seconds=elapsed,
            finish_reason=self.profile.finish_reason,
            reasoning_text=reasoning,
            generation_tokens_per_second=completion_tokens / elapsed,
        )


class SimulatedWorker:
    """In-process worker matching the lifecycle worker contract."""

    def __init__(self, profile: MockModelProfile, profiles: Mapping[str, MockModelProfile] | None = None):
        self.profile = profile
        self._profiles = dict(profiles or {profile.name: profile})
        self.config = None
        self._process = None
        self.mmproj_path: Path | None = None
        self._backend: SimulatedInferenceBackend | None = None
        self._model_state = "unloaded"
        self._quarantined = False
        self._start_failures_remaining = max(0, profile.fail_start_attempts)
        self._wake_failures_remaining = max(0, profile.fail_wake_attempts)

    @property
    def process(self):
        return self._process

    @property
    def backend(self):
        return self._backend

    @property
    def model_state(self) -> str:
        return self._model_state

    @property
    def is_running(self) -> bool:
        return self._process is not None and self._model_state in {"awake", "sleeping"}

    @property
    def is_asleep(self) -> bool:
        return self._model_state == "sleeping"

    @property
    def is_quarantined(self) -> bool:
        return self._quarantined

    def start(
        self,
        model_path,
        gpu_layers: int,
        mmproj_path=None,
        progress_callback=None,
    ) -> SimulatedInferenceBackend:
        if self.is_running:
            raise RuntimeError("Simulated worker is already running.")
        if self._quarantined:
            raise RuntimeError("A quarantined simulated worker cannot be restarted.")
        model_name = Path(model_path).stem
        if model_name in self._profiles and self.profile.name != model_name:
            self.profile = self._profiles[model_name]
            self._start_failures_remaining = max(0, self.profile.fail_start_attempts)
            self._wake_failures_remaining = max(0, self.profile.fail_wake_attempts)
        if self._start_failures_remaining:
            self._start_failures_remaining -= 1
            raise RuntimeError("Deterministic simulated worker startup failure.")
        if progress_callback is not None:
            progress_callback("loading_model", f"Simulating load for {self.profile.name}.")
        self.mmproj_path = (
            Path(mmproj_path).expanduser().resolve()
            if mmproj_path is not None else None
        )
        self._process = _InProcessProcessSentinel()
        self._backend = SimulatedInferenceBackend(self.profile)
        self._model_state = "awake"
        return self._backend

    def sleep_model(self) -> None:
        if not self.is_running or self._model_state != "awake":
            raise RuntimeError("Only an awake simulated worker can sleep.")
        self._model_state = "sleeping"
        self._backend._ready = False

    def wake_model(self) -> None:
        if not self.is_running or self._model_state != "sleeping":
            raise RuntimeError("Only a sleeping simulated worker can wake.")
        if self._wake_failures_remaining:
            self._wake_failures_remaining -= 1
            raise RuntimeError("Deterministic simulated worker wake failure.")
        self._model_state = "awake"
        self._backend._ready = True

    def quarantine(self, reason: str) -> None:
        self._quarantined = True
        self._model_state = "quarantined"
        if self._backend is not None:
            self._backend._ready = False

    def stop(self) -> None:
        self._backend = None
        self._process = None
        self._model_state = "unloaded"


class SimulatedWorkerFactory:
    """Create a distinct deterministic worker for each requested model."""

    def __init__(self, profiles: Sequence[MockModelProfile]):
        self.profiles = {profile.name: profile for profile in profiles}
        self.created: list[SimulatedWorker] = []
        self._next_name = iter(self.profiles)

    def for_model(self, model_name: str) -> Callable[[], SimulatedWorker]:
        try:
            profile = self.profiles[model_name]
        except KeyError as exc:
            raise KeyError(f"No simulated profile for model: {model_name}") from exc

        def create() -> SimulatedWorker:
            worker = SimulatedWorker(profile, self.profiles)
            self.created.append(worker)
            return worker

        return create

    def __call__(self) -> SimulatedWorker:
        try:
            name = next(self._next_name)
        except StopIteration as exc:
            raise RuntimeError("No unused simulated model profiles remain.") from exc
        return self.for_model(name)()
