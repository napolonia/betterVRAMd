"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const html = fs.readFileSync(path.join(root, "vramd", "web", "index.html"), "utf8");
const app = fs.readFileSync(path.join(root, "vramd", "web", "app.js"), "utf8");
const css = fs.readFileSync(path.join(root, "vramd", "web", "style.css"), "utf8");
const api = fs.readFileSync(path.join(root, "vramd", "api", "server.py"), "utf8");

test("Toolbox exposes installed package management and runtime lifecycle", () => {
  assert.match(html, /id="plugin-install-form"/);
  assert.match(html, /id="plugin-package-file"[^>]*accept="\.bvrplugin/);
  assert.match(html, /id="plugins-installed-list"/);
  assert.match(html, /id="plugins-runtime-state"/);
  assert.match(app, /api\("\/v1\/plugins\/install"/);
  assert.match(app, /api\("\/v1\/plugins\/runtime"/);
  assert.match(app, /api\("\/v1\/plugins\/" \+ encodeURIComponent\(plugin\.id\) \+ \(process\.state === "running" \? "\/stop" : "\/start"\)/);
  assert.match(api, /path == "\/v1\/plugins\/install"/);
  assert.match(api, /path\.endswith\("\/start"\)/);
  assert.match(api, /path\.endswith\("\/stop"\)/);
});

test("global Tool availability and per-chat activation remain separate controls", () => {
  assert.match(html, /id="plugins-tools-list"/);
  assert.match(html, /id="chat-tools-list"/);
  assert.match(app, /api\("\/v1\/plugins\/tools"\)/);
  assert.match(app, /api\("\/v1\/plugins\/tools\?conversation_id="/);
  assert.match(app, /component_id:tool\.component_id,[\s\S]*?enabled:toggle\.checked/);
  assert.match(app, /conversation_id:activeConversationId,[\s\S]*?active:toggle\.checked/);
  assert.match(api, /path == "\/v1\/plugins\/tools\/availability"/);
  assert.match(api, /set_chat\(/);
  assert.match(api, /set_global\(/);
});

test("Toolbox removes the retired descriptor-only messaging and exposes mock fixture steps", () => {
  assert.doesNotMatch(html, /Tool execution unavailable|catalog descriptor|metadata only/i);
  assert.match(html, /Install the local mock test fixture/);
  assert.match(html, /scripts\/install_mock_test_tool\.py/);
  assert.match(app, /action\?\.id === "controlled_failure"/);
  assert.match(app, /plugin-direct-test-form/);
  assert.match(html, /id="chat-config-title">Configure<\/h2>/);
  assert.match(html, /id="chat-config-tab-tools"[^>]*>Tools<\/button>/);
  assert.match(app, /renderInstalledPlugins/);
  assert.match(app, /renderGlobalToolAvailability/);
  assert.match(app, /renderChatTools/);
  assert.match(css, /\.toolbox-runtime-panel/);
  assert.match(css, /\.plugin-component-list/);
  assert.match(css, /\.plugin-direct-test-form/);
});


test("Toolbox submenu targets use the current anchored sections", () => {
  for (const id of ["tools-install", "tools-installed", "tools-availability"]) {
    assert.match(html, new RegExp(`id="${id}"`));
    assert.match(html, new RegExp(`data-view-anchor="${id}"`));
  }
  assert.match(app, /const toolboxSections = \["tools-install", "tools-installed", "tools-availability"\]/);
  assert.doesNotMatch(app, /tools-discover|tools-registry|tools-manage/);
  assert.doesNotMatch(app, /byId\(id\)\.hidden = id !== selectedToolsView/);
});


test("Toolbox submenu entries show one dedicated section at a time", () => {
  assert.match(app, /for \(const id of toolboxSections\) \{\s*byId\(id\)\.hidden = id !== activeViewAnchor;/);
  assert.match(app, /byId\("toolbox-direct-test"\)\.hidden = activeViewAnchor !== "tools-installed"/);
  assert.match(html, /id="toolbox-direct-test"/);
  assert.match(html, /id="plugin-direct-test-form"/);
  assert.match(html, /id="plugin-direct-test-arguments"/);
  assert.match(app, /api\("\/v1\/plugins\/actions\/invoke"/);
  assert.match(app, /api\("\/v1\/plugins\/approvals\/resolve"/);
  assert.match(api, /path == "\/v1\/plugins\/actions\/invoke"/);
  assert.match(api, /owner\.invoke_plugin_action\(/);
  assert.match(app, /"tools-install": "Install plugin",[\s\S]*?"tools-installed": "Installed plugins",[\s\S]*?"tools-availability": "Tool availability"/);
});


test("unsaved chats can draft Tool activation and persist it on first save", () => {
  assert.match(app, /const pluginChatDraftSelections = new Set\(\)/);
  assert.match(app, /Selections are kept as a draft and saved to this conversation when it is first created/);
  assert.match(app, /pluginChatDraftSelections\.add\(draftKey\)/);
  assert.match(app, /pluginChatDraftSelections\.delete\(draftKey\)/);
  assert.match(app, /async function persistDraftChatToolSelections\(conversationId\)/);
  assert.match(app, /await persistDraftChatToolSelections\(activeConversationId\)/);
  assert.match(app, /conversation_id:conversationId,[\s\S]*?active:true/);
  assert.match(app, /await refreshChatTools\(\);/);
  assert.doesNotMatch(app, /Save this conversation before activating Tools/);
});

test("Toolbox and chat show model-reported structured Tool-call compatibility", () => {
  assert.match(app, /function toolCallingStatusText\(model\)/);
  assert.match(app, /function renderToolCapabilitySummary\(container, models/);
  assert.match(app, /modelToolCapabilitiesByName = new Map\(\(models\.data \|\| \[\]\)\.map/);
  assert.match(app, /Structured Tool calls supported/);
  assert.match(app, /Tool-call parser available; template lacks native Tool descriptions/);
  assert.match(app, /Structured Tool calls unsupported/);
  assert.match(app, /Structured Tool-call support unknown/);
  assert.match(app, /Structured Tool calls verified in this runtime/);
  assert.match(app, /Model-specific Tool-call adapter available; runtime not yet verified/);
  assert.match(app, /observed structured call:/);
  assert.match(app, /successfully returned a structured Tool call in this runtime/);
  assert.match(app, /Template describes Tools:/);
  assert.match(app, /structured-call parser:/);
  assert.match(app, /dedicated Tool-use template:/);
  assert.match(app, /Tool-call adapter:/);
  assert.match(app, /Qwen2.5-Coder <tools>/);
  assert.match(app, /Unknown capability does not prevent activation/);
  assert.match(app, /if \(!byId\("chat-config-drawer"\)\.hidden/);
  assert.match(app, /api\("\/v1\/models"\)/);
});
