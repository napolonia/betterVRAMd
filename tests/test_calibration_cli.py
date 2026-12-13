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



def test_calibration_run_parser_requires_evidence_image_manifest_and_output():
    args = create_parser().parse_args([
        "calibration",
        "run",
        "/tmp/fixture-evidence.json",
        "/tmp/fixture-image.jpg",
        "--build-manifest",
        "/tmp/llama-build.json",
        "--output",
        "/tmp/fixture-run.json",
    ])

    assert args.calibration_command == "run"
    assert args.evidence == Path("/tmp/fixture-evidence.json")
    assert args.image == Path("/tmp/fixture-image.jpg")
    assert args.build_manifest == Path("/tmp/llama-build.json")
    assert args.output == Path("/tmp/fixture-run.json")
    assert args.max_tokens == 32
    assert args.handler is cli_calibration.handle_run


def test_calibration_run_pci_normalization_matches_cuda_bus_id():
    assert cli_calibration._canonical_cuda_pci_bus_id(
        "00000000:01:00.0"
    ) == "0000:01:00.0"


def test_calibration_run_rejects_malformed_pci_identity():
    import pytest

    with pytest.raises(ValueError, match="PCI bus ID"):
        cli_calibration._canonical_cuda_pci_bus_id("not-a-pci-id")


def test_calibration_run_output_rejects_symlink(tmp_path):
    import pytest

    target = tmp_path / "actual.json"
    target.write_text("unchanged", encoding="utf-8")
    link = tmp_path / "run.json"
    link.symlink_to(target)

    with pytest.raises(ValueError, match="symbolic link"):
        cli_calibration._write_run_record(link, {"schema_version": 1})

    assert target.read_text(encoding="utf-8") == "unchanged"
