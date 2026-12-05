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
