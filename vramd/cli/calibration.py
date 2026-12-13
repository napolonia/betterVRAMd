""""Explicit CLI operations for multimodal calibration evidence."""

import argparse
import json
from pathlib import Path

from vramd.cli.execution import run_with_manager
from vramd.core.calibration import (
    create_calibration_evidence,
    read_evidence,
    verify_calibration_evidence,
    write_evidence,
)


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
            "gpu_uuid": evidence["gpu"]["uuid"],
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
