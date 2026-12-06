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



def test_dashboard_thinking_toggle_is_capability_aware_and_persists_separate_output():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    streaming = (root / "streaming.js").read_text(encoding="utf-8")
    history = (root / "request-history.js").read_text(encoding="utf-8")
    styles = (root / "style.css").read_text(encoding="utf-8")

    assert 'id="chat-thinking-wrap"' in html
    assert 'id="chat-thinking"' in html
    assert "supports_reasoning_channel" in app
    assert "supports_thinking_toggle" in app
    assert "betterVRAMd.chatThinkingPreferences.v1" in app
    assert "function loadThinkingPreferences()" in app
    assert "function saveThinkingPreferences()" in app
    assert "thinkingPreferences[selectedName]" in app
    assert 'thinkingPreferences[selectedName] = byId("chat-thinking").checked' in app
    assert "supports_reasoning_channel" in app and "supports_thinking_toggle" in app
    assert "thinkingEnabled !== undefined ? { thinking: thinkingEnabled } : {}" in app
    assert 'onEvent("thinking", reasoning)' in app
    assert 'addText(node, "details", "", "chat-thinking")' in app
    assert "reasoning_content" in streaming
    assert "result.reasoning_text" in history
    assert ".chat-thinking-content" in styles
