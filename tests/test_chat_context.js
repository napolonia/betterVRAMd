"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { prepareChatContext } = require("../vramd/web/chat-context.js");

test("context trimming never keeps half of a completed exchange", () => {
  const messages = [
    {role: "user", content: "Old question"},
    {role: "assistant", content: "Old answer"},
    {role: "user", content: "Newest prompt"},
  ];

  const result = prepareChatContext(messages, {
    maxChars: 1000,
    messageLimit: 2,
    maxImages: 4,
    maxImageBytes: 1024,
  });

  assert.deepEqual(result.messages, [
    {role: "user", content: "Newest prompt"},
  ]);
  assert.equal(result.omitted, 2);
});

test("context trimming keeps a completed exchange together when it fits", () => {
  const messages = [
    {role: "user", content: "Earlier question"},
    {role: "assistant", content: "Earlier answer"},
    {role: "user", content: "Newest prompt"},
  ];

  const result = prepareChatContext(messages, {
    maxChars: 1000,
    messageLimit: 3,
    maxImages: 4,
    maxImageBytes: 1024,
  });

  assert.deepEqual(result.messages, messages);
  assert.equal(result.omitted, 0);
});

test("context trimming does not retain an orphaned assistant when its turn exceeds budget", () => {
  const messages = [
    {role: "user", content: "Old question"},
    {role: "assistant", content: "A".repeat(900)},
    {role: "user", content: "Newest prompt"},
  ];

  const result = prepareChatContext(messages, {
    maxChars: 100,
    messageLimit: 24,
    maxImages: 4,
    maxImageBytes: 1024,
  });

  assert.deepEqual(result.messages, [
    {role: "user", content: "Newest prompt"},
  ]);
  assert.equal(result.omitted, 2);
});

test("context trimming excludes incomplete exchanges and retains the latest prompt", () => {
  const messages = [
    {role: "user", content: "Completed question"},
    {role: "assistant", content: "Completed answer"},
    {role: "user", content: "Unanswered question", incomplete: true},
    {role: "assistant", content: "", incomplete: true},
    {role: "user", content: "Continue here"},
  ];

  const result = prepareChatContext(messages, {
    maxChars: 1000,
    messageLimit: 24,
    maxImages: 4,
    maxImageBytes: 1024,
  });

  assert.deepEqual(result.messages, [
    {role: "user", content: "Completed question"},
    {role: "assistant", content: "Completed answer"},
    {role: "user", content: "Continue here"},
  ]);
  assert.equal(result.omitted, 2);
});

test("the newest prompt is retained intact when it alone exceeds the approximate budget", () => {
  const messages = [{role: "user", content: "A".repeat(300)}];

  const result = prepareChatContext(messages, {
    maxChars: 100,
    messageLimit: 24,
    maxImages: 4,
    maxImageBytes: 1024,
  });

  assert.deepEqual(result.messages, messages);
  assert.equal(result.oversizedLatest, true);
});
