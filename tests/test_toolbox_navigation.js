"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(root, "vramd/web/index.html"), "utf8");
const app = fs.readFileSync(path.join(root, "vramd/web/app.js"), "utf8");
const server = fs.readFileSync(path.join(root, "vramd/api/server.py"), "utf8");
const streaming = fs.readFileSync(path.join(root, "vramd/web/streaming.js"), "utf8");

test("Advanced Configuration includes the Plugins settings group", () => {
  const renderStart = app.indexOf("function renderAdvancedConfig(config, inventory)");
  const renderEnd = app.indexOf("async function refreshAdvancedConfigInventory()", renderStart);
  assert.ok(renderStart >= 0 && renderEnd > renderStart, "advanced config renderer exists");
  const renderer = app.slice(renderStart, renderEnd);
  assert.match(renderer, /"Plugins"/);
  assert.match(renderer, /advancedGroups\.has\(field\.group\)/);
});

test("Toolbox navigation exposes only Manage, Settings, and Mock-test", () => {
  const nav = html.match(/<div class="sidebar-nav-submenu" id="tools-submenu" hidden>([\s\S]*?)<\/div>/);
  assert.ok(nav, "Toolbox submenu exists");
  assert.match(nav[1], /data-view-anchor="toolbox-manage">Manage<\/button>/);
  assert.match(nav[1], /data-view-anchor="toolbox-settings">Settings<\/button>/);
  assert.match(nav[1], /data-view-anchor="toolbox-mock-test">Mock-test<\/button>/);
  assert.doesNotMatch(nav[1], /tools-discover|tools-registry|tools-manage/);
  assert.match(html, /<span>Toolbox<\/span>/);
});

test("Toolbox has three distinct page shells and defaults to Manage", () => {
  assert.match(html, /<section id="toolbox-manage"[^>]*data-toolbox-subview="toolbox-manage">/);
  assert.match(html, /<section id="toolbox-settings"[^>]*data-toolbox-subview="toolbox-settings" hidden>/);
  assert.match(html, /<section id="toolbox-mock-test"[^>]*data-toolbox-subview="toolbox-mock-test" hidden>/);
  assert.match(html, /<h2 id="tools-page-title">Manage<\/h2>/);
  assert.match(app, /const selectedToolboxView = toolboxViews\.includes\(selectedAnchor\) \? selectedAnchor : "toolbox-manage"/);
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
  assert.match(app, /const toolboxViews = \["toolbox-manage", "toolbox-settings", "toolbox-mock-test"\]/);
  assert.match(app, /panel\.hidden = panel\.dataset\.toolboxSubview !== selectedToolboxView/);
  assert.match(app, /"toolbox-manage": "Manage"/);
  assert.match(app, /"toolbox-settings": "Settings"/);
  assert.match(app, /"toolbox-mock-test": "Mock-test"/);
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
  assert.match(selector, /tool\.global_enabled && tool\.dependencies_ready/);

  const refreshStart = app.indexOf("async function refreshChatToolSelector()");
  const refreshEnd = app.indexOf("async function setChatToolActive", refreshStart);
  const refresh = app.slice(refreshStart, refreshEnd);
  assert.match(refresh, /const endpoint = "\/v1\/plugins\/tools" \+ \(conversationId/);
  assert.match(refresh, /\? "\?conversation_id=" \+ encodeURIComponent\(conversationId\) : ""/);

  const toggleStart = app.indexOf("async function setChatToolActive");
  const toggleEnd = app.indexOf("async function applyPendingNewChatToolOverrides", toggleStart);
  const toggle = app.slice(toggleStart, toggleEnd);
  assert.match(toggle, /if \(!activeConversationId\)/);
  assert.match(toggle, /pendingNewChatToolOverrides\.set\(key, false\)/);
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
  assert.match(app, /method: "PUT"/);
  assert.match(app, /JSON\.stringify\(config\)/);
  assert.match(app, /window\.betterVRAMdConfirmation\.choose/);
  assert.match(app, /alternateLabel: "Delete data"/);
  assert.match(app, /data_policy: dataPolicy/);
  assert.match(app, /function setToolboxPluginRuntime/);
  assert.match(app, /runtime\.state === "running"/);
  assert.match(app, /function readPluginPackageBase64/);
  assert.match(app, /updateButton\.disabled = transitioning \|\| runtime\.cleanup_pending/);
  assert.match(app, /if \(selectedToolboxView === "toolbox-manage"\) void refreshToolboxManage\(\)/);
  assert.match(app, /unregistered plugin folder/);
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
  assert.match(html, /These controls do not automatically activate a Tool in a conversation/);
  assert.match(server, /mutation_guard\(plugin_id, stop_if_active=True\)/);
});


test("Toolbox Settings renders manifest-declared plugin settings with persisted values", () => {
  assert.match(app, /toolboxSettingsSchemas/);
  assert.match(app, /component\.type === "tool" && component\.config_schema/);
  assert.match(app, /toolbox-plugin-settings/);
  assert.match(app, /input\.dataset\.toolboxPluginSetting = "true"/);
  assert.match(app, /saveToolboxPluginSetting/);
  assert.match(app, /method: "PUT", body: JSON\.stringify\(next\)/);
  const manifest = JSON.parse(fs.readFileSync(path.join(root, "examples/mock_test_tool/manifest.json"), "utf8"));
  const settings = manifest.components.find((component) => component.id === "test_tool");
  assert.ok(settings?.config_schema, "Mock-test Tool declares its settings schema");
  assert.deepEqual(Object.keys(settings.config_schema.properties), ["show_fixture_note", "response_label", "response_style", "preview_items"]);
  assert.equal(settings.config_schema.properties.show_fixture_note.type, "boolean");
  assert.ok(settings.config_schema.properties.response_style.enum);
  assert.equal(settings.config_schema.properties.preview_items.type, "integer");
});

test("Mock-test is an isolated direct action runner using the trusted invocation and approval APIs", () => {
  for (const id of [
    "toolbox-mock-test-context", "toolbox-mock-test-refresh", "toolbox-mock-test-form",
    "toolbox-mock-test-plugin", "toolbox-mock-test-component", "toolbox-mock-test-action",
    "toolbox-mock-test-arguments", "toolbox-mock-test-run", "toolbox-mock-test-result",
  ]) assert.match(html, new RegExp('id="' + id + '"'));
  assert.doesNotMatch(html, /isolated test workflow is not implemented/);
  assert.match(app, /function refreshToolboxMockTest/);
  assert.match(app, /function toolboxMockTestComponents/);
  assert.match(app, /api\("\/v1\/plugins\/actions\/invoke"/);
  assert.match(app, /api\("\/v1\/plugins\/approvals\/resolve"/);
  assert.match(app, /"allow_once"/);
  assert.match(app, /"remember"/);
  assert.match(app, /"deny"/);
  assert.doesNotMatch(app, /tool\?\.global_enabled === true/);
  assert.doesNotMatch(app, /tool\?\.dependencies_ready === true/);
  assert.doesNotMatch(app, /tool\?\.available === true/);
  const mockTestStart = app.indexOf("let toolboxMockTestPlugins");
  const mockTestEnd = app.indexOf('byId("toolbox-mock-test-refresh")?.addEventListener', mockTestStart);
  assert.ok(mockTestStart >= 0 && mockTestEnd > mockTestStart, "Mock-test source section is present");
  const mockTest = app.slice(mockTestStart, mockTestEnd);
  assert.doesNotMatch(mockTest, /activeConversationId/);
  assert.doesNotMatch(mockTest, /conversation_id/);
  assert.match(mockTest, /process\?\.state === "running"/);
  assert.match(server, /require_availability=False/);
  assert.match(server, /_MOCK_TEST_CONVERSATION_ID/);
  assert.match(app, /selectedToolboxView === "toolbox-mock-test"\) void refreshToolboxMockTest\(\)/);
  assert.match(server, /if path == "\/v1\/plugins\/actions\/invoke":/);
  assert.match(server, /owner\.invoke_plugin_action\(/);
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
  const end = app.indexOf("\n  function showModelOperationFeedback", start);
  assert.ok(start >= 0 && end > start, "notice implementation exists");
  const implementation = app.slice(start, end);
  assert.match(implementation, /window\.clearTimeout\(noticeDismissTimeout\)/);
  assert.match(implementation, /const duration = isError \? 12000 : 8000/);
  assert.match(implementation, /if \(node\.textContent === text\)/);
  assert.match(implementation, /noticeDismissTimeout = window\.setTimeout/);
});
