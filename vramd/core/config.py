
import json
import math
import os
import tempfile
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "default.toml"
USER_CONFIG_OVERRIDE_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "bettervramd" / "config-overrides.json"


class VRAMdConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Application
    app_name: str = "VRAMd"
    version: str = "0.1.0"
    interface: Literal["cli", "gui"] = "cli"
    log_level: str = "INFO"
    debug: bool = False

    # Paths
    project_root: Path = PROJECT_ROOT
    model_directory: Path = Path.home() / "models-tmp"
    cache_directory: Path = Path.home() / ".cache/vramd"
    log_directory: Path = Path.home() / ".local/share/vramd/logs"
    registry_file: Path = Path.home() / ".local/share/vramd/models.json"
    conversation_database_file: Path = Path.home() / ".local/share/vramd/conversations.sqlite3"
    attachment_directory: Path = Path.home() / ".local/share/vramd/attachments"
    library_directory: Path = Path.home() / ".local/share/vramd/library"
    plugin_data_directory: Path = Path.home() / ".local/share/vramd/plugin-data"
    plugin_workspace_directory: Path = Path.home() / ".local/share/vramd/plugin-workspaces"
    plugin_cgroup_root: Path | None = None
    plugin_runtime_enabled: bool = False
    runtime_directory: Path = Path("/tmp/vramd")
    config_directory: Path = PROJECT_ROOT / "config"
    llama_cpp_directory: Path = Path.home() / "llama.cpp"
    llama_cli: Path = Path.home() / "llama.cpp/build-cuda/bin/llama-cli"
    llama_server: Path = Path.home() / "llama.cpp/build-cuda/bin/llama-server"
    llama_fit_params: Path | None = None

    # GPU
    gpu_enabled: bool = True
    device_index: int = 0
    max_vram_mb: int = Field(default=1800, ge=0)
    monitor_interval_seconds: float = Field(default=1.0, gt=0)
    verify_memory_release: bool = True
    automatic_budget: bool = True
    minimum_free_vram_mb: int = Field(default=512, ge=0)
    allow_gpu_overcommit: bool = False

    # System memory
    max_ram_mb: int = Field(default=4096, ge=512)
    memory_reserve_mb: int = Field(default=2048, ge=512)
    runtime_overhead_reserve_mb: int = Field(default=512, ge=0)
    estimate_safety_multiplier: float = Field(default=1.15, ge=1.0, allow_inf_nan=False)
    warm_cache_enabled: bool = True
    allow_memory_locking: bool = False
    cache_strategy: str = "mmap"

    # Inference
    default_backend: str = "llama.cpp"
    default_mode: str = "hybrid"
    max_workers: int = Field(default=1, ge=1, le=1)
    max_retained_sleeping_workers: int = Field(default=2, ge=0)
    worker_timeout_seconds: int = Field(default=300, ge=1)
    context_size: int = Field(default=2048, ge=512)
    # Chat reasoning is bounded independently from the total generation limit.
    reasoning_budget_tokens: int = Field(default=256, ge=0)
    reasoning_answer_reserve_tokens: int = Field(default=128, ge=1)
    reasoning_transition_reserve_tokens: int = Field(default=8, ge=0)
    default_gpu_layers: int = Field(default=10, ge=0)
    threads: int = Field(default=4, ge=1)
    gpu_offload: str | float = "auto"
    kv_cache_placement: Literal["gpu", "ram"] = "gpu"

    # Native model-turn Context event handling mode.
    context_management_mode: Literal["fail_closed", "pass_through", "managed"] = "fail_closed"
    context_safety_margin_percent: float = Field(default=5.0, ge=0.0, le=100.0, allow_inf_nan=False)
    context_history_retention: Literal["maximum", "protect_recent"] = "maximum"
    context_protected_recent_turns: int = Field(default=0, ge=0, le=1000)
    context_message_summaries_enabled: bool = False
    context_message_summary_aggregation_enabled: bool = False
    context_dedicated_ipc_enabled: bool = Field(
        default=False,
        description=(
            "Use llama.cpp Dedicated IPC for eligible text-only per-message and Tool-result summaries; "
            "when disabled, keep the existing normal chat-completion summary path."
        ),
    )
    
    # Owned llama.cpp worker
    worker_startup_timeout_seconds: int = Field(default=60, ge=1)
    worker_request_timeout_seconds: int = Field(default=300, ge=1)
    worker_max_parallel_requests: int = Field(default=1, ge=1)

    # Worker
    use_separate_process: bool = True
    shutdown_timeout_seconds: int = Field(default=10, ge=1)
    force_termination: bool = True
    restart_on_crash: bool = False
    sleep_before_unload: bool = Field(
        default=False,
        description="Release GPU model weights with SLEEP before stopping an awake worker.",
    )

    # Scheduler
    scheduler_enabled: bool = True
    queue_enabled: bool = True
    max_queue_size: int = Field(default=10, ge=1)
    priority_enabled: bool = False
    scheduler_history_limit: int = Field(default=1000, ge=0)
    scheduler_model_selection_policy: Literal["drain_active", "fair"] = "drain_active"

    # Registry
    registry_enabled: bool = True
    auto_discover: bool = False
    supported_formats: list[str] = Field(default_factory=lambda: ["gguf"])

    # API
    api_enabled: bool = False
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8765, ge=1, le=65535)
    api_authentication: bool = False
    api_api_key_file: Path | None = None

    # Logging
    logging_enabled: bool = True
    file_logging: bool = True
    console_logging: bool = True
    max_log_file_size_mb: int = Field(default=10, ge=1)
    log_backup_count: int = Field(default=3, ge=0)

    @field_validator(
        "project_root", "model_directory", "cache_directory",
        "log_directory", "registry_file", "conversation_database_file", "attachment_directory", "library_directory", "plugin_data_directory", "plugin_workspace_directory", "plugin_cgroup_root", "runtime_directory", "config_directory",
        "llama_cpp_directory", "llama_cli", "llama_server", "llama_fit_params", "api_api_key_file",
        mode="before",
    )
    @classmethod
    def expand_paths(cls, value):
        if value is None:
            return None
        return Path(value).expanduser()

    @field_validator("context_safety_margin_percent", mode="before")
    @classmethod
    def validate_context_safety_margin_percent(cls, value):
        if isinstance(value, bool):
            raise ValueError("context_safety_margin_percent must be a finite number from 0 to 100.")
        return value

    @field_validator("estimate_safety_multiplier", mode="before")
    @classmethod
    def validate_estimate_safety_multiplier(cls, value):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 1.0
        ):
            raise ValueError(
                "estimate_safety_multiplier must be a finite number greater than or equal to 1.0."
            )
        return float(value)

    @field_validator("gpu_offload", mode="before")
    @classmethod
    def validate_gpu_offload(cls, value):
        if isinstance(value, bool):
            raise TypeError("gpu_offload cannot be a boolean.")

        if isinstance(value, str):
            value = value.strip()

            if value in {"auto", "off", "max"}:
                return value

            try:
                value = float(value)
            except ValueError as exc:
                raise ValueError(
                    "gpu_offload must be auto, off, max, or a ratio from 0 to 1."
                ) from exc

        if not isinstance(value, (int, float)) or not 0 <= value <= 1:
            raise ValueError("gpu_offload ratio must be between 0 and 1.")

        return float(value)


TOML_MAPPING = {
    "application": {
        "name": "app_name",
        "version": "version",
        "interface": "interface",
        "log_level": "log_level",
        "debug": "debug",
    },
    "paths": {
        "project_root": "project_root",
        "model_directory": "model_directory",
        "cache_directory": "cache_directory",
        "log_directory": "log_directory",
        "registry_file": "registry_file",
        "conversation_database_file": "conversation_database_file",
        "attachment_directory": "attachment_directory",
        "library_directory": "library_directory",
        "plugin_data_directory": "plugin_data_directory",
        "plugin_workspace_directory": "plugin_workspace_directory",
        "plugin_cgroup_root": "plugin_cgroup_root",
        "runtime_directory": "runtime_directory",
        "config_directory": "config_directory",
        "llama_cpp_directory": "llama_cpp_directory",
        "llama_cli": "llama_cli",
        "llama_server": "llama_server",
        "llama_fit_params": "llama_fit_params",
    },
    "gpu": {
        "enabled": "gpu_enabled",
        "device_index": "device_index",
        "max_vram_mb": "max_vram_mb",
        "monitor_interval_seconds": "monitor_interval_seconds",
        "verify_memory_release": "verify_memory_release",
        "automatic_budget": "automatic_budget",
        "minimum_free_vram_mb": "minimum_free_vram_mb",
        "allow_gpu_overcommit": "allow_gpu_overcommit",
    },
    "memory": {
        "max_ram_mb": "max_ram_mb",
        "reserve_mb": "memory_reserve_mb",
        "runtime_overhead_reserve_mb": "runtime_overhead_reserve_mb",
        "estimate_safety_multiplier": "estimate_safety_multiplier",
        "warm_cache_enabled": "warm_cache_enabled",
        "allow_memory_locking": "allow_memory_locking",
        "cache_strategy": "cache_strategy",
    },
    "inference": {
        "default_backend": "default_backend",
        "default_mode": "default_mode",
        "max_workers": "max_workers",
        "max_retained_sleeping_workers": "max_retained_sleeping_workers",
        "worker_timeout_seconds": "worker_timeout_seconds",
        "context_size": "context_size",
        "reasoning_budget_tokens": "reasoning_budget_tokens",
        "reasoning_answer_reserve_tokens": "reasoning_answer_reserve_tokens",
        "reasoning_transition_reserve_tokens": "reasoning_transition_reserve_tokens",
        "default_gpu_layers": "default_gpu_layers",
        "threads": "threads",
        "gpu_offload": "gpu_offload",
        "kv_cache_placement": "kv_cache_placement",
        "worker_startup_timeout_seconds": "worker_startup_timeout_seconds",
        "worker_request_timeout_seconds": "worker_request_timeout_seconds",
        "worker_max_parallel_requests": "worker_max_parallel_requests",
    },
    "context": {
        "management_mode": "context_management_mode",
        "safety_margin_percent": "context_safety_margin_percent",
        "history_retention": "context_history_retention",
        "protected_recent_turns": "context_protected_recent_turns",
        "message_summaries_enabled": "context_message_summaries_enabled",
        "message_summary_aggregation_enabled": "context_message_summary_aggregation_enabled",
        # Keep loading existing local TOML files written before the rename.
        "summary_strategy4_enabled": "context_dedicated_ipc_enabled",
        "dedicated_ipc_enabled": "context_dedicated_ipc_enabled",
    },
    "worker": {
        "use_separate_process": "use_separate_process",
        "shutdown_timeout_seconds": "shutdown_timeout_seconds",
        "force_termination": "force_termination",
        "restart_on_crash": "restart_on_crash",
        "sleep_before_unload": "sleep_before_unload",
    },
    "scheduler": {
        "enabled": "scheduler_enabled",
        "queue_enabled": "queue_enabled",
        "max_queue_size": "max_queue_size",
        "priority_enabled": "priority_enabled",
        "history_limit": "scheduler_history_limit",
        "model_selection_policy": "scheduler_model_selection_policy",
    },
    "registry": {
        "enabled": "registry_enabled",
        "auto_discover": "auto_discover",
        "supported_formats": "supported_formats",
    },
    "plugins": {
        "runtime_enabled": "plugin_runtime_enabled",
        "data_directory": "plugin_data_directory",
        "workspace_directory": "plugin_workspace_directory",
        "cgroup_root": "plugin_cgroup_root",
    },
    "api": {
        "enabled": "api_enabled",
        "host": "api_host",
        "port": "api_port",
        "authentication": "api_authentication",
        "api_key_file": "api_api_key_file",
    },
    "logging": {
        "enabled": "logging_enabled",
        "file_logging": "file_logging",
        "console_logging": "console_logging",
        "max_file_size_mb": "max_log_file_size_mb",
        "backup_count": "log_backup_count",
    },
}


# Settings that the live Settings form may safely change for the current process.
# Worker launch and resource policy changes remain guarded by VRAMDManager.
CONFIG_RUNTIME_EDITABLE_FIELDS = frozenset({
    "gpu_offload",
    "kv_cache_placement",
    "context_size",
    "reasoning_budget_tokens",
    "reasoning_answer_reserve_tokens",
    "reasoning_transition_reserve_tokens",
    "threads",
    "max_vram_mb",
    "minimum_free_vram_mb",
    "allow_gpu_overcommit",
    "max_ram_mb",
    "memory_reserve_mb",
    "runtime_overhead_reserve_mb",
    "estimate_safety_multiplier",
    "max_retained_sleeping_workers",
    "worker_startup_timeout_seconds",
    "worker_request_timeout_seconds",
    "sleep_before_unload",
})

_CONFIG_INTERNAL_FIELDS = frozenset({"app_name", "version", "project_root"})
# The API key file path is configuration metadata, not the credential itself.
# Its contents are never returned by the API or included in the inventory.
_CONFIG_HIDDEN_FIELDS = frozenset()
_CONFIG_PERSISTENT_FIELDS = frozenset(
    set(VRAMdConfig.model_fields)
    - _CONFIG_INTERNAL_FIELDS
    - _CONFIG_HIDDEN_FIELDS
)


def _read_user_config_overrides(path: Path | None = None) -> dict:
    """Read the private JSON override file without following a symlink."""
    path = Path(path) if path is not None else USER_CONFIG_OVERRIDE_FILE
    try:
        path.lstat()
    except FileNotFoundError:
        return {}
    if path.is_symlink() or not path.is_file():
        raise ValueError("The user configuration override path must be a regular file.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("The user configuration override file is unreadable or invalid.") from exc
    if not isinstance(data, dict):
        raise ValueError("The user configuration override file must contain an object.")
    # Migrate the persisted pre-rename field name in memory. The next settings
    # save writes only the canonical Dedicated IPC field name.
    legacy_key = "context_summary_strategy4_enabled"
    canonical_key = "context_dedicated_ipc_enabled"
    if legacy_key in data:
        legacy_value = data.pop(legacy_key)
        data.setdefault(canonical_key, legacy_value)
    unknown = set(data) - _CONFIG_PERSISTENT_FIELDS
    if unknown:
        raise ValueError("The user configuration override file contains unsupported settings.")
    return data


def _write_user_config_overrides(settings: dict, path: Path) -> None:
    """Atomically replace the private user override file."""
    path = Path(path).expanduser()
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        directory.chmod(0o700)
    except OSError:
        pass
    if path.is_symlink():
        raise ValueError("The user configuration override path cannot be a symbolic link.")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".config-overrides-", suffix=".tmp", dir=directory
    )
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(settings, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, path)
        os.chmod(path, 0o600)
        directory_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def save_user_config_overrides(
    updates: dict,
    path: Path | None = None,
) -> dict:
    """Validate and atomically persist user-selected restart-required settings."""
    if not isinstance(updates, dict) or not updates:
        raise ValueError("At least one persistent configuration setting is required.")
    unknown = set(updates) - _CONFIG_PERSISTENT_FIELDS
    if unknown:
        raise ValueError("Configuration settings cannot be persisted: " + ", ".join(sorted(unknown)))
    path = Path(path) if path is not None else USER_CONFIG_OVERRIDE_FILE
    existing = _read_user_config_overrides(path)
    merged = {**existing, **updates}
    validated = VRAMdConfig.model_validate(merged)
    dumped = validated.model_dump(mode="json")
    serialized = {key: dumped[key] for key in merged}
    _write_user_config_overrides(serialized, path)
    return {"path": str(Path(path).expanduser()), "settings": serialized}


def reset_user_config_overrides(
    fields: list[str],
    path: Path | None = None,
) -> dict:
    """Remove selected user overrides, falling back to the base TOML values."""
    if not isinstance(fields, list) or not fields or any(
        not isinstance(name, str) or not name for name in fields
    ):
        raise ValueError("At least one persistent configuration setting must be selected.")
    unknown = set(fields) - _CONFIG_PERSISTENT_FIELDS
    if unknown:
        raise ValueError("Configuration settings cannot be reset: " + ", ".join(sorted(unknown)))
    path = Path(path) if path is not None else USER_CONFIG_OVERRIDE_FILE
    existing = _read_user_config_overrides(path)
    removed = [name for name in dict.fromkeys(fields) if name in existing]
    remaining = {name: value for name, value in existing.items() if name not in set(fields)}
    expanded_path = Path(path).expanduser()
    if removed:
        if remaining:
            validated = VRAMdConfig.model_validate(remaining)
            dumped = validated.model_dump(mode="json")
            serialized = {key: dumped[key] for key in remaining}
            _write_user_config_overrides(serialized, expanded_path)
            remaining = serialized
        else:
            if expanded_path.is_symlink():
                raise ValueError("The user configuration override path cannot be a symbolic link.")
            try:
                expanded_path.unlink()
            except FileNotFoundError:
                pass
            if expanded_path.parent.exists():
                directory_fd = os.open(expanded_path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
    return {
        "path": str(expanded_path),
        "settings": remaining,
        "reset": removed,
    }


_CONFIG_GROUP_LABELS = {
    "application": "Application",
    "paths": "Paths and storage",
    "gpu": "GPU",
    "memory": "System memory and cache",
    "inference": "Inference",
    "context": "Context Management",
    "worker": "Worker lifecycle",
    "scheduler": "Scheduler and queue",
    "registry": "Model registry",
    "api": "API and security",
    "logging": "Logging",
}


def _config_inventory_json_value(value):
    """Normalize configuration defaults to values supported by JSON responses."""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_config_inventory_json_value(item) for item in value]
    if isinstance(value, dict):
        return {
            str(key): _config_inventory_json_value(item)
            for key, item in value.items()
        }
    return value


def get_config_field_inventory() -> list[dict]:
    """Describe every non-secret config field and its current editability."""
    sections = {
        model_field: section
        for section, entries in TOML_MAPPING.items()
        for model_field in entries.values()
    }
    schema_properties = VRAMdConfig.model_json_schema().get("properties", {})
    constraint_keys = (
        "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
        "minLength", "maxLength", "minItems", "maxItems", "enum", "pattern",
    )
    inventory = []
    persisted_overrides = _read_user_config_overrides()
    for name, field in VRAMdConfig.model_fields.items():
        if name in _CONFIG_HIDDEN_FIELDS:
            continue
        field_schema = schema_properties.get(name, {})
        constraints = {
            key: field_schema[key]
            for key in constraint_keys
            if key in field_schema
        }
        section = sections.get(name, "application")
        editable = name in CONFIG_RUNTIME_EDITABLE_FIELDS
        internal = name in _CONFIG_INTERNAL_FIELDS
        if editable:
            disposition = "session_only"
            description = "Editable in Settings; applies to this running session."
        elif internal:
            disposition = "internal"
            description = "Managed by betterVRAMd and not user-editable."
        else:
            disposition = "restart_required"
            description = "Editable in advanced Settings; save a user override for future launches, or edit the TOML configuration manually."
        if name == "allow_gpu_overcommit":
            description = (
                "When enabled, maximum or automatic GPU placement may exceed "
                "betterVRAMd's effective VRAM budget. Requires enabled GPU "
                "monitoring and detected hardware; RAM and KV/recurrent-state "
                "estimation checks remain active. CUDA allocation may still fail "
                "when physical free VRAM is insufficient."
            )
        if name == "context_management_mode":
            description = (
                "managed applies Worker-owned per-stage context budgeting and oldest-first "
                "request-only compaction; pass_through returns the native candidate unchanged "
                "and accepts validation as a compatibility mode; fail_closed leaves Context "
                "events without a handler. The shipped template defaults to managed now that "
                "P8.5 verification is complete. Changing this mode requires a Worker restart."
            )
        if name == "context_safety_margin_percent":
            description = (
                "Percentage of the effective native per-slot context capacity reserved as "
                "input headroom. It is rounded up to whole model positions and applied after "
                "the request's positive max_tokens output reserve. Changes require a Worker restart."
            )
        if name == "context_history_retention":
            description = (
                "maximum removes the oldest eligible complete canonical exchanges only as "
                "needed to fit. protect_recent additionally makes the configured newest "
                "completed exchanges ineligible for removal. Changes require a Worker restart."
            )
        if name == "context_protected_recent_turns":
            description = (
                "Number of newest completed canonical exchanges protected when history "
                "retention is protect_recent. Ignored by maximum. Changes require a Worker restart."
            )
        if name == "context_message_summaries_enabled":
            description = (
                "When enabled, persist per-message summaries and use available summaries "
                "only for historical chat context. Missing summaries retain their canonical "
                "messages, and the current user message remains complete. Context overflow uses "
                "the normal oldest-first history trimming policy. Disabling restores the "
                "full-history context path. Changes require a Worker restart."
            )
        if name == "context_dedicated_ipc_enabled":
            description = (
                "When enabled, eligible text-only per-message and Tool-result summaries use "
                "llama.cpp's Dedicated IPC command instead of the normal chat-completion "
                "summary path. Requires per-message Context summaries to be enabled and a "
                "Worker restart. When disabled, the existing chat-completion summary path "
                "remains unchanged."
            )
        if name == "api_api_key_file":
            description = (
                "Path to a local file containing the API bearer token. Only this path is "
                "shown; token contents are never returned or rendered. Leave blank to clear "
                "the path. Keep the token file readable only by the application user."
            )
        default = (
            field_schema["default"]
            if "default" in field_schema
            else field.get_default(call_default_factory=True)
        )

        inventory.append({
            "name": name,
            "label": name.replace("_", " ").title(),
            "group": _CONFIG_GROUP_LABELS.get(section, section.title()),
            "editable": editable,
            "persisted": name in persisted_overrides,
            "persisted_value": (
                _config_inventory_json_value(persisted_overrides[name])
                if name in persisted_overrides else None
            ),
            "disposition": disposition,
            "description": description,
            "default": _config_inventory_json_value(default),
            "constraints": constraints,
            "type": getattr(field.annotation, "__name__", str(field.annotation)),
        })
    return inventory


def load_config(
    config_path: Path = DEFAULT_CONFIG, *, include_user_overrides: bool = True
) -> VRAMdConfig:
    """Load TOML, user overrides, then VRAMD_* environment overrides."""

    with config_path.open("rb") as file:
        toml_data = tomllib.load(file)

    values = {}

    for section, fields in TOML_MAPPING.items():
        section_data = toml_data.get(section, {})
        for toml_key, model_key in fields.items():
            if toml_key in section_data:
                values[model_key] = section_data[toml_key]

    # Persistent user overrides take precedence over the shipped/local TOML.
    if include_user_overrides and Path(config_path).resolve() == DEFAULT_CONFIG.resolve():
        values.update(_read_user_config_overrides())

    # Preserve the old environment-variable spelling for existing launch scripts.
    legacy_env_name = "VRAMD_CONTEXT_SUMMARY_STRATEGY4_ENABLED"
    canonical_env_name = "VRAMD_CONTEXT_DEDICATED_IPC_ENABLED"
    if legacy_env_name in os.environ and canonical_env_name not in os.environ:
        values["context_dedicated_ipc_enabled"] = os.environ[legacy_env_name]

    # Environment variables take precedence over TOML and user overrides.
    for field_name in VRAMdConfig.model_fields:
        env_name = f"VRAMD_{field_name.upper()}"
        if env_name in os.environ:
            values[field_name] = os.environ[env_name]

    return VRAMdConfig.model_validate(values)
