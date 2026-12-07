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
    # Exercise the public manager API without starting monitors or workers.
    manager.state = ManagerState.RUNNING
    return manager


def test_manager_projector_association_persists_across_manager_restart(tmp_path):
    model_path = tmp_path / "vision-model.gguf"
    projector_path = tmp_path / "custom-mmproj.gguf"
    model_path.write_bytes(b"placeholder model")
    projector_path.write_bytes(b"placeholder projector")

    first = make_manager(tmp_path)
    first.register_model(str(model_path))
    updated = first.set_model_projector("vision-model", str(projector_path))

    assert updated.mmproj_path == projector_path.resolve()
    assert first.list_models()[0]["mmproj_path"] == str(projector_path.resolve())

    # A fresh manager restores the same registry file. No model is loaded and
    # no worker, cache mapping, GPU monitor, or inference request is started.
    restored = make_manager(tmp_path)

    assert restored.get_model_info("vision-model")["mmproj_path"] == str(
        projector_path.resolve()
    )
    assert restored.list_models()[0]["state"] == "registered"
