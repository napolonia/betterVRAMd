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
  chatDraftScopeKey,
  chatDraftStorageKey,
  createChatDraftStore,
  canDetachChatSubmission,
  chatRequestOwnsComposer,
  chatDraftMatchesSubmission,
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



test("a submitted chat can detach from the shared composer while admission is pending", () => {
  assert.equal(canDetachChatSubmission(false, null), true);
  assert.equal(canDetachChatSubmission(true, null), false);
  assert.equal(canDetachChatSubmission(true, {
    conversationId: null,
    admitted: false,
  }), false);
  assert.equal(canDetachChatSubmission(true, {
    conversationId: "conversation-a",
    admitted: false,
  }), true);
  assert.equal(canDetachChatSubmission(true, {
    conversationId: "conversation-a",
    admitted: true,
  }), false);
});

test("a request only clears the composer that still belongs to its conversation and revision", () => {
  const request = {
    conversationId: "conversation-a",
    composerRevisionAtSubmit: 7,
  };
  assert.equal(chatRequestOwnsComposer("conversation-a", 7, request), true);
  assert.equal(chatRequestOwnsComposer("conversation-b", 7, request), false);
  assert.equal(chatRequestOwnsComposer("conversation-a", 8, request), false);
});

test("admission clears only the submitted draft and preserves a newer draft", () => {
  const submitted = {
    text: "Prompt being queued",
    images: [{
      name: "photo.png",
      size: 12,
      mimeType: "image/png",
      libraryId: null,
      dataUrl: "data:image/png;base64,AAAA",
    }],
  };
  assert.equal(chatDraftMatchesSubmission({
    ...submitted,
    savedAt: 123,
  }, submitted), true);
  assert.equal(chatDraftMatchesSubmission({
    text: "A newer draft",
    images: submitted.images,
  }, submitted), false);
  assert.equal(chatDraftMatchesSubmission({
    text: submitted.text,
    images: [],
  }, submitted), false);
});

function createMemoryDraftStore() {
  const drafts = new Map();
  const fallback = new Map();
  const store = createChatDraftStore({
    read: async (key) => drafts.get(key) || null,
    write: async (key, value) => { drafts.set(key, structuredClone(value)); },
    remove: async (key) => { drafts.delete(key); },
    readFallback: async (key) => fallback.get(key) ?? null,
    writeFallback: async (key, value) => { fallback.set(key, value); },
    removeFallback: async (key) => { fallback.delete(key); },
  });
  return {store, drafts, fallback};
}

test("chat draft keys isolate saved conversations from New Chat", () => {
  assert.equal(chatDraftScopeKey(null), "new-chat");
  assert.equal(chatDraftScopeKey("chat-a"), "conversation:chat-a");
  assert.equal(chatDraftStorageKey("new-chat"), "composer:new-chat");
  assert.equal(chatDraftStorageKey("conversation:chat-a"), "composer:conversation:chat-a");
});

test("chat draft store saves and restores independent conversation drafts", async () => {
  const {store} = createMemoryDraftStore();
  await Promise.all([
    store.save("composer:conversation:a", {text: "Draft A", images: []}),
    store.save("composer:conversation:b", {text: "Draft B", images: []}),
    store.save("composer:new-chat", {text: "New chat draft", images: []}),
  ]);

  assert.equal((await store.restore("composer:conversation:a")).text, "Draft A");
  assert.equal((await store.restore("composer:conversation:b")).text, "Draft B");
  assert.equal((await store.restore("composer:new-chat")).text, "New chat draft");
});

test("clearing a sent conversation draft does not clear another conversation or New Chat", async () => {
  const {store} = createMemoryDraftStore();
  await store.save("composer:conversation:a", {text: "Sent", images: []});
  await store.save("composer:conversation:b", {text: "Keep B", images: []});
  await store.save("composer:new-chat", {text: "Keep new", images: []});

  await store.clear("composer:conversation:a");

  assert.equal(await store.restore("composer:conversation:a"), null);
  assert.equal((await store.restore("composer:conversation:b")).text, "Keep B");
  assert.equal((await store.restore("composer:new-chat")).text, "Keep new");
});

test("legacy global draft migrates to New Chat without losing image data", async () => {
  const {store, drafts} = createMemoryDraftStore();
  drafts.set("composer", {
    text: "Legacy draft",
    images: [{name: "photo.png", size: 12, mimeType: "image/png", dataUrl: "data:image/png;base64,AAAA"}],
  });

  const restored = await store.restore("composer:new-chat", {legacyKey: "composer"});

  assert.equal(restored.text, "Legacy draft");
  assert.equal(restored.images.length, 1);
  assert.equal(drafts.has("composer"), false);
  assert.equal(drafts.get("composer:new-chat").images.length, 1);
});

test("legacy text fallback migrates into the New Chat draft record", async () => {
  const {store, drafts, fallback} = createMemoryDraftStore();
  fallback.set("legacy", "Old browser draft");
  const migrated = await store.restore("new-chat", {legacyKey: "legacy"});

  assert.equal(migrated.text, "Old browser draft");
  assert.equal(drafts.get("new-chat").text, "Old browser draft");
  assert.equal(fallback.has("legacy"), false);
});

test("empty chat draft save clears only its own storage key", async () => {
  const {store, drafts, fallback} = createMemoryDraftStore();
  await store.save("a", {text: "A", images: []});
  await store.save("b", {text: "B", images: []});
  await store.save("a", {text: "", images: []});

  assert.equal(drafts.has("a"), false);
  assert.equal(drafts.get("b").text, "B");
  assert.equal(fallback.has("a"), false);
});


test("text-only fallback does not claim image attachments were persisted", async () => {
  const fallback = new Map();
  const store = createChatDraftStore({
    read: async () => { throw new Error("IndexedDB unavailable"); },
    write: async () => { throw new Error("IndexedDB unavailable"); },
    remove: async () => { throw new Error("IndexedDB unavailable"); },
    readFallback: async (key) => fallback.get(key) ?? null,
    writeFallback: async (key, text) => { fallback.set(key, text); },
    removeFallback: async (key) => { fallback.delete(key); },
  });

  assert.equal(await store.save("draft", {
    text: "Keep the text",
    images: [{name: "photo.png", dataUrl: "data:image/png;base64,AAAA"}],
  }), "fallback");
  const restored = await store.restore("draft");
  assert.equal(restored.text, "Keep the text");
  assert.deepEqual(restored.images, []);
});
