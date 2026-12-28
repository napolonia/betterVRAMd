"""Maintain persistent metadata for registered local GGUF models."""

import json
import os
import re
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class ModelInfo:
    name: str
    path: Path
    size_bytes: int
    format: str
    registered_at: float
    mmproj_path: Path | None = None
    chat_capabilities: dict[str, bool] | None = None
    multimodal_calibration: dict | None = None
    startup_initialize: bool = False
    startup_initialization_options: dict | None = None

    @property
    def size_mb(self) -> float:
        return round(self.size_bytes / (1024 ** 2), 2)


class ModelRegistry:
    """Maintain model registrations independently of model residency."""

    MANIFEST_VERSION = 1

    def __init__(
        self,
        model_directory: Path,
        registry_file: Path | None = None,
    ):
        self.model_directory = model_directory.expanduser()
        self.registry_file = (
            registry_file.expanduser() if registry_file is not None else None
        )
        self.models: dict[str, ModelInfo] = {}
        self.inspections: dict[str, dict | None] = {}
        self.default_model: str | None = None
        self._load()

    def _load(self) -> None:
        """Restore registrations without opening or mapping model weights."""
        if self.registry_file is None or not self.registry_file.exists():
            return

        try:
            payload = json.loads(self.registry_file.read_text(encoding="utf-8"))
            if (
                not isinstance(payload, dict)
                or payload.get("version") != self.MANIFEST_VERSION
                or not isinstance(payload.get("models"), list)
            ):
                raise ValueError("unsupported registry manifest format")

            restored: dict[str, ModelInfo] = {}
            restored_inspections: dict[str, dict | None] = {}
            for entry in payload["models"]:
                if not isinstance(entry, dict):
                    raise ValueError("model registry entries must be objects")

                name = entry["name"]
                path = Path(entry["path"]).expanduser()
                size_bytes = entry["size_bytes"]
                model_format = entry["format"]
                registered_at = entry["registered_at"]
                mmproj_value = entry.get("mmproj_path")
                chat_capabilities = entry.get("chat_capabilities")
                multimodal_calibration = entry.get("multimodal_calibration")
                startup_initialize = entry.get("startup_initialize", False)
                startup_options = entry.get("startup_initialization_options", {})
                inspection = entry.get("inspection")
                if type(startup_initialize) is not bool:
                    raise ValueError("invalid startup initialization preference")
                if not isinstance(startup_options, dict) or set(startup_options) - {
                    "gpu", "context_size", "parallel_requests", "kv_cache_placement"
                }:
                    raise ValueError("invalid startup initialization options")
                gpu_option = startup_options.get("gpu")
                if gpu_option is not None and not (
                    isinstance(gpu_option, str) and gpu_option in {"auto", "off", "max"}
                    or isinstance(gpu_option, (int, float))
                    and not isinstance(gpu_option, bool)
                    and 0 <= gpu_option <= 1
                ):
                    raise ValueError("invalid startup GPU option")
                context_option = startup_options.get("context_size")
                if context_option is not None and (
                    isinstance(context_option, bool)
                    or not isinstance(context_option, int)
                    or context_option < 512
                ):
                    raise ValueError("invalid startup context-size option")
                parallel_option = startup_options.get("parallel_requests")
                if parallel_option is not None and (
                    isinstance(parallel_option, bool)
                    or not isinstance(parallel_option, int)
                    or parallel_option < 1
                ):
                    raise ValueError("invalid startup parallel-requests option")
                kv_cache_option = startup_options.get("kv_cache_placement")
                if kv_cache_option is not None and (
                    not isinstance(kv_cache_option, str)
                    or kv_cache_option not in {"gpu", "ram"}
                ):
                    raise ValueError("invalid startup KV-cache placement option")
                if multimodal_calibration is not None:
                    if not isinstance(multimodal_calibration, dict):
                        raise ValueError("invalid multimodal calibration record")
                    if multimodal_calibration.get("status") not in {"pending", "calibrating", "active", "stale", "failed"}:
                        raise ValueError("invalid multimodal calibration status")
                    if (
                        multimodal_calibration.get("status") == "active"
                        and not isinstance(multimodal_calibration.get("profile"), dict)
                    ):
                        raise ValueError("active multimodal calibration requires a profile")
                    if mmproj_value is None and multimodal_calibration.get("status") != "stale":
                        raise ValueError("non-stale multimodal calibration requires a registered projector")
                if inspection is not None and not isinstance(inspection, dict):
                    raise ValueError("invalid model inspection record")
                if chat_capabilities is not None:
                    allowed_capabilities = {
                        "supports_reasoning_channel",
                        "supports_thinking_toggle",
                        "supports_reasoning_budget",
                    }
                    if (
                        not isinstance(chat_capabilities, dict)
                        or set(chat_capabilities) - allowed_capabilities
                        or any(type(value) is not bool for value in chat_capabilities.values())
                    ):
                        raise ValueError("invalid model chat capabilities")
                    chat_capabilities = {
                        key: chat_capabilities.get(key, False)
                        for key in allowed_capabilities
                    }
                    if (
                        chat_capabilities["supports_thinking_toggle"]
                        and not chat_capabilities["supports_reasoning_channel"]
                    ):
                        raise ValueError("thinking toggle requires a reasoning channel")
                    if (
                        chat_capabilities["supports_reasoning_budget"]
                        and not chat_capabilities["supports_reasoning_channel"]
                    ):
                        raise ValueError("reasoning budget requires a reasoning channel")

                if (
                    not isinstance(name, str)
                    or not name
                    or not isinstance(size_bytes, int)
                    or isinstance(size_bytes, bool)
                    or size_bytes < 0
                    or model_format != "gguf"
                    or not isinstance(registered_at, (int, float))
                ):
                    raise ValueError("invalid model registry entry")
                if name in restored:
                    raise ValueError(f"duplicate registered model: {name}")

                restored[name] = ModelInfo(
                    name=name,
                    path=path,
                    size_bytes=size_bytes,
                    format=model_format,
                    registered_at=float(registered_at),
                    mmproj_path=(
                        Path(mmproj_value).expanduser()
                        if mmproj_value is not None
                        else None
                    ),
                    chat_capabilities=chat_capabilities,
                    multimodal_calibration=multimodal_calibration,
                    startup_initialize=startup_initialize,
                    startup_initialization_options=dict(startup_options),
                )
                restored_inspections[name] = inspection
            default_model = payload.get("default_model")
            if "default_model" not in payload and restored:
                # Backward compatibility: older manifests had no default field.
                default_model = next(iter(restored))
            if default_model is not None and default_model not in restored:
                raise ValueError(
                    f"default model is not registered: {default_model}"
                )
            self.models = restored
            self.inspections = restored_inspections
            self.default_model = default_model
        except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
            raise RuntimeError(
                f"Could not load model registry '{self.registry_file}': {exc}"
            ) from exc
        except ValueError as exc:
            raise RuntimeError(
                f"Invalid model registry '{self.registry_file}': {exc}"
            ) from exc

    def _save(self) -> None:
        """Atomically persist registration metadata, never model contents."""
        if self.registry_file is None:
            return

        self.registry_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": self.MANIFEST_VERSION,
            "default_model": self.default_model,
            "models": [
                {
                    "name": model.name,
                    "path": str(model.path),
                    "size_bytes": model.size_bytes,
                    "format": model.format,
                    "registered_at": model.registered_at,
                    "mmproj_path": (
                        str(model.mmproj_path)
                        if model.mmproj_path is not None
                        else None
                    ),
                    "chat_capabilities": model.chat_capabilities,
                    "multimodal_calibration": model.multimodal_calibration,
                    "startup_initialize": model.startup_initialize,
                    "startup_initialization_options": dict(model.startup_initialization_options or {}),
                    "inspection": self.inspections.get(model.name),
                }
                for model in self.models.values()
            ],
        }

        temporary_path = None
        try:
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{self.registry_file.name}.",
                suffix=".tmp",
                dir=self.registry_file.parent,
                text=True,
            )
            temporary_path = Path(temporary_name)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(payload, file, indent=2)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary_path, self.registry_file)
        except OSError as exc:
            raise RuntimeError(
                f"Could not save model registry '{self.registry_file}': {exc}"
            ) from exc
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _projector_candidates(self, model_path: Path) -> list[Path]:
        """Return projector files named for this model, ignoring its GGUF quant suffix."""
        model_stem = model_path.stem
        unquantized_stem = re.sub(
            r"[._-](?:Q[0-9]+(?:_K(?:_[SML])?|_[0-9]+)|"
            r"IQ[0-9]+_[A-Z0-9]+|TQ[0-9]+_[0-9]+|"
            r"F16|BF16|F32|MXFP4)$",
            "",
            model_stem,
            flags=re.IGNORECASE,
        )
        prefix = f"mmproj-{unquantized_stem or model_stem}"
        return sorted(
            (
                candidate.resolve()
                for candidate in model_path.parent.glob(f"{prefix}*.gguf")
                if (
                    candidate.stem == prefix
                    or candidate.stem.startswith(f"{prefix}-")
                    or candidate.stem.startswith(f"{prefix}_")
                )
            ),
            key=lambda candidate: candidate.name.casefold(),
        )

    def _find_projector(self, model_path: Path) -> Path | None:
        """Find a matching multimodal projector, if available."""
        candidates = self._projector_candidates(model_path)
        if len(candidates) > 1:
            names = ", ".join(candidate.name for candidate in candidates)
            raise ValueError(
                "Multiple matching multimodal projectors were found: "
                f"{names}. Specify one explicitly with --mmproj."
            )
        return candidates[0] if candidates else None

    def register(
        self,
        path: str | Path,
        *,
        mmproj_path: str | Path | None = None,
        inspection: dict | None = None,
    ) -> ModelInfo:
        model_path = Path(path).expanduser().resolve()
        if not model_path.is_file():
            raise FileNotFoundError(f"Model file not found: {model_path}")
        if model_path.suffix.lower() != ".gguf":
            raise ValueError("Only GGUF models are supported.")
        if model_path.name.lower().startswith("mmproj-"):
            raise ValueError(
                "Multimodal projectors cannot be registered "
                "as independent models."
            )

        explicit_mmproj = None
        if mmproj_path is not None:
            explicit_mmproj = Path(mmproj_path).expanduser().resolve()
            if not explicit_mmproj.is_file():
                raise FileNotFoundError(
                    f"Multimodal projector file not found: {explicit_mmproj}"
                )
            if explicit_mmproj.suffix.lower() != ".gguf":
                raise ValueError("Multimodal projector must be a GGUF file.")
            if explicit_mmproj == model_path:
                raise ValueError("Model and multimodal projector must be different files.")
            if explicit_mmproj.parent != model_path.parent:
                raise ValueError(
                    "Model and multimodal projector must be in the same directory."
                )

        name = model_path.stem
        if name in self.models:
            raise ValueError(f"Model already registered: {name}")

        selected_mmproj = (
            explicit_mmproj
            if explicit_mmproj is not None
            else self._find_projector(model_path)
        )
        info = ModelInfo(
            name=name,
            path=model_path,
            size_bytes=model_path.stat().st_size,
            format="gguf",
            registered_at=time.time(),
            mmproj_path=selected_mmproj,
            multimodal_calibration=(
                {"status": "pending", "profile": None, "reason": "registration_requires_calibration"}
                if selected_mmproj is not None else None
            ),
        )
        if inspection is not None and not isinstance(inspection, dict):
            raise ValueError("inspection record must be an object")
        previous_default = self.default_model
        self.models[name] = info
        self.inspections[name] = inspection
        if self.default_model is None:
            self.default_model = name
        try:
            self._save()
        except Exception:
            del self.models[name]
            self.inspections.pop(name, None)
            self.default_model = previous_default
            raise
        return info

    def unregister(self, name: str) -> None:
        if name not in self.models:
            raise KeyError(f"Unknown model: {name}")
        removed = self.models.pop(name)
        removed_inspection = self.inspections.pop(name, None)
        previous_default = self.default_model
        if self.default_model == name:
            self.default_model = None
        try:
            self._save()
        except Exception:
            self.models[name] = removed
            self.inspections[name] = removed_inspection
            self.default_model = previous_default
            raise

    def set_projector(
        self, name: str, path: str | Path | None
    ) -> ModelInfo:
        """Update or clear a model's optional multimodal projector."""
        model = self.get(name)
        projector_path = None
        if path is not None:
            projector_path = Path(path).expanduser().resolve()
            if not projector_path.is_file():
                raise FileNotFoundError(
                    f"Multimodal projector file not found: {projector_path}"
                )
            if projector_path.suffix.lower() != ".gguf":
                raise ValueError("Multimodal projector must be a GGUF file.")
            if projector_path == model.path:
                raise ValueError(
                    "Model and multimodal projector must be different files."
                )
            if projector_path.parent != model.path.parent:
                raise ValueError(
                    "Model and multimodal projector must be in the same directory."
                )

        previous = model.mmproj_path
        previous_calibration = model.multimodal_calibration
        model.mmproj_path = projector_path
        if previous != projector_path:
            saved_profile = (
                previous_calibration.get("profile")
                if isinstance(previous_calibration, dict)
                else None
            )
            if isinstance(saved_profile, dict):
                model.multimodal_calibration = {
                    **previous_calibration,
                    "status": "stale",
                    "reason": "projector_association_changed",
                }
            else:
                model.multimodal_calibration = (
                    {"status": "pending", "profile": None, "reason": "projector_association_changed"}
                    if projector_path is not None else None
                )
        try:
            self._save()
        except Exception:
            model.mmproj_path = previous
            model.multimodal_calibration = previous_calibration
            raise
        return model

    def set_multimodal_calibration(self, name: str, record: dict | None) -> ModelInfo:
        """Persist a model-specific multimodal calibration state/profile."""
        model = self.get(name)
        if record is not None:
            if not isinstance(record, dict):
                raise ValueError("multimodal calibration record must be an object")
            status = record.get("status")
            if status not in {"pending", "calibrating", "active", "stale", "failed"}:
                raise ValueError("invalid multimodal calibration status")
            if status == "active" and not isinstance(record.get("profile"), dict):
                raise ValueError("active multimodal calibration requires a profile")
            if model.mmproj_path is None and status != "stale":
                raise ValueError("non-stale multimodal calibration requires a registered projector")
        previous = model.multimodal_calibration
        model.multimodal_calibration = record
        try:
            self._save()
        except Exception:
            model.multimodal_calibration = previous
            raise
        return model

    def get_inspection(self, name: str) -> dict | None:
        """Return the persisted GGUF inspection record, if available."""
        self.get(name)
        record = self.inspections.get(name)
        return dict(record) if record is not None else None

    def set_inspection(self, name: str, record: dict) -> None:
        """Persist inspected metadata and file identities without exposing it in model listings."""
        self.get(name)
        if not isinstance(record, dict):
            raise ValueError("inspection record must be an object")
        previous = self.inspections.get(name)
        self.inspections[name] = record
        try:
            self._save()
        except Exception:
            self.inspections[name] = previous
            raise

    def set_chat_capabilities(
        self, name: str, capabilities: dict[str, bool]
    ) -> ModelInfo:
        """Persist validated chat-template capabilities discovered from the worker."""
        model = self.get(name)
        allowed = {
            "supports_reasoning_channel",
            "supports_thinking_toggle",
                        "supports_reasoning_budget",
        }
        if (
            not isinstance(capabilities, dict)
            or set(capabilities) != allowed
            or any(type(value) is not bool for value in capabilities.values())
        ):
            raise ValueError("chat capabilities must contain three boolean capability fields")
        normalized = dict(capabilities)
        if (
            normalized["supports_thinking_toggle"]
            and not normalized["supports_reasoning_channel"]
        ):
            raise ValueError("thinking toggle requires a reasoning channel")
        if (
            normalized["supports_reasoning_budget"]
            and not normalized["supports_reasoning_channel"]
        ):
            raise ValueError("reasoning budget requires a reasoning channel")
        previous = model.chat_capabilities
        if previous == normalized:
            return model
        model.chat_capabilities = normalized
        try:
            self._save()
        except Exception:
            model.chat_capabilities = previous
            raise
        return model

    def set_startup_initialization(
        self, name: str, enabled: bool, options: dict | None = None
    ) -> ModelInfo:
        """Persist a model's startup preference and optional per-model load settings."""
        if type(enabled) is not bool:
            raise TypeError("startup initialization preference must be a boolean")
        if options is not None:
            if not isinstance(options, dict) or set(options) - {
                "gpu", "context_size", "parallel_requests", "kv_cache_placement"
            }:
                raise ValueError("invalid startup initialization options")
            gpu_option = options.get("gpu")
            if gpu_option is not None and not (
                isinstance(gpu_option, str) and gpu_option in {"auto", "off", "max"}
                or isinstance(gpu_option, (int, float))
                and not isinstance(gpu_option, bool)
                and 0 <= gpu_option <= 1
            ):
                raise ValueError("invalid startup GPU option")
            context_option = options.get("context_size")
            if context_option is not None and (
                isinstance(context_option, bool)
                or not isinstance(context_option, int)
                or context_option < 512
            ):
                raise ValueError("invalid startup context-size option")
            parallel_option = options.get("parallel_requests")
            if parallel_option is not None and (
                isinstance(parallel_option, bool)
                or not isinstance(parallel_option, int)
                or parallel_option < 1
            ):
                raise ValueError("invalid startup parallel-requests option")
            kv_cache_option = options.get("kv_cache_placement")
            if kv_cache_option is not None and (
                not isinstance(kv_cache_option, str)
                or kv_cache_option not in {"gpu", "ram"}
            ):
                raise ValueError("invalid startup KV-cache placement option")
        model = self.get(name)
        previous_enabled = model.startup_initialize
        previous_options = dict(model.startup_initialization_options or {})
        model.startup_initialize = enabled
        if options is not None:
            model.startup_initialization_options = dict(options)
        try:
            self._save()
        except Exception:
            model.startup_initialize = previous_enabled
            model.startup_initialization_options = previous_options
            raise
        return model

    def set_default(self, name: str) -> str:
        """Select and persist the registered model used by default."""
        if name not in self.models:
            raise KeyError(f"Unknown model: {name}")
        previous_default = self.default_model
        self.default_model = name
        try:
            self._save()
        except Exception:
            self.default_model = previous_default
            raise
        return name

    def get(self, name: str) -> ModelInfo:
        if name not in self.models:
            raise KeyError(f"Unknown model: {name}")
        return self.models[name]

    def list_models(self) -> list[dict]:
        return [
            {
                **asdict(model),
                "path": str(model.path),
                "mmproj_path": (
                    str(model.mmproj_path)
                    if model.mmproj_path is not None
                    else None
                ),
            }
            for model in self.models.values()
        ]

    def discover(self, directory: str | Path | None = None) -> list[Path]:
        """Find main GGUF files in the configured or explicitly selected directory."""
        root = Path(directory).expanduser() if directory is not None else self.model_directory
        if not root.exists():
            if directory is None:
                return []
            raise FileNotFoundError(f"Model discovery directory does not exist: {root}")
        root = root.resolve()
        if not root.is_dir():
            raise ValueError(f"Model discovery path is not a directory: {root}")
        discovered = set()
        for path in root.rglob("*.gguf"):
            if not path.is_file() or path.name.lower().startswith("mmproj-"):
                continue
            resolved = path.resolve()
            # Accept nested files and in-root symlinks, but never expose files
            # reached through a symlink that escapes the selected directory.
            if resolved.is_relative_to(root):
                discovered.add(resolved)
        return sorted(discovered)
