"""Disposable manual WebUI harness for the deterministic mock runtime."""

from __future__ import annotations

import argparse
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from vramd.api.server import BetterVRAMdAPI
from vramd.core.config import VRAMdConfig
from vramd.core.dependencies import ManagerDependencies
from vramd.core.manager import VRAMdManager

from .providers import (
    MockResourceTelemetry,
    SimulatedGPUMonitor,
    SimulatedMetadataInspector,
    SimulatedSystemMonitor,
    UnavailableLlamaCppEstimator,
)
from .runtime import MockModelProfile, SimulatedWorkerFactory

Scenario = Literal["normal", "constrained", "failure", "recovery"]
SchedulerPolicy = Literal["drain_active", "fair"]


@dataclass
class MockRuntimeSession:
    """Owns the isolated manager/API pair and shuts both down safely."""

    manager: VRAMdManager
    api: BetterVRAMdAPI
    root: Path
    profiles: tuple[MockModelProfile, ...]

    @property
    def url(self) -> str:
        address = self.api.address
        if address is None:
            raise RuntimeError("The mock API is not running.")
        return f"http://{address[0]}:{address[1]}"

    def stop(self) -> None:
        try:
            self.api.stop()
        finally:
            self.manager.stop()


def _profiles(model_count: int, scenario: Scenario) -> tuple[MockModelProfile, ...]:
    profiles = []
    for index in range(1, model_count + 1):
        name = f"mock-model-{index:02d}"
        failure_options = {}
        if scenario == "failure":
            failure_options["fail_inference_attempts"] = 1
        elif scenario == "recovery":
            failure_options.update(
                fail_start_attempts=1,
                fail_wake_attempts=1,
                fail_inference_attempts=1,
            )
        profiles.append(
            MockModelProfile(
                name=name,
                tensor_bytes=(192 + index * 32) * 1024 * 1024,
                block_count=8 + index,
                simulated_vram_mb=256.0 + index * 96.0,
                simulated_ram_mb=192.0 + index * 32.0,
                response=(
                    f"Simulated response from {name}. "
                    + "This output is streamed in paced chunks so the WebUI can show "
                    "model activity, queue progress and cancellation. " * 3
                    + "Generation is simulated entirely in-process."
                ),
                reasoning=(
                    f"Deterministic reasoning trace for {name}. "
                    + "This reasoning is also streamed gradually. " * 2
                ),
                chunk_delay_seconds=0.12,
                projector_status=(
                    "compatible" if index == 1
                    else "mismatch" if index == 3
                    else "unverified" if index == 4
                    else "none"
                ),
                **failure_options,
            )
        )
    return tuple(profiles)


def start_mock_runtime(
    root: Path,
    *,
    model_count: int = 3,
    scenario: Scenario = "normal",
    scheduler_policy: SchedulerPolicy = "drain_active",
    port: int = 0,
) -> MockRuntimeSession:
    """Start the real manager and WebUI API with isolated mock dependencies."""
    if isinstance(model_count, bool) or not 1 <= model_count <= 8:
        raise ValueError("model_count must be between 1 and 8.")
    if scenario not in {"normal", "constrained", "failure", "recovery"}:
        raise ValueError("Unsupported mock scenario.")
    if scheduler_policy not in {"drain_active", "fair"}:
        raise ValueError("scheduler_policy must be drain_active or fair.")
    if isinstance(port, bool) or not 0 <= port <= 65535:
        raise ValueError("port must be between 0 and 65535.")

    root = Path(root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    model_directory = root / "models"
    model_directory.mkdir(parents=True, exist_ok=True)
    (root / "state").mkdir(parents=True, exist_ok=True)
    profiles = _profiles(model_count, scenario)

    if scenario == "constrained":
        telemetry = MockResourceTelemetry(
            available_ram_mb=1024,
            available_swap_mb=1024,
            used_vram_mb=3900,
            gpu_name="Mock GPU (constrained)",
            gpu_utilization_percent=96,
            temperature_c=81,
        )
    else:
        telemetry = MockResourceTelemetry(
            available_ram_mb=12000,
            available_swap_mb=3500,
            used_vram_mb=1024,
            gpu_name="Mock GPU",
            gpu_utilization_percent=37,
            temperature_c=48,
        )

    config = VRAMdConfig(
        project_root=root,
        model_directory=model_directory,
        cache_directory=root / "cache",
        log_directory=root / "logs",
        registry_file=root / "state" / "models.json",
        conversation_database_file=root / "state" / "conversations.sqlite3",
        attachment_directory=root / "attachments",
        library_directory=root / "library",
        runtime_directory=root / "runtime",
        config_directory=root / "config",
        llama_cpp_directory=root / "llama.cpp-unused",
        llama_cli=root / "llama.cpp-unused" / "llama-cli",
        llama_server=root / "llama.cpp-unused" / "llama-server",
        gpu_enabled=True,
        max_vram_mb=4096,
        minimum_free_vram_mb=256,
        max_ram_mb=8192,
        memory_reserve_mb=512,
        runtime_overhead_reserve_mb=256,
        max_retained_sleeping_workers=max(1, model_count - 1),
        scheduler_model_selection_policy=scheduler_policy,
        api_host="127.0.0.1",
        api_port=8765,
        api_authentication=False,
        logging_enabled=True,
        file_logging=True,
        console_logging=True,
    )
    worker_factory = SimulatedWorkerFactory(profiles)
    dependencies = ManagerDependencies(
        worker_factory=worker_factory,
        metadata_inspector=SimulatedMetadataInspector(profiles),
        llama_cpp_estimator=UnavailableLlamaCppEstimator(),
        system_monitor=SimulatedSystemMonitor(telemetry),
        gpu_monitor=SimulatedGPUMonitor(telemetry),
    )
    manager = VRAMdManager(config, dependencies=dependencies)
    api = BetterVRAMdAPI(manager, config, host="127.0.0.1", port=port)
    session = MockRuntimeSession(manager, api, root, profiles)

    try:
        for profile in profiles:
            fixture = model_directory / f"{profile.name}.gguf"
            fixture.write_bytes(
                f"betterVRAMd mock fixture: {profile.name}\n".encode("utf-8")
            )
            if profile.projector_status != "none":
                projector_fixture = model_directory / f"mmproj-{profile.name}.gguf"
                projector_fixture.write_bytes(
                    f"betterVRAMd placeholder projector fixture: {profile.name}\n".encode("utf-8")
                )
        manager.start()
        for profile in profiles:
            manager.register_model(str(model_directory / f"{profile.name}.gguf"))
        manager.set_default_model(profiles[0].name)
        api.start()
    except Exception:
        try:
            session.stop()
        except Exception:
            pass
        raise

    return session


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.mock_runtime",
        description="Start an isolated multi-model mock environment for WebUI testing.",
    )
    parser.add_argument("--models", type=int, default=3, choices=range(1, 9))
    parser.add_argument(
        "--scenario",
        choices=("normal", "constrained", "failure", "recovery"),
        default="normal",
    )
    parser.add_argument(
        "--scheduler-policy",
        choices=("drain_active", "fair"),
        default="drain_active",
        help="Queue model-selection policy for this disposable session only.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Loopback port (0 selects an available ephemeral port).",
    )
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix="bettervramd-mock-") as directory:
        session = None
        try:
            session = start_mock_runtime(
                Path(directory),
                model_count=args.models,
                scenario=args.scenario,
                scheduler_policy=args.scheduler_policy,
                port=args.port,
            )
            print("betterVRAMd mock runtime is ready.")
            print(f"Scenario: {args.scenario}")
            print(f"Queue policy: {args.scheduler_policy}")
            print(f"Mock models: {len(session.profiles)}")
            print(
                "Projector fixtures: "
                f"{sum(profile.projector_status != 'none' for profile in session.profiles)}"
            )
            print(f"WebUI: {session.url}")
            print("All registry, database, cache, model fixtures and logs are temporary.")
            print("Press Ctrl+C to stop and remove the isolated environment.")
            session.api.wait_for_shutdown()
        except KeyboardInterrupt:
            print("\nStopping mock runtime...")
        finally:
            if session is not None:
                session.stop()
    return 0
