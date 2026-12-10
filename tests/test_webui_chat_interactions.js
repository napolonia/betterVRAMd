"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const app = fs.readFileSync(
  path.join(__dirname, "..", "vramd", "web", "app.js"),
  "utf8",
);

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

test("conversation navigation can detach a request after it owns a conversation", () => {
  assert.match(app, /function releasePendingChatSubmissionForNavigation\(\)/);
  assert.match(app, /canDetachChatSubmission\(/);
  assert.match(app, /if \(!releasePendingChatSubmissionForNavigation\(\)\)/);
  assert.match(app, /chatRequestOwnsComposer\(/);
  assert.match(app, /clearStoredChatDraftIfSubmissionMatches\(request\)/);
});

test("sidebar current chats sort independently of which pinned chat is selected", () => {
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
  assert.match(currentRows, /conversation\.pinned === true \|\| conversation\.id === activeConversationId/);
  assert.match(currentRows, /Number\(right\.updated_at \|\| 0\) - Number\(left\.updated_at \|\| 0\)/);
  assert.doesNotMatch(currentRows, /conversation\.id !== activeConversationId/);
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
