from pathlib import Path


def test_dashboard_inspect_and_estimate_actions_show_progress_and_inline_errors():
    script = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert 'button.textContent = action === "inspect" ? "Inspecting…" : "Estimating…";' in script
    assert "function renderModelActionError(name, action, error)" in script
    assert 'renderModelActionError(name, action, error);' in script
    assert 'panel.scrollIntoView({ behavior: "smooth", block: "nearest" });' in script
    assert "RESOURCE PREFLIGHT FAILED" in script
    assert "MODEL INSPECTION FAILED" in script


def test_worker_startup_log_includes_model_and_projector_paths():
    worker = (
        Path(__file__).parents[1] / "vramd" / "worker" / "process.py"
    ).read_text(encoding="utf-8")

    assert '"(model=%s, mmproj=%s)"' in worker
    assert 'mmproj_path if mmproj_path is not None else "none"' in worker
