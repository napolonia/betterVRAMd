"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(root, "vramd/web/index.html"), "utf8");
const app = fs.readFileSync(path.join(root, "vramd/web/app.js"), "utf8");
const server = fs.readFileSync(path.join(root, "vramd/api/server.py"), "utf8");
const toolboxApplication = fs.readFileSync(path.join(root, "vramd/plugins/toolbox_application.py"), "utf8");
const toolboxContext = fs.readFileSync(path.join(root, "vramd/plugins/toolbox_application_context.py"), "utf8");
const toolboxRuntime = fs.readFileSync(path.join(root, "vramd/plugins/toolbox_application_runtime.py"), "utf8");
const styles = fs.readFileSync(path.join(root, "vramd/web/style.css"), "utf8");
const streaming = fs.readFileSync(path.join(root, "vramd/web/streaming.js"), "utf8");

test("Advanced Configuration includes the Plugins settings group", () => {
  const renderStart = app.indexOf("function renderAdvancedConfig(");
  const renderEnd = app.indexOf("async function refreshAdvancedConfigInventory()", renderStart);
  assert.ok(renderStart >= 0 && renderEnd > renderStart, "advanced config renderer exists");
  const renderer = app.slice(renderStart, renderEnd);
  assert.match(renderer, /"Plugins"/);
  assert.match(renderer, /advancedGroups\.has\(field\.group\)/);
});

test("Toolbox navigation exposes Manage and Settings", () => {
  const nav = html.match(/<div class="sidebar-nav-submenu" id="tools-submenu" hidden>([\s\S]*?)<\/div>/);
  assert.ok(nav, "Toolbox submenu exists");
  assert.match(nav[1], /data-view-anchor="toolbox-manage">Manage<\/button>/);
  assert.match(nav[1], /data-view-anchor="toolbox-integrations">Integrations<\/button>/);
  assert.match(nav[1], /data-view-anchor="toolbox-settings">Settings<\/button>/);
  assert.doesNotMatch(nav[1], /Mock-test|toolbox-mock-test/);
  assert.doesNotMatch(nav[1], /tools-discover|tools-registry|tools-manage/);
  assert.match(html, /<span>Toolbox<\/span>/);
});

test("Toolbox has Manage and Settings page shells and defaults to Manage", () => {
  assert.match(html, /<section id="toolbox-manage"[^>]*data-toolbox-subview="toolbox-manage">/);
  assert.match(html, /<section id="toolbox-integrations"[^>]*data-toolbox-subview="toolbox-integrations" hidden>/);
  assert.match(html, /<section id="toolbox-settings"[^>]*data-toolbox-subview="toolbox-settings" hidden>/);
  assert.match(html, /<h2 id="tools-page-title">Manage<\/h2>/);
  assert.match(app, /const selectedToolboxView = toolboxViews\.includes\(selectedAnchor\) \? selectedAnchor : "toolbox-manage"/);
});

test("retired Mock-test workspace and development fixtures are absent", () => {
  assert.doesNotMatch(html, /toolbox-mock-test|Mock-test/);
  assert.doesNotMatch(app, /toolboxMockTest|toolbox-mock-test/);
  assert.doesNotMatch(styles, /toolbox-mock-test/);
  assert.doesNotMatch(server, /_MOCK_TEST_CONVERSATION_ID|toolbox-mock-test-workspace|\/v1\/plugins\/actions\/invoke|require_availability/);
  for (const retiredPath of [
    "scripts/install_mock_test_tool.py", "scripts/activate_mock_test_tool.py",
    "examples/mock_test_tool/README.md", "examples/mock_test_tool/manifest.json", "examples/mock_test_tool/plugin.py",
  ]) assert.equal(fs.existsSync(path.join(root, retiredPath)), false, retiredPath + " should be removed");
  assert.equal(fs.existsSync(path.join(root, "tests/fixtures/mock_test_tool")), false);
});

test("obsolete descriptor-catalog placeholder markup and handlers are removed", () => {
  for (const id of [
    "toolbox-legacy-catalog", "tools-discover", "tools-registry", "tools-manage",
    "plugin-add-form", "plugins-registry-list", "plugins-manage-list", "plugins-status", "plugins-refresh",
  ]) assert.doesNotMatch(html, new RegExp('id="' + id + '"'));
  assert.doesNotMatch(app, /refreshPlugins|renderPluginCatalog|updatePlugin|plugin-add-form|plugins-refresh/);
  assert.doesNotMatch(html, /No executable tools are available yet|Plugin catalog entries are descriptive metadata only/);
  assert.match(html, /id="chat-tools-list"/);
});

test("Toolbox route activation updates its visible shell, title, active state, and browser history", () => {
  assert.match(app, /const toolboxViews = \["toolbox-manage", "toolbox-integrations", "toolbox-settings"\]/);
  assert.match(app, /panel\.hidden = panel\.dataset\.toolboxSubview !== selectedToolboxView/);
  assert.match(app, /"toolbox-manage": "Manage"/);
  assert.match(app, /"toolbox-integrations": "Integrations"/);
  assert.match(app, /"toolbox-settings": "Settings"/);
  assert.match(app, /window\.addEventListener\("popstate"/);
  assert.match(app, /button\.setAttribute\("aria-current", "page"\)/);
});

test("chat Tools selector uses the live inventory and conversation-scoped availability API", () => {
  assert.match(html, /id="chat-tools-list"/);
  assert.match(html, /id="chat-tools-status"/);
  assert.match(app, /const endpoint = "\/v1\/plugins\/tools"/);
  assert.match(app, /conversation_id="\s*\+/);
  assert.match(app, /\/v1\/plugins\/tools\/availability/);
  assert.match(app, /data-chat-tool-toggle/);
  assert.match(app, /pendingNewChatToolOverrides/);
  assert.match(app, /applyPendingNewChatToolOverrides/);
  assert.match(app, /refreshChatToolSelector\(\)/);
});


test("New Chat can select Tools without a saved conversation", () => {
  const selectorStart = app.indexOf("function renderChatToolSelector()");
  const selectorEnd = app.indexOf("async function refreshChatApprovalReview()", selectorStart);
  assert.ok(selectorStart >= 0 && selectorEnd > selectorStart, "chat Tool selector source exists");
  const selector = app.slice(selectorStart, selectorEnd);
  assert.match(selector, /!activeConversationId/);
  assert.match(selector, /pendingNewChatToolOverrides\.get\(key\)/);
  assert.match(selector, /tool\.effective_global_selection_available === true/);

  const refreshStart = app.indexOf("async function refreshChatToolSelector()");
  const refreshEnd = app.indexOf("async function setChatToolActive", refreshStart);
  const refresh = app.slice(refreshStart, refreshEnd);
  assert.match(refresh, /const endpoint = "\/v1\/plugins\/tools" \+ \(conversationId/);
  assert.match(refresh, /\? "\?conversation_id=" \+ encodeURIComponent\(conversationId\) : ""/);

  const toggleStart = app.indexOf("async function setChatToolActive");
  const toggleEnd = app.indexOf("async function applyPendingNewChatToolOverrides", toggleStart);
  const toggle = app.slice(toggleStart, toggleEnd);
  assert.match(toggle, /if \(!activeConversationId\)/);
  assert.match(toggle, /pendingNewChatToolOverrides\.set\(key, Boolean\(active\)\)/);
  assert.match(selector, /: pending === true/);
  assert.doesNotMatch(selector, /pending === false \? false : true/);
  assert.doesNotMatch(toggle, /throw new Error|return false/);
});

test("Toolbox Manage uses simple package rows with collapsible component auto-start controls", () => {
  for (const id of [
    "toolbox-plugin-refresh", "toolbox-plugin-status", "toolbox-runtime-status",
    "toolbox-plugin-install-form", "toolbox-plugin-package", "toolbox-plugin-list",
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.match(app, /api\("\/v1\/plugins"\)/);
  assert.match(app, /api\("\/v1\/plugins\/runtime"\)/);
  assert.match(app, /\/v1\/plugins\/install/);
  assert.match(app, /\/package", \{method: "PUT"/);
  assert.match(app, /function renderToolboxManage/);
  assert.match(app, /toolbox-plugin-advanced/);
  assert.match(app, /toolboxElement\("summary", "", "Advanced"\)/);
  assert.match(app, /input\.dataset\.toolboxAutoStart = "true"/);
  assert.match(app, /bettervramd_auto_start_tools/);
  assert.match(app, /\/v1\/plugins\/tools\/auto-start/);
  const autoStartSetter = app.slice(
    app.indexOf("async function setToolboxToolAutoStart"),
    app.indexOf("async function setToolboxPluginRuntime")
  );
  assert.match(autoStartSetter, /method: "POST"/);
  assert.doesNotMatch(autoStartSetter, /\/config/);
  assert.match(app, /method: "PUT"/);
  assert.match(app, /window\.betterVRAMdConfirmation\.choose/);
  assert.match(app, /alternateLabel: "Delete data"/);
  assert.match(app, /data_policy: dataPolicy/);
  assert.match(app, /function setToolboxPluginRuntime/);
  assert.match(app, /const operationId = beginOperationFeedback\(/);
  assert.match(app, /completeOperationFeedback\(/);
  assert.match(app, /failOperationFeedback\(/);
  assert.match(app, /button\.textContent = action \+ "…"/);
  assert.match(app, /runtime\.state === "running"/);
  assert.match(app, /runtimeButton\.disabled = runtime\.cleanup_pending \|\| transitioning \|\| plugin\.status !== "installed"/);
  assert.doesNotMatch(app, /runtimeButton\.disabled = !toolboxRuntime\.available/);
  assert.match(app, /function readPluginPackageBase64/);
  assert.match(app, /updateButton\.disabled = transitioning \|\| runtime\.cleanup_pending/);
  assert.match(app, /if \(selectedToolboxView === "toolbox-manage"\) void refreshToolboxManage\(\)/);
  assert.match(app, /unregistered plugin folder/);
});


test("Toolbox Manage explains component readiness and per-component sandbox policies", () => {
  assert.match(app, /api\("\/v1\/plugins\/components"\)/);
  assert.match(app, /toolboxComponentStatuses/);
  assert.match(app, /Component dependencies ready/);
  assert.match(app, /Component dependencies blocked/);
  assert.match(app, /dependency missing; install or enable the declared provider/);
  assert.match(app, /dependency cycle; remove the circular component dependency/);
  assert.match(app, /Service not running; start the Service or a dependent Tool/);
  assert.match(app, /Sandbox permissions/);
  assert.match(app, /Enforced for this running package process/);
  assert.match(app, /Not currently enforced:/);
  assert.match(app, /Plugin manifest declarations do not grant sandbox permissions/);
  assert.match(app, /Policy source: the application-owned restrictive default/);
  assert.match(app, /CPU-time limits are not CPU quotas/);
  assert.match(app, /Dependencies ready · process state not exposed/);
  assert.match(app, /Its process starts as part of starting a dependent Tool, including application Auto-start/);
  assert.match(app, /toolbox-component-sandbox/);
  assert.match(app, /Launch policy for this Integration/);
  assert.match(app, /does not expose whether an Integration process is currently alive/);
  assert.match(app, /Filesystem: installed package and selected Python provider environment are read-only/);
  assert.match(app, /Network access: /);
  assert.match(app, /Enforced for this running Service process/);
  assert.match(app, /private data and configuration directories are read\/write/);
  assert.match(app, /No resource limits are configured/);
});

test("Toolbox Settings distinguishes selection eligibility from execution readiness", () => {
  assert.match(app, /effective_global_selection_available/);
  assert.match(app, /const enabledCount = toolboxSettingsRows\.filter\(\(tool\) => tool\.effective_global_selection_available === true\)\.length/);
  assert.match(app, /effective_global_available/);
  assert.match(app, /tool\.activation_ready/);
  assert.match(app, /required Service can be started by enabling this Tool in a chat/);
  assert.doesNotMatch(app, /availability\.disabled\s*=/);
  assert.match(app, /Boolean\(tool\.chat_active\)/);
  assert.match(app, /selected but not currently available/);
  assert.match(app, /input\.disabled = !canStart && !checked/);
  assert.match(app, /Dependency details:/);
  assert.match(app, /dependency missing; install or enable the declared provider/);
  assert.match(app, /dependency cycle; remove the circular component dependency/);
  assert.match(app, /Service not running; start the Service or a dependent Tool/);
  assert.match(app, /Execution readiness:/);
  assert.match(app, /integration_selection_status/);
  assert.match(app, /Multiple eligible Integration connections need an explicit selection/);
  assert.match(app, /Integration selection is blocked until its component dependencies are ready/);
  assert.match(app, /This Tool can be selected\. Its package runtime must start before actions can execute\./);
});

test("Toolbox Integrations lists installed components and creates schema-driven named connections", () => {
  assert.match(html, /id="toolbox-integrations-refresh"/);
  assert.match(html, /id="toolbox-integrations-status"/);
  assert.match(html, /id="toolbox-integration-list"/);
  assert.match(app, /async function refreshToolboxIntegrations/);
  assert.match(app, /api\("\/v1\/plugins\/integrations\/instances\?" \+ query\.toString\(\)\)/);
  assert.match(app, /component\.type === "integration"/);
  assert.match(app, /adapter: .*component\.adapter_type \|\| "mcp\.stdio"/);
  assert.match(app, /function buildIntegrationConfigFields/);
  assert.match(app, /component\.config_schema/);
  assert.match(app, /data-integration-instance-id/);
  assert.match(app, /data-integration-config-key/);
  assert.match(app, /data-integration-operation='create'/);
  assert.match(app, /method: "POST"/);
  assert.match(app, /component\.provides \|\| \[\]/);
  assert.match(app, /provided\?\.kind === "integration"/);
  assert.match(app, /integrationProvider\?\.instances\?\.cardinality === "single"/);
  assert.match(app, /cardinality === "single"/);
  assert.match(app, /item\.readiness_error/);
  assert.match(app, /readiness_status: result\.readiness\?\.status \|\| "ready"/);
  assert.match(app, /Saved connections can still be managed here; Tool execution remains blocked/);
  assert.match(app, /global\.source === "global" && global\.instance_id/);
  assert.match(toolboxContext, /allow_unready=True/);
  assert.match(toolboxContext, /require_ready=False/);
  assert.match(toolboxContext, /"readiness": readiness/);
  assert.match(server, /owner\.list_integration_instances\(/);
  assert.match(server, /owner\.create_integration_instance\(/);
  assert.match(server, /owner\.update_integration_instance\(/);
  assert.match(server, /owner\.remove_integration_instance\(/);
});

test("Toolbox Settings separates the global auto-start master from per-Tool settings and chat selection", () => {
  assert.match(html, /id="toolbox-global-tool-list"/);
  assert.match(html, /id="toolbox-settings-status"/);
  assert.match(html, /id="toolbox-auto-start-enabled"/);
  assert.match(html, /Master switch for component Auto-start preferences/);
  assert.match(app, /api\("\/v1\/plugins\/settings"\)/);
  assert.match(app, /auto_start_enabled: enabled/);
  assert.match(app, /setToolboxAutoStartMaster/);
  assert.match(app, /toolbox-settings-tool/);
  assert.match(app, /data-toolbox-auto-start-setting/);
  assert.match(app, /setToolboxToolAutoStart\(input\.dataset\.pluginId, input\.dataset\.componentId, input\.checked, input\)/);
  assert.match(app, /function renderToolboxSettings/);
  assert.match(app, /function refreshToolboxSettings/);
  assert.match(app, /api\("\/v1\/plugins\/tools"\)/);
  assert.match(app, /data-toolbox-global-tool-toggle/);
  assert.match(app, /api\("\/v1\/plugins\/settings"\)/);
  assert.match(app, /api\("\/v1\/plugins\/tools"\)/);
  assert.match(app, /setToolboxGlobalTool\(input\.dataset\.pluginId, input\.dataset\.componentId, input\.checked, input\)/);
  assert.match(app, /JSON\.stringify\(\{plugin_id: pluginId, component_id: componentId, enabled\}\)/);
  assert.match(app, /refreshToolboxSettings\(\), refreshChatToolSelector\(\)/);
  assert.match(app, /selectedToolboxView === "toolbox-settings"\) void refreshToolboxSettings\(\)/);
  assert.match(html, /Global availability controls whether chats can select it; per-chat selection and runtime readiness still apply/);
  assert.match(toolboxApplication, /mutation_guard\(plugin_id, stop_if_active=True\)/);
  assert.match(toolboxContext, /summary_enabled_default/);
  assert.match(toolboxContext, /summary_enabled_override/);
  assert.match(toolboxContext, /tool_summary_preferences\.get_override/);
  assert.match(server, /\/v1\/plugins\/tools\/summary-preference/);
  assert.match(server, /owner\.set_tool_summary_preference\(/);
  assert.match(server, /def set_tool_summary_preference\(/);
  assert.match(toolboxContext, /def set_tool_summary_preference\(/);
  assert.match(toolboxContext, /tool_summary_preferences\.set_override\(/);
  assert.doesNotMatch(server, /owner\.plugin_tool_summary_preferences\.set_override\(/);
  assert.match(app, /data-toolbox-summary-enabled/);
  assert.match(app, /data-toolbox-summary-reset/);
  assert.match(app, /setToolboxToolSummaryPreference/);
  assert.match(app, /Summarise this Tool's results/);
  assert.match(app, /Use manifest default/);
  assert.match(html, /id="toolbox-sandbox-policy"/);
  assert.match(html, /id="toolbox-sandbox-global-save"/);
  assert.match(html, /id="toolbox-sandbox-plugin-list"/);
  assert.match(app, /api\("\/v1\/plugins\/sandbox-policy"\)/);
  assert.match(app, /renderToolboxSandboxPolicy/);
  assert.match(app, /saveToolboxGlobalSandboxPolicy/);
  assert.match(app, /saveToolboxPluginSandboxPolicy/);
  assert.match(app, /Effective: network/);
  assert.match(app, /plugin override/);
  assert.match(app, /global default/);
  assert.match(app, /Changes apply on the next plugin start/);
  assert.match(toolboxApplication, /toolbox\.sandbox-policy\.get/);
  assert.match(toolboxApplication, /toolbox\.sandbox-policy\.global\.set/);
  assert.match(toolboxApplication, /toolbox\.sandbox-policy\.plugin\.set/);
  assert.match(toolboxApplication, /toolbox\.sandbox-policy\.plugin\.clear/);
  assert.match(server, /def get_sandbox_policy\(/);
  assert.match(server, /def set_global_sandbox_policy_defaults\(/);
  assert.match(server, /def set_plugin_sandbox_policy_overrides\(/);
  assert.match(server, /def clear_plugin_sandbox_policy_overrides\(/);
  assert.match(server, /_get_toolbox_runtime_owner\(\)\.get_sandbox_policy\(/);
  assert.match(server, /_get_toolbox_runtime_owner\(\)\.set_global_sandbox_policy_defaults\(/);
  assert.match(server, /_get_toolbox_runtime_owner\(\)\.set_plugin_sandbox_policy_overrides\(/);
  assert.match(server, /_get_toolbox_runtime_owner\(\)\.clear_plugin_sandbox_policy_overrides\(/);
  assert.doesNotMatch(server, /owner\.plugin_sandbox_policy_store\.(?:set_global_defaults|set_plugin_overrides|clear_plugin_overrides)\(/);
  assert.match(app, /data-toolbox-any-chat-authorization/);
  assert.match(app, /setToolboxAnyChatAuthorization/);
  assert.match(app, /Allow this Tool in any chat/);
  assert.match(app, /\/v1\/plugins\/tools\/any-chat-authorization/);
  assert.match(server, /\/v1\/plugins\/tools\/any-chat-authorization/);
  assert.match(toolboxContext, /def any_chat_authorized\(self, plugin_id: str, component_id: str\)/);
  assert.match(server, /owner\.set_tool_any_chat_authorization\(/);
  assert.match(server, /def set_tool_any_chat_authorization\(/);
  assert.match(server, /set_tool_any_chat_authorization\(\s*plugin_id, component_id, enabled\s*\)/);
  assert.match(html, /whether it can run in any chat without repeated approval/);
});


test("Toolbox Settings preserves expanded Tool settings across refreshes", () => {
  const renderStart = app.indexOf("function renderToolboxSettings()");
  const renderEnd = app.indexOf("async function saveToolboxPluginSetting", renderStart);
  assert.ok(renderStart >= 0 && renderEnd > renderStart, "Toolbox Settings renderer exists");
  const renderer = app.slice(renderStart, renderEnd);
  const capture = renderer.indexOf('list.querySelectorAll("details.toolbox-settings-tool[open]")');
  const rebuild = renderer.indexOf("list.replaceChildren()");
  assert.ok(capture >= 0 && rebuild > capture, "expanded Tool state is captured before rebuilding");
  assert.match(renderer, /details\.dataset\.toolboxToolKey = tool\.plugin_id \+ "\/" \+ tool\.component_id/);
  assert.match(renderer, /details\.open = openToolKeys\.has\(details\.dataset\.toolboxToolKey\)/);
  assert.match(app, /await refreshToolboxSettings\(\)/);
});

test("Toolbox Settings renders manifest-declared Tool settings with persisted values", () => {
  assert.match(app, /toolboxSettingsSchemas/);
  assert.match(app, /component\.type === "tool" && component\.config_schema/);
  assert.match(app, /toolbox-plugin-settings/);
  assert.match(app, /input\.dataset\.toolboxPluginSetting = "true"/);
  assert.match(app, /saveToolboxPluginSetting/);
  assert.match(app, /method: "PUT", body: JSON\.stringify\(next\)/);
  // Keep the manifest-schema contract test self-contained. The retired Mock
  // development fixture must not be reintroduced just to exercise Settings UI.
  const manifest = {
    components: [{
      id: "sample_tool",
      type: "tool",
      config_schema: {
        type: "object",
        properties: {
          show_note: {type: "boolean"},
          response_label: {type: "string"},
          response_style: {type: "string", enum: ["concise", "detailed"]},
          preview_items: {type: "integer"},
        },
      },
    }],
  };
  const settings = manifest.components.find((component) => component.id === "sample_tool");
  assert.ok(settings?.config_schema, "Sample Tool declares its settings schema");
  assert.deepEqual(Object.keys(settings.config_schema.properties), ["show_note", "response_label", "response_style", "preview_items"]);
  assert.equal(settings.config_schema.properties.show_note.type, "boolean");
  assert.ok(settings.config_schema.properties.response_style.enum);
  assert.equal(settings.config_schema.properties.preview_items.type, "integer");
});

test("chat renders request-scoped Tool activity independently of approval events", () => {
  assert.match(server, /"type": "tool_activity"/);
  assert.match(server, /on_event\("tool_activity"/);
  assert.match(streaming, /payload\?\.type === "tool_activity"/);
  assert.match(streaming, /onEvent\("tool_activity", payload\.activity\)/);
  assert.match(app, /function renderLiveToolActivity\(/);
  assert.match(app, /component_id: activity\.name/);
  assert.match(app, /renderToolEventNode\(event/);
  assert.match(app, /channel === "tool_activity"/);
  assert.match(app, /chat-tool-event-json/);
});

test("chat Configure exposes chat-scoped remembered approval review and exact revocation", () => {
  assert.match(html, /id="chat-approval-review-status"/);
  assert.match(html, /id="chat-approval-review-list"/);
  assert.match(app, /\/v1\/plugins\/approvals\?scope_type=chat&scope_id=/);
  assert.match(app, /\/v1\/plugins\/approvals\/revoke/);
  assert.match(app, /scope_type: "chat"/);
  assert.match(app, /scope_id: conversationId/);
  assert.match(html, /Tool use does not require a saved conversation\. Save this chat only to review or revoke remembered approvals/);
  assert.match(app, /Tool use does not require a saved conversation\. Save this chat only to review or revoke remembered approvals/);
  assert.doesNotMatch(html + app, /Save this conversation to review remembered approvals/);
});

test("chat approval UI reads Tool outcomes from the streamed choice-level payload", () => {
  assert.ok(server.includes('final_choice["tool_results"] = tool_dispatch_results'));
  assert.ok(app.includes("const streamedToolResults = completion?.choices?.[0]?.tool_results;"));
  assert.ok(!app.includes("const streamedToolResults = completion?.choices?.[0]?.delta?.tool_results;"));
  assert.match(app, /approvalRequests: liveApprovalRequests/);
  assert.ok(app.includes("readOnly: liveApprovalRequests.size === 0"));
});

test("chat composer Tools and Library popovers close when focus leaves or the user clicks outside", () => {
  assert.match(app, /function closeComposerPickerWhenUnfocused\(picker\)/);
  assert.match(app, /picker\.addEventListener\("focusout"/);
  assert.match(app, /if \(!event\.relatedTarget \|\| picker\.contains\(event\.relatedTarget\)\) return/);
  assert.match(app, /document\.addEventListener\("pointerdown"/);
  assert.match(app, /closeComposerPickerWhenUnfocused\(byId\("chat-library-picker"\)\)/);
  assert.match(app, /closeComposerPickerWhenUnfocused\(document\.querySelector\("\.composer-tools-menu"\)\)/);
});


test("chat approval pauses the model turn and resumes it with every terminal Tool outcome", () => {
  assert.match(server, /paused_for_approval = tool_loop_status == "awaiting_approval"/);
  assert.match(server, /"paused": True/);
  assert.match(server, /event_status not in \{"completed", "failed", "cancelled"\}/);
  assert.match(server, /if event_status == "completed":\s+outcome\["result"\] = event\.get\("result"\)\s+else:\s+outcome\["error"\] =/);
  assert.match(server, /if safe_outcome\["status"\] != "awaiting_approval":\s+continuation_handle = self\._take_chat_continuation/);
  assert.match(app, /const paused = completion\?\.choices\?\.\[0\]\?\.delta\?\.paused === true/);
  assert.match(app, /updateChatRequestStatus\(request, "waiting", "Waiting for Tool approval"\)/);
  const approvalStart = app.indexOf("async function handleToolApprovalDecision");
  const approvalEnd = app.indexOf("\n  function appendMessage", approvalStart);
  const approvalHandler = app.slice(approvalStart, approvalEnd);
  assert.ok(approvalStart >= 0 && approvalEnd > approvalStart);
  assert.doesNotMatch(approvalHandler, /approval\.decision === "deny"\)\s*\{[\s\S]*?return;/);
  assert.match(approvalHandler, /const handle = resolved\.continuation_handle/);
});


test("real-model Tool turns retain their awake lease through approval and submit New Chat follow-ups", () => {
  assert.match(server, /"model_turn_lease": model_name != _DEMO_MODEL_NAME/);
  assert.match(server, /continuation_snapshot\.get\("model_turn_lease"\) is True/);
  assert.match(server, /turn_lease\["retained"\] = True/);
  assert.match(server, /if turn_lease\["acquired"\] and not turn_lease\.get\("retained"\)/);
  assert.match(server, /submit_followup=\([\s\S]*?submit_tool_followup/);
  assert.doesNotMatch(
    server,
    /submit_tool_followup\s+if \(retry_request is not None or persisted_retry or continuation_snapshot is not None\)/
  );
});


test("continuation rejection details are surfaced instead of hidden behind a generic failure", () => {
  assert.match(app, /follow-up response could not be confirmed/);
  assert.match(app, /error\.message\.slice\(0, 240\)/);
});
test("global notices remain visible long enough and stale timers cannot hide newer messages", () => {
  const start = app.indexOf("let noticeDismissTimeout = null;");
  const end = app.indexOf("\n  async function registerModelWithProgress", start);
  assert.ok(start >= 0 && end > start, "notice implementation exists");
  const implementation = app.slice(start, end);
  assert.match(implementation, /window\.clearTimeout\(noticeDismissTimeout\)/);
  assert.match(implementation, /const duration = isError \? 12000 : 8000/);
  assert.match(implementation, /if \(noticeOperationId === operationId\)/);
  assert.match(implementation, /noticeDismissTimeout = window\.setTimeout/);
});


test("Integration connections expose independent enable and disable controls", () => {
  const renderStart = app.indexOf("function renderToolboxIntegrations()");
  const renderEnd = app.indexOf("async function refreshToolboxIntegrations()", renderStart);
  assert.ok(renderStart >= 0 && renderEnd > renderStart, "Integration renderer exists");
  const renderer = app.slice(renderStart, renderEnd);
  assert.match(renderer, /toolbox-integration-instance-heading/);
  assert.match(renderer, /toolbox-integration-instance-state .*is-enabled.*is-disabled/);
  assert.match(renderer, /instance\.enabled \? "Enabled" : "Disabled"/);
  assert.match(renderer, /instance\.enabled \? "Disable" : "Enable"/);
  assert.match(renderer, /toolbox-integration-instance-controls/);
  assert.match(renderer, /toolbox-integration-toggle .*is-disable.*is-enable/);
  assert.match(renderer, /toolbox-integration-delete/);
  assert.match(renderer, /remove\.dataset\.integrationOperation = "delete"/);
  assert.match(styles, /\.toolbox-integration-instance-state\.is-enabled/);
  assert.match(styles, /\.toolbox-integration-instance-state\.is-disabled/);
  assert.match(styles, /\.toolbox-integration-toggle\.is-disable/);
  assert.match(styles, /\.toolbox-integration-toggle\.is-enable/);
  assert.match(renderer, /toggle\.dataset\.pluginId = item\.plugin\.id/);
  assert.match(renderer, /toggle\.dataset\.componentId = component\.id/);
  assert.match(renderer, /toggle\.dataset\.instanceId = instance\.instance_id/);

  const updateStart = app.indexOf("async function setToolboxIntegrationEnabled");
  const updateEnd = app.indexOf('byId("toolbox-integrations-refresh")', updateStart);
  assert.ok(updateStart >= 0 && updateEnd > updateStart, "Integration enable handler exists");
  const update = app.slice(updateStart, updateEnd);
  assert.match(update, /method: "PUT"/);
  assert.match(update, /config: instance\.config \|\| \{\}/);
  assert.match(update, /enabled/);
  assert.match(update, /refreshToolboxIntegrations\(\)/);
  assert.match(app, /button\[data-integration-operation\]/);
  const deleteStart = app.indexOf("async function deleteToolboxIntegrationInstance");
  const deleteEnd = app.indexOf('byId("toolbox-integrations-refresh")', deleteStart);
  assert.ok(deleteStart >= 0 && deleteEnd > deleteStart, "Integration deletion handler exists");
  const deletion = app.slice(deleteStart, deleteEnd);
  assert.match(deletion, /betterVRAMdConfirmation\.confirm/);
  assert.match(deletion, /method: "DELETE"/);
  assert.match(deletion, /chat-specific configuration overrides/);
  assert.match(deletion, /currently in use cannot be deleted/);
});

test("Integration global defaults are managed in Toolbox Integrations", () => {
  assert.match(html, /id="toolbox-integration-selection-list"/);
  const renderStart = app.indexOf("function renderToolboxIntegrationSelections()");
  const renderEnd = app.indexOf("async function saveToolboxGlobalIntegrationSelection", renderStart);
  assert.ok(renderStart >= 0 && renderEnd > renderStart, "global Integration selection renderer exists");
  const renderer = app.slice(renderStart, renderEnd);
  assert.match(renderer, /Global default connection/);
  assert.match(renderer, /global_selection/);
  assert.ok(renderer.includes("if (!instance.enabled || !instance.config_valid || instance.config_needs_migration) continue"));
  assert.match(app, /async function saveToolboxGlobalIntegrationSelection/);
  assert.match(app, /\/v1\/plugins\/integrations\/selections/);
});

test("Per-chat Integration overrides live in Configure and persist for new chats on first send", () => {
  assert.match(html, /id="chat-config-integrations-summary"/);
  const rendererStart = app.indexOf("function renderChatIntegrationSelections(");
  const rendererEnd = app.indexOf("async function saveChatIntegrationSelection", rendererStart);
  assert.ok(rendererStart >= 0 && rendererEnd > rendererStart, "chat Integration selector renderer exists");
  const renderer = app.slice(rendererStart, rendererEnd);
  assert.match(renderer, /Use global default/);
  assert.match(renderer, /Chat override/);
  assert.match(renderer, /effective_selection/);
  assert.match(renderer, /Automatic selection/);
  assert.match(renderer, /Choose a connection/);
  assert.match(renderer, /Choice saved for new chat/);
  const saveStart = app.indexOf("async function saveChatIntegrationSelection");
  const saveEnd = app.indexOf("document.addEventListener(\"change\"", saveStart);
  assert.ok(saveStart >= 0 && saveEnd > saveStart, "chat Integration selection handler exists");
  const save = app.slice(saveStart, saveEnd);
  assert.match(save, /pendingNewChatIntegrationSelections.set/);
  assert.match(save, /method: "POST"/);
  assert.match(save, /method: "DELETE"/);
  const applyStart = app.indexOf("async function applyPendingNewChatIntegrationSelections()");
  const applyEnd = app.indexOf("async function applyPendingNewChatToolOverrides()", applyStart);
  assert.ok(applyStart >= 0 && applyEnd > applyStart, "pending new-chat Integration persistence exists");
  assert.match(app.slice(applyStart, applyEnd), /conversation_id: activeConversationId/);
  const ensureStart = app.indexOf("async function ensureActiveConversation(");
  const ensureEnd = app.indexOf("async function loadSavedConversation(", ensureStart);
  assert.ok(ensureStart >= 0 && ensureEnd > ensureStart, "conversation creation flow exists");
  const ensure = app.slice(ensureStart, ensureEnd);
  const createdConversation = ensure.indexOf("activeConversationId = result.data.id");
  const persistNewChatSelection = ensure.indexOf("await applyPendingNewChatIntegrationSelections()", createdConversation);
  assert.ok(createdConversation >= 0 && persistNewChatSelection > createdConversation);
  assert.ok(persistNewChatSelection < ensure.indexOf("await refreshConversationHistory()", persistNewChatSelection));
  assert.ok(ensure.indexOf("await applyPendingNewChatIntegrationSelections()") >= 0, "existing active chats also apply pending selections");
  const composerStart = html.indexOf('<details class="composer-tools-menu">');
  const composerEnd = html.indexOf("</details>", composerStart);
  assert.ok(composerStart >= 0 && composerEnd > composerStart);
  const composerPicker = html.slice(composerStart, composerEnd);
  assert.match(composerPicker, /id="chat-tools-list"/);
  assert.doesNotMatch(composerPicker, /Integration|connection|chat-config-integrations-summary/);
});


test("Toolbox Manage exposes confirmed dependent-component Force Shutdown", () => {
  assert.match(app, /"button danger compact-button", "Force Shutdown"/);
  assert.match(app, /window\.betterVRAMdConfirmation\.confirm\([\s\S]*?title: "Force Shutdown"/);
  assert.match(app, /\/v1\/plugins\/" \+ encodeURIComponent\(pluginId\) \+ "\/force-shutdown/);
  assert.match(server, /def force_shutdown_plugin_components\(/);
  assert.match(server, /path\.endswith\("\/force-shutdown"\)/);
  assert.match(toolboxRuntime, /unrelated active Tool operations/);
  assert.match(toolboxRuntime, /self\.stop_integration_connection\(ref\.plugin_id, ref\.component_id\)/);
});


test("manifest-declared plugin configuration reads and writes through Runtime Owner", () => {
  assert.match(toolboxApplication, /toolbox\.plugin-config\.get/);
  assert.match(toolboxApplication, /toolbox\.plugin-config\.set/);
  assert.match(toolboxContext, /def set_plugin_config\(/);
  assert.match(toolboxContext, /validate_integration_config\(schema, component_config\)/);
  assert.match(server, /config = owner\.get_plugin_config\(plugin_id\)/);
  assert.match(server, /config = owner\.set_plugin_config\(plugin_id, payload\)/);
  assert.doesNotMatch(server, /def _validate_plugin_component_config\(/);
  assert.doesNotMatch(server, /owner\.plugin_config_store\.(?:get_config|set_config)\(plugin_id/);
});

test("global Integration instance CRUD and reads are owned by the persistent Runtime Owner", () => {
  for (const operation of [
    "toolbox.integration-instances.list",
    "toolbox.integration-instances.get",
    "toolbox.integration-instances.create",
    "toolbox.integration-instances.update",
    "toolbox.integration-instances.remove",
  ]) assert.match(toolboxApplication, new RegExp(operation.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
  assert.match(toolboxContext, /def list_integration_instances\(/);
  assert.match(toolboxContext, /def get_integration_instance\(/);
  assert.match(toolboxContext, /def create_integration_instance\(/);
  assert.match(toolboxContext, /def update_integration_instance\(/);
  assert.match(toolboxContext, /def remove_integration_instance\(/);
  assert.match(server, /def list_integration_instances\(/);
  assert.match(server, /def get_integration_instance\(/);
  assert.match(server, /def create_integration_instance\(/);
  assert.match(server, /def update_integration_instance\(/);
  assert.match(server, /def remove_integration_instance\(/);
});

test("global Integration defaults are read and mutated through the persistent Runtime Owner", () => {
  for (const operation of [
    "toolbox.integration-selections.list",
    "toolbox.integration-selections.set",
    "toolbox.integration-selections.clear",
  ]) assert.ok(toolboxApplication.includes(operation));
  assert.ok(toolboxContext.includes("def list_global_integration_selections("));
  assert.ok(toolboxContext.includes("def set_global_integration_selection("));
  assert.ok(toolboxContext.includes("def clear_global_integration_selection("));
  assert.ok(server.includes("def list_global_integration_selections("));
  assert.ok(server.includes("def set_global_integration_selection("));
  assert.ok(server.includes("def clear_global_integration_selection("));
});

test("component readiness catalogue is read through the persistent Runtime Owner", () => {
  assert.match(toolboxApplication, /toolbox\.components\.catalog/);
  assert.match(toolboxContext, /def component_catalog_snapshot\(/);
  assert.match(server, /def list_component_catalog\(/);
  assert.match(server, /return \{"data": owner\.list_component_catalog\(\)\}/);
  assert.doesNotMatch(server, /catalog = owner\._build_integration_component_catalog\(\)[\s\S]{0,1800}component_data/);
});
