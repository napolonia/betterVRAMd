
"""Common inference backend interface."""

import json
import math
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from collections.abc import Callable, Mapping, Sequence
from typing import Any


class InferenceBackendError(RuntimeError):
    """Base exception for inference backend errors."""


class BackendUnavailableError(InferenceBackendError):
    """Raised when the inference backend is unavailable."""


class InferenceRequestError(InferenceBackendError):
    """Raised when an inference request fails."""


class InferenceContextBudgetError(InferenceRequestError):
    """Raised when a complete request exceeds the model's measured context budget."""

    code = "context_budget_exceeded"


class InferenceMinimumContextSizeError(InferenceContextBudgetError):
    """Raised when the model context is too small for the requested operation."""

    code = "minimum_context_size"


class InferenceSummaryOutputLimitError(InferenceRequestError):
    """Raised when output-limit generation cannot provide a result for evaluation."""

    code = "context_summary_output_limit"

    def __init__(
        self,
        message: str,
        *,
        generated_text: str | None = None,
        metrics: Mapping[str, Any] | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.generated_text = generated_text
        self.metrics = dict(metrics) if isinstance(metrics, Mapping) else None
        self.details = dict(details) if isinstance(details, Mapping) else None
        # This exception represents completed inference whose output was
        # rejected, not a failure to run inference.
        self.generation_status = "generated"
        self.acceptance_status = "not_evaluated"


class InferenceCancelledError(InferenceBackendError):
    """Raised when the worker acknowledges cooperative inference cancellation."""

    code = "cancelled"


class InferenceTimeoutError(InferenceBackendError):
    """Raised when an inference request exceeds its timeout."""


@dataclass(frozen=True, slots=True)
class InferenceToolCall:
    """One validated, structured function call returned by a chat backend."""

    id: str
    name: str
    arguments: Mapping[str, Any]

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not 1 <= len(self.id) <= 128:
            raise ValueError("Tool-call ID must contain 1 to 128 characters.")
        if not isinstance(self.name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", self.name):
            raise ValueError("Tool-call function name is invalid.")
        if not isinstance(self.arguments, Mapping):
            raise TypeError("Tool-call arguments must be a JSON object.")

        def check_depth(value: Any, depth: int = 0) -> None:
            if depth > 32:
                raise ValueError("Tool-call arguments exceed the maximum JSON depth.")
            if isinstance(value, Mapping):
                for key, child in value.items():
                    if not isinstance(key, str):
                        raise TypeError("Tool-call argument object keys must be strings.")
                    check_depth(child, depth + 1)
            elif isinstance(value, list):
                for child in value:
                    check_depth(child, depth + 1)
            elif value is not None and not isinstance(value, (str, bool, int, float)):
                raise TypeError("Tool-call arguments contain an unsupported JSON value.")
            elif isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Tool-call arguments must contain finite numbers.")

        normalized = dict(self.arguments)
        check_depth(normalized)
        try:
            encoded = json.dumps(normalized, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
            raise ValueError("Tool-call arguments are not valid bounded JSON.") from exc
        if len(encoded) > 256 * 1024:
            raise ValueError("Tool-call arguments exceed the 256 KiB limit.")


@dataclass(frozen=True, slots=True)
class InferenceResult:
    """Common result returned by inference backends."""

    text: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_duration_seconds: float | None = None
    finish_reason: str | None = None
    reasoning_text: str = ""
    generation_tokens_per_second: float | None = None
    tool_calls: tuple[InferenceToolCall, ...] = ()
    reasoning_tokens: int | None = None
    context_diagnostics: Mapping[str, Any] | None = None
    history_tokens: int | None = None
    summary_tokens: int | None = None
    message_summary: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("Result text must be a string.")
        if not isinstance(self.reasoning_text, str):
            raise TypeError("Result reasoning_text must be a string.")
        if self.context_diagnostics is not None and not isinstance(
            self.context_diagnostics, Mapping
        ):
            raise TypeError("context_diagnostics must be a mapping or None.")
        if self.message_summary is not None and not isinstance(self.message_summary, str):
            raise TypeError("message_summary must be a string or None.")

        for field_name in (
            "prompt_tokens",
            "completion_tokens",
            "reasoning_tokens",
            "history_tokens",
            "summary_tokens",
        ):
            value = getattr(self, field_name)

            if value is not None:
                if isinstance(value, bool) or not isinstance(value, int):
                    raise TypeError(
                        f"{field_name} must be an integer or None."
                    )

                if value < 0:
                    raise ValueError(
                        f"{field_name} cannot be negative."
                    )

        duration = self.total_duration_seconds

        if duration is not None:
            if (
                isinstance(duration, bool)
                or not isinstance(duration, (int, float))
            ):
                raise TypeError(
                    "total_duration_seconds must be numeric or None."
                )

            if not math.isfinite(duration) or duration < 0:
                raise ValueError(
                    "total_duration_seconds must be finite "
                    "and non-negative."
                )

        rate = self.generation_tokens_per_second
        if rate is not None:
            if isinstance(rate, bool) or not isinstance(rate, (int, float)):
                raise TypeError("generation_tokens_per_second must be numeric or None.")
            if not math.isfinite(rate) or rate < 0:
                raise ValueError(
                    "generation_tokens_per_second must be finite and non-negative."
                )

        if (
            self.finish_reason is not None
            and not isinstance(self.finish_reason, str)
        ):
            raise TypeError(
                "finish_reason must be a string or None."
            )

        if not isinstance(self.tool_calls, tuple) or len(self.tool_calls) > 16:
            raise ValueError("tool_calls must be a tuple containing at most 16 calls.")
        if any(not isinstance(item, InferenceToolCall) for item in self.tool_calls):
            raise TypeError("tool_calls must contain InferenceToolCall values.")


class InferenceBackend(ABC):
    """
    Abstract interface for inference backends.

    Backend implementations handle communication with their
    respective inference engines.

    Process creation and termination belong to the worker.
    Resource budgeting and model lifecycle decisions belong
    to the core application.
    """

    @abstractmethod
    def is_ready(self) -> bool:
        """
        Check whether the backend can accept inference requests.

        Must not start a backend or load a model.
        """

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
        on_token: Callable[[str], None] | None = None,
        on_event: Callable[[str, str], None] | None = None,
        tools: Sequence[Mapping[str, Any]] | None = None,
    ) -> InferenceResult:
        """Generate from structured messages using a plain-text fallback.

        Backends with native chat-template support should override this.
        """
        if tools:
            raise InferenceRequestError("This backend does not support structured Tool calls.")
        if thinking is not None:
            raise InferenceRequestError("This backend does not support a per-request thinking mode.")
        if reasoning_channel:
            raise InferenceRequestError("This backend does not support separate reasoning channels.")
        if not messages:
            raise ValueError("messages cannot be empty.")
        if any(not isinstance(message.get("content"), str) for message in messages):
            raise ValueError("This backend does not support multimodal message content.")
        transcript = "\n\n".join(
            f"{message['role'].capitalize()}:\n{message['content']}"
            for message in messages
        )
        options = {
            "max_tokens": max_tokens,
            "temperature": temperature,
            "top_p": top_p,
            "stop": stop,
            "timeout": timeout,
        }
        if on_token is not None and on_event is not None:
            options["on_token"] = lambda text: (
                on_token(text),
                on_event("content", text),
            )
        elif on_token is not None:
            options["on_token"] = on_token
        elif on_event is not None:
            options["on_token"] = lambda text: on_event("content", text)
        return self.generate(transcript, **options)

    @abstractmethod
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
        """
        Generate a response using the currently available model.

        Raises:
            BackendUnavailableError: Backend is not ready.
            InferenceRequestError: Request failed.
            InferenceTimeoutError: Request timed out.
        """
