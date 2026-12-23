"use strict";


function chatDraftScopeKey(conversationId) {
  return typeof conversationId === "string" && conversationId
    ? "conversation:" + conversationId
    : "new-chat";
}

function chatDraftStorageKey(scopeKey) {
  return "composer:" + String(scopeKey || "new-chat");
}

function createChatDraftStore(adapters) {
  const {
    read,
    write,
    remove,
    readFallback,
    writeFallback,
    removeFallback,
  } = adapters || {};
  if (![read, write, remove, readFallback, writeFallback, removeFallback]
    .every((item) => typeof item === "function")) {
    throw new TypeError("Chat draft storage adapters must provide read, write, remove, and fallback operations.");
  }

  let writeQueue = Promise.resolve();
  function enqueue(operation) {
    writeQueue = writeQueue.catch(() => {}).then(operation);
    return writeQueue;
  }

  async function clear(key) {
    return enqueue(async () => {
      try { await remove(key); } catch {}
      try { await removeFallback(key); } catch {}
      return true;
    });
  }

  async function save(key, draft) {
    const snapshot = {
      text: typeof draft?.text === "string" ? draft.text : "",
      images: Array.isArray(draft?.images) ? draft.images : [],
      savedAt: Number(draft?.savedAt) || Date.now(),
    };
    return enqueue(async () => {
      if (!snapshot.text && snapshot.images.length === 0) {
        try { await remove(key); } catch {}
        try { await removeFallback(key); } catch {}
        return "cleared";
      }
      try {
        await write(key, snapshot);
        try { await removeFallback(key); } catch {}
        return "indexeddb";
      } catch {
        try {
          await writeFallback(key, snapshot.text);
          try { await remove(key); } catch {}
          return "fallback";
        } catch {
          return "failed";
        }
      }
    });
  }

  async function restore(key, options = {}) {
    await writeQueue.catch(() => {});
    let draft = null;
    let legacySource = null;
    try { draft = await read(key); } catch {}
    if (!draft && options.legacyKey && options.legacyKey !== key) {
      try { draft = await read(options.legacyKey); } catch {}
      if (draft) legacySource = options.legacyKey;
    }
    if (!draft) {
      try {
        const text = await readFallback(key);
        if (typeof text === "string" && text) draft = {text, images: []};
      } catch {}
    }
    if (!draft && options.legacyKey && options.legacyKey !== key) {
      try {
        const text = await readFallback(options.legacyKey);
        if (typeof text === "string" && text) {
          draft = {text, images: []};
          legacySource = options.legacyKey;
        }
      } catch {}
    }
    if (draft && legacySource) {
      const migrated = await save(key, draft);
      // Never discard a legacy IndexedDB draft containing images unless the
      // complete draft was copied successfully to IndexedDB.
      if (migrated === "indexeddb" || (
        migrated === "fallback" && (!Array.isArray(draft.images) || draft.images.length === 0)
      )) await clear(legacySource);
    }
    return draft;
  }

  return {save, clear, restore};
}

function canDetachChatSubmission(isSubmitting, request) {
  if (!isSubmitting) return true;
  return Boolean(
    request
    && typeof request.conversationId === "string"
    && request.conversationId
    && request.admitted !== true
  );
}

function chatRequestOwnsComposer(activeConversationId, composerRevision, request) {
  return Boolean(
    request
    && activeConversationId === request.conversationId
    && composerRevision === request.composerRevisionAtSubmit
  );
}

function chatDraftMatchesSubmission(draft, submittedDraft) {
  if (!draft || !submittedDraft) return false;
  const snapshot = (value) => JSON.stringify({
    text: typeof value.text === "string" ? value.text : "",
    images: (Array.isArray(value.images) ? value.images : []).map((image) => ({
      name: image.name || "",
      size: Number(image.size) || 0,
      mimeType: image.mimeType || "",
      libraryId: image.libraryId || null,
      dataUrl: image.dataUrl || "",
    })),
  });
  return snapshot(draft) === snapshot(submittedDraft);
}

function insertAssistantAfterUser(messages, clientMessageId, assistantMessage) {
  if (!Array.isArray(messages)) throw new TypeError("Conversation messages must be an array.");
  if (!assistantMessage || assistantMessage.role !== "assistant") {
    throw new TypeError("The inserted turn must be an assistant message.");
  }
  const userIndex = messages.findIndex((message) =>
    message?.role === "user" && message.clientMessageId === clientMessageId
  );
  if (userIndex < 0) return [...messages, assistantMessage];
  const existingAssistant = messages[userIndex + 1];
  if (
    existingAssistant?.role === "assistant"
    && assistantMessage.requestId != null
    && existingAssistant.requestId === assistantMessage.requestId
  ) {
    return messages.map((message, index) => (
      index === userIndex + 1 ? assistantMessage : message
    ));
  }
  return [
    ...messages.slice(0, userIndex + 1),
    assistantMessage,
    ...messages.slice(userIndex + 1),
  ];
}

function findRunningChatRequest(requests) {
  for (const request of requests || []) {
    if (
      request?.status === "running"
      || (request?.status === "cancelling" && request.started === true)
    ) {
      return request;
    }
  }
  return null;
}

function abortChatRequest(request) {
  if (!request?.controller?.signal || request.controller.signal.aborted) return false;
  request.controller.abort();
  return true;
}

function requestsForConversation(requests, conversationId) {
  if (typeof conversationId !== "string" || !conversationId) return [];
  return [...(requests || [])].filter((request) =>
    request?.conversationId === conversationId
  );
}

function appendFailedTurn(messages, {answer = "", thinking = "", interruption = "failed"} = {}) {
  const hasPartialAnswer = typeof answer === "string" && Boolean(answer.trim());
  const previous = messages.map((item, index) => (
    !hasPartialAnswer
    && index === messages.length - 1
    && item.role === "user"
      ? {...item, incomplete: true}
      : item
  ));
  return [
    ...previous,
    {
      role: "assistant",
      content: typeof answer === "string" ? answer : "",
      ...(typeof thinking === "string" && thinking ? {thinking} : {}),
      interruption,
      ...(!hasPartialAnswer ? {incomplete: true} : {}),
    },
  ];
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {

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
  };
} else if (typeof window !== "undefined") {
  window.betterVRAMdChatContext = {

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
  };
}
