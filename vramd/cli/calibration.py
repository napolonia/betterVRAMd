"""Explicit CLI operations for multimodal calibration evidence."""

import json
import os
import re
import tempfile
from pathlib import Path

from vramd.cli.execution import run_with_manager
from vramd.core.calibration import (
    CalibrationCandidate,
    CalibrationDiagnosticCollector,
    create_calibration_evidence,
    read_evidence,
    verify_calibration_evidence,
    write_evidence,
)
from vramd.inference.media import load_image


def register_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "calibration",
        help="Capture and verify exact runtime evidence for multimodal calibration.",
    )
    commands = parser.add_subparsers(dest="calibration_command")

    capture = commands.add_parser(
        "capture",
        help="Hash and record the exact model, projector, llama-server and build inputs.",
        description=(
            "Explicitly hashes the selected artifacts and runs llama-server --version. "
            "This does not load a model, run inference, build llama.cpp, or change admission."
        ),
    )
    capture.add_argument("model", help="Registered multimodal model name.")
    capture.add_argument("--gpu-layers", type=int, required=True, help="Exact GPU-layer target.")
    capture.add_argument(
        "--llama-source",
        type=Path,
        help="llama.cpp source checkout (defaults to the configured llama_cpp_directory).",
    )
    capture.add_argument(
        "--build-manifest",
        type=Path,
        required=True,
        help="JSON build manifest containing CUDA/compiler/link/architecture/definition provenance.",
    )
    capture.add_argument(
        "--profile-spec",
        type=Path,
        help="Optional proposed multimodal envelope JSON; this records a candidate only and never enables it.",
    )
    capture.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Destination JSON file for the sealed calibration evidence.",
    )
    capture.set_defaults(handler=handle_capture)

    verify = commands.add_parser(
        "verify",
        help="Re-hash and verify a calibration evidence record against current inputs.",
        description=(
            "Re-verifies the executable, model/projector hashes, optional fit helper, "
            "source revision, build manifest, profile candidate, physical GPU, driver, "
            "runtime settings and exact GPU-layer target."
        ),
    )
    verify.add_argument("evidence", type=Path, help="Previously captured evidence JSON file.")
    verify.add_argument(
        "--gpu-layers",
        type=int,
        required=True,
        help="Exact GPU-layer target to verify against the evidence.",
    )
    verify.add_argument(
        "--llama-source",
        type=Path,
        help="llama.cpp source checkout (defaults to the configured llama_cpp_directory).",
    )
    verify.add_argument(
        "--build-manifest",
        type=Path,
        required=True,
        help="Build manifest to re-verify against the captured record.",
    )
    verify.add_argument(
        "--profile-spec",
        type=Path,
        help="The same proposed profile envelope JSON supplied during capture, if any.",
    )
    verify.set_defaults(handler=handle_verify)

    activate = commands.add_parser(
        "activate",
        help="Verify evidence and save its profile in the registered model entry.",
        description=(
            "Verifies the sealed evidence against current files, GPU and runtime, "
            "then persists its candidate profile with that model in the registry."
        ),
    )
    activate.add_argument("evidence", type=Path, help="Previously captured calibration evidence JSON.")
    activate.add_argument("--llama-source", type=Path, help="llama.cpp source checkout.")
    activate.add_argument("--build-manifest", type=Path, required=True, help="Exact build manifest.")
    activate.add_argument("--profile-spec", type=Path, help="Same profile envelope supplied during capture.")
    activate.set_defaults(handler=handle_activate)

    run = commands.add_parser(
        "run",
        help="Execute one isolated image calibration request and capture CUDA/NVML telemetry.",
        description=(
            "Runs exactly one image-bearing request through the manager-owned worker using "
            "the candidate sealed in verified evidence. It never changes the production profile registry."
        ),
    )
    run.add_argument("evidence", type=Path, help="Previously captured calibration evidence JSON.")
    run.add_argument("images", type=Path, nargs="+", help="One or more local JPEG, PNG or WebP images in a single request.")
    run.add_argument(
        "--llama-source", type=Path,
        help="llama.cpp source checkout (defaults to the configured llama_cpp_directory).",
    )
    run.add_argument(
        "--build-manifest", type=Path, required=True,
        help="Build manifest to re-verify against the captured evidence.",
    )
    run.add_argument(
        "--profile-spec", type=Path,
        help="The same proposed profile envelope JSON supplied during evidence capture.",
    )
    run.add_argument(
        "--output", type=Path, required=True,
        help="Destination JSON file for raw CUDA and NVML calibration telemetry.",
    )
    run.add_argument(
        "--max-tokens", type=int, default=32,
        help="Maximum response tokens for the bounded image probe (default: 32).",
    )
    run.set_defaults(handler=handle_run)


def _runtime_inputs(config) -> dict:
    return {
        "context_size": config.context_size,
        "parallel_requests": config.worker_max_parallel_requests,
        "threads": config.threads,
        "gpu_offload": config.gpu_offload,
        "device_index": config.device_index,
        "max_vram_mb": config.max_vram_mb,
        "minimum_free_vram_mb": config.minimum_free_vram_mb,
        "runtime_overhead_reserve_mb": config.runtime_overhead_reserve_mb,
        "automatic_budget": config.automatic_budget,
        "allow_gpu_overcommit": config.allow_gpu_overcommit,
        "gpu_enabled": config.gpu_enabled,
        "estimate_safety_multiplier": config.estimate_safety_multiplier,
    }


def _verified_artifacts(manager, model_name: str) -> tuple[dict, dict]:
    manager.lifecycle.inspect_model(model_name)
    record = manager.model_registry.get_inspection(model_name)
    if not isinstance(record, dict) or not isinstance(record.get("model"), dict):
        raise RuntimeError(
            f"Model '{model_name}' has no verified persisted artifact inspection record."
        )
    projector = record.get("projector")
    if not isinstance(projector, dict):
        raise ValueError(
            f"Model '{model_name}' has no registered multimodal projector."
        )
    return record["model"], projector


def _physical_gpu_identity(manager) -> dict:
    monitor = manager.gpu_monitor
    if monitor is None:
        raise RuntimeError("GPU monitoring is disabled; physical GPU identity is unavailable.")
    return monitor.get_device_identity()


def handle_capture(args, manager=None) -> int:
    def operation(app):
        model_record, projector_record = _verified_artifacts(app, args.model)
        evidence = create_calibration_evidence(
            executable_path=app.config.llama_server,
            source_path=args.llama_source or app.config.llama_cpp_directory,
            build_manifest_path=args.build_manifest,
            model_record=model_record,
            projector_record=projector_record,
            fit_params_path=app.config.llama_fit_params,
            profile_spec_path=args.profile_spec,
            gpu_identity=_physical_gpu_identity(app),
            runtime=_runtime_inputs(app.config),
            gpu_layers=args.gpu_layers,
            model_name=args.model,
        )
        target = write_evidence(args.output, evidence)
        print(json.dumps({
            "captured": True,
            "evidence_path": str(target),
            "evidence_sha256": evidence["evidence_sha256"],
            "model": args.model,
            "llama_server_sha256": evidence["artifacts"]["llama_server"]["sha256"],
            "gpu_uuid": evidence["identity"]["gpu"]["uuid"],
            "gpu_layers": args.gpu_layers,
        }, indent=2))
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_verify(args, manager=None) -> int:
    def operation(app):
        evidence = read_evidence(args.evidence)
        model_name = evidence.get("model_name")
        if not isinstance(model_name, str) or not model_name:
            raise ValueError("Evidence record does not identify a model.")
        model_record, projector_record = _verified_artifacts(app, model_name)
        result = verify_calibration_evidence(
            evidence,
            executable_path=app.config.llama_server,
            source_path=args.llama_source or app.config.llama_cpp_directory,
            build_manifest_path=args.build_manifest,
            model_record=model_record,
            projector_record=projector_record,
            fit_params_path=app.config.llama_fit_params,
            profile_spec_path=args.profile_spec,
            gpu_identity=_physical_gpu_identity(app),
            runtime=_runtime_inputs(app.config),
            gpu_layers=args.gpu_layers,
            model_name=model_name,
        )
        print(json.dumps(result, indent=2))
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))



def handle_activate(args, manager=None) -> int:
    def operation(app):
        evidence = read_evidence(args.evidence)
        model_name = evidence.get("model_name")
        if not isinstance(model_name, str) or not model_name:
            raise ValueError("Evidence record does not identify a model.")
        gpu_layers = evidence.get("gpu_layers")
        if isinstance(gpu_layers, bool) or not isinstance(gpu_layers, int) or gpu_layers < 1:
            raise ValueError("Evidence record has an invalid GPU-layer target.")
        model_record, projector_record = _verified_artifacts(app, model_name)
        verification = verify_calibration_evidence(
            evidence,
            executable_path=app.config.llama_server,
            source_path=args.llama_source or app.config.llama_cpp_directory,
            build_manifest_path=args.build_manifest,
            model_record=model_record,
            projector_record=projector_record,
            fit_params_path=app.config.llama_fit_params,
            profile_spec_path=args.profile_spec,
            gpu_identity=_physical_gpu_identity(app),
            runtime=_runtime_inputs(app.config),
            gpu_layers=gpu_layers,
            model_name=model_name,
        )
        profile = evidence.get("profile_candidate")
        if not isinstance(profile, dict):
            raise ValueError("Evidence contains no profile candidate; capture it with --profile-spec.")
        if profile.get("identity") != evidence.get("identity") or profile.get("gpu_layers") != gpu_layers:
            raise ValueError("Profile candidate does not match the sealed evidence identity.")
        record = app.lifecycle.install_multimodal_calibration_profile(
            model_name,
            profile,
            evidence_path=str(args.evidence.expanduser().resolve()),
            evidence_sha256=evidence.get("evidence_sha256"),
            experimental=True,
        )
        print(json.dumps({
            "activated": True,
            "model": model_name,
            "status": record["status"],
            "experimental": record["experimental"],
            "profile_id": profile.get("profile_id"),
            "verification": verification,
        }, indent=2))
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def _canonical_cuda_pci_bus_id(value: str) -> str:
    """Normalize NVML's eight-digit domain to CUDA's four-digit PCI form."""
    if not isinstance(value, str):
        raise ValueError("Evidence GPU PCI bus ID is invalid.")
    match = re.fullmatch(
        r"([0-9a-fA-F]{4,8}):([0-9a-fA-F]{2}):([0-9a-fA-F]{2})\.([0-7])",
        value,
    )
    if match is None:
        raise ValueError("Evidence GPU PCI bus ID is invalid.")
    domain, bus, device, function = match.groups()
    return f"{int(domain, 16):04x}:{bus.lower()}:{device.lower()}.{function}"


def _write_run_record(path: Path, record: dict) -> Path:
    """Atomically persist raw calibration output without following a target symlink."""
    target = path.expanduser().absolute()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError("Calibration run output cannot be a symbolic link.")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(record, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, target)
        os.chmod(target, 0o600)
        directory_fd = os.open(target.parent, os.O_RDONLY)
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
    return target.resolve()


def _cleanup_calibration_session(app, session, request) -> str | None:
    """Attempt every cleanup stage without releasing an active worker reservation."""
    errors = []
    if getattr(app, "_calibration_session", None) is session:
        if request is not None:
            try:
                app.scheduler.cancel_if_queued(request.request_id)
            except Exception as error:
                errors.append(f"request cancellation failed: {error}")
        try:
            app._revoke_calibration_capability(session)
        except Exception as error:
            errors.append(f"capability revocation failed: {error}")
        try:
            app.end_calibration_session(session)
        except Exception as error:
            errors.append(f"session release failed: {error}")
    return "; ".join(errors) or None


def handle_run(args, manager=None) -> int:
    def operation(app):
        evidence = read_evidence(args.evidence)
        model_name = evidence.get("model_name")
        if not isinstance(model_name, str) or not model_name:
            raise ValueError("Evidence record does not identify a model.")
        gpu_layers = evidence.get("gpu_layers")
        if isinstance(gpu_layers, bool) or not isinstance(gpu_layers, int) or gpu_layers < 1:
            raise ValueError("Evidence record has an invalid GPU-layer target.")
        worker_snapshot_before = app.lifecycle.get_retained_worker_snapshot(
            model_name, require_sleeping=True
        )
        worker_config = worker_snapshot_before["config"]
        worker_pid_before = worker_snapshot_before["pid"]
        model_record, projector_record = _verified_artifacts(app, model_name)
        verify_calibration_evidence(
            evidence,
            executable_path=worker_config.llama_server,
            source_path=args.llama_source or worker_config.llama_cpp_directory,
            build_manifest_path=args.build_manifest,
            model_record=model_record,
            projector_record=projector_record,
            fit_params_path=worker_config.llama_fit_params,
            profile_spec_path=args.profile_spec,
            gpu_identity=_physical_gpu_identity(app),
            runtime=_runtime_inputs(worker_config),
            gpu_layers=gpu_layers,
            model_name=model_name,
        )
        profile = evidence.get("profile_candidate")
        if not isinstance(profile, dict):
            raise ValueError(
                "Evidence has no proposed profile candidate. Capture with --profile-spec before running."
            )
        if (
            profile.get("gpu_layers") != gpu_layers
            or profile.get("identity") != evidence.get("identity")
        ):
            raise ValueError("Evidence candidate does not match the sealed calibration identity and GPU-layer target.")
        candidate = CalibrationCandidate.from_profile(profile)
        images = [load_image(path) for path in args.images]
        if not isinstance(args.max_tokens, int) or isinstance(args.max_tokens, bool) or args.max_tokens < 1:
            raise ValueError("--max-tokens must be a positive integer.")
        monitor = app.gpu_monitor
        sampler = getattr(monitor, "capture_calibration_sample", None)
        if not callable(sampler):
            raise RuntimeError("Timestamped NVML calibration sampling is unavailable.")

        collector = CalibrationDiagnosticCollector(
            _canonical_cuda_pci_bus_id(evidence["identity"]["gpu"]["pci_bus_id"])
        )
        nvml_samples = []
        request_holder = {}

        def consume_diagnostic(event):
            collector(event)
            request_id = request_holder.get("request_id")
            if request_id is None:
                raise RuntimeError("CUDA diagnostics arrived before scheduler request binding.")
            nvml_samples.append(
                sampler(event["phase"], request_id, cuda_event=event)
            )

        session = app.begin_calibration_session(
            candidate, consume_diagnostic, model_name=model_name
        )
        request = None
        completed = None
        run_error = None
        cleanup_error = None
        try:
            try:
                if session.worker_pid != worker_pid_before:
                    raise RuntimeError(
                        "The retained worker process changed while calibration evidence "
                        "was being verified; no image inference was submitted."
                    )
                messages = [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Describe the supplied image or images briefly."},
                        *(image.to_message_part() for image in images),
                    ],
                }]
                request = app._submit_calibration_request(
                    session,
                    model_name,
                    messages,
                    max_tokens=args.max_tokens,
                    temperature=0.0,
                    top_p=1.0,
                )
                request_holder["request_id"] = request.request_id
                completed = app.execute_next(request_id=request.request_id)
            except Exception as error:
                run_error = str(error)
        finally:
            cleanup_error = _cleanup_calibration_session(app, session, request)

        request_id = request.request_id if request is not None else None
        terminal_status = (
            completed.status.value if completed is not None else
            (app.get_request(request_id).status.value if request_id is not None else "not_submitted")
        )
        worker_state_after = app.lifecycle.get_model_state(model_name)
        worker_pid_after = None
        try:
            worker_snapshot_after = app.lifecycle.get_retained_worker_snapshot(
                model_name,
                require_sleeping=False,
                require_running=False,
                allow_quarantined=True,
            )
            worker_pid_after = worker_snapshot_after["pid"]
        except Exception as worker_snapshot_error:
            if cleanup_error is None:
                cleanup_error = (
                    "Could not verify retained worker after calibration: "
                    f"{worker_snapshot_error}"
                )
        worker_same_process = worker_pid_after == worker_pid_before
        worker_returned_to_sleep = (
            worker_same_process and worker_state_after == "sleeping"
        )
        diagnostics = collector.snapshot()
        record = {
            "schema_version": 1,
            "evidence_sha256": evidence["evidence_sha256"],
            "model_name": model_name,
            "candidate_profile_id": candidate.profile_id,
            "gpu_layers": gpu_layers,
            "request_id": request_id,
            "request_status": terminal_status,
            "worker_lifecycle": {
                "pid_before": worker_pid_before,
                "pid_after": worker_pid_after,
                "state_after": worker_state_after,
                "same_process": worker_same_process,
                "returned_to_sleep": worker_returned_to_sleep,
            },
            "inputs": [
                {
                    "path": str(image.path.expanduser().resolve()),
                    "sha256": image.sha256,
                    "mime_type": image.mime_type,
                    "size_bytes": image.size_bytes,
                    "width": image.width,
                    "height": image.height,
                    "pixels": image.width * image.height,
                }
                for image in images
            ],
            "workload": {
                "image_count": len(images),
                "total_bytes": sum(image.size_bytes for image in images),
                "total_pixels": sum(image.width * image.height for image in images),
                "mime_types": sorted({image.mime_type for image in images}),
            },
            "cuda": diagnostics,
            "nvml": nvml_samples,
            "response_text": (
                completed.result.text
                if completed is not None and completed.result is not None
                else None
            ),
            "error": (
                completed.error if completed is not None and completed.error
                else run_error
            ),
            "cleanup_error": cleanup_error,
        }
        record["complete"] = (
            diagnostics["complete"]
            and terminal_status == "completed"
            and run_error is None
            and cleanup_error is None
            and worker_returned_to_sleep
        )
        output = _write_run_record(args.output, record)
        print(json.dumps({
            "captured": True,
            "complete": record["complete"],
            "output": str(output),
            "request_status": terminal_status,
            "worker_returned_to_sleep": worker_returned_to_sleep,
            "worker_pid": worker_pid_after,
            "cuda_samples": len(diagnostics["events"]),
            "nvml_samples": len(nvml_samples),
            "minimum_cuda_free_bytes": diagnostics["minimum_cuda_free_bytes"],
            "model": model_name,
            "candidate_profile_id": candidate.profile_id,
        }, indent=2))
        return 0 if record["complete"] else 1

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))
