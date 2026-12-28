"""Private-IPC backend for betterVRAMd's owned llama.cpp worker.

The worker is a separate process started and stopped by WorkerProcess. This
backend sends inference and lifecycle commands over its inherited local IPC
channel; it does not connect to an HTTP server or create subprocesses.
"""

import hashlib
import json
import logging
import math
import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from vramd.core.config import VRAMdConfig
from vramd.inference.media import (
    ImageInputError,
    image_to_data_url,
    load_image,
    message_contains_images,
    normalize_message_content,
    validate_image_inputs,
)
from vramd.inference.tool_adapters import (
    OpenAIChatCompletionsAdapter,
    OpenAIChatToolCallStreamAssembler,
    ToolProtocolCapability,
    create_default_tool_protocol_registry,
)
from vramd.inference.base import (
    BackendUnavailableError,
    InferenceBackend,
    InferenceBackendError,
    InferenceCancelledError,
    InferenceRequestError,
    InferenceContextBudgetError,
    InferenceMinimumContextSizeError,
    InferenceSummaryOutputLimitError,
    InferenceResult,
    InferenceToolCall,
    InferenceTimeoutError,
)
from vramd.worker.ipc import (
    WorkerIPCClient,
    WorkerIPCError,
    WorkerIPCRemoteError,
    WorkerIPCTimeout,
)

logger = logging.getLogger(__name__)

_NATIVE_SUMMARY_TOO_SHORT_MESSAGE = (
    "The message is too short to produce a shorter summary."
)


class LlamaCppBackend(InferenceBackend):
    """Command builder and private-IPC client for the owned llama.cpp worker."""

    def __init__(
        self,
        config: VRAMdConfig,
        ipc_client: WorkerIPCClient | None = None,
    ):
        self.config = config
        self.ipc_client = ipc_client
        self.request_timeout = config.worker_request_timeout_seconds

    def validate_executable(self) -> Path:
        """Validate the configured custom llama.cpp worker executable."""
        executable = Path(self.config.llama_server).expanduser()
        if not executable.is_file():
            raise InferenceBackendError(
                f"llama.cpp worker executable not found: {executable}"
            )
        if not os.access(executable, os.X_OK):
            raise InferenceBackendError(
                f"llama.cpp worker is not executable: {executable}"
            )
        return executable.resolve()

    @staticmethod
    def validate_model(model_path: str | Path) -> Path:
        """Validate that the selected model file exists."""
        model = Path(model_path).expanduser()
        if not model.is_file():
            raise InferenceBackendError(f"Model file not found: {model}")
        return model.resolve()

    def build_command(
        self,
        model_path: str | Path,
        gpu_layers: int,
        mmproj_path: str | Path | None = None,
    ) -> list[str]:
        """Build the custom worker command without executing it."""
        executable = self.validate_executable()
        model = self.validate_model(model_path)
        if (
            not isinstance(gpu_layers, int)
            or isinstance(gpu_layers, bool)
            or gpu_layers < 0
        ):
            raise ValueError("gpu_layers must be a non-negative integer.")

        command = [
            str(executable),
            "--model",
            str(model),
            "--ctx-size",
            str(self.config.context_size),
            "--cache-type-k",
            "f16",
            "--cache-type-v",
            "f16",
            "--no-kv-unified",
            "--n-gpu-layers",
            str(gpu_layers),
            "--threads",
            str(self.config.threads),
            "--parallel",
            str(self.config.worker_max_parallel_requests),
            "--sleep-idle-seconds",
            "-1",
            "--jinja",
            "--no-webui",
        ]

        command.append(
            "--no-kv-offload"
            if getattr(self.config, "kv_cache_placement", "gpu") == "ram"
            else "--kv-offload"
        )

        if mmproj_path is not None:
            mmproj = self.validate_model(mmproj_path)
            command.extend(["--mmproj", str(mmproj)])
            if gpu_layers == 0:
                command.append("--no-mmproj-offload")
        return command

    def is_ready(self) -> bool:
        """Return whether the private worker completed its ready handshake."""
        return self.ipc_client is not None and self.ipc_client.is_ready

    def wait_until_ready(self, timeout: float | None = None) -> None:
        """Wait for the worker's one-time ready event."""
        if self.ipc_client is None:
            raise BackendUnavailableError("Worker IPC channel is not configured.")
        wait_timeout = (
            self.config.worker_startup_timeout_seconds
            if timeout is None
            else timeout
        )
        try:
            self.ipc_client.wait_ready(timeout=wait_timeout)
        except WorkerIPCTimeout as exc:
            raise InferenceTimeoutError(
                "llama.cpp worker did not become ready before the startup timeout."
            ) from exc
        except WorkerIPCError as exc:
            raise BackendUnavailableError(
                f"llama.cpp worker IPC startup failed: {exc}"
            ) from exc

    def _request(
        self,
        command: str,
        payload: Mapping | None = None,
        timeout: float | None = None,
        *,
        wait_for_channel: bool = True,
        on_event: Callable[[str], None] | None = None,
        on_diagnostic: Callable[[dict], None] | None = None,
        request_tag: int | None = None,
    ) -> dict:
        if on_diagnostic is not None and command not in {"completion", "chat_completion"}:
            raise ValueError("diagnostics are only supported for completion requests.")
        if self.ipc_client is None:
            raise BackendUnavailableError("Worker IPC channel is not configured.")
        request_timeout = self.request_timeout if timeout is None else timeout
        try:
            request_options = {"timeout": request_timeout}
            request_payload = dict(payload or {})
            if on_diagnostic is not None:
                request_payload["diagnostics"] = True
                request_options["on_diagnostic"] = on_diagnostic
            if not wait_for_channel:
                request_options["wait_for_channel"] = False
            if request_tag is not None:
                request_options["request_tag"] = request_tag
            if on_event is None:
                result = self.ipc_client.request(
                    command,
                    request_payload,
                    **request_options,
                )
            else:
                result = self.ipc_client.request_stream(
                    command,
                    request_payload,
                    on_chunk=on_event,
                    **request_options,
                )
        except WorkerIPCTimeout as exc:
            raise InferenceTimeoutError(
                f"llama.cpp worker command timed out: {command}"
            ) from exc
        except WorkerIPCRemoteError as exc:
            if exc.code == "cancelled":
                raise InferenceCancelledError(
                    "Inference request was cancelled by the user."
                ) from exc
            wrapped = InferenceRequestError(
                f"llama.cpp worker command '{command}' failed: {exc}"
            )
            wrapped.code = exc.code
            wrapped.details = exc.details
            raise wrapped from exc
        except WorkerIPCError as exc:
            raise BackendUnavailableError(
                f"Could not communicate with the llama.cpp worker: {exc}"
            ) from exc
        if not isinstance(result, dict):
            raise InferenceRequestError(
                f"llama.cpp worker returned an invalid result for {command}."
            )
        return result

    def run_model_turn(
        self,
        payload: Mapping[str, object],
        *,
        on_event: Callable[[dict], None],
        on_context_event: Callable[[int, dict], None] | None = None,
        request_tag: int | None = None,
    ) -> dict:
        """Submit one Worker-owned logical turn and relay its typed events."""
        if self.ipc_client is None:
            raise BackendUnavailableError("Worker IPC channel is not configured.")
        turn_id = payload.get("turn_id")
        logger.debug(
            "[CHAT_TRACE request=%s turn=%s stage=backend_to_llama_ipc] payload=%s",
            request_tag,
            turn_id,
            json.dumps(dict(payload), ensure_ascii=False, default=str),
        )

        def trace_event(event: dict) -> None:
            if event.get("type") in {"status", "tool_call"}:
                logger.debug(
                    "[CHAT_TRACE request=%s turn=%s stage=llama_ipc_event] %s",
                    request_tag,
                    turn_id,
                    json.dumps(event, ensure_ascii=False, default=str),
                )
            on_event(event)

        try:
            result = self.ipc_client.request_model_turn(
                payload,
                on_event=trace_event,
                on_context_event=on_context_event,
                request_tag=request_tag,
            )
            logger.debug(
                "[CHAT_TRACE request=%s turn=%s stage=backend_from_llama_ipc] result=%s",
                request_tag,
                turn_id,
                json.dumps(result, ensure_ascii=False, default=str),
            )
            return result
        except WorkerIPCRemoteError as exc:
            if exc.code == "cancelled":
                raise InferenceCancelledError(
                    "Inference request was cancelled by the user."
                ) from exc
            wrapped = InferenceRequestError(
                f"llama.cpp Worker model turn failed: {exc}"
            )
            wrapped.code = exc.code
            wrapped.details = exc.details
            raise wrapped from exc
        except WorkerIPCError as exc:
            raise BackendUnavailableError(
                f"Could not communicate with the llama.cpp Worker: {exc}"
            ) from exc

    def submit_tool_result(self, payload: Mapping[str, object]) -> dict:
        """Send a Toolbox outcome independently while model_turn remains pending."""
        if self.ipc_client is None:
            raise BackendUnavailableError("Worker IPC channel is not configured.")
        try:
            return self.ipc_client.send_tool_result(payload)
        except WorkerIPCRemoteError as exc:
            raise InferenceRequestError(
                f"llama.cpp Worker rejected the Tool result: {exc}"
            ) from exc
        except WorkerIPCError as exc:
            raise BackendUnavailableError(
                f"Could not deliver a Tool result to the llama.cpp Worker: {exc}"
            ) from exc

    def _submit_context_reply(self, command: str, payload: Mapping[str, object]) -> dict:
        if self.ipc_client is None:
            raise BackendUnavailableError("Worker IPC channel is not configured.")
        try:
            submit = (
                self.ipc_client.send_context_prepared
                if command == "context_prepared"
                else self.ipc_client.send_context_decision
            )
            return submit(payload)
        except WorkerIPCRemoteError as exc:
            wrapped = InferenceRequestError(
                f"llama.cpp Worker rejected the {command} reply: {exc}"
            )
            wrapped.code = exc.code
            wrapped.details = exc.details
            raise wrapped from exc
        except WorkerIPCError as exc:
            raise BackendUnavailableError(
                f"Could not deliver the {command} reply to the llama.cpp Worker: {exc}"
            ) from exc

    def submit_context_prepared(self, payload: Mapping[str, object]) -> dict:
        """Submit a prepared candidate to its correlated native Context gate."""
        return self._submit_context_reply("context_prepared", payload)

    def submit_context_decision(self, payload: Mapping[str, object]) -> dict:
        """Submit a validation decision to its correlated native Context gate."""
        return self._submit_context_reply("context_decision", payload)

    def release_request(self, request_id: int) -> None:
        """Release cancellation state for a completed scheduler request."""
        if self.ipc_client is not None:
            self.ipc_client.release_request_tag(request_id)

    def cancel_active(self, request_id: int | None = None) -> bool:
        """Request cancellation without touching the inference IPC channel."""
        if self.ipc_client is None:
            raise BackendUnavailableError("Worker IPC channel is not configured.")
        try:
            if request_id is not None:
                return self.ipc_client.cancel_request_tag(request_id)
            return self.ipc_client.cancel_active()
        except WorkerIPCError as exc:
            raise BackendUnavailableError(
                f"Could not signal worker inference cancellation: {exc}"
            ) from exc

    def close(self) -> None:
        """Close the private channels, asking the worker to exit on EOF."""
        if self.ipc_client is not None:
            self.ipc_client.close()

    def shutdown(self) -> None:
        """Ask the worker to terminate its task loop cleanly."""
        # Do not wait behind an in-flight inference during application shutdown.
        # A busy channel is closed by WorkerProcess, which makes the worker
        # abort the active request and enter its normal teardown path.
        result = self._request("shutdown", {}, wait_for_channel=False)
        if result.get("status") != "stopping":
            raise BackendUnavailableError(
                "llama.cpp worker returned an unexpected shutdown response."
            )

    def sleep_model(self) -> None:
        """Release eligible physical VRAM backing while retaining the model."""
        logger.info("Sending SLEEP 2.0 command to the owned llama.cpp worker")
        result = self._request("sleep", {})
        if result.get("status") != "sleeping":
            raise BackendUnavailableError(
                "llama.cpp worker returned an unexpected sleep response."
            )
        logger.info("Worker confirmed SLEEP 2.0")

    def wake_model(self) -> None:
        """Restore weights and recreate context before the next inference."""
        logger.info("Sending WAKE command to the owned llama.cpp worker")
        result = self._request("wake", {})
        if result.get("status") != "awake":
            raise BackendUnavailableError(
                "llama.cpp worker returned an unexpected wake response."
            )
        logger.info("Worker confirmed WAKE and context readiness")

    def _post_json(
        self,
        endpoint: str,
        payload: dict,
        timeout: float | None = None,
        *,
        request_tag: int | None = None,
    ) -> dict:
        """Compatibility helper mapping existing utility calls to IPC commands."""
        commands = {
            "/apply-template": "apply_template",
            "/tokenize": "tokenize",
            "/v1/chat/completions/input_tokens": "chat_completion_input_tokens",
        }
        command = commands.get(endpoint)
        if command is None:
            raise InferenceRequestError(
                f"Unsupported llama.cpp worker utility operation: {endpoint}"
            )
        return self._request(command, payload, timeout, request_tag=request_tag)

    def count_text_tokens(
        self,
        text: str,
        *,
        timeout: float | None = None,
        request_tag: int | None = None,
    ) -> int | None:
        """Count plain generated text with the loaded model's tokenizer."""
        if not isinstance(text, str):
            return None
        if not text:
            return 0
        try:
            token_data = self._post_json(
                "/tokenize",
                {
                    "content": text,
                    "add_special": False,
                    "parse_special": True,
                },
                timeout,
                request_tag=request_tag,
            )
            tokens = token_data.get("tokens")
            if (
                isinstance(tokens, list)
                and all(
                    isinstance(token, int) and not isinstance(token, bool)
                    for token in tokens
                )
            ):
                return len(tokens)
        except Exception:
            logger.debug(
                "Could not tokenize generated text for request %s.",
                request_tag,
                exc_info=True,
            )
        return None

    def get_chat_capabilities(self) -> dict[str, bool] | None:
        """Read cached chat-template capabilities without waking a sleeping worker."""
        props = self._request("props", {})
        capabilities = props.get("chat_template_caps")
        if not isinstance(capabilities, Mapping):
            return None
        reasoning = capabilities.get("supports_reasoning_channel")
        toggle = capabilities.get("supports_thinking_toggle")
        # Older server builds do not report the reasoning-budget capability.
        # Fail closed for budget enforcement while retaining normal Chat support.
        budget = capabilities.get("supports_reasoning_budget", False)
        if (
            type(reasoning) is not bool
            or type(toggle) is not bool
            or type(budget) is not bool
        ):
            return None
        return {
            "supports_reasoning_channel": reasoning,
            "supports_thinking_toggle": toggle,
            "supports_reasoning_budget": budget,
        }

    def get_tool_capabilities(self) -> dict[str, bool | None | str] | None:
        """Read model-template Tool capabilities without waking a sleeping worker.

        Capability and template-presence values are tri-state. True/False is
        returned only when the worker provides a meaningful value; absent or
        null metadata remains None rather than being misreported as unsupported.
        Template presence is independent of the capability map, because some
        server builds may expose one without the other.
        """
        props = self._request("props", {})
        metadata_keys = {
            "chat_template_caps",
            "chat_template",
            "chat_template_tool_use",
            "model_path",
        }
        if not any(key in props for key in metadata_keys):
            return None

        capabilities = props.get("chat_template_caps")

        def read_flag(name: str) -> bool | None:
            value = capabilities.get(name) if isinstance(capabilities, Mapping) else None
            return value if type(value) is bool else None

        def read_template_presence(value: object) -> bool | None:
            if not isinstance(value, str):
                return None
            return bool(value.strip())

        supports_tools = read_flag("supports_tools")
        supports_tool_calls = read_flag("supports_tool_calls")
        chat_template_available = read_template_presence(
            props.get("chat_template")
        )
        # llama.cpp reports separate template capabilities for rendering
        # supplied tool definitions and representing/parsing tool calls.
        # Both must be positively verified. Jinja being enabled, a template
        # string being present, or an unknown capability is not sufficient.
        protocol = (
            "openai_chat_completions_v1"
            if (
                supports_tools is True
                and supports_tool_calls is True
                and chat_template_available is True
            )
            else None
        )
        template = props.get("chat_template")
        template_id = (
            hashlib.sha256(template.encode("utf-8")).hexdigest()
            if isinstance(template, str) and template.strip()
            else None
        )
        return {
            "backend_id": "llama.cpp",
            "template_id": template_id,
            "supports_tools": supports_tools,
            "supports_tool_calls": supports_tool_calls,
            "supports_parallel_tool_calls": read_flag(
                "supports_parallel_tool_calls"
            ),
            "chat_template_available": chat_template_available,
            "chat_template_tool_use_available": read_template_presence(
                props.get("chat_template_tool_use")
            ),
            "tool_call_protocol": protocol,
        }

    def generate_summary(
        self,
        messages: Sequence[Mapping[str, object]],
        *,
        context_capacity: int,
        max_input_tokens: int,
        max_tokens: int,
        history_text: str | None = None,
        temperature: float = 0.1,
        top_p: float = 0.9,
        request_tag: int | None = None,
        on_progress: Callable[[str, str], None] | None = None,
    ) -> InferenceResult:
        """Generate one bounded, Tool-free summary through native chat completion.

        Unlike generate_messages(), this method never removes old turns to fit.
        It measures the complete rendered text/MTMD prompt against the caller's
        effective slot budget before submitting the ordinary chat-completion
        request. The caller supplies already bounded source material.
        """
        if (
            isinstance(context_capacity, bool)
            or not isinstance(context_capacity, int)
            or context_capacity < 1
        ):
            raise ValueError("context_capacity must be a positive integer.")
        if (
            isinstance(max_input_tokens, bool)
            or not isinstance(max_input_tokens, int)
            or max_input_tokens < 1
        ):
            raise ValueError("max_input_tokens must be a positive integer.")
        if (
            isinstance(max_tokens, bool)
            or not isinstance(max_tokens, int)
            or max_tokens < 1
        ):
            raise ValueError("max_tokens must be a positive integer.")
        if max_input_tokens + max_tokens > context_capacity:
            raise ValueError(
                "Summary input and output budgets exceed the effective slot context capacity."
            )
        if (
            not isinstance(temperature, (int, float))
            or isinstance(temperature, bool)
            or not math.isfinite(temperature)
            or temperature < 0
        ):
            raise ValueError("temperature must be a finite number >= 0.")
        if (
            not isinstance(top_p, (int, float))
            or isinstance(top_p, bool)
            or not math.isfinite(top_p)
            or not 0 < top_p <= 1
        ):
            raise ValueError("top_p must be a finite number in the range (0, 1].")
        if (
            isinstance(messages, (str, bytes))
            or not isinstance(messages, Sequence)
            or not messages
        ):
            raise ValueError("Summary messages must be a non-empty sequence.")
        if not self.is_ready():
            raise BackendUnavailableError("llama.cpp worker is not ready.")
        if on_progress is not None and not callable(on_progress):
            raise TypeError("on_progress must be callable.")

        def report_progress(stage: str, message: str) -> None:
            if on_progress is not None:
                on_progress(stage, message)

        report_progress(
            "summary_preparing",
            "Preparing the bounded summary request for the model Worker.",
        )
        openai_messages: list[dict[str, object]] = []
        image_inputs = []
        for message in messages:
            if not isinstance(message, Mapping):
                raise TypeError("Each summary message must be a mapping.")
            role = message.get("role")
            if role not in {"system", "developer", "user"}:
                raise ValueError("Summary requests may contain only system, developer, and user messages.")
            content = normalize_message_content(message.get("content"))
            if isinstance(content, str):
                openai_messages.append({"role": role, "content": content})
                continue

            converted_parts = []
            for part in content:
                if part["type"] == "text":
                    converted_parts.append({"type": "text", "text": part["text"]})
                    continue
                if len(image_inputs) >= 4:
                    raise InferenceRequestError(
                        "Summary input exceeds the four-image request limit."
                    )
                try:
                    image = load_image(str(part["path"]))
                except ImageInputError as exc:
                    raise InferenceRequestError(
                        "A summary source image changed after it was validated; refresh the source."
                    ) from exc
                if (
                    image.mime_type != part["mime_type"]
                    or image.size_bytes != part["size_bytes"]
                    or image.sha256 != part["sha256"]
                    or image.width != part["width"]
                    or image.height != part["height"]
                ):
                    raise InferenceRequestError(
                        "A summary source image changed after it was validated; refresh the source."
                    )
                image_inputs.append(image)
                data_url = image_to_data_url(image)
                if not data_url.startswith(f"data:{image.mime_type};base64,"):
                    raise InferenceRequestError("A summary source image could not be encoded.")
                converted_parts.append({
                    "type": "image_url",
                    "image_url": {"url": data_url},
                })
            openai_messages.append({"role": role, "content": converted_parts})

        try:
            validate_image_inputs(image_inputs)
        except ImageInputError as exc:
            raise InferenceRequestError(str(exc)) from exc

        report_progress(
            "summary_measuring",
            "Measuring the complete summary prompt against the Worker context budget.",
        )
        token_data = self._post_json(
            "/v1/chat/completions/input_tokens",
            {"messages": openai_messages},
            request_tag=request_tag,
        )
        server_token_count = token_data.get("input_tokens")
        model_position_count = token_data.get("model_position_count")
        if (
            isinstance(server_token_count, bool)
            or not isinstance(server_token_count, int)
            or server_token_count < 0
            or isinstance(model_position_count, bool)
            or not isinstance(model_position_count, int)
            or model_position_count < 0
        ):
            raise InferenceRequestError(
                "llama.cpp returned invalid text/MTMD accounting for the Context summary prompt."
            )
        if (
            model_position_count > max_input_tokens
            or model_position_count + max_tokens > context_capacity
        ):
            raise InferenceContextBudgetError(
                "The complete Context summary input exceeds its bounded slot budget."
            )

        report_progress(
            "summary_measured",
            f"Summary prompt measured at {model_position_count} model positions; "
            f"input limit is {max_input_tokens} and output reserve is {max_tokens}.",
        )
        report_progress(
            "summary_model_generation",
            "The model Worker is generating the summary.",
        )
        result = self._generate_chat_completion(
            openai_messages,
            thinking=False,
            reasoning_channel=True,
            reasoning_budget_tokens=0,
            max_tokens=max_tokens,
            temperature=temperature,
            top_p=top_p,
            stop=None,
            timeout=None,
            on_token=None,
            on_event=None,
            request_tag=request_tag,
            tools=None,
            tool_call_protocol=None,
            tool_protocol_adapter=None,
        )
        if not isinstance(result, InferenceResult):
            raise InferenceRequestError("llama.cpp returned an invalid Context summary result.")
        if not result.text.strip() or result.tool_calls:
            raise InferenceRequestError("llama.cpp returned an empty or non-text Context summary.")
        if result.finish_reason == "length" or (
            result.completion_tokens is not None
            and result.completion_tokens > max_tokens
        ):
            raise InferenceSummaryOutputLimitError("Context summary generation reached its output limit.")
        summary_tokens = None
        history_tokens = None
        if isinstance(history_text, str):
            # Count the complete generated plain-text artifact, including every
            # populated section, rather than only its CONTEXT narrative.
            summary_tokens = self.count_text_tokens(result.text, request_tag=request_tag)
            history_tokens = self.count_text_tokens(history_text, request_tag=request_tag)
        result = InferenceResult(
            text=result.text,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_duration_seconds=result.total_duration_seconds,
            finish_reason=result.finish_reason,
            reasoning_text=result.reasoning_text,
            generation_tokens_per_second=result.generation_tokens_per_second,
            tool_calls=result.tool_calls,
            reasoning_tokens=result.reasoning_tokens,
            history_tokens=history_tokens,
            summary_tokens=summary_tokens,
            context_diagnostics=result.context_diagnostics,
        )
        report_progress(
            "summary_model_response",
            "The model Worker returned a complete summary response and measured original history and the complete generated summary with the loaded model tokenizer.",
        )
        return result

    def generate_summary_message(
        self,
        message: str,
        *,
        role: str = "user",
        request_tag: int | None = None,
        on_progress: Callable[[str, str], None] | None = None,
    ) -> InferenceResult:
        """Summarize exactly one source message through llama.cpp's dedicated IPC command."""
        if not isinstance(message, str) or not message.strip():
            raise ValueError("Summary message must be a non-empty string.")
        if not self.is_ready():
            raise BackendUnavailableError("llama.cpp worker is not ready.")
        if on_progress is not None and not callable(on_progress):
            raise TypeError("on_progress must be callable.")

        def report_progress(stage: str, detail: str) -> None:
            if on_progress is not None:
                on_progress(stage, detail)

        report_progress(
            "summary_preparing",
            "Sending the original message to llama.cpp's dedicated summary operation.",
        )
        def mark_generation_failed(error):
            # Keep the original typed error/code while making the summary
            # operation outcome explicit to its caller.
            error.generation_status = "failed"
            error.acceptance_status = "not_evaluated"
            return error

        try:
            response = self._request(
                "summary",
                {"message": message, "role": role},
                request_tag=request_tag,
            )
        except InferenceCancelledError:
            raise
        except InferenceRequestError as exc:
            details = getattr(exc, "details", None)
            logger.debug(
                "[SUMMARY_TRACE] dedicated_ipc error code=%r message=%r details=%s",
                getattr(exc, "code", None),
                str(exc),
                json.dumps(dict(details), ensure_ascii=False, sort_keys=True, default=str)
                if isinstance(details, Mapping) else "unavailable",
            )
            if (
                getattr(exc, "code", None) == "invalid_request_error"
                and str(exc).endswith(_NATIVE_SUMMARY_TOO_SHORT_MESSAGE)
            ):
                return InferenceResult(
                    text=message,
                    context_diagnostics={
                        "summary_outcome": "source_too_short_passthrough",
                    },
                )
            if getattr(exc, "code", None) == "summary_incomplete":
                generated_text = (
                    details.get("generated_content")
                    if isinstance(details, Mapping)
                    and isinstance(details.get("generated_content"), str)
                    else None
                )
                metrics = (
                    details.get("metrics")
                    if isinstance(details, Mapping)
                    and isinstance(details.get("metrics"), Mapping)
                    else None
                )
                if generated_text is None or not generated_text.strip() or metrics is None:
                    error = InferenceSummaryOutputLimitError(
                        str(exc),
                        generated_text=generated_text,
                        metrics=metrics,
                        details=details if isinstance(details, Mapping) else None,
                    )
                    raise error from exc

                source_tokens = metrics.get("source_tokens")
                generated_tokens = metrics.get("generated_tokens")
                target_tokens = metrics.get("target_tokens")
                prompt_tokens = metrics.get("prompt_tokens")
                if (
                    isinstance(source_tokens, bool)
                    or not isinstance(source_tokens, int)
                    or source_tokens < 1
                    or isinstance(generated_tokens, bool)
                    or not isinstance(generated_tokens, int)
                    or generated_tokens < 1
                    or (
                        target_tokens is not None
                        and (
                            isinstance(target_tokens, bool)
                            or not isinstance(target_tokens, int)
                            or target_tokens < generated_tokens
                        )
                    )
                ):
                    error = InferenceSummaryOutputLimitError(
                        str(exc),
                        generated_text=generated_text,
                        metrics=metrics,
                        details=details if isinstance(details, Mapping) else None,
                    )
                    raise error from exc

                report_progress(
                    "summary_model_response",
                    "llama.cpp returned generated summary text that reached its output limit; Context Management will evaluate it against the source.",
                )
                return InferenceResult(
                    text=generated_text.strip(),
                    prompt_tokens=(
                        prompt_tokens
                        if isinstance(prompt_tokens, int)
                        and not isinstance(prompt_tokens, bool)
                        and prompt_tokens >= 0
                        else None
                    ),
                    completion_tokens=generated_tokens,
                    finish_reason=(
                        metrics.get("stop_reason")
                        if isinstance(metrics.get("stop_reason"), str)
                        else "length"
                    ),
                    history_tokens=source_tokens,
                    summary_tokens=generated_tokens,
                    context_diagnostics=dict(metrics),
                )
            if getattr(exc, "code", None) == "min_context_size_error":
                error = mark_generation_failed(InferenceMinimumContextSizeError(str(exc)))
                raise error from exc
            if getattr(exc, "code", None) == "exceed_context_size_error":
                error = mark_generation_failed(InferenceContextBudgetError(str(exc)))
                raise error from exc
            raise mark_generation_failed(exc) from exc
        except InferenceBackendError as exc:
            raise mark_generation_failed(exc) from exc

        logger.debug(
            "[SUMMARY_TRACE] dedicated_ipc response=%s",
            json.dumps(dict(response), ensure_ascii=False, sort_keys=True, default=str),
        )
        summary = response.get("summary")
        if not isinstance(summary, Mapping):
            raise InferenceRequestError(
                "llama.cpp returned an invalid dedicated summary response."
            )
        text = summary.get("content")
        metrics = summary.get("metrics")
        if not isinstance(text, str) or not text.strip() or not isinstance(metrics, Mapping):
            raise InferenceRequestError(
                "llama.cpp returned an incomplete dedicated summary response."
            )

        def nonnegative_integer(name: str) -> int:
            value = metrics.get(name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise InferenceRequestError(
                    f"llama.cpp returned an invalid summary metric: {name}."
                )
            return value

        source_tokens = nonnegative_integer("source_tokens")
        prompt_tokens = nonnegative_integer("prompt_tokens")
        target_tokens = nonnegative_integer("target_tokens")
        generated_tokens = nonnegative_integer("generated_tokens")
        prompt_ms = metrics.get("prompt_processing_duration_ms")
        generation_ms = metrics.get("generation_duration_ms")
        compression_ratio = metrics.get("compression_ratio_percent")
        timings = metrics.get("timings")
        if (
            source_tokens < 2
            or prompt_tokens < 1
            or target_tokens != source_tokens + 2
            or generated_tokens < 1
            or generated_tokens > target_tokens
            or isinstance(prompt_ms, bool)
            or not isinstance(prompt_ms, (int, float))
            or not math.isfinite(prompt_ms)
            or prompt_ms < 0
            or isinstance(generation_ms, bool)
            or not isinstance(generation_ms, (int, float))
            or not math.isfinite(generation_ms)
            or generation_ms < 0
            or isinstance(compression_ratio, bool)
            or not isinstance(compression_ratio, (int, float))
            or not math.isfinite(compression_ratio)
            or not isinstance(timings, Mapping)
        ):
            raise InferenceRequestError(
                "llama.cpp returned inconsistent dedicated summary metrics."
            )
        expected_ratio = generated_tokens * 100.0 / source_tokens
        if not math.isclose(compression_ratio, expected_ratio, rel_tol=1e-6, abs_tol=1e-6):
            raise InferenceRequestError(
                "llama.cpp returned an inconsistent summary compression ratio."
            )
        stop_reason = metrics.get("stop_reason")
        predicted_rate = timings.get("predicted_per_second")
        within_token_budget = metrics.get("within_token_budget")
        if (
            metrics.get("completion_status") != "complete"
            or metrics.get("truncated") is not False
            or type(within_token_budget) is not bool
            or within_token_budget != (generated_tokens <= source_tokens)
            or stop_reason not in {"eos", "word"}
            or isinstance(predicted_rate, bool)
            or not isinstance(predicted_rate, (int, float))
            or not math.isfinite(predicted_rate)
            or predicted_rate < 0
        ):
            raise InferenceRequestError(
                "llama.cpp summary response did not confirm complete generation and consistent source-length status."
            )

        diagnostics = dict(metrics)
        diagnostics["summary_generated"] = True
        if not within_token_budget:
            diagnostics["error"] = {
                "code": "exceed_context_size_error",
                "message": "The generated summary exceeded the source message length.",
            }

        report_progress(
            "summary_model_response",
            (
                "llama.cpp returned a complete summary, but it exceeded the source message length."
                if not within_token_budget
                else "llama.cpp returned a complete summary within the source message length."
            ),
        )
        return InferenceResult(
            text=text.strip(),
            prompt_tokens=prompt_tokens,
            completion_tokens=generated_tokens,
            total_duration_seconds=(float(prompt_ms) + float(generation_ms)) / 1000.0,
            finish_reason=stop_reason,
            generation_tokens_per_second=float(predicted_rate),
            history_tokens=source_tokens,
            summary_tokens=generated_tokens,
            context_diagnostics=diagnostics,
        )

    def generate_messages(
        self,
        messages: Sequence[Mapping[str, object]],
        *,
        max_tokens: int = 512,
        temperature: float = 0.7,
        top_p: float = 0.95,
        top_k: int = 40,
        stop: Sequence[str] | None = None,
        timeout: float | None = None,
        thinking: bool | None = None,
        reasoning_channel: bool = False,
        reasoning_budget_tokens: int | None = None,
        on_token: Callable[[str], None] | None = None,
        on_event: Callable[[str, str], None] | None = None,
        request_tag: int | None = None,
        on_diagnostic: Callable[[dict], None] | None = None,
        tools: Sequence[Mapping[str, object]] | None = None,
        tool_call_protocol: str | None = None,
    ) -> InferenceResult:
        """Format structured messages and trim whole old turns to fit context."""

        if on_diagnostic is not None and not callable(on_diagnostic):
            raise TypeError("on_diagnostic must be callable.")
        if on_token is not None and not callable(on_token):
            raise TypeError("on_token must be callable.")
        if on_event is not None and not callable(on_event):
            raise TypeError("on_event must be callable.")
        if thinking is not None and type(thinking) is not bool:
            raise TypeError("thinking must be a boolean or None.")
        if type(reasoning_channel) is not bool:
            raise TypeError("reasoning_channel must be a boolean.")
        if reasoning_budget_tokens is not None and (
            isinstance(reasoning_budget_tokens, bool)
            or not isinstance(reasoning_budget_tokens, int)
            or reasoning_budget_tokens < 0
        ):
            raise ValueError("reasoning_budget_tokens must be a non-negative integer or None.")
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0:
            raise ValueError("top_k must be a non-negative integer.")
        if reasoning_budget_tokens is not None and not reasoning_channel:
            raise InferenceRequestError(
                "A reasoning budget requires explicit reasoning-channel support."
            )
        if thinking is not None and not reasoning_channel:
            raise InferenceRequestError(
                "A per-request thinking toggle requires explicit reasoning-channel support."
            )
        if (
            isinstance(messages, (str, bytes))
            or not isinstance(messages, Sequence)
            or not messages
        ):
            raise ValueError("messages must be a non-empty sequence.")
        if (
            not isinstance(max_tokens, int)
            or isinstance(max_tokens, bool)
            or max_tokens < 1
        ):
            raise ValueError("max_tokens must be a positive integer.")

        normalized = []
        for message in messages:
            if not isinstance(message, Mapping):
                raise TypeError("Each message must be a mapping.")
            role = message.get("role")
            content = message.get("content")
            if role not in {"system", "developer", "user", "assistant", "tool"}:
                raise ValueError(f"Unsupported chat role: {role!r}")
            if role == "tool":
                tool_call_id = message.get("tool_call_id")
                if not isinstance(tool_call_id, str) or not tool_call_id or len(tool_call_id) > 128:
                    raise ValueError("Tool messages require a valid tool_call_id.")
                if not isinstance(content, str) or not content:
                    raise ValueError("Tool messages require non-empty text content.")
                normalized.append({
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": content,
                })
                continue
            if role == "assistant" and "tool_calls" in message:
                tool_calls = message.get("tool_calls")
                if (
                    not isinstance(tool_calls, Sequence)
                    or isinstance(tool_calls, (str, bytes))
                    or not tool_calls
                    or len(tool_calls) > 16
                    or content not in (None, "")
                ):
                    raise ValueError("Assistant Tool-call messages are invalid.")
                normalized_calls = []
                seen_call_ids = set()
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
                        or not isinstance(function.get("arguments"), str)
                        or len(function["arguments"].encode("utf-8")) > 256 * 1024
                    ):
                        raise ValueError("Assistant Tool-call messages contain an invalid function call.")
                    seen_call_ids.add(call_id)
                    normalized_calls.append({
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": function["name"],
                            "arguments": function["arguments"],
                        },
                    })
                normalized.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": normalized_calls,
                })
                continue
            normalized_content = normalize_message_content(content)
            if not isinstance(normalized_content, str) and role != "user":
                raise ValueError("Multimodal content parts are supported only in user messages.")
            normalized.append({"role": role, "content": normalized_content})

        tool_protocol_adapter = None
        has_tool_history = any(
            item.get("role") == "tool"
            or (item.get("role") == "assistant" and "tool_calls" in item)
            for item in normalized
        )
        if tools or has_tool_history:
            capabilities = self.get_tool_capabilities()
            discovered_protocol = (
                capabilities.get("tool_call_protocol")
                if isinstance(capabilities, Mapping)
                else None
            )
            if discovered_protocol != "openai_chat_completions_v1":
                raise InferenceRequestError(
                    "The active llama.cpp model/template has no verified structured Tool-call protocol."
                )
            if tool_call_protocol not in {None, discovered_protocol}:
                raise InferenceRequestError(
                    "The requested Tool-call protocol does not match the active model/template."
                )
            backend_id = capabilities.get("backend_id")
            template_id = capabilities.get("template_id")
            try:
                tool_protocol_adapter = create_default_tool_protocol_registry().select(
                    ToolProtocolCapability(
                        backend_id=backend_id,
                        protocol_id=discovered_protocol,
                        template_id=template_id,
                    )
                )
            except (TypeError, ValueError, LookupError) as exc:
                raise InferenceRequestError(
                    "No adapter supports the verified active Tool-call protocol."
                ) from exc
            tool_call_protocol = discovered_protocol

        if has_tool_history:
            if tool_protocol_adapter is None:
                raise InferenceRequestError(
                    "Tool-call history requires a verified active Tool protocol adapter."
                )
            encoded_messages: list[dict[str, object]] = []
            message_index = 0
            while message_index < len(normalized):
                message = normalized[message_index]
                if message.get("role") == "tool":
                    raise InferenceRequestError(
                        "Tool result history is not attached to a preceding assistant Tool-call batch."
                    )
                if message.get("role") != "assistant" or "tool_calls" not in message:
                    encoded_messages.append(dict(message))
                    message_index += 1
                    continue
                try:
                    calls = tool_protocol_adapter.normalize_calls({
                        "tool_calls": message["tool_calls"]
                    })
                    result_messages = normalized[
                        message_index + 1 : message_index + 1 + len(calls)
                    ]
                    if len(result_messages) != len(calls) or any(
                        result.get("role") != "tool" for result in result_messages
                    ):
                        raise InferenceRequestError(
                            "Tool-call history is missing correlated Tool results."
                        )
                    continuation = tool_protocol_adapter.encode_continuation(
                        calls,
                        [
                            {
                                "tool_call_id": result["tool_call_id"],
                                "content": result["content"],
                            }
                            for result in result_messages
                        ],
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    if isinstance(exc, InferenceRequestError):
                        raise
                    raise InferenceRequestError(
                        "Tool-call history does not match the active protocol."
                    ) from exc
                encoded_messages.extend(continuation)
                message_index += 1 + len(calls)
            normalized = encoded_messages
        elif tool_call_protocol not in {None, "openai_chat_completions_v1"}:
            raise InferenceRequestError(
                f"Unsupported Tool-call protocol: {tool_call_protocol!r}"
            )

        if any(
            item["content"] is not None and message_contains_images(item["content"])
            for item in normalized
        ):
            return self._generate_multimodal_messages(
                normalized,
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=top_p,
                top_k=top_k,
                stop=stop,
                timeout=timeout,
                thinking=thinking,
                reasoning_channel=reasoning_channel,
                reasoning_budget_tokens=reasoning_budget_tokens,
                on_token=on_token,
                on_event=on_event,
                request_tag=request_tag,
                on_diagnostic=on_diagnostic,
                tools=tools,
                tool_call_protocol=tool_call_protocol,
                tool_protocol_adapter=tool_protocol_adapter,
            )

        if on_diagnostic is not None:
            raise ValueError("Worker diagnostics are only supported for image-bearing requests.")
        if any(
            not isinstance(item["content"], str)
            and not (item["role"] == "assistant" and "tool_calls" in item)
            for item in normalized
        ):
            raise ValueError("Typed content parts must include a supported image.")

        system_messages = [
            item for item in normalized
            if item["role"] in {"system", "developer"}
        ]
        turns: list[list[dict[str, Any]]] = []
        for item in normalized:
            if item["role"] in {"system", "developer"}:
                continue
            if item["role"] == "user":
                turns.append([item])
            elif turns:
                turns[-1].append(item)
            else:
                raise ValueError(
                    "Conversation messages must begin with a user message."
                )
        if not turns:
            raise ValueError("Chat messages must include a user message.")

        if (
            not isinstance(temperature, (int, float))
            or isinstance(temperature, bool)
            or not math.isfinite(temperature)
            or temperature < 0
        ):
            raise ValueError("temperature must be a finite number >= 0.")
        if (
            not isinstance(top_p, (int, float))
            or isinstance(top_p, bool)
            or not math.isfinite(top_p)
            or not 0 < top_p <= 1
        ):
            raise ValueError("top_p must be a finite number in the range (0, 1].")
        if timeout is not None and (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError("timeout must be a finite number > 0.")
        if stop is not None and (
            isinstance(stop, (str, bytes))
            or not isinstance(stop, Sequence)
            or not all(isinstance(item, str) and item for item in stop)
        ):
            raise ValueError("stop must contain non-empty strings.")
        if max_tokens >= self.config.context_size:
            raise ValueError(
                "max_tokens must be smaller than the configured context size."
            )
        if not self.is_ready():
            raise BackendUnavailableError("llama.cpp worker is not ready.")

        while True:
            active_messages = system_messages + [
                item for turn in turns for item in turn
            ]
            template_payload = {"messages": active_messages}
            if tools:
                template_payload["tools"] = [dict(item) for item in tools]
                template_payload["tool_choice"] = "auto"
            if thinking is not None:
                template_payload["chat_template_kwargs"] = {
                    "enable_thinking": thinking,
                }
            template_data = self._post_json(
                "/apply-template",
                template_payload,
                timeout,
                request_tag=request_tag,
            )
            prompt = template_data.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                raise InferenceRequestError(
                    "llama.cpp worker returned an invalid formatted chat prompt."
                )
            if tools and logger.isEnabledFor(logging.DEBUG):
                logger.debug(
                    "Tool-enabled chat request %s supplied Tool schemas to "
                    "llama.cpp:\n%s",
                    request_tag,
                    json.dumps(list(tools), ensure_ascii=False, indent=2, default=str),
                )
                logger.debug(
                    "Tool-enabled chat request %s rendered /apply-template "
                    "prompt:\n%s",
                    request_tag,
                    prompt,
                )

            token_data = self._post_json(
                "/tokenize",
                {"content": prompt, "add_special": True, "parse_special": True},
                timeout,
                request_tag=request_tag,
            )
            tokens = token_data.get("tokens")
            if (
                not isinstance(tokens, list)
                or any(
                    isinstance(token, bool) or not isinstance(token, int)
                    for token in tokens
                )
            ):
                raise InferenceRequestError(
                    "llama.cpp worker returned an invalid tokenization result."
                )

            if len(tokens) + max_tokens <= self.config.context_size:
                if thinking is not None or reasoning_channel or tools:
                    return self._generate_chat_completion(
                        active_messages,
                        thinking=thinking,
                        reasoning_channel=reasoning_channel,
                        reasoning_budget_tokens=reasoning_budget_tokens,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        top_p=top_p,
                        top_k=top_k,
                        stop=stop,
                        timeout=timeout,
                        on_token=on_token,
                        on_event=on_event,
                        request_tag=request_tag,
                        tools=tools,
                        tool_call_protocol=tool_call_protocol,
                        tool_protocol_adapter=tool_protocol_adapter,
                    )
                generation_options = {
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                    "top_p": top_p,
                    "top_k": top_k,
                    "stop": stop,
                    "timeout": timeout,
                    "request_tag": request_tag,
                }
                if on_token is not None and on_event is not None:
                    generation_options["on_token"] = lambda text: (
                        on_token(text),
                        on_event("content", text),
                    )
                elif on_token is not None:
                    generation_options["on_token"] = on_token
                elif on_event is not None:
                    generation_options["on_token"] = (
                        lambda text: on_event("content", text)
                    )
                return self.generate(prompt, **generation_options)
            if len(turns) <= 1:
                raise InferenceRequestError(
                    "The system prompt and latest user message exceed the "
                    "configured context window, even after older turns "
                    "were removed."
                )
            turns.pop(0)

    @staticmethod
    def _parse_tool_calls(
        raw_calls: object,
        adapter: OpenAIChatCompletionsAdapter | None = None,
    ) -> tuple[InferenceToolCall, ...]:
        """Normalize structured calls through the selected protocol adapter."""
        selected = adapter or OpenAIChatCompletionsAdapter()
        return selected.normalize_calls({"tool_calls": raw_calls})

    def _generate_chat_completion(
        self,
        messages: Sequence[Mapping[str, object]],
        *,
        thinking: bool | None,
        reasoning_channel: bool,
        reasoning_budget_tokens: int | None,
        max_tokens: int,
        temperature: float,
        top_p: float,
        stop: Sequence[str] | None,
        timeout: float | None,
        on_token: Callable[[str], None] | None,
        on_event: Callable[[str, str], None] | None,
        request_tag: int | None = None,
        on_diagnostic: Callable[[dict], None] | None = None,
        tools: Sequence[Mapping[str, object]] | None = None,
        tool_call_protocol: str | None = None,
        tool_protocol_adapter: OpenAIChatCompletionsAdapter | None = None,
        top_k: int = 40,
    ) -> InferenceResult:
        """Use llama.cpp's native chat-completion and selected Tool protocol adapter."""
        payload = {
            "messages": list(messages),
            "max_tokens": max_tokens,
            "temperature": temperature,
            "top_p": top_p,
            "top_k": top_k,
            "stream": on_token is not None or on_event is not None,
        }
        if payload["stream"]:
            payload["stream_options"] = {"include_usage": True}
        if thinking is not None:
            payload["chat_template_kwargs"] = {"enable_thinking": thinking}
        if reasoning_budget_tokens is not None:
            payload["reasoning_budget_tokens"] = reasoning_budget_tokens
        reasoning_allowed = reasoning_channel and thinking is not False
        if stop:
            payload["stop"] = list(stop)
        if tools:
            payload["tools"] = [dict(item) for item in tools]
            payload["tool_choice"] = "auto"

        state = {
            "buffer": "",
            "text": "",
            "reasoning_text": "",
            "reasoning_count_text": "",
            "finish_reason": None,
            "prompt_tokens": None,
            "completion_tokens": None,
            "reasoning_tokens": None,
            "generation_tokens_per_second": None,
            "tool_calls": OpenAIChatToolCallStreamAssembler(),
        }

        def emit(channel: str, value: str) -> None:
            if not value:
                return
            if channel == "content" and on_token is not None:
                on_token(value)
            if on_event is not None:
                on_event(channel, value)

        def consume_sse(raw_chunk: str) -> None:
            state["buffer"] += raw_chunk
            state["buffer"] = state["buffer"].replace("\r\n", "\n")
            while "\n\n" in state["buffer"]:
                event, state["buffer"] = state["buffer"].split("\n\n", 1)
                data_lines = [
                    line[5:].lstrip()
                    for line in event.splitlines()
                    if line.startswith("data:")
                ]
                if not data_lines:
                    continue
                encoded = "\n".join(data_lines)
                if encoded == "[DONE]":
                    continue
                try:
                    event_data = json.loads(encoded)
                except json.JSONDecodeError as exc:
                    raise InferenceRequestError(
                        "llama.cpp emitted an invalid chat streaming event."
                    ) from exc
                if not isinstance(event_data, dict):
                    raise InferenceRequestError(
                        "llama.cpp emitted a non-object chat streaming event."
                    )
                if "error" in event_data:
                    error = event_data["error"]
                    message = (
                        error.get("message", "Chat streaming failed.")
                        if isinstance(error, dict) else str(error)
                    )
                    raise InferenceRequestError(message)
                usage = event_data.get("usage")
                if isinstance(usage, dict):
                    prompt_count = usage.get("prompt_tokens")
                    completion_count = usage.get("completion_tokens")
                    if (
                        isinstance(prompt_count, int)
                        and not isinstance(prompt_count, bool)
                        and prompt_count >= 0
                    ):
                        state["prompt_tokens"] = prompt_count
                    if (
                        isinstance(completion_count, int)
                        and not isinstance(completion_count, bool)
                        and completion_count >= 0
                    ):
                        state["completion_tokens"] = completion_count
                    details = usage.get("completion_tokens_details")
                    reasoning_count = (
                        details.get("reasoning_tokens")
                        if isinstance(details, dict) else usage.get("reasoning_tokens")
                    )
                    if (
                        isinstance(reasoning_count, int)
                        and not isinstance(reasoning_count, bool)
                        and reasoning_count >= 0
                    ):
                        state["reasoning_tokens"] = reasoning_count
                timings = event_data.get("timings")
                if isinstance(timings, dict):
                    generation_rate = timings.get("predicted_per_second")
                    if (
                        isinstance(generation_rate, (int, float))
                        and not isinstance(generation_rate, bool)
                        and math.isfinite(generation_rate)
                        and generation_rate >= 0
                    ):
                        state["generation_tokens_per_second"] = generation_rate
                choices = event_data.get("choices")
                if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                    continue
                choice = choices[0]
                delta = choice.get("delta")
                if isinstance(delta, dict):
                    reasoning = delta.get("reasoning_content")
                    if isinstance(reasoning, str) and reasoning:
                        state["reasoning_count_text"] += reasoning
                        if reasoning_allowed:
                            state["reasoning_text"] += reasoning
                            emit("thinking", reasoning)
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        state["text"] += content
                        emit("content", content)
                    tool_deltas = delta.get("tool_calls")
                    if tool_deltas is not None:
                        if not isinstance(tool_deltas, list):
                            raise InferenceRequestError("llama.cpp emitted an invalid Tool-call delta list.")
                        for tool_delta in tool_deltas:
                            state["tool_calls"].add_delta(tool_delta)
                finish_reason = choice.get("finish_reason")
                if isinstance(finish_reason, str):
                    state["finish_reason"] = finish_reason

        if payload["stream"]:
            request_options = {
                "on_event": consume_sse,
                "request_tag": request_tag,
            }
            if on_diagnostic is not None:
                request_options["on_diagnostic"] = on_diagnostic
            self._request(
                "chat_completion",
                payload,
                timeout,
                **request_options,
            )
            text = state["text"]
            reasoning_text = state["reasoning_text"]
            reasoning_count_text = state["reasoning_count_text"]
            finish_reason = state["finish_reason"]
            prompt_tokens = state["prompt_tokens"]
            completion_tokens = state["completion_tokens"]
            reasoning_tokens = state["reasoning_tokens"]
            generation_rate = state["generation_tokens_per_second"]
            raw_tool_calls = state["tool_calls"].to_payload()
            selected_adapter = tool_protocol_adapter or OpenAIChatCompletionsAdapter()
            parsed_stream_tool_calls = selected_adapter.normalize_calls(
                {"tool_calls": raw_tool_calls}
            )
        else:
            request_options = {"request_tag": request_tag}
            if on_diagnostic is not None:
                request_options["on_diagnostic"] = on_diagnostic
            data = self._request("chat_completion", payload, timeout, **request_options)
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                raise InferenceRequestError(
                    "llama.cpp returned an invalid chat-completion response."
                )
            choice = choices[0]
            message = choice.get("message")
            if not isinstance(message, dict):
                raise InferenceRequestError(
                    "llama.cpp chat-completion response did not contain a message."
                )
            raw_tool_calls = message.get("tool_calls", [])
            text = message.get("content", "")
            if text is None and raw_tool_calls:
                text = ""
            if not isinstance(text, str):
                raise InferenceRequestError(
                    "llama.cpp chat-completion response did not contain text content."
                )
            raw_reasoning_text = message.get("reasoning_content", "")
            reasoning_count_text = (
                raw_reasoning_text if isinstance(raw_reasoning_text, str) else ""
            )
            reasoning_text = (
                reasoning_count_text if reasoning_allowed else ""
            )
            if reasoning_text:
                emit("thinking", reasoning_text)
            if text:
                emit("content", text)
            finish_reason = choice.get("finish_reason")
            if not isinstance(finish_reason, str):
                finish_reason = None
            usage = data.get("usage")
            if not isinstance(usage, dict):
                usage = {}
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            details = usage.get("completion_tokens_details")
            reasoning_tokens = (
                details.get("reasoning_tokens")
                if isinstance(details, dict) else usage.get("reasoning_tokens")
            )
            if (
                isinstance(reasoning_tokens, bool)
                or not isinstance(reasoning_tokens, int)
                or reasoning_tokens < 0
            ):
                reasoning_tokens = None
            if (
                isinstance(prompt_tokens, bool)
                or not isinstance(prompt_tokens, int)
                or prompt_tokens < 0
            ):
                prompt_tokens = None
            if (
                isinstance(completion_tokens, bool)
                or not isinstance(completion_tokens, int)
                or completion_tokens < 0
            ):
                completion_tokens = None
            timings = data.get("timings")
            if not isinstance(timings, dict):
                timings = {}
            generation_rate = timings.get("predicted_per_second")
            if (
                isinstance(generation_rate, bool)
                or not isinstance(generation_rate, (int, float))
                or not math.isfinite(generation_rate)
                or generation_rate < 0
            ):
                generation_rate = None

        if reasoning_tokens is None:
            reasoning_tokens = 0 if reasoning_channel and not reasoning_count_text else None
        if reasoning_count_text and reasoning_tokens is None:
            reasoning_tokens = self.count_text_tokens(
                reasoning_count_text,
                timeout=timeout,
                request_tag=request_tag,
            )

        available_tools = tools
        if available_tools and logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "Tool-enabled chat request %s llama.cpp response: "
                "protocol=%s finish_reason=%r content=%r raw_tool_calls=%s",
                request_tag,
                tool_call_protocol or "native",
                finish_reason,
                text,
                json.dumps(raw_tool_calls, ensure_ascii=False, default=str),
            )

        parsed_tool_calls = (
            parsed_stream_tool_calls
            if payload["stream"]
            else self._parse_tool_calls(raw_tool_calls, tool_protocol_adapter)
        )
        if available_tools and logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "Tool-enabled chat request %s parsed Tool calls: %s",
                request_tag,
                json.dumps(
                    [
                        {
                            "id": call.id,
                            "name": call.name,
                            "arguments": call.arguments,
                        }
                        for call in parsed_tool_calls
                    ],
                    ensure_ascii=False,
                    default=str,
                ),
            )
        if parsed_tool_calls and not available_tools:
            raise InferenceRequestError("llama.cpp returned Tool calls when no Tools were supplied.")
        return InferenceResult(
            text=text,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            finish_reason=finish_reason,
            reasoning_text=reasoning_text,
            generation_tokens_per_second=generation_rate,
            tool_calls=parsed_tool_calls,
        )

    def _generate_multimodal_messages(
        self,
        messages: Sequence[Mapping[str, object]],
        *,
        max_tokens: int,
        temperature: float,
        top_p: float,
        top_k: int = 40,
        stop: Sequence[str] | None,
        timeout: float | None,
        thinking: bool | None,
        reasoning_channel: bool,
        reasoning_budget_tokens: int | None,
        on_token: Callable[[str], None] | None,
        on_event: Callable[[str, str], None] | None,
        request_tag: int | None = None,
        on_diagnostic: Callable[[dict], None] | None = None,
        tools: Sequence[Mapping[str, object]] | None = None,
        tool_call_protocol: str | None = None,
        tool_protocol_adapter: OpenAIChatCompletionsAdapter | None = None,
    ) -> InferenceResult:
        """Submit image-bearing messages through llama.cpp's streaming chat route."""
        if not self.is_ready():
            raise BackendUnavailableError("llama.cpp worker is not ready.")
        if (
            not isinstance(max_tokens, int)
            or isinstance(max_tokens, bool)
            or max_tokens < 1
            or max_tokens >= self.config.context_size
        ):
            raise ValueError("max_tokens must be positive and smaller than the context size.")

        image_inputs = []
        openai_messages = []
        try:
            for message in messages:
                if message.get("role") == "tool" or "tool_calls" in message:
                    openai_messages.append(dict(message))
                    continue
                content = message["content"]
                if isinstance(content, str):
                    openai_messages.append({"role": message["role"], "content": content})
                    continue
                converted_parts = []
                for part in content:
                    if part["type"] == "text":
                        converted_parts.append({"type": "text", "text": part["text"]})
                        continue
                    if len(image_inputs) >= 4:
                        raise ImageInputError("At most 4 images are allowed per request.")
                    try:
                        image = load_image(str(part["path"]))
                    except ImageInputError as exc:
                        raise ImageInputError(
                            f"Image '{part['path']}' changed after it was validated; attach it again."
                        ) from exc
                    if (
                        image.mime_type != part["mime_type"]
                        or image.size_bytes != part["size_bytes"]
                        or image.sha256 != part["sha256"]
                        or image.width != part["width"]
                        or image.height != part["height"]
                    ):
                        raise ImageInputError(
                            f"Image '{part['path']}' changed after it was validated; attach it again."
                        )
                    if sum(item.size_bytes for item in image_inputs) + image.size_bytes > 16 * 1024 * 1024:
                        raise ImageInputError("Combined image size exceeds the 16 MiB request limit.")
                    image_inputs.append(image)
                    converted_parts.append({
                        "type": "image_url",
                        "image_url": {"url": image_to_data_url(image)},
                    })
                openai_messages.append({
                    "role": message["role"],
                    "content": converted_parts,
                })
            validate_image_inputs(image_inputs)
        except ImageInputError as exc:
            raise InferenceRequestError(str(exc)) from exc

        # Reuse the same SSE parser as text chat. This preserves incremental
        # reasoning/content deltas, finish metadata, and usage reporting for
        # image-bearing requests instead of waiting for a complete JSON reply.
        # Image requests use the native chat-completion endpoint, but
        # only stream when the caller requested structured chat events.
        # A token-only callback is delivered once the non-streaming response
        # has been validated, matching the backend's ordinary chat contract.
        result = self._generate_chat_completion(
            openai_messages,
            thinking=thinking,
            reasoning_channel=reasoning_channel,
            reasoning_budget_tokens=reasoning_budget_tokens,
            max_tokens=max_tokens,
            temperature=temperature,
            top_p=top_p,
            top_k=top_k,
            stop=stop,
            timeout=timeout,
            on_token=on_token if on_event is not None else None,
            on_event=on_event,
            request_tag=request_tag,
            on_diagnostic=on_diagnostic,
            tools=tools,
            tool_call_protocol=tool_call_protocol,
            tool_protocol_adapter=tool_protocol_adapter,
        )
        if on_event is None and on_token is not None and result.text:
            on_token(result.text)
        return result

    def generate(
        self,
        prompt: str,
        *,
        max_tokens: int = 512,
        temperature: float = 0.7,
        top_p: float = 0.95,
        top_k: int = 40,
        stop: Sequence[str] | None = None,
        timeout: float | None = None,
        on_token: Callable[[str], None] | None = None,
        request_tag: int | None = None,
    ) -> InferenceResult:
        """Submit one completion request, optionally streaming text deltas."""
        if on_token is not None and not callable(on_token):
            raise TypeError("on_token must be callable.")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt cannot be empty.")
        if (
            not isinstance(max_tokens, int)
            or isinstance(max_tokens, bool)
            or max_tokens < 1
        ):
            raise ValueError("max_tokens must be a positive integer.")
        if (
            not isinstance(temperature, (int, float))
            or isinstance(temperature, bool)
            or not math.isfinite(temperature)
            or temperature < 0
        ):
            raise ValueError("temperature must be a finite number >= 0.")
        if (
            not isinstance(top_p, (int, float))
            or isinstance(top_p, bool)
            or not math.isfinite(top_p)
            or not 0 < top_p <= 1
        ):
            raise ValueError("top_p must be finite and in the range (0, 1].")
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0:
            raise ValueError("top_k must be a non-negative integer.")
        if timeout is not None and (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError("timeout must be positive.")
        if stop is not None and (
            isinstance(stop, (str, bytes))
            or not isinstance(stop, Sequence)
            or not all(isinstance(item, str) and item for item in stop)
        ):
            raise ValueError("stop must contain non-empty strings.")
        if not self.is_ready():
            raise BackendUnavailableError("llama.cpp worker is not ready.")

        payload = {
            "prompt": prompt,
            "n_predict": max_tokens,
            "temperature": temperature,
            "top_p": top_p,
            "top_k": top_k,
            "stream": on_token is not None,
        }
        if stop:
            payload["stop"] = list(stop)

        stream_state = {"buffer": "", "final": None}

        def consume_sse(raw_chunk: str) -> None:
            stream_state["buffer"] += raw_chunk
            while "\n\n" in stream_state["buffer"]:
                event, stream_state["buffer"] = stream_state["buffer"].split("\n\n", 1)
                data_lines = [
                    line[5:].lstrip()
                    for line in event.splitlines()
                    if line.startswith("data:")
                ]
                if not data_lines:
                    continue
                encoded = "\n".join(data_lines)
                if encoded == "[DONE]":
                    continue
                try:
                    event_data = json.loads(encoded)
                except json.JSONDecodeError as exc:
                    raise InferenceRequestError(
                        "llama.cpp worker emitted an invalid streaming event."
                    ) from exc
                if not isinstance(event_data, dict):
                    raise InferenceRequestError(
                        "llama.cpp worker emitted a non-object streaming event."
                    )
                if "error" in event_data:
                    error = event_data["error"]
                    message = error.get("message", "Streaming completion failed.") if isinstance(error, dict) else str(error)
                    raise InferenceRequestError(message)
                if event_data.get("stop") is True:
                    stream_state["final"] = event_data
                    continue
                delta = event_data.get("content")
                if isinstance(delta, str) and delta and on_token is not None:
                    on_token(delta)

        if on_token is None:
            data = self._request("completion", payload, timeout, request_tag=request_tag)
        else:
            self._request(
                "completion",
                payload,
                timeout,
                on_event=consume_sse,
                request_tag=request_tag,
            )
            data = stream_state["final"]
            if not isinstance(data, dict):
                raise InferenceRequestError(
                    "llama.cpp worker ended the stream without a final completion event."
                )
        if not isinstance(data.get("content"), str):
            raise InferenceRequestError(
                "llama.cpp worker returned an unexpected completion response."
            )

        timings = data.get("timings") or {}
        if not isinstance(timings, dict):
            timings = {}
        prompt_ms = timings.get("prompt_ms", 0)
        predicted_ms = timings.get("predicted_ms", 0)
        duration = None
        if (
            isinstance(prompt_ms, (int, float))
            and not isinstance(prompt_ms, bool)
            and isinstance(predicted_ms, (int, float))
            and not isinstance(predicted_ms, bool)
            and math.isfinite(prompt_ms)
            and math.isfinite(predicted_ms)
            and prompt_ms >= 0
            and predicted_ms >= 0
        ):
            duration = (prompt_ms + predicted_ms) / 1000

        prompt_tokens = data.get("tokens_evaluated")
        completion_tokens = data.get("tokens_predicted")
        if (
            isinstance(prompt_tokens, bool)
            or not isinstance(prompt_tokens, int)
            or prompt_tokens < 0
        ):
            prompt_tokens = None
        if (
            isinstance(completion_tokens, bool)
            or not isinstance(completion_tokens, int)
            or completion_tokens < 0
        ):
            completion_tokens = None
        finish_reason = data.get("stop_type")
        if not isinstance(finish_reason, str):
            finish_reason = None
        generation_rate = timings.get("predicted_per_second")
        if (
            isinstance(generation_rate, bool)
            or not isinstance(generation_rate, (int, float))
            or not math.isfinite(generation_rate)
            or generation_rate < 0
        ):
            generation_rate = None

        return InferenceResult(
            text=data["content"],
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_duration_seconds=duration,
            finish_reason=finish_reason,
            generation_tokens_per_second=generation_rate,
        )
