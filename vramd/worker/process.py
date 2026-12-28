
"""Manage the owned llama.cpp worker subprocess lifecycle."""

import copy
import json
import logging
import os
import signal
import socket
import subprocess
import threading
import time
import uuid
from collections.abc import Mapping
from pathlib import Path

from vramd.core.config import VRAMdConfig
from vramd.inference.base import (
    BackendUnavailableError,
    InferenceCancelledError,
    InferenceSummaryOutputLimitError,
    InferenceTimeoutError,
)
from vramd.inference.llama_cpp import LlamaCppBackend
from vramd.context.persistence import ContextSummaryPersistenceAdapter
from vramd.context.summarization import ContextSummarizer, validate_summary_output
from vramd.worker.ipc import WorkerIPCClient
from vramd.worker.context_executor import (
    ContextEventExecutor,
    pass_through_context_event_handler,
)
from vramd.worker.context_session import ManagedContextSessionStore
from vramd.worker.context_policy import usable_input_budget

logger = logging.getLogger(__name__)
_CONTEXT_EVENT_HANDLER_UNSET = object()
PROC_ROOT = Path("/proc")


class WorkerProcessError(RuntimeError):
    """Base exception for worker process errors."""


class WorkerStartupError(WorkerProcessError):
    """Raised when the owned inference worker fails to start."""


class WorkerShutdownError(WorkerProcessError):
    """Raised when the owned inference worker cannot be stopped."""


class WorkerProcess:
    """Own the custom llama.cpp worker subprocess lifecycle."""

    def __init__(
        self,
        config: VRAMdConfig,
        *,
        context_event_handler=_CONTEXT_EVENT_HANDLER_UNSET,
        context_database_provider=None,
    ):
        self.config = config
        self._active_tool_summary_preferences: dict[tuple[str, str], bool] = {}
        self._active_tool_event_ids: dict[tuple[str, str], str] = {}
        self._active_tool_summary_preferences_lock = threading.RLock()
        self._context_session_store: ManagedContextSessionStore | None = None
        self._context_database_provider = context_database_provider
        self._context_summary_persistence = None
        self._context_progress_callback = None
        self._message_summary_strategy_enabled = bool(
            getattr(config, "context_message_summaries_enabled", False)
        )
        self._message_summary_aggregation_enabled = bool(
            getattr(config, "context_message_summary_aggregation_enabled", False)
        )
        self._dedicated_ipc_enabled = bool(
            getattr(config, "context_dedicated_ipc_enabled", False)
        )
        if self._dedicated_ipc_enabled and not self._message_summary_strategy_enabled:
            raise ValueError(
                "Dedicated IPC requires per-message Context summaries to be enabled."
            )
        if self._dedicated_ipc_enabled:
            logger.info(
                "[SUMMARY_TRACE] dedicated_ipc enabled; text-only per-message and Tool-result "
                "summaries will use llama.cpp dedicated summary IPC."
            )
        if self._message_summary_aggregation_enabled and not self._message_summary_strategy_enabled:
            raise ValueError(
                "Message-summary aggregation requires per-message summaries to be enabled."
            )
        configured_context_mode = getattr(config, "context_management_mode", "fail_closed")
        if self._message_summary_strategy_enabled and configured_context_mode != "managed":
            raise ValueError("Per-message Context summaries require managed Context mode.")
        if context_event_handler is _CONTEXT_EVENT_HANDLER_UNSET:
            context_mode = getattr(config, "context_management_mode", "fail_closed")
            if context_mode == "pass_through":
                context_event_handler = pass_through_context_event_handler
            elif context_mode == "managed":
                summary_persistence = (
                    ContextSummaryPersistenceAdapter(context_database_provider)
                    if callable(context_database_provider)
                    else None
                )
                self._context_summary_persistence = summary_persistence
                if self._message_summary_strategy_enabled and summary_persistence is None:
                    raise ValueError(
                        "Per-message Context summaries require a conversation database provider."
                    )
                self._context_session_store = ManagedContextSessionStore(
                    safety_margin_percent=config.context_safety_margin_percent,
                    history_retention=config.context_history_retention,
                    protected_recent_turns=config.context_protected_recent_turns,
                    summary_persistence=summary_persistence,
                    summary_generator=self._generate_context_summary,
                    tool_summary_generator=self._generate_tool_result_summary,
                    message_summaries_enabled=self._message_summary_strategy_enabled,
                    message_summary_aggregation_enabled=self._message_summary_aggregation_enabled,
                    summarization_enabled=False,
                    active_tool_summarization_enabled=True,
                    summary_progress_callback=self._emit_context_summary_progress,
                )
                context_event_handler = self._handle_managed_context_event
            else:
                context_event_handler = None
        self._context_event_handler = context_event_handler
        self._context_event_executor: ContextEventExecutor | None = None
        self._process: subprocess.Popen | None = None
        self._backend: LlamaCppBackend | None = None
        self._model_state = "unloaded"
        self._quarantined = False
        self._gpu_layers: int | None = None

    @property
    def model_state(self) -> str:
        return self._model_state

    @property
    def is_asleep(self) -> bool:
        return self._model_state == "sleeping"

    @property
    def is_quarantined(self) -> bool:
        return self._quarantined

    @property
    def process(self) -> subprocess.Popen | None:
        """Return the managed subprocess."""
        return self._process

    @property
    def backend(self) -> LlamaCppBackend | None:
        """Return the backend associated with the worker."""
        return self._backend

    @property
    def port(self) -> int | None:
        """Legacy compatibility property; private IPC workers have no port."""
        return None

    @property
    def is_running(self) -> bool:
        """Check whether the subprocess is running."""
        return (
            self._process is not None
            and self._process.poll() is None
        )

    def start(
        self,
        model_path: str | Path,
        gpu_layers: int,
        mmproj_path: str | Path | None = None,
        progress_callback=None,
    ) -> LlamaCppBackend:
        """Start the owned worker and wait for its private ready event."""

        if self.is_running:
            raise WorkerProcessError(
                "An inference worker is already running."
            )

        # A previous process may have exited without being cleared.
        if self._process is not None:
            self.stop()

        self._clear_state()
        self._gpu_layers = int(gpu_layers)

        control_parent = None
        cancel_parent = None
        control_child = None
        cancel_child = None
        try:
            control_parent, control_child = socket.socketpair(
                socket.AF_UNIX,
                socket.SOCK_STREAM,
            )
            cancel_parent, cancel_child = socket.socketpair(
                socket.AF_UNIX,
                socket.SOCK_STREAM,
            )
            backend = LlamaCppBackend(
                self.config,
                ipc_client=WorkerIPCClient(
                    control_parent,
                    control_channel=cancel_parent,
                ),
            )
            self._backend = backend

            command = backend.build_command(
                model_path=model_path,
                gpu_layers=gpu_layers,
                mmproj_path=mmproj_path,
            )
            if getattr(self.config, "debug", False) and "--verbose" not in command:
                command.append("--verbose")

            logger.info(
                "Starting owned llama.cpp worker with private IPC "
                "(model=%s, mmproj=%s)",
                model_path,
                mmproj_path if mmproj_path is not None else "none",
            )

            environment = os.environ.copy()
            environment["VRAMD_CONTROL_FD"] = str(control_child.fileno())
            environment["VRAMD_CANCEL_FD"] = str(cancel_child.fileno())
            environment["VRAMD_MAX_RAM_MB"] = str(self.config.max_ram_mb)
            environment["VRAMD_MEMORY_RESERVE_MB"] = str(
                self.config.memory_reserve_mb
            )
            environment["VRAMD_MAX_VRAM_MB"] = str(self.config.max_vram_mb)
            environment["VRAMD_MINIMUM_FREE_VRAM_MB"] = str(
                self.config.minimum_free_vram_mb
            )

            server_log = None
            llama_console_output = (
                self.config.logging_enabled
                and getattr(self.config, "console_logging", False)
            )
            capture_llama_file = (
                self.config.logging_enabled
                and self.config.file_logging
            )
            try:
                if capture_llama_file:
                    self.config.log_directory.mkdir(
                        parents=True,
                        exist_ok=True,
                    )
                    server_log_path = (
                        self.config.log_directory / "llama-server.log"
                    )
                    server_log = server_log_path.open("ab", buffering=0)
                    server_log.write(
                        (
                            "\n===== llama.cpp worker launch "
                            f"{time.strftime('%Y-%m-%d %H:%M:%S')} =====\n"
                        ).encode("utf-8")
                    )
                    logger.info(
                        "Capturing llama.cpp worker output in %s",
                        server_log_path,
                    )

                self._process = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=(
                        server_log
                        if server_log is not None
                        else (
                            None
                            if llama_console_output
                            else subprocess.DEVNULL
                        )
                    ),
                    stderr=(
                        subprocess.STDOUT
                        if server_log is not None or llama_console_output
                        else subprocess.DEVNULL
                    ),
                    close_fds=True,
                    pass_fds=(control_child.fileno(), cancel_child.fileno()),
                    start_new_session=True,
                    env=environment,
                )
            finally:
                if server_log is not None:
                    server_log.close()
                control_child.close()
                control_child = None
                cancel_child.close()
                cancel_child = None

            self._model_state = "starting"
            if callable(progress_callback):
                progress_callback(
                    "loading_model",
                    "Worker process started; waiting for llama.cpp model readiness.",
                )
            self._wait_until_ready()
            self._context_event_executor = ContextEventExecutor(
                submit_prepared=self.submit_context_prepared,
                submit_decision=self.submit_context_decision,
                handler=self._context_event_handler,
                on_transport_failure=self._handle_context_transport_failure,
            )
            self._context_event_executor.start()
            self._model_state = "awake"

            logger.info(
                "Owned llama.cpp worker ready (PID %s)",
                self._process.pid,
            )

            return backend

        except Exception as exc:
            if control_child is not None:
                control_child.close()
            if cancel_child is not None:
                cancel_child.close()
            if self._backend is None:
                for parent_channel in (control_parent, cancel_parent):
                    if parent_channel is not None:
                        parent_channel.close()
            try:
                self._cleanup_failed_start()

            except WorkerShutdownError as cleanup_error:
                self._model_state = "failed"
                self._quarantined = True
                raise WorkerStartupError(
                    "llama.cpp worker startup failed and process cleanup "
                    f"also failed: {cleanup_error}"
                ) from exc

            if isinstance(exc, WorkerProcessError):
                raise

            raise WorkerStartupError(
                f"Failed to start the owned llama.cpp worker: {exc}"
            ) from exc


    def _generate_context_summary(
        self,
        messages,
        *,
        context_capacity: int,
        max_input_tokens: int,
        max_tokens: int,
        request_tag: int | None = None,
        on_progress=None,
    ):
        """Run bounded summary inference as part of its parent Worker request."""
        backend = self._backend
        if backend is None:
            raise BackendUnavailableError(
                "The selected Worker backend is unavailable for Context summarization."
            )
        return backend.generate_summary(
            messages,
            context_capacity=context_capacity,
            max_input_tokens=max_input_tokens,
            max_tokens=max_tokens,
            request_tag=request_tag,
            on_progress=on_progress,
        )

    def _generate_tool_result_summary(
        self,
        messages,
        *,
        source_material: str,
        context_capacity: int,
        max_input_tokens: int,
        max_tokens: int,
        request_tag: int | None = None,
        on_progress=None,
    ):
        """Use Dedicated IPC for text Tool-result summaries when enabled."""
        backend = self._backend
        if backend is None:
            raise BackendUnavailableError(
                "The selected Worker backend is unavailable for Tool-result summarization."
            )
        if self._dedicated_ipc_enabled and isinstance(source_material, str):
            logger.info(
                "[TOOL_SUMMARY_TRACE] route=dedicated_summary_ipc source_chars=%d",
                len(source_material),
            )
            return backend.generate_summary_message(
                source_material,
                role="user",
                request_tag=request_tag,
                on_progress=on_progress,
            )
        return backend.generate_summary(
            messages,
            context_capacity=context_capacity,
            max_input_tokens=max_input_tokens,
            max_tokens=max_tokens,
            request_tag=request_tag,
            on_progress=on_progress,
        )

    @staticmethod
    def _format_message_summary(artifact) -> str:
        """Serialize validated summary sections into compact persisted text."""
        def compact(value: str) -> str:
            return " ".join(value.split())

        summary = compact(artifact.summary)
        parts = [summary] if summary else []

        def unique_details(values, *, strip_terminal_period=False):
            details = []
            seen = set()
            for value in values:
                detail = compact(value)
                # Semicolon-separated RETAIN details do not need individual
                # terminal periods. Preserve punctuation in OPEN entries.
                if strip_terminal_period and detail.endswith("."):
                    detail = detail[:-1]
                normalized = detail.casefold()
                if not detail or normalized in seen or normalized == summary.casefold():
                    continue
                seen.add(normalized)
                details.append(detail)
            return details

        facts = unique_details(artifact.key_facts, strip_terminal_period=True)
        uncertainties = unique_details(artifact.uncertainties)
        if facts:
            parts.append("RETAIN: " + "; ".join(facts))
        if uncertainties:
            parts.append("OPEN: " + "; ".join(uncertainties))
        return " ".join(parts)

    def _summarize_conversation_message(
        self,
        *,
        message_id: str,
        role: str,
        source_fingerprint: str,
        content,
        max_tokens: int,
        request_tag: int | None,
        on_progress=None,
    ) -> str:
        if role == "assistant" and isinstance(content, Mapping):
            source_content = content.get("text", content.get("partial_text", ""))
        else:
            source_content = content

        if self._dedicated_ipc_enabled and isinstance(source_content, str):
            backend = self._backend
            if backend is None:
                raise BackendUnavailableError(
                    "The selected Worker backend is unavailable for Dedicated IPC summarization."
                )
            progress_stage = (
                "assistant_output_summary" if role == "assistant"
                else "user_message_summary"
            )
            progress_message = (
                "Summarizing assistant response with Dedicated IPC (llama.cpp)."
                if role == "assistant"
                else "Summarizing user message with Dedicated IPC (llama.cpp)."
            )
            logger.info(
                "[SUMMARY_TRACE] dedicated_ipc transport=llama_summary role=%s "
                "message_id=%s source_chars=%d",
                role,
                message_id,
                len(source_content),
            )
            if on_progress is not None:
                on_progress(progress_stage, progress_message)
            result = backend.generate_summary_message(
                source_content,
                request_tag=request_tag,
                role=role,
                on_progress=(
                    lambda _stage, _message: on_progress(
                        progress_stage,
                        progress_message,
                    )
                ) if on_progress is not None else None,
            )
            diagnostics = (
                result.context_diagnostics
                if isinstance(result.context_diagnostics, Mapping)
                else {}
            )
            if diagnostics.get("summary_outcome") == "source_too_short_passthrough":
                return source_content
            source_tokens = result.history_tokens
            generated_tokens = result.summary_tokens
            if (
                isinstance(source_tokens, int)
                and not isinstance(source_tokens, bool)
                and source_tokens >= 0
                and isinstance(generated_tokens, int)
                and not isinstance(generated_tokens, bool)
                and generated_tokens >= 0
            ):
                if generated_tokens > source_tokens:
                    logger.warning(
                        "[SUMMARY_TRACE] dedicated_ipc outcome=source_retained "
                        "role=%s message_id=%s source_tokens=%d generated_tokens=%d "
                        "completion_status=%s error=%s",
                        role,
                        message_id,
                        source_tokens,
                        generated_tokens,
                        diagnostics.get("completion_status", "unknown"),
                        diagnostics.get("error", "exceed_context_size_error"),
                    )
                    return source_content
            else:
                logger.warning(
                    "[SUMMARY_TRACE] dedicated_ipc outcome=source_retained role=%s "
                    "message_id=%s reason=token_metrics_unavailable",
                    role,
                    message_id,
                )
                return source_content
            logger.debug(
                "[SUMMARY_TRACE] dedicated_ipc generated role=%s message_id=%s summary=%r",
                role,
                message_id,
                result.text,
            )
            artifact = validate_summary_output(
                result.text,
                request_id=uuid.uuid4().hex,
                source_type="conversation_message",
                source_identity={
                    "message_id": message_id,
                    "role": role,
                    "source_fingerprint": source_fingerprint,
                },
                purpose="conversation_message",
            )
            if isinstance(result.context_diagnostics, Mapping):
                logger.info(
                    "[SUMMARY_TRACE] dedicated_ipc completed message_id=%s metrics=%s",
                    message_id,
                    json.dumps(dict(result.context_diagnostics), sort_keys=True),
                )
            else:
                logger.info(
                    "[SUMMARY_TRACE] dedicated_ipc completed message_id=%s metrics=unavailable",
                    message_id,
                )
            return self._format_message_summary(artifact)

        if self._dedicated_ipc_enabled and not isinstance(source_content, str):
            logger.info(
                "[SUMMARY_TRACE] dedicated_ipc fallback=normal_chat_completion "
                "message_id=%s reason=non_text_source",
                message_id,
            )

        configured_context = int(getattr(self.config, "context_size", 2048))
        parallel_slots = max(1, int(getattr(self.config, "worker_max_parallel_requests", 1)))
        # llama.cpp divides the configured context across its parallel slots.
        # Summary requests use the same per-slot capacity as ordinary turns.
        capacity = max(1, configured_context // parallel_slots)
        if (
            isinstance(max_tokens, bool)
            or not isinstance(max_tokens, int)
            or max_tokens < 1
        ):
            raise ValueError("Per-message summary generation requires a positive chat max_tokens setting.")
        # A summary is a separate, bounded inference task. Do not reserve the
        # entire parent chat output allowance for it: that allowance may be
        # larger than a single parallel slot. Keep summary output bounded while
        # preserving smaller user-selected limits.
        output_tokens = min(max_tokens, 512, max(1, capacity - 1))
        input_tokens, _safety_margin = usable_input_budget(
            slot_context_capacity=capacity,
            output_token_limit=output_tokens,
            safety_margin_percent=self.config.context_safety_margin_percent,
        )
        if input_tokens < 1:
            raise ValueError("The active slot settings leave no input budget for a message summary.")

        progress_stage = (
            "assistant_output_summary" if role == "assistant"
            else "user_message_summary"
        )

        def generate(messages, **kwargs):
            kwargs["request_tag"] = request_tag
            if on_progress is not None:
                def report_summary_progress(stage, message):
                    # Keep the parent chat status tied to the semantic operation.
                    # The backend's internal preparation/generation sub-stages
                    # must not overwrite whether this is the user or assistant summary.
                    on_progress(
                        progress_stage,
                        "Summarizing assistant response."
                        if role == "assistant"
                        else "Summarizing user message.",
                    )
                kwargs["on_progress"] = report_summary_progress
            return self._generate_context_summary(messages, **kwargs)

        if role == "assistant" and isinstance(content, Mapping):
            source_content = content.get("text", content.get("partial_text", ""))
        else:
            source_content = content
        if isinstance(source_content, str):
            source_material = f"MESSAGE ROLE: {role}\n\n{source_content}"
        elif (
            isinstance(source_content, list)
            and all(
                isinstance(part, Mapping)
                and part.get("type") in {"text", "image_file"}
                for part in source_content
            )
        ):
            source_material = [
                {"type": "text", "text": f"MESSAGE ROLE: {role}\n\nSOURCE MATERIAL:"},
                *copy.deepcopy(source_content),
            ]
        else:
            source_material = (
                f"MESSAGE ROLE: {role}\n\n"
                + json.dumps(source_content, ensure_ascii=False, sort_keys=True, default=str)
            )
        source_parts = (
            source_material
            if isinstance(source_material, list)
            else [{"type": "text", "text": source_material}]
        )
        artifact = ContextSummarizer(generate).summarize_historical(
            source_type="conversation_message",
            source_identity={
                "message_id": message_id,
                "role": role,
                "source_fingerprint": source_fingerprint,
            },
            purpose="conversation_message",
            source_groups=[source_parts],
            context_capacity=capacity,
            max_input_tokens=input_tokens,
            max_output_tokens=output_tokens,
            require_compression=False,
            map_first=False,
            allow_map_reduce=False,
        )
        summary = self._format_message_summary(artifact)
        if isinstance(source_content, str):
            original_message = source_content
        else:
            original_message = json.dumps(
                source_content, ensure_ascii=False, sort_keys=True, default=str
            )
        if len(summary) > len(original_message):
            logger.info(
                "[SUMMARY_TRACE] strategy=3 outcome=source_retained role=%s "
                "message_id=%s source_chars=%d summary_chars=%d",
                role,
                message_id,
                len(original_message),
                len(summary),
            )
            return original_message
        return summary

    @staticmethod
    def _message_summary_source_fallback(content) -> str:
        """Return canonical message text when summary generation is unavailable."""
        if isinstance(content, str):
            return content
        if isinstance(content, Mapping):
            text = content.get("text", content.get("partial_text"))
            if isinstance(text, str):
                return text
        return json.dumps(content, ensure_ascii=False, sort_keys=True, default=str)

    def _prepare_message_summaries(
        self,
        canonical_history_source,
        *,
        selected_source_manifest=None,
        max_tokens: int,
        request_tag: int | None,
        on_progress=None,
    ) -> None:
        """Summarize only the incoming current user message before inference."""
        if not self._message_summary_strategy_enabled:
            return
        persistence = self._context_summary_persistence
        if persistence is None or not isinstance(canonical_history_source, Mapping):
            raise WorkerProcessError(
                "Per-message Context summaries require a pinned persistent conversation."
            )
        manifest = canonical_history_source.get("manifest")
        rows = canonical_history_source.get("messages")
        entries = manifest.get("messages") if isinstance(manifest, Mapping) else None
        if (
            not isinstance(rows, list)
            or not isinstance(entries, list)
        ):
            raise WorkerProcessError("Per-message Context summary source is incomplete.")
        fingerprints = {
            entry.get("message_id"): entry.get("fingerprint")
            for entry in entries
            if isinstance(entry, Mapping)
        }
        selected_entries = (
            selected_source_manifest.get("messages")
            if isinstance(selected_source_manifest, Mapping) else None
        )
        current_user_ids = {
            entry.get("message_id")
            for entry in selected_entries
            if (
                isinstance(entry, Mapping)
                and entry.get("selection_kind") == "current_user"
                and entry.get("role") == "user"
                and isinstance(entry.get("message_id"), str)
            )
        } if isinstance(selected_entries, list) else set()
        if len(current_user_ids) != 1:
            raise WorkerProcessError(
                "Per-message Context summary source must identify exactly one current user message."
            )
        for row in rows:
            if not isinstance(row, Mapping) or row.get("role") != "user":
                continue
            message_id = row.get("id")
            if message_id not in current_user_ids:
                continue
            fingerprint = fingerprints.get(message_id)
            if (
                not isinstance(message_id, str)
                or not isinstance(fingerprint, str)
                or len(fingerprint) != 64
            ):
                raise WorkerProcessError("Per-message Context summary source identity is invalid.")
            try:
                summary = self._summarize_conversation_message(
                    message_id=message_id,
                    role=row["role"],
                    source_fingerprint=fingerprint,
                    content=row.get("content"),
                    max_tokens=max_tokens,
                    request_tag=request_tag,
                    on_progress=on_progress,
                )
            except InferenceCancelledError:
                raise
            except InferenceSummaryOutputLimitError as exc:
                logger.warning(
                    "Per-message summary could not be evaluated for user message %s "
                    "(generated_text=%r metrics=%s); saving the canonical message "
                    "content as its summary fallback.",
                    message_id,
                    exc.generated_text,
                    exc.metrics,
                )
                summary = self._message_summary_source_fallback(row.get("content"))
            except Exception as exc:
                logger.warning(
                    "Per-message summary generation failed for user message %s "
                    "(generation_status=%s acceptance_status=%s diagnostics=%s); "
                    "saving the canonical message content as its summary fallback.",
                    message_id,
                    getattr(exc, "generation_status", "failed"),
                    getattr(exc, "acceptance_status", "not_evaluated"),
                    getattr(exc, "details", None),
                    exc_info=True,
                )
                summary = self._message_summary_source_fallback(row.get("content"))
            if not persistence.publish_message_summary(
                message_id,
                summary,
                expected_source_fingerprint=fingerprint,
            ):
                # Per-message summaries are derived cache entries. A failed
                # cache write must never prevent the canonical message from
                # reaching inference or being persisted with the turn.
                logger.warning(
                    "Could not save per-message summary for message %s; "
                    "continuing with the canonical message.",
                    message_id,
                )

    def _wait_until_ready(self) -> None:
        """Wait for the worker's private IPC ready event."""
        if self._process is None:
            raise WorkerStartupError(
                "Worker process disappeared during startup."
            )
        return_code = self._process.poll()
        if return_code is not None:
            raise WorkerStartupError(
                "llama.cpp worker exited during startup "
                f"(exit code {return_code})."
            )
        if self._backend is None:
            raise WorkerStartupError(
                "Worker backend disappeared during startup."
            )

        try:
            self._backend.wait_until_ready(
                timeout=self.config.worker_startup_timeout_seconds
            )
        except InferenceTimeoutError as exc:
            raise WorkerStartupError(
                "llama.cpp worker IPC readiness handshake timed out."
            ) from exc
        except BackendUnavailableError as exc:
            return_code = self._process.poll()
            if return_code is not None:
                raise WorkerStartupError(
                    "llama.cpp worker exited during startup "
                    f"(exit code {return_code})."
                ) from exc
            raise WorkerStartupError(
                f"llama.cpp worker IPC readiness failed: {exc}"
            ) from exc

        return_code = self._process.poll()
        if return_code is not None:
            raise WorkerStartupError(
                "llama.cpp worker exited immediately after its ready event "
                f"(exit code {return_code})."
            )

    @staticmethod
    def _send_signal(
        process: subprocess.Popen,
        sig: signal.Signals,
    ) -> None:
        """Send a signal to the managed process group."""

        try:
            os.killpg(process.pid, sig)

        except ProcessLookupError:
            pass

        except OSError:
            if process.poll() is None:
                if sig == signal.SIGTERM:
                    process.terminate()
                else:
                    process.kill()

    @staticmethod
    def _process_group_exists(pgid: int) -> bool:
        """Return whether a process group still exists."""

        try:
            os.killpg(pgid, 0)
            return True

        except ProcessLookupError:
            return False

        except PermissionError:
            return True


    @staticmethod
    def _describe_process_group(pgid: int) -> str:
        """Return best-effort Linux /proc diagnostics for a process group.

        This is only called after shutdown has timed out. It deliberately
        records process state and wait channel, not command-line arguments or
        environment variables, which may contain secrets.
        """
        try:
            proc_entries = list(PROC_ROOT.iterdir())
        except OSError as exc:
            return f"process-group diagnostics unavailable: {exc}"

        members = []
        for proc_dir in proc_entries:
            if not proc_dir.name.isdigit():
                continue

            try:
                stat = (proc_dir / "stat").read_text(encoding="utf-8")
                comm_start = stat.find("(")
                comm_end = stat.rfind(")")
                if comm_start < 0 or comm_end <= comm_start:
                    continue

                fields = stat[comm_end + 1:].split()
                # After the closing comm parenthesis: state, ppid, pgrp.
                if len(fields) < 3 or int(fields[2]) != pgid:
                    continue

                try:
                    wait_channel = (proc_dir / "wchan").read_text(
                        encoding="utf-8"
                    ).strip()
                except OSError:
                    wait_channel = "unavailable"

                comm = stat[comm_start + 1:comm_end]
                comm = "_".join(comm.split())[:32] or "unknown"
                wait_channel = "_".join(wait_channel.split())[:80] or "unknown"
                members.append(
                    (int(proc_dir.name), comm, fields[0], wait_channel)
                )
            except (OSError, ValueError, IndexError):
                # Processes can exit while /proc is being inspected.
                continue

        if not members:
            return (
                "no readable process-group members found in /proc "
                "(the group may have exited or access may be restricted)"
            )

        members.sort()
        rendered = [
            f"pid={pid},comm={comm},state={state},wchan={wchan}"
            for pid, comm, state, wchan in members[:12]
        ]
        if len(members) > 12:
            rendered.append(f"...and {len(members) - 12} more")
        return "process-group members: " + "; ".join(rendered)

    @staticmethod
    def _shutdown_failure_detail(process: subprocess.Popen) -> str:
        return (
            f"PID/PGID {process.pid}; "
            f"{WorkerProcess._describe_process_group(process.pid)}"
        )

    @classmethod
    def _wait_for_process_group_exit(
        cls,
        process: subprocess.Popen,
        timeout: float,
    ) -> bool:
        """Wait until the process group and its direct child exit."""

        deadline = time.monotonic() + timeout

        while True:
            # Reap the direct child when it has exited.
            process.poll()

            if not cls._process_group_exists(process.pid):
                return True

            remaining = deadline - time.monotonic()

            if remaining <= 0:
                return False

            time.sleep(min(0.05, remaining))



    def quarantine(self, reason: str) -> None:
        """Mark a worker unusable after an inference failure."""
        self._model_state = "failed"
        self._quarantined = True
        logger.error("llama.cpp worker quarantined: %s", reason)

    def sleep_model(self) -> None:
        """Sleep eligible model weights without stopping the worker."""
        if not self.is_running or self._backend is None:
            raise WorkerProcessError("Cannot sleep a model without a running worker.")
        if self._quarantined:
            raise WorkerProcessError("The worker is quarantined and must be unloaded.")
        if self._model_state == "sleeping":
            return
        if self._model_state != "awake":
            raise WorkerProcessError(f"Cannot sleep worker in state: {self._model_state}.")
        if self._gpu_layers == 0:
            # CPU-only weights already reside in system RAM. Sleeping is a
            # lifecycle state transition; there is no CUDA VMM operation.
            self._model_state = "sleeping"
            logger.info(
                "CPU-only worker marked sleeping; model remains resident in RAM"
            )
            return
        logger.info("Worker sending SLEEP 2.0 command over IPC")
        try:
            self._backend.sleep_model()
        except Exception as exc:
            logger.exception("Worker SLEEP 2.0 request failed")
            self._model_state = "failed"
            self._quarantined = True
            raise WorkerProcessError(
                "Model sleep failed; worker is quarantined until unload."
            ) from exc
        self._model_state = "sleeping"
        logger.info("Worker state changed to sleeping; llama.cpp process retained")

    def wake_model(self) -> None:
        """Wake retained model weights without restarting the worker."""
        if not self.is_running or self._backend is None:
            raise WorkerProcessError("Cannot wake a model without a running worker.")
        if self._quarantined:
            raise WorkerProcessError("The worker is quarantined and must be unloaded.")
        if self._model_state == "awake":
            return
        if self._model_state != "sleeping":
            raise WorkerProcessError(f"Cannot wake worker in state: {self._model_state}.")
        if self._gpu_layers == 0:
            # CPU-only weights never left system RAM; restore the logical state.
            self._model_state = "awake"
            logger.info(
                "CPU-only worker marked awake; retained model reused from RAM"
            )
            return
        logger.info("Worker sending WAKE command over IPC")
        try:
            self._backend.wake_model()
        except Exception as exc:
            logger.exception("Worker WAKE request failed")
            self._model_state = "failed"
            self._quarantined = True
            raise WorkerProcessError(
                "Model wake failed; worker is quarantined until unload."
            ) from exc
        self._model_state = "awake"
        logger.info("Worker state changed to awake; retained llama.cpp process reused")

    def is_ready_for_inference(self) -> bool:
        """Return whether this Worker can safely accept inference right now."""
        process = self._process
        backend = self._backend
        if (
            process is None
            or process.poll() is not None
            or not self.is_running
            or self._quarantined
            or self._model_state != "awake"
            or backend is None
        ):
            return False
        try:
            return bool(backend.is_ready())
        except Exception:
            logger.exception("Could not verify Worker backend readiness")
            return False

    def run_model_turn(self, payload, *, on_event=None, request_tag=None):
        """Wake this model-owning Worker when needed, then dispatch its logical turn."""
        if self.is_running and self.is_asleep:
            self.wake_model()
        backend = self._backend
        if not self.is_ready_for_inference():
            raise WorkerProcessError("Cannot dispatch a model turn to an inactive or unready Worker.")
        dispatch = getattr(backend, "run_model_turn", None)
        if not callable(dispatch):
            raise WorkerProcessError("The Worker backend does not support logical model turns.")
        executor = getattr(self, "_context_event_executor", None)
        if executor is None or not executor.is_running:
            raise WorkerProcessError("The Worker Context event executor is not running.")
        turn_id = payload.get("turn_id") if isinstance(payload, dict) else None
        session_store = getattr(self, "_context_session_store", None)
        canonical_history_source = (
            payload.pop("canonical_history_source", None)
            if isinstance(payload, dict) else None
        )
        # max_tokens is part of this chat request's generation settings,
        # nested in the native model-turn payload, not a global Worker default.
        generation_settings = (
            payload.get("generation") if isinstance(payload, Mapping) else None
        )
        summary_max_tokens = (
            generation_settings.get("max_tokens")
            if isinstance(generation_settings, Mapping) else None
        )

        def report_summary_progress(stage: str, message: str) -> None:
            # Reuse the native turn event channel so progress follows the same
            # request correlation and API stream as the parent chat turn.
            if callable(on_event):
                on_event({
                    "type": "progress",
                    "stage": stage,
                    "message": message,
                })

        if self._message_summary_strategy_enabled and canonical_history_source is not None:
            if session_store is None or not isinstance(turn_id, str):
                raise WorkerProcessError(
                    "Canonical history summary source requires a managed Context Worker session."
                )
            register_source = getattr(
                session_store, "register_canonical_history_source", None
            )
            if not callable(register_source):
                raise WorkerProcessError(
                    "Worker Context session cannot pin canonical history summary source."
                )
            try:
                register_source(turn_id, canonical_history_source)
                manifest = canonical_history_source.get("manifest")
                if not isinstance(manifest, Mapping):
                    raise WorkerProcessError("Canonical history summary source manifest is invalid.")
                self._prepare_message_summaries(
                    canonical_history_source,
                    selected_source_manifest=payload.get("context_source"),
                    max_tokens=summary_max_tokens,
                    request_tag=request_tag,
                    on_progress=report_summary_progress,
                )
            except BaseException:
                session_store.discard_turn(turn_id)
                raise
        self._context_progress_callback = report_summary_progress
        try:
            logger.debug(
    		"[PAYLOAD_TRACE] dispatch payload=%s",
    		json.dumps(payload, ensure_ascii=False, default=str),
	    )

            response = dispatch(
                payload,
                on_event=on_event,
                on_context_event=executor.enqueue,
                request_tag=request_tag,
            )
        except BaseException as exc:
            if session_store is not None and isinstance(turn_id, str):
                error_code = getattr(exc, "code", None)
                context_failure = (
                    isinstance(error_code, str) and error_code.startswith("context_")
                )
                session_snapshot = session_store.get_session(turn_id)
                context_was_validated = (
                    isinstance(session_snapshot, Mapping)
                    and isinstance(session_snapshot.get("last_measurements"), Mapping)
                )
                outcome = (
                    "rejected" if context_failure
                    else "accepted" if context_was_validated
                    else "not_completed"
                )
                diagnostics = session_store.get_diagnostics(
                    turn_id,
                    outcome=outcome,
                    error_code=error_code if context_failure else None,
                    error_details=(
                        getattr(exc, "details", None) if context_failure else None
                    ),
                )
                if diagnostics is None and context_failure:
                    diagnostics = {
                        "mode": "managed",
                        "outcome": "rejected",
                        "error_code": error_code,
                    }
                    error_details = getattr(exc, "details", None)
                    if isinstance(error_details, Mapping):
                        diagnostics["error_details"] = dict(error_details)
                if diagnostics is not None:
                    try:
                        exc.context_diagnostics = diagnostics
                    except Exception:
                        logger.debug("Could not attach Context diagnostics to Worker error.")
            raise
        else:
            if (
                self._message_summary_strategy_enabled
                and isinstance(response, Mapping)
                and response.get("status") == "completed"
                and response.get("finish_reason") not in {"tool_calls", "length"}
            ):
                final_message = response.get("message")
                final_content = (
                    final_message.get("content")
                    if isinstance(final_message, Mapping) else None
                )
                if isinstance(final_content, str) and final_content.strip():
                    try:
                        logger.debug(
                        	"[PAYLOAD_TRACE] assistant summary input request_tag=%s content=%r",
				request_tag,
    				final_content,
			)
			
                        assistant_summary = self._summarize_conversation_message(
                            message_id=f"pending-assistant-{request_tag}",
                            role="assistant",
                            source_fingerprint="0" * 64,
                            content=final_content,
                            max_tokens=summary_max_tokens,
                            request_tag=request_tag,
                            on_progress=report_summary_progress,
                        )
                    except Exception as exc:
                        logger.warning(
                            "Could not create the final assistant message summary "
                            "(summary diagnostics=%s); saving the canonical assistant "
                            "output as its summary fallback.",
                            getattr(exc, "details", None),
                            exc_info=True,
                        )
                        assistant_summary = final_content
                    else:
                        response = dict(response)
                        response["assistant_message_summary"] = assistant_summary
            if (
                session_store is not None
                and isinstance(turn_id, str)
                and isinstance(response, Mapping)
            ):
                diagnostics = session_store.get_diagnostics(
                    turn_id,
                    outcome="accepted",
                )
                if diagnostics is not None:
                    response = dict(response)
                    response["context_diagnostics"] = diagnostics
            return response
        finally:
            # run_model_turn spans the full native logical turn, including
            # every Tool pause/resume. Do not retain candidate state beyond it.
            if isinstance(turn_id, str) and turn_id:
                with self._active_tool_summary_preferences_lock:
                    for key in [
                        key for key in self._active_tool_summary_preferences
                        if key[0] == turn_id
                    ]:
                        self._active_tool_summary_preferences.pop(key, None)
                    for key in [
                        key for key in self._active_tool_event_ids
                        if key[0] == turn_id
                    ]:
                        self._active_tool_event_ids.pop(key, None)
            self._context_progress_callback = None
            if session_store is not None:
                session_store.discard_turn(turn_id)

    def submit_tool_result(self, payload):
        """Deliver a Toolbox outcome to the logical turn running in this Worker."""
        backend = self._backend
        if not self.is_running or backend is None or not backend.is_ready():
            raise WorkerProcessError("Cannot deliver a Tool result to an inactive Worker.")
        submit = getattr(backend, "submit_tool_result", None)
        if not callable(submit):
            raise WorkerProcessError("The Worker backend cannot receive Tool results.")
        native_payload = dict(payload)
        summary_enabled = native_payload.pop("summary_enabled", False)
        tool_event_id = native_payload.pop("tool_event_id", None)
        if type(summary_enabled) is not bool:
            raise ValueError("summary_enabled must be a boolean.")
        if tool_event_id is not None and (
            not isinstance(tool_event_id, str) or not tool_event_id
        ):
            raise ValueError("tool_event_id must be non-empty text when supplied.")
        turn_id = native_payload.get("turn_id")
        tool_call_id = native_payload.get("tool_call_id")
        preference_key = (
            (turn_id, tool_call_id)
            if isinstance(turn_id, str) and turn_id
            and isinstance(tool_call_id, str) and tool_call_id
            else None
        )
        if preference_key is not None:
            with self._active_tool_summary_preferences_lock:
                self._active_tool_summary_preferences[preference_key] = summary_enabled
                if tool_event_id is not None:
                    self._active_tool_event_ids[preference_key] = tool_event_id
        logger.debug(
            "[TOOL_SUMMARY_TRACE] phase=tool_result_handoff turn=%s call=%s event=%s enabled=%s",
            turn_id if isinstance(turn_id, str) else "unavailable",
            tool_call_id if isinstance(tool_call_id, str) else "unavailable",
            tool_event_id or "unavailable",
            summary_enabled,
        )
        try:
            return submit(native_payload)
        except BaseException:
            if preference_key is not None:
                with self._active_tool_summary_preferences_lock:
                    if self._active_tool_summary_preferences.get(preference_key) is summary_enabled:
                        self._active_tool_summary_preferences.pop(preference_key, None)
                    if tool_event_id is not None and self._active_tool_event_ids.get(preference_key) == tool_event_id:
                        self._active_tool_event_ids.pop(preference_key, None)
            raise

    def submit_context_prepared(self, payload):
        """Deliver a prepared Context candidate to the native model turn."""
        backend = self._backend
        if not self.is_running or backend is None or not backend.is_ready():
            raise WorkerProcessError("Cannot reply to Context on an inactive Worker.")
        submit = getattr(backend, "submit_context_prepared", None)
        if not callable(submit):
            raise WorkerProcessError("The Worker backend cannot submit Context preparation replies.")
        return submit(payload)

    def submit_context_decision(self, payload):
        """Deliver a Context validation decision to the native model turn."""
        backend = self._backend
        if not self.is_running or backend is None or not backend.is_ready():
            raise WorkerProcessError("Cannot reply to Context on an inactive Worker.")
        submit = getattr(backend, "submit_context_decision", None)
        if not callable(submit):
            raise WorkerProcessError("The Worker backend cannot submit Context validation replies.")
        return submit(payload)

    def stop(self) -> None:
        """Ask the worker to stop, then verify its entire process group exits."""
        process = self._process
        if process is None:
            self._clear_state()
            return

        logger.info("Stopping owned llama.cpp worker (PID %s)", process.pid)
        context_executor = getattr(self, "_context_event_executor", None)
        if context_executor is not None:
            context_executor.stop_accepting_and_fail_pending()
        backend = self._backend
        term_sent = False
        if backend is not None:
            try:
                if backend.is_ready():
                    backend.shutdown()
            except Exception as exc:
                logger.warning(
                    "Graceful worker IPC shutdown failed; closing the channel: %s",
                    exc,
                )
            finally:
                try:
                    backend.close()
                except Exception as exc:
                    logger.warning(
                        "Could not close worker IPC channel cleanly: %s", exc
                    )

        try:
            if backend is None:
                self._send_signal(process, signal.SIGTERM)
                term_sent = True

            stopped = self._wait_for_process_group_exit(
                process,
                self.config.shutdown_timeout_seconds,
            )

            if not stopped:
                if not term_sent:
                    logger.warning(
                        "Worker did not exit after IPC shutdown; sending SIGTERM."
                    )
                    self._send_signal(process, signal.SIGTERM)
                    term_sent = True
                    stopped = self._wait_for_process_group_exit(
                        process,
                        self.config.shutdown_timeout_seconds,
                    )

            if not stopped:
                if not self.config.force_termination:
                    raise WorkerShutdownError(
                        "llama.cpp worker process group did not stop within "
                        f"the graceful and SIGTERM timeouts; process remains tracked. "
                        f"{self._shutdown_failure_detail(process)}"
                    )

                logger.warning(
                    "Worker SIGTERM timed out; forcing process-group termination."
                )
                self._send_signal(process, signal.SIGKILL)
                stopped = self._wait_for_process_group_exit(
                    process,
                    self.config.shutdown_timeout_seconds,
                )
                if not stopped:
                    raise WorkerShutdownError(
                        "Unable to terminate llama.cpp worker process group "
                        "within the forced-shutdown timeout; process remains "
                        f"tracked. {self._shutdown_failure_detail(process)}"
                    )

            process.wait(timeout=0)
        except WorkerShutdownError:
            raise
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise WorkerShutdownError(
                "Failed to completely stop the llama.cpp worker; "
                "process remains tracked. "
                f"{self._shutdown_failure_detail(process)}"
            ) from exc

        if context_executor is not None:
            context_executor.join()
            self._context_event_executor = None
        logger.info("Owned llama.cpp worker process group stopped.")
        self._clear_state()

    def _cleanup_failed_start(self) -> None:
        """Clean up the entire process group after failed startup."""

        process = self._process

        if self._backend is not None:
            try:
                self._backend.close()
            except Exception:
                logger.debug("Error closing worker IPC channel during failed startup", exc_info=True)

        if process is None:
            self._clear_state()
            return

        logger.warning(
            "Cleaning up failed llama.cpp worker startup (PID %s)",
            process.pid,
        )

        try:
            self._send_signal(process, signal.SIGKILL)

            stopped = self._wait_for_process_group_exit(
                process,
                self.config.shutdown_timeout_seconds,
            )

            if not stopped:
                raise WorkerShutdownError(
                    "Failed to terminate llama.cpp worker process group during "
                    "startup cleanup; process remains tracked. "
                    f"{self._shutdown_failure_detail(process)}"
                )

            process.wait(timeout=0)

        except (subprocess.TimeoutExpired, OSError) as exc:
            logger.exception(
                "Failed to clean up llama.cpp worker process %s.",
                process.pid,
            )

            raise WorkerShutdownError(
                "Failed to clean up llama.cpp worker during startup; "
                "process remains tracked. "
                f"{self._shutdown_failure_detail(process)}"
            ) from exc

        self._clear_state()


    def _emit_context_summary_progress(self, stage: str, message: str) -> None:
        """Forward Context strategy progress through the active logical turn."""
        callback = self._context_progress_callback
        if callable(callback):
            callback(stage, message)

    def _handle_managed_context_event(self, model_turn_request_id, event):
        """Attach trusted per-Tool preferences before Context derives provenance."""
        session_store = self._context_session_store
        if session_store is None:
            raise WorkerProcessError("Managed Context session store is unavailable.")
        prepared_event = copy.deepcopy(dict(event)) if isinstance(event, Mapping) else event
        if isinstance(prepared_event, dict) and prepared_event.get("type") == "context_prepare":
            turn_id = prepared_event.get("turn_id")
            outcomes = prepared_event.get("active_tool_results", [])
            if isinstance(turn_id, str) and isinstance(outcomes, list):
                with self._active_tool_summary_preferences_lock:
                    preferences = {
                        call_id: enabled
                        for (preference_turn_id, call_id), enabled
                        in self._active_tool_summary_preferences.items()
                        if preference_turn_id == turn_id
                    }
                    event_ids = {
                        call_id: event_id
                        for (preference_turn_id, call_id), event_id
                        in self._active_tool_event_ids.items()
                        if preference_turn_id == turn_id
                    }
                enriched_outcomes = []
                for outcome in outcomes:
                    if isinstance(outcome, Mapping):
                        enriched = dict(outcome)
                        call_id = enriched.get("tool_call_id")
                        # Never trust a preference supplied by the native payload.
                        enriched["summary_enabled"] = (
                            preferences.get(call_id, False) is True
                            if isinstance(call_id, str) else False
                        )
                        event_id = (
                            event_ids.get(call_id)
                            if isinstance(call_id, str) else None
                        )
                        if isinstance(event_id, str) and event_id:
                            enriched["tool_event_id"] = event_id
                        else:
                            enriched.pop("tool_event_id", None)
                        enriched_outcomes.append(enriched)
                    else:
                        enriched_outcomes.append(outcome)
                prepared_event["active_tool_results"] = enriched_outcomes
        return session_store.handle_event(model_turn_request_id, prepared_event)

    def _handle_context_transport_failure(self, error: BaseException) -> None:
        """Break the IPC peer connection so native Context waiters cannot strand."""
        logger.error("Context reply transport failed; closing Worker IPC to release native waits: %s", error)
        backend = self._backend
        if backend is not None:
            try:
                backend.close()
            except Exception:
                logger.debug("Error closing Worker IPC after Context transport failure", exc_info=True)

    def _clear_state(self) -> None:
        """Close residual IPC state and clear references after process exit."""
        executor = self._context_event_executor
        if executor is not None:
            executor.stop_accepting_and_fail_pending()
            executor.join()
            self._context_event_executor = None
        if self._backend is not None:
            try:
                self._backend.close()
            except Exception:
                logger.debug("Error closing worker IPC channel", exc_info=True)

        session_store = getattr(self, "_context_session_store", None)
        if session_store is not None:
            session_store.clear()

        self._process = None
        self._backend = None
        self._model_state = "unloaded"
        self._quarantined = False
        self._gpu_layers = None
