from pathlib import Path


def test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    css = (root / "style.css").read_text(encoding="utf-8")

    assert html.index('id="chat-model"') > html.index('class="composer-controls"')
    assert 'id="chat-thinking-wrap" class="composer-chip thinking-chip"' in html
    assert 'id="chat-thinking-note"' in html
    assert "wrap.hidden = !supported;" in app
    assert "toggle.disabled = !supported;" in app
    assert 'event.key !== "Enter" || event.shiftKey || event.isComposing' in app
    assert 'byId("chat-form").requestSubmit();' in app
    assert ".composer-model-picker" in css
    assert "function resizeChatInput()" in app
    assert 'byId("chat-input").addEventListener("input", () => {' in app
    input_handler_start = app.index('byId("chat-input").addEventListener("input", () => {')
    input_handler_end = app.index('byId("chat-max-tokens").addEventListener', input_handler_start)
    assert "resizeChatInput();" in app[input_handler_start:input_handler_end]
    assert "resizeChatInput();" in app
    assert 'input.style.height = "auto";' in app
    assert "input.scrollHeight" in app
    assert 'rows="1"' in html
    assert "resize: none;" in css
    assert ".chat-form { display: flex; align-items: flex-start;" in css
    assert ".chat-form > button { box-sizing: border-box; flex: 0 0 76px;" in css
    assert "height: 40px; align-self: flex-start;" in css
    assert 'byId("send-button").querySelector(".send-button-label").textContent = "Queueing…";' in app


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


def test_model_load_progress_uses_backend_stages_without_fake_percentages():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    server = (
        Path(__file__).parents[1] / "vramd" / "api" / "server.py"
    ).read_text(encoding="utf-8")
    manager = (
        Path(__file__).parents[1] / "vramd" / "core" / "manager.py"
    ).read_text(encoding="utf-8")

    assert 'function startModelLoadProgressWatch(name, operationId)' in app
    assert 'updateOperationFeedback(' in app
    assert 'beginOperationFeedback(' in app
    assert '"/v1/models/load/status"' in app
    for stage in ("preparing_gpu", "starting_worker", "loading_model", "waking_model", "ready", "failed"):
        assert stage in app or stage in server or stage in manager
    assert '"progress_callback": owner._update_model_load_progress' in server
    assert 'progress_callback("loading_model"' in manager or "progress_callback" in manager
    assert "100%" not in app


def test_model_actions_scroll_their_feedback_into_view():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert 'function scrollMessageIntoView(node)' in app
    assert 'node.scrollIntoView({ behavior: "smooth", block: "center" });' in app
    assert 'beginOperationFeedback(' in app
    assert 'scrollMessageIntoView(panel);' in app
    assert 'completeOperationFeedback(operationId, successMessage);' in app
    assert 'failOperationFeedback(operationId, actionError);' in app


def test_model_load_terminal_progress_does_not_keep_the_processing_spinner():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    styles = (
        Path(__file__).parents[1] / "vramd" / "web" / "style.css"
    ).read_text(encoding="utf-8")

    popup = (Path(__file__).parents[1] / "vramd" / "web" / "confirmation-dialog.js").read_text(encoding="utf-8")
    assert 'dialog.dataset.state = current.error ? "error" : current.active ? "running" : "success";' in popup
    assert 'dialog.setAttribute("role", current.error ? "alert" : "status");' in popup
    assert 'progress.hidden = !current.active;' in popup
    assert 'operationFeedback.updateOperation(' in app
    assert '.confirmation-modal.is-status .confirmation-modal-dialog[data-state="success"]' in styles


def test_worker_startup_log_includes_model_and_projector_paths():
    worker = (
        Path(__file__).parents[1] / "vramd" / "worker" / "process.py"
    ).read_text(encoding="utf-8")

    assert '"(model=%s, mmproj=%s)"' in worker
    assert 'mmproj_path if mmproj_path is not None else "none"' in worker



def test_monitoring_request_details_remain_selected_across_background_refreshes():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "const selectedRequestDetails = new Map();" in app
    assert 'item.dataset.requestId = requestId;' in app
    assert "details.open = selectedRequestDetails.get(listId) === requestId;" in app
    assert 'summary.parentElement' in app
    assert 'selectedRequestDetails.set(listId, requestId);' in app
    assert 'selectedRequestDetails.delete(listId);' in app
    assert 'querySelectorAll(".request-details[open]")' in app
    assert "renderRequests(requestRows);" in app
    assert 'renderRequests(visible, "queue-drawer-list", "queue-drawer-count");' in app
    assert 'bindRequestList("requests-list");' in app
    assert 'bindRequestList("queue-drawer-list");' in app



def test_monitoring_exposes_runtime_lifecycle_and_worker_state():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    styles = (root / "style.css").read_text(encoding="utf-8")

    for element_id in (
        "monitoring-manager-state",
        "monitoring-active-model",
        "monitoring-default-model",
        "monitoring-worker-summary",
        "monitoring-worker-detail",
        "monitoring-worker-list",
        "monitoring-lifecycle-error",
    ):
        assert f'id="{element_id}"' in html
        assert f'byId("{element_id}")' in app

    assert "status.retained_models ?? retainedWorkers.length" in app
    assert "worker.sleeping" in app
    assert "worker.quarantined" in app
    assert "status.retained_sleeping_worker_limit" in app
    assert 'Object.entries(status.workers)' in app
    assert 'workerList.textContent = entries.length' in app
    assert 'flags.push(worker.running ? "running" : "stopped")' in app
    assert "status.last_error" in app
    assert ".monitoring-runtime-grid" in styles



def test_monitoring_does_not_render_missing_memory_telemetry_as_zero():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "const hasMetric = (value) => value !== null && value !== undefined" in app
    assert "const systemAvailable = hasMetric(system.total_ram_mb)" in app
    assert 'byId("ram-percent").textContent = "Unavailable";' in app
    assert 'byId("ram-used").textContent = "—";' in app
    assert 'byId("gpu-name").textContent = gpu' in app
    assert '"GPU telemetry is incomplete"' in app


def test_monitoring_memory_cards_show_live_stale_and_unavailable_freshness():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    styles = (root / "style.css").read_text(encoding="utf-8")

    for kind in ("ram", "vram"):
        assert f'id="{kind}-telemetry-state"' in html
        assert f'id="{kind}-telemetry-detail"' in html
        assert f'setResourceTelemetryState("{kind}", "Live"' in app
        assert f'setResourceTelemetryState("{kind}", "Unavailable"' in app
    assert 'const state = resourcesUpdatedAt && wasAvailable ? "Stale" : "Unavailable";' in app
    assert "Last successful update at " in app
    assert ".telemetry-state.is-stale" in styles
    assert ".telemetry-state.is-unavailable" in styles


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
    assert "...(thinkingEnabled !== undefined ? {thinking: thinkingEnabled} : {})" in app
    assert 'onEvent("thinking", reasoning)' in streaming
    assert 'addText(node, "details", "", "chat-thinking")' in app
    assert "reasoning_content" in streaming
    assert "result.reasoning_text" in history
    assert ".chat-thinking-content" in styles


def test_dashboard_projector_actions_and_request_pagination_are_guarded():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    # Projector associations can only be edited when no worker/mapping remains.
    assert 'model.mmproj_path ? "Change projector" : "Set projector"' in app
    assert "model.cached" in app
    assert "model.worker_retained" in app
    assert "state === \"cleanup_required\"" in app
    assert 'if (selection === null) return;' in app
    assert "projectorPath = selection.path;" in app
    assert "finishProjectorFileBrowser(null)" in app
    assert 'finishProjectorFileBrowser({path:null})' in app
    assert 'method: "PATCH"' in app
    assert 'body: JSON.stringify({ path: projectorPath })' in app
    assert "Projector association cleared." in app

    # Model actions are serialized, and older request pages advance by rows returned.
    assert "if (!button) return;" in app
    assert "if (modelActionInProgress) return;" in app
    assert "modelActionInProgress = true;" in app
    assert "modelActionInProgress = false;" in app
    assert "if (requestPageLoading || refreshInProgress) return;" in app
    assert '"/v1/requests?limit=" + requestPageSize + "&offset=" + requestOffset' in app
    assert "requestOffset += (page.data || []).length;" in app
    assert "button.hidden = !page.pagination?.has_more;" in app


def test_dashboard_navigation_separates_workspace_views_without_removing_existing_controls():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    styles = (root / "style.css").read_text(encoding="utf-8")

    for view in ("chat", "history", "models", "monitoring", "tools", "library"):
        assert f'data-view-target="{view}"' in html
        assert f'data-view-panel="{view}"' in html
    assert 'id="view-settings" class="settings-modal" role="dialog" aria-modal="true"' in html
    assert 'data-view-target="settings"' not in html
    assert 'data-view-panel="settings"' not in html
    assert 'id="chat-form"' in html
    assert 'id="models-load-body"' in html
    assert 'id="ram-meter"' in html
    assert 'id="config-form"' in html
    assert 'id="auth-form"' in html
    assert "function initializeNavigation()" in app
    assert "function activateView(viewName, anchor = null)" in app
    assert 'const initialView = "chat";' in app
    assert "betterVRAMd.activeView.v1" not in app
    assert "initializeNavigation();" in app
    activate_start = app.index("function activateView(")
    initialize_start = app.index("function initializeNavigation()", activate_start)
    assert "addEventListener" not in app[activate_start:initialize_start]
    assert app.count('byId("topbar-monitor").addEventListener') == 1
    assert app.count('byId("settings-open").addEventListener') == 1
    assert '.view-panel[hidden] { display: none !important; }' in styles


def test_dashboard_uses_chat_first_sidebar_and_compact_global_status_bar():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    styles = (root / "style.css").read_text(encoding="utf-8")

    assert 'id="app-sidebar"' in html
    assert 'id="new-chat"' in html
    assert 'id="conversation-history"' in html
    assert '<span class="sidebar-recent-label">Current chats</span>' in html
    assert '<span class="sidebar-recent-label">Recent chats</span>' in html
    assert "Saved conversations will appear here" not in html
    assert 'id="view-chat" class="view-panel" data-view-panel="chat"' in html
    assert "Select a model, then send a message to begin." in html
    assert 'data-view-target="chat"' in html
    for view in ("models", "monitoring", "tools", "library"):
        assert f'data-view-target="{view}"' in html
        assert f'data-view-panel="{view}"' in html
    assert 'id="view-settings" class="settings-modal"' in html
    assert "Model Operations, without the guesswork." in html
    for status_id in ("connection-label", "app-state", "active-model", "queue-count"):
        assert f'id="{status_id}"' in html
    assert "function resetCurrentChat()" in app
    assert 'byId("new-chat").addEventListener("click"' in app
    assert "sidebar-collapsed" in app and "sidebar-open" in app
    assert 'setAttribute("aria-expanded", "false")' in app
    assert ".sidebar-nav-item.is-active" in styles
    assert ".topbar-status" in styles
    assert 'aria-label="Application controls"' in html
    assert 'aria-label="Active mode controls"' in html
    assert 'id="app-close"' in html
    assert 'id="app-restart"' not in html
    assert 'byId("app-close").addEventListener("click"' in app
    assert 'api("/v1/app/shutdown"' in app
    assert 'id="topbar-unload"' in html
    assert 'byId("topbar-unload").addEventListener("click"' in app
    assert 'api("/v1/models/unload"' in app
    assert "queueBusy" in app
    assert ".status-control-column" in styles
    assert ".app-shell" in styles


def test_dashboard_composer_settings_rows_and_model_discovery_controls():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    styles = (root / "style.css").read_text(encoding="utf-8")

    assert 'id="chat-thinking-wrap"' in html
    assert html.index('id="chat-thinking-wrap"') > html.index('id="chat-form"')
    assert 'class="composer-tools-menu"' in html
    assert 'id="chat-tools-list"' in html
    assert 'Loading installed Tools…' in html
    assert 'class="config-list"' in html
    assert html.count('class="setting-row"') >= 10
    for setting_id in (
        "config-context-size", "config-threads", "config-max-vram",
        "config-min-free-vram", "config-max-ram", "config-memory-reserve",
        "config-runtime-reserve", "config-retained-workers",
        "config-startup-timeout", "config-request-timeout",
    ):
        assert f'id="{setting_id}"' in html
    assert 'id="discover-form"' in html
    assert 'id="model-discovery-directory"' in html
    assert 'id="discovered-models"' in html
    assert 'id="register-form"' in html
    assert "composer-controls" in styles and "setting-row" in styles
    assert 'api("/v1/models/discover" + suffix)' in app
    assert 'encodeURIComponent(directory)' in app


def test_dashboard_estimate_displays_auxiliary_and_aggregate_mtmd_breakdowns():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "estimated_auxiliary_ram_mb" in app
    assert "estimated_auxiliary_vram_mb" in app
    assert "Auxiliary GGUF file-size headroom (RAM / VRAM)" in app
    assert 'device.component === "mmproj"' in app
    assert "MTMD / projector" in app
    assert '"Aggregate " + mb(device.total_mb)' in app
    assert '" · Main model"' in app


def test_dashboard_inspect_and_estimate_replace_stale_results_with_progress():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    styles = (
        Path(__file__).parents[1] / "vramd" / "web" / "style.css"
    ).read_text(encoding="utf-8")

    assert "function renderModelActionProgress(name, action)" in app
    assert "INSPECTING MODEL" in app
    assert "ESTIMATING RESOURCES" in app
    assert "panel.replaceChildren();" in app
    assert "chat-progress model-action-progress" in app
    action_start = app.index('if (action === "inspect" || action === "estimate") {', app.index('byId("view-models").addEventListener("click"'))
    progress_call = app.index("renderModelActionProgress(name, action);", action_start)
    request_call = app.index('await api("/v1/models/" + encodeURIComponent(name) + "/inspect")', action_start)
    assert progress_call < request_call
    assert ".model-action-progress" in styles




def test_dashboard_config_lock_matches_retained_worker_and_mapping_guards():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    lock_start = app.index('const locked = Boolean(', app.index('function renderConfig('))
    lock_end = app.index(');', lock_start)
    lock = app[lock_start:lock_end]
    assert "status.worker_tracked" in lock
    assert "status.retained_models" in lock
    assert "status.cached_models" in lock
    assert 'workerState !== "unloaded"' in lock
    assert "queue.queued || queue.running" in lock

def test_dashboard_operation_notices_use_shared_actionable_error_guidance():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "function formatError(error)" in app
    assert "window.betterVRAMdErrors.normalize(error)" in app
    assert "if (normalized?.title) parts.push(normalized.title);" in app
    assert "if (normalized?.recovery) parts.push(normalized.recovery);" in app
    assert "typeof message ===" in app
    assert "summary.textContent = formatError(error);" in app
    assert "notice(error);" in app
    assert "errors.normalize(error)" in app


def test_dashboard_settings_explain_vram_policy_and_apply_scope():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")

    assert 'id="config-estimate-safety-multiplier"' in html
    assert 'id="config-apply-status"' in html
    assert 'id="vram-budget-detail"' in html
    assert 'id="settings-vram-budget-detail"' in html
    assert 'min="1" step="any"' in html
    assert 'id="config-gpu-ratio" type="number" min="0" max="1" step="any"' in html
    for setting_id in ("config-max-vram", "config-min-free-vram", "config-max-ram", "config-memory-reserve", "config-runtime-reserve", "config-context-size", "config-threads", "config-retained-workers", "config-startup-timeout", "config-request-timeout"):
        assert f'id="{setting_id}" type="number"' in html
        field = html.split(f'id="{setting_id}"', 1)[1].split(">", 1)[0]
        assert 'step="1"' in field
    assert "1.00 adds no estimate margin" in html
    assert "actual runtime buffers still require memory" in html
    assert "renderBudget(latestBudget, latestConfig)" in app
    assert "currently free" in app
    assert 'setSettingsFeedback("Applying session settings…", "info")' in app
    assert '"Session settings are active. They have not been saved as persistent defaults."' in app
    assert 'setSettingsFeedback("Session settings applied.", "success")' in app
    assert 'byId("config-persist-save").addEventListener("click"' in app
    assert "runtime headroom" in app
    assert "currently free" in app
    assert "estimate_safety_multiplier:" in app


def test_dashboard_queue_drawer_reuses_live_request_history_and_actions():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    styles = (root / "style.css").read_text(encoding="utf-8")

    assert 'id="queue-toggle"' in html
    assert 'aria-controls="queue-drawer"' in html
    assert 'id="queue-drawer"' in html
    assert 'id="queue-backdrop"' in html
    assert 'id="queue-close"' in html
    assert 'id="queue-drawer-summary"' in html
    assert 'id="queue-drawer-list"' in html
    assert "Full request history remains in Monitoring" in html
    assert "function renderQueueDrawer(requests, queue)" in app
    assert 'renderQueueDrawer(requestRows, latestQueue)' in app
    assert 'renderRequests(visible, "queue-drawer-list", "queue-drawer-count")' in app
    assert 'bindRequestList("requests-list")' in app
    assert 'bindRequestList("queue-drawer-list")' in app
    assert 'api("/v1/requests/" + requestId + "/" + action' in app
    assert 'api("/v1/requests/" + requestId)' in app
    assert 'if (event.key !== "Escape") return;' in app
    assert 'else if (!byId("queue-drawer").hidden) closeQueueDrawer();' in app
    assert 'aria-expanded", "true"' in app
    assert ".queue-drawer" in styles
    assert ".queue-backdrop" in styles
    assert ".queue-drawer-list" in styles



def test_settings_exposes_read_only_advanced_configuration_inventory():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    styles = (root / "style.css").read_text(encoding="utf-8")

    assert 'id="settings-advanced"' in html
    assert 'id="config-advanced-list"' in html
    assert '"/v1/config/schema"' in app
    assert "function renderAdvancedConfig(config, inventory)" in app
    assert 'field.disposition === "internal"' in app
    assert "field.persisted" in app
    assert 'field.editable' in app
    assert '"Default: "' in app
    assert "field.constraints" in app
    assert "configFieldInventory" in app
    assert ".config-advanced-row" in styles
    assert "api_api_key_file" not in app


def test_settings_exposes_separate_persistent_configuration_save():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    styles = (root / "style.css").read_text(encoding="utf-8")

    assert 'id="config-persist-save"' in html
    assert 'id="config-persist-status"' in html
    assert 'api("/v1/config/persist"' in app
    assert 'api("/v1/config/persist/reset"' in app
    assert 'addText(actions, "button", "Reset override"' in app
    assert "base TOML value will apply after restarting" in app
    assert 'method: "POST"' in app
    assert 'JSON.stringify({ settings })' in app
    assert "Restart betterVRAMd" in app
    assert ".config-persist-actions" in styles


def test_advanced_config_schema_failure_does_not_block_dashboard_refresh():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "async function loadConfigFieldInventory()" in app
    assert 'api("/v1/config/schema")' in app
    assert "configFieldInventoryUnavailable = true;" in app
    assert "The regular Settings controls remain usable" in app
    assert "const configSchema = await loadConfigFieldInventory();" in app
    assert 'api("/v1/config/schema").then' not in app



def test_conversation_restore_is_atomic_and_ignores_stale_loads():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "let conversationLoadSequence = 0;" in app
    assert "let conversationLoadPending = false;" in app
    assert "const loadSequence = ++conversationLoadSequence;" in app
    assert "if (loadSequence !== conversationLoadSequence) return;" in app
    assert app.index("await hydrateConversationContent(conversationId, saved.content)") < app.index('area.replaceChildren();', app.index("async function loadSavedConversation"))
    assert "if (loadSequence === conversationLoadSequence) conversationLoadPending = false;" in app
    assert 'if (conversationLoadPending)' in app
    assert "Wait for the selected conversation to finish restoring before sending." in app
    assert "conversationLoadSequence += 1;" in app



def test_saved_branch_prompt_restores_as_pending_turn_after_reload():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    start = app.index("  async function loadSavedConversation(")
    end = app.index("\n  async function refreshLastTurnMessageActions", start)
    restore = app[start:end]

    assert 'lastMessage.clientMessageId === "branch-" + conversationId' in restore
    assert "lastMessage.requestId == null" in restore
    assert "pendingBranchTurn = {message: lastMessage};" in restore
    assert "chatHistory = messages.slice(0, -1);" in restore
    assert "restoreMessageAttachments(pendingBranchTurn.message.content);" in restore
    assert 'byId("chat-input").readOnly = true;' in restore

    submit_start = app.index('byId("chat-form").addEventListener("submit"')
    submit_end = app.index('\n  function resetCurrentChat()', submit_start)
    submit = app[submit_start:submit_end]
    assert "branchTurn.message.clientMessageId" in submit
    assert "branchTurn.message.savedContent" in submit


def test_plugin_install_form_disables_submit_during_async_package_install():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert 'byId("toolbox-plugin-install-form")?.addEventListener("submit", async (event) => {' in app
    assert 'const input = byId("toolbox-plugin-package");' in app
    assert 'const button = byId("toolbox-plugin-install");' in app
    assert "button.disabled = true;" in app
    assert "const package_base64 = await readPluginPackageBase64(file);" in app
    assert "button.disabled = false;" in app



def test_model_discovery_converts_file_bytes_to_mebibytes_before_formatting():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert 'mb(model.size_bytes / (1024 ** 2))' in app
    assert 'mb(model.size_bytes) + (model.mmproj_path' not in app



def test_advanced_settings_workspace_edits_and_persists_non_secret_fields():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    styles = (root / "style.css").read_text(encoding="utf-8")
    config = (
        Path(__file__).parents[1] / "vramd" / "core" / "config.py"
    ).read_text(encoding="utf-8")

    assert "Lower-level paths, worker lifecycle, scheduler, registry and logging options." in html
    assert "function createAdvancedConfigEditor(field, config)" in app
    assert "function readAdvancedConfigEditor(field, control, config)" in app
    assert "async function refreshAdvancedConfigInventory()" in app
    assert "configFieldInventory = schema.data;" in app
    assert "The saved change succeeded; only the displayed inventory refresh failed." in app
    assert "field.constraints" in app
    assert 'control.type = "checkbox";' in app
    assert 'control.type = "number";' in app
    assert 'control.tagName === "TEXTAREA"' in app
    assert 'settings: { [field.name]: valueToSave }' in app
    assert '"/v1/config/persist"' in app
    assert '"/v1/config/persist/reset"' in app
    assert 'if (field.disposition !== "internal")' in app
    assert "_CONFIG_HIDDEN_FIELDS" in config
    assert 'if name == "api_api_key_file":' in config
    assert "get_config_field_inventory" in config
    assert "Editable in advanced Settings" in config
    assert '"persisted_value": (' in config
    assert "config-advanced-editor" in styles
    assert "@media (max-width: 900px)" in styles



def test_model_switch_confirmation_describes_sleep_retention_not_full_unload():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    lifecycle = (
        Path(__file__).parents[1] / "vramd" / "core" / "lifecycle.py"
    ).read_text(encoding="utf-8")

    assert "The current model will be put to sleep before the new model is loaded." in app
    assert "retained sleeping worker" in app
    assert "resource policy requires it" in app
    assert "previous.sleep_model()" in lifecycle
    assert "self._enforce_retained_worker_limit()" in lifecycle



def test_monitoring_refresh_keeps_successful_sections_when_an_endpoint_fails():
    root = Path(__file__).parents[1] / "vramd" / "web"
    app = (root / "app.js").read_text(encoding="utf-8")
    html = (root / "index.html").read_text(encoding="utf-8")

    assert "Promise.allSettled([" in app
    assert 'api("/v1/resources")' in app
    assert 'api("/v1/queue")' in app
    assert "latestResources = resources;" in app
    assert "renderResources(latestResources, resourcesUpdatedAt);" in app
    assert 'markResourcesStale(resourceFailure);' in app
    assert 'startsWith("RAM/VRAM telemetry: ")' in app
    assert "latestBudget !== null && latestConfig !== null" in app
    assert "API partially available" in app
    assert "stale: " in app
    assert 'id="monitoring-refresh-status"' in html
    assert 'id="monitoring-refresh"' in html
    assert 'byId("monitoring-refresh").addEventListener("click", () => refresh(false, true));' in app



def test_dashboard_model_load_unload_and_recovery_failures_keep_actionable_details():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "function renderModelLifecycleError(name, action, error)" in app
    assert '"MODEL LOAD FAILED"' in app
    assert '"MODEL UNLOAD FAILED"' in app
    assert '"WORKER RECOVERY FAILED"' in app
    assert "The model remains registered. Check its current worker state before retrying" in app
    assert "The registration is preserved. Refresh the Models view to check whether cleanup is still required" in app
    assert 'renderModelLifecycleError(name, action, error);' in app
    assert 'renderModelLifecycleError(latestStatus.active_model, "recover", actionError);' in app
    # Load and unload share the model-action handler, which forwards the
    # selected action to the common lifecycle error renderer.
    assert 'if (action === "load" || action === "unload") {' in app
    assert "renderModelLifecycleError(name, action, error);" in app


def test_chat_library_picker_supports_explicit_bounded_pdf_text_extraction():
    root = Path(__file__).parents[1] / "vramd"
    app = (root / "web" / "app.js").read_text(encoding="utf-8")
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    server = (root / "api" / "server.py").read_text(encoding="utf-8")
    extractor = (root / "db" / "pdf.py").read_text(encoding="utf-8")

    assert '[".txt", ".md", ".markdown", ".pdf"]' in app
    assert '"/extract"' in app
    assert "sha256Text(contentText)" in app
    assert "extracted Library document text cannot exceed 128 KiB" in app
    assert "100 pages" in app
    assert "text-based PDF" in html
    assert "MAX_PDF_EXTRACTED_TEXT_BYTES" in server
    assert "extract_pdf_text(" in server
    assert "MAX_PDF_PAGES = 100" in extractor
    assert "Scanned/image-only PDFs require OCR" in extractor



def test_background_refresh_does_not_rebuild_settings_editors():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "let advancedConfigRendered = false;" in app
    render_start = app.index('function renderConfig(')
    render_end = app.index('function renderDiscoveredModels(', render_start)
    render_config = app[render_start:render_end]
    assert "if (!advancedConfigRendered)" in render_config
    assert "if (!configFieldInventoryUnavailable)" in render_config
    assert "advancedConfigRendered = true;" in render_config
    assert "advancedConfigRendered = !configFieldInventoryUnavailable;" not in render_config
    assert "async function refreshAdvancedConfigInventory()" in app
    assert "renderAdvancedConfig(config, configFieldInventory);" in app
    assert "window.setInterval(() => {" in app
    assert "if (!applicationShutdown && !shutdownInProgress) refresh();" in app
    assert "}, 5000);" in app


def test_gpu_budget_overcommit_is_explicit_and_available_in_runtime_settings():
    root = Path(__file__).parents[1] / "vramd"
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    app = (root / "web" / "app.js").read_text(encoding="utf-8")
    config = (root / "core" / "config.py").read_text(encoding="utf-8")
    selector = (root / "models" / "selector.py").read_text(encoding="utf-8")
    estimator = (root / "models" / "estimator.py").read_text(encoding="utf-8")
    lifecycle = (root / "core" / "lifecycle.py").read_text(encoding="utf-8")

    assert 'id="config-allow-gpu-overcommit" type="checkbox"' in html
    assert "The CUDA allocator remains the final limit" in html
    assert 'config.allow_gpu_overcommit === true' in app
    assert app.count('allow_gpu_overcommit: byId("config-allow-gpu-overcommit").checked') == 2
    assert '"allow_gpu_overcommit",' in config
    assert "allow_gpu_overcommit=allow_gpu_overcommit" in selector
    assert "gpu_overcommit_available" in estimator
    assert 'getattr(self.config, "gpu_enabled", False)' in lifecycle
    assert "budget.total_vram_mb > 0" in lifecycle
    assert "if not estimate.feasible:" in lifecycle
    assert 'and (retained_policy == gpu or gpu == "auto")' in lifecycle
    assert "and retained_layers is not None" in lifecycle


def test_chat_model_fallback_prefers_active_worker_before_default():
    root = Path(__file__).parents[1] / "vramd"
    app = (root / "web" / "app.js").read_text(encoding="utf-8")
    assert 'awakeModel ? "Use active model (" + awakeModel + ")"' in app
    assert "function getAwakeModelName(status = {})" in app
    assert "worker.running && !worker.sleeping" in app
    assert 'const selectedModel = model || latestStatus.active_model ||' in app
    assert "latestStatus.active_model" in app



def test_reasoning_budget_policy_is_visible_and_incomplete_turns_are_recoverable():
    root = Path(__file__).parents[1] / "vramd" / "web"
    app = (root / "app.js").read_text(encoding="utf-8")
    chat_context = (root / "chat-context.js").read_text(encoding="utf-8")
    api = (Path(__file__).parents[1] / "vramd" / "api" / "server.py").read_text(encoding="utf-8")

    assert "reasoning_budget_tokens" in app
    assert "reasoning_answer_reserve_tokens" in app
    assert "reasoning_transition_reserve_tokens" in app
    assert "reasoning end markers" in app
    assert "function appendFailedTurn(" in chat_context
    assert "incomplete: true" in chat_context
    assert 'savedContent.status === "incomplete"' in app
    assert 'completion?.choices?.[0]?.delta?.incomplete === true' in app
    assert 'completion?.choices?.[0]?.message?.incomplete === true' in app
    assert "def _is_incomplete_chat_result(result: Any) -> bool:" in api
    assert 'status = "incomplete"' in api



def test_chat_composer_supports_local_document_files_alongside_images_and_library():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")

    assert 'for="chat-file-input"' in html
    assert "Add files</label>" in html
    assert 'id="chat-file-input"' in html
    assert 'accept=".txt,.md,.markdown,.pdf,text/plain,text/markdown,application/pdf"' in html
    assert 'id="chat-file-note"' in html
    assert "128 KiB of extracted text total" in html
    assert "MAX_CHAT_LIBRARY_BYTES" in app
    assert "sha256Text(contentText) !== metadata.sha256" in app
    assert "Could not add every selected file to chat" in app
    assert 'api("/v1/library", {' in app
    assert '"/extract"' in app
    assert "pendingLibraryDocs = [...pendingLibraryDocs, ...additions]" in app
    assert '"chat-file-input"' in app
    assert "control.disabled = Boolean(locked)" in app
    assert 'byId("chat-file-input").value = "";' in app
    assert "saved to the Library" in app


def test_dashboard_offers_cancellation_for_queued_and_running_requests():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert 'if (["queued", "running"].includes(request.status))' in app
    assert 'actionButton("Cancel", "cancel", String(request.request_id), "danger")' in app
    assert 'Request cooperative cancellation of this running request.' in app
    assert 'Cancel this request before it starts.' in app
    assert '"/v1/requests/" + requestId + "/" + action' in app


def test_model_load_progress_announces_lifecycle_updates_accessibly():
    dialog = (
        Path(__file__).parents[1] / "vramd" / "web" / "confirmation-dialog.js"
    ).read_text(encoding="utf-8")

    assert 'dialog.setAttribute("role", current.error ? "alert" : "status")' in dialog
    assert 'dialog.setAttribute("aria-live", current.error ? "assertive" : "polite")' in dialog
    assert 'dialog.setAttribute("aria-describedby", "confirmation-message")' in dialog


def test_monitoring_refresh_exposes_busy_state_and_prevents_duplicate_manual_refresh():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    html = (
        Path(__file__).parents[1] / "vramd" / "web" / "index.html"
    ).read_text(encoding="utf-8")

    assert 'const refreshButton = byId("monitoring-refresh");' in app
    assert 'refreshButton.disabled = true;' in app
    assert 'refreshButton.textContent = "Refreshing…";' in app
    assert 'refreshButton.setAttribute("aria-busy", "true");' in app
    assert 'monitoringView.setAttribute("aria-busy", "true");' in app
    assert 'refreshStatus.textContent = "Refreshing monitoring and operational data…";' in app
    assert 'refreshButton.disabled = applicationShutdown;' in app
    assert 'refreshButton.textContent = applicationShutdown ? "Application closed" : "Refresh now";' in app
    assert 'refreshButton.removeAttribute("aria-busy");' in app
    assert 'monitoringView.removeAttribute("aria-busy");' in app
    assert 'id="monitoring-refresh" class="button secondary" type="button">Refresh now</button>' in html



def test_request_details_expose_reasoning_budget_completion_reason_and_usage():
    root = Path(__file__).parents[1] / "vramd" / "web"
    app = (root / "app.js").read_text(encoding="utf-8")
    css = (root / "style.css").read_text(encoding="utf-8")

    assert ".request-details summary { color: #c3d0df; font-size: 13px;" in css
    assert ".request-detail-body { color: #c0cad7; font-size: 13px; line-height: 1.65;" in css
    assert ".request-details[open] summary { color: var(--accent);" in css
    assert 'request.reasoning_budget_tokens !== null' in app
    assert '"Thinking budget: " + number(request.reasoning_budget_tokens) + " tokens"' in app
    assert 'request.result?.finish_reason' in app
    assert 'request.result.reasoning_text.trim()' in app
    assert '"Outcome: incomplete · reasoning ended without a final answer"' in app
    assert '"Outcome: incomplete · no final answer text was produced"' in app
    assert "const hasReasoning = typeof request.result.reasoning_text === \"string\"" in app
    assert '"Finish reason: " + String(request.result.finish_reason)' in app
    assert 'request.result.prompt_tokens' in app
    assert 'request.result.completion_tokens' in app
    assert 'const promptUsage = request.result.prompt_tokens == null' in app
    assert 'const completionUsage = request.result.completion_tokens == null' in app
    assert '"Usage: " + promptUsage + " prompt · "' in app
    assert 'number(request.result.completion_tokens)' in app



def test_request_details_do_not_present_missing_token_usage_as_zero():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert 'const promptUsage = request.result.prompt_tokens == null' in app
    assert 'const completionUsage = request.result.completion_tokens == null' in app
    assert '? "unavailable" : number(request.result.prompt_tokens)' in app
    assert '? "unavailable" : number(request.result.completion_tokens)' in app
    assert '"Usage: " + promptUsage + " prompt · "' in app



def test_monitoring_auto_refresh_does_not_reannounce_success_every_poll():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "function refresh(forceConfig = false, announce = false)" in app
    assert "async function performRefresh(forceConfig = false, announce = false)" in app
    assert "if (refreshPromise) return refreshPromise;" in app
    assert "performRefresh(forceConfig, announce).finally(() =>" in app
    assert "if (refreshStatus && announce)" in app
    assert "else if (announce || freshness.classList.contains(\"request-error\"))" in app
    assert 'refreshStatus.textContent = "Refreshing monitoring and operational data…";' in app
    assert 'byId("monitoring-refresh").addEventListener("click", () => refresh(false, true));' in app
    assert "if (freshness.textContent !== message) freshness.textContent = message;" in app

def test_conversation_history_refresh_ignores_stale_responses():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "let conversationHistoryLoadSequence = 0;" in app
    assert "const loadSequence = ++conversationHistoryLoadSequence;" in app
    assert "if (loadSequence !== conversationHistoryLoadSequence) return;" in app
    assert app.count("if (loadSequence !== conversationHistoryLoadSequence) return;") == 2

def test_saved_message_action_refresh_ignores_results_for_previous_chat():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    start = app.index("  async function refreshLastTurnMessageActions(requestId = null, clientMessageId = null) {")
    end = app.index("\n  async function ", start + 1)
    function = app[start:end]

    assert "const conversationId = activeConversationId;" in function
    assert "const loadSequence = conversationLoadSequence;" in function
    assert "const historySnapshot = chatHistory;" in function
    assert "encodeURIComponent(conversationId)" in function
    assert "activeConversationId !== conversationId" in function
    assert "conversationLoadSequence !== loadSequence" in function
    assert "chatHistory !== historySnapshot" in function


def test_cancelling_edit_restores_pending_branch_prompt_read_only_state():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    start = app.index("  function cancelEditingSavedMessage() {")
    end = app.index("\n  async function createBranchAndResubmit", start)
    function = app[start:end]

    assert 'byId("chat-input").value = editingConversationMessage.previousDraft;' in function
    assert 'byId("chat-input").readOnly = Boolean(pendingBranchTurn);' in function
    assert function.count('byId("chat-input").readOnly = Boolean(pendingBranchTurn);') == 1
    assert "setComposerEditMode(false);" in function


def test_conversation_history_mutations_are_blocked_during_branch_creation():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    start = app.index(
        'byId("conversation-history").addEventListener("click", async (event) => {'
    )
    end = app.index(
        '\n  byId("chat-messages").addEventListener("click"', start
    )
    handler = app[start:end]

    guard = handler.index("if (branchCreationInProgress)")
    preview = handler.index('button[data-preview-conversation]')
    rename = handler.index('button[data-rename-conversation]')
    remove = handler.index('button[data-delete-conversation]')
    active_delete_guard = handler.index("activeConversationId === conversation.id")
    delete_confirmation = handler.index("Delete this conversation and its saved image attachments?")
    api_delete = handler.index('method: "DELETE"')
    assert guard < preview < rename < remove
    assert remove < active_delete_guard < delete_confirmation < api_delete
    assert "Wait for the conversation branch operation to finish" in handler
    assert "await renameSavedConversation(rename.dataset.renameConversation)" in handler
    assert "editingConversationMessage || chatSubmissionInProgress || chatRequestInProgress || conversationLoadPending || imageReadInProgress || libraryReadInProgress" in handler
    assert "or wait for the active chat, conversation restore, or attachment read to finish before deleting this conversation." in handler

    rename_start = app.index("async function renameSavedConversation(")
    rename_end = app.index("\n  async function ", rename_start + 1)
    rename_function = app[rename_start:rename_end]
    assert 'method: "PATCH"' in rename_function
    assert "await refreshConversationHistory();" in rename_function
    assert "focusTarget?.focus();" in rename_function


def test_new_chat_does_not_discard_an_unsaved_saved_prompt_edit():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    start = app.index("  function resetCurrentChat() {")
    end = app.index('\n  byId("new-chat").addEventListener', start)
    function = app[start:end]

    branch_guard = function.index("if (branchCreationInProgress)")
    edit_guard = function.index("if (editingConversationMessage)")
    attachment_guard = function.index("if (imageReadInProgress || libraryReadInProgress)")
    detach_pending = function.index("releasePendingChatSubmissionForNavigation()")
    invalidate_restore = function.index("conversationLoadSequence += 1;")
    clear_pending = function.index("conversationLoadPending = false;")
    reset = function.index("editingConversationMessage = null;")
    assert branch_guard < edit_guard < attachment_guard < detach_pending
    assert detach_pending < invalidate_restore < clear_pending < reset
    assert "Finish or cancel the current prompt edit" in function[edit_guard:attachment_guard]
    assert "Wait for attachments to finish reading" in function[attachment_guard:detach_pending]
    assert "Wait for the message to finish preparing" in function[detach_pending:invalidate_restore]
    assert "chatSubmissionInProgress" not in function
    assert function.count("conversationLoadSequence += 1;") == 1
    assert function.count("conversationLoadPending = false;") == 1


def test_branch_creation_retries_reuse_idempotency_key_for_same_intent():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    branch_start = app.index("async function createBranchAndResubmit")
    branch_end = app.index("\n  function conversationTimestamp", branch_start)
    branch = app[branch_start:branch_end]

    assert "const operationFingerprint = JSON.stringify({" in branch
    assert "source_conversation_id: sourceConversationId" in branch
    assert "content: operation === \"edit\" ? String(editedText || \"\") : null" in branch
    assert "branchOperationRetry?.fingerprint === operationFingerprint" in branch
    assert "branchOperationRetry = {fingerprint: operationFingerprint, operationId};" in branch
    assert branch.index("branchOperationRetry = null;") > branch.index("await loadSavedConversation(createdBranch.id, true)")
    assert "branchOperationRetry = null;" in app[app.index("function cancelEditingSavedMessage"):branch_start]


def test_branch_creation_failure_distinguishes_created_but_unopened_branch():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    branch_start = app.index("async function createBranchAndResubmit")
    branch_end = app.index("\n  function conversationTimestamp", branch_start)
    branch = app[branch_start:branch_end]

    assert "let createdBranch = null;" in branch
    assert "createdBranch = result.data || null;" in branch
    assert 'if (!createdBranch?.id)' in branch
    assert "The branch was created, but could not be opened. It remains available in conversation history." in branch
    assert 'Could not create conversation branch: " + detail' in branch


def test_chat_and_model_lifecycle_actions_are_serialized():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    branch_start = app.index("async function createBranchAndResubmit")
    branch_end = app.index("\n  function conversationTimestamp", branch_start)
    branch = app[branch_start:branch_end]
    assert "|| modelStateChangeInProgress" in branch

    chat_start = app.index('byId("chat-form").addEventListener("submit"')
    chat_end = app.index("\n  function resetCurrentChat()", chat_start)
    chat_submit = app[chat_start:chat_end]
    # Chat requests must be accepted while a model is loading or waking so
    # the scheduler can queue them instead of blocking the WebUI composer.
    assert "modelStateChangeInProgress" not in chat_submit
    assert "Wait for the current model state change to finish before sending" not in chat_submit

    model_start = app.index('byId("view-models").addEventListener("click"')
    model_end = app.index('\n  byId("model-details").addEventListener', model_start)
    model_actions = app[model_start:model_end]
    assert "if (branchCreationInProgress)" in model_actions
    assert 'const changesModelState = ["load", "sleep", "unload", "remove", "projector"].includes(action);' in model_actions
    assert "if (changesModelState) modelStateChangeInProgress = false;" in model_actions

    recovery_start = app.index('byId("recover-worker").addEventListener("click"')
    recovery_end = app.index('\n  byId("topbar-unload").addEventListener', recovery_start)
    recovery = app[recovery_start:recovery_end]
    assert "if (branchCreationInProgress)" in recovery

    unload_start = app.index('byId("topbar-unload").addEventListener("click"')
    unload_end = app.index('\n  byId("app-close").addEventListener', unload_start)
    unload = app[unload_start:unload_end]
    assert "if (branchCreationInProgress)" in unload



def test_pending_branch_prompt_is_restored_when_submission_fails_before_persistence():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    start = app.index('byId("chat-form").addEventListener("submit"')
    end = app.index("\n  function resetCurrentChat()", start)
    submit = app[start:end]

    branch_capture = submit.index("const branchTurn = pendingBranchTurn;")
    persistent_submission = submit.index("persistentTurnSubmitted = true;")
    catch_start = submit.index("} catch (error) {", persistent_submission)
    restore_branch = submit.index("if (!branchTurn)", catch_start)
    restore_content = submit.index("branchTurn.message.content", restore_branch)
    restore_attachments = submit.index("restoreMessageAttachments(branchTurn.message.content)", restore_branch)
    restore_read_only = submit.index("input.readOnly = true;", restore_branch)

    assert branch_capture < persistent_submission < catch_start < restore_branch
    assert restore_content < restore_attachments < restore_read_only
    assert "branchTurn.message.clientMessageId" in submit


def test_submitted_pending_branch_prompt_is_not_left_queued_for_next_turn():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")
    start = app.index("function setChatRequestComposerReady(request)")
    end = app.index("\n  let refreshInProgress", start)
    admission = app[start:end]

    admitted = admission.index("request.admitted = true;")
    clear_pending_turn = admission.index("pendingBranchTurn = null;", admitted)
    clear_composer = admission.index('byId("chat-input").value = "";', clear_pending_turn)
    assert admitted < clear_pending_turn < clear_composer
    assert "pendingBranchTurn?.message?.clientMessageId === request.clientMessageId" in admission


def test_chat_generation_defaults_are_distinct_from_conversation_turn_settings():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")

    assert 'id="chat-config-scope-status"' in html
    assert 'id="chat-use-defaults"' in html
    assert 'id="chat-save-defaults"' in html
    assert "betterVRAMd.chatGenerationDefaults.v1" in app
    assert "window.localStorage.getItem(CHAT_GENERATION_DEFAULTS_KEY)" in app
    assert "window.localStorage.setItem(CHAT_GENERATION_DEFAULTS_KEY" in app
    assert "applyGlobalChatGenerationDefaults();" in app
    assert "Next-request override for this conversation." in app
    assert "Using this conversation's most recently saved turn settings." in app
    assert "Global defaults are unchanged." in app
    assert "Maximum response tokens must be a positive whole number." in app

    reset_start = app.index("function resetCurrentChat()")
    reset_end = app.index('byId("new-chat").addEventListener', reset_start)
    assert "applyGlobalChatGenerationDefaults();" in app[reset_start:reset_end]

    restore_start = app.index("async function loadSavedConversation(")
    restore_end = app.index("\n  function ", restore_start + 10)
    restore = app[restore_start:restore_end]
    assert "latestUserMessage?.generationOptions" in restore
    assert "restoreMessageGenerationOptions(latestUserMessage.generationOptions)" in restore


def test_monitoring_drawer_opens_over_current_view_and_discloses_missing_cpu_metric():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")

    assert 'id="monitoring-drawer-resources-title">CPU / GPU</h3>' in html
    assert "CPU utilization" in html
    assert "Not exposed by the current telemetry API" in html
    assert "The current telemetry API does not expose CPU utilization." in html
    start = app.index("function openMonitoringDrawer()")
    end = app.index("\n  function closeMonitoringDrawer", start)
    assert 'byId("monitoring-drawer").hidden = false;' in app[start:end]
    assert 'byId("monitoring-backdrop").hidden = false;' in app[start:end]
    assert "renderMonitoringDrawer();" in app[start:end]
    assert "activateView(" not in app[start:end]


def test_settings_modal_restores_focus_and_traps_keyboard_navigation():
    root = Path(__file__).parents[1] / "vramd" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")

    assert 'role="dialog" aria-modal="true"' in html
    assert "let settingsReturnFocus = null;" in app
    assert "settingsReturnFocus = document.activeElement;" in app
    assert "returnTarget.focus();" in app
    assert 'if (settingsOpen && event.key === "Tab")' in app
    assert 'event.key !== "Escape"' in app
    assert 'setAttribute("aria-current", "location")' in app


def test_history_date_groups_are_dst_safe_and_pagination_remains_available_during_search():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())" in app
    assert "Date.UTC(date.getFullYear(), date.getMonth(), date.getDate())" in app
    assert 'byId("history-load-more").hidden = !conversationHistoryHasMore;' in app
    assert 'byId("history-load-more").hidden = !conversationHistoryHasMore || Boolean(query);' not in app



def test_dashboard_shutdown_stops_polling_and_suppresses_late_refresh_errors():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert "let shutdownInProgress = false;" in app
    assert "let applicationShutdown = false;" in app
    assert "if (applicationShutdown || shutdownInProgress || refreshInProgress) return;" in app
    # Request pagination must not block the independent monitoring refresh;
    # only merging the refreshed request snapshot is deferred while paging.
    assert "if (requests !== null && !requestPageLoading)" in app
    assert "if (applicationShutdown) return;" in app
    assert "applicationShutdown = true;" in app
    assert "if (!applicationShutdown && !shutdownInProgress) refresh();" in app
    assert 'byId("monitoring-refresh").disabled = true;' in app
    assert 'byId("monitoring-refresh-status").textContent = "Application stopped. Start betterVRAMd to reconnect.";'.strip() in app


def test_dashboard_total_api_disconnect_uses_one_concise_reconnecting_message():
    app = (
        Path(__file__).parents[1] / "vramd" / "web" / "app.js"
    ).read_text(encoding="utf-8")

    assert 'const message = "API unavailable · showing last known data; retrying automatically.";'.strip() in app
    assert 'notice("betterVRAMd API unavailable. Check that it is running; reconnecting automatically.");' in app
    assert 'markResourcesStale("API unavailable; reconnecting automatically.");' in app
    assert 'const message = "Partially updated · stale: " + failures.join(" | ");' in app
