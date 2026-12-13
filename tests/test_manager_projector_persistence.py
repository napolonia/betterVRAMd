from pathlib import Path

from vramd.core.config import VRAMdConfig
from vramd.core.manager import ManagerState, VRAMdManager


def make_manager(tmp_path: Path) -> VRAMdManager:
    config = VRAMdConfig(
        gpu_enabled=False,
        model_directory=tmp_path / "models",
        registry_file=tmp_path / "registry.json",
        cache_directory=tmp_path / "cache",
        log_directory=tmp_path / "logs",
    )
    manager = VRAMdManager(config)

    def inspect_fixture(path):
        resolved = Path(path).expanduser().resolve()
        is_projector = "mmproj" in resolved.name.lower()
        return {
            "name": resolved.stem,
            "path": str(resolved),
            "size_bytes": resolved.stat().st_size,
            "architecture": "qwen35",
            "context_length": 4096,
            "metadata": {"general.type": "mmproj" if is_projector else "model"},
            "tensor_count": 0,
            "tensors": [],
            "parameter_count": 0,
            "parameter_count_billions": 0.0,
            "quantization_types": {},
            "tensor_bytes": 0,
            "tensor_size_mb": 0.0,
        }

    # Placeholder bytes are used here, not real GGUF fixtures.
    manager.metadata_inspector.inspect = inspect_fixture
    # Exercise the public manager API without starting monitors or workers.
    manager.state = ManagerState.RUNNING
    return manager



def test_projector_picker_lists_only_files_named_for_the_selected_model(tmp_path):
    model_directory = tmp_path / "models"
    model_directory.mkdir()
    qwen35 = model_directory / (
        "Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf"
    )
    qwen35_projector = model_directory / (
        "mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf"
    )
    qwen3vl = model_directory / "Qwen3-VL-4B-Instruct.Q4_K_M.gguf"
    qwen3vl_projector = model_directory / (
        "mmproj-Qwen3-VL-4B-Instruct-BF16.gguf"
    )
    coder = model_directory / "qwen2.5-coder-3b-instruct-q4_k_m.gguf"
    unrelated_projector = model_directory / "mmproj-unrelated-model-BF16.gguf"

    for file_path in (
        qwen35, qwen35_projector, qwen3vl, qwen3vl_projector,
        coder, unrelated_projector,
    ):
        file_path.write_bytes(b"placeholder GGUF")

    manager = make_manager(tmp_path)
    for model_path in (qwen35, qwen3vl, coder):
        manager.register_model(str(model_path))

    qwen35_files = manager.browse_projector_files(qwen35.stem)["files"]
    qwen3vl_files = manager.browse_projector_files(qwen3vl.stem)["files"]
    coder_files = manager.browse_projector_files(coder.stem)["files"]

    assert [item["path"] for item in qwen35_files] == [
        str(qwen35_projector.resolve())
    ]
    assert [item["path"] for item in qwen3vl_files] == [
        str(qwen3vl_projector.resolve())
    ]
    assert coder_files == []


def test_manager_projector_association_persists_across_manager_restart(tmp_path):
    model_path = tmp_path / "vision-model.gguf"
    projector_path = tmp_path / "custom-mmproj.gguf"
    model_path.write_bytes(b"placeholder model")
    projector_path.write_bytes(b"placeholder projector")

    first = make_manager(tmp_path)
    first.register_model(str(model_path))
    updated = first.set_model_projector("vision-model", str(projector_path))

    assert updated.mmproj_path == projector_path.resolve()
    listed = first.list_models()[0]
    assert listed["mmproj_path"] == str(projector_path.resolve())
    assert listed["mmproj_compatibility"] == "unverified"
    assert listed["mmproj_compatibility_reasons"] == [
        "No architecture-specific compatibility rule is available for projector type None."
    ]

    # A fresh manager restores the same registry file. No model is loaded and
    # no worker, cache mapping, GPU monitor, or inference request is started.
    restored = make_manager(tmp_path)

    assert restored.get_model_info("vision-model")["mmproj_path"] == str(
        projector_path.resolve()
    )
    assert restored.list_models()[0]["state"] == "registered"


def test_startup_prepares_registered_and_discovered_projector_metadata(tmp_path):
    model_directory = tmp_path / "models"
    model_directory.mkdir()
    registered_model = model_directory / "registered-vision-q4_k_m.gguf"
    registered_projector = model_directory / "mmproj-registered-vision-bf16.gguf"
    discovered_model = model_directory / "discovered-vision-q4_k_m.gguf"
    discovered_projector = model_directory / "mmproj-discovered-vision-bf16.gguf"
    for path in (
        registered_model, registered_projector,
        discovered_model, discovered_projector,
    ):
        path.write_bytes(b"placeholder GGUF")

    manager = make_manager(tmp_path)
    manager.register_model(str(registered_model))
    manager.lifecycle.inspect_model_with_diagnostics = lambda name: (
        {
            "mmproj_compatibility": "compatible",
            "mmproj_compatibility_reasons": [],
        },
        [{"role": "model", "action": "metadata_reinspected", "path": str(registered_model)}],
    )
    manager.lifecycle.inspect_projector_paths = (
        lambda model, projector: {
            "mmproj_compatibility": "structurally_compatible_unverified",
            "mmproj_compatibility_reasons": ["Runtime compatibility is not established."],
        }
    )

    manager._prepare_startup_model_state()

    def unexpected_reinspection(*args, **kwargs):
        raise AssertionError("ordinary model-list/discovery reads must use startup cache")

    manager.lifecycle.inspect_model_with_diagnostics = unexpected_reinspection
    manager.lifecycle.inspect_projector_paths = unexpected_reinspection

    listed = manager.list_models()
    assert listed[0]["mmproj_compatibility"] == "compatible"
    assert listed[0]["mmproj_compatibility_reasons"] == []

    discovered = {
        item["name"]: item for item in manager.discover_models()
    }
    assert discovered[registered_model.stem]["registered"] is True
    assert discovered[registered_model.stem]["mmproj_path"] == str(
        registered_projector.resolve()
    )
    assert discovered[registered_model.stem]["mmproj_compatibility"] == "compatible"
    assert discovered[discovered_model.stem]["registered"] is False
    assert discovered[discovered_model.stem]["mmproj_path"] == str(
        discovered_projector.resolve()
    )
    assert discovered[discovered_model.stem]["mmproj_compatibility"] == (
        "structurally_compatible_unverified"
    )
    # Discovery prepares candidates without silently registering them.
    assert set(manager.model_registry.models) == {registered_model.stem}
