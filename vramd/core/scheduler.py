
"""Inference request scheduling and queue management."""

import copy
import heapq
import json
import itertools
import math
import secrets
import threading
import time
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any

from vramd.core.config import VRAMdConfig
from vramd.inference.media import normalize_message_content


class RequestStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class InferenceRequest:
    request_id: int
    model_name: str
    prompt: str | None = None
    messages: tuple[tuple[str, Any], ...] | None = None
    structured_messages: tuple[dict[str, Any], ...] | None = None
    priority: int = 0
    status: RequestStatus = RequestStatus.QUEUED
    phase: str = "queued"
    created_at: float = field(default_factory=time.time)
    phase_updated_at: float = field(default_factory=time.time)
    failure_phase: str | None = None
    cancellation_requested: bool = False
    cleanup_error: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    error: str | None = None
    error_code: str | None = None
    error_details: dict[str, Any] | None = None
    result: Any = None
    max_tokens: int = 512
    temperature: float = 0.7
    top_p: float = 0.95
    top_k: int = 40
    stop: tuple[str, ...] | None = None
    timeout: float | None = None
    thinking: bool | None = None
    reasoning_budget_tokens: int | None = None
    force: bool = False
    tools: tuple[dict[str, Any], ...] = ()
    native_model_turn: bool = False
    summary_generation: bool = False
    summary_context_capacity: int | None = None
    summary_max_input_tokens: int | None = None
    summary_history_text: str | None = None
    turn_id: str | None = None
    worker_turn_completed: bool = False
    post_completion_action: str | None = None
    conversation_id: str | None = None
    context_source: dict[str, Any] | None = None
    context_provenance: tuple[dict[str, Any], ...] | None = None


class InferenceScheduler:
    """Manage inference requests and scheduling order."""

    def __init__(self, config: VRAMdConfig):
        self._lock = threading.RLock() #to protect all shared scheduler state

        self.enabled = config.scheduler_enabled
        self.queue_enabled = config.queue_enabled
        self.max_queue_size = config.max_queue_size
        self.priority_enabled = config.priority_enabled
        self.history_limit = config.scheduler_history_limit
        # Keep lightweight config doubles and older integrations compatible;
        # the validated application config always supplies this setting.
        self.model_selection_policy = getattr(
            config, "scheduler_model_selection_policy", "drain_active"
        )

        # Request IDs are persisted in the conversation database. A plain
        # counter restarting at zero on every application launch can collide
        # with outcomes from an earlier process. Keep IDs JSON-safe while
        # giving each scheduler process a random 32-bit namespace and a
        # 20-bit per-process sequence.
        self._request_id_prefix = secrets.randbits(32) << 20
        self._request_ids = itertools.count(self._request_id_prefix)
        self._sequence = itertools.count()
        self._queue: list[tuple[int, int, int]] = []
        self._requests: dict[int, InferenceRequest] = {}
        self._last_served_model: str | None = None
        self._model_turn_order: deque[str] = deque()
        self._active_model_batch: str | None = None
        self._active_model_batch_claimed = 0


    def submit(
        self,
        model_name: str,
        prompt: str | None = None,
        priority: int = 0,
        *,
        max_tokens: int = 512,
        temperature: float = 0.7,
        top_p: float = 0.95,
        top_k: int = 40,
        stop: Sequence[str] | None = None,
        timeout: float | None = None,
        messages: Sequence[Mapping[str, Any]] | None = None,
        structured_messages: Sequence[Mapping[str, Any]] | None = None,
        thinking: bool | None = None,
        reasoning_budget_tokens: int | None = None,
        force: bool = False,
        tools: Sequence[Mapping[str, Any]] | None = None,
        native_model_turn: bool = False,
        summary_generation: bool = False,
        summary_context_capacity: int | None = None,
        summary_max_input_tokens: int | None = None,
        summary_history_text: str | None = None,
    ) -> InferenceRequest:
        """Register and enqueue an inference request."""
        with self._lock:
            if not self.enabled:
                raise RuntimeError("Scheduler is disabled.")

            if not isinstance(model_name, str) or not model_name.strip():
                raise ValueError("Model name cannot be empty.")

            if (prompt is None) == (messages is None):
                raise ValueError("Provide exactly one of prompt or messages.")
            if not isinstance(native_model_turn, bool):
                raise TypeError("native_model_turn must be a boolean.")
            if native_model_turn and messages is None:
                raise ValueError("Native model turns require chat messages.")
            if not isinstance(summary_generation, bool):
                raise TypeError("summary_generation must be a boolean.")
            if summary_generation:
                if messages is None or native_model_turn or tools:
                    raise ValueError(
                        "Summary generation requires Tool-free chat messages outside a native model turn."
                    )
                for name, value in (
                    ("summary_context_capacity", summary_context_capacity),
                    ("summary_max_input_tokens", summary_max_input_tokens),
                ):
                    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                        raise ValueError(f"{name} must be a positive integer.")
                if summary_max_input_tokens + max_tokens > summary_context_capacity:
                    raise ValueError(
                        "Summary input and output budgets exceed the slot context capacity."
                    )
            elif any(value is not None for value in (summary_context_capacity, summary_max_input_tokens, summary_history_text)):
                raise ValueError(
                    "Summary context data is valid only for summary-generation requests."
                )
            if summary_generation and summary_history_text is not None and not isinstance(summary_history_text, str):
                raise TypeError("summary_history_text must be a string or None.")
            if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0:
                raise ValueError("top_k must be a non-negative integer.")
            if thinking is not None and type(thinking) is not bool:
                raise TypeError("thinking must be a boolean or None.")
            if thinking is not None and messages is None:
                raise ValueError("thinking mode is supported only for chat messages.")
            if reasoning_budget_tokens is not None:
                if (
                    isinstance(reasoning_budget_tokens, bool)
                    or not isinstance(reasoning_budget_tokens, int)
                    or reasoning_budget_tokens < 0
                ):
                    raise ValueError("reasoning_budget_tokens must be a non-negative integer or None.")
                if messages is None:
                    raise ValueError("reasoning_budget_tokens is supported only for chat messages.")

            normalized_messages = None
            normalized_structured_messages = None
            if structured_messages is not None:
                if messages is None:
                    raise ValueError("structured_messages requires chat messages.")
                if (
                    isinstance(structured_messages, (str, bytes))
                    or not isinstance(structured_messages, Sequence)
                    or not structured_messages
                ):
                    raise ValueError("structured_messages must be a non-empty sequence.")
                copied_structured = []
                for item in structured_messages:
                    if not isinstance(item, Mapping):
                        raise TypeError("Each structured message must be a mapping.")
                    role = item.get("role")
                    if role not in {"system", "developer", "user", "assistant", "tool"}:
                        raise ValueError(f"Unsupported structured chat role: {role!r}")
                    copied_structured.append(copy.deepcopy(dict(item)))
                normalized_structured_messages = tuple(copied_structured)

            if prompt is not None:
                if structured_messages is not None:
                    raise ValueError("structured_messages cannot be supplied with a prompt.")
                if not isinstance(prompt, str) or not prompt.strip():
                    raise ValueError("Prompt cannot be empty.")
            else:
                if (
                    isinstance(messages, (str, bytes))
                    or not isinstance(messages, Sequence)
                    or not messages
                ):
                    raise ValueError("messages must be a non-empty sequence.")

                normalized = []
                structured = []
                has_tool_protocol = False
                for item in messages:
                    if not isinstance(item, Mapping):
                        raise TypeError("Each message must be a mapping.")
                    role = item.get("role")
                    content = item.get("content")
                    if role not in {"system", "developer", "user", "assistant", "tool"}:
                        raise ValueError(f"Unsupported chat role: {role!r}")
                    if role == "tool":
                        tool_call_id = item.get("tool_call_id")
                        if not isinstance(tool_call_id, str) or not tool_call_id or len(tool_call_id) > 128:
                            raise ValueError("Tool messages require a valid tool_call_id.")
                        if not isinstance(content, str) or not content:
                            raise ValueError("Tool messages require non-empty text content.")
                        normalized_content = content
                        has_tool_protocol = True
                    elif role == "assistant" and "tool_calls" in item:
                        tool_calls = item.get("tool_calls")
                        if (
                            not isinstance(tool_calls, Sequence)
                            or isinstance(tool_calls, (str, bytes))
                            or not tool_calls
                            or len(tool_calls) > 16
                        ):
                            raise ValueError("Assistant Tool-call messages require a bounded non-empty tool_calls list.")
                        if content not in (None, ""):
                            raise ValueError("Assistant Tool-call messages cannot contain text content.")
                        seen_call_ids = set()
                        normalized_calls = []
                        for call in tool_calls:
                            function = call.get("function") if isinstance(call, Mapping) else None
                            call_id = call.get("id") if isinstance(call, Mapping) else None
                            if (
                                not isinstance(call_id, str)
                                or not call_id
                                or len(call_id) > 128
                                or call_id in seen_call_ids
                                or not isinstance(call, Mapping)
                                or call.get("type") != "function"
                                or not isinstance(function, Mapping)
                                or not isinstance(function.get("name"), str)
                                or not function["name"]
                                or len(function["name"]) > 256
                                or not isinstance(function.get("arguments"), str)
                                or len(function["arguments"].encode("utf-8")) > 256 * 1024
                            ):
                                raise ValueError("Assistant Tool-call message contains an invalid function call.")
                            seen_call_ids.add(call_id)
                            normalized_calls.append({
                                "id": call_id,
                                "type": "function",
                                "function": {
                                    "name": function["name"],
                                    "arguments": function["arguments"],
                                },
                            })
                        normalized_content = None
                        item = {
                            "role": role,
                            "content": None,
                            "tool_calls": normalized_calls,
                        }
                        has_tool_protocol = True
                    else:
                        normalized_content = normalize_message_content(content)
                        if not isinstance(normalized_content, str) and role != "user":
                            raise ValueError("Multimodal content parts are supported only in user messages.")
                    normalized.append((role, copy.deepcopy(normalized_content)))
                    structured_item = {
                        "role": role,
                        "content": copy.deepcopy(normalized_content),
                    }
                    if role == "tool":
                        structured_item["tool_call_id"] = item["tool_call_id"]
                    if role == "assistant" and "tool_calls" in item:
                        structured_item["tool_calls"] = copy.deepcopy(item["tool_calls"])
                    structured.append(structured_item)
                if not any(role == "user" for role, _ in normalized):
                    raise ValueError("Chat messages must include a user message.")
                normalized_messages = tuple(normalized)
                if normalized_structured_messages is None and (
                    has_tool_protocol or native_model_turn or summary_generation
                ):
                    # Native Worker turns, Tool-protocol requests, and bounded
                    # summary requests retain a structured message snapshot.
                    normalized_structured_messages = tuple(structured)

            if not isinstance(priority, int) or isinstance(priority, bool):
                raise TypeError("Priority must be an integer.")

            if (
                not isinstance(max_tokens, int)
                or isinstance(max_tokens, bool)
                or max_tokens <= 0
            ):
                raise ValueError("max_tokens must be a positive integer.")

            if (
                not isinstance(temperature, (int, float))
                or isinstance(temperature, bool)
                or not math.isfinite(temperature)
                or temperature < 0
            ):
                raise ValueError(
                    "temperature must be a finite number >= 0."
                )

            if (
                not isinstance(top_p, (int, float))
                or isinstance(top_p, bool)
                or not math.isfinite(top_p)
                or not 0 < top_p <= 1
            ):
                raise ValueError(
                    "top_p must be a finite number in the range (0, 1]."
                )

            if timeout is not None and (
                not isinstance(timeout, (int, float))
                or isinstance(timeout, bool)
                or not math.isfinite(timeout)
                or timeout <= 0
            ):
                raise ValueError(
                    "timeout must be None or a finite number > 0."
                )

            normalized_tools: tuple[dict[str, Any], ...] = ()
            if tools and messages is None:
                raise ValueError("Tool definitions are supported only for chat messages.")
            if tools is not None:
                if isinstance(tools, (str, bytes)) or not isinstance(tools, Sequence) or len(tools) > 128:
                    raise ValueError("tools must be a sequence containing at most 128 definitions.")
                copied_tools = []
                for item in tools:
                    if not isinstance(item, Mapping) or item.get("type") != "function":
                        raise ValueError("Each Tool definition must be a function definition.")
                    function = item.get("function")
                    if not isinstance(function, Mapping):
                        raise ValueError("Tool definitions must contain a function object.")
                    name = function.get("name")
                    parameters = function.get("parameters")
                    if (
                        not isinstance(name, str)
                        or not 1 <= len(name) <= 128
                        or not all(ch.isalnum() or ch in "_-" for ch in name)
                        or not isinstance(parameters, Mapping)
                    ):
                        raise ValueError("Tool function definitions require a valid name and object parameters schema.")
                    copied_tools.append(copy.deepcopy(dict(item)))
                try:
                    encoded_tools = json.dumps(copied_tools, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
                except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
                    raise ValueError("Tool definitions must be valid JSON.") from exc
                if len(encoded_tools) > 256 * 1024:
                    raise ValueError("Tool definitions exceed the 256 KiB limit.")
                normalized_tools = tuple(copied_tools)

            queued_count = sum(
                request.status == RequestStatus.QUEUED
                for request in self._requests.values()
            )

            running_count = sum(
                request.status == RequestStatus.RUNNING
                for request in self._requests.values()
            )

            if not self.queue_enabled and (queued_count or running_count):
                raise RuntimeError(
                    "Request queueing is disabled and another request "
                    "is already active."
                )

            if queued_count >= self.max_queue_size:
                raise RuntimeError("Inference queue is full.")

            if stop is not None:
                if isinstance(stop, (str, bytes)) or not isinstance(stop, Sequence):
                    raise ValueError("stop must be a sequence of strings.")

                if not all(
                    isinstance(item, str) and item
                    for item in stop
                ):
                    raise ValueError(
                        "stop must contain non-empty strings."
                    )

                stop = tuple(stop)

            request_id = next(self._request_ids)

            if not isinstance(force, bool):
                raise TypeError("force must be a boolean.")

            request = InferenceRequest(
                request_id=request_id,
                model_name=model_name,
                prompt=prompt,
                messages=normalized_messages,
                structured_messages=normalized_structured_messages,
                priority=priority if self.priority_enabled else 0,
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=top_p,
                top_k=top_k,
                stop=stop,
                timeout=timeout,
                thinking=thinking,
                reasoning_budget_tokens=reasoning_budget_tokens,
                force=force,
                tools=normalized_tools,
                native_model_turn=native_model_turn,
                summary_generation=summary_generation,
                summary_context_capacity=summary_context_capacity,
                summary_max_input_tokens=summary_max_input_tokens,
                summary_history_text=summary_history_text,
                turn_id=(f"turn-{secrets.token_urlsafe(18)}" if native_model_turn else None),
            )

            sequence = next(self._sequence)

            heapq.heappush(
                self._queue,
                (-request.priority, sequence, request_id),
            )

            self._requests[request_id] = request
            if model_name not in self._model_turn_order:
                self._model_turn_order.append(model_name)

            return replace(
                request,
                messages=copy.deepcopy(request.messages),
                structured_messages=copy.deepcopy(request.structured_messages),
                context_source=copy.deepcopy(request.context_source),
                context_provenance=copy.deepcopy(request.context_provenance),
                tools=copy.deepcopy(request.tools),
            )

    def next_request(
        self,
        request_id: int | None = None,
        *,
        active_model: str | None = None,
        max_running: int = 1,
    ) -> InferenceRequest | None:
        """Claim requests using the configured active-model selection policy.

        ``drain_active`` keeps filling the active model's capacity until its
        queue is empty. ``fair`` yields after a full parallel batch when a
        different model is waiting, then rotates drained model turns.
        """
        if (
            isinstance(max_running, bool)
            or not isinstance(max_running, int)
            or max_running < 1
        ):
            raise ValueError("max_running must be a positive integer.")

        with self._lock:
            running = [
                request for request in self._requests.values()
                if request.status == RequestStatus.RUNNING
            ]
            if len(running) >= max_running:
                return None

            running_models = {request.model_name for request in running}
            if len(running_models) > 1:
                return None
            if running_models:
                running_model = next(iter(running_models))
                if active_model is not None and active_model != running_model:
                    return None
                active_model = running_model
                if self._active_model_batch != active_model:
                    self._active_model_batch = active_model
                    self._active_model_batch_claimed = len(running)

                if self.model_selection_policy == "fair":
                    other_model_waiting = any(
                        request.status == RequestStatus.QUEUED
                        and request.model_name != active_model
                        for request in self._requests.values()
                    )
                    if (
                        other_model_waiting
                        and self._active_model_batch_claimed >= max_running
                    ):
                        return None
            elif active_model is None:
                self._active_model_batch = None
                self._active_model_batch_claimed = 0
            elif self.model_selection_policy == "fair" and any(
                request.status == RequestStatus.QUEUED
                and request.model_name != active_model
                for request in self._requests.values()
            ):
                # A fair-policy model may have been retained because no
                # competitor was waiting at the previous batch boundary.
                # Re-check before starting another batch in case one arrived.
                if any(
                    request.status == RequestStatus.QUEUED
                    and request.model_name == active_model
                    for request in self._requests.values()
                ):
                    try:
                        self._model_turn_order.remove(active_model)
                    except ValueError:
                        pass
                    self._model_turn_order.append(active_model)
                return None

            def claim(request: InferenceRequest) -> InferenceRequest:
                if self._active_model_batch != request.model_name:
                    self._active_model_batch = request.model_name
                    self._active_model_batch_claimed = 0
                self._active_model_batch_claimed += 1
                request.status = RequestStatus.RUNNING
                request.phase = "preparing"
                request.started_at = time.time()
                request.phase_updated_at = request.started_at
                return replace(
                    request,
                    messages=copy.deepcopy(request.messages),
                    structured_messages=copy.deepcopy(request.structured_messages),
                    context_source=copy.deepcopy(request.context_source),
                    context_provenance=copy.deepcopy(request.context_provenance),
                )

            if request_id is not None:
                request = self._requests.get(request_id)
                if request is None or request.status != RequestStatus.QUEUED:
                    return None
                if active_model is not None and request.model_name != active_model:
                    return None
                return claim(request)

            preferred_model = None
            if not running and active_model is None and self._last_served_model is not None:
                while self._model_turn_order:
                    candidate = self._model_turn_order[0]
                    if any(
                        request.status == RequestStatus.QUEUED
                        and request.model_name == candidate
                        for request in self._requests.values()
                    ):
                        preferred_model = candidate
                        break
                    self._model_turn_order.popleft()

            skipped: list[tuple[int, int, int]] = []
            selected: InferenceRequest | None = None
            while self._queue:
                entry = heapq.heappop(self._queue)
                _, _, queued_id = entry
                request = self._requests.get(queued_id)
                if request is None or request.status != RequestStatus.QUEUED:
                    continue
                if active_model is not None and request.model_name != active_model:
                    skipped.append(entry)
                    continue
                if (
                    preferred_model is not None
                    and request.model_name != preferred_model
                ):
                    skipped.append(entry)
                    continue
                selected = request
                break

            for entry in skipped:
                heapq.heappush(self._queue, entry)

            return claim(selected) if selected is not None else None

    def release_claimed_request(self, request_id: int) -> bool:
        """Return an unstarted RUNNING claim to the queue."""
        with self._lock:
            request = self._get_request_unlocked(request_id)
            if request.status != RequestStatus.RUNNING:
                return False
            request.status = RequestStatus.QUEUED
            request.phase = "queued"
            request.started_at = None
            request.phase_updated_at = time.time()
            if self._active_model_batch == request.model_name:
                self._active_model_batch_claimed = max(
                    0, self._active_model_batch_claimed - 1
                )
            sequence = next(self._sequence)
            heapq.heappush(
                self._queue,
                (-request.priority, sequence, request.request_id),
            )
            return True

    def dispatch_next(
        self,
        dispatcher: Any,
        request_id: int | None = None,
        *,
        active_model: str | None = None,
        max_running: int = 1,
        worker_resolver: Any = None,
    ) -> Any:
        """Select a request and its model-owning Worker before handoff.

        The request is claimed as RUNNING before the model's Worker is
        resolved. When supplied, worker_resolver receives the target model
        name and the dispatcher receives both the request and Worker.
        """
        if not callable(dispatcher):
            raise TypeError("dispatcher must be callable.")
        if worker_resolver is not None and not callable(worker_resolver):
            raise TypeError("worker_resolver must be callable.")
        request = self.next_request(
            request_id=request_id,
            active_model=active_model,
            max_running=max_running,
        )
        if request is None:
            return None
        try:
            if worker_resolver is None:
                result = dispatcher(request)
            else:
                worker = worker_resolver(request.model_name)
                result = dispatcher(request, worker)
        except BaseException:
            self.release_claimed_request(request.request_id)
            raise
        if result is None:
            self.release_claimed_request(request.request_id)
        return result

    def has_queued_for_model(self, model_name: str) -> bool:
        """Return whether a queued request exists for the given model."""
        with self._lock:
            return any(
                request.status == RequestStatus.QUEUED
                and request.model_name == model_name
                for request in self._requests.values()
            )

    def has_queued_for_other_models(self, model_name: str) -> bool:
        """Return whether queued work exists for any different model."""
        with self._lock:
            return any(
                request.status == RequestStatus.QUEUED
                and request.model_name != model_name
                for request in self._requests.values()
            )

    def should_sleep_model(
        self,
        model_name: str,
        *,
        model_turn_leased: bool = False,
        completing_request_id: int | None = None,
    ) -> bool:
        """Decide whether a completed model turn should release its Worker.

        The completing request is ignored while its terminal status is being
        recorded; other running requests for the model still retain the Worker.
        The Scheduler owns this queue decision. The caller performs Worker Sleep.
        """
        with self._lock:
            if model_turn_leased or any(
                request.status == RequestStatus.RUNNING
                and request.request_id != completing_request_id
                and request.model_name == model_name
                for request in self._requests.values()
            ):
                return False

            queued_same_model = any(
                request.status == RequestStatus.QUEUED
                and request.model_name == model_name
                for request in self._requests.values()
            )
            if not queued_same_model:
                return True

            queued_other_models = any(
                request.status == RequestStatus.QUEUED
                and request.model_name != model_name
                for request in self._requests.values()
            )
            return self.model_selection_policy == "fair" and queued_other_models

    def should_sleep_after_failure(
        self,
        model_name: str,
        *,
        model_turn_leased: bool = False,
    ) -> bool:
        """Decide whether a failed/drained model Worker should be put to Sleep.

        Failure cleanup ignores queued requests: the failed active batch has
        stopped, so a healthy retained Worker is put to Sleep before any later
        queued request is dispatched. Running sibling requests and an active
        application-owned model-turn lease still retain the Worker.
        """
        with self._lock:
            return not model_turn_leased and not any(
                request.status == RequestStatus.RUNNING
                and request.model_name == model_name
                for request in self._requests.values()
            )

    def record_cleanup_error(
        self,
        request_id: int,
        cleanup_error: str,
    ) -> InferenceRequest:
        """Attach a teardown failure discovered after request failure was recorded."""
        if not isinstance(cleanup_error, str) or not cleanup_error.strip():
            raise ValueError("Cleanup error must be a non-empty string.")
        with self._lock:
            request = self._get_request_unlocked(request_id)
            if request.status != RequestStatus.FAILED:
                raise RuntimeError("Cleanup errors can only be attached to failed requests.")
            request.cleanup_error = cleanup_error
            request.error = (
                f"{request.error}; post-inference cleanup also failed: {cleanup_error}"
            )
            return replace(
                request,
                messages=copy.deepcopy(request.messages),
                structured_messages=copy.deepcopy(request.structured_messages),
                context_source=copy.deepcopy(request.context_source),
                context_provenance=copy.deepcopy(request.context_provenance),
            )

    def set_phase(self, request_id: int, phase: str) -> InferenceRequest:
        """Update the diagnostic phase of a running request."""
        allowed = {"preparing", "generating", "cleaning_up"}
        if phase not in allowed:
            raise ValueError(f"Unsupported request phase: {phase!r}.")
        with self._lock:
            request = self._get_request_unlocked(request_id)
            self._require_running(request)
            request.phase = phase
            request.phase_updated_at = time.time()
            return replace(request, messages=copy.deepcopy(request.messages), structured_messages=copy.deepcopy(request.structured_messages), context_source=copy.deepcopy(request.context_source), context_provenance=copy.deepcopy(request.context_provenance))

    def _finish_model_turn_unlocked(self, model_name: str) -> None:
        """Rotate a drained model behind other models that still have queued work."""
        if any(
            request.status == RequestStatus.RUNNING
            and request.model_name == model_name
            for request in self._requests.values()
        ):
            return
        self._active_model_batch = None
        self._active_model_batch_claimed = 0
        self._last_served_model = model_name
        has_queued = any(
            request.status == RequestStatus.QUEUED
            and request.model_name == model_name
            for request in self._requests.values()
        )
        try:
            self._model_turn_order.remove(model_name)
        except ValueError:
            pass
        if has_queued:
            self._model_turn_order.append(model_name)

    def report_worker_turn_completed(
        self,
        request_id: int,
        turn_id: str,
        response: Mapping[str, Any],
    ) -> InferenceRequest:
        """Record the model Worker's terminal signal for one native logical turn.

        Intermediate inference rounds and Tool-call events do not satisfy this
        contract. The Worker must return a completed response for the exact
        turn, including its final assistant message, before Scheduler completion.
        """
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("Worker turn completion requires a valid turn ID.")
        if not isinstance(response, Mapping):
            raise TypeError("Worker turn completion response must be a mapping.")
        if response.get("status") != "completed":
            raise RuntimeError("Worker has not reported a completed logical turn.")
        if response.get("turn_id") != turn_id:
            raise RuntimeError("Worker completion turn ID does not match the request.")
        message = response.get("message")
        if (
            not isinstance(message, Mapping)
            or message.get("role") != "assistant"
            or not isinstance(message.get("content", ""), str)
            or message.get("tool_calls")
        ):
            raise RuntimeError(
                "Worker completion must include a final assistant message, not an intermediate Tool call."
            )

        with self._lock:
            request = self._get_request_unlocked(request_id)
            self._require_running(request)
            if not request.native_model_turn:
                raise RuntimeError("Worker turn completion applies only to native model turns.")
            if request.turn_id != turn_id:
                raise RuntimeError("Worker completion turn ID does not match the scheduled turn.")
            request.worker_turn_completed = True
            return replace(
                request,
                messages=copy.deepcopy(request.messages),
                structured_messages=copy.deepcopy(request.structured_messages),
                context_source=copy.deepcopy(request.context_source),
                context_provenance=copy.deepcopy(request.context_provenance),
            )

    def complete(
        self,
        request_id: int,
        result: Any = None,
        *,
        model_turn_leased: bool = False,
    ) -> InferenceRequest:
        """Complete a request and decide the next model-Worker action."""
        with self._lock:
            request = self._get_request_unlocked(request_id)
            self._require_running(request)
            if request.native_model_turn and not request.worker_turn_completed:
                raise RuntimeError(
                    "Cannot complete a native model turn before Worker completion is reported."
                )

            request.result = result
            request.status = RequestStatus.COMPLETED
            self._finish_model_turn_unlocked(request.model_name)
            # Queue/Sleep policy applies to every completed inference
            # request, not only native logical turns. Native turns additionally
            # require the Worker's terminal-turn handshake above.
            has_queued_work = any(
                queued.status == RequestStatus.QUEUED
                for queued in self._requests.values()
            )
            should_sleep = self.should_sleep_model(
                request.model_name,
                model_turn_leased=model_turn_leased,
            )
            if has_queued_work:
                request.post_completion_action = (
                    "sleep_then_dispatch" if should_sleep else "dispatch_next"
                )
            else:
                request.post_completion_action = (
                    "sleep" if should_sleep else "keep_awake"
                )
            request.phase = "finished"
            request.phase_updated_at = time.time()
            request.finished_at = request.phase_updated_at

            completed_request = replace(request, messages=copy.deepcopy(request.messages), structured_messages=copy.deepcopy(request.structured_messages), context_source=copy.deepcopy(request.context_source), context_provenance=copy.deepcopy(request.context_provenance))
            self._prune_history()

            return completed_request


    def fail(
        self,
        request_id: int,
        error: str,
        *,
        cleanup_error: str | None = None,
        failure_phase: str | None = None,
        result: Any = None,
        error_code: str | None = None,
        error_details: Mapping[str, Any] | None = None,
    ) -> InferenceRequest:
        """Mark a running request as failed and preserve its failure stage."""
        with self._lock:
            request = self._get_request_unlocked(request_id)
            self._require_running(request)

            if not isinstance(error, str) or not error.strip():
                raise ValueError("Error message cannot be empty.")
            if cleanup_error is not None and (
                not isinstance(cleanup_error, str) or not cleanup_error.strip()
            ):
                raise ValueError("Cleanup error must be a non-empty string.")
            if failure_phase is not None and failure_phase not in {
                "preparing", "generating", "cleaning_up"
            }:
                raise ValueError("Failure phase is not a valid execution phase.")

            if error_code is not None and (
                not isinstance(error_code, str)
                or not error_code.startswith("context_")
                or len(error_code) > 128
            ):
                raise ValueError("Context error code is invalid.")
            if error_details is not None and not isinstance(error_details, Mapping):
                raise TypeError("Context error details must be a mapping or None.")

            request.error = error
            request.error_code = error_code
            request.error_details = (
                copy.deepcopy(dict(error_details))
                if isinstance(error_details, Mapping) else None
            )
            if result is not None:
                request.result = result
            request.failure_phase = failure_phase or request.phase
            request.cleanup_error = cleanup_error
            request.status = RequestStatus.FAILED
            self._finish_model_turn_unlocked(request.model_name)
            request.phase = "finished"
            request.phase_updated_at = time.time()
            request.finished_at = request.phase_updated_at

            failed_request = replace(
                request,
                messages=copy.deepcopy(request.messages),
                structured_messages=copy.deepcopy(request.structured_messages),
                context_source=copy.deepcopy(request.context_source),
                context_provenance=copy.deepcopy(request.context_provenance),
                error_details=copy.deepcopy(request.error_details),
            )
            self._prune_history()

            return failed_request
        
    def cancel(self, request_id: int) -> None:
        """Cancel a queued request."""
        with self._lock:
            request = self._get_request_unlocked(request_id)

            if request.status != RequestStatus.QUEUED:
                raise RuntimeError(
                    "Only queued requests can be cancelled."
                )

            request.status = RequestStatus.CANCELLED
            request.phase = "finished"
            request.phase_updated_at = time.time()
            request.finished_at = request.phase_updated_at

            self._prune_history()

    def request_cancel_running(self, request_id: int) -> InferenceRequest:
        """Request cancellation while a request is preparing or generating."""
        with self._lock:
            request = self._get_request_unlocked(request_id)
            if request.status != RequestStatus.RUNNING:
                raise RuntimeError("Only a running request can be cancelled.")
            if request.phase not in {"preparing", "generating"}:
                raise RuntimeError("The request has already entered cleanup and can no longer be cancelled.")
            if request.cancellation_requested:
                raise RuntimeError("Cancellation has already been requested for this request.")
            request.cancellation_requested = True
            request.phase_updated_at = time.time()
            return replace(request, messages=copy.deepcopy(request.messages), structured_messages=copy.deepcopy(request.structured_messages), context_source=copy.deepcopy(request.context_source), context_provenance=copy.deepcopy(request.context_provenance))

    def clear_cancel_request(self, request_id: int) -> None:
        """Roll back a cancellation request that the active backend could not accept."""
        with self._lock:
            request = self._get_request_unlocked(request_id)
            self._require_running(request)
            request.cancellation_requested = False
            request.phase_updated_at = time.time()

    def is_cancel_requested(self, request_id: int) -> bool:
        """Return the lock-protected cancellation state of a running request."""
        with self._lock:
            request = self._get_request_unlocked(request_id)
            return request.status == RequestStatus.RUNNING and request.cancellation_requested

    def mark_cancelled(
        self, request_id: int, result: Any = None
    ) -> InferenceRequest:
        """Mark a cooperatively stopped request cancelled and retain partial output."""
        with self._lock:
            request = self._get_request_unlocked(request_id)
            self._require_running(request)
            if not request.cancellation_requested:
                raise RuntimeError("The request has no pending cancellation request.")
            if result is not None:
                request.result = result
            request.status = RequestStatus.CANCELLED
            self._finish_model_turn_unlocked(request.model_name)
            request.phase = "finished"
            request.phase_updated_at = time.time()
            request.finished_at = request.phase_updated_at
            cancelled_request = replace(request, messages=copy.deepcopy(request.messages), structured_messages=copy.deepcopy(request.structured_messages), context_source=copy.deepcopy(request.context_source), context_provenance=copy.deepcopy(request.context_provenance))
            self._prune_history()
            return cancelled_request

    def cancel_if_queued(self, request_id: int) -> bool:
        """Cancel a request only if it is still queued."""

        with self._lock:
            request = self._get_request_unlocked(request_id)

            if request.status != RequestStatus.QUEUED:
                return False

            request.status = RequestStatus.CANCELLED
            request.phase = "finished"
            request.phase_updated_at = time.time()
            request.finished_at = request.phase_updated_at

            if not any(
                item.status in {RequestStatus.QUEUED, RequestStatus.RUNNING}
                and item.model_name == request.model_name
                for item in self._requests.values()
            ):
                try:
                    self._model_turn_order.remove(request.model_name)
                except ValueError:
                    pass
            self._prune_history()
            return True

    def get_request(self, request_id: int) -> InferenceRequest:
        """Retrieve a snapshot of a request by its ID."""
        with self._lock:
            if request_id not in self._requests:
                raise KeyError(f"Unknown request: {request_id}")

            # Return a detached request snapshot. Mutable fields such as result
            # remain shared references and must not be modified by callers.
            return replace(
                self._requests[request_id],
                messages=copy.deepcopy(self._requests[request_id].messages),
                structured_messages=copy.deepcopy(self._requests[request_id].structured_messages),
                context_source=copy.deepcopy(self._requests[request_id].context_source),
                error_details=copy.deepcopy(self._requests[request_id].error_details),
            )

    def list_requests(self) -> list[InferenceRequest]:
        """Return snapshots of all registered requests."""
        with self._lock:
            # Detached request snapshots protect message and Context metadata.
            # Mutable fields such as result remain shared.
            return [
                replace(
                    request,
                    messages=copy.deepcopy(request.messages),
                    structured_messages=copy.deepcopy(request.structured_messages),
                    context_source=copy.deepcopy(request.context_source),
                    context_provenance=copy.deepcopy(request.context_provenance),
                    error_details=copy.deepcopy(request.error_details),
                )
                for request in self._requests.values()
            ]

    def get_status(self) -> dict[str, bool | int]:
        """Return current scheduler statistics."""
        with self._lock:
            return {
                "enabled": self.enabled,
                "queued": sum(
                    r.status == RequestStatus.QUEUED
                    for r in self._requests.values()
                ),
                "running": sum(
                    r.status == RequestStatus.RUNNING
                    for r in self._requests.values()
                ),
                "completed": sum(
                    r.status == RequestStatus.COMPLETED
                    for r in self._requests.values()
                ),
                "failed": sum(
                    r.status == RequestStatus.FAILED
                    for r in self._requests.values()
                ),
                "cancelled": sum(
                    r.status == RequestStatus.CANCELLED
                    for r in self._requests.values()
                ),
            }

    def _get_request_unlocked(
        self,
        request_id: int,
    ) -> InferenceRequest:
        """Retrieve an internal request. Caller must hold _lock."""

        if isinstance(request_id, bool) or not isinstance(request_id, int):
            raise TypeError("Request ID must be an integer.")

        if request_id not in self._requests:
            raise KeyError(f"Unknown request: {request_id}")

        return self._requests[request_id]

    def _prune_history(self) -> None:
        """Remove the oldest terminal requests beyond the history limit."""

        terminal_statuses = {
            RequestStatus.COMPLETED,
            RequestStatus.FAILED,
            RequestStatus.CANCELLED,
        }

        terminal_requests = sorted(
            (
                request
                for request in self._requests.values()
                if request.status in terminal_statuses
            ),
            key=lambda request: (
                request.finished_at or float("inf"),
                request.request_id,
            ),
        )

        excess = len(terminal_requests) - self.history_limit

        if excess <= 0:
            return

        for request in terminal_requests[:excess]:
            del self._requests[request.request_id]


    @staticmethod
    def _require_running(request: InferenceRequest) -> None:
        """Ensure a request is currently running."""

        if request.status != RequestStatus.RUNNING:
            raise RuntimeError(
                f"Request {request.request_id} is not running."
            )
