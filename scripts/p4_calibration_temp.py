#!/usr/bin/env python3
"""Temporary, guarded P4 multimodal calibration runner.

Run from any directory:
  ~/projects/betterVRAMd/.venv/bin/python ~/projects/betterVRAMd/scripts/p4_calibration_temp.py

This script never changes betterVRAMd configuration or the production profile
registry. It requires explicit confirmation before updating/building llama.cpp
and a second explicit confirmation before any image inference.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import shutil
import sys
import tarfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LLAMA = Path(os.environ.get("P4_LLAMA_ROOT", "~/llama.cpp")).expanduser().resolve()
BUILD = LLAMA / "build-cuda"
OUT_BASE = Path(os.environ.get("P4_OUTPUT_DIR", "~/bettervramd-calibration")).expanduser().resolve()
OUT = OUT_BASE / time.strftime("session-%Y%m%d-%H%M%S", time.gmtime())
SOURCE_IMAGE = Path(os.environ.get("P4_SOURCE_IMAGE", "~/temp-image/29052010.jpg")).expanduser()
MODEL = os.environ.get(
    "P4_MODEL",
    "Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M",
)
GPU_LAYERS = int(os.environ.get("P4_GPU_LAYERS", "16"))
REPETITIONS = 3
RESERVE_BYTES = 512 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024


def say(message: str = "") -> None:
    print(message, flush=True)


def ask(prompt: str) -> bool:
    return input(prompt + " [y/N] ").strip().lower() in {"y", "yes"}


def run(
    command: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    log: Path | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    say("$ " + shlex.join(command))
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as stream:
            stream.write("\n$ " + shlex.join(command) + "\n")
            stream.write(result.stdout)
            if not result.stdout.endswith("\n"):
                stream.write("\n")
    if result.stdout:
        say(result.stdout.rstrip())
    if check and result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}): {shlex.join(command)}")
    return result


def git_value(path: Path, *args: str) -> str:
    return run(["git", "-C", str(path), *args]).stdout.strip()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cache_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        left, value = line.split("=", 1)
        if ":" in left:
            key = left.split(":", 1)[0]
            values[key] = value
    return values


def linked_libraries(server: Path) -> list[dict[str, str]]:
    result = run(["ldd", str(server)], check=False)
    if result.returncode:
        raise RuntimeError("ldd could not inspect the configured llama-server executable.")
    entries: dict[str, dict[str, str]] = {}
    for line in result.stdout.splitlines():
        match = re.match(r"\s*(\S+)\s+=>\s+(/\S+)", line)
        if not match:
            continue
        name, raw_path = match.groups()
        path = Path(raw_path).resolve()
        if not path.is_file():
            continue
        if not re.search(
            r"(ggml|llama|cuda|cublas|nvrtc|nvJitLink|cudnn|cufft|curand|cusparse|cusolver)",
            name,
            re.IGNORECASE,
        ):
            continue
        entries[str(path)] = {
            "name": name,
            "path": str(path),
            "sha256": sha256(path),
        }
    if not any("ggml-cuda" in item["name"] for item in entries.values()):
        raise RuntimeError("The configured server does not show a linked libggml-cuda library.")
    return sorted(entries.values(), key=lambda item: item["name"])


def assert_no_running_workers() -> None:
    result = subprocess.run(
        ["ps", "-eo", "pid=,args="], text=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=True,
    )
    blocked = []
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 1)
        if len(parts) != 2:
            continue
        try:
            pid = int(parts[0])
        except ValueError:
            continue
        if pid in {os.getpid(), os.getppid()}:
            continue
        command = parts[1]
        if (
            "vramd.api" in command
            or re.search(r"(^|/)llama-server(?:\s|$)", command)
            or re.search(r"(^|/)llama-cli(?:\s|$)", command)
        ):
            blocked.append(f"{pid}: {command}")
    if blocked:
        raise RuntimeError(
            "A betterVRAMd API or llama.cpp worker process is already running. "
            "Stop it cleanly before calibration:\n" + "\n".join(blocked)
        )


def load_config():
    sys.path.insert(0, str(REPO))
    from vramd.core.config import load_config as _load_config
    return _load_config()


def make_manifest(server: Path) -> Path:
    cache = BUILD / "CMakeCache.txt"
    if not cache.is_file() or not server.is_file():
        raise RuntimeError("The expected build-cuda CMakeCache or llama-server is missing.")
    values = cache_values(cache)
    definitions = {
        key: values.get(key, "")
        for key in (
            "GGML_CUDA_NO_VMM",
            "GGML_CUDA_NO_POOL_VMM",
            "GGML_CUDA_FORCE_CUBLAS",
            "GGML_CUDA_FORCE_MMQ",
        )
    }
    if not values.get("GGML_CUDA", "").upper() in {"ON", "TRUE", "1"}:
        raise RuntimeError("The existing build cache does not have GGML_CUDA enabled.")
    if not definitions["GGML_CUDA_NO_VMM"] or not definitions["GGML_CUDA_NO_POOL_VMM"]:
        raise RuntimeError("Both CUDA VMM switches must be explicitly present in CMakeCache.txt.")
    compiler = values.get("CMAKE_CXX_COMPILER", "/usr/bin/g++")
    compiler_version = run([compiler, "--version"], check=False).stdout.splitlines()
    cuda_version = (
        values.get("CUDAToolkit_VERSION")
        or values.get("CMAKE_CUDA_COMPILER_VERSION")
        or ""
    )
    nvcc = values.get("CMAKE_CUDA_COMPILER", "")
    if not cuda_version and nvcc:
        nvcc_output = run([nvcc, "--version"], check=False).stdout
        match = re.search(r"release\s+([0-9.]+)", nvcc_output)
        cuda_version = match.group(1) if match else ""
    if not cuda_version:
        raise RuntimeError("Could not establish the CUDA toolkit version from this build.")
    libs = linked_libraries(server)
    cuda_runtime = next(
        (item["name"] for item in libs if "libcudart" in item["name"]),
        "not-listed-by-ldd",
    )
    manifest = {
        "schema_version": 1,
        "build_directory": str(BUILD),
        "cmake_generator": values.get("CMAKE_GENERATOR", ""),
        "cmake_build_type": values.get("CMAKE_BUILD_TYPE", ""),
        "cmake_cache_path": str(cache),
        "cmake_cache_sha256": sha256(cache),
        "cuda_toolkit_version": cuda_version,
        "cuda_runtime": cuda_runtime,
        "cuda_architectures": [
            item for item in values.get("CMAKE_CUDA_ARCHITECTURES", "").split(";") if item
        ],
        "compiler": compiler,
        "compiler_version": compiler_version[0] if compiler_version else "unknown",
        "compile_definitions": definitions,
        "linked_libraries": libs,
        "linked_cuda_libraries": libs,
    }
    compile_commands = BUILD / "compile_commands.json"
    if compile_commands.is_file():
        manifest["compile_commands_path"] = str(compile_commands)
    target = OUT / "bettervramd-build-manifest.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return target


def check_llama_source() -> None:
    required = {
        "phase telemetry": "GGML_CUDA_PHASE_STATS",
        "pool and matmul path telemetry": "GGML_CUDA_PATH_STATS",
        "MTMD phase": "mtmd_encode",
        "decode phase": "output_decode_batch",
        "request-boundary diagnostics": "request_start",
    }
    source_files = [
        path for path in LLAMA.rglob("*")
        if path.is_file()
        and path.suffix in {".cpp", ".cu", ".cuh", ".h", ".hpp"}
        and "build-cuda" not in path.parts
        and ".git" not in path.parts
    ]
    combined = ""
    for path in source_files:
        try:
            combined += path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            pass
    missing = [label for label, marker in required.items() if marker not in combined]
    if missing:
        raise RuntimeError(
            "Local llama.cpp source is missing required diagnostic code: "
            + ", ".join(missing)
            + ". Update the fork branch before proceeding."
        )


def maybe_update_and_build(log: Path) -> None:
    branch = git_value(LLAMA, "branch", "--show-current")
    if branch != "bettervramd-vmm":
        raise RuntimeError(f"Expected llama.cpp branch bettervramd-vmm, found {branch!r}.")
    status = git_value(LLAMA, "status", "--short")
    if status:
        say("llama.cpp has local changes:\n" + status)
        raise RuntimeError("Commit or safely preserve the llama.cpp working-tree changes before updating/building.")
    run(["git", "-C", str(LLAMA), "fetch", "fork"], log=log)
    local = git_value(LLAMA, "rev-parse", "HEAD")
    remote = git_value(LLAMA, "rev-parse", "fork/bettervramd-vmm")
    if local != remote:
        counts = git_value(LLAMA, "rev-list", "--left-right", "--count", "HEAD...fork/bettervramd-vmm")
        ahead, behind = [int(value) for value in counts.split()]
        if ahead:
            raise RuntimeError(
                f"Local llama.cpp has {ahead} commit(s) not on fork/bettervramd-vmm; "
                "automatic fast-forward is unsafe."
            )
        say(f"llama.cpp is {behind} commit(s) behind the fork.")
        if not ask("Fast-forward the local llama.cpp branch to fork/bettervramd-vmm?"):
            raise RuntimeError("Source update declined; stopping before build or calibration.")
        run(
            ["git", "-C", str(LLAMA), "merge", "--ff-only", "fork/bettervramd-vmm"],
            log=log,
        )
    check_llama_source()
    server = BUILD / "bin" / "llama-server"
    if server.is_file():
        if ask("Rebuild llama-server from this exact source in the existing build-cuda directory?"):
            run(
                ["cmake", "--build", str(BUILD), "--target", "llama-server", "-j2"],
                cwd=LLAMA,
                log=log,
            )
        else:
            say("Reusing the existing llama-server executable; no rebuild requested.")
    else:
        if not ask("Build llama-server from this exact source in the existing build-cuda directory?"):
            raise RuntimeError("Build declined and no existing llama-server executable is available.")
        run(
            ["cmake", "--build", str(BUILD), "--target", "llama-server", "-j2"],
            cwd=LLAMA,
            log=log,
        )


def prepare_fixtures() -> tuple[dict[str, Path], dict]:
    if not SOURCE_IMAGE.is_file():
        raise RuntimeError(f"Source image not found: {SOURCE_IMAGE}")

    fixture_dir = OUT / "fixtures"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "jpeg": SOURCE_IMAGE.resolve(),
        "png": fixture_dir / "calibration.png",
        "webp": fixture_dir / "calibration.webp",
        "high_byte_jpeg": fixture_dir / "calibration-high-byte.jpg",
    }

    width = height = 0
    try:
        from PIL import Image
    except ImportError:
        Image = None

    if Image is not None:
        with Image.open(SOURCE_IMAGE) as opened:
            image = opened.convert("RGB")
        width, height = image.size
        image.save(files["png"], format="PNG", optimize=True, compress_level=9)
        image.save(files["webp"], format="WEBP", quality=90, method=6)
        image.save(
            files["high_byte_jpeg"],
            format="JPEG",
            quality=100,
            subsampling=0,
            optimize=False,
            progressive=False,
        )
    else:
        magick = shutil.which("magick")
        convert = shutil.which("convert")
        identify = shutil.which("identify")
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        if magick or (convert and identify):
            if magick:
                identify_command = [magick, "identify", "-format", "%w %h", str(SOURCE_IMAGE)]
                convert_base = [magick]
            else:
                identify_command = [identify, "-format", "%w %h", str(SOURCE_IMAGE)]
                convert_base = [convert]
            dimensions = subprocess.run(
                identify_command, text=True, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, check=True,
            ).stdout.strip().split()
            if len(dimensions) != 2:
                raise RuntimeError("ImageMagick could not determine source image dimensions.")
            width, height = map(int, dimensions)
            conversions = [
                (["-strip", str(files["png"])], "PNG"),
                (["-strip", "-quality", "90", str(files["webp"])], "WebP"),
                (
                    ["-strip", "-quality", "100", "-sampling-factor", "4:4:4",
                     "-interlace", "none", str(files["high_byte_jpeg"])],
                    "high-byte JPEG",
                ),
            ]
            for options, label in conversions:
                result = subprocess.run(
                    [*convert_base, str(SOURCE_IMAGE), *options],
                    text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
                if result.returncode:
                    raise RuntimeError(
                        f"ImageMagick failed to create {label}: {result.stderr.strip()}"
                    )
        elif ffmpeg and ffprobe:
            dimensions = subprocess.run(
                [
                    ffprobe, "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0",
                    str(SOURCE_IMAGE),
                ],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
            ).stdout.strip().split("x")
            if len(dimensions) != 2:
                raise RuntimeError("ffprobe could not determine source image dimensions.")
            width, height = map(int, dimensions)
            conversions = [
                (["-compression_level", "9", str(files["png"])], "PNG"),
                (["-quality", "90", str(files["webp"])], "WebP"),
                (["-q:v", "1", "-pix_fmt", "yuvj444p", str(files["high_byte_jpeg"])], "high-byte JPEG"),
            ]
            for options, label in conversions:
                result = subprocess.run(
                    [
                        ffmpeg, "-v", "error", "-y", "-i", str(SOURCE_IMAGE),
                        "-frames:v", "1", *options,
                    ],
                    text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
                if result.returncode:
                    raise RuntimeError(f"ffmpeg failed to create {label}: {result.stderr.strip()}")
        else:
            raise RuntimeError(
                "Pillow is absent and neither ImageMagick nor ffmpeg/ffprobe is available. "
                "No package was installed and no image inference ran."
            )

    if width < 1 or height < 1:
        raise RuntimeError("Image fixture has invalid dimensions.")
    pixels = width * height
    metadata = {}
    for label, path in files.items():
        if not path.is_file():
            raise RuntimeError(f"Image fixture was not created: {path}")
        size = path.stat().st_size
        metadata[label] = {
            "path": str(path),
            "size_bytes": size,
            "sha256": sha256(path),
            "width": width,
            "height": height,
            "pixels": pixels,
        }
        if size > MAX_IMAGE_BYTES:
            raise RuntimeError(
                f"{label} fixture is {size} bytes, above the 8 MiB per-image input limit."
            )
    aggregate_bytes = sum(item["size_bytes"] for item in metadata.values())
    if aggregate_bytes > MAX_TOTAL_BYTES:
        raise RuntimeError(
            f"Fixture envelope is {aggregate_bytes} bytes, above the 16 MiB aggregate input limit."
        )
    return files, {
        "width": width,
        "height": height,
        "pixels_per_image": pixels,
        "max_images": 4,
        "max_total_bytes": aggregate_bytes,
        "max_total_pixels": 4 * pixels,
        "fixtures": metadata,
    }


def save_profile_spec(meta: dict) -> Path:
    spec = {
        "profile_id": f"p4-temp-{GPU_LAYERS}gpu-{meta['width']}x{meta['height']}",
        "max_images": 4,
        "max_total_bytes": meta["max_total_bytes"],
        "max_pixels_per_image": meta["pixels_per_image"],
        "max_total_pixels": meta["max_total_pixels"],
        "mime_types": ["image/jpeg", "image/png", "image/webp"],
        # Diagnostic placeholder only. This is not a proposed production margin.
        "additional_vram_headroom_mb": 1,
    }
    path = OUT / "profile-spec-temp.json"
    path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    return path


def run_cli(py: Path, args: list[str], *, env=None, log: Path) -> None:
    result = run([str(py), "-m", "vramd", *args], cwd=REPO, env=env, log=log, check=False)
    if result.returncode:
        raise RuntimeError(f"betterVRAMd command failed ({result.returncode}); see {log}")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    log = OUT / "calibration-session.log"
    py = REPO / ".venv" / "bin" / "python"
    if not py.is_file():
        raise RuntimeError(f"Virtual-environment Python not found: {py}")
    if not LLAMA.is_dir() or not BUILD.is_dir():
        raise RuntimeError(f"Expected llama.cpp checkout/build not found: {LLAMA} / {BUILD}")
    if GPU_LAYERS < 1:
        raise RuntimeError("P4_GPU_LAYERS must be a positive integer.")

    say("=== betterVRAMd P4 temporary calibration runner ===")
    say(f"betterVRAMd: {REPO}")
    say(f"llama.cpp:    {LLAMA}")
    say(f"model:        {MODEL}")
    say(f"GPU layers:   {GPU_LAYERS}")
    say(f"source image: {SOURCE_IMAGE}")
    say(f"output:       {OUT}")
    say("The 512 MiB CUDA reserve and production profile registry will not be changed.")

    app_branch = git_value(REPO, "branch", "--show-current")
    if app_branch != "vmm-sleep-wake":
        raise RuntimeError(f"Expected betterVRAMd branch vmm-sleep-wake, found {app_branch!r}.")
    say("betterVRAMd HEAD: " + git_value(REPO, "rev-parse", "HEAD"))
    say("betterVRAMd working tree:\n" + (git_value(REPO, "status", "--short") or "(clean)"))

    maybe_update_and_build(log)
    llama_head = git_value(LLAMA, "rev-parse", "HEAD")
    say("llama.cpp HEAD: " + llama_head)

    config = load_config()
    server = Path(config.llama_server).expanduser().resolve(strict=True)
    expected_server = (BUILD / "bin" / "llama-server").resolve()
    if server != expected_server:
        raise RuntimeError(
            f"Configured llama-server is {server}, but the inspected build target is {expected_server}. "
            "No configuration was changed."
        )

    assert_no_running_workers()
    manifest_path = make_manifest(server)
    files, meta = prepare_fixtures()
    (OUT / "fixture-manifest.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    spec_path = save_profile_spec(meta)
    say("\n=== Prepared workload envelope ===")
    say(json.dumps(meta, indent=2))
    say("Build manifest: " + str(manifest_path))
    say("Candidate spec: " + str(spec_path))
    say(
        "\nThe initial target is 16 GPU layers because the previously measured "
        "20-layer image run breached the 512 MiB reserve. This is a new candidate, "
        "not a claim that 16 layers will pass."
    )

    evidence = OUT / f"{MODEL}-gpu{GPU_LAYERS}-evidence.json"
    common = [
        "--llama-source", str(LLAMA),
        "--build-manifest", str(manifest_path),
        "--profile-spec", str(spec_path),
    ]
    run_cli(
        py,
        [
            "calibration", "capture", MODEL,
            "--gpu-layers", str(GPU_LAYERS),
            *common,
            "--output", str(evidence),
        ],
        log=log,
    )
    run_cli(
        py,
        [
            "calibration", "verify", str(evidence),
            "--gpu-layers", str(GPU_LAYERS),
            *common,
        ],
        log=log,
    )

    say("\nPreflight complete. No model was loaded and no inference has run.")
    say("Evidence: " + str(evidence))
    say("Manifest: " + str(manifest_path))
    say("Fixture metadata and hashes are in the output directory.")
    if not ask(
        "Is the GPU idle, are games/other GPU workloads closed, and may the script run the image calibration matrix now?"
    ):
        say("Stopped after evidence capture. No image inference was run.")
        return 0

    cases = [
        ("jpeg-single", [files["jpeg"]]),
        ("png-single", [files["png"]]),
        ("webp-single", [files["webp"]]),
        ("high-byte-single", [files["high_byte_jpeg"]]),
        ("max-count-four-jpeg", [files["jpeg"]] * 4),
        (
            "mixed-four",
            [files["jpeg"], files["png"], files["webp"], files["high_byte_jpeg"]],
        ),
    ]
    run_env = os.environ.copy()
    run_env["GGML_CUDA_PHASE_STATS"] = "1"
    run_env["GGML_CUDA_PATH_STATS"] = "1"
    summary = {
        "schema_version": 1,
        "model": MODEL,
        "gpu_layers": GPU_LAYERS,
        "reserve_bytes": RESERVE_BYTES,
        "repetitions_per_case": REPETITIONS,
        "evidence": str(evidence),
        "build_manifest": str(manifest_path),
        "cases": [],
    }
    stop_reason = None
    run_number = 0

    for case_name, images in cases:
        for repetition in range(1, REPETITIONS + 1):
            run_number += 1
            output = OUT / f"run-{run_number:02d}-{case_name}-rep-{repetition}.json"
            say(f"\n=== {case_name}: repetition {repetition}/{REPETITIONS} ===")
            command = [
                "calibration", "run", str(evidence),
                *[str(path) for path in images],
                *common,
                "--output", str(output),
                "--max-tokens", "32",
            ]
            result = run(
                [str(py), "-m", "vramd", *command],
                cwd=REPO,
                env=run_env,
                log=log,
                check=False,
            )
            record = None
            if output.is_file():
                try:
                    record = json.loads(output.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    record = None
            cuda = record.get("cuda", {}) if isinstance(record, dict) else {}
            minimum = cuda.get("minimum_cuda_free_bytes")
            complete = bool(record and record.get("complete") is True and result.returncode == 0)
            item = {
                "case": case_name,
                "repetition": repetition,
                "output": str(output),
                "complete": complete,
                "return_code": result.returncode,
                "minimum_cuda_free_bytes": minimum,
                "minimum_cuda_free_mib": (
                    round(minimum / (1024 * 1024), 2)
                    if isinstance(minimum, int) else None
                ),
                "request_status": record.get("request_status") if record else None,
                "error": record.get("error") if record else "missing or unreadable run record",
                "cleanup_error": record.get("cleanup_error") if record else None,
            }
            summary["cases"].append(item)
            if not complete:
                stop_reason = f"{case_name} repetition {repetition} did not complete cleanly."
            elif not isinstance(minimum, int):
                stop_reason = f"{case_name} repetition {repetition} has no CUDA free-memory minimum."
            elif minimum < RESERVE_BYTES:
                stop_reason = (
                    f"{case_name} repetition {repetition} breached the 512 MiB CUDA reserve "
                    f"({minimum / (1024 * 1024):.2f} MiB free)."
                )
            if stop_reason:
                say("STOP: " + stop_reason)
                break
        if stop_reason:
            break

    summary["stop_reason"] = stop_reason
    summary["matrix_complete"] = stop_reason is None and len(summary["cases"]) == len(cases) * REPETITIONS
    summary_path = OUT / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    say("\n=== Calibration summary ===")
    say(json.dumps(summary, indent=2))

    # Re-verify the same sealed identity after the workload series.
    verify_result = run(
        [
            str(py), "-m", "vramd", "calibration", "verify", str(evidence),
            "--gpu-layers", str(GPU_LAYERS),
            *common,
        ],
        cwd=REPO,
        log=log,
        check=False,
    )
    summary["post_run_verification_exit_code"] = verify_result.returncode
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    archive = OUT / "p4-calibration-results.tar.gz"
    include = [
        path for path in OUT.iterdir()
        if path.is_file()
        and path.name != archive.name
        and path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}
    ]
    with tarfile.open(archive, "w:gz") as tar:
        for path in include:
            tar.add(path, arcname=path.name)
    say("\nResults archive: " + str(archive))
    say("Archive SHA-256: " + sha256(archive))
    say("Fixture images are deliberately excluded from the archive; run records contain their hashes and dimensions.")
    if stop_reason:
        say("Candidate is not accepted. Do not enable a profile.")
        return 2
    say("Matrix complete. This is evidence only; no production profile was registered or enabled.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        say("\nInterrupted. Preserve the output directory; do not infer a passing result.")
        raise SystemExit(130)
    except Exception as exc:
        say(f"\nERROR: {exc}")
        say("No production profile was enabled. Inspect the saved session log before retrying.")
        raise SystemExit(1)
