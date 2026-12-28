# Configuration reference

This document describes the committed defaults in `config/default.toml` and the corresponding `VRAMdConfig` fields in `vramd/core/config.py`.

The TOML file is the default configuration source. Environment variables override TOML values. Runtime session configuration updates are a separate mechanism: they are allowlisted, validated, require an idle lifecycle, and are not written back to the TOML file.

## Configuration loading

- Default file: `config/default.toml`.
- Path values are expanded with `Path.expanduser()`.
- Unknown TOML keys are ignored by the current Pydantic configuration model.
- Environment variables are applied after TOML and therefore take precedence.
- Environment variable names are generated from the Python field name: `VRAMD_<FIELD_NAME_IN_UPPERCASE>`. This uses the Python field name, not necessarily the TOML key.

Examples:

~~~bash
VRAMD_MAX_VRAM_MB=2500
VRAMD_MEMORY_RESERVE_MB=3072
VRAMD_API_ENABLED=true
VRAMD_GPU_OFFLOAD=0.5
~~~

## Application and paths

| TOML key | Python field | Committed default | Meaning |
| --- | --- | --- | --- |
| `application.name` | `app_name` | `betterVRAMd` | Application name. |
| `application.version` | `version` | `0.1.0` | Application version. |
| `application.interface` | `interface` | `cli` | `cli` or `gui`. |
| `application.log_level` | `log_level` | `INFO` | Logging level. |
| `application.debug` | `debug` | `false` | Enables debug behavior/logging. |
| `paths.project_root` | `project_root` | `~/projects/betterVRAMd` | Application checkout. |
| `paths.model_directory` | `model_directory` | `~/models-tmp` | Default model discovery/registration directory. |
| `paths.cache_directory` | `cache_directory` | `~/.cache/vramd` | Application cache directory. |
| `paths.log_directory` | `log_directory` | `~/.local/share/vramd/logs` | Application and worker logs. |
| `paths.registry_file` | `registry_file` | `~/.local/share/vramd/models.json` | Persistent model registry. |
| `paths.conversation_database_file` | `conversation_database_file` | `~/.local/share/vramd/conversations.sqlite3` | SQLite database for persistent chat conversations and messages. |
| `paths.attachment_directory` | `attachment_directory` | `~/.local/share/vramd/attachments` | Managed image attachment files; outside the source checkout. |
| `paths.runtime_directory` | `runtime_directory` | `/tmp/vramd` | Runtime files. |
| `paths.config_directory` | `config_directory` | `~/projects/betterVRAMd/config` | Configuration directory. |
| `paths.llama_cpp_directory` | `llama_cpp_directory` | `~/llama.cpp` | Custom llama.cpp checkout. |
| `paths.llama_cli` | `llama_cli` | `~/llama.cpp/build-cuda/bin/llama-cli` | Optional CLI executable path. |
| `paths.llama_server` | `llama_server` | `~/llama.cpp/build-cuda/bin/llama-server` | Managed worker executable. |
| Optional `paths.llama_fit_params` | `llama_fit_params` | unset | Optional estimate-only helper executable. |

## GPU and system memory

| TOML key | Python field | Committed default | Meaning |
| --- | --- | --- | --- |
| `gpu.enabled` | `gpu_enabled` | `true` | Enables GPU monitoring/use. |
| `gpu.device_index` | `device_index` | `0` | Selected CUDA/NVML device index. |
| `gpu.max_vram_mb` | `max_vram_mb` | `1800` | Configured maximum managed VRAM budget. |
| `gpu.monitor_interval_seconds` | `monitor_interval_seconds` | `1` | GPU monitoring interval. |
| `gpu.verify_memory_release` | `verify_memory_release` | `true` | Enables post-release memory verification where available. |
| `gpu.automatic_budget` | `automatic_budget` | `true` | Calculates available budget from current measurements and limits. |
| `gpu.minimum_free_vram_mb` | `minimum_free_vram_mb` | `512` | Minimum free VRAM reserve. |
| `memory.max_ram_mb` | `max_ram_mb` | `4096` | Maximum managed RAM budget. |
| `memory.reserve_mb` | `memory_reserve_mb` | `2048` | Host RAM reserve that should remain available. |
| `memory.runtime_overhead_reserve_mb` | `runtime_overhead_reserve_mb` | `512` | User-selected headroom subtracted from both RAM and VRAM budgets. It is not a measurement of actual runtime allocations. |
| `memory.estimate_safety_multiplier` | `estimate_safety_multiplier` | `1.15` | Multiplies betterVRAMd's own estimated weights, KV, recurrent state and auxiliary memory. 1.15 adds 15%; 1.0 disables this estimate margin. It does not account for runtime buffers/graph workspace. |
| `memory.warm_cache_enabled` | `warm_cache_enabled` | `true` | Allows optional model-file page warming where implemented. It does not guarantee residency. |
| `memory.allow_memory_locking` | `allow_memory_locking` | `false` | Memory locking remains disabled by default. |
| `memory.cache_strategy` | `cache_strategy` | `mmap` | Model-file mapping strategy. Current default is read-only mmap. |

The current VRAM admission budget is calculated as max(0, min(max_vram_mb, currently_free_vram_mb - minimum_free_vram_mb) - runtime_overhead_reserve_mb). Both minimum_free_vram_mb and runtime_overhead_reserve_mb are user-selected policy reserves; set either to zero to remove that reserve. A high max_vram_mb removes the configured cap as a practical limit, but does not override physical free memory, device/driver/allocator constraints, model placement requirements, or actual runtime allocations. The same runtime-overhead reserve is also subtracted from the RAM budget. When a requested GPU placement exceeds the available estimate budget, the selector reports the estimated RAM/VRAM requirement and the corresponding effective budget; automatic CPU fallback includes the highest attempted GPU placement's rejection reason where measurable.

The estimate safety multiplier applies to betterVRAMd's own model-memory estimates used by placement admission. A value of 1.0 adds no estimate margin; lowering the multiplier does not make the estimate a runtime measurement and does not remove real computation buffers, graph/workspace allocations or other runtime overhead. The supplementary llama-fit-params output remains a separate estimate.

The RAM budget is not a promise that Linux will retain file-backed pages. The application owns its mmap handles; the operating system owns page-cache residency and reclaim decisions.

## Inference and retained workers

| TOML key | Python field | Committed default | Meaning |
| --- | --- | --- | --- |
| `inference.default_backend` | `default_backend` | `llama.cpp` | Selected inference backend. |
| `inference.default_mode` | `default_mode` | `hybrid` | Default placement mode. |
| `inference.max_workers` | `max_workers` | `1` | Hard constrained to one active inference worker. |
| `inference.max_retained_sleeping_workers` | `max_retained_sleeping_workers` | `2` | Maximum confirmed sleeping workers retained in the pool; excess sleepers are evicted LRU. |
| `inference.worker_timeout_seconds` | `worker_timeout_seconds` | `300` | General inference worker timeout. |
| `inference.context_size` | `context_size` | `2048` | Default context size used for estimation/launch. |
| `inference.default_gpu_layers` | `default_gpu_layers` | `10` | Legacy/default layer value; the current selector can derive placement from `gpu_offload`. |
| `inference.threads` | `threads` | `4` | CPU thread setting. |
| `inference.gpu_offload` | `gpu_offload` | `auto` | Accepts `auto`, `off`, `max`, or a numeric ratio from 0.0 to 1.0. |
| `inference.kv_cache_placement` | `kv_cache_placement` | `gpu` | `gpu` enables KV-cache offload alongside GPU-resident model layers; `ram` disables KV-cache GPU offload and keeps the cache in system RAM. Independent of model-weight placement. |
| `inference.worker_startup_timeout_seconds` | `worker_startup_timeout_seconds` | `60` | Private IPC ready-event timeout. |
| `inference.worker_request_timeout_seconds` | `worker_request_timeout_seconds` | `300` | Worker command/inference request timeout. |
| `inference.worker_max_parallel_requests` | `worker_max_parallel_requests` | `1` | Worker command/inference parallelism setting; the current private IPC command channel is single-flight. |

The one-active-worker limit and retained-sleeping-worker limit are different controls. The latter does not authorize concurrent inference.

The KV-cache placement setting is independent of `gpu_offload`: `gpu` preserves the existing `--kv-offload` behavior, while `ram` selects llama.cpp `--no-kv-offload`. GPU offload follows GPU-resident model layers; CPU-only models therefore keep their KV cache in system RAM even when the policy is `gpu`. Changing this setting does not move model weights. Settings exposes it as a global model default, Models → Manage → Advanced can override it for one load, and Auto-Init saves an explicit per-model choice alongside the other startup options. A blank per-model value inherits the current global default. Resource preflight reports the resulting KV-cache RAM/VRAM split.


## Context message summaries and aggregation

| TOML key | Python field | Committed default | Meaning |
| --- | --- | --- | --- |
| `context.message_summaries_enabled` | `context_message_summaries_enabled` | `false` | Enables Strategy 1, per-message summary generation, persistence and historical reuse. Requires managed Context mode and a Worker restart. |
| `context.message_summary_aggregation_enabled` | `context_message_summary_aggregation_enabled` | `false` | Enables Strategy 3, deterministic aggregation of available per-message summaries into one historical inference-context message. Requires Strategy 1 and a Worker restart. |
| `context.dedicated_ipc_enabled` | `context_dedicated_ipc_enabled` | `false` | Selects Dedicated IPC for eligible text-only per-message and Tool-result summaries. When false, the existing normal chat-completion summary path remains active. Requires Strategy 1 and a Worker restart. |

Dedicated IPC is an opt-in generation-path switch, not a replacement for Strategy 1 or Strategy 3. When enabled, eligible text-only per-message and Tool-result summaries send their original source text as the sole `message` field to the dedicated llama.cpp `summary` IPC command. The returned plain text is adapted into the existing `CONTEXT` summary artifact before validation and persistence. The application does not send its chat-summary prompt, conversation history, or generation settings to this command. Multimodal messages continue through the existing chat-completion summary path because the dedicated command accepts one text message. When disabled (the default), summaries keep using the existing normal chat-completion path.

Strategy 1 creates and stores a summary for the incoming user message before inference and for the final assistant response after inference. On later turns, valid saved summaries are loaded for eligible historical user/assistant messages. A missing or unusable summary does not trigger historical backfill. With Strategy 3 disabled, the canonical historical message remains available to the ordinary inference-context path; with Strategy 3 enabled, the aggregate records the gap as `No summary available.` in CONTEXT. The latest user message is always kept in full and separate. If an optional summary attempt fails or exceeds its own bounded budget, no summary is stored and inference continues using the selected strategy's missing-summary behavior. Summaries are derived records tied to their source-message fingerprint; canonical conversation messages are never rewritten.

When Strategy 3 is enabled alongside Strategy 1, the Worker does not send each historical summary as a separate message. It deterministically combines their existing `CONTEXT`, `RETAIN`, and `OPEN` sections into one compact history-context message. This operation makes no model call and does not rewrite or persist a new summary. Each section is aggregated independently and uses short chronological references (`#1`, `#2`, ...). Every represented historical message gets a `CONTEXT` entry; if its summary is unavailable, that entry says `No summary available.` Missing `RETAIN` or `OPEN` details produce no placeholder entries. The latest user message remains original and separate.

If the aggregated candidate still exceeds the usable context budget, Strategy 0 (`history-trim-oldest-retry`) removes the oldest represented historical message from the aggregate and asks the native path to measure the revised candidate again. This changes only the inference representation. Canonical history and individually persisted summaries remain intact.


## Worker process

| TOML key | Python field | Committed default | Meaning |
| --- | --- | --- | --- |
| `worker.use_separate_process` | `use_separate_process` | `true` | Use an owned worker process. |
| `worker.shutdown_timeout_seconds` | `shutdown_timeout_seconds` | `10` | Timeout for each shutdown stage. |
| `worker.force_termination` | `force_termination` | `true` | Permit process-group SIGKILL escalation after graceful and SIGTERM timeouts. |
| `worker.restart_on_crash` | `restart_on_crash` | `false` | Crash restart policy; disabled by default. |

The worker receives the configured RAM/VRAM limits and reserves through its environment at startup. See [worker IPC](worker-ipc.md) for process and protocol ownership.

## Scheduler and model registry

| TOML key | Python field | Committed default | Meaning |
| --- | --- | --- | --- |
| `scheduler.enabled` | `scheduler_enabled` | `true` | Enables scheduler tracking/coordination. |
| `scheduler.queue_enabled` | `queue_enabled` | `true` | Enables queued requests. |
| `scheduler.max_queue_size` | `max_queue_size` | `10` | Maximum queued requests. |
| `scheduler.priority_enabled` | `priority_enabled` | `false` | Enables request priorities. |
| `scheduler.history_limit` | `scheduler_history_limit` | `1000` | Maximum retained request-history entries. |
| `scheduler.model_selection_policy` | `scheduler_model_selection_policy` | `drain_active` | `drain_active` keeps filling the active model's parallel capacity until its queued work is exhausted; `fair` rotates to another waiting model after the current parallel batch drains. |
| `registry.enabled` | `registry_enabled` | `true` | Enables persistent model registration. |
| `registry.auto_discover` | `auto_discover` | `false` | Automatic discovery; disabled by default. |
| `registry.supported_formats` | `supported_formats` | `["gguf"]` | Accepted model formats. |

Registration is metadata/persistence only. It does not load a model or reserve VRAM.

The model-selection policy is read when the scheduler is created, so change it in `config/default.toml` (or set `VRAMD_SCHEDULER_MODEL_SELECTION_POLICY`) and restart betterVRAMd to apply it.

## Application HTTP API

| TOML key | Python field | Committed default | Meaning |
| --- | --- | --- | --- |
| `api.enabled` | `api_enabled` | `false` | Optional public application API; opt-in in the committed default. |
| `api.host` | `api_host` | `127.0.0.1` | Bind address. |
| `api.port` | `api_port` | `8765` | Bind port. |
| `api.authentication` | `api_authentication` | `false` | Enables bearer authentication when configured. |
| Optional `api.api_key_file` | `api_api_key_file` | unset | Path to bearer token file. |

This API is the application-facing interface and is distinct from the private worker IPC channel. The managed llama.cpp worker does not need a TCP listener.

## Logging

| TOML key | Python field | Committed default | Meaning |
| --- | --- | --- | --- |
| `logging.enabled` | `logging_enabled` | `true` | Enables application logging. |
| `logging.file_logging` | `file_logging` | `true` | Writes application/worker logs to files. |
| `logging.console_logging` | `console_logging` | `true` | Writes logs to the console. |
| `logging.max_file_size_mb` | `max_log_file_size_mb` | `10` | Maximum log file size before rotation. |
| `logging.backup_count` | `log_backup_count` | `3` | Number of rotated backups retained. |

## Runtime session configuration

The application also supports allowlisted runtime configuration changes through its manager/API and CLI surfaces.

- CLI `config show` and `config list` read the active manager's configuration when invoked inside `vramd shell`.
- CLI `config set KEY VALUE` applies a session-only change through the existing shell manager; it must not start a second temporary manager. Standalone invocation creates one manager for the operation and stops it afterward.
- CLI `config set KEY VALUE --persist` writes a user override for future launches and does not need to start a runtime manager. `config save` persists selected current-session values; `config reset` removes selected saved overrides.
- Changes are validated against the same configuration model.
- Session changes are rejected while a model/worker is active or retained, or while queued/running requests make the change unsafe. This includes sleeping retained workers: worker launch settings cannot be changed underneath an existing worker.
- Session changes are not persisted to `config/default.toml`.
- A restart reloads the TOML file, private user-level JSON overrides, and environment overrides in that precedence order (environment variables take final precedence).
- Settings exposes a schema-driven advanced editor for every non-secret, non-internal configuration field. It shows the current value, schema default, available constraints/options, and whether the field is session-editable or restart-required.
- **Save override** validates one field against the same Pydantic configuration model and atomically stores it in the private user override file. **Reset override** removes only that field's saved override. Both actions affect future launches, not the current runtime.
- Internal identity fields and the project root remain read-only. The API key-file path is editable as ordinary path metadata; token contents are never returned, displayed, or stored in the user override file. Leave the path blank to clear it. The bearer-token input in the dashboard remains memory-only.
- The regular Apply form remains limited to the explicit runtime-editable allowlist and is rejected unless the manager lifecycle is idle.

Do not document a runtime setting as persistent unless the persistence implementation explicitly changes.


### CLI routing and worker-specific overrides

The interactive shell owns one long-lived manager. Session commands must receive that manager rather than create a separate application instance. A previous routing defect caused `config set` to start and stop a temporary manager inside the shell, leaving the shell's active configuration unchanged. The routing has been corrected in the `vmm-sleep-wake` branch; its focused regression tests are authored but not yet run.

Per-load options such as `model load --context 6144` configure the worker launch and do not necessarily change the manager's global `context_size` value. Consequently, `config show --json` may report the configured default (for example, 2,048) while a retained worker was launched with a per-model override (for example, 6,144). These values describe different scopes. Calibration and diagnostics must inspect the worker's effective launch settings rather than infer them from the manager-global configuration.


## Tools and plugin catalog

The declarative plugin catalog is stored separately from the main TOML
configuration at `~/.config/bettervramd/plugins.json`, respecting
`XDG_CONFIG_HOME`. betterVRAMd writes the catalog atomically and applies
owner-only permissions to the file. The catalog contains user-created
integration descriptors and their requested/granted permission identifiers;
entries are disabled by default.

This is catalog/configuration state only. Enabling an entry or granting a
permission does not install code, connect to a service, or make execution
available. The current API explicitly reports `execution_available: false`.
There is no plugin credential store or execution runtime in this phase.

## Conversation persistence

Conversation database implementation lives in `vramd/db/`; the database file is runtime data, not source-controlled application state. The default is `~/.local/share/vramd/conversations.sqlite3`, configurable through `paths.conversation_database_file` or `VRAMD_CONVERSATION_DATABASE_FILE`.

The database is independent of scheduler request history. Conversation IDs and ordered message history remain durable across application restarts and scheduler pruning. Request IDs are optional message metadata, not conversation identity. The versioned SQLite schema uses transactions, foreign keys, WAL journaling, idempotent client message IDs, and conversation-scoped attachment metadata. Schema version 2 migrates the original conversation/message schema without discarding data.

Managed image bytes are stored under `paths.attachment_directory`, defaulting to `~/.local/share/vramd/attachments`, configurable through `VRAMD_ATTACHMENT_DIRECTORY`. The store accepts already validated JPEG, PNG and WebP image inputs within the existing 8 MiB per-image limit. It generates opaque filenames, writes files atomically with private permissions, records SHA-256 integrity metadata, and returns JSON-safe attachment references. Message insertion validates that every reference belongs to the same conversation. Use the attachment store's conversation-deletion operation to remove both metadata and files; deleting a conversation directly through the database only cascades metadata and is not the file-cleanup API.

Conversation API and WebUI integration are implemented: conversation CRUD, persistent text and image turns, managed attachment transport, startup reconciliation, browser history restoration, rename and deletion are available. Text streaming and non-streaming image turns retain their respective inference paths. Browser end-to-end acceptance remains a separate validation requirement; implementation status must not be interpreted as browser acceptance.

The separate local Library uses `paths.library_directory`, defaulting to `~/.local/share/vramd/library`. It stores TXT, Markdown and PDF files up to 10 MiB each with private permissions, generated storage keys, metadata and SHA-256 verification. The browser supports upload, paginated listing, text preview, download and deletion. Users can explicitly attach TXT/Markdown files to chat; each request is limited to four documents and 128 KiB combined. The API verifies Library metadata and stores a verified UTF-8 snapshot with the conversation, so later deletion of the Library source does not break saved history. PDF extraction, indexing, embeddings and automatic retrieval are not implemented. See the Library section in `ROADMAP.md` for current validation status.
