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
