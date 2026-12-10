"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {
  prepareChatContext,
  appendFailedTurn,
  insertAssistantAfterUser,
  findRunningChatRequest,
  requestsForConversation,
  abortChatRequest,
} = require("../vramd/web/chat-context.js");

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

test("a failed turn with no answer is marked incomplete and excluded from follow-up context", () => {
  const failed = appendFailedTurn(
    [{role: "user", content: "Unanswered prompt"}],
    {answer: "", thinking: "Partial reasoning", interruption: "failed"}
  );

  assert.deepEqual(failed, [
    {role: "user", content: "Unanswered prompt", incomplete: true},
    {
      role: "assistant",
      content: "",
      thinking: "Partial reasoning",
      interruption: "failed",
      incomplete: true,
    },
  ]);
  const next = prepareChatContext([
    ...failed,
    {role: "user", content: "A new follow-up"},
  ], {
    maxChars: 1000,
    messageLimit: 24,
    maxImages: 4,
    maxImageBytes: 1024,
  });
  assert.deepEqual(next.messages, [
    {role: "user", content: "A new follow-up"},
  ]);
});

test("a failed turn with useful partial output remains available as context", () => {
  const failed = appendFailedTurn(
    [{role: "user", content: "Partially answered prompt"}],
    {answer: "Useful partial answer", thinking: "Reasoning", interruption: "cancelled"}
  );

  assert.deepEqual(failed, [
    {role: "user", content: "Partially answered prompt"},
    {
      role: "assistant",
      content: "Useful partial answer",
      thinking: "Reasoning",
      interruption: "cancelled",
    },
  ]);
  const next = prepareChatContext([
    ...failed,
    {role: "user", content: "Continue from that result"},
  ], {
    maxChars: 1000,
    messageLimit: 24,
    maxImages: 4,
    maxImageBytes: 1024,
  });
  assert.deepEqual(next.messages, [
    ...failed,
    {role: "user", content: "Continue from that result"},
  ]);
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


test("image-bearing exchanges are trimmed atomically against image count and byte limits", () => {
  const image = (size) => ({
    type: "image_url",
    image_url: {url: "data:image/png;base64," + "A".repeat(size)},
  });
  const messages = [
    {role: "user", content: [{type: "text", text: "Older image question"}, image(400)]},
    {role: "assistant", content: "Older image answer"},
    {role: "user", content: "Newest prompt"},
  ];

  const result = prepareChatContext(messages, {
    maxChars: 2000,
    messageLimit: 24,
    maxImages: 4,
    maxImageBytes: 128,
  });

  assert.deepEqual(result.messages, [
    {role: "user", content: "Newest prompt"},
  ]);
  assert.equal(result.omitted, 2);
});

test("failed turns preserve submitted image and Library attachment content", () => {
  const submittedContent = [
    {type: "text", text: "Describe and summarize these"},
    {type: "library_document", filename: "notes.md", content_text: "Saved document snapshot"},
    {type: "image_url", image_url: {url: "data:image/png;base64,AAAA"}},
  ];
  const failed = appendFailedTurn(
    [{role: "user", content: submittedContent}],
    {answer: "Partial visual summary", interruption: "cancelled"}
  );

  assert.deepEqual(failed[0].content, submittedContent);
  const followup = prepareChatContext([
    ...failed,
    {role: "user", content: "Continue from the partial summary"},
  ], {
    maxChars: 2000,
    messageLimit: 24,
    maxImages: 4,
    maxImageBytes: 1024,
  });
  assert.deepEqual(followup.messages, [
    ...failed,
    {role: "user", content: "Continue from the partial summary"},
  ]);
});

test("unanswered failed turns exclude their submitted attachments from follow-up context", () => {
  const submittedContent = [
    {type: "text", text: "Describe this"},
    {type: "image_url", image_url: {url: "data:image/png;base64,AAAA"}},
  ];
  const failed = appendFailedTurn(
    [{role: "user", content: submittedContent}],
    {answer: "", thinking: "Partial reasoning", interruption: "failed"}
  );
  const followup = prepareChatContext([
    ...failed,
    {role: "user", content: "Try a different question"},
  ], {
    maxChars: 2000,
    messageLimit: 24,
    maxImages: 4,
    maxImageBytes: 1024,
  });

  assert.deepEqual(followup.messages, [
    {role: "user", content: "Try a different question"},
  ]);
});


test("assistant outcomes are inserted beside their own user turn when later turns exist", () => {
  const messages = [
    {role: "user", content: "First prompt", clientMessageId: "first"},
    {role: "user", content: "Second prompt", clientMessageId: "second"},
    {role: "user", content: "Third prompt", clientMessageId: "third"},
  ];
  const firstAnswer = {
    role: "assistant", content: "First answer", requestId: "41",
  };

  const afterFirst = insertAssistantAfterUser(messages, "first", firstAnswer);
  const afterSecond = insertAssistantAfterUser(afterFirst, "second", {
    role: "assistant", content: "Second answer", requestId: "42",
  });

  assert.deepEqual(afterSecond.map((item) => item.content), [
    "First prompt", "First answer",
    "Second prompt", "Second answer",
    "Third prompt",
  ]);
  assert.equal(messages.length, 3, "the original history is not mutated");
});

test("assistant insertion replaces a duplicate outcome for the same request", () => {
  const messages = [
    {role: "user", content: "Prompt", clientMessageId: "turn"},
    {role: "assistant", content: "Old partial", requestId: "51"},
  ];

  const result = insertAssistantAfterUser(messages, "turn", {
    role: "assistant", content: "Final answer", requestId: "51",
  });

  assert.equal(result.length, 2);
  assert.equal(result[1].content, "Final answer");
});


test("active request selection distinguishes queued work from a running generation", () => {
  const requests = [
    {conversationId: "chat-a", status: "queued"},
    {conversationId: "chat-b", status: "running"},
    {conversationId: "chat-a", status: "cancelling", started: true},
  ];

  assert.equal(findRunningChatRequest(requests), requests[1]);
  assert.deepEqual(requestsForConversation(requests, "chat-a"), [
    requests[0], requests[2],
  ]);
  assert.deepEqual(requestsForConversation(requests, "chat-b"), [requests[1]]);
  assert.equal(findRunningChatRequest([{status: "queued"}]), null);
});


test("cancelling a queued request does not report a model as awake", () => {
  assert.equal(findRunningChatRequest([
    {status: "queued"},
    {status: "cancelling", started: false},
  ]), null);
  const runningCancellation = {status: "cancelling", started: true};
  assert.equal(findRunningChatRequest([runningCancellation]), runningCancellation);
});


test("cancelling one chat request leaves other request streams untouched", () => {
  const first = {controller: new AbortController()};
  const second = {controller: new AbortController()};

  assert.equal(abortChatRequest(first), true);
  assert.equal(first.controller.signal.aborted, true);
  assert.equal(second.controller.signal.aborted, false);
  assert.equal(abortChatRequest(first), false);
  assert.equal(abortChatRequest(second), true);
  assert.equal(second.controller.signal.aborted, true);
});
