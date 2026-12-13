from pathlib import Path

from vramd.cli.main import create_parser
from vramd.cli import calibration as cli_calibration


def test_calibration_capture_parser_requires_explicit_artifact_inputs():
    args = create_parser().parse_args([
        "calibration",
        "capture",
        "fixture-model",
        "--gpu-layers",
        "20",
        "--build-manifest",
        "/tmp/llama-build.json",
        "--output",
        "/tmp/fixture-evidence.json",
    ])

    assert args.calibration_command == "capture"
    assert args.model == "fixture-model"
    assert args.gpu_layers == 20
    assert args.build_manifest == Path("/tmp/llama-build.json")
    assert args.output == Path("/tmp/fixture-evidence.json")
    assert args.handler is cli_calibration.handle_capture


def test_calibration_verify_requires_explicit_build_manifest_and_gpu_layers():
    args = create_parser().parse_args([
        "calibration",
        "verify",
        "/tmp/fixture-evidence.json",
        "--gpu-layers",
        "20",
        "--build-manifest",
        "/tmp/llama-build.json",
    ])

    assert args.calibration_command == "verify"
    assert args.evidence == Path("/tmp/fixture-evidence.json")
    assert args.gpu_layers == 20
    assert args.build_manifest == Path("/tmp/llama-build.json")
    assert args.handler is cli_calibration.handle_verify
