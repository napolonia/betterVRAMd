"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { mergeRequestHistory, buildConversationFromRequest } = require("../vramd/web/request-history.js");

test("merges new snapshots without dropping previously loaded rows", () => {
  const previouslyLoaded = [
    { request_id: 100, created_at: 100 },
    { request_id: 99, created_at: 99 },
    { request_id: 98, created_at: 98 },
    { request_id: 97, created_at: 97 },
  ];
  const refreshedNewest = [
    { request_id: 102, created_at: 102 },
    { request_id: 101, created_at: 101 },
    { request_id: 100, created_at: 100, status: "completed" },
  ];

  const merged = mergeRequestHistory(previouslyLoaded, refreshedNewest);

  assert.deepEqual(
    merged.map((request) => request.request_id),
    [102, 101, 100, 99, 98, 97]
  );
  assert.equal(merged.find((request) => request.request_id === 100).status, "completed");
});

test("deduplicates request IDs and sorts equal timestamps by descending ID", () => {
  const merged = mergeRequestHistory(
    [
      { request_id: 8, created_at: 10, status: "queued" },
      { request_id: 7, created_at: 10 },
    ],
    [
      { request_id: 8, created_at: 10, status: "running" },
      { request_id: 9, created_at: 10 },
    ]
  );

  assert.deepEqual(merged.map((request) => request.request_id), [9, 8, 7]);
  assert.equal(merged[1].status, "running");
});

test("ignores malformed rows without request IDs", () => {
  const merged = mergeRequestHistory(
    [null, {}, { request_id: 1, created_at: "invalid" }],
    [{ request_id: 2, created_at: 5 }]
  );

  assert.deepEqual(merged.map((request) => request.request_id), [2, 1]);
});

test("restores a completed chat with its original transcript and answer", () => {
  const request = {
    status: "completed",
    messages: [["system", "Be brief"], ["user", "Hello"], ["assistant", "Hi"]],
    result: { text: "Hello to you too" },
  };
  assert.deepEqual(buildConversationFromRequest(request), [
    { role: "system", content: "Be brief" },
    { role: "user", content: "Hello" },
    { role: "assistant", content: "Hi" },
    { role: "assistant", content: "Hello to you too" },
  ]);
});

test("restores partial failed chat output but rejects malformed or plain-completion requests", () => {
  const request = {
    status: "completed",
    messages: [["user", "Hello"]],
    result: { text: "Hi" },
  };
  assert.deepEqual(buildConversationFromRequest({ ...request, status: "failed" }), [
    { role: "user", content: "Hello" },
    { role: "assistant", content: "Hi", interruption: "failed" },
  ]);
  assert.equal(buildConversationFromRequest({
    ...request, messages: [["tool", "not supported"]],
  }), null);
  assert.equal(buildConversationFromRequest({ ...request, result: null }), null);
  assert.equal(buildConversationFromRequest({
    status: "completed", prompt: "plain completion", result: { text: "answer" },
  }), null);
});



test("buildConversationFromRequest restores model-emitted reasoning separately", () => {
  const request = {
    status: "completed",
    messages: [["user", "Solve this"], ["assistant", "Earlier answer"]],
    result: {text: "Final answer", reasoning_text: "Reasoned through the steps"},
  };

  assert.deepEqual(buildConversationFromRequest(request), [
    {role: "user", content: "Solve this"},
    {role: "assistant", content: "Earlier answer"},
    {
      role: "assistant",
      content: "Final answer",
      thinking: "Reasoned through the steps",
    },
  ]);
});



test("buildConversationFromRequest restores partial reasoning after cancellation", () => {
  const request = {
    status: "cancelled",
    messages: [["user", "Solve this"]],
    result: {text: "partial answer", reasoning_text: "partial thought"},
  };

  assert.deepEqual(buildConversationFromRequest(request), [
    {role: "user", content: "Solve this"},
    {
      role: "assistant",
      content: "partial answer",
      thinking: "partial thought",
      interruption: "cancelled",
    },
  ]);
});


test("buildConversationFromRequest restores partial answer after failure", () => {
  const request = {
    status: "failed",
    messages: [["user", "Question"]],
    result: {text: "partial answer", reasoning_text: ""},
  };

  assert.deepEqual(buildConversationFromRequest(request), [
    {
      role: "user",
      content: "Question",
    },
    {
      role: "assistant",
      content: "partial answer",
      interruption: "failed",
    },
  ]);
});



test("buildConversationFromRequest marks whitespace-only failed output as incomplete", () => {
  const request = {
    status: "failed",
    messages: [["user", "Question that did not receive an answer"]],
    result: {text: "   ", reasoning_text: ""},
  };

  assert.deepEqual(buildConversationFromRequest(request), [
    {
      role: "user",
      content: "Question that did not receive an answer",
      incomplete: true,
    },
    {
      role: "assistant",
      content: "",
      incomplete: true,
      interruption: "incomplete",
    },
  ]);
});


test("buildConversationFromRequest restores reasoning-only interrupted output", () => {
  const request = {
    status: "cancelled",
    messages: [["user", "Question"]],
    result: {text: "", reasoning_text: "partial thought"},
  };

  assert.deepEqual(buildConversationFromRequest(request), [
    {role: "user", content: "Question", incomplete: true},
    {
      role: "assistant",
      content: "",
      thinking: "partial thought",
      incomplete: true,
      interruption: "incomplete",
    },
  ]);
});


test("restores a completed empty response without reasoning as an incomplete recoverable turn", () => {
  const request = {
    status: "completed",
    messages: [["user", "Question with no answer"]],
    result: {text: "", reasoning_text: "", finish_reason: "length"},
  };

  assert.deepEqual(buildConversationFromRequest(request), [
    {role: "user", content: "Question with no answer", incomplete: true},
    {
      role: "assistant",
      content: "",
      incomplete: true,
      interruption: "incomplete",
    },
  ]);
});


test("restores reasoning-only completed output as an incomplete recoverable turn", () => {
  const request = {
    status: "completed",
    messages: [["user", "Question"]],
    result: {text: "", reasoning_text: "unfinished reasoning", finish_reason: "length"},
  };

  assert.deepEqual(buildConversationFromRequest(request), [
    {role: "user", content: "Question", incomplete: true},
    {
      role: "assistant",
      content: "",
      thinking: "unfinished reasoning",
      incomplete: true,
      interruption: "incomplete",
    },
  ]);
});
