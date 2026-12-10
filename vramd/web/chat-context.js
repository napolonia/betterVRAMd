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

function dataUrlByteLength(value) {
  if (typeof value !== "string") return 0;
  const comma = value.indexOf(",");
  if (comma < 0) return 0;
  const encoded = value.slice(comma + 1);
  const padding = encoded.endsWith("==") ? 2 : encoded.endsWith("=") ? 1 : 0;
  return Math.max(0, Math.floor(encoded.length * 3 / 4) - padding);
}

function prepareChatContext(messages, options = {}) {
  const maxChars = Math.max(1, Number(options.maxChars) || 1);
  const messageLimit = Math.max(1, Number(options.messageLimit) || 1);
  const maxImages = Math.max(0, Number(options.maxImages) || 0);
  const maxImageBytes = Math.max(0, Number(options.maxImageBytes) || 0);

  // Incomplete turns remain visible in the transcript but must not be sent
  // back as model context.
  const eligibleMessages = messages.filter((item, index) => {
    if (item.incomplete) return false;
    const next = messages[index + 1];
    return !(
      item.role === "user"
      && next?.role === "assistant"
      && next.incomplete
    );
  });

  // Keep each completed user/assistant exchange atomic while trimming from
  // the oldest end. The newest user prompt is a singleton and is always kept.
  const groups = [];
  for (let index = 0; index < eligibleMessages.length; index += 1) {
    const current = eligibleMessages[index];
    const next = eligibleMessages[index + 1];
    if (current.role === "user" && next?.role === "assistant") {
      groups.push([current, next]);
      index += 1;
    } else {
      groups.push([current]);
    }
  }

  const selectedGroups = [];
  let selectedCount = 0;
  let usedChars = 0;
  let imageCount = 0;
  let imageBytes = 0;
  for (let index = groups.length - 1; index >= 0; index -= 1) {
    const group = groups[index];
    let groupChars = 0;
    let groupImages = 0;
    let groupImageBytes = 0;
    for (const item of group) {
      const parts = Array.isArray(item.content) ? item.content : [];
      const images = parts.filter((part) => part?.type === "image_url");
      groupImageBytes += images.reduce(
        (total, part) => total + dataUrlByteLength(part.image_url?.url), 0
      );
      groupImages += images.length;
      const contentChars = Array.isArray(item.content)
        ? parts.reduce((total, part) => total + (
          part?.type === "text" ? String(part.text || "").length
            : part?.type === "library_document"
              ? Math.max(256, String(part.content_text || "").length) : 256
        ), 0)
        : String(item.content || "").length;
      groupChars += contentChars + String(item.role || "").length + 8;
    }

    if (selectedCount > 0 && (
      selectedCount + group.length > messageLimit
      || usedChars + groupChars > maxChars
      || imageCount + groupImages > maxImages
      || imageBytes + groupImageBytes > maxImageBytes
    )) break;

    selectedGroups.unshift(group);
    selectedCount += group.length;
    usedChars += groupChars;
    imageCount += groupImages;
    imageBytes += groupImageBytes;
    if (selectedCount >= messageLimit) break;
  }

  const selected = selectedGroups.flat();
  return {
    messages: selected,
    omitted: messages.length - selected.length,
    oversizedLatest: selectedGroups.length === 1
      && selectedGroups[0].length === 1
      && selected.length === 1
      && (
        usedChars > maxChars
        || imageCount > maxImages
        || imageBytes > maxImageBytes
      ),
    maxChars,
  };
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
  };
} else if (typeof window !== "undefined") {
  window.betterVRAMdChatContext = {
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
  };
}
