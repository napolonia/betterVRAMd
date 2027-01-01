"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const app = fs.readFileSync(
  path.join(__dirname, "..", "vramd", "web", "app.js"),
  "utf8",
);
const html = fs.readFileSync(
  path.join(__dirname, "..", "vramd", "web", "index.html"),
  "utf8",
);
const css = fs.readFileSync(
  path.join(__dirname, "..", "vramd", "web", "style.css"),
  "utf8",
);
const registry = fs.readFileSync(
  path.join(__dirname, "..", "vramd", "models", "registry.py"),
  "utf8",
);
const manager = fs.readFileSync(
  path.join(__dirname, "..", "vramd", "core", "manager.py"),
  "utf8",
);
const lifecycle = fs.readFileSync(
  path.join(__dirname, "..", "vramd", "core", "lifecycle.py"),
  "utf8",
);
const apiServer = fs.readFileSync(
  path.join(__dirname, "..", "vramd", "api", "server.py"),
  "utf8",
);
const toolboxContext = fs.readFileSync(
  path.join(__dirname, "..", "vramd", "plugins", "toolbox_application_context.py"),
  "utf8",
);
const streamingSource = () => fs.readFileSync(
  path.join(__dirname, "..", "vramd", "web", "streaming.js"),
  "utf8",
);

test("chat lifecycle status follows streamed wake, generation, cleanup, and sleep stages", () => {
  assert.match(app, /request\.progressStage = stage/);
  assert.match(app, /preparing_gpu: "Preparing model…"/);
  assert.match(app, /waking_model: "Waking model…"/);
  assert.match(app, /generating: "Generating…"/);
  assert.match(app, /cleaning_up: "Finishing response…"/);
  assert.match(app, /sleeping: "Putting model to sleep…"/);
  assert.doesNotMatch(app, /Awakening model…/);
});

test("saved messages restore generation metrics and separately labelled IDs", () => {
  assert.match(app, /generationMetadata: saved\.generation_metadata \|\| null/);
  assert.match(app, /messageView\.setCompletionStats\(\{generationMetadata: actionMeta\.generationMetadata\}\)/);
  assert.match(app, /Message ID: " \+ messageId/);
  assert.match(app, /Scheduler Request ID: " \+ requestId/);
  assert.match(app, /\/\^\\d\+\$\/.test\(requestId\)/);
  assert.match(app, /requestId: saved\.request_id \?\? null/);
  assert.match(app, /updateMessageIdentity\(\s*assistantNode, "assistant", savedAssistant\.id, savedAssistant\.request_id \?\? null\s*\)/);
  assert.match(app, /refreshLastTurnMessageActions\([\s\S]*?request\.clientMessageId/);
  assert.match(css, /\.chat-message-identity \{[^}]*overflow-wrap: anywhere;/);
});

test("retry metadata is restored against the assistant attempt's own request ID", () => {
  assert.match(app, /message\.role === "assistant"[\s\S]*?String\(message\.request_id \?\? ""\) === String\(requestId\)/);
  assert.match(app, /savedAssistant\.request_id != null[\s\S]*?node\.dataset\.requestId === String\(savedAssistant\.request_id\)/);
  assert.match(app, /message\.client_message_id === "assistant-" \+ clientMessageId/);
  assert.match(app, /if \(actionMeta\.generationMetadata\)[\s\S]*?messageView\.setCompletionStats/);
  assert.match(app, /statsNode\.hidden = true/);
  assert.match(app, /targetArea: area,[\s\S]*?generationMetadata: message\.generationMetadata/);
});

test("chat submission is not blocked by a model load or wake transition", () => {
  const start = app.indexOf('byId("chat-form").addEventListener("submit"');
  const end = app.indexOf("\n  function resetCurrentChat()", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const handler = app.slice(start, end);
  assert.doesNotMatch(handler, /if\s*\(modelStateChangeInProgress\)/);
  assert.match(handler, /chatSubmissionOwnerId\s*=\s*submissionId/);
  assert.match(handler, /onSubmitted|setChatRequestComposerReady/);
});

test("chat header follows saved conversation identity and returns to New Chat", () => {
  assert.match(html, /<h2 id="chat-heading-title" aria-live="polite" aria-atomic="true">New Chat<\/h2>/);
  assert.match(app, /let activeConversationTitle = null/);
  const headerStart = app.indexOf("function updateChatHeader()");
  const headerEnd = app.indexOf("\n  function runningChatRequest()", headerStart);
  assert.notEqual(headerStart, -1);
  assert.notEqual(headerEnd, -1);
  const header = app.slice(headerStart, headerEnd);
  assert.match(header, /activeConversationTitle \|\| cachedTitle \|\| "Conversation"/);
  assert.match(header, /: "New Chat"/);
  assert.match(header, /heading\.textContent = title/);
  assert.match(app, /activeConversationTitle = String\(conversation\.title \|\| "Conversation"\)/);
  assert.match(app, /activeConversationTitle = title;\s*updateChatHeader\(\)/);
  assert.match(app, /activeConversationTitle = normalizedTitle;\s*updateChatHeader\(\)/);
  const navigationStart = app.indexOf('window.addEventListener("popstate"');
  const navigationEnd = app.indexOf("\n    applyGlobalChatGenerationDefaults()", navigationStart);
  const navigationHandler = app.slice(navigationStart, navigationEnd);
  assert.match(navigationHandler, /loadSavedConversation\(state\.conversationId, false, "none"\)/);
  assert.match(app, /activeConversationTitle = null;\s*updateChatHeader\(\)/);
  assert.match(app, /if \(activeConversation && typeof activeConversation\.title === "string"\)[\s\S]*?activeConversationTitle = activeConversation\.title;[\s\S]*?updateChatHeader\(\)/);
  assert.match(css, /\.chat-title-block \{ min-width: 0; flex: 1 1 auto; \}/);
  assert.match(css, /\.chat-title-block h2 \{[^}]*text-overflow: ellipsis; white-space: nowrap;/);
});

test("conversation navigation can detach a request after it owns a conversation", () => {
  assert.match(app, /function releasePendingChatSubmissionForNavigation\(\)/);
  assert.match(app, /canDetachChatSubmission\(/);
  assert.match(app, /if \(!releasePendingChatSubmissionForNavigation\(\)\)/);
  assert.match(app, /chatRequestOwnsComposer\(/);
  assert.match(app, /clearStoredChatDraftIfSubmissionMatches\(request\)/);
});

test("selecting a Recent chat does not promote it into Current or reorder either list", () => {
  const start = app.indexOf("function renderSidebarRecentChats()");
  const end = app.indexOf("\n  function renderConversationHistory()", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const renderer = app.slice(start, end);
  const currentRowsStart = renderer.indexOf("const currentRows =");
  const currentRowsEnd = renderer.indexOf('byId("sidebar-current-count")', currentRowsStart);
  assert.notEqual(currentRowsStart, -1);
  assert.notEqual(currentRowsEnd, -1);
  const currentRows = renderer.slice(currentRowsStart, currentRowsEnd);
  assert.match(currentRows, /filter\(\(conversation\) => conversation\.pinned === true\)/);
  assert.doesNotMatch(currentRows, /activeConversationId/);
  assert.match(currentRows, /Number\(right\.updated_at \|\| 0\) - Number\(left\.updated_at \|\| 0\)/);

  const recentStart = renderer.indexOf("const recent =");
  const recentEnd = renderer.indexOf('byId("sidebar-recent-count")', recentStart);
  const recentRows = renderer.slice(recentStart, recentEnd);
  assert.match(recentRows, /filter\(\(conversation\) => conversation\.pinned !== true\)/);
  assert.doesNotMatch(recentRows, /activeConversationId/);
  assert.match(recentRows, /\.slice\(0, 5\)/);
});

test("Recent chats is listed beneath History as its own counted collapsible group", () => {
  const historyStart = html.indexOf('<section class="sidebar-nav-group sidebar-history-group">');
  const modelsStart = html.indexOf('<section class="sidebar-nav-group">', historyStart);
  assert.notEqual(historyStart, -1);
  assert.notEqual(modelsStart, -1);
  const historyGroup = html.slice(historyStart, modelsStart);
  assert.ok(historyGroup.indexOf('data-view-target="history"') < historyGroup.indexOf("sidebar-recent-heading"));
  assert.match(historyGroup, /<button[^>]*data-nav-group-toggle[^>]*aria-controls="sidebar-recent-chats"/);
  assert.match(historyGroup, /id="sidebar-recent-count"/);
  assert.match(historyGroup, /class="sidebar-nav-submenu sidebar-recent-list" id="sidebar-recent-chats"/);
  assert.match(css, /\.sidebar-recent-heading\s*\{[\s\S]*?padding: 10px 14px 10px 11px;[\s\S]*?font-size: 11px;[\s\S]*?font-weight: 650;/);
});

test("new conversations start pinned and a submitted Recent chat is persisted in Current", () => {
  const createStart = app.indexOf("async function ensureActiveConversation(");
  const createEnd = app.indexOf("\n  async function loadSavedConversation", createStart);
  const create = app.slice(createStart, createEnd);
  assert.match(create, /JSON\.stringify\(\{title, pinned: true\}\)/);

  const promoteStart = app.indexOf("function markConversationCurrentAfterSubmission(");
  const promoteEnd = app.indexOf("\n  async function handleSidebarConversationAction", promoteStart);
  const promote = app.slice(promoteStart, promoteEnd);
  assert.match(promote, /conversation\.pinned = true/);
  assert.match(promote, /method: "PATCH"/);
  assert.match(promote, /JSON\.stringify\(\{pinned: true\}\)/);
  assert.match(app, /markConversationCurrentAfterSubmission\(conversationId\)/);
});

test("Current and Recent conversation rows share pin, delete, and selected-row affordances", () => {
  const start = app.indexOf("function createSidebarConversationRow(");
  const end = app.indexOf("\n  function renderSidebarRecentChats()", start);
  const renderer = app.slice(start, end);
  assert.match(renderer, /"sidebar-recent-item"/);
  assert.doesNotMatch(renderer, /sidebar-current-chat-entry/);
  assert.match(renderer, /pin\.dataset\.pinConversation = conversation\.id/);
  assert.match(renderer, /remove\.dataset\.deleteSidebarConversation = conversation\.id/);
  assert.match(renderer, /open\.classList\.toggle\("is-active", conversation\.id === activeConversationId\)/);
  assert.match(css, /\.sidebar-recent-item\.is-active[\s\S]*?background: rgba\(167,243,107,\.1\)/);
  assert.match(css, /\.sidebar-recent-item\.is-active::before[\s\S]*?background: var\(--accent\)/);
});

test("Sidebar conversation deletion reports progress and completion in the custom operation popup", () => {
  const start = app.indexOf("async function handleSidebarConversationAction(");
  const end = app.indexOf("\n  async function deleteAllCurrentConversations()", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const handler = app.slice(start, end);
  assert.match(handler, /window\.betterVRAMdConfirmation\.confirm\(/);
  assert.match(handler, /beginOperationFeedback\(\s*"Delete conversation"/);
  assert.match(handler, /Deleting " \+ \(conversation\.title \|\| "New chat"\)/);
  assert.match(handler, /method: "DELETE"/);
  assert.match(handler, /completeOperationFeedback\(operationId, "Conversation deleted\."\)/);
  assert.match(handler, /failOperationFeedback\(operationId, error\)/);
  assert.match(handler, /if \(activeConversationId === conversation\.id\) resetCurrentChat\(\)/);
});


test("request history Continue loads the linked saved conversation", () => {
  const start = app.indexOf('if (action === "continue")');
  const end = app.indexOf('const result = await api("/v1/requests/" + requestId + "/" + action', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const handler = app.slice(start, end);
  assert.match(handler, /request\.conversation_id/);
  assert.match(handler, /loadSavedConversation\(request\.conversation_id\)/);
  assert.match(handler, /restoreConversation\(request\)/);
});

test("request history refresh leaves an active text selection in place", () => {
  const start = app.indexOf("function renderRequests(requests, listId = \"requests-list\", countId = \"queue-pill\")");
  const end = app.indexOf("\n  function renderQueueDrawer(requests, queue)", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const renderer = app.slice(start, end);
  assert.match(renderer, /window\.getSelection\?\.\(\)/);
  assert.match(renderer, /!selection\.isCollapsed/);
  assert.match(renderer, /list\.contains\(selection\.anchorNode\)/);
  assert.match(renderer, /list\.contains\(selection\.focusNode\)/);
  assert.ok(renderer.indexOf("selection.anchorNode") < renderer.indexOf("list.replaceChildren()"));
});

test("request rows provide a copy action with status, phase and complete request details", () => {
  assert.match(app, /function requestCopyText\(request, attemptLabel = ""\)/);
  assert.match(app, /" - " \+ String\(request\.status \|\| "unknown"\)/);
  assert.match(app, /" - phase " \+ String\(phase\)/);
  assert.match(app, /createCopyButton\([\s\S]*?Copy request details/);
  assert.match(app, /requestCopyText\(request, attemptLabels\.get\(requestId\)/);
  assert.match(app, /JSON\.stringify\(request\.result\.context_diagnostics, null, 2\)/);
  assert.match(app, /"Output:\\n" \+ String\(request\.result\.text\)/);
  assert.match(app, /"Error: " \+ request\.error/);
});

test("request details expose managed Context budgeting and compaction without stream events", () => {
  const start = app.indexOf("function renderRequests(requests, listId = \"requests-list\", countId = \"queue-pill\")");
  const end = app.indexOf("\n  function renderQueueDrawer(requests, queue)", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const renderer = app.slice(start, end);
  assert.match(renderer, /request\.result\?\.context_diagnostics/);
  assert.match(renderer, /Context Management:/);
  assert.match(renderer, /Compaction:/);
  assert.match(renderer, /canonical message\(s\) omitted from this request/);
  assert.match(renderer, /usable_input_budget/);
  assert.match(renderer, /safety_margin_tokens/);
  assert.match(renderer, /server_token_count/);
  assert.match(renderer, /rejected: "rejected"/);
  assert.match(renderer, /not_completed: "not completed"/);
  assert.match(renderer, /contextDiagnostics\.error_code/);
  assert.doesNotMatch(renderer, /context_prepare|context_validate/);
});

test("Retry monitors the new attempt and refreshes the still-open original conversation", () => {
  assert.match(app, /function monitorRetriedConversationRequest\(requestId, conversationId, refreshOpenChat\)/);
  assert.match(app, /api\("\/v1\/requests\/" \+ encodeURIComponent\(requestId\)\)/);
  assert.match(app, /activeConversationId === conversationId/);
  assert.match(app, /loadSavedConversation\(conversationId, false, "replace"\)/);
});

test("queue drawer shows only the latest retry attempt for a logical conversation turn", () => {
  const start = app.indexOf("function renderQueueDrawer(requests, queue)");
  const end = app.indexOf("\n  let settingsReturnFocus", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const renderer = app.slice(start, end);
  assert.match(renderer, /latestAttemptByTurn/);
  assert.match(renderer, /conversation_message_id/);
  assert.match(renderer, /latestAttempts/);
});


test("Recent chats keeps its counted collapsible group and expanded-list target", () => {
  const start = html.indexOf('<div class="sidebar-recent-group sidebar-nav-group">');
  const end = html.indexOf('</section>', start);
  assert.notEqual(start, -1);
  const group = html.slice(start, end);
  assert.match(group, /<button[^>]*data-nav-group-toggle[^>]*aria-expanded="false"[^>]*aria-controls="sidebar-recent-chats"/);
  assert.match(group, /id="sidebar-recent-count"/);
  assert.match(group, /class="sidebar-nav-submenu sidebar-recent-list" id="sidebar-recent-chats"/);
  assert.match(app, /document\.querySelectorAll\("\[data-nav-group-toggle\]"\)/);
});

test("saved Current and Recent rows keep the same compact layout so row actions remain reachable", () => {
  const start = app.indexOf("function createSidebarConversationRow(");
  const end = app.indexOf("\n  function renderSidebarRecentChats()", start);
  const renderer = app.slice(start, end);
  assert.match(renderer, /"sidebar-recent-item"/);
  assert.doesNotMatch(renderer, /sidebar-nav-item|sidebar-current-chat-entry/);
  assert.match(css, /\.sidebar-recent-row:hover \.sidebar-recent-pin/);
  assert.match(css, /\.sidebar-recent-row:hover \.sidebar-recent-delete/);
});


test("Current and Recent saved conversation rows expose an explicit accessible Rename action", () => {
  const start = app.indexOf("function createSidebarConversationRow(");
  const end = app.indexOf("\n  function renderSidebarRecentChats()", start);
  const renderer = app.slice(start, end);
  assert.match(renderer, /"sidebar-recent-rename"/);
  assert.match(renderer, /rename\.dataset\.renameConversation = conversation\.id/);
  assert.match(renderer, /setAttribute\("aria-label", "Rename "/);
  assert.match(renderer, /renameIcon\.classList\.add\("ui-icon"\)/);
  assert.match(renderer, /rename\.appendChild\(renameIcon\)/);
  assert.match(renderer, /rename\.title = "Rename conversation"/);
  assert.match(renderer, /sidebar-recent-rename/);
  assert.match(app, /button\[data-rename-conversation\]/);
  assert.match(css, /\.sidebar-recent-row:hover \.sidebar-recent-rename/);
  assert.match(css, /\.sidebar-recent-rename:focus-visible/);
  assert.match(css, /@media \(max-width: 460px\)[\s\S]*?\.sidebar-recent-rename \{ opacity: 1; \}/);
});

test("Sidebar and History rename share validation, PATCH, refresh, and cancellation handling", () => {
  const start = app.indexOf("async function renameSavedConversation(");
  const end = app.indexOf("\n  async function handleSidebarConversationAction", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const helper = app.slice(start, end);
  assert.match(helper, /window\.betterVRAMdConfirmation\.prompt\(/);
  assert.match(helper, /"Conversation title"/);
  assert.doesNotMatch(helper, /window\.prompt\(/);
  assert.match(helper, /if \(title === null\) return false/);
  assert.match(helper, /normalizedTitle = title\.trim\(\)/);
  assert.match(helper, /if \(!normalizedTitle\)/);
  assert.match(helper, /method: "PATCH"/);
  assert.match(helper, /JSON\.stringify\(\{title: normalizedTitle\}\)/);
  assert.match(helper, /await refreshConversationHistory\(\)/);
  assert.match(helper, /querySelectorAll\("button\[data-rename-conversation\]"\)/);
  assert.match(app, /await renameSavedConversation\(rename\.dataset\.renameConversation\)/);
  assert.equal((app.match(/await renameSavedConversation\(rename\.dataset\.renameConversation\)/g) || []).length, 2);
  assert.match(app, /const rename = event\.target\.closest\("button\[data-rename-conversation\]"\)/);
});

test("History conversation selection opens a side preview without navigating the active chat", () => {
  const start = app.indexOf("async function openHistoryPreview(");
  const end = app.indexOf("\n  async function refreshConversationHistory", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const preview = app.slice(start, end);
  assert.match(preview, /api\("\/v1\/conversations\/" \+ encodeURIComponent\(conversationId\)\)/);
  assert.match(preview, /historyPreviewLoadSequence/);
  assert.match(preview, /hydrateConversationContent\(conversationId, saved\.content\)/);
  assert.match(preview, /targetArea:\s*area,\s*readOnly:\s*true/);
  assert.doesNotMatch(preview, /activeConversationId\s*=|chatHistory\s*=|loadSavedConversation\(/);
  const historyHandlerStart = app.indexOf('byId("conversation-history").addEventListener("click"');
  const historyHandlerEnd = app.indexOf('byId("chat-messages").addEventListener("click"', historyHandlerStart);
  const historyHandler = app.slice(historyHandlerStart, historyHandlerEnd);
  assert.match(historyHandler, /button\[data-preview-conversation\]/);
  assert.match(historyHandler, /openHistoryPreview\(preview\.dataset\.previewConversation, preview\)/);
  assert.doesNotMatch(historyHandler, /loadSavedConversation\(open\.dataset\.loadConversation\)/);
});

test("History preview message rendering is read-only and isolated from the active transcript", () => {
  assert.match(app, /const area = actionMeta\.targetArea \|\| byId\("chat-messages"\)/);
  assert.match(app, /!actionMeta\.readOnly && role === "user"/);
  assert.match(app, /!actionMeta\.readOnly\s+&& role === "assistant"/);
  const sendStart = app.indexOf('byId("history-preview-send").addEventListener("click"');
  const sendEnd = app.indexOf('document.addEventListener("keydown"', sendStart);
  const sendHandler = app.slice(sendStart, sendEnd);
  assert.match(sendHandler, /loadSavedConversation\(conversationId\)/);
  assert.match(sendHandler, /activeConversationId === conversationId/);
  assert.match(sendHandler, /closeHistoryPreview\(\{restoreFocus: false, restoreScroll: false\}\)/);
  const closeStart = app.indexOf("function closeHistoryPreview(");
  const closeEnd = app.indexOf("\n  async function openHistoryPreview", closeStart);
  const closeHandler = app.slice(closeStart, closeEnd);
  assert.match(closeHandler, /historyPreviewLoadSequence \+= 1/);
  assert.match(closeHandler, /renderConversationHistory\(\)/);
  assert.match(closeHandler, /window\.requestAnimationFrame\(\(\) => window\.scrollTo\(0, scrollY\)\)/);
  assert.doesNotMatch(closeHandler, /historySearchQuery\s*=|byId\("history-search"\)\.value\s*=/);
});

test("History preview has accessible close, status, message, and explicit send controls", () => {
  assert.match(html, /<aside id="history-preview-panel"[^>]*aria-labelledby="history-preview-title"[^>]*hidden>/);
  assert.match(html, /id="history-preview-close"[^>]*aria-label="Close conversation preview"/);
  assert.match(html, /id="history-preview-status"[^>]*role="status"[^>]*aria-live="polite"/);
  assert.match(html, /id="history-preview-messages"[^>]*aria-label="Preview messages"/);
  assert.match(html, /id="history-preview-send"[^>]*>Send a message<\/button>/);
  assert.match(app, /event\.key === "Escape"[\s\S]*?closeHistoryPreview\(\)/);
  assert.match(app, /window\.requestAnimationFrame\(\(\) => window\.scrollTo\(0, scrollY\)\)/);
  assert.match(css, /\.history-view \{ width: 100%; max-width: 1600px; \}/);
  assert.match(css, /\.history-workspace\.has-preview[\s\S]*?grid-template-columns: minmax\(0, 1\.1fr\) minmax\(400px, \.9fr\)/);
  assert.match(css, /@media \(max-width: 980px\)[\s\S]*?\.history-workspace\.has-preview \{ grid-template-columns: minmax\(0, 1fr\); \}/);
});
test("composer progress indicator follows the active conversation request lifecycle", () => {
  const start = app.indexOf("function updateChatRequestActivity()");
  const end = app.indexOf("\n  function setChatComposerLocked", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const activity = app.slice(start, end);
  assert.match(activity, /byId\("chat-status"\)/);
  assert.match(activity, /submitting: "Submitting request/);
  assert.match(activity, /queued: "Queued for inference/);
  assert.match(activity, /preparing: "Preparing model/);
  assert.match(activity, /running: "Generating/);
  assert.match(activity, /waking_model: "Waking model/);
  assert.match(activity, /Loading model/);
  assert.match(activity, /activeForConversation/);
  assert.match(activity, /progress\.hidden = true/);
  assert.match(activity, /!current && chatSubmissionInProgress/);
  assert.match(app, /updateChatRequestStatus\(request, "preparing"\)/);
  assert.doesNotMatch(app, /byId\("chat-status"\)\.hidden = true/);
  assert.match(css, /\.chat-progress::before[^{]*\{[^}]*animation: chat-progress-spin/);
});


test("sidebar Settings stays outside the independently scrollable navigation and Recent starts collapsed", () => {
  const sidebarStart = html.indexOf('<aside class="sidebar"');
  const sidebarEnd = html.indexOf('</aside>', sidebarStart);
  const sidebar = html.slice(sidebarStart, sidebarEnd);
  const navEnd = sidebar.indexOf('</nav>');
  const settings = sidebar.indexOf('id="settings-open"');
  assert.ok(settings > navEnd, "Settings must remain outside the scrollable navigation");
  assert.match(sidebar, /aria-expanded="false"[^>]*aria-controls="sidebar-recent-chats"/);
  assert.match(sidebar, /id="sidebar-recent-chats" hidden/);
  assert.match(css, /\.sidebar-nav\s*\{[\s\S]*?flex: 1 1 auto;[\s\S]*?overflow-y: auto;/);
  assert.match(css, /\.sidebar-settings-item\s*\{[^}]*flex: 0 0 auto/);
  assert.match(css, /\.sidebar-nav:hover[\s\S]*?scrollbar-color:/);
});

test("Models navigation prioritizes Manage before Registry", () => {
  const modelsStart = html.indexOf('id="models-submenu"');
  const modelsEnd = html.indexOf('</div>', modelsStart);
  const submenu = html.slice(modelsStart, modelsEnd);
  assert.ok(submenu.indexOf('data-view-anchor="model-manage"') < submenu.indexOf('data-view-anchor="model-registry"'));
});

test("Settings dialog keeps a stable frame and exposes shared persistent save feedback", () => {
  assert.match(css, /\.settings-modal-dialog\s*\{[^}]*height: min\(88dvh,900px\)/);
  assert.match(css, /\.settings-modal-content\s*\{[^}]*min-height: 0;[\s\S]*?overflow: auto/);
  assert.match(html, /id="settings-save-feedback"[^>]*role="status"[^>]*aria-live="polite"/);
  assert.match(app, /function setSettingsFeedback\(message, state = "success"\)/);
  assert.match(app, /API access updated for this page/);
  assert.match(app, /setSettingsFeedback\("Session settings applied\."/);
  assert.match(app, /Saved for future launches\. Restart betterVRAMd to apply\./);
});

test("Context Management policy fields are exposed in Advanced Settings", () => {
  const start = app.indexOf("const advancedGroups = new Set([");
  const end = app.indexOf("]);", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const groups = app.slice(start, end);
  assert.match(groups, /"Context Management"/);
  assert.match(app, /field\.disposition === "internal"[\s\S]*?"Restart required"/);
  assert.match(app, /"Restart required"/);
  assert.match(app, /api\("\/v1\/config\/persist"/);
});

test("Advanced configuration group view has a clear heading hierarchy", () => {
  assert.match(css, /\.config-advanced-group-heading\s*\{[^}]*font-size: 15px;/);
  assert.match(css, /\.config-advanced-group-content\s*\{[^}]*display: grid;/);
});


test("Rename conversation uses the accessible custom text-entry dialog", () => {
  const start = app.indexOf("async function renameSavedConversation(");
  const end = app.indexOf("\n  async function handleSidebarConversationAction", start);
  const helper = app.slice(start, end);
  assert.match(helper, /window\.betterVRAMdConfirmation\.prompt\(/);
  assert.match(helper, /"Conversation title"/);
  assert.doesNotMatch(helper, /window\.prompt\(/);
  assert.match(helper, /if \(title === null\) return false/);
});

test("application restart requests a clean backend restart and waits for API reconnection", () => {
  assert.doesNotMatch(html, /id="topbar-restart"[^>]*disabled/);
  const start = app.indexOf('byId("topbar-restart").addEventListener("click"');
  const end = app.indexOf('byId("app-close").addEventListener("click"', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const handler = app.slice(start, end);
  assert.match(handler, /api\("\/v1\/app\/restart"/);
  assert.match(handler, /fetch\("\/health"/);
  assert.match(handler, /applicationShutdown = false/);
  assert.match(handler, /await refresh\(\)/);
  assert.match(handler, /await refreshTopbar\(\)/);
  assert.match(handler, /did not become available within 90 seconds/);
  assert.match(handler, /const restartButtonMarkup = button\.innerHTML/);
  assert.match(handler, /button\.innerHTML = restartButtonMarkup/g);
  assert.doesNotMatch(handler, /button\.textContent = "Restart"/);
});

test("Settings success feedback clears only when the user changes category", () => {
  const start = app.indexOf('document.querySelectorAll("[data-settings-anchor]").forEach((button) => {');
  const end = app.indexOf('document.querySelectorAll("[data-chat-config-tab]")', start);
  const handler = app.slice(start, end);
  assert.match(handler, /setSettingsFeedback\("", "success"\)/);
  assert.match(app, /Session settings are active\. They have not been saved as persistent defaults\./);
  assert.match(app, /You can edit and save these global defaults at any time\. Applying changes to the current session requires the worker to be unloaded and the queue idle/);
  assert.doesNotMatch(app, /textContent = "Applied\."/);
  assert.doesNotMatch(app, /textContent = "Editing available\."/);
});

test("Manage Advanced editors are not rebuilt after transient schema refresh failures", () => {
  const start = app.indexOf("function renderConfig(");
  const end = app.indexOf("\n\n  function projectorCompatibilityLabel", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const render = app.slice(start, end);
  assert.match(render, /if \(!advancedConfigRendered\)/);
  assert.doesNotMatch(render, /advancedConfigRendered \|\| configFieldInventoryUnavailable/);
  assert.match(render, /must never rebuild these controls after their first/);
});


test("attachment-bearing chat requests display server lifecycle progress before tokens arrive", () => {
  assert.match(apiServer, /on_progress=queue_progress/);
  assert.match(apiServer, /events\.put\(\{/);
  assert.match(apiServer, /"type": "progress"/);
  assert.match(streamingSource(), /payload\?\.type === "progress"/);
  const progressHandler = app.indexOf('if (channel === "progress")');
  const handlerEnd = app.indexOf('if (channel !== "thinking") return;', progressHandler);
  assert.notEqual(progressHandler, -1);
  assert.notEqual(handlerEnd, -1);
  const handler = app.slice(progressHandler, handlerEnd);
  assert.match(handler, /token\?\.stage/);
  assert.match(handler, /updateChatRequestStatus\(request, status, message/);
});


test("Model registration uses shared asynchronous progress before reporting success", () => {
  const start = app.indexOf("async function registerModelWithProgress(payload)");
  const end = app.indexOf("async function api(path, options = {})", start);
  const operation = app.slice(start, end);
  assert.match(operation, /api\("\/v1\/models\/register"/);
  assert.match(operation, /method: "POST"/);
  assert.match(operation, /\/v1\/models\/register\/status/);
  assert.match(operation, /while \(true\)/);
  const successMessage = operation.indexOf(" registered successfully.");
  assert.notEqual(successMessage, -1);
  assert.ok(operation.indexOf("await refresh()") < successMessage);
  assert.ok(operation.indexOf("await scanModelDirectory") < successMessage);
  assert.match(operation, /progress\.status === "failed"/);
  assert.match(operation, /modelRegistrationInProgress = true/);
  assert.match(operation, /beginOperationFeedback\(/);
  assert.match(operation, /updateOperationFeedback\(\s*operationId/);
  assert.match(operation, /completeOperationFeedback\(\s*operationId/);
  assert.match(operation, /failOperationFeedback\(operationId, error\)/);
  assert.match(operation, /progress\.progress/);
  assert.match(operation, /manualSubmit\.disabled = true/);
  assert.match(html, /id="confirmation-progress-row"/);
  assert.match(html, /id="confirmation-progress"/);
  assert.match(css, /\.confirmation-modal\.is-status/);

  const discoveredStart = app.indexOf('byId("discovered-models").addEventListener("click"');
  const manualStart = app.indexOf('byId("register-form").addEventListener("submit"', discoveredStart);
  const discovered = app.slice(discoveredStart, manualStart);
  assert.match(discovered, /registerModelWithProgress\(/);
  const manualEnd = app.indexOf('byId("view-models").addEventListener("change"', manualStart);
  const manual = app.slice(manualStart, manualEnd);
  assert.match(manual, /registerModelWithProgress\(/);
  assert.match(manual, /if \(succeeded\)/);
});

test("Projector picker selects only GGUF files beside the model and supports clear or cancel", () => {
  assert.match(html, /id="projector-file-browser"/);
  assert.doesNotMatch(html, /id="projector-file-browser-current"/);
  assert.doesNotMatch(html, /id="projector-file-path"/);
  assert.doesNotMatch(html, /id="projector-file-browse"/);
  assert.match(html, /id="projector-file-browser-clear"/);
  assert.match(html, /id="projector-file-browser-use"/);
  assert.match(app, /\/v1\/models\/" \+ encodeURIComponent\(modelName\) \+ "\/projector-files/);
  assert.match(app, /function openProjectorFileBrowser\(modelName, currentProjectorPath, returnFocus\) \{/);
  assert.match(app, /finishProjectorFileBrowser\(\{path:null\}\)/);
  assert.match(app, /data-projector-file/);
  assert.match(app, /loadProjectorFileBrowser\(modelName\)/);
  assert.match(app, /"No matching projector found\."/);
  assert.doesNotMatch(app, /projectorBrowserStartingPath/);
  assert.doesNotMatch(app, /projector-files" \+ suffix/);
  assert.match(manager, /_projector_candidates\(model_file\)/);
  assert.match(registry, /Return projector files named for this model, ignoring its GGUF quant suffix/);
  assert.doesNotMatch(app, /data-projector-directory/);
  assert.doesNotMatch(app, /projector-file-browser-up/);
  assert.match(app, /projector-file-browser.*addEventListener\("keydown"/s);
  assert.match(css, /\.projector-file-entry\.is-selected/);
});


test("confirmation dialogs and projector picker use compact content-sized layouts", () => {
  assert.match(css, /\.confirmation-modal-dialog \{[^}]*width: min\(380px, 100%\);[^}]*height: auto;[^}]*min-height: 0;/);
  assert.match(css, /\.confirmation-modal-content \{[^}]*gap: 8px; padding: 16px;/);
  assert.match(css, /\.confirmation-modal-actions \{[^}]*padding-top: 3px;/);
  assert.match(css, /\.projector-file-browser-dialog \{[^}]*width: min\(480px,100%\);[^}]*height: auto;[^}]*max-height: min\(78dvh,640px\); \}/);
  assert.match(css, /\.projector-file-browser-content \{ display: flex; flex-direction: column; gap: 12px; \}/);
});

test("Registry remove rescans discovery and Refresh data awaits a complete dashboard refresh", () => {
  const actionStart = app.indexOf('byId("view-models").addEventListener("click"');
  const actionEnd = app.indexOf('byId("model-details").addEventListener("click"', actionStart);
  const actionHandler = app.slice(actionStart, actionEnd);
  assert.match(actionHandler, /if \(action === "remove"\) \{[\s\S]*?await scanModelDirectory\(/);
  const refreshStart = app.indexOf('byId("refresh-button").addEventListener("click"');
  const refreshEnd = app.indexOf('byId("app-close").addEventListener', refreshStart);
  const refreshHandler = app.slice(refreshStart, refreshEnd);
  assert.ok(refreshHandler.indexOf("await refresh()") < refreshHandler.indexOf("await scanModelDirectory("));
  assert.match(refreshHandler, /beginOperationFeedback\("Refresh model data"/);
  assert.match(refreshHandler, /completeOperationFeedback\(operationId/);
  assert.match(refreshHandler, /failOperationFeedback\(operationId, error\)/);
  assert.match(refreshHandler, /button\.setAttribute\("aria-busy", "true"\)/);
  assert.match(app, /if \(refreshPromise\) return refreshPromise/);
  assert.match(app, /refreshPromise = performRefresh\(forceConfig, announce\)\.finally/);
  assert.match(app, /if \(discoveryScanPromise\) \{\s*return discoveryScanPromise\.then\(\(\) => scanModelDirectory\(directory\)\)/);
});

test("Registry manual-registration Advanced disclosure matches Manage Advanced visibility", () => {
  assert.match(css, /\.model-load-advanced summary \{ color: #d3deeb; font-size: 14px; line-height: 1\.4; font-weight: 750;/);
  assert.match(css, /\.manual-registration summary \{ color: #d3deeb; font-size: 14px; line-height: 1\.4; font-weight: 750;/);
  assert.match(css, /\.manual-registration summary:hover \{ color: var\(--text\); \}/);
  assert.match(css, /\.manual-registration summary:focus-visible \{ outline: 2px solid var\(--accent\);/);
});



test("CPU-only retained workers expose Sleep in Manage instead of Unload", () => {
  const start = app.indexOf('} else if (state === "running" && model.worker_retained) {');
  const end = app.indexOf('\n      } else {', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const action = app.slice(start, end);
  assert.match(action, /actionButton\("Sleep", "sleep", name, "primary"\)/);
  assert.doesNotMatch(action, /gpu_layers\s*===\s*0|actionButton\("Unload", "unload"/);
});

test("projector action is enabled for an unloaded model even when another model is active", () => {
  const start = app.indexOf('const projectorButton = actionButton(');
  const end = app.indexOf('actions.appendChild(projectorButton);', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const block = app.slice(start, end);
  assert.match(block, /projectorButton\.disabled = Boolean\([\s\S]*?active[\s\S]*?model\.cached[\s\S]*?model\.worker_retained/);
  assert.doesNotMatch(block, /status\.active_model|status\.worker_running|status\.worker_tracked/);
});

test("projector picker uses compact status text and the chat Tools control shares the Plugins icon", () => {
  assert.match(html, /<summary class="button secondary compact-button composer-attach-button"><svg class="ui-icon"[^>]*><path d="M9 4v4m6-4v4M7 8h10v3a5 5 0 0 1-10 0zM12 16v4m-4 0h8"\/>/);
  assert.match(html, /id="projector-file-browser-title">Set projector<\/h2><\/div>/);
  assert.doesNotMatch(html, /Only projector files named for this model are listed here/);
  assert.doesNotMatch(html, /Select a GGUF file on the machine running betterVRAMd/);
  assert.doesNotMatch(html, /id="projector-file-browser-current"/);
  assert.doesNotMatch(app, /projector-file-browser-current/);
  assert.match(app, /"Select a projector file\."/);
  assert.match(app, /"No matching projector found\."/);
  assert.doesNotMatch(app, /No projector candidates found beside this model/);
});



test("chat submission explicitly targets and preserves the resolved active model", () => {
  const start = app.indexOf('byId("chat-form").addEventListener("submit"');
  const end = app.indexOf('\n  byId("new-chat").addEventListener', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const handler = app.slice(start, end);
  assert.match(handler, /const selectedModel = model \|\| latestStatus\.active_model/);
  assert.match(handler, /if \(selectedModel && Array\.from\(byId\("chat-model"\)\.options\)/);
  assert.match(handler, /\.\.\.\(selectedModel \? \{model: selectedModel\} : \{\}\)/);
  assert.doesNotMatch(handler, /\.\.\.\(model \? \{model\} : \{\}\)/);
});


test("monitoring worker summary uses the same awake-model source as the top bar", () => {
  assert.ok(app.includes("const awakeModelForMonitoring = runningRequestForMonitoring"));
  assert.ok(app.includes("activeModel.textContent = awakeModelForMonitoring"));
  assert.ok(app.includes('activeModel.textContent = awakeModelForMonitoring || "No model awake"'));
  assert.ok(app.includes('"Active model: " + (awakeModel || "No model awake")'));
  assert.ok(html.includes("RUNTIME SUMMARY"));
});

test("entering monitoring triggers a full data refresh", () => {
  const activate = app.slice(app.indexOf("function activateView"), app.indexOf("function webNavigationState"));
  assert.ok(activate.includes("if (selected === \"monitoring\")"));
  assert.ok(activate.includes("void refresh();"));
});

test("monitoring refresh is not blocked by request-history pagination", () => {
  assert.ok(app.includes("if (applicationShutdown || shutdownInProgress || refreshInProgress) return;"));
  assert.ok(app.includes("if (requests !== null && !requestPageLoading)"));
});

test("API connection indicator uses the lightweight health endpoint at startup", () => {
  assert.match(app, /async function checkApiConnection\(\) \{[\s\S]*?await api\("\/health"\)[\s\S]*?setConnection\(true, "API connected"\)/);
  assert.match(app, /void checkApiConnection\(\);\s*refresh\(\);/);
});


test("Model Registry lists persistent registrations separately from discovery and owns unregister", () => {
  assert.match(html, /id="registered-models"/);
  assert.match(app, /function renderRegisteredModels\(models\)/);
  assert.match(app, /renderRegisteredModels\(models\.data \|\| \[\]\)/);
  const registryHandlerStart = app.indexOf('byId("registered-models").addEventListener("click"');
  const registryHandlerEnd = app.indexOf('byId("register-form").addEventListener("submit"', registryHandlerStart);
  const registryHandler = app.slice(registryHandlerStart, registryHandlerEnd);
  assert.match(registryHandler, /data-action='unregister'/);
  assert.match(registryHandler, /\/v1\/models\/" \+ encodeURIComponent\(name\)/);
  assert.match(registryHandler, /method: "DELETE"/);
  const discoveryStart = app.indexOf("function renderDiscoveredModels(models)");
  const discoveryEnd = app.indexOf("async function loadModelDirectoryBrowser", discoveryStart);
  const discoveryRenderer = app.slice(discoveryStart, discoveryEnd);
  assert.match(discoveryRenderer, /models\.filter\(\(model\) => !model\.registered\)/);
  assert.doesNotMatch(discoveryRenderer, /Unregister|data-action = "remove"/);
  const manageStart = app.indexOf("function renderModels(models, status = {})");
  const manageEnd = app.indexOf("function renderRegisteredModels(models)", manageStart);
  const manageRenderer = app.slice(manageStart, manageEnd);
  assert.match(manageRenderer, /Number\.isFinite\(Number\(model\.size_bytes\)\)/);
  assert.match(manageRenderer, /sizeCell = row\.insertCell\(\)/);
  assert.doesNotMatch(manageRenderer, /Unregister|data-action = "remove"/);
});


test("Model registration progress is backed by shared inspection and hashing stages", () => {
  assert.match(app, /progress\.status === "completed"/);
  assert.match(app, /progress\.status === "failed"/);
  assert.match(lifecycle, /hashing_\{role\}/);
  assert.match(lifecycle, /inspecting_\{role\}/);
  assert.match(apiServer, /model_registration_in_progress/);
  assert.match(apiServer, /_get_model_registration_progress/);
});

test("chat composer regains focus after returning to the browser window", () => {
  assert.match(app, /chatComposerFocusedBeforeWindowBlur = document\.activeElement === byId\("chat-input"\)/);
  assert.match(app, /window\.addEventListener\("focus", \(\) => \{[\s\S]*?if \(!chatComposerFocusedBeforeWindowBlur\) return;[\s\S]*?chatPanel && !chatPanel\.hidden[\s\S]*?composer && !composer\.disabled && !composer\.readOnly[\s\S]*?composer\.focus\(\{preventScroll: true\}\)/);
});


test("green text selection applies to transcript and prompt, while the composer border highlights on focus", () => {
  assert.doesNotMatch(app, /updateChatTextSelectionHighlight|has-text-selection|is-text-selected/);
  assert.match(css, /\.chat-messages ::selection,[\s\S]*?\.chat-form textarea::selection\s*\{[^}]*background: var\(--accent\)/);
  assert.match(css, /\.chat-form:focus-within\s*\{[^}]*border-color: var\(--accent\)/);
  assert.doesNotMatch(css, /\.chat-messages\.has-text-selection|\.chat-message\.is-text-selected/);
});



test("previous image thumbnails fetch from the conversation being opened", () => {
  assert.match(app, /function refreshConversationImageAttachments\(conversationId, savedMessages\)/);
  assert.match(app, /refreshConversationImageAttachments\(conversationId, conversation\.messages \|\| \[\]\)/);
  assert.match(app, /conversationId,\s*\}\);/);
});

test("chat composer exposes manual selection of previous image context", () => {
  assert.match(html, /id="chat-image-context-picker"/);
  assert.match(html, /id="chat-image-context-options"/);
  assert.match(app, /function renderImageContextPicker\(\)/);
  assert.match(app, /manualImageContextAttachmentIds/);
  assert.match(app, /image_context_attachment_ids: submittedImageContextAttachmentIds/);
  assert.match(apiServer, /image_context_attachment_ids/);
  assert.match(css, /\.chat-image-context-option/);
  assert.match(app, /chat-image-context-thumbnail/);
  assert.match(app, /fetchConversationAttachmentDataUrl\(/);
  assert.match(html, /chat-image-context-help/);
  assert.match(css, /\.chat-image-context-help[^}]*font-size: 13px/);
});



test("ambiguous references with multiple images ask the user to select", () => {
  assert.match(app, /function hasAmbiguousImageReference\(prompt\)/);
  assert.match(app, /Which previous image do you mean\?/);
  assert.match(app, /if \(picker\) picker\.open = true/);
  assert.match(app, /conversationImageAttachments\.size < 2/);
});



test("manual previous-image selection is consumed after scheduler admission", () => {
  assert.match(app, /imageContextAttachmentIds: submittedImageContextAttachmentIds/);
  assert.match(app, /for \(const attachmentId of request\.imageContextAttachmentIds \|\| \[\]\)/);
  assert.match(app, /manualImageContextAttachmentIds\.delete\(attachmentId\)/);
});


test("Edit, Backup, and Branch preserve the correct conversation timeline through fresh inference", () => {
  const submitStart = app.indexOf('byId("chat-form").addEventListener("submit"');
  const submitEnd = app.indexOf("\n  function resetCurrentChat()", submitStart);
  assert.notEqual(submitStart, -1);
  assert.notEqual(submitEnd, -1);
  const submit = app.slice(submitStart, submitEnd);
  assert.match(submit, /const latestUserMessage = \[\.\.\.chatHistory\]\.reverse\(\)\.find/);
  assert.match(submit, /if \(isLatest\)[\s\S]*?editSavedMessageAndResubmit\(editState\.userMessage, message, false\)/);
  assert.match(submit, /confirmLabel: "Branch conversation"/);
  assert.match(submit, /alternateLabel: "Backup and replace"/);
  assert.match(submit, /if \(choice === "branch"\)[\s\S]*?createBranchAndResubmit\("edit", editState\.userMessage, message, true\)/);
  assert.match(submit, /else if \(choice === "clear"\)[\s\S]*?editSavedMessageAndResubmit\(editState\.userMessage, message, true\)/);

  const editStart = app.indexOf("async function editSavedMessageAndResubmit(");
  const editEnd = app.indexOf("\n  function renderAssistantAttemptSelectors", editStart);
  assert.notEqual(editStart, -1);
  assert.notEqual(editEnd, -1);
  const edit = app.slice(editStart, editEnd);
  assert.match(edit, /preserve_following_as_backup: preserveFollowingAsBackup/);
  assert.match(edit, /await loadSavedConversation\(conversationId, true, "replace"\)/);
  assert.match(edit, /message\.clientMessageId === edited\.client_message_id/);
  assert.match(edit, /chatHistory = chatHistory\.filter\(\(message\) => message\.messageId !== prompt\.messageId\)/);
  assert.match(edit, /pendingBranchTurn = \{message: prompt\}/);
  assert.match(edit, /restoreMessageAttachments\(prompt\.content\)/);
  assert.match(edit, /restoreMessageGenerationOptions\(prompt\.generationOptions\)/);
  assert.match(edit, /byId\("chat-form"\)\.requestSubmit\(\)/);

  const branchStart = app.indexOf("async function createBranchAndResubmit(");
  const branchEnd = app.indexOf("\n  async function createAssistantAnswerBranch", branchStart);
  assert.notEqual(branchStart, -1);
  assert.notEqual(branchEnd, -1);
  const branch = app.slice(branchStart, branchEnd);
  assert.match(branch, /operation,\s*message_id: userMessage\.messageId/);
  assert.match(branch, /operation === "edit" \? String\(editedText \|\| ""\) : null/);
  assert.match(branch, /await loadSavedConversation\(createdBranch\.id, true\)/);
  assert.match(branch, /pendingBranchTurn = \{message: branchUserMessage\}/);
  assert.match(branch, /byId\("chat-form"\)\.requestSubmit\(\)/);
  assert.match(branch, /The original conversation and its later messages will remain unchanged/);

  assert.match(app, /preserve_following_as_backup: preserveFollowingAsBackup/);
  assert.match(app, /\/restore-backup/);
  assert.match(app, /Restoring will replace the current edited continuation/);
  assert.match(app, /Restore backup/);
  assert.match(app, /activeConversationHasBackup/);
  assert.match(app, /permanently replacing the previous backup/);
  assert.match(app, /alternateTone: "danger"/);
  assert.match(app, /\/v1\/requests\/.*\/retry/);
  assert.match(app, /function renderAssistantAttemptSelectors\(area\)/);
  assert.match(app, /chat-attempt-selector/);
  assert.doesNotMatch(app, /data-regenerate-message/);
});


test("assistant answers can branch into a fresh conversation without regenerating or resubmitting", () => {
  assert.match(app, /data-branch-assistant-message/);
  assert.match(app, /Create a new conversation from this answer/);
  assert.match(app, /async function createAssistantAnswerBranch\(messageId\)/);
  assert.match(app, /operation: "assistant"/);
  assert.match(app, /The original conversation and its later messages will remain unchanged/);
  assert.match(app, /New conversation branched from/);
  assert.match(app, /button\[data-branch-assistant-message\]/);
  assert.match(apiServer, /operation not in \{"edit", "assistant"\}/);
  assert.match(apiServer, /expected_role = "user" if operation == "edit" else "assistant"/);
  const branchAction = app.match(/async function createAssistantAnswerBranch\(messageId\) \{([\s\S]*?)\n  async function editSavedMessageAndResubmit/);
  assert.ok(branchAction, "assistant branch action should be a separate workflow");
  assert.doesNotMatch(branchAction[1], /requestSubmit\(/);
});


test("message-level Regenerate and Retry stream as a new live assistant attempt", () => {
  assert.match(app, /endpoint = "\/v1\/chat\/completions"/);
  assert.match(app, /async function streamRetriedAssistantAttempt\(button, requestId\)/);
  assert.match(app, /const clientMessageId = sourceUser\?\.clientMessageId \|\| "retry-" \+ String\(requestId\)/);
  assert.match(app, /sourceNode\?\.dataset\.sourceUserMessageId\s*\|\|\s*"request-" \+ String\(requestId\)/);
  assert.match(app, /assistantNode\.dataset\.sourceUserMessageId = savedUser\.id/);
  assert.doesNotMatch(app, /!sourceUserMessageId \|\| !sourceUser \|\| !conversationId/);
  assert.match(app, /sourceUserNode\.dataset\.clientMessageId = clientMessageId/);
  assert.match(app, /\/v1\/requests\/" \+ encodeURIComponent\(requestId\) \+ "\/retry\/stream/);
  assert.match(app, /activeChatRequests\.set\(request\.localId, request\)/);
  assert.match(app, /assistantNodes\.setIdentity\(null, request\.requestId\)/);
  assert.match(app, /let attemptFrame = sourceNode\.closest\("\.chat-attempt-frame"\)/);
  assert.match(app, /attemptFrame\.appendChild\(assistantNodes\.node\)/);
  assert.match(app, /function renderAssistantAttemptSelectors\(area\)/);
  assert.match(app, /nodes\.length < 2 && !nodes\[0\]\.closest\("\.chat-attempt-frame"\)/);
  assert.match(app, /streamedMarkdownRenderer\.update\(request\.streamedAnswer\)/);
  assert.match(app, /} else if \(regenerate\) \{\s*await streamRetriedAssistantAttempt\(/);
  assert.match(app, /monitorRetriedConversationRequest\(/);
  assert.match(app, /if \(action === "retry"\) \{[\s\S]*?monitorRetriedConversationRequest/);
  assert.match(app, /waitForCancellationPersistence = cancelled && Boolean\(request\.requestId\)/);
  assert.match(app, /monitorRetriedConversationRequest\(request\.requestId, conversationId, true\)/);
  assert.match(apiServer, /retry\/stream/);
  assert.match(apiServer, /submit_operation=\(/);
  assert.match(app, /const retryPayload = \{[\s\S]*?model: byId\("chat-model"\)\.value[\s\S]*?currentChatGenerationOptions\(\)/);
  assert.match(app, /retryPayload\.thinking = retryThinkingToggle\.checked/);
  assert.match(app, /if \(succeeded \|\| request\.requestId\) \{\s*await loadSavedConversation/);
  assert.match(app, /Keep a pre-admission failure visible in the live attempt panel/);
  const streamRetry = apiServer.match(/def submit_retry\([\s\S]*?\n                    if response_model/);
  assert.ok(streamRetry, "streaming regenerate should have a dedicated submission path");
  assert.match(streamRetry[0], /owner\.manager\.submit_request\(/);
  assert.doesNotMatch(streamRetry[0], /owner\.manager\.retry_request\(/);
  assert.match(apiServer, /on_progress=on_progress/);
  assert.match(manager, /on_progress: Callable\[\[str, str\], None\] \| None = None/);
});

test("Manage Advanced preserves focus in numeric fields during automatic refresh", () => {
  const start = app.indexOf("function renderModels(models, status = {})");
  const end = app.indexOf("function renderRegisteredModels(models)", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const renderer = app.slice(start, end);
  assert.match(renderer, /const focusedAdvancedControl = document\.activeElement/);
  assert.match(renderer, /select\[data-load-gpu-policy\]/);
  assert.match(renderer, /input\[type=number\]\[data-load-gpu-ratio\]/);
  assert.match(renderer, /input\[type=number\]\[data-load-context-size\]/);
  assert.match(renderer, /input\[type=number\]\[data-load-parallel-requests\]/);
  assert.match(renderer, /loadBody\.contains\(focusedAdvancedControl\)/);
  assert.match(renderer, /if \([\s\S]*?loadBody\.contains\(focusedAdvancedControl\)\s*\) return;/);
});

test("Manage and Chat model residency indicators use live worker state without rebuilding the list", () => {
  const helperStart = app.indexOf("function modelResidency(");
  const helperEnd = app.indexOf("function renderModels(", helperStart);
  const renderStart = helperEnd;
  const renderEnd = app.indexOf("function renderRegisteredModels(models)", renderStart);
  assert.notEqual(helperStart, -1);
  assert.notEqual(helperEnd, -1);
  assert.notEqual(renderEnd, -1);
  const helper = app.slice(helperStart, helperEnd);
  const renderer = app.slice(renderStart, renderEnd);
  assert.match(helper, /status\.workers\[name\]/);
  assert.match(helper, /worker\.running \? \(worker\.sleeping \? "sleeping" : "running"\)/);
  assert.match(helper, /worker\?\.quarantined === true/);
  assert.match(helper, /resident: \(!worker \|\| worker\.running\) && \["running", "sleeping"\]\.includes\(state\) && !quarantined/);
  assert.match(renderer, /option\.dataset\.modelLabel = name/);
  assert.match(renderer, /option\.dataset\.registryState = registryState/);
  assert.match(renderer, /row\.dataset\.modelName = name/);
  assert.match(renderer, /updateModelResidencyIndicators\(status\)/);
  assert.match(app, /option\.textContent = \(residency\.resident \? \(residency\.sleeping \? "🌙 " : "🟢 "\) : ""\)/);
  assert.match(app, /indicator\.textContent = residency\.sleeping \? "🌙" : "●"/);
  assert.match(app, /indicator\.setAttribute\("role", "img"\)/);
  assert.match(app, /model-resident-sleeping/);
  assert.match(app, /mb\(model\.cache_size_bytes \/ \(1024 \*\* 2\)\)/);
  assert.match(app, /nameLabel\.title = name/);
  assert.match(css, /\.model-name-line[\s\S]*?min-width: 0/);
  assert.match(css, /\.model-resident-indicator[\s\S]*?flex: 0 0 12px/);
  assert.match(css, /\.model-name-label[\s\S]*?text-overflow: ellipsis/);
});

test("background status polling updates only model residency indicators", () => {
  const start = app.indexOf("async function refreshTopbar()");
  const end = app.indexOf("function refresh(forceConfig", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const refresh = app.slice(start, end);
  assert.match(refresh, /api\("\/v1\/status"\)/);
  assert.match(refresh, /latestStatus = statusResult\.value/);
  assert.match(refresh, /updateModelResidencyIndicators\(latestStatus\)/);
  assert.doesNotMatch(refresh, /renderModels\(/);
});



test("History supports independent selection, per-group select all, and progressive bulk-delete feedback", () => {
  assert.match(html, /id="history-select-all"/);
  assert.match(html, /id="history-delete-selected"/);
  assert.match(app, /let historySelectedConversationIds = new Set\(\)/);
  assert.match(app, /data-select-conversation/);
  assert.match(app, /historySelectedConversationIds\.add\(selectedId\)/);
  assert.match(app, /historySelectedConversationIds\.delete\(selectedId\)/);
  assert.match(app, /dataset\.selectHistoryGroup = label/);
  assert.match(app, /groupSelect\.checked = rows\.length > 0 && groupSelectedCount === rows\.length/);
  assert.match(app, /groupSelect\.indeterminate = groupSelectedCount > 0 && groupSelectedCount < rows\.length/);
  assert.match(app, /groupCheckbox\.closest\("\.history-group"\)/);
  assert.match(app, /historySelectedConversationIds\.add\(id\)/);
  assert.match(app, /Delete selected \(" \+ selectedCount \+ "\)/);
  assert.match(app, /Delete " \+ label \+ " and their saved image attachments\? This cannot be undone\./);
  assert.match(app, /window\.betterVRAMdConfirmation\.confirm\([\s\S]*?confirmLabel: "Delete", tone: "danger"/);
  const deleteStart = app.indexOf("async function deleteSelectedHistoryConversations()");
  const deleteEnd = app.indexOf('byId("history-delete-selected").addEventListener', deleteStart);
  assert.notEqual(deleteStart, -1);
  assert.notEqual(deleteEnd, -1);
  const deleteHandler = app.slice(deleteStart, deleteEnd);
  assert.match(deleteHandler, /beginOperationFeedback\(/);
  assert.match(deleteHandler, /updateOperationFeedback\([\s\S]*?Math\.round\(\(index \/ count\) \* 100\)/);
  assert.match(deleteHandler, /method: "DELETE"/);
  assert.match(deleteHandler, /failOperationFeedback\(/);
  assert.match(deleteHandler, /completeOperationFeedback\(/);
  assert.match(deleteHandler, /selectedIds\.includes\(request\.conversationId\)/);
  assert.match(app, /byId\("history-delete-selected"\)\.addEventListener\("click"/);
  assert.match(app, /byId\("history-select-all"\)\.addEventListener\("change"/);
  assert.match(app, /conversation-history"\)\.addEventListener\("change"/);
  assert.match(css, /\.conversation-select[^}]*accent-color: var\(--accent\)/);
  assert.match(css, /\.history-group-select-label/);
});


test("Current chats delete-all action is scoped to pinned conversations", () => {
  assert.match(html, /id="sidebar-current-delete-all"/);
  assert.match(html, /aria-label="Delete all Current chats"/);
  assert.match(app, /conversation\.pinned === true/);
  const start = app.indexOf("async function deleteAllCurrentConversations()");
  const end = app.indexOf('byId("sidebar-current-delete-all").addEventListener', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const handler = app.slice(start, end);
  assert.match(handler, /conversation\.pinned === true/);
  assert.match(handler, /Recent chats will not be affected/);
  assert.match(handler, /window\.betterVRAMdConfirmation\.confirm\(/);
  assert.match(handler, /confirmLabel: "Delete all", tone: "danger"/);
  assert.match(handler, /method: "DELETE"/);
  assert.match(handler, /selectedIds|currentIds/);
  assert.match(app, /deleteCurrent\.disabled = currentRows\.length === 0/);
  assert.match(css, /\.sidebar-current-delete-all:hover:not\(:disabled\)/);
});


test("Restoring a saved turn does not overwrite the current per-model Thinking preference", () => {
  const start = app.indexOf("function restoreMessageGenerationOptions(options)");
  const end = app.indexOf("function restoreMessageAttachments(content)", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const restore = app.slice(start, end);
  assert.match(restore, /updateThinkingControl\(\)/);
  assert.doesNotMatch(restore, /thinkingPreferences\[/);
  assert.doesNotMatch(restore, /saveThinkingPreferences\(\)/);
  assert.match(app, /byId\("chat-thinking"\)\.addEventListener\("change", \(\) => \{[\s\S]*?thinkingPreferences\[selectedName\] = byId\("chat-thinking"\)\.checked/);
  assert.match(app, /retryPayload\.thinking = retryThinkingToggle\.checked/);
});


test("global and per-model KV-cache placement settings are exposed", () => {
  assert.match(html, /id="config-kv-cache-placement"/);
  assert.match(app, /byId\("config-kv-cache-placement"\)\.value = config\.kv_cache_placement \?\? "gpu"/);
  assert.match(app, /kv_cache_placement: byId\("config-kv-cache-placement"\)\.value/);
  assert.match(app, /data-load-kv-cache-placement/);
  assert.match(app, /options\.kv_cache_placement = kvCachePlacement/);
  assert.match(app, /model\.kv_cache_placement === "ram"/);
  assert.match(app, /estimate\.kv_cache_placement === "ram"/);
});

test("per-model startup initialization loads then sleeps and exposes its preference", () => {
  assert.match(registry, /startup_initialize: bool = False/);
  assert.match(registry, /def set_startup_initialization\(/);
  assert.match(manager, /def _initialize_startup_models\(/);
  assert.match(manager, /self\.load_model\(name, \*\*load_kwargs\)/);
  assert.match(manager, /startup_initialization_options/);
  assert.match(manager, /load_kwargs\["gpu"\] = startup_options\["gpu"\]/);
  assert.match(manager, /load_kwargs\["context_size"\] = startup_options\["context_size"\]/);
  assert.match(manager, /load_kwargs\["parallel_requests"\] = startup_options\["parallel_requests"\]/);
  assert.match(manager, /load_kwargs\["kv_cache_placement"\] = startup_options\["kv_cache_placement"\]/);
  assert.match(manager, /retained = self\.sleep_model\(name\)/);
  assert.match(manager, /max_retained_sleeping_workers/);
  const registryView = app.slice(app.indexOf("function renderRegisteredModels"), app.indexOf("function renderDiscoveredModels"));
  assert.doesNotMatch(registryView, /startup-model-preference|startup-initialization|Auto-Init/);
  assert.match(app, /auto-init-toggle/);
  assert.match(app, /textContent = "Auto-Init"/);
  assert.match(app, /startup-initialization/);
  const manageStart = app.indexOf("function renderModels(models, status = {})");
  const manageEnd = app.indexOf("function renderRegisteredModels(models)", manageStart);
  const manage = app.slice(manageStart, manageEnd);
  assert.match(manage, /readModelAdvancedOptions\([\s\S]*?\.model-load-advanced/);
  assert.match(manage, /JSON\.stringify\(\{enabled, \.\.\.\(enabled \? startupOptions : \{\}\)\}\)/);
  assert.match(manage, /model\.startup_initialization_options = result\.data\?\.startup_initialization_options/);
  assert.match(manage, /const startupOptions = model\.startup_initialization_options \|\| \{\}/);
  assert.match(manage, /startupOptions\.context_size/);
  assert.match(manage, /data-load-kv-cache-placement/);
  assert.match(manage, /startupOptions\.parallel_requests/);
  assert.match(manage, /startupOptions\.kv_cache_placement/);
  assert.match(registry, /startup_initialization_options: dict \| None = None/);
  assert.match(css, /\.auto-init-toggle\.is-enabled/);
  assert.match(css, /\.auto-init-toggle\.is-disabled/);
});


test("Regenerate keeps each Tool event inside its owning answer-attempt tab", () => {
  const helperStart = app.indexOf("function insertToolEventNode(");
  const helperEnd = app.indexOf("\n  function renderLiveToolActivity", helperStart);
  assert.notEqual(helperStart, -1);
  assert.notEqual(helperEnd, -1);
  const insertion = app.slice(helperStart, helperEnd);
  assert.ok(insertion.includes('ownerMessage?.closest(".chat-attempt-frame")'));
  assert.ok(insertion.includes("ownerMessage.appendChild(node)"));

  const liveStart = app.indexOf("function renderLiveToolActivity(");
  const liveEnd = app.indexOf("\n  async function refreshLiveToolEventFromConversation", liveStart);
  const liveRenderer = app.slice(liveStart, liveEnd);
  assert.ok(liveRenderer.includes("insertToolEventNode(area, node, ownerMessage, anchorNode, requestId)"));

  const savedStart = app.indexOf("function renderConversationToolEvents(");
  const savedEnd = app.indexOf("\n  async function handleToolApprovalDecision", savedStart);
  const savedRenderer = app.slice(savedStart, savedEnd);
  assert.ok(savedRenderer.includes("insertToolEventNode(area, node, ownerMessage, null, requestId)"));
});

test("saved Tool events render as collapsed, text-only activity in chat and History preview", () => {
  assert.match(app, /function renderToolEventNode\(/);
  assert.match(app, /function renderConversationToolEvents\(/);
  assert.match(app, /renderConversationToolEvents\(area, conversation\.tool_events \|\| \[\]\)/);
  assert.match(app, /addText\(details, "pre", payload\(value\), "chat-tool-event-json"\)/);
  assert.doesNotMatch(app, /chat-tool-event-json[\s\S]{0,160}innerHTML/);
  assert.match(css, /\.chat-tool-event-payload\s*\{[^}]*font-size: 11px;/);
  assert.match(css, /\.chat-tool-event-json\s*\{[^}]*max-height: 220px;/);
});

test("chat auto-follow pauses on manual scroll and can be explicitly resumed", () => {
  assert.match(html, /class="chat-messages-wrap"/);
  assert.match(html, /id="chat-follow-latest"[^>]*hidden>↓ Latest/);
  assert.match(css, /\.chat-follow-latest\s*\{[^}]*position: absolute/);
  assert.match(css, /\.chat-messages-wrap\s*\{[^}]*display: flex;[^}]*flex: 1 1 auto;[^}]*min-height: 0;/);
  assert.match(css, /\.chat-messages\s*\{[^}]*min-height: 0;[^}]*overflow-y: auto;/);
  assert.match(app, /function updateChatFollowState\(\)/);
  const followStart = app.indexOf("function updateChatFollowState()");
  const followEnd = app.indexOf("\n  function scrollChatToLatest", followStart);
  const followState = app.slice(followStart, followEnd);
  assert.match(followState, /if \(!area\.querySelector\("\.chat-message"\)\)\s*\{\s*chatFollowEnabled = true;\s*button\.hidden = true;\s*return;/);
  assert.match(followState, /distanceFromBottom <= CHAT_FOLLOW_BOTTOM_THRESHOLD/);
  assert.match(app, /function scrollChatToLatest\(/);
  assert.match(app, /addEventListener\("scroll", updateChatFollowState/);
  assert.match(app, /addEventListener\("click", \(\) => scrollChatToLatest\(\)\)/);
  assert.match(app, /if \(!area \|\| area !== byId\("chat-messages"\) \|\| !chatFollowEnabled\) return;/);
  assert.match(app, /scrollChatRequestIntoView\(area, assistantNodes\.node, request\.requestId\)/);
});

test("new Tool calls follow the stream, while approval transitions refocus only once", () => {
  const liveStart = app.indexOf("function renderLiveToolActivity(");
  const liveEnd = app.indexOf("\n  async function refreshLiveToolEventFromConversation", liveStart);
  const live = app.slice(liveStart, liveEnd);
  assert.match(live, /const wasAwaitingApproval = existing\?\.dataset\.toolStatus === "awaiting_approval"/);
  assert.match(live, /if \(canDecide && !wasAwaitingApproval\)\s*\{[\s\S]*?scrollChatToLatest\(area\)/);
  assert.match(live, /else if \(chatFollowEnabled\)\s*\{[\s\S]*?scrollChatToLatest\(area\)/);
  const persistedStart = app.indexOf("function renderConversationToolEvents(");
  const persistedEnd = app.indexOf("\n  async function handleToolApprovalDecision", persistedStart);
  const persisted = app.slice(persistedStart, persistedEnd);
  assert.match(persisted, /wasAwaitingApproval/);
  assert.match(persisted, /hasApprovalActions && !wasAwaitingApproval/);
  assert.match(persisted, /else if \(chatFollowEnabled\)/);
});

test("live and persisted Tool cards deduplicate by durable event or request/call identity", () => {
  const liveStart = app.indexOf("function renderLiveToolActivity(");
  const liveEnd = app.indexOf("\n  async function refreshLiveToolEventFromConversation", liveStart);
  const live = app.slice(liveStart, liveEnd);
  assert.match(live, /item\.dataset\.toolActivityId === activity\.activity_id/);
  assert.match(live, /item\.dataset\.toolEventId === toolEventId/);
  assert.match(live, /item\.dataset\.requestId === requestId[\s\S]*?item\.dataset\.toolCallId === toolCallId/);
  assert.match(live, /node\.dataset\.toolCallId = toolCallId/);
  assert.match(live, /node\.dataset\.toolEventId = toolEventId/);

  const persistedStart = app.indexOf("function renderConversationToolEvents(");
  const persistedEnd = app.indexOf("\n  async function handleToolApprovalDecision", persistedStart);
  const persisted = app.slice(persistedStart, persistedEnd);
  assert.match(persisted, /item\.dataset\.toolEventId === event\.id/);
  assert.match(persisted, /item\.dataset\.requestId === requestId[\s\S]*?item\.dataset\.toolCallId === toolCallId/);
  assert.match(persisted, /node\.dataset\.toolCallId = toolCallId/);
});

test("terminal live Tool activity refreshes the same card from the persisted event immediately", () => {
  const liveStart = app.indexOf("function renderLiveToolActivity(");
  const liveEnd = app.indexOf("\n  async function refreshLiveToolEventFromConversation", liveStart);
  assert.notEqual(liveStart, -1);
  assert.notEqual(liveEnd, -1);
  const liveRenderer = app.slice(liveStart, liveEnd);
  assert.match(liveRenderer, /state !== "running"/);
  assert.match(liveRenderer, /refreshLiveToolEventFromConversation\(/);
  const approvalStart = app.indexOf('const actions = addText(card, "div", "", "chat-tool-approval-actions")');
  const approvalEnd = app.indexOf("\n    }\n    return node;", approvalStart);
  const approvalRenderer = app.slice(approvalStart, approvalEnd);
  assert.match(approvalRenderer, /await onDecision\([\s\S]*?button\.blur\(\);/);
  assert.match(app, /async function refreshLiveToolEventFromConversation\(/);
  assert.match(app, /response\.data\?\.tool_events \|\| \[\]/);
  assert.match(app, /renderConversationToolEvents\(area, \[event\]/);
});

test("live approval cards require the matching Tool event and request and expose scoped decisions", () => {
  assert.match(app, /approvalRequest\.tool_event_id === event\.id/);
  assert.match(app, /approvalRequest\.request_id/);
  assert.match(app, /\["Allow once", "allow_once"\]/);
  assert.match(app, /\["Always allow in this chat", "remember"\]/);
  assert.match(app, /\["Deny", "deny"\]/);
  assert.match(app, /\/v1\/plugins\/approvals\/resolve/);
  assert.match(app, /tool_event_id: approval\.toolEventId/);
  assert.match(app, /decision: approval\.decision/);
  assert.match(app, /actions\.dataset\.busy = "true"/);
});

test("native Tool approvals resume the live turn, with opaque continuation as fallback", () => {
  const start = app.indexOf("async function handleToolApprovalDecision(");
  const end = app.indexOf("\n  function appendMessage(", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const handler = app.slice(start, end);
  assert.ok(handler.includes("if (resolved.worker_turn_resumed === true)"));
  assert.ok(handler.includes('typeof handle !== "string" || !handle'));
  assert.ok(handler.includes("continuation_handle: handle"));
  assert.ok(handler.includes('"/v1/chat/continuations/stream"'));
  assert.ok(handler.includes("chat-tool-continuation-unavailable"));
  assert.ok(handler.includes("paused model turn is no longer available"));
  assert.match(apiServer, /path == "\/v1\/chat\/continuations\/stream"/);
});


test("live Tool activity is refreshed by durable event IDs across multiple Tool rounds", () => {
  assert.match(app, /const liveToolEventIds = new Set\(/);
  assert.match(app, /map\(\(outcome\) => outcome\?\.tool_event_id\)/);
  assert.match(app, /onlyEventIds = null/);
  assert.match(app, /onlyEventIds\.has\(event\.id\)/);
  assert.match(app, /onlyEventIds: liveToolEventIds/);
});


test("native live Tool approvals are presented in the active assistant turn", () => {
  assert.match(app, /renderLiveToolActivity\(byId\("chat-messages"\), token, assistantNodes\.node, conversationId\)/);
  const start = app.indexOf("function renderLiveToolActivity(");
  const end = app.indexOf("\n  function renderConversationToolEvents", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const renderer = app.slice(start, end);
  assert.match(renderer, /activity\.arguments/);
  assert.match(renderer, /activity\.approval_request/);
  assert.ok(renderer.includes("renderToolEventNode(event,"));
  assert.match(renderer, /handleToolApprovalDecision\(conversationId/);
  const eventRendererStart = app.indexOf("function renderToolEventNode(");
  const eventRendererEnd = app.indexOf("\n  function scrollChatRequestIntoView", eventRendererStart);
  assert.notEqual(eventRendererStart, -1);
  assert.notEqual(eventRendererEnd, -1);
  const eventRenderer = app.slice(eventRendererStart, eventRendererEnd);
  assert.match(eventRenderer, /"Allow once"/);
  assert.match(eventRenderer, /"Always allow in this chat"/);
  assert.match(eventRenderer, /"Deny"/);
  assert.match(app, /resolved\.worker_turn_resumed === true[\s\S]*?Continuing after Tool outcome/);
  const approvalStart = app.indexOf("async function handleToolApprovalDecision(");
  const approvalEnd = app.indexOf("\n  function appendMessage(", approvalStart);
  const approvalHandler = app.slice(approvalStart, approvalEnd);
  assert.ok(approvalHandler.includes("const resolvedEvent = resolved.tool_event"));
  assert.ok(approvalHandler.includes("renderConversationToolEvents(area, [resolvedEvent], {readOnly: true})"));
  assert.ok(!approvalHandler.includes('status.textContent = approval.decision === "deny"'));
  assert.match(renderer, /if \(canDecide && !wasAwaitingApproval\)[\s\S]*?scrollChatToLatest\(area\)/);
});


test("chat Tool availability controls render as accessible switches without changing per-chat behavior", () => {
  const start = app.indexOf("function renderChatToolSelector()");
  const end = app.indexOf("\n  async function refreshChatApprovalReview()", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const renderer = app.slice(start, end);
  assert.match(renderer, /input\.type = "checkbox"/);
  assert.match(renderer, /input\.role = "switch"/);
  assert.match(renderer, /input\.checked = checked/);
  assert.match(renderer, /input\.disabled = !canStart/);
  assert.match(renderer, /activeConversationId\s*\?\s*Boolean\(tool\.chat_active\)/);
  assert.match(renderer, /input\.disabled = !canStart && !checked/);
  assert.match(renderer, /const canStart = Boolean\(tool\.effective_global_selection_available\)[\s\S]*?hasPendingNewChatIntegrationSelection\(tool\)/);
  assert.match(renderer, /enabling starts the package and required Service dependencies/);
  assert.match(renderer, /pending === true/);
  assert.match(app, /let chatToolRowsLoaded = false/);
  assert.match(app, /let newChatToolDefaultsPending = true/);
  const defaultsStart = app.indexOf("async function applyPendingNewChatToolOverrides()");
  const defaultsEnd = app.indexOf("\n  async function startPluginForChatTool", defaultsStart);
  const defaults = app.slice(defaultsStart, defaultsEnd);
  assert.match(defaults, /if \(!chatToolRowsLoaded\) await refreshChatToolSelector\(\)/);
  assert.match(defaults, /if \(!newChatToolDefaultsPending && !pendingNewChatToolOverrides\.size\) return/);
  assert.match(defaults, /if \(!pendingNewChatToolOverrides\.has\(key\)\) pendingNewChatToolOverrides\.set\(key, false\)/);
  assert.match(defaults, /conversation_id: activeConversationId,\s*active/);
  const resetStart = app.indexOf("function resetCurrentChat()");
  const resetEnd = app.indexOf("\n  byId(\"new-chat\").addEventListener", resetStart);
  assert.match(app.slice(resetStart, resetEnd), /pendingNewChatToolOverrides\.clear\(\);[\s\S]*?chatToolRowsLoaded = false/);
  assert.match(app.slice(resetStart, resetEnd), /newChatToolDefaultsPending = true/);
  assert.match(app, /pendingNewChatToolOverrides\.clear\(\);\s*(?:pendingNewChatIntegrationSelections\.clear\(\);\s*)?newChatToolDefaultsPending = false;/);
  assert.match(renderer, /package stopped; start it in Toolbox Manage/);
  assert.match(renderer, /selecting starts the package/);
  assert.match(renderer, /toggle\.className = "chat-tool-switch"/);
  assert.match(app, /api\("\/v1\/plugins\/runtime"\)/);
  assert.match(app, /window\.betterVRAMdConfirmation\.confirm\([\s\S]*?confirmLabel: "Start Tool"/);
  assert.match(app, /\/v1\/plugins\/.*\/start/);
  assert.match(app, /startPluginForChatTool\(input\.dataset\.pluginId, input\.dataset\.componentId, input\)/);
  assert.match(app, /tool\.effective_global_selection_available/);
  assert.match(app, /hasPendingNewChatIntegrationSelection\(tool\)/);
  assert.match(app, /const needsConfirmation = runtime\.state !== "running" \|\| !tool\?\.dependencies_ready/);
  assert.match(app, /setChatToolActive\(input\.dataset\.pluginId, input\.dataset\.componentId, input\.checked, input\)/);
  assert.match(app, /pendingNewChatToolOverrides\.set\(key, Boolean\(active\)\)/);
  const startFlow = app.slice(
    app.indexOf("async function startPluginForChatTool("),
    app.indexOf('\n  document.addEventListener("change"', app.indexOf("async function startPluginForChatTool("))
  );
  const packageStart = startFlow.indexOf('"/start"');
  const savedChatActivation = startFlow.indexOf("conversation_id: activeConversationId");
  const pendingNewChatActivation = startFlow.indexOf('pendingNewChatToolOverrides.set(pluginId + "/" + componentId, true)');
  const selectorRefresh = startFlow.lastIndexOf("await refreshChatToolSelector()");
  assert.ok(startFlow.includes("active: true"));
  assert.ok(packageStart >= 0 && savedChatActivation > packageStart);
  assert.match(startFlow, /tool_component_ids: \[componentId\]/);
  assert.match(startFlow, /conversation_id: activeConversationId/);
  assert.match(startFlow, /pendingNewChatIntegrationSelections\.entries\(\)/);
  assert.match(app, /function hasPendingNewChatIntegrationSelection\(tool\)/);
  assert.match(app, /tool\.global_enabled !== true/);
  assert.match(app, /instance\?\.enabled && instance\.config_valid/);
  assert.match(startFlow, /integration_selections: pendingIntegrationSelections/);
  assert.ok(pendingNewChatActivation > packageStart);
  assert.ok(selectorRefresh > savedChatActivation);
  assert.match(startFlow, /enable this Tool in the current chat/);
  assert.match(css, /\.chat-tool-switch::after/);
  assert.match(css, /:has\(input:checked\) \.chat-tool-switch/);
  assert.match(css, /:focus-visible \+ span \+ \.chat-tool-switch/);
});


test("Thinking control and every Chat submission path require verified per-request toggle support", () => {
  assert.match(app, /function supportsPerRequestThinking\(capabilities\) \{[\s\S]*?supports_reasoning_channel === true[\s\S]*?supports_thinking_toggle === true/);
  const controlStart = app.indexOf("function updateThinkingControl(");
  const controlEnd = app.indexOf("\n  function formatTimestamp", controlStart);
  const control = app.slice(controlStart, controlEnd);
  assert.match(control, /const supported = supportsPerRequestThinking\(capabilities\)/);
  assert.match(control, /wrap\.hidden = !supported/);

  const branchStart = app.indexOf("async function createBranchAndResubmit(");
  const branchEnd = app.indexOf("\n  async function createAssistantAnswerBranch", branchStart);
  const branch = app.slice(branchStart, branchEnd);
  assert.match(branch, /const supportsThinking = supportsPerRequestThinking\(capabilities\)/);
  assert.match(branch, /\.\.\.\(supportsThinking \? \{thinking: byId\("chat-thinking"\)\.checked\} : \{\}\)/);

  const editStart = app.indexOf("async function editSavedMessageAndResubmit(");
  const editEnd = app.indexOf("\n  async function ", editStart + 10);
  const edit = app.slice(editStart, editEnd);
  assert.match(edit, /supportsPerRequestThinking\(capabilities\)/);
  assert.match(edit, /\{thinking: byId\("chat-thinking"\)\.checked\}/);

  assert.match(app, /const thinkingEnabled = supportsPerRequestThinking\(selectedCapabilities\)/);
  assert.match(app, /if \(retryThinkingToggle && !retryThinkingToggle\.disabled\) \{\s*retryPayload\.thinking = retryThinkingToggle\.checked/);
});

test("Summary controls inspect persisted summaries and interleave Tool-call JSON by issuing assistant message", () => {
  assert.match(html, /id="chat-summary-open"[^>]*>[\s\S]*?Summaries<\/button>/);
  assert.match(html, /id="context-summary-content"/);
  assert.doesNotMatch(html, /id="context-summary-generate"/);
  assert.match(app, /\/message-summaries/);
  assert.match(app, /renderContextMessageSummaries\(result\.data\)/);
  assert.match(app, /"context-message-summary-status status-" \+ String\(message\.status \|\| "missing"\)/);
  assert.match(app, /message\.status === "saved"/);
  assert.match(app, /message\.status === "stale"/);
  assert.match(app, /message\.status \|\| "missing"/);
  assert.match(app, /toolCalls = Array\.isArray\(result\?\.tool_calls\)/);
  assert.match(app, /Tool-call JSON summaries/);
  assert.doesNotMatch(app, /context-tool-result-summary-section/);
  assert.match(app, /toolCall\.tool_call_id/);
  assert.match(app, /toolCall\.summary/);
  assert.match(app, /toolCall\.assistant_position/);
  assert.match(app, /toolCall\.request_position/);
  assert.match(app, /function renderToolCallSummaryCards\(parent, toolCalls\)/);
  assert.doesNotMatch(app, /context-tool-call-summary-section/);
  const rendererStart = app.indexOf("function renderContextMessageSummaries(result)");
  const rendererEnd = app.indexOf("\n  byId(\"chat-summary-open\")", rendererStart);
  assert.notEqual(rendererStart, -1);
  assert.notEqual(rendererEnd, -1);
  const renderer = app.slice(rendererStart, rendererEnd);
  const sourceRender = renderer.indexOf('addText(source, "pre", formatSummarySourceContent(message.content))');
  const toolRender = renderer.indexOf("renderToolCallSummaryCards(messageSection, toolCallsByPosition.get(message.position) || [])");
  assert.ok(sourceRender >= 0);
  assert.ok(toolRender > sourceRender, "Tool-call cards must follow their issuing message card");
  assert.match(renderer, /Number\.isInteger\(toolCall\.assistant_position\)/);
  assert.match(renderer, /Number\.isInteger\(toolCall\.request_position\)/);
  assert.match(app, /Tool-result summaries are transient context-management output/);
  assert.match(apiServer, /\/message-summaries/);
  assert.match(css, /\.context-message-summary-card/);
});


test("chat generation settings are isolated by conversation and selected model", () => {
  assert.match(app, /CHAT_GENERATION_SETTINGS_KEY/);
  assert.match(app, /newChatGenerationSettingsScopeId = createNewChatGenerationSettingsScope\(\)/);
  assert.match(app, /stored\[scope\]\[modelName\]/);
  assert.match(app, /restoreChatGenerationSettings\(activeConversationId,\s*modelName\)/);
  assert.match(app, /function restoreChatGenerationSettings\(conversationId, modelName/);
  assert.match(app, /generationSettingsModel = modelName \|\| ""/);
  assert.match(app, /persistCurrentChatGenerationSettings\(conversationId,\s*generationSettingsModel/);
  assert.doesNotMatch(app, /CHAT_GENERATION_DEFAULTS_KEY|applyGlobalChatGenerationDefaults|saveCurrentChatGenerationDefaults/);
  assert.match(html, /Reset this chat and model/);
  assert.doesNotMatch(html, /Apply saved defaults|Save current settings as global defaults/);
});

test("chat maximum response token limit prefers the selected worker context", () => {
  assert.match(app, /latestStatus\.workers\?\.\[selectedName\]\?\.context_size/);
  assert.match(app, /latestStatus\.models = models\.data \|\| \[\]/);
  assert.match(app, /selectedModel\?\.context_size/);
  assert.match(app, /selectedModel\?\.context_size\s*\?\?\s*selectedModel\?\.startup_initialization_options\?\.context_size/);
  assert.match(lifecycle, /get_model_context_size/);
  assert.match(manager, /model_info\["context_size"\] = effective_context_size/);
});

test("advanced configuration groups appear as Settings submenus with one group shown at a time", () => {
  const start = app.indexOf("function renderAdvancedConfig(");
  const end = app.indexOf("\n  async function refreshAdvancedConfigInventory()", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const renderer = app.slice(start, end);
  assert.match(html, /id="settings-advanced-submenu"/);
  assert.match(renderer, /settings-advanced-submenu/);
  assert.match(renderer, /dataset\.settingsGroup = groupName/);
  assert.match(renderer, /groups\.get\(selectedAdvancedConfigGroup\)/);
  assert.match(renderer, /config-advanced-group-heading/);
  assert.doesNotMatch(renderer, /addText\(container, "details"/);
  assert.match(app, /renderAdvancedConfig\(advancedConfigValues, configFieldInventory, selectedAdvancedConfigGroup\)/);
  assert.match(css, /\.settings-advanced-submenu/);
  assert.match(css, /\.settings-advanced-subitem\.is-active/);
});


test("global resource and inference defaults remain editable and persistable while workers are loaded", () => {
  const start = app.indexOf("function renderConfig(");
  const end = app.indexOf("function projectorCompatibilityLabel(", start);
  const renderer = app.slice(start, end);
  assert.match(renderer, /byId\("config-save"\)\.disabled = locked/);
  assert.doesNotMatch(renderer, /form\.querySelectorAll\("input, select, button"\)/);
  assert.match(renderer, /save these global defaults at any time/);
  assert.match(app, /byId\("config-persist-save"\)\.addEventListener\("click"/);
});

test("Models Manage and Registry each have independent live search filters", () => {
  assert.match(html, /id="model-load-view"[\s\S]*?id="managed-model-search"[\s\S]*?id="models-load-body"/);
  assert.match(html, /id="model-registry-view"[\s\S]*?id="registered-model-search"/);
  assert.match(app, /byId\("managed-model-search"\)\.addEventListener\("input"/);
  assert.match(app, /managedModelSearchQuery\.trim\(\)/);
  assert.match(app, /No models match this search/);
  assert.match(app, /byId\("registered-model-search"\)\.addEventListener\("input"/);
  assert.match(app, /registeredModelSearchQuery\.trim\(\)/);
  assert.match(app, /No registered models match this search/);
  const start = app.indexOf("function renderModels(models, status = {})");
  const end = app.indexOf("function supportsPerRequestThinking(", start);
  const manage = app.slice(start, end);
  assert.match(manage, /const visibleModels = query[\s\S]*?models\.filter/);
  assert.match(manage, /for \(const model of models\)[\s\S]*?picker\.add\(option\)/);
  assert.match(manage, /for \(const model of visibleModels\)/);
  assert.match(manage, /const advancedState = managedModelAdvancedState/);
  assert.match(css, /\.registered-model-search-label/);
  assert.match(css, /\.managed-model-search-label/);
});


test("System Terminal and Logs views expose live read-only console and managed file readers", () => {
  assert.match(html, /id="view-terminal"[^>]*data-view-panel="terminal"/);
  assert.match(html, /id="terminal-output"/);
  assert.match(html, /id="terminal-detail"[^>]*class="muted compact system-console-detail"/);
  assert.match(html, /id="terminal-pause"/);
  assert.match(html, /id="view-logs"[^>]*data-view-panel="logs"/);
  assert.match(html, /id="logs-file-select"/);
  assert.match(html, /id="logs-output"/);
  assert.match(html, /id="logs-detail"[^>]*class="muted compact system-console-detail"/);
  assert.doesNotMatch(html, /Not connected|Reader unavailable/);
  assert.match(app, /\/v1\/system\/terminal\?after=/);
  assert.match(app, /\/v1\/system\/logs/);
  assert.match(app, /activeViewName === "terminal"/);
  assert.match(app, /activeViewName === "logs"/);
  assert.match(app, /hasActiveSelectionWithin\(output\)/);
  const terminalAppendStart = app.indexOf("function appendTerminalEntries(");
  const terminalAppendEnd = app.indexOf("\n  async function refreshTerminal", terminalAppendStart);
  assert.notEqual(terminalAppendStart, -1);
  assert.notEqual(terminalAppendEnd, -1);
  assert.match(app.slice(terminalAppendStart, terminalAppendEnd), /if \(!forceScroll && hasActiveSelectionWithin\(output\)\)/);
  const selectedLogStart = app.indexOf("async function refreshSelectedLog(");
  const selectedLogEnd = app.indexOf("\n  async function refreshLogs", selectedLogStart);
  assert.notEqual(selectedLogStart, -1);
  assert.notEqual(selectedLogEnd, -1);
  assert.match(app.slice(selectedLogStart, selectedLogEnd), /if \(!force && hasActiveSelectionWithin\(output\)\)/);
  assert.match(app, /refreshSelectedLog\(true\)/);
  assert.match(app, /const wasAtBottom = output\.scrollHeight - output\.scrollTop - output\.clientHeight <= 24/);
  assert.match(app, /if \(force \|\| wasAtBottom\) output\.scrollTop = output\.scrollHeight/);
  assert.match(app, /is-selection-paused/);
  assert.match(app, /document\.addEventListener\("selectionchange"/);
  const selectionHandlerStart = app.indexOf('document.addEventListener("selectionchange"');
  const terminalSelectionHandlerStart = app.indexOf('if (activeViewName === "terminal")', selectionHandlerStart);
  const terminalSelectionHandlerEnd = app.indexOf('if (activeViewName !== "logs") return;', terminalSelectionHandlerStart);
  const terminalSelectionHandler = app.slice(terminalSelectionHandlerStart, terminalSelectionHandlerEnd);
  assert.match(terminalSelectionHandler, /terminal-status.*Selection preserved/);
  assert.match(terminalSelectionHandler, /terminal-detail/);
  assert.match(terminalSelectionHandler, /appendTerminalEntries\(\)/);
  const selectionHandlerEnd = app.indexOf('byId("logs-refresh").addEventListener', selectionHandlerStart);
  const selectionHandler = app.slice(selectionHandlerStart, selectionHandlerEnd);
  assert.match(selectionHandler, /hasActiveSelectionWithin\(output\)/);
  assert.match(selectionHandler, /detail\.classList\.add\("is-selection-paused"\)/);
  assert.match(selectionHandler, /if \(detail\?\.classList\.contains\("is-selection-paused"\)\)/);
  assert.match(css, /\.system-console-detail\s*\{[^}]*font-size: 13px;/);
  assert.match(css, /\.system-console-detail\s*\{[^}]*margin: 0 0 16px;/);
  assert.match(css, /\.system-console-detail\[hidden\]\s*\{\s*display: none;/);
  assert.match(css, /\.system-console-detail\.is-selection-paused\s*\{[^}]*font-size: 14px;/);
  assert.match(apiServer, /path == "\/v1\/system\/terminal"/);
  assert.match(apiServer, /def _read_managed_log_file/);
  assert.match(apiServer, /stat\.S_ISLNK/);
  assert.match(css, /\.system-console-output/);
});


test("Library search filters the loaded files by filename and image/document type without changing source rows", () => {
  assert.match(html, /id="library-search"[^>]*type="search"/);
  assert.match(app, /byId\("library-search"\)\.addEventListener\("input"/);
  assert.match(app, /librarySearchQuery = byId\("library-search"\)\.value/);
  const matchStart = app.indexOf("function libraryFileMatchesSearch(");
  const renderStart = app.indexOf("function renderLibraryFiles()", matchStart);
  const renderEnd = app.indexOf("\n  const LIBRARY_PAGE_SIZE", renderStart);
  assert.notEqual(matchStart, -1);
  assert.notEqual(renderStart, -1);
  assert.notEqual(renderEnd, -1);
  const matcher = app.slice(matchStart, renderStart);
  const renderer = app.slice(renderStart, renderEnd);
  assert.match(matcher, /file\.filename/);
  assert.match(matcher, /file\.extension/);
  assert.match(matcher, /file\.mime_type/);
  assert.match(matcher, /startsWith\("image\/"\) \? "image" : "document"/);
  assert.match(matcher, /toLowerCase\(\)/);
  assert.match(renderer, /if \(!libraryRows\.length\)/);
  assert.match(renderer, /Your Library is empty/);
  assert.match(renderer, /No Library files match this search/);
  assert.match(renderer, /libraryRows\.filter\(\(file\) => libraryFileMatchesSearch\(file, query\)\)/);
  assert.doesNotMatch(renderer, /libraryRows\s*=|libraryRows\.(?:splice|shift|pop)/);
});

test("Library image previews allow blob CSP and release object URLs only after detaching the image", () => {
  const previewStart = app.indexOf("function releaseLibraryPreviewImage()");
  const previewEnd = app.indexOf('byId("library-files-body").addEventListener("click"', previewStart);
  assert.notEqual(previewStart, -1);
  assert.notEqual(previewEnd, -1);
  const preview = app.slice(previewStart, previewEnd);
  assert.match(preview, /libraryPreviewSequence/);
  assert.match(preview, /requestId !== libraryPreviewSequence/);
  assert.match(preview, /image\.removeAttribute\("src"\)/);
  assert.match(preview, /URL\.revokeObjectURL\(objectUrl\)/);
  assert.match(preview, /image\.src = objectUrl;[\s\S]*?URL\.revokeObjectURL\(previousObjectUrl\)/);
  assert.match(preview, /libraryPreviewRequestFileId/);
  assert.match(preview, /window\.addEventListener\("pagehide", closeLibraryPreview\)/);
  assert.match(app, /activeViewName === "library" && selected !== "library"\) closeLibraryPreview\(\)/);
  assert.match(app, /libraryPreviewFileId === file\.id \|\| libraryPreviewRequestFileId === file\.id/);
});


test("chat Configure exposes isolated Integration config overlays with field and full reset", () => {
  assert.match(toolboxContext, /"config_schema": dict\(component\.get\("config_schema"\) or \{\}\)/);
  assert.match(app, /data-chat-integration-config/);
  assert.match(app, /function integrationConfigDifference\(base, edited\)/);
  assert.match(app, /"Overridden in this chat"/);
  assert.match(app, /"Inherited from connection"/);
  assert.match(app, /data-reset-chat-integration-field/);
  assert.match(app, /data-reset-chat-integration-all/);
  assert.match(app, /method: "PUT",[\s\S]*?overlay: sparse/);
  assert.match(app, /method: "DELETE",[\s\S]*?path: pathParts/);
  assert.match(app, /Changes here do not affect global defaults or other chats/);
  assert.match(css, /\.chat-integration-config-editor/);
});


test("live Tool operations expose exact-event Cancel and confirmed Force Quit controls", () => {
  const rendererStart = app.indexOf("function renderToolEventNode(");
  const rendererEnd = app.indexOf("\n  function updateChatFollowState", rendererStart);
  const renderer = app.slice(rendererStart, rendererEnd);
  assert.match(renderer, /event\.status === "running"/);
  assert.match(renderer, /onCancel\(\)/);
  assert.match(renderer, /onForceQuit\(\)/);
  assert.match(renderer, /betterVRAMdConfirmation\.confirm\(/);
  assert.match(renderer, /Cancellation requested/);
  assert.match(renderer, /Process stopped/);

  const liveStart = app.indexOf("function renderLiveToolActivity(");
  const liveEnd = app.indexOf("\n  async function refreshLiveToolEventFromConversation", liveStart);
  const live = app.slice(liveStart, liveEnd);
  assert.match(live, /\/v1\/plugins\/operations\/cancel/);
  assert.match(live, /\/v1\/plugins\/operations\/force-quit/);
  assert.match(live, /tool_event_id: activity\.tool_event_id/);
  assert.match(live, /readOnly: false/);
});
