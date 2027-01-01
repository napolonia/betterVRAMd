(() => {
  "use strict";

  let bearerToken = "";
  let chatHistory = [];
  let chatFollowEnabled = true;
  const CHAT_FOLLOW_BOTTOM_THRESHOLD = 48;
  let modelCapabilitiesByName = new Map();
  let thinkingPreferences = {};
  const activeChatRequests = new Map();
  let activeChatRequestSequence = 0;
  let chatSubmissionInProgress = false;
  let chatSubmissionOwnerId = null;
  let chatComposerRevision = 0;
  let pendingImages = [];
  let pendingLibraryDocs = [];
  let manualImageContextAttachmentIds = new Set();
  let conversationImageAttachments = new Map();
  let chatLibraryRows = [];
  let chatLibraryPickerSequence = 0;
  let chatLibraryPickerAppendInProgress = false;
  let activeConversationId = null;
  let activeConversationTitle = null;
  let chatToolRows = [];
  let chatToolRowsLoaded = false;
  let chatToolRefreshSequence = 0;
  let chatIntegrationSelections = [];
  let chatIntegrationSelectionsError = null;
  let chatIntegrationSelectionSequence = 0;
  const pendingNewChatToolOverrides = new Map();
  const pendingNewChatIntegrationSelections = new Map();
  let newChatToolDefaultsPending = true;
  let activeConversationHasBackup = false;
  let editingConversationMessage = null;
  let pendingBranchTurn = null;
  let branchCreationInProgress = false;
  let branchOperationRetry = null;
  let conversationRows = [];
  let conversationActivity = {};
  let conversationHistoryOffset = 0;
  let conversationHistoryHasMore = false;
  let historySearchQuery = "";
  let historySelectedConversationIds = new Set();
  let conversationHistoryLoaded = false;
  let conversationHistoryLoadSequence = 0;
  let conversationLoadSequence = 0;
  let historyPreviewConversationId = null;
  let historyPreviewLoadSequence = 0;
  let historyPreviewScrollY = null;
  let contextSummaryLoadSequence = 0;
  let contextSummaryReturnFocus = null;
  let contextSummaryConversationId = null;
    let conversationLoadPending = false;
  let imageReadInProgress = false;
  let libraryReadInProgress = false;
  let chatRequestInProgress = false;

  function updateChatHeader() {
    const heading = byId("chat-heading-title");
    if (!heading) return;
    const cachedTitle = activeConversationId
      ? conversationRows.find((conversation) => conversation.id === activeConversationId)?.title
      : null;
    const title = activeConversationId
      ? (activeConversationTitle || cachedTitle || "Conversation")
      : "New Chat";
    heading.textContent = title;
    heading.title = title;
  }

  function runningChatRequest() {
    return window.betterVRAMdChatContext.findRunningChatRequest(
      activeChatRequests.values()
    );
  }

  function hasRunningChatRequest() {
    return Boolean(runningChatRequest());
  }

  function updateChatRequestActivity() {
    chatRequestInProgress = activeChatRequests.size > 0;
    const activeForConversation = window.betterVRAMdChatContext.requestsForConversation(
      activeChatRequests.values(),
      activeConversationId
    ).filter((request) => [
      "submitting", "queued", "preparing", "running", "cancelling",
    ].includes(request.status));
    const area = byId("chat-messages");
    if (area) {
      if (activeForConversation.length) area.setAttribute("aria-busy", "true");
      else area.removeAttribute("aria-busy");
    }

    // Keep the original progress indicator above the composer visible for the
    // active conversation, independently of the per-message status labels.
    const progress = byId("chat-status");
    if (!progress) return;
    const current = activeForConversation.find((request) => request.status === "running")
      || activeForConversation.find((request) => request.status === "preparing")
      || activeForConversation.find((request) => request.status === "queued")
      || activeForConversation.find((request) => request.status === "submitting")
      || activeForConversation[0];
    if (!current && chatSubmissionInProgress) {
      progress.textContent = "Submitting request…";
      progress.hidden = false;
      return;
    }
    if (!current) {
      progress.hidden = true;
      progress.textContent = "";
      return;
    }

    let label = ({
      submitting: "Submitting request…",
      queued: "Queued for inference…",
      preparing: "Preparing model…",
      running: "Generating…",
      cancelling: "Cancelling request…",
    })[current.status] || "Working…";
    const progressLabels = {
      preparing_gpu: "Preparing model…",
      starting_worker: "Starting model worker…",
      loading_model: "Loading model…",
      waking_model: "Waking model…",
      user_message_summary: "Summarizing user message…",
      assistant_output_summary: "Summarizing assistant response…",
      active_tool_result_summary: "Summarizing Tool result…",
      summary_preparing: "Preparing summary…",
      summary_measuring: "Measuring summary input…",
      summary_measured: "Summary input measured…",
      summary_generating: "Summarizing message…",
      summary_model_generation: "Summarizing message…",
      summary_model_response: "Finishing summary…",
      generating: "Generating…",
      cleaning_up: "Finishing response…",
      sleeping: "Putting model to sleep…",
    };
    if (current.progressStage && progressLabels[current.progressStage]) {
      label = progressLabels[current.progressStage];
    }
    progress.textContent = label;
    progress.hidden = false;
  }

  function setChatComposerLocked(locked) {
    const ids = [
      "chat-input", "chat-model", "chat-max-tokens", "chat-max-tokens-percent",
      "chat-reasoning-budget", "chat-reasoning-budget-percent",
      "chat-temperature", "chat-top-p", "chat-top-k", "chat-priority",
      "chat-thinking", "send-button",
      "chat-image-input", "chat-file-input", "chat-library-select", "chat-library-add",
    ];
    for (const id of ids) {
      const control = byId(id);
      if (control) {
        control.disabled = Boolean(locked)
          || (id === "chat-model" && modelStateChangeInProgress);
      }
    }
    byId("chat-attachments-preview").querySelectorAll("button").forEach((button) => {
      button.disabled = Boolean(locked);
    });
    byId("chat-image-context-options")?.querySelectorAll("input").forEach((input) => {
      input.disabled = Boolean(locked);
    });
    if (!locked) {
      byId("send-button").querySelector(".send-button-label").textContent = "Send";
      setComposerEditMode(Boolean(editingConversationMessage));
    }
  }

  function releasePendingChatSubmissionForNavigation() {
    const request = activeChatRequests.get(chatSubmissionOwnerId);
    if (!window.betterVRAMdChatContext.canDetachChatSubmission(
      chatSubmissionInProgress,
      request
    )) return false;
    if (!chatSubmissionInProgress) return true;

    // The request has its own conversation and message nodes now. Release the
    // shared composer so navigation or another chat can proceed while the
    // scheduler finishes admitting the request.
    chatSubmissionInProgress = false;
    chatSubmissionOwnerId = null;
    setChatComposerLocked(false);
    updateChatRequestActivity();
    return true;
  }

  async function clearStoredChatDraftIfSubmissionMatches(request) {
    if (!request?.draftScopeKey || !request?.draftSnapshot) return;
    try {
      const storageKey = window.betterVRAMdChatContext.chatDraftStorageKey(request.draftScopeKey);
      const current = await chatDraftStore.restore(storageKey);
      if (window.betterVRAMdChatContext.chatDraftMatchesSubmission(
        current,
        request.draftSnapshot
      )) await chatDraftStore.clear(storageKey);
    } catch {
      // A stale submitted draft is preferable to overwriting a newer draft.
    }
  }

  function updateChatRequestStatus(request, status, message = null) {
    request.status = status;
    if (request.statusNode) {
      request.statusNode.textContent = message || ({
        submitting: "Submitting…",
        queued: "Queued",
        preparing: "Preparing model…",
        running: "Generating",
        cancelling: "Cancelling…",
      }[status] || "");
      request.statusNode.hidden = !request.statusNode.textContent;
    }
    if (request.cancelButton) {
      request.cancelButton.hidden = !["submitting", "queued", "preparing", "running", "cancelling"].includes(status);
      request.cancelButton.disabled = status === "cancelling";
      request.cancelButton.textContent = status === "cancelling" ? "Cancelling…" : "Cancel";
    }
    updateChatRequestActivity();
  }

  function cancelChatRequest(request) {
    if (!window.betterVRAMdChatContext.abortChatRequest(request)) return;
    updateChatRequestStatus(request, "cancelling");
  }

  function attachActiveChatRequests(conversationId) {
    if (!conversationId) return;
    const area = byId("chat-messages");
    const userNodes = [...area.querySelectorAll(".chat-message.user[data-client-message-id]")];
    for (const request of window.betterVRAMdChatContext.requestsForConversation(
      activeChatRequests.values(),
      conversationId
    )) {
      if (!request.assistantNodes?.node) continue;
      const userNode = userNodes.find((node) =>
        node.dataset.clientMessageId === request.clientMessageId
      );
      if (!userNode) continue;
      userNode.after(request.assistantNodes.node);
    }
    updateChatRequestActivity();
  }

  function setChatRequestComposerReady(request) {
    if (request.admitted) return;
    request.admitted = true;
    for (const attachmentId of request.imageContextAttachmentIds || []) {
      manualImageContextAttachmentIds.delete(attachmentId);
    }
    renderImageContextPicker();
    updateChatRequestStatus(request, "queued");
    const ownsSubmission = chatSubmissionOwnerId === request.localId;
    if (ownsSubmission) {
      chatSubmissionInProgress = false;
      chatSubmissionOwnerId = null;
    }
    const ownsComposer = window.betterVRAMdChatContext.chatRequestOwnsComposer(
      activeConversationId,
      chatComposerRevision,
      request
    );
    if (ownsComposer) {
      if (pendingBranchTurn?.message?.clientMessageId === request.clientMessageId) {
        pendingBranchTurn = null;
      }
      byId("chat-input").value = "";
      byId("chat-input").readOnly = false;
      pendingImages = [];
      pendingLibraryDocs = [];
      byId("chat-image-input").value = "";
      byId("chat-file-input").value = "";
      renderPendingImages();
      chatDraftRestoreEpoch += 1;
      chatComposerRevision += 1;
      void clearStoredChatDraft(
        request.draftScopeKey || window.betterVRAMdChatContext.chatDraftScopeKey(request.conversationId)
      );
      resizeChatInput();
    } else {
      void clearStoredChatDraftIfSubmissionMatches(request);
    }
    if (ownsSubmission) {
      setChatComposerLocked(false);
      updateChatRequestActivity();
    }
  }

  let refreshInProgress = false;
  let refreshPromise = null;
  let topbarRefreshInProgress = false;
  let shutdownInProgress = false;
  let applicationShutdown = false;
  let configDirty = false;
  let advancedConfigRendered = false;
  let configLocked = false;
  let discoveryDirectoryDirty = false;
  let discoveryScanPromise = null;
  let discoveryInitialScanDone = false;
  let directoryBrowserCurrentPath = "";
  let directoryBrowserReturnFocus = null;
  let directoryBrowserLoading = false;
  let projectorBrowserReturnFocus = null;
  let projectorBrowserSelectedPath = null;
  let projectorBrowserModelName = null;
  let projectorBrowserResolve = null;
  let projectorBrowserLoading = false;
  let requestRows = [];
  let requestOffset = 0;
  let requestTotal = 0;
  const selectedRequestDetails = new Map();
  let configFieldInventory = null;
  let configFieldInventoryUnavailable = false;
  let advancedConfigValues = {};
  let selectedAdvancedConfigGroup = "";
  let registeredModelSearchQuery = "";
  let managedModelSearchQuery = "";
  const managedModelAdvancedState = new Map();
  let latestStatus = {};
  let latestConfig = null;
  let latestQueue = null;
  let latestBudget = null;
  let latestResources = null;
  let resourcesUpdatedAt = null;
  let resourceAvailability = {ram: false, vram: false};
  let modelActionInProgress = false;
  let modelRegistrationInProgress = false;
  let modelStateChangeInProgress = false;
  let chatContextSize = 2048;
  let requestPageLoading = false;
  const requestPageSize = 50;
  const THINKING_PREFERENCES_KEY = "betterVRAMd.chatThinkingPreferences.v1";
  const CHAT_GENERATION_SETTINGS_KEY = "betterVRAMd.chatGenerationSettings.v1";
  let generationSettingsModel = "";
  let newChatGenerationSettingsScopeId = createNewChatGenerationSettingsScope();

  function createNewChatGenerationSettingsScope() {
    const id = typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
    return "new-chat:" + id;
  }
  const BUILTIN_CHAT_GENERATION_DEFAULTS = Object.freeze({
    max_tokens: 512,
    temperature: 0.7,
    top_p: 0.95,
    top_k: 40,
    priority: 0,
    reasoning_budget_tokens: 256,
  });

  // Keep a separate unsent composer draft for each conversation. IndexedDB
  // stores image data; localStorage remains a text-only fallback.
  const CHAT_DRAFT_DATABASE = "betterVRAMd.webui";
  const CHAT_DRAFT_STORE = "drafts";
  const CHAT_DRAFT_KEY = "composer";
  const CHAT_DRAFT_TEXT_FALLBACK_KEY = "betterVRAMd.chatDraftText.v1";
  let chatDraftDatabasePromise = null;
  let chatDraftRestoreEpoch = 0;

  function openChatDraftDatabase() {
    if (!window.indexedDB) return Promise.reject(new Error("IndexedDB is unavailable."));
    if (chatDraftDatabasePromise) return chatDraftDatabasePromise;
    chatDraftDatabasePromise = new Promise((resolve, reject) => {
      const request = window.indexedDB.open(CHAT_DRAFT_DATABASE, 1);
      request.onupgradeneeded = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains(CHAT_DRAFT_STORE)) {
          database.createObjectStore(CHAT_DRAFT_STORE);
        }
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error || new Error("Could not open browser draft storage."));
      request.onblocked = () => reject(new Error("Browser draft storage is blocked by another page."));
    }).catch((error) => {
      chatDraftDatabasePromise = null;
      throw error;
    });
    return chatDraftDatabasePromise;
  }

  async function readStoredChatDraft(key) {
    const database = await openChatDraftDatabase();
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(CHAT_DRAFT_STORE, "readonly");
      const request = transaction.objectStore(CHAT_DRAFT_STORE).get(key);
      request.onsuccess = () => resolve(request.result || null);
      request.onerror = () => reject(request.error || new Error("Could not read the saved chat draft."));
    });
  }

  async function writeStoredChatDraft(key, draft) {
    const database = await openChatDraftDatabase();
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(CHAT_DRAFT_STORE, "readwrite");
      transaction.objectStore(CHAT_DRAFT_STORE).put(draft, key);
      transaction.oncomplete = () => resolve();
      transaction.onerror = () => reject(transaction.error || new Error("Could not save the chat draft."));
      transaction.onabort = () => reject(transaction.error || new Error("Saving the chat draft was aborted."));
    });
  }

  async function deleteStoredChatDraft(key) {
    const database = await openChatDraftDatabase();
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(CHAT_DRAFT_STORE, "readwrite");
      transaction.objectStore(CHAT_DRAFT_STORE).delete(key);
      transaction.oncomplete = () => resolve();
      transaction.onerror = () => reject(transaction.error || new Error("Could not clear the saved chat draft."));
      transaction.onabort = () => reject(transaction.error || new Error("Clearing the chat draft was aborted."));
    });
  }

  function chatDraftFallbackStorageKey(key) {
    return key === CHAT_DRAFT_KEY
      ? CHAT_DRAFT_TEXT_FALLBACK_KEY
      : CHAT_DRAFT_TEXT_FALLBACK_KEY + ":" + encodeURIComponent(key);
  }

  const chatDraftStore = window.betterVRAMdChatContext.createChatDraftStore({
    read: readStoredChatDraft,
    write: writeStoredChatDraft,
    remove: deleteStoredChatDraft,
    readFallback: (key) => window.localStorage.getItem(chatDraftFallbackStorageKey(key)),
    writeFallback: (key, text) => window.localStorage.setItem(chatDraftFallbackStorageKey(key), text),
    removeFallback: (key) => window.localStorage.removeItem(chatDraftFallbackStorageKey(key)),
  });

  function currentChatDraftScopeKey() {
    return window.betterVRAMdChatContext.chatDraftScopeKey(activeConversationId);
  }

  function queueChatDraftSave(scopeKey = currentChatDraftScopeKey()) {
    const storageKey = window.betterVRAMdChatContext.chatDraftStorageKey(scopeKey);
    const draft = {
      text: byId("chat-input").value,
      images: pendingImages.map((item) => ({
        name: item.name,
        size: item.size,
        mimeType: item.mimeType,
        libraryId: item.libraryId || null,
        dataUrl: item.dataUrl,
      })),
      savedAt: Date.now(),
    };
    return chatDraftStore.save(storageKey, draft).then((result) => {
      const imageNote = byId("chat-image-note");
      if (draft.images.length && result === "fallback" && imageNote) {
        imageNote.textContent = "Your text draft is saved, but image attachments could not be saved in browser storage. They remain in the Library and can be reattached.";
      } else if (draft.images.length && result === "indexeddb" && imageNote) {
        imageNote.textContent = "Image attachments are saved with this draft and in the Library.";
      }
      return result;
    });
  }

  function clearStoredChatDraft(scopeKey = currentChatDraftScopeKey()) {
    return chatDraftStore.clear(
      window.betterVRAMdChatContext.chatDraftStorageKey(scopeKey)
    );
  }

  async function restoreChatDraft(scopeKey = currentChatDraftScopeKey()) {
    const restoreEpoch = chatDraftRestoreEpoch;
    const storageKey = window.betterVRAMdChatContext.chatDraftStorageKey(scopeKey);
    const draft = await chatDraftStore.restore(storageKey, {
      ...(scopeKey === "new-chat" ? {legacyKey: CHAT_DRAFT_KEY} : {}),
    });
    if (
      restoreEpoch !== chatDraftRestoreEpoch
      || scopeKey !== currentChatDraftScopeKey()
      || !draft
      || byId("chat-input").value
      || pendingImages.length
    ) return;

    const restoredImages = [];
    let totalBytes = 0;
    for (const item of Array.isArray(draft.images) ? draft.images : []) {
      const size = Number(item?.size);
      const dataUrl = item?.dataUrl;
      const mimeType = String(item?.mimeType || "");
      if (
        restoredImages.length >= MAX_CHAT_IMAGES
        || !Number.isInteger(size) || size < 1 || size > MAX_CHAT_IMAGE_BYTES
        || totalBytes + size > MAX_CHAT_TOTAL_IMAGE_BYTES
        || !["image/jpeg", "image/png", "image/webp"].includes(mimeType.toLowerCase())
        || typeof dataUrl !== "string"
        || !dataUrl.startsWith("data:" + mimeType.toLowerCase() + ";base64,")
      ) continue;
      restoredImages.push({
        name: String(item.name || "Attached image"),
        size,
        mimeType,
        libraryId: typeof item.libraryId === "string" ? item.libraryId : null,
        dataUrl,
      });
      totalBytes += size;
    }
    byId("chat-input").value = typeof draft.text === "string" ? draft.text : "";
    pendingImages = restoredImages;
    resizeChatInput();
    renderPendingImages();
    if (byId("chat-input").value || pendingImages.length) {
      notice("Restored your unsent draft" + (pendingImages.length ? " and " + pendingImages.length + " image attachment(s)" : "") + " from this browser.");
    }
  }

  function normalizeChatGenerationOptions(value) {
    const maxTokens = Number(value?.max_tokens);
    const temperature = Number(value?.temperature);
    const topP = Number(value?.top_p);
    const topK = Number(value?.top_k);
    const priority = Number(value?.priority);
    const reasoningBudget = Number(value?.reasoning_budget_tokens);
    return {
      max_tokens: Number.isInteger(maxTokens) && maxTokens > 0
        ? maxTokens : BUILTIN_CHAT_GENERATION_DEFAULTS.max_tokens,
      temperature: Number.isFinite(temperature) && temperature >= 0 && temperature <= 2
        ? temperature : BUILTIN_CHAT_GENERATION_DEFAULTS.temperature,
      top_p: Number.isFinite(topP) && topP >= 0.01 && topP <= 1
        ? topP : BUILTIN_CHAT_GENERATION_DEFAULTS.top_p,
      top_k: Number.isInteger(topK) && topK >= 0
        ? topK : BUILTIN_CHAT_GENERATION_DEFAULTS.top_k,
      priority: [-1, 0, 1].includes(priority)
        ? priority : BUILTIN_CHAT_GENERATION_DEFAULTS.priority,
      reasoning_budget_tokens: Number.isInteger(reasoningBudget) && reasoningBudget >= 0
        ? reasoningBudget : BUILTIN_CHAT_GENERATION_DEFAULTS.reasoning_budget_tokens,
    };
  }

  function chatGenerationSettingsScope(conversationId = activeConversationId) {
    return conversationId || newChatGenerationSettingsScopeId;
  }

  function loadChatGenerationSettings(conversationId, modelName) {
    if (!modelName) return null;
    try {
      const stored = JSON.parse(window.localStorage.getItem(CHAT_GENERATION_SETTINGS_KEY) || "{}");
      const options = stored?.[chatGenerationSettingsScope(conversationId)]?.[modelName];
      return options && typeof options === "object"
        ? normalizeChatGenerationOptions(options) : null;
    } catch {
      return null;
    }
  }

  function saveChatGenerationSettings(options, conversationId, modelName) {
    if (!modelName) return false;
    try {
      const stored = JSON.parse(window.localStorage.getItem(CHAT_GENERATION_SETTINGS_KEY) || "{}");
      const scope = chatGenerationSettingsScope(conversationId);
      stored[scope] = stored[scope] && typeof stored[scope] === "object"
        ? stored[scope] : {};
      stored[scope][modelName] = normalizeChatGenerationOptions(options);
      window.localStorage.setItem(CHAT_GENERATION_SETTINGS_KEY, JSON.stringify(stored));
      return true;
    } catch {
      return false;
    }
  }

  function persistCurrentChatGenerationSettings(
    conversationId = activeConversationId,
    modelName = generationSettingsModel || selectedChatModelName(),
  ) {
    try {
      return saveChatGenerationSettings(
        currentChatGenerationOptions(), conversationId, modelName
      );
    } catch {
      return false;
    }
  }

  function restoreChatGenerationSettings(conversationId, modelName, fallbackOptions = null) {
    generationSettingsModel = modelName || "";
    const saved = loadChatGenerationSettings(conversationId, modelName);
    if (saved) {
      applyChatGenerationOptions(saved);
      persistCurrentChatGenerationSettings(conversationId, modelName);
      setChatGenerationScopeStatus("Settings saved for this conversation and model.");
      return;
    }
    if (fallbackOptions) {
      applyChatGenerationOptions(fallbackOptions);
    } else {
      applyChatGenerationOptions(BUILTIN_CHAT_GENERATION_DEFAULTS);
    }
    persistCurrentChatGenerationSettings(conversationId, modelName);
    setChatGenerationScopeStatus("Settings are saved separately for each conversation and model.");
  }

  function currentChatGenerationOptions() {
    const options = {
      max_tokens: Number(byId("chat-max-tokens").value),
      temperature: Number(byId("chat-temperature").value),
      top_p: Number(byId("chat-top-p").value),
      top_k: Number(byId("chat-top-k").value),
      priority: Number(byId("chat-priority").value),
      reasoning_budget_tokens: Number(byId("chat-reasoning-budget").value),
    };
    if (!Number.isInteger(options.max_tokens) || options.max_tokens <= 0) {
      throw new Error("Maximum response tokens must be a positive whole number.");
    }
    if (!Number.isFinite(options.temperature) || options.temperature < 0 || options.temperature > 2) {
      throw new Error("Temperature must be between 0 and 2.");
    }
    if (!Number.isFinite(options.top_p) || options.top_p < 0.01 || options.top_p > 1) {
      throw new Error("Top-p must be between 0.01 and 1.");
    }
    if (!Number.isInteger(options.top_k) || options.top_k < 0) {
      throw new Error("Top-k must be a non-negative whole number.");
    }
    if (![-1, 0, 1].includes(options.priority)) {
      throw new Error("Queue priority must be Low, Normal, or High.");
    }
    if (!Number.isInteger(options.reasoning_budget_tokens) || options.reasoning_budget_tokens < 0) {
      throw new Error("Thinking / reasoning budget must be a non-negative whole number.");
    }
    return options;
  }

  function applyChatGenerationOptions(options) {
    const normalized = normalizeChatGenerationOptions(options);
    byId("chat-max-tokens").value = String(normalized.max_tokens);
    byId("chat-temperature").value = normalized.temperature.toFixed(2);
    byId("chat-top-p").value = normalized.top_p.toFixed(2);
    byId("chat-top-k").value = String(normalized.top_k);
    byId("chat-priority").value = String(normalized.priority);
    byId("chat-reasoning-budget").value = String(normalized.reasoning_budget_tokens);
    updateTokenBudgetControls();
    updateSamplingValueLabels(false);
  }

  function setChatGenerationScopeStatus(message) {
    const status = byId("chat-config-scope-status");
    if (status) status.textContent = message;
  }

  function markChatGenerationOverride() {
    persistCurrentChatGenerationSettings();
    setChatGenerationScopeStatus(activeConversationId
      ? "Settings saved for this conversation and selected model."
      : "Settings saved for this new chat and selected model.");
  }

  function loadThinkingPreferences() {
    try {
      const value = JSON.parse(window.localStorage.getItem(THINKING_PREFERENCES_KEY) || "{}");
      return value && typeof value === "object" && !Array.isArray(value) ? value : {};
    } catch {
      return {};
    }
  }

  function saveThinkingPreferences() {
    try {
      window.localStorage.setItem(THINKING_PREFERENCES_KEY, JSON.stringify(thinkingPreferences));
    } catch {
      // Chat remains usable when browser storage is unavailable.
    }
  }

  thinkingPreferences = loadThinkingPreferences();

  const MAX_CHAT_IMAGES = 4;
  const MAX_CHAT_IMAGE_BYTES = 8 * 1024 * 1024;
  const MAX_CHAT_TOTAL_IMAGE_BYTES = 16 * 1024 * 1024;
  const MAX_CHAT_LIBRARY_DOCUMENTS = 4;
  const MAX_CHAT_LIBRARY_BYTES = 128 * 1024;



  const VALID_VIEWS = new Set(["chat", "history", "models", "monitoring", "tools", "library", "terminal", "logs"]);
  let activeViewAnchor = null;
  let activeViewName = null;
  let terminalCursor = 0;
  let terminalPaused = false;
  let terminalRefreshPromise = null;
  let terminalOutputLines = [];
  let terminalPendingEntries = [];
  let terminalPendingDropped = 0;
  let logsFiles = [];
  let logsRefreshPromise = null;
  let chatComposerFocusedBeforeWindowBlur = false;

  // If the user was composing when they switched apps/tabs, restore that
  // focus when the browser window becomes active again. Do not steal focus
  // after they had moved to another control or another application view.
  window.addEventListener("blur", () => {
    chatComposerFocusedBeforeWindowBlur = document.activeElement === byId("chat-input");
  });
  window.addEventListener("focus", () => {
    if (!chatComposerFocusedBeforeWindowBlur) return;
    chatComposerFocusedBeforeWindowBlur = false;
    const composer = byId("chat-input");
    const chatPanel = document.querySelector('[data-view-panel="chat"]');
    if (
      chatPanel && !chatPanel.hidden
      && composer && !composer.disabled && !composer.readOnly
    ) composer.focus({preventScroll: true});
  });

  function activateView(viewName, anchor = null) {
    const selected = VALID_VIEWS.has(viewName) ? viewName : "chat";
    const selectedAnchor = selected === "models"
      ? (anchor === "model-manage" ? "model-manage" : "model-registry")
      : anchor;
    const pageChanged = activeViewName !== null && (
      activeViewName !== selected
      || (anchor !== null && anchor !== activeViewAnchor)
    );
    if (pageChanged) operationFeedback.hideStatus();
    if (activeViewName === "library" && selected !== "library") closeLibraryPreview();
    activeViewName = selected;
    activeViewAnchor = selectedAnchor;
    document.querySelectorAll("[data-view-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.viewPanel !== selected;
    });
    if (selected === "models") {
      const loadSelected = selectedAnchor === "model-manage";
      byId("model-registry-view").hidden = loadSelected;
      byId("model-load-view").hidden = !loadSelected;
      byId("models-page-eyebrow").textContent = loadSelected ? "MODEL MANAGEMENT" : "REGISTERED MODELS";
      byId("models-page-title").textContent = loadSelected ? "Manage" : "Model Registry";
    }
    if (selected === "monitoring") {
      const monitoringViews = ["monitoring-resources", "monitoring-scheduler", "monitoring-workers", "monitoring-requests"];
      const selectedMonitoringView = monitoringViews.includes(selectedAnchor) ? selectedAnchor : "monitoring-resources";
      for (const panel of document.querySelectorAll("[data-monitoring-subview]")) {
        panel.hidden = panel.dataset.monitoringSubview !== selectedMonitoringView;
      }
      activeViewAnchor = selectedMonitoringView;
      const title = ({ "monitoring-resources": "CPU / GPU", "monitoring-scheduler": "Scheduler", "monitoring-workers": "Workers", "monitoring-requests": "Requests" })[selectedMonitoringView];
      byId("monitoring-page-title").textContent = title;
      // Entering or switching a monitoring subsection should show a fresh
      // snapshot immediately rather than waiting for the background poll.
      void refresh();
    }
    if (selected === "tools") {
      const toolboxViews = ["toolbox-manage", "toolbox-integrations", "toolbox-settings"];
      const selectedToolboxView = toolboxViews.includes(selectedAnchor) ? selectedAnchor : "toolbox-manage";
      for (const panel of document.querySelectorAll("[data-toolbox-subview]")) {
        panel.hidden = panel.dataset.toolboxSubview !== selectedToolboxView;
      }
      byId("tools-page-title").textContent = ({
        "toolbox-manage": "Manage",
        "toolbox-integrations": "Integrations",
        "toolbox-settings": "Settings",
      })[selectedToolboxView];
      activeViewAnchor = selectedToolboxView;
      if (selectedToolboxView === "toolbox-manage") void refreshToolboxManage();
      if (selectedToolboxView === "toolbox-integrations") void refreshToolboxIntegrations();
      if (selectedToolboxView === "toolbox-settings") void refreshToolboxSettings();
    }
    if (selected === "terminal") void refreshTerminal(true);
    if (selected === "logs") void refreshLogs(true);
    document.querySelectorAll("[data-view-target]").forEach((button) => {
      const buttonAnchor = button.dataset.viewAnchor || null;
      const active = button.dataset.viewTarget === selected && buttonAnchor === activeViewAnchor;
      button.classList.toggle("is-active", active);
      if (active) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    });
  }

  function webNavigationState(view = "chat", anchor = null) {
    return {
      betterVRAMdNavigation: true,
      view,
      anchor,
      conversationId: activeConversationId,
    };
  }

  function pushWebNavigationState(view = "chat", anchor = null) {
    window.history.pushState(webNavigationState(view, anchor), "", window.location.href);
  }

  function replaceWebNavigationState(view = null, anchor = null) {
    const current = window.history.state;
    const selectedView = view || (current?.betterVRAMdNavigation ? current.view : "chat");
    const selectedAnchor = anchor !== null
      ? anchor
      : (current?.betterVRAMdNavigation ? current.anchor : null);
    window.history.replaceState(webNavigationState(selectedView, selectedAnchor), "", window.location.href);
  }

  function initializeNavigation() {
    if (!window.history.state?.betterVRAMdNavigation) {
      window.history.replaceState(webNavigationState("chat"), "", window.location.href);
    }
    window.addEventListener("popstate", async (event) => {
      const state = event.state;
      if (!state?.betterVRAMdNavigation) return;
      if (state.conversationId && state.conversationId !== activeConversationId) {
        await loadSavedConversation(state.conversationId, false, "none");
      } else if (state.view === "chat" && !state.conversationId && activeConversationId) {
        resetCurrentChat();
      }
      activateView(state.view || "chat", state.anchor || null);
    });
    generationSettingsModel = selectedChatModelName();
    restoreChatGenerationSettings(null, generationSettingsModel);
    document.querySelectorAll("[data-nav-group-toggle]").forEach((button) => {
      button.addEventListener("click", () => {
        const expanded = button.getAttribute("aria-expanded") === "true";
        const submenu = byId(button.getAttribute("aria-controls"));
        button.setAttribute("aria-expanded", String(!expanded));
        if (submenu) submenu.hidden = expanded;
        button.closest(".sidebar-nav-group")?.classList.toggle("is-collapsed", expanded);
      });
    });
    document.querySelectorAll("[data-view-target]").forEach((button) => {
      button.addEventListener("click", () => {
        const anchor = button.dataset.viewAnchor || null;
        activateView(button.dataset.viewTarget, anchor);
        pushWebNavigationState(button.dataset.viewTarget, anchor);
        if (button.dataset.viewTarget === "library") refreshLibrary();
        if (button.dataset.viewTarget === "monitoring") refresh(false, true);
        if (anchor) {
          window.requestAnimationFrame(() => byId(anchor)?.scrollIntoView({behavior: "smooth", block: "start"}));
        }
      });
    });
    byId("topbar-monitor").addEventListener("click", () => {
      if (byId("monitoring-drawer").hidden) openMonitoringDrawer();
      else closeMonitoringDrawer();
    });
    byId("monitoring-close").addEventListener("click", () => closeMonitoringDrawer());
    byId("monitoring-backdrop").addEventListener("click", () => closeMonitoringDrawer());
    byId("monitoring-drawer-refresh").addEventListener("click", () => refresh(false, true));
    byId("monitoring-open-requests").addEventListener("click", () => {
      closeMonitoringDrawer({ restoreFocus: false });
      activateView("monitoring", "monitoring-requests");
      refresh(false, true);
      window.requestAnimationFrame(() => byId("monitoring-requests")?.scrollIntoView({behavior: "smooth", block: "start"}));
    });
    byId("monitoring-drawer-full").addEventListener("click", () => {
      closeMonitoringDrawer({ restoreFocus: false });
      activateView("monitoring");
      refresh(false, true);
    });
    byId("settings-open").addEventListener("click", openSettingsModal);
    byId("settings-close").addEventListener("click", closeSettingsModal);
    byId("view-settings").addEventListener("click", (event) => {
      if (event.target === byId("view-settings")) closeSettingsModal();
    });
    document.querySelectorAll("[data-settings-anchor]").forEach((button) => {
      button.addEventListener("click", () => {
        const selectedId = button.dataset.settingsAnchor;
        document.querySelectorAll("[data-settings-anchor]").forEach((item) => {
          const active = item === button;
          item.classList.toggle("is-active", active);
          if (active) item.setAttribute("aria-current", "location");
          else item.removeAttribute("aria-current");
        });
        setSettingsFeedback("", "success");
        selectSettingsCategory(selectedId);
      });
    });
    byId("settings-advanced-submenu").addEventListener("click", (event) => {
      const button = event.target.closest("[data-settings-group]");
      if (!button) return;
      selectedAdvancedConfigGroup = button.dataset.settingsGroup;
      renderAdvancedConfig(advancedConfigValues, configFieldInventory, selectedAdvancedConfigGroup);
    });
    document.querySelectorAll("[data-chat-config-tab]").forEach((button) => {
      button.addEventListener("click", () => selectChatConfigTab(button.dataset.chatConfigTab, true));
      button.addEventListener("keydown", (event) => {
        const tabs = [...document.querySelectorAll("[data-chat-config-tab]")];
        const current = tabs.indexOf(button);
        let next = current;
        if (event.key === "ArrowRight") next = (current + 1) % tabs.length;
        else if (event.key === "ArrowLeft") next = (current - 1 + tabs.length) % tabs.length;
        else if (event.key === "Home") next = 0;
        else if (event.key === "End") next = tabs.length - 1;
        else return;
        event.preventDefault();
        selectChatConfigTab(tabs[next].dataset.chatConfigTab, true);
      });
    });
    byId("chat-config-open").addEventListener("click", openChatConfigDrawer);
    byId("chat-config-close").addEventListener("click", closeChatConfigDrawer);
    byId("chat-config-backdrop").addEventListener("click", closeChatConfigDrawer);
    // Every fresh page load starts in Chat. Browser refresh follows the same
    // deterministic startup behavior; in-session navigation remains available.
    const initialView = "chat";
    activateView(initialView);
    if (initialView === "library") refreshLibrary();
    if (window.matchMedia("(max-width: 760px)").matches) {
      byId("sidebar-toggle").setAttribute("aria-expanded", "false");
    }
  }

  const byId = (id) => document.getElementById(id);

  let libraryRows = [];
  let librarySearchQuery = "";
  let libraryPreviewSequence = 0;
  let libraryPreviewFileId = null;
  let libraryPreviewRequestFileId = null;

  function librarySize(bytes) {
    const value = Number(bytes) || 0;
    return value >= 1024 * 1024
      ? (value / (1024 * 1024)).toFixed(2) + " MiB"
      : (value / 1024).toFixed(1) + " KiB";
  }

  function libraryFileMatchesSearch(file, query) {
    const mimeType = String(file.mime_type || "").toLowerCase();
    const category = mimeType.startsWith("image/") ? "image" : "document";
    const searchable = [
      file.filename,
      file.extension,
      file.mime_type,
      category,
    ].map((value) => String(value || "").toLowerCase()).join(" ");
    return searchable.includes(query);
  }

  function renderLibraryFiles() {
    const body = byId("library-files-body");
    body.replaceChildren();
    if (!libraryRows.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 5;
      cell.className = "empty";
      cell.textContent = "Your Library is empty. Add documents or images above.";
      row.append(cell);
      body.append(row);
      return;
    }
    const query = librarySearchQuery.trim().toLowerCase();
    const visibleFiles = query
      ? libraryRows.filter((file) => libraryFileMatchesSearch(file, query))
      : libraryRows;
    if (!visibleFiles.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 5;
      cell.className = "empty";
      cell.textContent = "No Library files match this search.";
      row.append(cell);
      body.append(row);
      return;
    }
    for (const file of visibleFiles) {
      const row = document.createElement("tr");
      const name = document.createElement("td");
      name.className = "library-file-name";
      name.textContent = file.filename;
      const type = document.createElement("td");
      type.textContent = file.extension.toUpperCase().replace(".", "");
      const size = document.createElement("td");
      size.textContent = librarySize(file.size_bytes);
      const added = document.createElement("td");
      added.textContent = new Date(Number(file.created_at) * 1000).toLocaleString();
      const actions = document.createElement("td");
      const group = document.createElement("div");
      group.className = "library-actions";
      if (file.mime_type !== "application/pdf") {
        const preview = document.createElement("button");
        preview.type = "button";
        preview.className = "button quiet compact-button";
        preview.textContent = "Preview";
        preview.dataset.libraryPreview = file.id;
        group.append(preview);
      }
      const download = document.createElement("button");
      download.type = "button";
      download.className = "button secondary compact-button";
      download.textContent = "Download";
      download.dataset.libraryDownload = file.id;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "button danger compact-button";
      remove.textContent = "Delete";
      remove.dataset.libraryDelete = file.id;
      group.append(download, remove);
      actions.append(group);
      row.append(name, type, size, added, actions);
      body.append(row);
    }
  }

  const LIBRARY_PAGE_SIZE = 50;
  let libraryRequestSequence = 0;
  let libraryRequestsInProgress = 0;
  let libraryAppendInProgress = false;

  async function refreshLibrary(append = false) {
    if (append && libraryAppendInProgress) return;
    if (append) libraryAppendInProgress = true;

    const requestId = ++libraryRequestSequence;
    libraryRequestsInProgress += 1;
    const status = byId("library-status");
    const loadMore = byId("library-load-more");
    const offset = append ? libraryRows.length : 0;
    status.textContent = "Loading Library…";
    loadMore.disabled = true;
    try {
      const result = await api("/v1/library?limit=" + LIBRARY_PAGE_SIZE + "&offset=" + offset);
      // A newer refresh supersedes this response. Never let an older page
      // overwrite a refreshed list or append against a changed offset.
      if (requestId !== libraryRequestSequence) return;
      const page = Array.isArray(result.data) ? result.data : [];
      libraryRows = append ? libraryRows.concat(page) : page;
      renderLibraryFiles();
      const total = Number(result.pagination?.total ?? libraryRows.length);
      loadMore.hidden = result.pagination?.has_more !== true;
      status.textContent = "Showing " + libraryRows.length + " of " + total + " file"
        + (total === 1 ? "" : "s") + " stored locally. Files are not automatically indexed or sent to inference.";
    } catch (error) {
      if (requestId !== libraryRequestSequence) return;
      status.textContent = "Could not load Library: " + formatError(error);
      if (!append) loadMore.hidden = true;
    } finally {
      if (append) libraryAppendInProgress = false;
      libraryRequestsInProgress = Math.max(0, libraryRequestsInProgress - 1);
      loadMore.disabled = libraryRequestsInProgress > 0;
    }
  }

  function readLibraryFile(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("Could not read " + file.name + "."));
      reader.readAsDataURL(file);
    });
  }

  async function fetchLibraryContent(fileId) {
    const headers = {};
    if (bearerToken) headers.Authorization = "Bearer " + bearerToken;
    const response = await fetch("/v1/library/" + encodeURIComponent(fileId) + "/content", {headers});
    if (!response.ok) {
      let message = "Could not retrieve Library file (HTTP " + response.status + ").";
      try {
        const payload = await response.json();
        message = payload?.error?.message || message;
      } catch {}
      throw new Error(message);
    }
    return response;
  }

  async function downloadLibraryFile(fileId) {
    const file = libraryRows.find((item) => item.id === fileId);
    if (!file) return;
    const response = await fetchLibraryContent(fileId);
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = file.filename;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function releaseLibraryPreviewImage() {
    const image = byId("library-preview-image");
    const objectUrl = image.dataset.objectUrl;
    image.hidden = true;
    image.removeAttribute("src");
    if (objectUrl) {
      delete image.dataset.objectUrl;
      URL.revokeObjectURL(objectUrl);
    }
  }

  function closeLibraryPreview() {
    libraryPreviewSequence += 1;
    libraryPreviewFileId = null;
    libraryPreviewRequestFileId = null;
    byId("library-preview").hidden = true;
    byId("library-preview-title").textContent = "File preview";
    byId("library-preview-content").textContent = "";
    byId("library-preview-content").hidden = false;
    releaseLibraryPreviewImage();
  }

  async function previewLibraryFile(fileId) {
    const file = libraryRows.find((item) => item.id === fileId);
    if (!file || file.mime_type === "application/pdf") return;
    const requestId = ++libraryPreviewSequence;
    libraryPreviewRequestFileId = fileId;
    const preview = byId("library-preview");
    const image = byId("library-preview-image");
    const content = byId("library-preview-content");
    if (file.mime_type.startsWith("image/")) {
      const response = await fetchLibraryContent(fileId);
      const blob = await response.blob();
      if (requestId !== libraryPreviewSequence) return;
      const previousObjectUrl = image.dataset.objectUrl;
      const objectUrl = URL.createObjectURL(blob);
      image.dataset.objectUrl = objectUrl;
      image.src = objectUrl;
      image.hidden = false;
      content.hidden = true;
      content.textContent = "";
      if (previousObjectUrl) URL.revokeObjectURL(previousObjectUrl);
    } else {
      const response = await fetchLibraryContent(fileId);
      const text = await response.text();
      if (requestId !== libraryPreviewSequence) return;
      releaseLibraryPreviewImage();
      content.textContent = text;
      content.hidden = false;
    }
    if (requestId !== libraryPreviewSequence) return;
    libraryPreviewFileId = fileId;
    libraryPreviewRequestFileId = null;
    byId("library-preview-title").textContent = file.filename;
    preview.hidden = false;
    preview.scrollIntoView({behavior: "smooth", block: "nearest"});
  }

  byId("library-search").addEventListener("input", () => {
    librarySearchQuery = byId("library-search").value;
    renderLibraryFiles();
  });
  byId("library-refresh").addEventListener("click", refreshLibrary);
  byId("library-load-more").addEventListener("click", () => refreshLibrary(true));
  byId("library-preview-close").addEventListener("click", closeLibraryPreview);
  window.addEventListener("pagehide", closeLibraryPreview);
  byId("library-files-body").addEventListener("click", async (event) => {
    const preview = event.target.closest("button[data-library-preview]");
    const download = event.target.closest("button[data-library-download]");
    const remove = event.target.closest("button[data-library-delete]");
    try {
      if (preview) await previewLibraryFile(preview.dataset.libraryPreview);
      else if (download) await downloadLibraryFile(download.dataset.libraryDownload);
      else if (remove) {
        const file = libraryRows.find((item) => item.id === remove.dataset.libraryDelete);
        if (!file || !await window.betterVRAMdConfirmation.confirm("Delete " + file.filename + " from the Library?", {confirmLabel: "Delete", tone: "danger"})) return;
        await api("/v1/library/" + encodeURIComponent(file.id), {method: "DELETE"});
        if (libraryPreviewFileId === file.id || libraryPreviewRequestFileId === file.id) closeLibraryPreview();
        await refreshLibrary();
      }
    } catch (error) {
      notice("Library action failed: " + formatError(error));
    }
  });
  byId("library-upload-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = byId("library-file-input");
    const files = Array.from(input.files || []);
    if (!files.length) {
      notice("Choose at least one document to add.");
      return;
    }

    const types = {
      txt: "text/plain", md: "text/markdown",
      markdown: "text/markdown", pdf: "application/pdf",
      jpg: "image/jpeg", jpeg: "image/jpeg",
      png: "image/png", webp: "image/webp",
    };
    const uploads = [];
    for (const file of files) {
      if (!file.size || file.size > 10 * 1024 * 1024) {
        notice(file.name + " must be between 1 byte and 10 MiB. No files were uploaded.");
        return;
      }
      const extension = file.name.split(".").pop().toLowerCase();
      const mimeType = types[extension];
      if (!mimeType) {
        notice(file.name + " is not a supported document or image file. No files were uploaded.");
        return;
      }
      uploads.push({file, mimeType});
    }

    const button = byId("library-upload");
    button.disabled = true;
    button.textContent = "Adding…";
    let added = 0;
    const failures = [];
    try {
      for (const {file, mimeType} of uploads) {
        try {
          const dataUrl = await readLibraryFile(file);
          const separator = dataUrl.indexOf(",");
          if (separator < 0) throw new Error("Could not encode the file.");
          await api("/v1/library", {
            method: "POST",
            body: JSON.stringify({
              filename: file.name,
              mime_type: mimeType,
              data_base64: dataUrl.slice(separator + 1),
            }),
          });
          added += 1;
        } catch (error) {
          failures.push(file.name + ": " + formatError(error));
        }
      }

      // Clear the selection after the attempt so retrying cannot silently
      // upload already-successful files a second time.
      input.value = "";
      await refreshLibrary();
      if (failures.length) {
        notice(
          added + " document(s) added; " + failures.length
          + " failed. Reselect only the failed files to retry. "
          + failures.join(" | ")
        );
      } else {
        notice(added + " file" + (added === 1 ? "" : "s") + " added to the Library.");
      }
    } finally {
      button.disabled = false;
      button.textContent = "Add to Library";
    }
  });

  function resizeChatInput() {
    const input = byId("chat-input");
    if (!input) return;
    const maxHeight = Number.parseFloat(window.getComputedStyle(input).maxHeight) || 220;
    input.style.height = "auto";
    input.style.height = Math.min(Math.max(input.scrollHeight, 56), maxHeight) + "px";
    input.style.overflowY = input.scrollHeight > maxHeight ? "auto" : "hidden";
  }
  const number = (value) => Number.isFinite(Number(value)) ? Number(value) : 0;
  const mb = (value) => {
    const n = number(value);
    return n >= 1024 ? (n / 1024).toFixed(2) + " GiB" : n.toFixed(0) + " MiB";
  };
  const percent = (used, total) => total > 0 ? Math.max(0, Math.min(100, used / total * 100)) : 0;

  function formatError(error) {
    const normalized = window.betterVRAMdErrors
      ? window.betterVRAMdErrors.normalize(error) : error;
    const parts = [];
    if (normalized?.title) parts.push(normalized.title);
    if (normalized?.message) parts.push(normalized.message);
    else if (normalized) parts.push(String(normalized));
    if (normalized?.recovery) parts.push(normalized.recovery);
    if (normalized?.requestId) parts.push("Request ID: " + normalized.requestId);
    return parts.join(" ");
  }

  const operationFeedback = window.betterVRAMdConfirmation;

  function beginOperationFeedback(title, message) {
    return operationFeedback.startOperation(title, message);
  }

  function updateOperationFeedback(id, message, percentage = null) {
    operationFeedback.updateOperation(id, message, percentage);
  }

  function completeOperationFeedback(id, message) {
    operationFeedback.completeOperation(id, message);
  }

  function failOperationFeedback(id, error) {
    operationFeedback.failOperation(id, formatError(error));
  }

  let noticeDismissTimeout = null;
  let noticeOperationId = null;

  function notice(message) {
    const text = message && typeof message === "object"
      ? formatError(message) : String(message || "");
    if (noticeDismissTimeout !== null) {
      window.clearTimeout(noticeDismissTimeout);
      noticeDismissTimeout = null;
    }
    if (noticeOperationId !== null) {
      operationFeedback.dismissOperation(noticeOperationId);
      noticeOperationId = null;
    }
    if (!text) return;

    const isError = /failed|could not|cannot|error|denied/i.test(text);
    const duration = isError ? 12000 : 8000;
    const operationId = operationFeedback.notify(text, isError);
    noticeOperationId = operationId;
    noticeDismissTimeout = window.setTimeout(() => {
      operationFeedback.dismissOperation(operationId);
      if (noticeOperationId === operationId) {
        noticeOperationId = null;
        noticeDismissTimeout = null;
      }
    }, duration);
  }

  async function registerModelWithProgress(payload) {
    if (modelRegistrationInProgress) return false;
    modelRegistrationInProgress = true;
    const operationId = beginOperationFeedback(
      "Register model",
      "Starting model registration…"
    );
    const manualSubmit = byId("register-form").querySelector('button[type="submit"]');
    const scanSubmit = byId("discover-form").querySelector('button[type="submit"]');
    const registerButtons = Array.from(
      byId("discovered-models").querySelectorAll("button[data-register-model]")
    );
    manualSubmit.disabled = true;
    scanSubmit.disabled = true;
    for (const button of registerButtons) button.disabled = true;
    const delay = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));
    let lastSignature = "";
    try {
      await api("/v1/models/register", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      while (true) {
        const result = await api("/v1/models/register/status");
        const progress = result.data || {};
        const signature = [
          progress.stage, progress.message, progress.progress,
        ].join("\\u0000");
        if (signature !== lastSignature) {
          lastSignature = signature;
          updateOperationFeedback(
            operationId,
            "Registering " + (progress.model || "model") + ": "
              + (progress.message || "Working…"),
            progress.progress
          );
        }
        if (progress.status === "completed") break;
        if (progress.status === "failed") {
          throw new Error(progress.error || progress.message || "Model registration failed.");
        }
        await delay(300);
      }
      await refresh();
      await scanModelDirectory(
        byId("model-discovery-directory").value.trim() || latestConfig?.model_directory || ""
      );
      completeOperationFeedback(
        operationId,
        "Model " + (payload.path.split(/[\\/]/).pop() || "model")
          + " registered successfully. It is registered but not loaded."
      );
      return true;
    } catch (error) {
      failOperationFeedback(operationId, error);
      return false;
    } finally {
      modelRegistrationInProgress = false;
      manualSubmit.disabled = false;
      scanSubmit.disabled = false;
      for (const button of registerButtons) button.disabled = false;
    }
  }

  async function api(path, options = {}) {
    const headers = { "Accept": "application/json", ...(options.headers || {}) };
    if (options.body !== undefined) headers["Content-Type"] = "application/json";
    if (bearerToken) headers.Authorization = "Bearer " + bearerToken;
    const errors = window.betterVRAMdErrors;
    let response;
    try {
      response = await fetch(path, { ...options, headers });
    } catch (error) {
      throw errors ? errors.normalize(error) : error;
    }
    let text;
    try { text = await response.text(); }
    catch (error) { throw errors ? errors.normalize(error) : error; }
    let payload = {};
    try { payload = text ? JSON.parse(text) : {}; }
    catch { throw errors ? errors.malformedResponse() : new Error("The API returned an invalid response."); }
    if (!response.ok) {
      throw errors
        ? errors.fromResponse(response.status, payload)
        : new Error(payload?.error?.message || ("HTTP " + response.status));
    }
    return payload;
  }

  function hasActiveSelectionWithin(element) {
    const selection = window.getSelection?.();
    if (!element || !selection || selection.isCollapsed) return false;
    return element.contains(selection.anchorNode) || element.contains(selection.focusNode);
  }

  function appendTerminalEntries(entries, dropped = 0, forceScroll = false) {
    const output = byId("terminal-output");
    if (!output) return;
    if (!forceScroll && hasActiveSelectionWithin(output)) {
      terminalPendingEntries.push(...entries);
      terminalPendingDropped += dropped;
      return;
    }
    const followLatest = forceScroll
      || output.scrollHeight - output.scrollTop - output.clientHeight < 28;
    const pending = [...terminalPendingEntries, ...entries];
    const skipped = terminalPendingDropped + dropped;
    if (skipped) terminalOutputLines.push("[Terminal buffer skipped " + skipped + " older entr" + (skipped === 1 ? "y" : "ies") + ".]");
    for (const entry of pending) {
      if (entry && typeof entry.message === "string") terminalOutputLines.push(entry.message);
    }
    terminalPendingEntries = [];
    terminalPendingDropped = 0;
    if (terminalOutputLines.length > 1200) {
      terminalOutputLines = terminalOutputLines.slice(-1200);
    }
    output.textContent = terminalOutputLines.join("\n") || "No console output has been recorded yet.";
    if (followLatest) output.scrollTop = output.scrollHeight;
  }

  async function refreshTerminal(reset = false) {
    if (activeViewName !== "terminal" || terminalRefreshPromise) return terminalRefreshPromise;
    terminalRefreshPromise = (async () => {
      const after = reset ? 0 : terminalCursor;
      const payload = await api("/v1/system/terminal?after=" + encodeURIComponent(after));
      const data = payload?.data || {};
      if (reset) {
        terminalCursor = 0;
        terminalOutputLines = [];
        terminalPendingEntries = [];
        terminalPendingDropped = 0;
        byId("terminal-output").textContent = "";
      }
      terminalCursor = Number(data.next_cursor) || terminalCursor;
      if (data.enabled === false) {
        byId("terminal-status").textContent = "Console logging disabled";
        if (!terminalOutputLines.length) {
          byId("terminal-output").textContent = "Console logging is disabled in the application configuration.";
        }
        return;
      }
      byId("terminal-status").textContent = terminalPaused ? "Paused" : "Live";
      appendTerminalEntries(
        Array.isArray(data.entries) ? data.entries : [],
        Number(data.dropped) || 0,
        reset,
      );
    })().catch((error) => {
      byId("terminal-status").textContent = "Unavailable";
      if (!terminalOutputLines.length) {
        byId("terminal-output").textContent = error.message || "Could not read the live console output.";
      }
    }).finally(() => {
      terminalRefreshPromise = null;
    });
    return terminalRefreshPromise;
  }

  async function refreshSelectedLog(force = false) {
    const select = byId("logs-file-select");
    const output = byId("logs-output");
    const name = select.value;
    if (!name) {
      output.textContent = "No managed log files are currently available.";
      return;
    }
    if (!force && hasActiveSelectionWithin(output)) {
      byId("logs-status").textContent = "Selection preserved";
      const detail = byId("logs-detail");
      detail.textContent = "Refresh is waiting until the selected log text is no longer selected.";
      detail.classList.add("is-selection-paused");
      return;
    }
    const lineCount = Math.max(1, Math.min(1000, Number(byId("logs-line-count").value) || 250));
    const wasAtBottom = output.scrollHeight - output.scrollTop - output.clientHeight <= 24;
    const payload = await api("/v1/system/logs/" + encodeURIComponent(name) + "?lines=" + lineCount);
    const data = payload?.data || {};
    output.textContent = data.content || "This log file is currently empty.";
    if (force || wasAtBottom) output.scrollTop = output.scrollHeight;
    const updated = Number.isFinite(Number(data.modified_at))
      ? new Date(Number(data.modified_at) * 1000).toLocaleString()
      : "unknown";
    byId("logs-detail").classList.remove("is-selection-paused");
    byId("logs-detail").textContent = "Showing " + (data.line_count || 0)
      + " lines · " + librarySize(data.size_bytes || 0)
      + (data.truncated ? " · Earlier content omitted from this bounded tail." : "")
      + " · Modified " + updated + ".";
    byId("logs-status").textContent = "Updated";
  }

  async function refreshLogs(refreshFiles = false) {
    if (activeViewName !== "logs" || logsRefreshPromise) return logsRefreshPromise;
    logsRefreshPromise = (async () => {
      if (refreshFiles || !logsFiles.length) {
        const previous = byId("logs-file-select").value;
        const payload = await api("/v1/system/logs");
        logsFiles = Array.isArray(payload?.data?.files) ? payload.data.files : [];
        const select = byId("logs-file-select");
        select.replaceChildren();
        for (const file of logsFiles) {
          const option = document.createElement("option");
          option.value = file.name;
          option.textContent = file.name + " · " + librarySize(file.size_bytes || 0);
          select.append(option);
        }
        if (logsFiles.some((file) => file.name === previous)) select.value = previous;
        else if (logsFiles.length) select.value = logsFiles[0].name;
      }
      if (!logsFiles.length) {
        byId("logs-status").textContent = "No files";
        byId("logs-detail").textContent = "No managed log files were found in the configured log directory.";
        byId("logs-output").textContent = "File logging may be disabled, or the application has not created a log file yet.";
        return;
      }
      await refreshSelectedLog();
    })().catch((error) => {
      byId("logs-status").textContent = "Unavailable";
      byId("logs-detail").textContent = error.message || "Could not retrieve the managed log files.";
      if (!hasActiveSelectionWithin(byId("logs-output"))) {
        byId("logs-output").textContent = "The selected log file could not be loaded.";
      }
    }).finally(() => {
      logsRefreshPromise = null;
    });
    return logsRefreshPromise;
  }

  let toolboxPluginRows = [];
  let toolboxRuntime = {enabled: false, available: false, reason: "Loading plugin runtime status."};
  let toolboxComponentStatuses = new Map();
  let toolboxRefreshSequence = 0;

  async function readPluginPackageBase64(file) {
    if (!(file instanceof File) || !file.size || file.size > 16 * 1024 * 1024) {
      throw new Error("Choose a plugin package between 1 byte and 16 MiB.");
    }
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => typeof reader.result === "string" ? resolve(reader.result) : reject(new Error("Could not read the plugin package."));
      reader.onerror = () => reject(new Error("Could not read " + file.name + "."));
      reader.readAsDataURL(file);
    });
    const separator = dataUrl.indexOf(",");
    if (separator < 0) throw new Error("The selected plugin package could not be encoded.");
    return dataUrl.slice(separator + 1);
  }

  function toolboxElement(tag, className, value) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value !== undefined) element.textContent = String(value);
    return element;
  }

  const toolboxAutoStartKey = "bettervramd_auto_start_tools";
  let toolboxPluginPreferences = {};

  function renderToolboxManage() {
    const list = byId("toolbox-plugin-list");
    const status = byId("toolbox-plugin-status");
    const runtimeStatus = byId("toolbox-runtime-status");
    const refresh = byId("toolbox-plugin-refresh");
    if (!list) return;
    if (status) status.textContent = toolboxPluginRows.length
      ? toolboxPluginRows.length + " installed plugin" + (toolboxPluginRows.length === 1 ? "" : "s")
      : "No plugins installed.";
    if (runtimeStatus) {
      runtimeStatus.textContent = toolboxRuntime.available ? "Plugin runtime ready"
        : (toolboxRuntime.reason || (toolboxRuntime.enabled ? "Plugin runtime unavailable." : "Plugin runtime disabled."));
      runtimeStatus.dataset.state = toolboxRuntime.available ? "ready" : "unavailable";
    }
    if (refresh) refresh.disabled = false;
    list.replaceChildren();
    if (!toolboxPluginRows.length) {
      list.append(toolboxElement("p", "muted compact", "No installed plugins. Add a validated .bvrplugin package to get started."));
      return;
    }
    for (const plugin of toolboxPluginRows) {
      const manifest = plugin.manifest || {};
      const metadata = manifest.plugin || {};
      const runtime = toolboxRuntime.plugins?.[plugin.id] || {state: "stopped"};
      const card = toolboxElement("article", "toolbox-plugin-card");
      const heading = toolboxElement("div", "toolbox-plugin-heading");
      const identity = toolboxElement("div", "toolbox-plugin-identity");
      identity.append(
        toolboxElement("strong", "", metadata.name || plugin.id),
        toolboxElement("small", "", plugin.id + " · v" + (plugin.version || metadata.version || "unknown"))
      );
      const running = runtime.state === "running";
      const transitioning = ["starting", "stopping"].includes(runtime.state);
      const runtimeState = toolboxElement("span", "toolbox-plugin-state " + (running ? "is-ready" : (plugin.status === "installed" ? "" : "is-error")), runtime.state || plugin.status);
      const actions = toolboxElement("div", "toolbox-plugin-actions");
      const runtimeButton = toolboxElement("button", "button primary compact-button", running ? "Stop" : "Start");
      runtimeButton.type = "button";
      runtimeButton.disabled = runtime.cleanup_pending || transitioning || plugin.status !== "installed";
      runtimeButton.addEventListener("click", () => void setToolboxPluginRuntime(plugin.id, !running, runtimeButton));
      actions.append(runtimeButton);
      if (plugin.status === "installed" && running) {
        const forceShutdownButton = toolboxElement(
          "button", "button danger compact-button", "Force Shutdown"
        );
        forceShutdownButton.type = "button";
        forceShutdownButton.disabled = runtime.cleanup_pending || transitioning;
        forceShutdownButton.addEventListener("click", () =>
          void forceShutdownToolboxPlugin(plugin.id, forceShutdownButton)
        );
        actions.append(forceShutdownButton);
      }
      if (plugin.status === "installed") {
        const updateInput = toolboxElement("input", "toolbox-plugin-file");
        updateInput.type = "file";
        updateInput.accept = ".bvrplugin,application/octet-stream";
        updateInput.hidden = true;
        const updateButton = toolboxElement("button", "button secondary compact-button", "Update");
        updateButton.type = "button";
        updateButton.disabled = transitioning || runtime.cleanup_pending;
        updateInput.addEventListener("change", () => {
          updateButton.disabled = true;
          void updateToolboxPlugin(plugin.id, updateInput).finally(() => {
            updateButton.disabled = transitioning || runtime.cleanup_pending;
          });
        });
        updateButton.addEventListener("click", () => updateInput.click());
        actions.append(updateButton, updateInput);
        const removeButton = toolboxElement("button", "button danger compact-button", "Uninstall");
        removeButton.type = "button";
        removeButton.disabled = runtime.state !== "stopped" || runtime.cleanup_pending;
        removeButton.addEventListener("click", () => void uninstallToolboxPlugin(plugin.id));
        actions.append(removeButton);
      }
      heading.append(identity, runtimeState, actions);
      card.append(heading);
      if (metadata.description) card.append(toolboxElement("p", "toolbox-plugin-description muted compact", metadata.description));
      if (plugin.error) card.append(toolboxElement("p", "toolbox-plugin-error", plugin.error));
      if (plugin.status === "installed") {
        const components = Array.isArray(manifest.components) ? manifest.components.filter((item) => item && item.id) : [];
        const advanced = document.createElement("details");
        advanced.className = "toolbox-plugin-advanced";
        const summary = toolboxElement("summary", "", "Advanced");
        advanced.append(summary);
        const toolList = toolboxElement("div", "toolbox-manage-tools");
        if (!components.length) {
          toolList.append(toolboxElement("p", "toolbox-plugin-components", "No components declared."));
        }
        const preferences = toolboxPluginPreferences[plugin.id] || {};
        for (const component of components) {
          const row = toolboxElement("div", "toolbox-manage-tool-row");
          const detail = toolboxElement("div", "toolbox-manage-tool-detail");
          detail.append(
            toolboxElement("strong", "", component.name || component.id),
            toolboxElement("small", "", component.description || component.id)
          );
          const componentStatus = toolboxComponentStatuses.get(plugin.id + "/" + component.id);
          if (componentStatus) {
            const statusLabel = component.type === "tool"
              ? (componentStatus.status === "ready" ? "Component dependencies ready" : "Component dependencies blocked")
              : component.type === "integration"
                ? (componentStatus.status === "ready" ? "Dependencies ready · process state not exposed" : "Dependencies blocked")
                : component.type === "service"
                  ? (componentStatus.status === "ready" ? "Running" : "Not running")
                  : (componentStatus.status === "ready" ? "Ready" : componentStatus.status === "missing" ? "Missing" : "Blocked");
            detail.append(toolboxElement("small", "toolbox-component-readiness", statusLabel));
            const blockers = [];
            const blockerReason = (item) => ({
              dependency_missing: "dependency missing; install or enable the declared provider",
              dependency_cycle: "dependency cycle; remove the circular component dependency",
              service_not_running: "Service not running; start the Service or a dependent Tool",
              dependency_depth_exceeded: "dependency chain exceeds the supported depth",
              component_catalog_unavailable: "component inventory is unavailable; refresh Toolbox",
              tool_component_missing: "Tool component is no longer installed",
            }[item.error] || (item.error || item.status || "unknown").replaceAll("_", " "));
            const collectBlockers = (item) => {
              if (!item || item.status === "ready") return;
              blockers.push((item.name || item.component_id || "Dependency") + ": " + blockerReason(item));
              for (const child of item.blockers || item.dependencies || []) collectBlockers(child);
            };
            for (const dependency of componentStatus.dependencies || []) collectBlockers(dependency);
            if (componentStatus.error) blockers.unshift(componentStatus.error.replaceAll("_", " "));
            if (blockers.length) {
              detail.append(toolboxElement("small", "toolbox-component-blockers", [...new Set(blockers)].join(" · ")));
            }
            if (component.type === "integration" || component.type === "service") {
              const policyDetails = document.createElement("details");
              policyDetails.className = "toolbox-plugin-sandbox toolbox-component-sandbox";
              policyDetails.append(toolboxElement("summary", "", "Sandbox permissions"));
              if (component.type === "integration") {
                const hasServiceDependency = (items) => (items || []).some((item) =>
                  item?.type === "service" || hasServiceDependency(item?.dependencies));
                const networkGranted = hasServiceDependency(componentStatus.dependencies);
                policyDetails.append(toolboxElement("p", "muted compact",
                  "Launch policy for this Integration. Its process starts as part of starting a dependent Tool, including application Auto-start. The component readiness inventory does not expose whether an Integration process is currently alive."));
                policyDetails.append(toolboxElement("p", "muted compact",
                  "Filesystem: installed package and selected Python provider environment are read-only; no additional writable filesystem grants are configured."));
                policyDetails.append(toolboxElement("p", "muted compact",
                  "Network access: " + (networkGranted
                    ? "granted because this Integration declares a Managed Service endpoint dependency."
                    : "denied because this Integration has no Managed Service endpoint dependency.")
                  + " Child-process execution is denied."));
                policyDetails.append(toolboxElement("p", "muted compact",
                  "Environment: only the Integration configuration is allowlisted"
                  + (networkGranted ? "; the Managed Service endpoint map is also allowlisted." : ".")
                  + " Credentials are delivered through the private credential channel."));
              } else {
                const serviceRunning = componentStatus.status === "ready";
                policyDetails.append(toolboxElement("p", "muted compact", serviceRunning
                  ? "Enforced for this running Service process. The sandboxed launch succeeded and the Service passed its live endpoint readiness check."
                  : "No running Service process is confirmed by the live readiness check. The launch policy applies only after a successful sandboxed launch."));
                policyDetails.append(toolboxElement("p", "muted compact",
                  "Filesystem: installed package, trusted runtime, and Service source are read-only; this Service's private data and configuration directories are read/write."));
                policyDetails.append(toolboxElement("p", "muted compact",
                  "Granted: network access for the local Service. Denied: child-process execution."));
                policyDetails.append(toolboxElement("p", "muted compact",
                  "No additional environment variables are granted by the Service sandbox policy."));
              }
              policyDetails.append(toolboxElement("p", "muted compact",
                "No resource limits are configured. Memory/process-count caps require delegated cgroup v2; CPU-time limits are not CPU quotas."));
              policyDetails.append(toolboxElement("p", "muted compact",
                "Policy source: application-owned launch policy. Plugin manifest declarations do not grant sandbox permissions."));
              detail.append(policyDetails);
            }
          }
          row.append(detail);
          if (component.type === "tool") {
            const label = toolboxElement("label", "toolbox-auto-start-toggle");
            const input = document.createElement("input");
            input.type = "checkbox";
            input.checked = preferences[component.id] === true;
            input.dataset.toolboxAutoStart = "true";
            input.dataset.pluginId = plugin.id;
            input.dataset.componentId = component.id;
            input.setAttribute("role", "switch");
            input.setAttribute("aria-label", "Auto-start " + (component.name || component.id));
            input.addEventListener("change", () => void setToolboxToolAutoStart(plugin.id, component.id, input.checked, input));
            label.append(input, toolboxElement("span", "", "Auto-start"));
            row.append(label);
          }
          toolList.append(row);
        }
        advanced.append(toolList);
        card.append(advanced);
      }
      if (manifest.runtime && typeof manifest.runtime === "object") {
        const policyDetails = document.createElement("details");
        policyDetails.className = "toolbox-plugin-sandbox";
        policyDetails.append(toolboxElement("summary", "", "Sandbox permissions"));
        const enforcement = runtime.state === "running"
          ? "Enforced for this running package process."
          : (runtime.cleanup_pending
            ? "Process cleanup is pending. The process may still exist, so its enforcement state is uncertain."
            : (["starting", "stopping"].includes(runtime.state)
              ? "The runtime is transitioning. Enforcement is not confirmed until startup succeeds."
              : (toolboxRuntime.available
                ? "Not active now. This policy is applied after a successful package-runtime launch."
                : "Not currently enforced: " + (toolboxRuntime.reason || "the plugin runtime is unavailable."))));
        policyDetails.append(toolboxElement("p", "muted compact", enforcement));
        policyDetails.append(toolboxElement("p", "muted compact",
          "Plugin manifest declarations do not grant sandbox permissions. Policy source: the application-owned restrictive default; persistent global defaults and per-plugin overrides are not wired into runtime settings yet."));
        policyDetails.append(toolboxElement("p", "muted compact",
          "Filesystem: installed package and trusted runtime are read-only; this plugin's private data and workspace are read/write."));
        policyDetails.append(toolboxElement("p", "muted compact",
          "Denied: network access, child-process execution, environment variables, system information, device access, clipboard access, and desktop automation."));
        policyDetails.append(toolboxElement("p", "muted compact",
          "No resource limits are configured. Memory/process-count caps require a delegated cgroup v2; CPU-time limits are not CPU quotas."));
        policyDetails.append(toolboxElement("p", "muted compact",
          "This policy applies to the package-level Tool runtime. Integration and Managed Service processes use separate application-owned policies."));
        card.append(policyDetails);
      } else if (Array.isArray(manifest.components)
        && manifest.components.some((component) => component.type === "integration" || component.type === "service")) {
        card.append(toolboxElement("p", "muted compact",
          "No package-level Tool runtime. Each Integration and Managed Service component has its own sandbox policy, shown under that component."));
      }
      if (runtime.failure || runtime.cleanup_pending) card.append(toolboxElement("p", "toolbox-plugin-error", runtime.failure || "Process cleanup is pending."));
      list.append(card);
    }
  }

  async function refreshToolboxManage() {
    const sequence = ++toolboxRefreshSequence;
    const status = byId("toolbox-plugin-status");
    const refresh = byId("toolbox-plugin-refresh");
    if (status) status.textContent = "Refreshing installed plugins…";
    if (refresh) refresh.disabled = true;
    try {
      const [plugins, runtime, components] = await Promise.all([
        api("/v1/plugins"),
        api("/v1/plugins/runtime"),
        api("/v1/plugins/components").catch(() => ({data: []})),
      ]);
      if (sequence !== toolboxRefreshSequence) return;
      toolboxPluginRows = Array.isArray(plugins.data) ? plugins.data : [];
      toolboxRuntime = runtime.data || toolboxRuntime;
      toolboxComponentStatuses = new Map((Array.isArray(components.data) ? components.data : [])
        .map((item) => [item.plugin_id + "/" + item.component_id, item]));
      const preferenceRows = await Promise.all(toolboxPluginRows.map(async (plugin) => {
        try {
          const config = await api("/v1/plugins/" + encodeURIComponent(plugin.id) + "/config");
          const preferences = config.data?.[toolboxAutoStartKey];
          return [plugin.id, preferences && typeof preferences === "object" && !Array.isArray(preferences) ? preferences : {}];
        } catch {
          return [plugin.id, {}];
        }
      }));
      if (sequence !== toolboxRefreshSequence) return;
      toolboxPluginPreferences = Object.fromEntries(preferenceRows);
      renderToolboxManage();
      const warning = byId("toolbox-orphan-status");
      const count = Array.isArray(plugins.orphans) ? plugins.orphans.length : 0;
      if (warning) warning.textContent = count ? count + " unregistered plugin folder(s) found. They are not adopted or executed automatically." : "";
    } catch (error) {
      if (sequence !== toolboxRefreshSequence) return;
      if (status) status.textContent = "Could not load installed plugins: " + formatError(error);
      if (refresh) refresh.disabled = false;
    }
  }

  async function setToolboxToolAutoStart(pluginId, componentId, enabled, input) {
    if (input) input.disabled = true;
    const current = toolboxPluginPreferences[pluginId] || {};
    const next = {...current, [componentId]: enabled};
    const operationId = beginOperationFeedback(
      "Tool auto-start preference",
      (enabled ? "Enabling" : "Disabling") + " auto-start for " + pluginId + "…"
    );
    try {
      await api("/v1/plugins/tools/auto-start", {
        method: "POST",
        body: JSON.stringify({plugin_id: pluginId, component_id: componentId, enabled}),
      });
      const cachedConfig = toolboxSettingsConfigs[pluginId];
      if (cachedConfig && typeof cachedConfig === "object") {
        toolboxSettingsConfigs[pluginId] = {
          ...cachedConfig,
          [toolboxAutoStartKey]: next,
        };
      }
      toolboxPluginPreferences[pluginId] = next;
      completeOperationFeedback(
        operationId,
        "Auto-start " + (enabled ? "enabled" : "disabled") + " for " + pluginId + "."
      );
      if (input) input.disabled = false;
    } catch (error) {
      if (input) {
        input.checked = !enabled;
        input.disabled = false;
      }
      failOperationFeedback(operationId, error);
    }
  }

  async function setToolboxPluginRuntime(pluginId, start, button = null) {
    const pluginName = toolboxPluginRows.find((plugin) => plugin.id === pluginId)?.manifest?.plugin?.name || pluginId;
    const action = start ? "Starting" : "Stopping";
    const operationId = beginOperationFeedback(
      (start ? "Start " : "Stop ") + pluginName,
      action + " plugin runtime…"
    );
    if (button) {
      button.disabled = true;
      button.textContent = action + "…";
    }
    try {
      await api("/v1/plugins/" + encodeURIComponent(pluginId) + (start ? "/start" : "/stop"), {method: "POST", body: "{}"});
      await refreshToolboxManage();
      completeOperationFeedback(
        operationId,
        pluginName + (start ? " started successfully." : " stopped successfully.")
      );
    } catch (error) {
      failOperationFeedback(operationId, error);
      await refreshToolboxManage();
    } finally {
      if (button) {
        button.disabled = false;
        button.textContent = start ? "Start" : "Stop";
      }
    }
  }

  async function forceShutdownToolboxPlugin(pluginId, button = null) {
    const pluginName = toolboxPluginRows.find((plugin) => plugin.id === pluginId)?.manifest?.plugin?.name || pluginId;
    const accepted = await window.betterVRAMdConfirmation.confirm(
      "Force Shutdown " + pluginName + "? Active Tool operations in components that depend on this package will be interrupted. Dependent Integration processes will also be stopped. Unrelated active operations are protected; if a shared package process cannot be stopped safely, the request will fail without proceeding.",
      {title: "Force Shutdown", confirmLabel: "Force Shutdown", tone: "danger"}
    );
    if (!accepted) return;
    const operationId = beginOperationFeedback(
      "Force Shutdown " + pluginName,
      "Interrupting dependent Tool operations and stopping package components…"
    );
    if (button) {
      button.disabled = true;
      button.textContent = "Shutting down…";
    }
    try {
      const response = await api(
        "/v1/plugins/" + encodeURIComponent(pluginId) + "/force-shutdown",
        {method: "POST", body: "{}"}
      );
      await refreshToolboxManage();
      const interrupted = Array.isArray(response?.data?.interrupted_operations)
        ? response.data.interrupted_operations.length : 0;
      completeOperationFeedback(
        operationId,
        pluginName + " was force-shut down. " + interrupted
          + " dependent Tool operation(s) interrupted."
      );
    } catch (error) {
      failOperationFeedback(operationId, error);
      await refreshToolboxManage();
    } finally {
      if (button) {
        button.disabled = false;
        button.textContent = "Force Shutdown";
      }
    }
  }

  async function updateToolboxPlugin(pluginId, input) {
    const file = input.files?.[0];
    if (!file) return;
    input.disabled = true;
    const operationId = beginOperationFeedback("Update plugin", "Preparing " + file.name + "…");
    try {
      const package_base64 = await readPluginPackageBase64(file);
      updateOperationFeedback(operationId, "Applying the plugin package update…");
      await api("/v1/plugins/" + encodeURIComponent(pluginId) + "/package", {method: "PUT", body: JSON.stringify({package_base64})});
      await refreshToolboxManage();
      completeOperationFeedback(operationId, "Plugin package updated.");
    } catch (error) {
      failOperationFeedback(operationId, error);
    } finally {
      input.value = "";
      input.disabled = false;
    }
  }

  async function uninstallToolboxPlugin(pluginId) {
    const choice = await window.betterVRAMdConfirmation.choose(
      "Choose what to do with " + pluginId + "'s saved configuration and credentials.",
      {
        title: "Uninstall plugin",
        confirmLabel: "Keep data",
        alternateLabel: "Delete data",
        alternateTone: "danger",
        cancelLabel: "Cancel",
      }
    );
    if (!choice) return;
    const dataPolicy = choice === "clear" ? "delete" : "retain";
    const operationId = beginOperationFeedback("Uninstall plugin", "Removing " + pluginId + "…");
    try {
      await api("/v1/plugins/" + encodeURIComponent(pluginId), {method: "DELETE", body: JSON.stringify({data_policy: dataPolicy})});
      await refreshToolboxManage();
      await refreshChatToolSelector();
      completeOperationFeedback(
        operationId,
        dataPolicy === "delete"
          ? "Plugin uninstalled. Configuration and credentials were scheduled for deletion."
          : "Plugin uninstalled. Configuration and credentials were retained."
      );
    } catch (error) {
      failOperationFeedback(operationId, error);
    }
  }

  byId("toolbox-plugin-refresh")?.addEventListener("click", () => void refreshToolboxManage());
  byId("toolbox-plugin-install-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = byId("toolbox-plugin-package");
    const button = byId("toolbox-plugin-install");
    const file = input?.files?.[0];
    if (!file) { notice("Choose a .bvrplugin package first."); return; }
    button.disabled = true;
    const operationId = beginOperationFeedback("Install plugin", "Reading " + file.name + "…");
    try {
      const package_base64 = await readPluginPackageBase64(file);
      updateOperationFeedback(operationId, "Uploading package and preparing installation…");
      const headers = {"Accept": "text/event-stream", "Content-Type": "application/json"};
      if (bearerToken) headers.Authorization = "Bearer " + bearerToken;
      const response = await fetch("/v1/plugins/install/stream", {
        method: "POST", headers, body: JSON.stringify({package_base64})
      });
      if (!response.ok || !response.body) {
        const body = await response.text();
        let message = "HTTP " + response.status;
        try { message = JSON.parse(body)?.error?.message || message; } catch {}
        throw new Error(message);
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "", completed = false;
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, {stream: true});
        const frames = buffer.split("\n\n");
        buffer = frames.pop() || "";
        for (const frame of frames) {
          const event = frame.match(/^event: (.+)$/m)?.[1];
          const dataLine = frame.match(/^data: (.+)$/m)?.[1];
          if (!event || !dataLine) continue;
          const data = JSON.parse(dataLine);
          if (event === "progress") updateOperationFeedback(operationId, data.message || "Installing plugin…");
          else if (event === "error") throw new Error(data.message || "Plugin installation failed.");
          else if (event === "complete") completed = true;
        }
      }
      if (!completed) throw new Error("The installation stream ended before completion was confirmed.");
      input.value = "";
      await refreshToolboxManage();
      await refreshChatToolSelector();
      completeOperationFeedback(operationId, "Plugin installed and registered.");
    } catch (error) {
      failOperationFeedback(operationId, error);
    } finally {
      button.disabled = false;
    }
  });

  let toolboxIntegrationComponents = [];
  let toolboxIntegrationSequence = 0;
  let toolboxIntegrationSelections = [];

  function buildIntegrationConfigFields(schema, initial = {}) {
    const section = toolboxElement("section", "toolbox-plugin-settings");
    const properties = schema && typeof schema.properties === "object" && schema.properties
      ? schema.properties : {};
    const required = new Set(Array.isArray(schema?.required) ? schema.required : []);
    const fields = Object.entries(properties);
    if (!fields.length) {
      section.append(toolboxElement("p", "muted compact", "This Integration declares no non-secret configuration fields."));
      return {section, collect: () => ({})};
    }
    for (const [key, property] of fields) {
      if (!property || typeof property !== "object") continue;
      const label = toolboxElement("label", "toolbox-plugin-setting");
      label.append(toolboxElement("span", "toolbox-plugin-setting-title", property.title || key));
      let input;
      const current = Object.prototype.hasOwnProperty.call(initial, key) ? initial[key] : property.default;
      if (property.type === "boolean") {
        input = document.createElement("input");
        input.type = "checkbox";
        input.checked = current === true;
      } else if (Array.isArray(property.enum) && property.enum.length) {
        input = document.createElement("select");
        for (const choice of property.enum) {
          const option = document.createElement("option");
          option.value = String(choice);
          option.textContent = String(choice);
          input.append(option);
        }
        if (current !== undefined && current !== null) input.value = String(current);
      } else if (property.type === "integer" || property.type === "number") {
        input = document.createElement("input");
        input.type = "number";
        if (property.type === "integer") input.step = "1";
        if (typeof property.minimum === "number") input.min = String(property.minimum);
        if (typeof property.maximum === "number") input.max = String(property.maximum);
        if (current !== undefined && current !== null) input.value = String(current);
      } else if (property.type === "string") {
        input = document.createElement("input");
        input.type = "text";
        if (typeof property.minLength === "number") input.minLength = property.minLength;
        if (typeof property.maxLength === "number") input.maxLength = property.maxLength;
        if (current !== undefined && current !== null) input.value = String(current);
      } else {
        input = document.createElement("textarea");
        input.rows = 3;
        input.value = current === undefined ? (property.type === "array" ? "[]" : "{}") : JSON.stringify(current, null, 2);
        input.dataset.integrationJsonValue = "true";
      }
      input.dataset.integrationConfigKey = key;
      input.dataset.integrationConfigType = property.type || "json";
      input.required = required.has(key);
      label.append(input);
      if (property.description) label.append(toolboxElement("small", "muted compact", property.description));
      section.append(label);
    }
    return {
      section,
      collect: (form) => {
        const config = {};
        for (const input of form.querySelectorAll("[data-integration-config-key]")) {
          const key = input.dataset.integrationConfigKey;
          const type = input.dataset.integrationConfigType;
          if (input.type === "checkbox") config[key] = input.checked;
          else if (input.type === "number") {
            if (input.value !== "") config[key] = type === "integer" ? Number.parseInt(input.value, 10) : Number(input.value);
          } else if (input.dataset.integrationJsonValue === "true") {
            if (input.value.trim()) {
              try { config[key] = JSON.parse(input.value); }
              catch { throw new Error("The value for " + key + " must be valid JSON."); }
            }
          } else if (input.value !== "") {
            const choice = (properties[key]?.enum || []).find((item) => String(item) === input.value);
            config[key] = choice === undefined ? input.value : choice;
          }
        }
        return config;
      },
    };
  }

  function renderToolboxIntegrationSelections() {
    const list = byId("toolbox-integration-selection-list");
    if (!list) return;
    list.replaceChildren();
    if (!toolboxIntegrationSelections.length) {
      addText(list, "p", "No Tool-to-Integration dependencies require a connection selection.", "muted compact");
      return;
    }
    for (const selection of toolboxIntegrationSelections) {
      const row = toolboxElement("section", "toolbox-integration-selection");
      const identity = toolboxElement("div", "toolbox-integration-selection-identity");
      identity.append(
        toolboxElement("strong", "", selection.tool?.name || selection.tool?.component_id || "Tool"),
        toolboxElement("small", "", (selection.tool?.plugin_name || selection.tool?.plugin_id || "")
          + " · uses " + (selection.integration?.name || selection.integration?.component_id || "Integration"))
      );
      const control = toolboxElement("label", "toolbox-plugin-setting");
      control.append(toolboxElement("span", "toolbox-plugin-setting-title", "Global default connection"));
      const select = document.createElement("select");
      select.dataset.integrationGlobalSelection = "true";
      select.dataset.toolPluginId = selection.tool?.plugin_id || "";
      select.dataset.toolComponentId = selection.tool?.component_id || "";
      select.dataset.integrationPluginId = selection.integration?.plugin_id || "";
      select.dataset.integrationComponentId = selection.integration?.component_id || "";
      const placeholder = document.createElement("option");
      placeholder.value = "";
      placeholder.textContent = "Automatic (only when one connection is eligible)";
      select.append(placeholder);
      for (const instance of selection.instances || []) {
        if (!instance.enabled || !instance.config_valid || instance.config_needs_migration) continue;
        const option = document.createElement("option");
        option.value = instance.instance_id;
        option.textContent = instance.instance_id;
        select.append(option);
      }
      const global = selection.global_selection || {};
      if (global.source === "global" && global.instance_id) {
        select.value = global.instance_id;
      } else {
        select.value = "";
      }
      const hasEligible = [...select.options].some((option) => option.value);
      select.disabled = !hasEligible && !["invalid_selection", "unavailable", "blocked"].includes(global.status);
      control.append(select);
      row.append(identity, control);
      if (global.status === "blocked" && global.instance_id) {
        row.append(toolboxElement("p", "toolbox-warning",
          "Saved default " + global.instance_id + " is retained, but its Tool or Integration dependencies are not ready yet."));
      } else if (global.status === "blocked" && global.error === "tool_not_ready") {
        row.append(toolboxElement("p", "toolbox-warning",
          "The Tool dependencies are not ready. You can still choose a connection; it will be used when the Tool becomes ready."));
      } else if (global.status === "invalid_selection" || global.status === "unavailable" || global.status === "blocked") {
        row.append(toolboxElement("p", "toolbox-warning",
          global.error || "The saved global selection is unavailable. Choose a valid connection to replace it."));
      } else if (global.source === "automatic" && global.status === "selected") {
        row.append(toolboxElement("p", "muted compact", "No global default is saved. The only eligible connection is selected automatically."));
      } else if (global.status === "selection_required") {
        row.append(toolboxElement("p", "muted compact", "No global default is selected. Select a connection, or rely on automatic selection when exactly one eligible connection exists."));
      } else if (!hasEligible) {
        row.append(toolboxElement("p", "muted compact", "No enabled, valid connections are available for this Integration."));
      } else {
        row.append(toolboxElement("p", "muted compact", "This is the default used by chats without their own override."));
      }
      list.append(row);
    }
  }

  async function saveToolboxGlobalIntegrationSelection(select) {
    const selected = select.value;
    select.disabled = true;
    const operationId = beginOperationFeedback("Integration selection", selected
      ? "Saving the global default…" : "Clearing the global default…");
    try {
      const identity = {
        tool_plugin_id: select.dataset.toolPluginId,
        tool_component_id: select.dataset.toolComponentId,
        integration_plugin_id: select.dataset.integrationPluginId,
        integration_component_id: select.dataset.integrationComponentId,
      };
      if (selected) {
        await api("/v1/plugins/integrations/selections", {
          method: "POST",
          body: JSON.stringify({...identity, instance_id: selected}),
        });
      } else {
        await api("/v1/plugins/integrations/selections", {
          method: "DELETE",
          body: JSON.stringify(identity),
        });
      }
      await refreshToolboxIntegrations();
      completeOperationFeedback(operationId, "Global Integration default saved.");
    } catch (error) {
      failOperationFeedback(operationId, error);
      select.disabled = false;
    }
  }

  function renderToolboxIntegrations() {
    const list = byId("toolbox-integration-list");
    const status = byId("toolbox-integrations-status");
    if (!list) return;
    list.replaceChildren();
    if (!toolboxIntegrationComponents.length) {
      addText(list, "p", "No installed Integration components were found. Install a plugin that declares an Integration in Manage.", "muted compact");
      if (status) status.textContent = "No Integration components are installed.";
      return;
    }
    const readyCount = toolboxIntegrationComponents.filter((item) =>
      !item.readiness_error && item.readiness_status === "ready"
    ).length;
    const instanceCount = toolboxIntegrationComponents.reduce((sum, item) => sum + item.instances.length, 0);
    if (status) status.textContent = toolboxIntegrationComponents.length + " Integration components · "
      + readyCount + " ready · " + instanceCount + " configured connection(s)";
    for (const item of toolboxIntegrationComponents) {
      const component = item.component;
      const card = toolboxElement("section", "toolbox-integration-component");
      const heading = toolboxElement("div", "toolbox-integration-heading");
      const identity = toolboxElement("div", "toolbox-settings-tool-identity");
      identity.append(
        toolboxElement("strong", "", component.name || component.id),
        toolboxElement("small", "", (item.plugin.manifest?.name || item.plugin.id) + " · " + component.id + " · " + (component.integration_type || "Integration") + " · adapter: " + (component.adapter_type || "mcp.stdio"))
      );
      heading.append(identity, toolboxElement(
        "span",
        "toolbox-settings-tool-state",
        item.readiness_error || item.readiness_status !== "ready" ? "Not ready" : "Ready"
      ));
      card.append(heading);
      if (component.description) card.append(toolboxElement("p", "muted compact", component.description));
      if (item.readiness_error) {
        card.append(toolboxElement("p", "toolbox-warning", item.readiness_error));
      } else if (item.readiness_status !== "ready") {
        const blockers = item.readiness_blockers.length
          ? " Blocked by: " + item.readiness_blockers.join(", ") + "."
          : (item.readiness_reason ? " Reason: " + item.readiness_reason.replaceAll("_", " ") + "." : "");
        card.append(toolboxElement(
          "p",
          "toolbox-warning",
          "Dependencies are not ready." + blockers + " Saved connections can still be managed here; Tool execution remains blocked until this Integration becomes ready."
        ));
      }
      if (!item.readiness_error) {
        for (const instance of item.instances) {
          const row = toolboxElement("article", "toolbox-integration-instance");
          const instanceHeading = toolboxElement("div", "toolbox-integration-instance-heading");
          const instanceIdentity = toolboxElement("strong", "", instance.instance_id);
          const controls = toolboxElement("div", "toolbox-integration-instance-controls");
          const state = toolboxElement(
            "span",
            "toolbox-integration-instance-state " + (instance.enabled ? "is-enabled" : "is-disabled"),
            instance.enabled ? "Enabled" : "Disabled"
          );
          const toggle = toolboxElement(
            "button",
            "button compact-button toolbox-integration-toggle " + (instance.enabled ? "is-disable" : "is-enable"),
            instance.enabled ? "Disable" : "Enable"
          );
          toggle.type = "button";
          toggle.dataset.integrationOperation = "toggle";
          toggle.dataset.pluginId = item.plugin.id;
          toggle.dataset.componentId = component.id;
          toggle.dataset.instanceId = instance.instance_id;
          toggle.dataset.enabled = String(!instance.enabled);
          const remove = toolboxElement(
            "button",
            "button compact-button toolbox-integration-delete",
            "Delete"
          );
          remove.type = "button";
          remove.dataset.integrationOperation = "delete";
          remove.dataset.pluginId = item.plugin.id;
          remove.dataset.componentId = component.id;
          remove.dataset.instanceId = instance.instance_id;
          controls.append(state, toggle, remove);
          instanceHeading.append(instanceIdentity, controls);
          row.append(instanceHeading);
          if (!instance.config_valid) {
            row.append(toolboxElement("p", "toolbox-warning", "Configuration is invalid: " + (instance.config_issues || []).join(" ")));
          } else if (instance.config_needs_migration) {
            row.append(toolboxElement("p", "toolbox-warning", "Configuration needs migration before this connection can be used."));
          } else if (Object.keys(instance.config || {}).length) {
            row.append(toolboxElement("pre", "toolbox-integration-config-preview", JSON.stringify(instance.config, null, 2)));
          } else {
            row.append(toolboxElement("p", "muted compact", "No configuration values."));
          }
          card.append(row);
        }
        const integrationProvider = (component.provides || []).find((provided) => provided?.kind === "integration");
        const cardinality = integrationProvider?.instances?.cardinality === "single" ? "single" : "multiple";
        if (cardinality === "single" && item.instances.length) {
          card.append(toolboxElement("p", "muted compact", "This Integration allows one configured instance."));
        } else {
          const add = toolboxElement("details", "toolbox-integration-add");
          add.append(toolboxElement("summary", "", "Add connection"));
          const form = toolboxElement("form", "toolbox-integration-form");
          form.dataset.integrationOperation = "create";
          form.dataset.pluginId = item.plugin.id;
          form.dataset.componentId = component.id;
          const nameLabel = toolboxElement("label", "toolbox-plugin-setting");
          nameLabel.append(toolboxElement("span", "toolbox-plugin-setting-title", "Connection name"));
          const nameInput = document.createElement("input");
          nameInput.type = "text";
          nameInput.required = true;
          nameInput.minLength = 1;
          nameInput.maxLength = 64;
          nameInput.pattern = "[A-Za-z0-9][A-Za-z0-9._-]{0,63}";
          nameInput.placeholder = "e.g. personal or work";
          nameInput.dataset.integrationInstanceId = "true";
          nameLabel.append(nameInput);
          form.append(nameLabel);
          const fields = buildIntegrationConfigFields(component.config_schema || {}, {});
          form.append(fields.section);
          const enabledLabel = toolboxElement("label", "toolbox-global-toggle");
          const enabled = document.createElement("input");
          enabled.type = "checkbox";
          enabled.checked = true;
          enabled.dataset.integrationEnabled = "true";
          enabledLabel.append(enabled, toolboxElement("span", "", "Enable this connection"));
          form.append(enabledLabel);
          const submit = toolboxElement("button", "button primary compact-button", "Create connection");
          submit.type = "submit";
          form.append(submit);
          add.append(form);
          card.append(add);
        }
      }
      list.append(card);
    }
  }

  async function refreshToolboxIntegrations() {
    const sequence = ++toolboxIntegrationSequence;
    const status = byId("toolbox-integrations-status");
    const refresh = byId("toolbox-integrations-refresh");
    if (status) status.textContent = "Loading Integration components and connections…";
    if (refresh) refresh.disabled = true;
    try {
      const [response, selectionResponse] = await Promise.all([
        api("/v1/plugins"),
        api("/v1/plugins/integrations/selections"),
      ]);
      const plugins = Array.isArray(response.data) ? response.data : [];
      toolboxIntegrationSelections = Array.isArray(selectionResponse.data) ? selectionResponse.data : [];
      const components = plugins.flatMap((plugin) =>
        (plugin.manifest?.components || [])
          .filter((component) => component.type === "integration")
          .map((component) => ({plugin, component}))
      );
      const rows = await Promise.all(components.map(async ({plugin, component}) => {
        const query = new URLSearchParams({plugin_id: plugin.id, component_id: component.id});
        try {
          const result = await api("/v1/plugins/integrations/instances?" + query.toString());
          return {
            plugin,
            component,
            instances: Array.isArray(result.data) ? result.data : [],
            readiness_status: result.readiness?.status || "ready",
            readiness_error: null,
            readiness_blockers: Array.isArray(result.readiness?.blockers) ? result.readiness.blockers : [],
            readiness_reason: result.readiness?.error || null,
          };
        } catch (error) {
          return {plugin, component, instances: [], readiness_error: formatError(error)};
        }
      }));
      if (sequence !== toolboxIntegrationSequence) return;
      toolboxIntegrationComponents = rows;
      renderToolboxIntegrationSelections();
      renderToolboxIntegrations();
    } catch (error) {
      if (sequence !== toolboxIntegrationSequence) return;
      if (status) status.textContent = "Could not load Integration connections: " + formatError(error);
    } finally {
      if (sequence === toolboxIntegrationSequence && refresh) refresh.disabled = false;
    }
  }

  async function submitToolboxIntegrationForm(form) {
    const pluginId = form.dataset.pluginId;
    const componentId = form.dataset.componentId;
    const idInput = form.querySelector("[data-integration-instance-id]");
    const submit = form.querySelector('button[type="submit"]');
    const item = toolboxIntegrationComponents.find((entry) =>
      entry.plugin.id === pluginId && entry.component.id === componentId
    );
    if (!item || !idInput) return;
    const instanceId = idInput.value.trim();
    let config;
    try {
      const schema = item.component.config_schema || {};
      config = buildIntegrationConfigFields(schema, {}).collect(form);
    } catch (error) {
      failOperationFeedback(beginOperationFeedback("Integration configuration", "Checking connection configuration…"), error);
      return;
    }
    if (submit) submit.disabled = true;
    const operationId = beginOperationFeedback("Integration connection", "Creating " + instanceId + " for " + componentId + "…");
    try {
      await api("/v1/plugins/integrations/instances", {
        method: "POST",
        body: JSON.stringify({
          plugin_id: pluginId,
          component_id: componentId,
          instance_id: instanceId,
          config,
          enabled: form.querySelector("[data-integration-enabled]")?.checked !== false,
        }),
      });
      await refreshToolboxIntegrations();
      completeOperationFeedback(operationId, "Integration connection " + instanceId + " created.");
    } catch (error) {
      failOperationFeedback(operationId, error);
    } finally {
      if (submit) submit.disabled = false;
    }
  }

  async function setToolboxIntegrationEnabled(button) {
    const {pluginId, componentId, instanceId} = button.dataset;
    const enabled = button.dataset.enabled === "true";
    const item = toolboxIntegrationComponents.find((entry) =>
      entry.plugin.id === pluginId && entry.component.id === componentId
    );
    const instance = item?.instances.find((entry) => entry.instance_id === instanceId);
    if (!instance) return;
    button.disabled = true;
    const operationId = beginOperationFeedback(
      "Integration connection",
      (enabled ? "Enabling " : "Disabling ") + instanceId + "…"
    );
    try {
      await api(
        "/v1/plugins/integrations/instances/"
          + encodeURIComponent(pluginId) + "/"
          + encodeURIComponent(componentId) + "/"
          + encodeURIComponent(instanceId),
        {
          method: "PUT",
          body: JSON.stringify({config: instance.config || {}, enabled}),
        }
      );
      await refreshToolboxIntegrations();
      completeOperationFeedback(
        operationId,
        "Integration connection " + instanceId + (enabled ? " enabled." : " disabled.")
      );
    } catch (error) {
      failOperationFeedback(operationId, error);
      button.disabled = false;
    }
  }

  async function deleteToolboxIntegrationInstance(button) {
    const {pluginId, componentId, instanceId} = button.dataset;
    const item = toolboxIntegrationComponents.find((entry) =>
      entry.plugin.id === pluginId && entry.component.id === componentId
    );
    if (!item?.instances.some((entry) => entry.instance_id === instanceId)) return;
    const accepted = await window.betterVRAMdConfirmation.confirm(
      "Delete Integration connection \"" + instanceId + "\"? This permanently removes its saved configuration, global default, chat selections, and chat-specific configuration overrides. A connection currently in use cannot be deleted.",
      {confirmLabel: "Delete connection", tone: "danger"}
    );
    if (!accepted) return;
    button.disabled = true;
    const operationId = beginOperationFeedback("Integration connection", "Deleting " + instanceId + "…");
    try {
      await api(
        "/v1/plugins/integrations/instances/"
          + encodeURIComponent(pluginId) + "/"
          + encodeURIComponent(componentId) + "/"
          + encodeURIComponent(instanceId),
        {method: "DELETE"}
      );
      await refreshToolboxIntegrations();
      completeOperationFeedback(operationId, "Integration connection " + instanceId + " deleted.");
    } catch (error) {
      failOperationFeedback(operationId, error);
      button.disabled = false;
    }
  }

  byId("toolbox-integrations-refresh")?.addEventListener("click", () => void refreshToolboxIntegrations());
  document.addEventListener("change", (event) => {
    const select = event.target;
    if (select instanceof HTMLSelectElement && select.matches("[data-integration-global-selection]")) {
      void saveToolboxGlobalIntegrationSelection(select);
    }
  });
  document.addEventListener("click", (event) => {
    const button = event.target instanceof Element
      ? event.target.closest("button[data-integration-operation]")
      : null;
    if (!button || button.disabled) return;
    if (button.dataset.integrationOperation === "toggle") {
      void setToolboxIntegrationEnabled(button);
    } else if (button.dataset.integrationOperation === "delete") {
      void deleteToolboxIntegrationInstance(button);
    }
  });
  document.addEventListener("submit", (event) => {
    const form = event.target instanceof HTMLFormElement ? event.target : null;
    if (!form?.matches("[data-integration-operation='create']")) return;
    event.preventDefault();
    void submitToolboxIntegrationForm(form);
  });

  let toolboxSettingsRows = [];
  let toolboxSettingsSequence = 0;
  let toolboxAutoStartEnabled = false;
  let toolboxSettingsSchemas = {};
  let toolboxSettingsConfigs = {};
  let toolboxSandboxPolicy = {global_defaults: {}, plugin_overrides: {}};
  let toolboxSandboxPolicyError = null;
  let toolboxSandboxPlugins = [];

  function sandboxPolicyEffective(globalDefaults, pluginOverrides) {
    const effective = {
      network_access: false,
      process_execution: false,
      environment_variables: [],
      resource_limits: {},
      sources: {},
    };
    for (const key of ["network_access", "process_execution", "environment_variables", "resource_limits"]) {
      if (Object.prototype.hasOwnProperty.call(globalDefaults, key)) {
        effective[key] = globalDefaults[key];
        effective.sources[key] = "global default";
      } else {
        effective.sources[key] = "restrictive baseline";
      }
      if (Object.prototype.hasOwnProperty.call(pluginOverrides, key)) {
        effective[key] = pluginOverrides[key];
        effective.sources[key] = "plugin override";
      }
    }
    return effective;
  }

  function sandboxPolicySelect(current, choices) {
    const select = document.createElement("select");
    for (const [value, label] of choices) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      select.append(option);
    }
    select.value = current;
    return select;
  }

  function sandboxPolicySetting(labelText, control, hint = "") {
    const label = toolboxElement("label", "toolbox-plugin-setting");
    label.append(toolboxElement("span", "toolbox-plugin-setting-title", labelText), control);
    if (hint) label.append(toolboxElement("small", "muted compact", hint));
    return label;
  }

  function renderToolboxSandboxPolicy() {
    const status = byId("toolbox-sandbox-policy-status");
    const global = toolboxSandboxPolicy.global_defaults || {};
    const network = byId("toolbox-sandbox-network");
    const process = byId("toolbox-sandbox-process");
    const environment = byId("toolbox-sandbox-environment");
    const openFiles = byId("toolbox-sandbox-open-files");
    const cpuSeconds = byId("toolbox-sandbox-cpu-seconds");
    if (network) network.checked = global.network_access === true;
    if (process) process.checked = global.process_execution === true;
    if (environment) environment.value = Array.isArray(global.environment_variables)
      ? global.environment_variables.join(", ") : "";
    if (openFiles) openFiles.value = global.resource_limits?.open_files ?? "";
    if (cpuSeconds) cpuSeconds.value = global.resource_limits?.cpu_seconds ?? "";
    if (status) status.textContent = toolboxSandboxPolicyError
      ? "Sandbox policy unavailable: " + toolboxSandboxPolicyError + ". Settings are disabled until the policy file is repaired."
      : "Global defaults are saved. Per-plugin overrides take precedence and apply on the next package-runtime start.";
    const globalSave = byId("toolbox-sandbox-global-save");
    if (globalSave) globalSave.disabled = Boolean(toolboxSandboxPolicyError);
    const list = byId("toolbox-sandbox-plugin-list");
    if (!list) return;
    const openIds = new Set(Array.from(
      list.querySelectorAll("details[data-sandbox-plugin-id][open]"),
      (item) => item.dataset.sandboxPluginId
    ));
    list.replaceChildren();
    if (!toolboxSandboxPlugins.length) {
      addText(list, "p", "No installed plugins with package-level runtimes are available for per-plugin overrides.", "muted compact");
      return;
    }
    for (const plugin of toolboxSandboxPlugins) {
      const pluginId = plugin.id;
      const overrides = toolboxSandboxPolicy.plugin_overrides?.[pluginId] || {};
      const effective = sandboxPolicyEffective(global, overrides);
      const details = toolboxElement("details", "toolbox-sandbox-plugin");
      details.dataset.sandboxPluginId = pluginId;
      details.open = openIds.has(pluginId);
      const summary = toolboxElement("summary", "toolbox-settings-tool-summary");
      const identity = toolboxElement("span", "toolbox-settings-tool-identity");
      identity.append(
        toolboxElement("strong", "", plugin.manifest?.plugin?.name || pluginId),
        toolboxElement("small", "", pluginId + " · package-level runtime")
      );
      summary.append(identity, toolboxElement("span", "toolbox-settings-tool-state", "Effective policy"));
      details.append(summary);

      const controls = toolboxElement("div", "toolbox-sandbox-plugin-controls");
      const networkSelect = sandboxPolicySelect(
        Object.prototype.hasOwnProperty.call(overrides, "network_access")
          ? (overrides.network_access ? "allow" : "deny") : "inherit",
        [["inherit", "Inherit global default"], ["allow", "Allow"], ["deny", "Deny"]]
      );
      networkSelect.dataset.sandboxPluginField = "network_access";
      const processSelect = sandboxPolicySelect(
        Object.prototype.hasOwnProperty.call(overrides, "process_execution")
          ? (overrides.process_execution ? "allow" : "deny") : "inherit",
        [["inherit", "Inherit global default"], ["allow", "Allow"], ["deny", "Deny"]]
      );
      processSelect.dataset.sandboxPluginField = "process_execution";
      const environmentMode = sandboxPolicySelect(
        Object.prototype.hasOwnProperty.call(overrides, "environment_variables") ? "custom" : "inherit",
        [["inherit", "Inherit global allowlist"], ["custom", "Use custom allowlist"]]
      );
      environmentMode.dataset.sandboxPluginField = "environment_mode";
      const environmentInput = document.createElement("input");
      environmentInput.type = "text";
      environmentInput.value = Array.isArray(overrides.environment_variables)
        ? overrides.environment_variables.join(", ") : "";
      environmentInput.placeholder = "e.g. LANG, TZ";
      environmentInput.dataset.sandboxPluginField = "environment_variables";
      environmentInput.disabled = environmentMode.value !== "custom";
      environmentMode.addEventListener("change", () => {
        environmentInput.disabled = environmentMode.value !== "custom";
        if (environmentMode.value === "custom"
            && !Object.prototype.hasOwnProperty.call(overrides, "environment_variables")) {
          environmentInput.value = Array.isArray(global.environment_variables)
            ? global.environment_variables.join(", ") : "";
        }
      });

      const limitMode = sandboxPolicySelect(
        Object.prototype.hasOwnProperty.call(overrides, "resource_limits") ? "custom" : "inherit",
        [["inherit", "Inherit global limits"], ["custom", "Use custom limits"]]
      );
      limitMode.dataset.sandboxPluginField = "resource_limit_mode";
      const pluginOpenFiles = document.createElement("input");
      pluginOpenFiles.type = "number";
      pluginOpenFiles.min = "1";
      pluginOpenFiles.step = "1";
      pluginOpenFiles.placeholder = "No limit";
      pluginOpenFiles.value = overrides.resource_limits?.open_files ?? "";
      pluginOpenFiles.dataset.sandboxPluginField = "open_files";
      const pluginCpuSeconds = document.createElement("input");
      pluginCpuSeconds.type = "number";
      pluginCpuSeconds.min = "1";
      pluginCpuSeconds.step = "1";
      pluginCpuSeconds.placeholder = "No limit";
      pluginCpuSeconds.value = overrides.resource_limits?.cpu_seconds ?? "";
      pluginCpuSeconds.dataset.sandboxPluginField = "cpu_seconds";
      pluginOpenFiles.disabled = limitMode.value !== "custom";
      pluginCpuSeconds.disabled = limitMode.value !== "custom";
      limitMode.addEventListener("change", () => {
        pluginOpenFiles.disabled = limitMode.value !== "custom";
        pluginCpuSeconds.disabled = limitMode.value !== "custom";
        if (limitMode.value === "custom"
            && !Object.prototype.hasOwnProperty.call(overrides, "resource_limits")) {
          pluginOpenFiles.value = global.resource_limits?.open_files ?? "";
          pluginCpuSeconds.value = global.resource_limits?.cpu_seconds ?? "";
        }
      });

      controls.append(
        sandboxPolicySetting("Network access", networkSelect),
        sandboxPolicySetting("Child process execution", processSelect),
        sandboxPolicySetting("Environment variable policy", environmentMode),
        sandboxPolicySetting("Custom application-provided environment names", environmentInput, "Comma-separated. An empty custom list allows none; the host environment is not inherited."),
        sandboxPolicySetting("Resource limit policy", limitMode, "Custom values replace inherited open-file and CPU-time limits."),
        sandboxPolicySetting("Custom maximum open files", pluginOpenFiles),
        sandboxPolicySetting("Custom CPU time limit (seconds)", pluginCpuSeconds, "This is cumulative CPU time, not a CPU quota.")
      );
      const actions = toolboxElement("div", "toolbox-sandbox-plugin-actions");
      const save = toolboxElement("button", "button secondary compact-button", "Save plugin overrides");
      save.type = "button";
      save.dataset.sandboxPluginAction = "save";
      save.dataset.pluginId = pluginId;
      const reset = toolboxElement("button", "button quiet compact-button", "Use global defaults");
      reset.type = "button";
      reset.dataset.sandboxPluginAction = "reset";
      reset.dataset.pluginId = pluginId;
      save.disabled = Boolean(toolboxSandboxPolicyError);
      reset.disabled = Boolean(toolboxSandboxPolicyError) || !Object.keys(overrides).length;
      actions.append(save, reset);
      details.append(controls, actions);
      const limits = effective.resource_limits || {};
      const limitDescription = [
        limits.open_files ? "open files " + limits.open_files : null,
        limits.cpu_seconds ? "CPU time " + limits.cpu_seconds + "s" : null,
        limits.memory_bytes ? "memory " + Math.round(limits.memory_bytes / (1024 * 1024)) + " MiB (requires delegated cgroup v2)" : null,
        limits.process_count ? "process count " + limits.process_count + " (requires delegated cgroup v2)" : null,
      ].filter(Boolean).join(", ") || "no configured limits";
      details.append(toolboxElement(
        "p",
        "muted compact toolbox-sandbox-effective",
        "Effective: network " + (effective.network_access ? "allowed" : "denied")
          + " (" + effective.sources.network_access + ")"
          + " · child processes " + (effective.process_execution ? "allowed" : "denied")
          + " (" + effective.sources.process_execution + ")"
          + " · environment " + (effective.environment_variables?.length
            ? effective.environment_variables.join(", ") : "none")
          + " (" + effective.sources.environment_variables + ")"
          + " · limits " + limitDescription
          + " (" + effective.sources.resource_limits + ")"
      ));
      list.append(details);
    }
  }

  async function saveToolboxGlobalSandboxPolicy() {
    const button = byId("toolbox-sandbox-global-save");
    const network = byId("toolbox-sandbox-network");
    const process = byId("toolbox-sandbox-process");
    const environment = byId("toolbox-sandbox-environment");
    const openFiles = byId("toolbox-sandbox-open-files");
    const cpuSeconds = byId("toolbox-sandbox-cpu-seconds");
    if (!network || !process || !environment || !openFiles || !cpuSeconds) return;
    const defaults = {
      network_access: network.checked,
      process_execution: process.checked,
      environment_variables: environment.value.split(",").map((item) => item.trim()).filter(Boolean),
    };
    const existingLimits = toolboxSandboxPolicy.global_defaults?.resource_limits || {};
    const limits = {};
    for (const key of ["memory_bytes", "process_count"]) {
      if (existingLimits[key] !== undefined && existingLimits[key] !== null) limits[key] = existingLimits[key];
    }
    for (const [key, input] of [["open_files", openFiles], ["cpu_seconds", cpuSeconds]]) {
      if (input.value.trim()) {
        const value = Number(input.value);
        if (!Number.isSafeInteger(value) || value <= 0) {
          input.focus();
          if (byId("toolbox-sandbox-policy-status")) byId("toolbox-sandbox-policy-status").textContent = "Resource limits must be positive whole numbers.";
          return;
        }
        limits[key] = value;
      }
    }
    if (Object.keys(limits).length) defaults.resource_limits = limits;
    if (button) button.disabled = true;
    const operationId = beginOperationFeedback("Plugin sandbox policy", "Saving global sandbox defaults…");
    try {
      await api("/v1/plugins/sandbox-policy", {
        method: "PUT",
        body: JSON.stringify({global_defaults: defaults}),
      });
      completeOperationFeedback(operationId, "Global plugin sandbox defaults saved. They apply on the next plugin start.");
      await refreshToolboxSettings();
    } catch (error) {
      failOperationFeedback(operationId, error);
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function saveToolboxPluginSandboxPolicy(pluginId, reset = false, button = null) {
    const list = byId("toolbox-sandbox-plugin-list");
    const card = list?.querySelector('[data-sandbox-plugin-id="' + CSS.escape(pluginId) + '"]');
    if (!card) return;
    if (button) button.disabled = true;
    const operationId = beginOperationFeedback(
      "Plugin sandbox override",
      (reset ? "Restoring global defaults for " : "Saving sandbox overrides for ") + pluginId + "…"
    );
    try {
      if (reset) {
        await api("/v1/plugins/" + encodeURIComponent(pluginId) + "/sandbox-policy", {method: "DELETE"});
      } else {
        const overrides = {};
        const network = card.querySelector('[data-sandbox-plugin-field="network_access"]')?.value;
        const process = card.querySelector('[data-sandbox-plugin-field="process_execution"]')?.value;
        if (network && network !== "inherit") overrides.network_access = network === "allow";
        if (process && process !== "inherit") overrides.process_execution = process === "allow";
        const environmentMode = card.querySelector('[data-sandbox-plugin-field="environment_mode"]')?.value;
        if (environmentMode === "custom") {
          const raw = card.querySelector('[data-sandbox-plugin-field="environment_variables"]')?.value || "";
          overrides.environment_variables = raw.split(",").map((item) => item.trim()).filter(Boolean);
        }
        const limitMode = card.querySelector('[data-sandbox-plugin-field="resource_limit_mode"]')?.value;
        if (limitMode === "custom") {
          const existingLimits = toolboxSandboxPolicy.plugin_overrides?.[pluginId]?.resource_limits || {};
          const limits = {};
          for (const key of ["memory_bytes", "process_count"]) {
            if (existingLimits[key] !== undefined && existingLimits[key] !== null) limits[key] = existingLimits[key];
          }
          for (const [key, selector] of [
            ["open_files", '[data-sandbox-plugin-field="open_files"]'],
            ["cpu_seconds", '[data-sandbox-plugin-field="cpu_seconds"]'],
          ]) {
            const raw = card.querySelector(selector)?.value.trim();
            if (raw) {
              const value = Number(raw);
              if (!Number.isSafeInteger(value) || value <= 0) {
                card.querySelector(selector)?.focus();
                throw new Error("Custom resource limits must be positive whole numbers.");
              }
              limits[key] = value;
            }
          }
          overrides.resource_limits = limits;
        }
        await api("/v1/plugins/" + encodeURIComponent(pluginId) + "/sandbox-policy", {
          method: "PUT",
          body: JSON.stringify({overrides}),
        });
      }
      completeOperationFeedback(
        operationId,
        reset ? "Global sandbox defaults restored for " + pluginId + "."
          : "Sandbox overrides saved for " + pluginId + ". Changes apply on the next plugin start."
      );
      await refreshToolboxSettings();
    } catch (error) {
      failOperationFeedback(operationId, error);
    } finally {
      if (button) button.disabled = false;
    }
  }

  function renderToolboxSettings() {
    const list = byId("toolbox-global-tool-list");
    const status = byId("toolbox-settings-status");
    const master = byId("toolbox-auto-start-enabled");
    if (!list) return;
    if (master) { master.checked = Boolean(toolboxAutoStartEnabled); master.disabled = false; }
    renderToolboxSandboxPolicy();
    const openToolKeys = new Set(
      Array.from(
        list.querySelectorAll("details.toolbox-settings-tool[open]"),
        (details) => details.dataset.toolboxToolKey
      ).filter(Boolean)
    );
    list.replaceChildren();
    if (!toolboxSettingsRows.length) {
      addText(list, "p", "No installed Tools found. Install a plugin with Tool components in Manage.", "muted compact");
      if (status) status.textContent = "No installed Tools are available to configure.";
      return;
    }
    const renderedPluginSettings = new Set();
    const enabledCount = toolboxSettingsRows.filter((tool) => tool.effective_global_selection_available === true).length;
    const autoStartCount = toolboxSettingsRows.filter((tool) =>
      Boolean(toolboxPluginPreferences[tool.plugin_id]?.[tool.component_id])
    ).length;
    if (status) status.textContent = enabledCount + " of " + toolboxSettingsRows.length
      + " Tools are globally enabled and eligible for chat selection · " + autoStartCount + " marked for Auto-start"
      + (toolboxAutoStartEnabled ? " · master switch on" : " · master switch off");
    for (const tool of toolboxSettingsRows) {
      const details = toolboxElement("details", "toolbox-settings-tool");
      details.dataset.toolboxToolKey = tool.plugin_id + "/" + tool.component_id;
      details.open = openToolKeys.has(details.dataset.toolboxToolKey);
      const summary = toolboxElement("summary", "toolbox-settings-tool-summary");
      const identity = toolboxElement("span", "toolbox-settings-tool-identity");
      identity.append(
        toolboxElement("strong", "", tool.name || tool.component_id),
        toolboxElement("small", "", (tool.plugin_name || tool.plugin_id) + " · " + tool.component_id)
      );
      const stateLabel = !tool.global_enabled ? "Disabled globally"
        : (tool.effective_global_selection_available ? "Eligible for chat selection" : "Blocked from chat selection");
      const state = toolboxElement("span", "toolbox-settings-tool-state", stateLabel);
      summary.append(identity, state);
      details.append(summary);

      const controls = toolboxElement("div", "toolbox-settings-tool-controls");
      const availabilityLabel = toolboxElement("label", "toolbox-global-toggle");
      const availability = document.createElement("input");
      availability.type = "checkbox";
      availability.checked = Boolean(tool.global_enabled);
      availability.dataset.toolboxGlobalToolToggle = "true";
      availability.dataset.pluginId = tool.plugin_id;
      availability.dataset.componentId = tool.component_id;
      availabilityLabel.append(availability, toolboxElement("span", "", "Global availability"));
      const autoStartLabel = toolboxElement("label", "toolbox-global-toggle");
      const autoStart = document.createElement("input");
      autoStart.type = "checkbox";
      autoStart.checked = Boolean(toolboxPluginPreferences[tool.plugin_id]?.[tool.component_id]);
      autoStart.dataset.toolboxAutoStartSetting = "true";
      autoStart.dataset.pluginId = tool.plugin_id;
      autoStart.dataset.componentId = tool.component_id;
      autoStartLabel.append(autoStart, toolboxElement("span", "", "Auto-start this Tool"));

      const anyChatLabel = toolboxElement("label", "toolbox-global-toggle");
      const anyChat = document.createElement("input");
      anyChat.type = "checkbox";
      anyChat.checked = tool.any_chat_authorized === true;
      anyChat.dataset.toolboxAnyChatAuthorization = "true";
      anyChat.dataset.pluginId = tool.plugin_id;
      anyChat.dataset.componentId = tool.component_id;
      anyChatLabel.append(
        anyChat,
        toolboxElement("span", "", "Allow this Tool in any chat")
      );

      const summaryLabel = toolboxElement("label", "toolbox-global-toggle");
      const summaryEnabled = document.createElement("input");
      summaryEnabled.type = "checkbox";
      summaryEnabled.checked = tool.summary_enabled === true;
      summaryEnabled.dataset.toolboxSummaryEnabled = "true";
      summaryEnabled.dataset.pluginId = tool.plugin_id;
      summaryEnabled.dataset.componentId = tool.component_id;
      summaryLabel.append(
        summaryEnabled,
        toolboxElement("span", "", "Summarise this Tool's results")
      );
      const summaryReset = document.createElement("button");
      summaryReset.type = "button";
      summaryReset.className = "toolbox-summary-reset";
      summaryReset.textContent = "Use manifest default";
      summaryReset.disabled = tool.summary_enabled_override === null
        || tool.summary_enabled_override === undefined;
      summaryReset.dataset.toolboxSummaryReset = "true";
      summaryReset.dataset.pluginId = tool.plugin_id;
      summaryReset.dataset.componentId = tool.component_id;
      controls.append(availabilityLabel, autoStartLabel, anyChatLabel, summaryLabel, summaryReset);
      details.append(controls);
      details.append(toolboxElement(
        "p",
        "muted compact",
        "When enabled, this Tool's actions can run in any chat without a separate approval prompt. This does not bypass global availability, per-chat selection, dependency readiness, or runtime readiness."
      ));
      details.append(toolboxElement(
        "p",
        "muted compact",
        "Manifest default: " + (tool.summary_enabled_default ? "enabled" : "disabled")
          + ". When enabled, each successful result is summarised and saved separately. The original Tool call and result remain unchanged."
      ));
      const runtimeReadiness = tool.runtime_required
        ? (tool.runtime_ready ? "Ready" : "Not ready")
        : "Not required";
      const integrationSelection = ({
        not_required: "not required",
        selected: "resolved",
        blocked: "blocked by component readiness",
        unavailable: "unavailable",
        selection_required: "needs an explicit connection",
      }[tool.integration_selection_status] || "unavailable");
      details.append(toolboxElement("p", "muted compact",
        "Global switch: " + (tool.global_enabled ? "on" : "off")
          + " · Component dependencies: " + (tool.dependencies_ready ? "ready" : "blocked")
          + " · Global Integration selection: " + integrationSelection
          + " · Package runtime: " + runtimeReadiness
          + " · Execution readiness: " + (tool.effective_global_available ? "ready" : "blocked")));
      const describeDependency = (item, depth = 0) => {
        const dependencyReason = ({
          dependency_missing: "dependency missing; install or enable the declared provider",
          dependency_cycle: "dependency cycle; remove the circular component dependency",
          service_not_running: "Service not running; start the Service or a dependent Tool",
          dependency_depth_exceeded: "dependency chain exceeds the supported depth",
          component_catalog_unavailable: "component inventory unavailable; refresh Toolbox",
          tool_component_missing: "Tool component is no longer installed",
        }[item.error] || (item.error ? item.error.replaceAll("_", " ") : null));
        const parts = [
          (item.name || item.component_id || "Dependency") + ": " + (item.status || "unknown"),
        ];
        if (dependencyReason) parts.push(dependencyReason);
        if (item.selection && item.selection.status !== "selected") {
          parts.push("connection " + String(item.selection.status || "unavailable").replaceAll("_", " "));
          if (item.selection.error) parts.push(String(item.selection.error).replaceAll("_", " "));
        }
        const lines = [("  ".repeat(depth) + parts.join(" · "))];
        for (const child of item.blockers || []) lines.push(...describeDependency(child, depth + 1));
        return lines;
      };
      const dependencyLines = (tool.dependency_details || []).flatMap((item) => describeDependency(item));
      if (dependencyLines.length) {
        details.append(toolboxElement("p", "muted compact",
          "Dependency details: " + dependencyLines.join(" | ")));
      }
      if (tool.activation_ready && !tool.dependencies_ready) {
        details.append(toolboxElement("p", "muted compact",
          "The required Service can be started by enabling this Tool in a chat. Starting it requires confirmation."));
      }
      const selectionReasons = (tool.availability_reasons || []).filter((reason) =>
        reason !== "runtime_not_ready"
        && reason !== "integration_selection_not_ready"
        && !(reason === "dependencies_not_ready" && tool.activation_ready)
      );
      if (selectionReasons.length) {
        const reasonText = selectionReasons.map((reason) => ({
          globally_disabled: "global availability is off",
          disabled_in_chat: "disabled in this chat",
          dependencies_not_ready: "component dependencies are blocked",
        }[reason] || reason.replaceAll("_", " "))).join("; ");
        details.append(toolboxElement("p", "toolbox-warning", "Not eligible for chat selection: " + reasonText + "."));
      }
      if (tool.integration_selection_required && tool.integration_selection_status === "selection_required") {
        details.append(toolboxElement("p", "toolbox-warning",
          "Multiple eligible Integration connections need an explicit selection. Set a global default in Toolbox → Integrations, or choose a chat override in Configure → Tools → Integrations."));
      } else if (tool.integration_selection_required && tool.integration_selection_status === "unavailable") {
        details.append(toolboxElement("p", "toolbox-warning",
          "No enabled, valid Integration connection is available. Create or enable one in Toolbox → Integrations."));
      } else if (tool.integration_selection_required && tool.integration_selection_status === "blocked" && !tool.activation_ready) {
        details.append(toolboxElement("p", "toolbox-warning",
          "Integration selection is blocked until its component dependencies are ready. See the dependency details above."));
      }
      if (tool.runtime_required && !tool.runtime_ready) {
        details.append(toolboxElement("p", "muted compact",
          "This Tool can be selected. Its package runtime must start before actions can execute."));
      }
      if (tool.runtime_required) {
        details.append(toolboxElement("p", "muted compact",
          "Sandbox: restrictive application-owned package-runtime policy. It is enforced only while the package runtime is running; inspect Toolbox → Manage for the permission summary."));
      }
      const pluginSettings = renderedPluginSettings.has(tool.plugin_id)
        ? [] : (toolboxSettingsSchemas[tool.plugin_id] || []);
      renderedPluginSettings.add(tool.plugin_id);
      for (const settingsComponent of pluginSettings) {
        const schema = settingsComponent.config_schema || {};
        const properties = schema.properties && typeof schema.properties === "object" ? schema.properties : {};
        const entries = Object.entries(properties);
        if (!entries.length) continue;
        const section = toolboxElement("section", "toolbox-plugin-settings");
        section.append(toolboxElement("h4", "", settingsComponent.name || "Tool settings"));
        if (settingsComponent.description) section.append(toolboxElement("p", "muted compact", settingsComponent.description));
        const currentConfig = toolboxSettingsConfigs[tool.plugin_id] || {};
        for (const [key, property] of entries) {
          if (!property || typeof property !== "object") continue;
          const label = toolboxElement("label", "toolbox-plugin-setting");
          label.append(toolboxElement("span", "toolbox-plugin-setting-title", property.title || key));
          let input;
          if (property.type === "boolean") {
            input = document.createElement("input");
            input.type = "checkbox";
            input.checked = Object.prototype.hasOwnProperty.call(currentConfig, key)
              ? currentConfig[key] === true : property.default === true;
          } else if (property.type === "array" && Array.isArray(property.items?.enum) && property.items.enum.length) {
            input = document.createElement("select");
            input.multiple = true;
            input.size = Math.min(Math.max(property.items.enum.length, 2), 5);
            for (const choice of property.items.enum) {
              const option = document.createElement("option");
              option.value = String(choice);
              option.textContent = String(choice);
              input.append(option);
            }
            const selected = Object.prototype.hasOwnProperty.call(currentConfig, key) ? currentConfig[key] : property.default;
            const selectedValues = new Set(Array.isArray(selected) ? selected.map(String) : []);
            for (const option of input.options) option.selected = selectedValues.has(option.value);
          } else if (Array.isArray(property.enum) && property.enum.length) {
            input = document.createElement("select");
            for (const choice of property.enum) {
              const option = document.createElement("option");
              option.value = String(choice);
              option.textContent = String(choice);
              input.append(option);
            }
            const selected = Object.prototype.hasOwnProperty.call(currentConfig, key) ? currentConfig[key] : property.default;
            if (selected !== undefined) input.value = String(selected);
          } else {
            input = document.createElement("input");
            input.type = property.type === "integer" || property.type === "number" ? "number" : "text";
            if (input.type === "number") {
              if (property.type === "integer") input.step = "1";
              if (typeof property.minimum === "number") input.min = String(property.minimum);
              if (typeof property.maximum === "number") input.max = String(property.maximum);
            }
            const value = Object.prototype.hasOwnProperty.call(currentConfig, key) ? currentConfig[key] : property.default;
            if (value !== undefined) input.value = String(value);
          }
          input.dataset.toolboxPluginSetting = "true";
          input.dataset.pluginId = tool.plugin_id;
          input.dataset.settingKey = key;
          input.addEventListener("change", () => {
            let value;
            if (input.type === "checkbox") value = input.checked;
            else if (input.type === "number") value = input.value === "" ? null : Number(input.value);
            else if (input.multiple && property.type === "array" && Array.isArray(property.items?.enum)) {
              value = Array.from(input.selectedOptions, (option) =>
                property.items.enum.find((choice) => String(choice) === option.value)
              ).filter((choice) => choice !== undefined);
            } else if (Array.isArray(property.enum)) {
              value = property.enum.find((choice) => String(choice) === input.value);
            } else value = input.value;
            void saveToolboxPluginSetting(tool.plugin_id, key, value, input, property.default);
          });
          label.append(input);
          if (property.description) label.append(toolboxElement("small", "muted compact", property.description));
          section.append(label);
        }
        details.append(section);
      }
      list.append(details);
    }
  }

  async function saveToolboxPluginSetting(pluginId, key, value, input, defaultValue) {
    const previous = toolboxSettingsConfigs[pluginId] || {};
    input.disabled = true;
    const operationId = beginOperationFeedback(
      "Save Tool setting",
      "Saving " + key + " for " + pluginId + "…"
    );
    try {
      const currentResponse = await api("/v1/plugins/" + encodeURIComponent(pluginId) + "/config");
      const current = currentResponse.data && typeof currentResponse.data === "object" && !Array.isArray(currentResponse.data)
        ? currentResponse.data : {};
      const next = {...current, [key]: value};
      await api("/v1/plugins/" + encodeURIComponent(pluginId) + "/config", {
        method: "PUT", body: JSON.stringify(next),
      });
      toolboxSettingsConfigs[pluginId] = next;
      completeOperationFeedback(operationId, "Saved " + key + " for " + pluginId + ".");
    } catch (error) {
      const restore = Object.prototype.hasOwnProperty.call(previous, key) ? previous[key] : defaultValue;
      if (input.type === "checkbox") input.checked = restore === true;
      else if (input.multiple && Array.isArray(restore)) {
        const restoredValues = new Set(restore.map(String));
        for (const option of input.options) option.selected = restoredValues.has(option.value);
      } else if (restore !== undefined && restore !== null) input.value = String(restore);
      failOperationFeedback(operationId, error);
    } finally {
      input.disabled = false;
    }
  }

  async function refreshToolboxSettings() {
    const sequence = ++toolboxSettingsSequence;
    const status = byId("toolbox-settings-status");
    const refresh = byId("toolbox-settings-refresh");
    if (status) status.textContent = "Loading global Tool settings…";
    if (refresh) refresh.disabled = true;
    try {
      const [settings, tools, plugins, sandboxPolicy] = await Promise.all([
        api("/v1/plugins/settings"),
        api("/v1/plugins/tools"),
        api("/v1/plugins"),
        api("/v1/plugins/sandbox-policy").catch((error) => ({error})),
      ]);
      if (sequence !== toolboxSettingsSequence) return;
      toolboxAutoStartEnabled = settings.data?.auto_start_enabled === true;
      toolboxSettingsRows = Array.isArray(tools.data) ? tools.data : [];
      const pluginRows = Array.isArray(plugins.data) ? plugins.data : [];
      toolboxSandboxPolicyError = sandboxPolicy.error ? formatError(sandboxPolicy.error) : null;
      toolboxSandboxPolicy = sandboxPolicy.error
        ? {global_defaults: {}, plugin_overrides: {}}
        : (sandboxPolicy.data || {global_defaults: {}, plugin_overrides: {}});
      toolboxSandboxPlugins = pluginRows.filter((plugin) =>
        plugin.status === "installed" && plugin.manifest?.runtime && typeof plugin.manifest.runtime === "object"
      );
      toolboxSettingsSchemas = Object.fromEntries(pluginRows.map((plugin) => [
        plugin.id,
        (plugin.manifest?.components || []).filter((component) =>
          component.type === "tool" && component.config_schema && typeof component.config_schema === "object"
        ),
      ]));
      const pluginIds = [...new Set(toolboxSettingsRows.map((tool) => tool.plugin_id).filter(Boolean))];
      const preferenceRows = await Promise.all(pluginIds.map(async (pluginId) => {
        try {
          const config = await api("/v1/plugins/" + encodeURIComponent(pluginId) + "/config");
          const stored = config.data && typeof config.data === "object" && !Array.isArray(config.data) ? config.data : {};
          const preferences = stored[toolboxAutoStartKey];
          toolboxSettingsConfigs[pluginId] = stored;
          return [pluginId, preferences && typeof preferences === "object" && !Array.isArray(preferences) ? preferences : {}];
        } catch {
          toolboxSettingsConfigs[pluginId] = {};
          return [pluginId, {}];
        }
      }));
      if (sequence !== toolboxSettingsSequence) return;
      toolboxPluginPreferences = {...toolboxPluginPreferences, ...Object.fromEntries(preferenceRows)};
      renderToolboxSettings();
    } catch (error) {
      if (sequence !== toolboxSettingsSequence) return;
      if (status) status.textContent = "Could not load global Tool settings: " + formatError(error);
    } finally {
      if (sequence === toolboxSettingsSequence && refresh) refresh.disabled = false;
    }
  }

  async function setToolboxToolSummaryPreference(pluginId, componentId, summaryEnabled, input = null) {
    const tool = toolboxSettingsRows.find((item) =>
      item.plugin_id === pluginId && item.component_id === componentId
    );
    const previous = tool?.summary_enabled === true;
    if (input) input.disabled = true;
    const operationId = beginOperationFeedback(
      "Tool result summarisation preference",
      summaryEnabled === null
        ? "Restoring the manifest default for " + pluginId + "/" + componentId + "…"
        : (summaryEnabled ? "Enabling" : "Disabling") + " result summarisation for " + pluginId + "/" + componentId + "…"
    );
    try {
      await api("/v1/plugins/tools/summary-preference", {
        method: "POST",
        body: JSON.stringify({
          plugin_id: pluginId,
          component_id: componentId,
          summary_enabled: summaryEnabled,
        }),
      });
      completeOperationFeedback(
        operationId,
        summaryEnabled === null
          ? "Restored the manifest default for " + pluginId + "/" + componentId + "."
          : "Updated result summarisation for " + pluginId + "/" + componentId + "."
      );
      await refreshToolboxSettings();
    } catch (error) {
      if (tool) tool.summary_enabled = previous;
      failOperationFeedback(operationId, error);
      renderToolboxSettings();
    } finally {
      if (input) input.disabled = false;
    }
  }

  async function setToolboxAutoStartMaster(enabled, input) {
    if (input) input.disabled = true;
    const operationId = beginOperationFeedback(
      "Toolbox automatic startup",
      (enabled ? "Enabling" : "Disabling") + " automatic Tool startup…"
    );
    try {
      const result = await api("/v1/plugins/settings", {
        method: "POST",
        body: JSON.stringify({auto_start_enabled: enabled}),
      });
      toolboxAutoStartEnabled = result.data?.auto_start_enabled === true;
      renderToolboxSettings();
      completeOperationFeedback(
        operationId,
        "Automatic Tool startup " + (toolboxAutoStartEnabled ? "enabled." : "disabled.")
      );
    } catch (error) {
      if (input) input.checked = !enabled;
      failOperationFeedback(operationId, error);
      if (input) input.disabled = false;
    }
  }

  async function setToolboxAnyChatAuthorization(pluginId, componentId, enabled, input) {
    if (input) input.disabled = true;
    const operationId = beginOperationFeedback(
      "Tool any-chat authorization",
      (enabled ? "Allowing " : "Disallowing ") + pluginId + "/" + componentId + " in any chat…"
    );
    try {
      await api("/v1/plugins/tools/any-chat-authorization", {
        method: "POST",
        body: JSON.stringify({plugin_id: pluginId, component_id: componentId, enabled}),
      });
      await refreshToolboxSettings();
      completeOperationFeedback(
        operationId,
        "Any-chat authorization " + (enabled ? "enabled" : "disabled") + " for " + pluginId + "/" + componentId + "."
      );
    } catch (error) {
      if (input) input.checked = !enabled;
      failOperationFeedback(operationId, error);
      if (input) input.disabled = false;
    }
  }

  async function setToolboxGlobalTool(pluginId, componentId, enabled, input) {
    if (input) input.disabled = true;
    const operationId = beginOperationFeedback(
      "Global Tool availability",
      (enabled ? "Enabling " : "Disabling ") + pluginId + "/" + componentId + "…"
    );
    try {
      await api("/v1/plugins/tools/availability", {
        method: "POST",
        body: JSON.stringify({plugin_id: pluginId, component_id: componentId, enabled}),
      });
      await Promise.all([refreshToolboxSettings(), refreshChatToolSelector()]);
      completeOperationFeedback(
        operationId,
        "Global availability " + (enabled ? "enabled" : "disabled") + " for " + pluginId + "/" + componentId + "."
      );
    } catch (error) {
      if (input) input.checked = !enabled;
      failOperationFeedback(operationId, error);
      if (input) input.disabled = false;
    }
  }


  byId("toolbox-settings-refresh")?.addEventListener("click", () => void refreshToolboxSettings());
  byId("toolbox-sandbox-global-save")?.addEventListener("click", () => void saveToolboxGlobalSandboxPolicy());
  document.addEventListener("click", (event) => {
    const button = event.target instanceof Element
      ? event.target.closest("[data-sandbox-plugin-action]") : null;
    if (!(button instanceof HTMLButtonElement)) return;
    void saveToolboxPluginSandboxPolicy(
      button.dataset.pluginId,
      button.dataset.sandboxPluginAction === "reset",
      button
    );
  });
  byId("toolbox-auto-start-enabled")?.addEventListener("change", (event) => {
    const input = event.currentTarget;
    void setToolboxAutoStartMaster(input.checked, input);
  });
  document.addEventListener("click", (event) => {
    const button = event.target instanceof Element
      ? event.target.closest("[data-toolbox-summary-reset]") : null;
    if (!(button instanceof HTMLButtonElement)) return;
    void setToolboxToolSummaryPreference(
      button.dataset.pluginId, button.dataset.componentId, null, button
    );
  });

  document.addEventListener("change", (event) => {
    const input = event.target;
    if (!(input instanceof HTMLInputElement)) return;
    if (input.matches("[data-toolbox-auto-start-setting]")) {
      void setToolboxToolAutoStart(input.dataset.pluginId, input.dataset.componentId, input.checked, input);
      return;
    }
    if (input.matches("[data-toolbox-summary-enabled]")) {
      void setToolboxToolSummaryPreference(
        input.dataset.pluginId, input.dataset.componentId, input.checked, input
      );
      return;
    }
    if (input.matches("[data-toolbox-any-chat-authorization]")) {
      void setToolboxAnyChatAuthorization(
        input.dataset.pluginId, input.dataset.componentId, input.checked, input
      );
      return;
    }
    if (input.matches("[data-toolbox-global-tool-toggle]")) {
      void setToolboxGlobalTool(input.dataset.pluginId, input.dataset.componentId, input.checked, input);
    }
  });



  function hasPendingNewChatIntegrationSelection(tool) {
    if (
      activeConversationId || !tool || tool.global_enabled !== true
      || (!tool.dependencies_ready && !tool.activation_ready)
    ) return false;
    const required = chatIntegrationSelections.filter((item) =>
      item.tool?.plugin_id === tool.plugin_id
      && item.tool?.component_id === tool.component_id
    );
    if (!required.length) return false;
    return required.every((item) => {
      const key = [
        item.tool.plugin_id,
        item.tool.component_id,
        item.integration?.plugin_id,
        item.integration?.component_id,
      ].join("/");
      const pendingInstanceId = pendingNewChatIntegrationSelections.get(key);
      if (pendingInstanceId) {
        const instance = (Array.isArray(item.instances) ? item.instances : [])
          .find((candidate) => candidate.instance_id === pendingInstanceId);
        return Boolean(instance?.enabled && instance.config_valid && !instance.config_needs_migration);
      }
      return item.effective_selection?.status === "selected";
    });
  }

  function renderChatToolSelector() {
    const listIds = ["chat-tools-list", "chat-config-tools-summary"];
    const status = byId("chat-tools-status");
    const selectableCount = chatToolRows.filter((tool) =>
      tool.effective_global_selection_available === true
      || hasPendingNewChatIntegrationSelection(tool)
    ).length;
    if (status) {
      status.textContent = chatToolRows.length
        ? selectableCount + " of " + chatToolRows.length + " installed Tools are eligible for this chat. Select which this chat can use."
        : "No installed Tools are currently available.";
    }
    for (const id of listIds) {
      const container = byId(id);
      if (!container) continue;
      container.replaceChildren();
      if (id === "chat-config-tools-summary" && chatIntegrationSelectionsError) {
        addText(
          container,
          "p",
          "Integration connection selections could not be loaded: " + formatError(chatIntegrationSelectionsError),
          "toolbox-warning"
        );
      }
      if (!chatToolRows.length) {
        addText(container, "p", "No installed Tools found.", "muted compact");
        continue;
      }
      for (const tool of chatToolRows) {
        const key = tool.plugin_id + "/" + tool.component_id;
        const pending = !activeConversationId ? pendingNewChatToolOverrides.get(key) : undefined;
        const runtime = toolboxRuntime.plugins?.[tool.plugin_id] || {state: "stopped"};
        const runtimeRunning = runtime.state === "running";
        const canStart = Boolean(tool.effective_global_selection_available)
          || hasPendingNewChatIntegrationSelection(tool);
        const checked = activeConversationId
          ? Boolean(tool.chat_active)
          : pending === true;
        const label = document.createElement("label");
        label.className = "chat-tool-option";
        const input = document.createElement("input");
        input.type = "checkbox";
        input.checked = checked;
        input.disabled = !canStart && !checked;
        input.role = "switch";
        input.dataset.chatToolToggle = "true";
        input.dataset.pluginId = tool.plugin_id;
        input.dataset.componentId = tool.component_id;
        const copy = document.createElement("span");
        const name = document.createElement("strong");
        name.textContent = tool.name || tool.component_id;
        const detail = document.createElement("small");
        detail.textContent = (tool.plugin_name || tool.plugin_id)
          + (!tool.global_enabled ? " · disabled in Toolbox" : "")
          + (!tool.dependencies_ready && !tool.activation_ready ? " · component dependencies not ready" : "")
          + (tool.integration_selection_status === "selection_required" && !hasPendingNewChatIntegrationSelection(tool)
            ? " · Integration connection needs selection"
            : tool.integration_selection_status === "unavailable"
              ? " · no eligible Integration connection"
              : tool.integration_selection_status === "blocked" && !tool.activation_ready
                ? " · Integration dependency blocked" : "")
          + (activeConversationId && tool.chat_active && !tool.available
            ? " · selected but not currently available" : "")
          + (canStart && !runtimeRunning
            ? (checked
              ? " · package stopped; start it in Toolbox Manage"
              : (tool.activation_ready && !tool.dependencies_ready
                ? " · enabling starts the package and required Service dependencies"
                : " · selecting starts the package"))
            : "");
        copy.append(name, detail);
        const toggle = document.createElement("span");
        toggle.className = "chat-tool-switch";
        toggle.setAttribute("aria-hidden", "true");
        label.append(input, copy, toggle);
        container.append(label);
      }
    }
    renderChatIntegrationSelections(byId("chat-config-integrations-summary"));
  }

  function renderChatIntegrationSelections(container) {
    if (!container) return;
    container.replaceChildren();
    if (chatIntegrationSelectionsError) {
      addText(container, "p", "Connection selections could not be loaded: " + formatError(chatIntegrationSelectionsError), "toolbox-warning");
      return;
    }
    if (!chatIntegrationSelections.length) {
      addText(container, "p", "No Integration connections are required by the available Tools.", "muted compact");
      return;
    }

    for (const item of chatIntegrationSelections) {
      const card = document.createElement("section");
      card.className = "chat-integration-card";
      const heading = document.createElement("div");
      heading.className = "chat-integration-card-heading";
      const toolName = document.createElement("strong");
      toolName.textContent = item.tool?.name || item.tool?.component_id || "Tool";
      const integrationName = document.createElement("span");
      integrationName.textContent = item.integration?.name || item.integration?.component_id || "Integration";
      heading.append(toolName, integrationName);

      const selectionKey = [item.tool.plugin_id, item.tool.component_id, item.integration.plugin_id, item.integration.component_id].join("/");
      const hasPendingSelection = !activeConversationId && pendingNewChatIntegrationSelections.has(selectionKey);
      const pendingInstanceId = hasPendingSelection ? pendingNewChatIntegrationSelections.get(selectionKey) : null;
      const baseSelection = item.effective_selection || {};
      const selection = hasPendingSelection && pendingInstanceId
        ? {...baseSelection, status: "selected", instance_id: pendingInstanceId, source: "chat"}
        : baseSelection;
      const globalSelection = item.global_selection || {};
      const instances = Array.isArray(item.instances) ? item.instances : [];
      const instanceById = new Map(instances.map((instance) => [instance.instance_id, instance]));
      const field = document.createElement("label");
      field.className = "chat-integration-card-field";
      const fieldLabel = document.createElement("span");
      fieldLabel.textContent = "Connection";
      const select = document.createElement("select");
      select.dataset.chatIntegrationSelection = "true";
      select.dataset.toolPluginId = item.tool.plugin_id;
      select.dataset.toolComponentId = item.tool.component_id;
      select.dataset.integrationPluginId = item.integration.plugin_id;
      select.dataset.integrationComponentId = item.integration.component_id;

      const globalOption = document.createElement("option");
      globalOption.value = "";
      globalOption.textContent = "Use global default" + (
        globalSelection.status === "selected" && globalSelection.instance_id
          ? " · " + globalSelection.instance_id : ""
      );
      select.append(globalOption);
      for (const instance of instances) {
        if (!instance.enabled || !instance.config_valid || instance.config_needs_migration) continue;
        const option = document.createElement("option");
        option.value = instance.instance_id;
        option.textContent = instance.instance_id;
        select.append(option);
      }
      if (selection.source === "chat" && selection.instance_id && !instanceById.has(selection.instance_id)) {
        const stale = document.createElement("option");
        stale.value = selection.instance_id;
        stale.textContent = selection.instance_id + " · unavailable (saved override)";
        stale.disabled = true;
        select.append(stale);
      }
      select.value = selection.source === "chat" && selection.instance_id ? selection.instance_id : "";
      // Keep the native control interactive. Unsaved chats can inspect choices;
      // the save handler explains that a chat must be saved before persisting.
      field.append(fieldLabel, select);
      card.append(heading, field);

      const detail = document.createElement("small");
      detail.className = "chat-integration-card-detail";
      const sourceLabel = selection.source === "chat" ? "Chat override"
        : selection.source === "global" ? "Global default"
        : selection.source === "automatic" ? "Automatic selection" : "No selection";
      if (selection.status === "selected" && selection.instance_id) {
        detail.textContent = "Currently using " + selection.instance_id + " · " + sourceLabel;
      } else if (selection.status === "invalid_selection") {
        detail.textContent = "Saved selection is invalid. Choose an enabled connection or use the global default. No fallback is being used.";
      } else if (selection.status === "selection_required") {
        detail.textContent = "Choose a connection. Multiple eligible connections are available.";
      } else if (selection.status === "blocked" && selection.instance_id) {
        detail.textContent = "Saved connection " + selection.instance_id
          + " · " + sourceLabel + " · dependencies are not ready, so this connection cannot be used yet.";
      } else if (selection.status === "blocked" && selection.error === "tool_not_ready") {
        detail.textContent = "Tool dependencies are not ready. Saved connection choices remain available and will apply when the Tool becomes ready.";
      } else if (selection.status === "unavailable" || selection.status === "blocked") {
        detail.textContent = selection.error || "No eligible connection is currently available.";
      } else {
        detail.textContent = selection.error || "No eligible connection is selected.";
      }
      if (!activeConversationId) detail.textContent += " Choice saved for new chat";
      card.append(detail);

      if (selection.source === "chat") {
        const reset = addText(card, "button", "Use global default", "button quiet compact-button chat-integration-reset");
        reset.type = "button";
        reset.dataset.clearChatIntegrationSelection = "true";
        reset.dataset.toolPluginId = item.tool.plugin_id;
        reset.dataset.toolComponentId = item.tool.component_id;
        reset.dataset.integrationPluginId = item.integration.plugin_id;
        reset.dataset.integrationComponentId = item.integration.component_id;
      }
      if (activeConversationId && selection.status === "selected" && selection.instance_id) {
        const configure = addText(card, "button", "Configure values", "button quiet compact-button chat-integration-configure");
        configure.type = "button";
        configure.dataset.chatIntegrationConfig = "true";
        configure.dataset.pluginId = item.integration.plugin_id;
        configure.dataset.componentId = item.integration.component_id;
        configure.dataset.instanceId = selection.instance_id;
      }
      container.append(card);
    }
  }

  function integrationConfigDifference(base, edited) {
    const difference = {};
    for (const [key, value] of Object.entries(edited || {})) {
      const original = base && Object.prototype.hasOwnProperty.call(base, key) ? base[key] : undefined;
      if (
        value && typeof value === "object" && !Array.isArray(value)
        && original && typeof original === "object" && !Array.isArray(original)
      ) {
        const nested = integrationConfigDifference(original, value);
        if (Object.keys(nested).length) difference[key] = nested;
      } else if (JSON.stringify(value) !== JSON.stringify(original)) {
        difference[key] = value;
      }
    }
    return difference;
  }

  async function openChatIntegrationConfigEditor(button) {
    const card = button.closest(".chat-integration-card");
    const conversationId = activeConversationId;
    if (!card || !conversationId) return;
    const {pluginId, componentId, instanceId} = button.dataset;
    button.disabled = true;
    try {
      const path = "/v1/plugins/integrations/instances/"
        + encodeURIComponent(pluginId) + "/" + encodeURIComponent(componentId) + "/"
        + encodeURIComponent(instanceId) + "/config-overlay?conversation_id="
        + encodeURIComponent(conversationId);
      const result = await api(path);
      const data = result.data || {};
      const editor = document.createElement("section");
      editor.className = "chat-integration-config-editor";
      editor.append(toolboxElement("p", "muted compact", "Values inherit from the connection unless overridden in this chat. Changes here do not affect global defaults or other chats."));
      const form = document.createElement("form");
      form.className = "chat-integration-config-form";
      const fields = buildIntegrationConfigFields(data.config_schema || {}, data.effective_config || {});
      form.append(fields.section);
      const overlay = data.overlay || {};
      for (const label of fields.section.querySelectorAll("label.toolbox-plugin-setting")) {
        const input = label.querySelector("[data-integration-config-key]");
        if (!input) continue;
        const key = input.dataset.integrationConfigKey;
        const overridden = Object.prototype.hasOwnProperty.call(overlay, key);
        const state = toolboxElement("small", "muted compact", overridden ? "Overridden in this chat" : "Inherited from connection");
        label.append(state);
        if (overridden) {
          const reset = toolboxElement("button", "button quiet compact-button", "Reset field");
          reset.type = "button";
          reset.dataset.resetChatIntegrationField = key;
          reset.dataset.pluginId = pluginId;
          reset.dataset.componentId = componentId;
          reset.dataset.instanceId = instanceId;
          label.append(reset);
        }
      }
      const actions = document.createElement("div");
      actions.className = "chat-integration-config-actions";
      const save = toolboxElement("button", "button primary compact-button", "Save chat values");
      save.type = "submit";
      const resetAll = toolboxElement("button", "button quiet compact-button", "Reset all overrides");
      resetAll.type = "button";
      resetAll.dataset.resetChatIntegrationAll = "true";
      resetAll.dataset.pluginId = pluginId;
      resetAll.dataset.componentId = componentId;
      resetAll.dataset.instanceId = instanceId;
      actions.append(save, resetAll);
      form.append(actions);
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        save.disabled = true;
        try {
          const edited = fields.collect(form);
          const sparse = integrationConfigDifference(data.base_config || {}, edited);
          await api("/v1/plugins/integrations/instances/"
            + encodeURIComponent(pluginId) + "/" + encodeURIComponent(componentId) + "/"
            + encodeURIComponent(instanceId) + "/config-overlay", {
            method: "PUT",
            body: JSON.stringify({conversation_id: conversationId, overlay: sparse}),
          });
          notice("Chat-specific Integration values saved.");
          await openChatIntegrationConfigEditor(button);
          editor.remove();
        } catch (error) {
          notice("Could not save chat-specific Integration values: " + formatError(error));
          save.disabled = false;
        }
      });
      editor.append(form);
      card.querySelector(".chat-integration-config-editor")?.remove();
      card.append(editor);
      button.textContent = "Refresh values";
    } catch (error) {
      notice("Could not load Integration configuration: " + formatError(error));
    } finally {
      button.disabled = false;
    }
  }

  async function resetChatIntegrationConfig(button, pathParts = null) {
    const {pluginId, componentId, instanceId} = button.dataset;
    const conversationId = activeConversationId;
    if (!conversationId) return;
    button.disabled = true;
    try {
      await api("/v1/plugins/integrations/instances/"
        + encodeURIComponent(pluginId) + "/" + encodeURIComponent(componentId) + "/"
        + encodeURIComponent(instanceId) + "/config-overlay", {
        method: "DELETE",
        body: JSON.stringify(pathParts
          ? {conversation_id: conversationId, path: pathParts}
          : {conversation_id: conversationId}),
      });
      const card = button.closest(".chat-integration-card");
      const configure = card?.querySelector("[data-chat-integration-config]");
      if (configure) await openChatIntegrationConfigEditor(configure);
      notice(pathParts ? "Chat field reset to its inherited value." : "All chat-specific values reset.");
    } catch (error) {
      notice("Could not reset Integration configuration: " + formatError(error));
      button.disabled = false;
    }
  }

  document.addEventListener("click", (event) => {
    const configure = event.target.closest("[data-chat-integration-config]");
    if (configure) {
      void openChatIntegrationConfigEditor(configure);
      return;
    }
    const resetField = event.target.closest("[data-reset-chat-integration-field]");
    if (resetField) {
      void resetChatIntegrationConfig(resetField, [resetField.dataset.resetChatIntegrationField]);
      return;
    }
    const resetAll = event.target.closest("[data-reset-chat-integration-all]");
    if (resetAll) void resetChatIntegrationConfig(resetAll);
  });

  async function saveChatIntegrationSelection(control, instanceId) {
    const conversationId = activeConversationId;
    if (!conversationId) {
      const key = [control.dataset.toolPluginId, control.dataset.toolComponentId,
        control.dataset.integrationPluginId, control.dataset.integrationComponentId].join("/");
      pendingNewChatIntegrationSelections.set(key, instanceId || "");
      renderChatToolSelector();
      return;
    }
    control.disabled = true;
    const payload = {
      tool_plugin_id: control.dataset.toolPluginId,
      tool_component_id: control.dataset.toolComponentId,
      integration_plugin_id: control.dataset.integrationPluginId,
      integration_component_id: control.dataset.integrationComponentId,
      conversation_id: conversationId,
    };
    try {
      if (instanceId) {
        await api("/v1/plugins/integrations/selections", {
          method: "POST", body: JSON.stringify({...payload, instance_id: instanceId}),
        });
      } else {
        await api("/v1/plugins/integrations/selections", {
          method: "DELETE", body: JSON.stringify(payload),
        });
      }
      await refreshChatToolSelector();
      notice(instanceId ? "Connection override saved for this chat." : "Using the global Integration default for this chat.");
    } catch (error) {
      notice("Could not save the chat connection selection: " + formatError(error));
      await refreshChatToolSelector();
    }
  }

  document.addEventListener("change", (event) => {
    const control = event.target;
    if (!(control instanceof HTMLSelectElement) || !control.matches("[data-chat-integration-selection]")) return;
    void saveChatIntegrationSelection(control, control.value);
  });

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-clear-chat-integration-selection]");
    if (!button) return;
    void saveChatIntegrationSelection(button, "");
  });

  async function refreshChatApprovalReview() {
    const status = byId("chat-approval-review-status");
    const list = byId("chat-approval-review-list");
    if (!status || !list) return;
    const conversationId = activeConversationId;
    list.replaceChildren();
    if (!conversationId) {
      status.textContent = "Tool use does not require a saved conversation. Save this chat only to review or revoke remembered approvals.";
      return;
    }
    status.textContent = "Loading remembered approvals…";
    try {
      const result = await api(
        "/v1/plugins/approvals?scope_type=chat&scope_id=" + encodeURIComponent(conversationId)
      );
      if (activeConversationId !== conversationId) return;
      const approvals = Array.isArray(result.data) ? result.data : [];
      list.replaceChildren();
      if (!approvals.length) {
        status.textContent = "No remembered approvals for this chat.";
        return;
      }
      status.textContent = approvals.length + " remembered " + (approvals.length === 1 ? "approval" : "approvals") + " for this chat only.";
      for (const approval of approvals) {
        if (!approval || typeof approval.plugin_id !== "string"
          || typeof approval.component_id !== "string" || typeof approval.action_id !== "string") continue;
        const row = addText(list, "div", "", "chat-approval-review-item");
        const identity = addText(row, "div", "", "chat-approval-review-identity");
        addText(identity, "strong", approval.action_id);
        addText(identity, "small", approval.plugin_id + " · " + approval.component_id);
        addText(row, "small", "Always allowed in this chat only", "chat-approval-review-scope");
        const revoke = addText(row, "button", "Revoke", "button quiet compact-button");
        revoke.type = "button";
        revoke.dataset.revokeChatApproval = "true";
        revoke.dataset.pluginId = approval.plugin_id;
        revoke.dataset.componentId = approval.component_id;
        revoke.dataset.actionId = approval.action_id;
        revoke.dataset.conversationId = conversationId;
      }
    } catch (error) {
      if (activeConversationId !== conversationId) return;
      status.textContent = "Could not load remembered approvals: " + formatError(error);
    }
  }

  document.addEventListener("click", async (event) => {
    const button = event.target instanceof Element
      ? event.target.closest("[data-revoke-chat-approval]")
      : null;
    if (!(button instanceof HTMLButtonElement) || button.disabled) return;
    const conversationId = button.dataset.conversationId;
    if (!conversationId || conversationId !== activeConversationId) return;
    button.disabled = true;
    button.textContent = "Revoking…";
    try {
      await api("/v1/plugins/approvals/revoke", {
        method: "POST",
        body: JSON.stringify({
          plugin_id: button.dataset.pluginId,
          component_id: button.dataset.componentId,
          action_id: button.dataset.actionId,
          scope_type: "chat",
          scope_id: conversationId,
        }),
      });
      await refreshChatApprovalReview();
    } catch (error) {
      button.disabled = false;
      button.textContent = "Revoke";
      notice("Could not revoke this chat approval: " + formatError(error));
    }
  });

  async function refreshChatToolSelector() {
    const sequence = ++chatToolRefreshSequence;
    const conversationId = activeConversationId;
    const endpoint = "/v1/plugins/tools" + (conversationId
      ? "?conversation_id=" + encodeURIComponent(conversationId) : "");
    const selectionEndpoint = "/v1/plugins/integrations/selections" + (conversationId
      ? "?conversation_id=" + encodeURIComponent(conversationId) : "");
    try {
      const [result, runtime, selectionResult] = await Promise.all([
        api(endpoint),
        api("/v1/plugins/runtime"),
        api(selectionEndpoint).catch((error) => ({error})),
      ]);
      if (sequence !== chatToolRefreshSequence || conversationId !== activeConversationId) return;
      chatToolRows = Array.isArray(result.data) ? result.data : [];
      chatToolRowsLoaded = true;
      toolboxRuntime = runtime.data || toolboxRuntime;
      chatIntegrationSelectionsError = selectionResult.error || null;
      chatIntegrationSelections = Array.isArray(selectionResult.data) ? selectionResult.data : [];
      renderChatToolSelector();
      void refreshChatApprovalReview();
    } catch (error) {
      if (sequence !== chatToolRefreshSequence) return;
      chatToolRows = [];
      chatIntegrationSelections = [];
      chatIntegrationSelectionsError = error;
      renderChatToolSelector();
      const status = byId("chat-tools-status");
      if (status) status.textContent = "Could not load Tools: " + formatError(error);
    }
  }

  async function setChatToolActive(pluginId, componentId, active, sourceCheckbox = null) {
    const key = pluginId + "/" + componentId;
    if (!activeConversationId) {
      pendingNewChatToolOverrides.set(key, Boolean(active));
      renderChatToolSelector();
      return;
    }
    const checkbox = sourceCheckbox;
    if (checkbox) checkbox.disabled = true;
    const operationId = beginOperationFeedback(
      "Chat Tool selection",
      (active ? "Enabling " : "Disabling ") + componentId + " for this chat…"
    );
    try {
      await api("/v1/plugins/tools/availability", {
        method: "POST",
        body: JSON.stringify({
          plugin_id: pluginId,
          component_id: componentId,
          conversation_id: activeConversationId,
          active,
        }),
      });
      await refreshChatToolSelector();
      completeOperationFeedback(
        operationId,
        componentId + (active ? " enabled" : " disabled") + " for this chat."
      );
    } catch (error) {
      if (checkbox) checkbox.checked = !active;
      failOperationFeedback(operationId, error);
      if (checkbox) checkbox.disabled = false;
    }
  }

  async function applyPendingNewChatIntegrationSelections() {
    if (!activeConversationId || !pendingNewChatIntegrationSelections.size) return;
    for (const [key, instanceId] of [...pendingNewChatIntegrationSelections]) {
      const [toolPluginId, toolComponentId, integrationPluginId, integrationComponentId] = key.split("/");
      const payload = {
        tool_plugin_id: toolPluginId,
        tool_component_id: toolComponentId,
        integration_plugin_id: integrationPluginId,
        integration_component_id: integrationComponentId,
        conversation_id: activeConversationId,
      };
      if (instanceId) {
        await api("/v1/plugins/integrations/selections", {
          method: "POST", body: JSON.stringify({...payload, instance_id: instanceId}),
        });
      } else {
        await api("/v1/plugins/integrations/selections", {
          method: "DELETE", body: JSON.stringify(payload),
        });
      }
      pendingNewChatIntegrationSelections.delete(key);
    }
    await refreshChatToolSelector();
  }

  async function applyPendingNewChatToolOverrides() {
    if (!activeConversationId) return;
    if (!newChatToolDefaultsPending && !pendingNewChatToolOverrides.size) return;
    if (!chatToolRowsLoaded) await refreshChatToolSelector();
    if (!chatToolRowsLoaded) {
      throw new Error("Chat Tool availability could not be loaded, so this chat was not submitted.");
    }
    // New chats opt out of every Tool by default. Only an explicit switch-on
    // creates a true override; false overrides prevent global defaults from
    // leaking into the conversation when its first message is submitted.
    if (newChatToolDefaultsPending) {
      for (const tool of chatToolRows) {
        const key = tool.plugin_id + "/" + tool.component_id;
        if (!pendingNewChatToolOverrides.has(key)) pendingNewChatToolOverrides.set(key, false);
      }
    }
    if (!pendingNewChatToolOverrides.size) {
      newChatToolDefaultsPending = false;
      return;
    }
    for (const [key, active] of [...pendingNewChatToolOverrides]) {
      const separator = key.indexOf("/");
      const pluginId = key.slice(0, separator);
      const componentId = key.slice(separator + 1);
      await api("/v1/plugins/tools/availability", {
        method: "POST",
        body: JSON.stringify({
          plugin_id: pluginId,
          component_id: componentId,
          conversation_id: activeConversationId,
          active,
        }),
      });
      pendingNewChatToolOverrides.delete(key);
    }
    newChatToolDefaultsPending = false;
    await refreshChatToolSelector();
  }

  async function startPluginForChatTool(pluginId, componentId, input) {
    const pluginName = chatToolRows.find((tool) =>
      tool.plugin_id === pluginId && tool.component_id === componentId
    )?.plugin_name || pluginId;
    input.checked = false;
    const tool = chatToolRows.find((item) =>
      item.plugin_id === pluginId && item.component_id === componentId
    );
    const runtime = toolboxRuntime.plugins?.[pluginId] || {state: "stopped"};
    const needsConfirmation = runtime.state !== "running" || !tool?.dependencies_ready;
    if (needsConfirmation) {
      const accepted = await window.betterVRAMdConfirmation.confirm(
        "Start the required Tool, Integration and Service dependencies for " + pluginName + " and enable this Tool in the current chat?",
        {confirmLabel: "Start Tool"}
      );
      if (!accepted) return;
    }
    if (["starting", "stopping"].includes(runtime.state)) {
      notice("This plugin is already changing state. Wait for it to finish, then try again.");
      await refreshChatToolSelector();
      return;
    }
    const operationId = beginOperationFeedback("Start Tool", "Starting " + pluginName + "…");
    try {
      const pendingIntegrationSelections = !activeConversationId
        ? [...pendingNewChatIntegrationSelections.entries()]
          .filter(([key, instanceId]) => {
            const [toolPluginId, toolComponentId] = key.split("/");
            return toolPluginId === pluginId && toolComponentId === componentId && instanceId;
          })
          .map(([key, instanceId]) => {
            const [toolPluginId, toolComponentId, integrationPluginId, integrationComponentId] = key.split("/");
            return {
              tool_plugin_id: toolPluginId,
              tool_component_id: toolComponentId,
              integration_plugin_id: integrationPluginId,
              integration_component_id: integrationComponentId,
              instance_id: instanceId,
            };
          })
        : [];
      await api("/v1/plugins/" + encodeURIComponent(pluginId) + "/start", {
        method: "POST",
        body: JSON.stringify({
          tool_component_ids: [componentId],
          ...(activeConversationId ? {conversation_id: activeConversationId} : {}),
          ...(pendingIntegrationSelections.length
            ? {integration_selections: pendingIntegrationSelections}
            : {}),
        }),
      });
      if (activeConversationId) {
        await api("/v1/plugins/tools/availability", {
          method: "POST",
          body: JSON.stringify({
            plugin_id: pluginId,
            component_id: componentId,
            conversation_id: activeConversationId,
            active: true,
          }),
        });
      } else {
        pendingNewChatToolOverrides.set(pluginId + "/" + componentId, true);
      }
      await refreshChatToolSelector();
      completeOperationFeedback(
        operationId,
        pluginName + " and its selected Integration are ready; this Tool is enabled in the current chat."
      );
    } catch (error) {
      failOperationFeedback(operationId, error);
      await refreshChatToolSelector();
    }
  }

  document.addEventListener("change", (event) => {
    const select = event.target;
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || !input.matches("[data-chat-tool-toggle]")) return;
    if (input.checked) {
      const tool = chatToolRows.find((item) =>
        item.plugin_id === input.dataset.pluginId && item.component_id === input.dataset.componentId
      );
      const runtime = toolboxRuntime.plugins?.[input.dataset.pluginId] || {state: "stopped"};
      if (tool && (tool.effective_global_selection_available
        || hasPendingNewChatIntegrationSelection(tool))) {
        void startPluginForChatTool(input.dataset.pluginId, input.dataset.componentId, input);
        return;
      }
    }
    void setChatToolActive(input.dataset.pluginId, input.dataset.componentId, input.checked, input);
  });

  async function streamChatCompletion(
    payload, signal, onToken, onEvent, onSubmitted,
    endpoint = "/v1/chat/completions",
  ) {
    const canStream = typeof ReadableStream !== "undefined"
      && typeof AbortController !== "undefined"
      && typeof window.betterVRAMdConsumeSSE === "function";
    if (!canStream) {
      throw new Error(
        "This browser cannot use scheduler-backed streamed chat. Update to a browser with Fetch streaming and AbortController support."
      );
    }

    const headers = {
      "Accept": "text/event-stream",
      "Content-Type": "application/json",
    };
    if (bearerToken) headers.Authorization = "Bearer " + bearerToken;
    const errors = window.betterVRAMdErrors;
    let response;
    try {
      response = await fetch(endpoint, {
        method: "POST",
        headers,
        body: JSON.stringify({ ...payload, stream: true }),
        signal,
      });
    } catch (error) {
      throw errors ? errors.normalize(error) : error;
    }
    if (!response.ok) {
      let text;
      try { text = await response.text(); }
      catch (error) { throw errors ? errors.normalize(error) : error; }
      let errorPayload = {};
      try { errorPayload = text ? JSON.parse(text) : {}; } catch {}
      throw errors
        ? errors.fromResponse(response.status, errorPayload)
        : new Error(errorPayload?.error?.message || ("HTTP " + response.status));
    }
    return window.betterVRAMdConsumeSSE(response, onToken, onEvent, onSubmitted);
  }

  function setConnection(online, label) {
    byId("connection-dot").className = "dot " + (online ? "online" : "offline");
    byId("connection-label").textContent = label;
  }

  async function checkApiConnection() {
    try {
      await api("/health");
      if (!applicationShutdown && !shutdownInProgress) {
        setConnection(true, "API connected");
      }
    } catch {
      if (!applicationShutdown && !shutdownInProgress) {
        setConnection(false, "API unavailable");
      }
    }
  }

  function getAwakeModelName(status = {}) {
    const workers = status.workers && typeof status.workers === "object"
      ? Object.entries(status.workers) : [];
    const awake = workers.find(([, worker]) => worker.running && !worker.sleeping);
    if (awake) return awake[0];
    // Older/compatibility status payloads may not expose the per-model pool.
    if (!workers.length && status.active_model && status.worker_running
      && status.model_state !== "sleeping") return status.active_model;
    return null;
  }

  function selectPreferredNewChatModel(status = latestStatus) {
    const preferred = window.betterVRAMdModelSelection?.preferredNewChatModel(status);
    if (typeof preferred !== "string" || !preferred) return;
    const picker = byId("chat-model");
    if (Array.from(picker.options).some((option) => option.value === preferred)) {
      picker.value = preferred;
    }
  }

  function renderStatus(status) {
    const managerError = byId("manager-error");
    if (status.last_error) {
      managerError.textContent = "Manager lifecycle error: " + status.last_error;
      managerError.hidden = false;
    } else {
      managerError.textContent = "";
      managerError.hidden = true;
    }
    byId("app-state").textContent = status.state || "unknown";

    const managerState = byId("monitoring-manager-state");
    if (managerState) managerState.textContent = status.state || "Unknown";
    const activeModel = byId("monitoring-active-model");
    const runningRequestForMonitoring = runningChatRequest();
    const awakeModelForMonitoring = runningRequestForMonitoring
      ? (runningRequestForMonitoring.modelName || status.active_model || status.default_model || "Inference in progress")
      : getAwakeModelName(status);
    if (activeModel) {
      activeModel.textContent = awakeModelForMonitoring || "No model awake";
    }
    const defaultModel = byId("monitoring-default-model");
    if (defaultModel) defaultModel.textContent = "Default: " + (status.default_model || "Not set");

    const retainedWorkers = status.workers && typeof status.workers === "object"
      ? Object.values(status.workers) : [];
    const monitoringRetainedCount = number(status.retained_models ?? retainedWorkers.length);
    const monitoringAwakeCount = retainedWorkers.filter((worker) => worker.running && !worker.sleeping).length;
    const monitoringSleepingCount = retainedWorkers.filter((worker) => worker.running && worker.sleeping).length;
    const monitoringQuarantinedCount = retainedWorkers.filter((worker) => worker.quarantined).length;
    const workerSummary = byId("monitoring-worker-summary");
    if (workerSummary) {
      workerSummary.textContent = status.worker_cleanup_required
        ? "Cleanup required"
        : status.worker_running
          ? (status.model_state || "Worker running").replaceAll("_", " ")
          : monitoringRetainedCount ? "Workers retained" : "No active workers";
    }
    const workerDetail = byId("monitoring-worker-detail");
    if (workerDetail) {
      const sleepingLimit = Number.isFinite(Number(status.retained_sleeping_worker_limit))
        ? " / " + number(status.retained_sleeping_worker_limit) + " limit" : "";
      workerDetail.textContent = monitoringRetainedCount
        + " retained · " + monitoringAwakeCount + " awake · " + monitoringSleepingCount
        + " sleeping" + sleepingLimit
        + (monitoringQuarantinedCount ? " · " + monitoringQuarantinedCount + " quarantined" : "");
    }
    const workerList = byId("monitoring-worker-list");
    if (workerList) {
      const entries = status.workers && typeof status.workers === "object"
        ? Object.entries(status.workers) : [];
      workerList.textContent = entries.length
        ? entries.map(([name, worker]) => {
            const state = worker.state || "unknown";
            const flags = [];
            flags.push(worker.running ? "running" : "stopped");
            if (worker.sleeping) flags.push("sleeping");
            if (worker.quarantined) flags.push("quarantined");
            if (worker.tracked) flags.push("process tracked");
            return name + " · " + state.replaceAll("_", " ") + " · " + flags.join(", ");
          }).join("\n")
        : status.worker_tracked
          ? "A worker process is tracked outside the retained worker pool"
          : "No retained worker entries";
    }
    const lifecycleError = byId("monitoring-lifecycle-error");
    if (lifecycleError) {
      lifecycleError.textContent = status.last_error
        ? "Lifecycle error: " + status.last_error : "";
      lifecycleError.hidden = !status.last_error;
    }
    byId("app-version").textContent = (status.application || "betterVRAMd") + " · " + (status.version || "");
    const workerEntries = status.workers && typeof status.workers === "object"
      ? Object.entries(status.workers) : [];
    const workerRows = workerEntries.map(([, worker]) => worker);
    const awakeEntries = workerEntries.filter(([, worker]) => worker.running && !worker.sleeping);
    const sleepingWorkers = workerRows.filter((worker) => worker.running && worker.sleeping).length;
    const awakeWorkers = Math.max(awakeEntries.length, hasRunningChatRequest() ? 1 : 0);
    const retainedCount = number(status.retained_models ?? workerRows.length);
    const runningRequest = runningChatRequest();
    const awakeModel = runningRequest
      ? (runningRequest.modelName || status.active_model || status.default_model || "Inference in progress")
      : getAwakeModelName(status);
    byId("active-model").textContent = awakeModel
      || (sleepingWorkers ? "No model awake" : "None");
    const lifecycleLabel = status.worker_cleanup_required
      ? "Cleanup required · worker process retained"
      : hasRunningChatRequest()
        ? "Awake · generating"
        : awakeWorkers
          ? "Awake"
          : sleepingWorkers
            ? "Asleep"
            : status.model_state || (status.worker_running ? "Worker running" : "No model active");
    byId("model-state").textContent = retainedCount
      ? lifecycleLabel + " · " + retainedCount + " retained worker" + (retainedCount === 1 ? "" : "s")
        + " · " + awakeWorkers + " awake"
      : lifecycleLabel;
    const recoverButton = byId("recover-worker");
    recoverButton.hidden = !(status.worker_cleanup_required && !status.active_model);
    recoverButton.disabled = modelActionInProgress;
    const scheduler = latestQueue || status.scheduler || {};
    byId("queue-count").textContent = number(scheduler.queued);
    byId("queue-detail").textContent = number(scheduler.running) + " running · " + number(scheduler.queued) + " queued";
    const unloadButton = byId("topbar-unload");
    const queueBusy = number(scheduler.running) > 0 || number(scheduler.queued) > 0;
    const residentWorkerCount = Math.max(
      number(status.retained_models ?? retainedWorkers.length),
      retainedWorkers.length,
      status.active_model ? 1 : 0
    );
    const hasResidentWorkers = residentWorkerCount > 0 || Boolean(status.worker_tracked);
    unloadButton.hidden = !hasResidentWorkers;
    unloadButton.textContent = "Unload all";
    unloadButton.disabled = modelActionInProgress || status.state !== "running" || queueBusy;
    unloadButton.title = queueBusy
      ? "Wait for queued and running requests to finish before unloading."
      : "Unload all awake and sleeping workers while preserving model registrations.";
    updateChatRequestActivity();
  }

  function setResourceTelemetryState(kind, state, detail) {
    const badge = byId(kind + "-telemetry-state");
    const note = byId(kind + "-telemetry-detail");
    if (badge) {
      badge.textContent = state;
      badge.title = detail || "";
      badge.classList.toggle("is-stale", state === "Stale");
      badge.classList.toggle("is-unavailable", state === "Unavailable");
    }
    if (note) note.textContent = detail || "";
  }

  function markResourcesStale(errorMessage) {
    const updatedLabel = resourcesUpdatedAt
      ? new Date(resourcesUpdatedAt).toLocaleTimeString() : null;
    for (const kind of ["ram", "vram"]) {
      const wasAvailable = resourceAvailability[kind];
      const state = resourcesUpdatedAt && wasAvailable ? "Stale" : "Unavailable";
      const detail = resourcesUpdatedAt
        ? (wasAvailable
          ? "Last successful update at " + updatedLabel + ". Refresh failed: " + errorMessage
          : "Last successful snapshot at " + updatedLabel
            + " did not contain complete telemetry. Refresh failed: " + errorMessage)
        : "No successful telemetry snapshot yet. Refresh failed: " + errorMessage;
      setResourceTelemetryState(kind, state, detail);
    }
  }

  function renderResources(snapshot, updatedAt = Date.now()) {
    snapshot = snapshot && typeof snapshot === "object" ? snapshot : {};
    const updatedLabel = new Date(updatedAt).toLocaleTimeString();
    const hasMetric = (value) => value !== null && value !== undefined
      && Number.isFinite(Number(value));
    const system = snapshot.system || {};
    const ramTotal = number(system.total_ram_mb);
    const ramUsed = number(system.used_ram_mb);
    const ramAvailable = number(system.available_ram_mb);
    const systemAvailable = hasMetric(system.total_ram_mb) && ramTotal > 0
      && hasMetric(system.used_ram_mb) && ramUsed >= 0;
    resourceAvailability.ram = systemAvailable;

    if (!systemAvailable) {
      byId("ram-meter").value = 0;
      byId("ram-percent").textContent = "Unavailable";
      byId("ram-used").textContent = "—";
      byId("ram-total").textContent = "—";
      byId("ram-available").textContent = "System RAM telemetry unavailable or incomplete";
      setResourceTelemetryState("ram", "Unavailable",
        "Latest response at " + updatedLabel + " did not contain complete system RAM telemetry.");
    } else {
      const ramPercent = percent(ramUsed, ramTotal);
      byId("ram-meter").value = ramPercent;
      byId("ram-percent").textContent = ramPercent.toFixed(1) + "% used";
      byId("ram-used").textContent = mb(ramUsed) + " used";
      byId("ram-total").textContent = mb(ramTotal) + " total";
      byId("ram-available").textContent = hasMetric(system.available_ram_mb)
        ? "Available " + mb(ramAvailable) : "Available —";
      setResourceTelemetryState("ram", "Live", "Updated at " + updatedLabel + ".");
    }

    const gpu = snapshot.gpu;
    const gpuAvailable = gpu && hasMetric(gpu.total_vram_mb)
      && number(gpu.total_vram_mb) > 0
      && hasMetric(gpu.used_vram_mb)
      && number(gpu.used_vram_mb) >= 0;
    resourceAvailability.vram = Boolean(gpuAvailable);
    if (!gpuAvailable) {
      byId("vram-meter").value = 0;
      byId("vram-percent").textContent = "Unavailable";
      byId("vram-used").textContent = "—";
      byId("vram-total").textContent = "—";
      byId("gpu-name").textContent = gpu
        ? "GPU telemetry is incomplete" : "GPU monitoring is disabled or unavailable";
      setResourceTelemetryState("vram", "Unavailable",
        "Latest response at " + updatedLabel + " did not contain complete GPU memory telemetry.");
      return;
    }
    const total = number(gpu.total_vram_mb);
    const used = number(gpu.used_vram_mb);
    const usage = percent(used, total);
    byId("vram-meter").value = usage;
    byId("vram-percent").textContent = usage.toFixed(1) + "% used";
    byId("vram-used").textContent = mb(used) + " used";
    byId("vram-total").textContent = mb(total) + " total";
    byId("gpu-name").textContent = gpu.device_name || "GPU";
    setResourceTelemetryState("vram", "Live", "Updated at " + updatedLabel + ".");
  }

  function addText(parent, tag, text, className) {
    const node = document.createElement(tag);
    node.textContent = text == null ? "" : String(text);
    if (className) node.className = className;
    parent.appendChild(node);
    return node;
  }

  function actionButton(label, action, name, extraClass = "secondary") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button small " + extraClass;
    button.textContent = label;
    button.dataset.action = action;
    button.dataset.name = name;
    return button;
  }

  function renderBudget(budget, config = {}) {
    byId("ram-budget").textContent = "Safe allocation budget " + mb(budget.allocatable_ram_mb);
    byId("vram-budget").textContent = budget.gpu_allowed
      ? "Safe allocation budget " + mb(budget.allocatable_vram_mb)
      : "Safe GPU allocation unavailable";

    const details = [
      byId("vram-budget-detail"),
      byId("settings-vram-budget-detail"),
    ].filter(Boolean);
    if (!details.length) return;
    if (!config.gpu_enabled || number(budget.total_vram_mb) <= 0) {
      for (const detail of details) {
        detail.textContent = "GPU use is disabled or no supported GPU is currently available.";
      }
      return;
    }
    const free = Math.max(0, number(budget.available_vram_mb));
    const cap = Math.max(0, number(config.max_vram_mb));
    const freeReserve = Math.max(0, number(config.minimum_free_vram_mb));
    const runtimeReserve = Math.max(0, number(config.runtime_overhead_reserve_mb));
    const detailText =
      "Effective budget = max(0, min(" + mb(cap) + " configured cap, "
      + mb(free) + " currently free − " + mb(freeReserve)
      + " free-VRAM reserve) − " + mb(runtimeReserve)
      + " runtime headroom) = " + mb(budget.allocatable_vram_mb)
      + ". Reduce the user-controlled reserves or raise the cap to request more GPU use; device, driver, allocator, model placement and unestimated runtime allocations remain real limits.";
    for (const detail of details) detail.textContent = detailText;
  }


  function readModelAdvancedOptions(advanced) {
    const options = {};
    if (!advanced) return options;
    const gpuPolicy = advanced.querySelector("[data-load-gpu-policy]")?.value || "";
    if (gpuPolicy === "ratio") {
      const ratioText = advanced.querySelector("[data-load-gpu-ratio]")?.value.trim();
      const ratio = Number(ratioText);
      if (!ratioText || !Number.isFinite(ratio) || ratio < 0 || ratio > 1) {
        throw new Error("Enter a GPU layer ratio between 0 and 1.");
      }
      options.gpu = ratio;
    } else if (gpuPolicy) {
      options.gpu = gpuPolicy;
    }

    const contextText = advanced.querySelector("[data-load-context-size]")?.value.trim();
    if (contextText) {
      const value = Number(contextText);
      if (!Number.isInteger(value) || value < 512) {
        throw new Error("Context size must be an integer of at least 512.");
      }
      options.context_size = value;
    }

    const parallelText = advanced.querySelector("[data-load-parallel-requests]")?.value.trim();
    if (parallelText) {
      const value = Number(parallelText);
      if (!Number.isInteger(value) || value < 1) {
        throw new Error("Parallel slots must be a positive integer.");
      }
      options.parallel_requests = value;
    }

    const kvCachePlacement = advanced.querySelector("[data-load-kv-cache-placement]")?.value || "";
    if (kvCachePlacement) options.kv_cache_placement = kvCachePlacement;
    return options;
  }

  function modelResidency(name, registryState, registryQuarantined, status = latestStatus) {
    const worker = status.workers && typeof status.workers === "object"
      ? status.workers[name] : null;
    const state = worker
      ? (worker.running ? (worker.sleeping ? "sleeping" : "running") : worker.state || registryState)
      : registryState;
    const quarantined = registryQuarantined || worker?.quarantined === true;
    return {
      state,
      resident: (!worker || worker.running) && ["running", "sleeping"].includes(state) && !quarantined,
      sleeping: state === "sleeping",
    };
  }

  // Update only the two residency indicators. Do not rebuild the model table or
  // picker during inference: that can disturb the selected model and chat UI.
  function updateModelResidencyIndicators(status = latestStatus) {
    const picker = byId("chat-model");
    for (const option of picker.options) {
      if (!option.value || option.value === "bettervramd-demo") continue;
      const residency = modelResidency(
        option.value,
        option.dataset.registryState || "registered",
        option.dataset.registryQuarantined === "true",
        status
      );
      option.textContent = (residency.resident ? (residency.sleeping ? "🌙 " : "🟢 ") : "")
        + (option.dataset.modelLabel || option.value);
    }

    const body = byId("models-load-body");
    for (const row of body.querySelectorAll("tr[data-model-name]")) {
      const residency = modelResidency(
        row.dataset.modelName,
        row.dataset.registryState || "registered",
        row.dataset.registryQuarantined === "true",
        status
      );
      const nameLine = row.querySelector(".model-name-line");
      const nameLabel = nameLine?.querySelector(".model-name-label");
      if (!nameLine || !nameLabel) continue;
      let indicator = nameLine.querySelector(".model-resident-indicator");
      if (!residency.resident) {
        indicator?.remove();
        continue;
      }
      if (!indicator) {
        indicator = document.createElement("span");
        indicator.className = "model-resident-indicator";
        indicator.setAttribute("role", "img");
        nameLine.insertBefore(indicator, nameLabel);
      }
      indicator.textContent = residency.sleeping ? "🌙" : "●";
      indicator.classList.toggle("model-resident-sleeping", residency.sleeping);
      indicator.setAttribute("aria-label", residency.sleeping ? "Loaded and sleeping" : "Loaded and awake");
      indicator.title = residency.sleeping ? "Loaded and sleeping" : "Loaded and awake";
    }
  }

  function renderModels(models, status = {}) {
    // Registry membership/actions are shown in the discovery list. Build each
    // operational row directly in Manage so live form-control values are never
    // lost through cloneNode() during the five-second background refresh.
    const loadBody = byId("models-load-body");
    const picker = byId("chat-model");
    // Rebuilding this table every refresh closes an open native select menu.
    // Leave the current rows intact while the GPU policy selector is focused;
    // the next refresh after blur will reconcile the latest model state.
    const focusedAdvancedControl = document.activeElement;
    if (
      focusedAdvancedControl?.matches(
        "select[data-load-gpu-policy], select[data-load-kv-cache-placement], "
        + "input[type=number][data-load-gpu-ratio], "
        + "input[type=number][data-load-context-size], "
        + "input[type=number][data-load-parallel-requests]"
      )
      && loadBody.contains(focusedAdvancedControl)
    ) return;
    const advancedState = managedModelAdvancedState;
    loadBody.querySelectorAll("tr").forEach((row) => {
      const name = row.dataset.modelName || row.cells[0]?.querySelector("span")?.textContent;
      const details = row.querySelector(".model-load-advanced");
      if (!name || !details) return;
      advancedState.set(name, {
        open: details.open,
        gpuPolicy: details.querySelector("[data-load-gpu-policy]")?.value || "",
        gpuRatio: details.querySelector("[data-load-gpu-ratio]")?.value || "",
        contextSize: details.querySelector("[data-load-context-size]")?.value || "",
        parallelRequests: details.querySelector("[data-load-parallel-requests]")?.value || "",
        kvCachePlacement: details.querySelector("[data-load-kv-cache-placement]")?.value || "",
      });
    });
    loadBody.replaceChildren();
    modelCapabilitiesByName = new Map(models.map((model) => [
      model.name,
      model.chat_capabilities && typeof model.chat_capabilities === "object"
        ? model.chat_capabilities : null,
    ]));
    const awakeModel = getAwakeModelName(status);
    const previous = picker.value;
    picker.replaceChildren(new Option(
      awakeModel ? "Use active model (" + awakeModel + ")" : "Use default model",
      ""
    ));
    picker.add(new Option("Demo model (simulated, no loading)", "bettervramd-demo"));
    modelCapabilitiesByName.set("bettervramd-demo", {
      supports_reasoning_channel: false,
      supports_thinking_toggle: false,
    });
    if (previous === "bettervramd-demo") picker.value = previous;
    for (const model of models) {
      const name = model.name || "Unnamed model";
      const registryState = model.state || model.model_state || model.residency || "registered";
      const option = new Option(name, name);
      option.dataset.modelLabel = name;
      option.dataset.registryState = registryState;
      option.dataset.registryQuarantined = String(model.worker_quarantined === true);
      picker.add(option);
    }
    if (!models.length) {
      for (const target of [loadBody]) {
        const row = target.insertRow();
        const cell = row.insertCell();
        cell.colSpan = 7;
        cell.className = "empty";
        cell.textContent = "No models registered yet.";
      }
      updateThinkingControl();
      return;
    }
    const query = managedModelSearchQuery.trim().toLocaleLowerCase();
    const visibleModels = query
      ? models.filter((model) => [model.name, model.filename, model.path, model.mmproj_path]
        .some((value) => String(value || "").toLocaleLowerCase().includes(query)))
      : models;
    if (!visibleModels.length) {
      const row = loadBody.insertRow();
      const cell = row.insertCell();
      cell.colSpan = 7;
      cell.className = "empty";
      cell.textContent = "No models match this search.";
      updateThinkingControl(models);
      return;
    }
    for (const model of visibleModels) {
      const name = model.name || "Unnamed model";
      const registryState = model.state || model.model_state || model.residency || "registered";
      const residency = modelResidency(name, registryState, model.worker_quarantined === true, status);
      const state = residency.state;
      const resident = residency.resident;
      const row = loadBody.insertRow();
      row.dataset.modelName = name;
      row.dataset.registryState = registryState;
      row.dataset.registryQuarantined = String(model.worker_quarantined === true);
      const nameCell = row.insertCell();
      const nameLine = addText(nameCell, "div", "", "model-name-line");
      const nameLabel = addText(nameLine, "span", name, "model-name-label");
      nameLabel.title = name;
      addText(nameCell, "small", model.path || model.filename || "", "muted");
      addText(nameCell, "small", "Projector: " + (model.mmproj_path || "None associated"), "muted");
      const sizeCell = row.insertCell();
      addText(
        sizeCell,
        "span",
        Number.isFinite(Number(model.size_bytes)) && Number(model.size_bytes) >= 0
          ? mb(Number(model.size_bytes) / (1024 ** 2))
          : "Unavailable",
        "worker-detail"
      );
      addProjectorCompatibility(
        nameCell, model.mmproj_compatibility || "none",
        model.mmproj_compatibility_reasons || [], true
      );
      if (model.cached) {
        const cacheSize = model.cache_size_bytes == null
          ? "size unavailable" : mb(model.cache_size_bytes / (1024 ** 2)) + " mapped";
        addText(nameCell, "small", "RAM mapping · " + cacheSize
          + (model.cache_warmed ? " · warmed" : ""), "residency-detail");
      } else {
        addText(nameCell, "small", "No RAM mapping retained", "muted");
      }

      const active = model.active === true || status.active_model === name;
      addText(row.insertCell(), "span", state.replaceAll("_", " "), "pill");

      const workerCell = row.insertCell();
      if (model.worker_retained) {
        const workerDescription = model.worker_quarantined
          ? "Quarantined"
          : model.worker_running
            ? "Process alive"
            : model.worker_tracked
              ? "Process exited · tracked"
              : "Worker retained";
        addText(workerCell, "span", workerDescription, "worker-detail");
        if (model.worker_pid != null) {
          addText(workerCell, "small", "PID " + model.worker_pid, "muted");
        }
      } else {
        addText(workerCell, "span", "No worker", "muted");
      }
      if (active) addText(
        workerCell,
        "small",
        state === "sleeping" ? "Selected · asleep" : "Active selection",
        "residency-detail"
      );

      const placementCell = row.insertCell();
      if (model.gpu_layers === 0) {
        addText(placementCell, "span", "CPU only", "worker-detail");
      } else if (Number.isInteger(model.gpu_layers) && model.gpu_layers > 0) {
        addText(placementCell, "span", model.gpu_layers + " GPU layers", "worker-detail");
      } else {
        addText(placementCell, "span", "Not loaded", "muted");
      }
      addText(
        placementCell,
        "span",
        "KV cache: " + (model.kv_cache_placement === "ram"
          ? "System RAM only"
          : model.gpu_layers === 0 ? "System RAM (CPU-only)" : "GPU offload by layer"),
        "worker-detail"
      );
      addText(row.insertCell(), "span", model.is_default ? "Default" : "—", model.is_default ? "default-label" : "muted");
      const actions = addText(row.insertCell(), "div", "", "actions");
      if (!model.is_default) actions.appendChild(actionButton("Set default", "default", name));
      actions.appendChild(actionButton("Inspect", "inspect", name));
      actions.appendChild(actionButton("Estimate", "estimate", name));
      let loadButton;
      if (state === "cleanup_required") {
        loadButton = actionButton("Recover", "load", name, "primary");
      } else if (state === "sleeping") {
        loadButton = actionButton("Awake", "load", name, "primary");
      } else if (state === "running" && model.worker_retained) {
        // CPU-only workers retain all weights in RAM; Sleep is still a valid
        // logical lifecycle transition and must not be replaced by Unload.
        loadButton = actionButton("Sleep", "sleep", name, "primary");
      } else {
        loadButton = actionButton(
          awakeModel ? "Switch to this" : "Load model",
          "load",
          name,
          "primary"
        );
      }
      actions.appendChild(loadButton);

      const autoInitButton = document.createElement("button");
      autoInitButton.type = "button";
      autoInitButton.className = "button compact-button auto-init-toggle"
        + (model.startup_initialize === true ? " is-enabled" : " is-disabled");
      autoInitButton.textContent = "Auto-Init";
      autoInitButton.setAttribute("aria-pressed", String(model.startup_initialize === true));
      autoInitButton.setAttribute("aria-label", (model.startup_initialize === true ? "Disable" : "Enable")
        + " Auto-Init for " + name);
      const startupStatus = model.startup_initialization_status || {};
      autoInitButton.title = startupStatus.message || (model.startup_initialize === true
        ? "Initialize at startup using this model's Advanced settings, then sleep"
        : "Do not initialize this model at startup");
      autoInitButton.addEventListener("click", async () => {
        const enabled = model.startup_initialize !== true;
        let startupOptions = {};
        if (enabled) {
          try {
            startupOptions = readModelAdvancedOptions(
              autoInitButton.closest("tr")?.querySelector(".model-load-advanced")
            );
          } catch (error) {
            notice("Could not update Auto-Init for " + name + ": " + formatError(error));
            return;
          }
        }
        autoInitButton.disabled = true;
        const operationId = beginOperationFeedback(
          "Model Auto-Init",
          (enabled ? "Enabling" : "Disabling") + " Auto-Init for " + name + "…"
        );
        try {
          const result = await api(
            "/v1/models/" + encodeURIComponent(name) + "/startup-initialization",
            {
              method: "POST",
              body: JSON.stringify({enabled, ...(enabled ? startupOptions : {})}),
            }
          );
          model.startup_initialize = enabled;
          model.startup_initialization_options = result.data?.startup_initialization_options
            || (enabled ? startupOptions : model.startup_initialization_options || {});
          model.startup_initialization_status = result.data?.startup_initialization_status || {};
          autoInitButton.classList.toggle("is-enabled", enabled);
          autoInitButton.classList.toggle("is-disabled", !enabled);
          autoInitButton.setAttribute("aria-pressed", String(enabled));
          autoInitButton.setAttribute("aria-label", (enabled ? "Disable" : "Enable")
            + " Auto-Init for " + name);
          autoInitButton.title = model.startup_initialization_status.message
            || (enabled
              ? "Initialize at startup using this model's Advanced settings, then sleep"
              : "Do not initialize this model at startup");
          completeOperationFeedback(
            operationId,
            "Auto-Init " + (enabled ? "enabled" : "disabled") + " for " + name + "."
          );
        } catch (error) {
          failOperationFeedback(operationId, error);
        } finally {
          if (autoInitButton.isConnected) autoInitButton.disabled = false;
        }
      });
      actions.appendChild(autoInitButton);

      const loadAdvanced = document.createElement("details");
      loadAdvanced.className = "model-load-advanced";
      const loadAdvancedSummary = document.createElement("summary");
      loadAdvancedSummary.textContent = "Advanced";
      loadAdvanced.appendChild(loadAdvancedSummary);
      const loadAdvancedNote = document.createElement("p");
      loadAdvancedNote.className = "model-load-advanced-note";
      loadAdvancedNote.textContent = "Used when loading this model. Auto-Init saves these per-model settings for startup; blank values use global Settings defaults.";
      loadAdvanced.appendChild(loadAdvancedNote);
      const loadAdvancedFields = document.createElement("div");
      loadAdvancedFields.className = "model-load-advanced-fields";

      const gpuPolicyLabel = document.createElement("label");
      gpuPolicyLabel.textContent = "GPU offload policy";
      const gpuPolicy = document.createElement("select");
      gpuPolicy.dataset.loadGpuPolicy = "true";
      for (const [value, label] of [
        ["", "Global default"],
        ["auto", "Automatic"],
        ["off", "CPU only"],
        ["max", "Maximum GPU layers"],
        ["ratio", "Layer ratio"],
      ]) {
        gpuPolicy.add(new Option(label, value));
      }
      gpuPolicyLabel.appendChild(gpuPolicy);
      loadAdvancedFields.appendChild(gpuPolicyLabel);

      const gpuRatioLabel = document.createElement("label");
      gpuRatioLabel.textContent = "GPU layer ratio";
      const gpuRatio = document.createElement("input");
      gpuRatio.type = "number";
      gpuRatio.min = "0";
      gpuRatio.max = "1";
      gpuRatio.step = "any";
      gpuRatio.placeholder = "0.5";
      gpuRatio.dataset.loadGpuRatio = "true";
      gpuRatioLabel.appendChild(gpuRatio);
      gpuRatioLabel.hidden = true;
      loadAdvancedFields.appendChild(gpuRatioLabel);
      gpuPolicy.addEventListener("change", () => {
        gpuRatioLabel.hidden = gpuPolicy.value !== "ratio";
      });

      const contextLabel = document.createElement("label");
      contextLabel.textContent = "Context size";
      const contextInput = document.createElement("input");
      contextInput.type = "number";
      contextInput.min = "512";
      contextInput.step = "1";
      contextInput.placeholder = "Global default";
      contextInput.dataset.loadContextSize = "true";
      contextLabel.appendChild(contextInput);
      loadAdvancedFields.appendChild(contextLabel);

      const kvCacheLabel = document.createElement("label");
      kvCacheLabel.textContent = "KV-cache placement";
      const kvCachePlacement = document.createElement("select");
      kvCachePlacement.dataset.loadKvCachePlacement = "true";
      for (const [value, label] of [
        ["", "Global default"],
        ["gpu", "GPU offload"],
        ["ram", "System RAM only"],
      ]) {
        kvCachePlacement.add(new Option(label, value));
      }
      kvCacheLabel.appendChild(kvCachePlacement);
      loadAdvancedFields.appendChild(kvCacheLabel);

      const parallelLabel = document.createElement("label");
      parallelLabel.textContent = "Parallel slots";
      const parallelInput = document.createElement("input");
      parallelInput.type = "number";
      parallelInput.min = "1";
      parallelInput.step = "1";
      parallelInput.placeholder = "Global default";
      parallelInput.dataset.loadParallelRequests = "true";
      parallelLabel.appendChild(parallelInput);
      loadAdvancedFields.appendChild(parallelLabel);

      loadAdvanced.appendChild(loadAdvancedFields);
      if (loadButton.disabled) {
        loadAdvancedNote.textContent += " Unload this worker before changing its settings.";
        for (const control of loadAdvanced.querySelectorAll("input, select")) {
          control.disabled = true;
        }
      }
      const previousAdvanced = advancedState.get(name);
      if (previousAdvanced) {
        loadAdvanced.open = previousAdvanced.open;
        gpuPolicy.value = previousAdvanced.gpuPolicy;
        gpuRatio.value = previousAdvanced.gpuRatio;
        contextInput.value = previousAdvanced.contextSize;
        parallelInput.value = previousAdvanced.parallelRequests;
        kvCachePlacement.value = previousAdvanced.kvCachePlacement || "";
      } else {
        const startupOptions = model.startup_initialization_options || {};
        const savedGpu = startupOptions.gpu;
        gpuPolicy.value = typeof savedGpu === "number" ? "ratio" : (savedGpu || "");
        gpuRatio.value = typeof savedGpu === "number" ? String(savedGpu) : "";
        contextInput.value = startupOptions.context_size == null
          ? "" : String(startupOptions.context_size);
        parallelInput.value = startupOptions.parallel_requests == null
          ? "" : String(startupOptions.parallel_requests);
        kvCachePlacement.value = startupOptions.kv_cache_placement
          || (model.worker_retained && model.startup_initialize !== true
            ? model.kv_cache_placement || "" : "");
      }
      gpuRatioLabel.hidden = gpuPolicy.value !== "ratio";
      if (active || model.worker_retained || model.cached || state === "cleanup_required") {
        actions.appendChild(actionButton("Unload model", "unload", name));
      }
      const projectorButton = actionButton(
        model.mmproj_path ? "Change projector" : "Set projector",
        "projector",
        name
      );
      projectorButton.dataset.projector = model.mmproj_path || "";
      projectorButton.dataset.modelPath = model.path || "";
      projectorButton.disabled = Boolean(
        active
        || model.cached
        || model.worker_retained
        || state === "cleanup_required"
      );
      projectorButton.title = projectorButton.disabled
        ? "Unload the worker and release model mappings before changing this association."
        : "Set, replace or clear the multimodal projector path.";
      actions.appendChild(projectorButton);
      // Keep the disclosure after every lifecycle button, at the end of the row.
      actions.appendChild(loadAdvanced);

      // This row is already the live Manage row. Do not clone it: cloneNode()
      // can copy default form values instead of the user's current control values.
      if (modelActionInProgress) {
        for (const control of row.querySelectorAll("button")) control.disabled = true;
      }
    }
    if (models.some((item) => item.name === previous) || previous === "bettervramd-demo") {
      picker.value = previous;
    } else {
      selectPreferredNewChatModel(status);
    }
    updateModelResidencyIndicators(status);
    updateThinkingControl(models);
  }

  function supportsPerRequestThinking(capabilities) {
    return capabilities?.supports_reasoning_channel === true
      && capabilities?.supports_thinking_toggle === true;
  }

  function updateThinkingControl(models = null) {
    updateTokenBudgetControls();
    updateSamplingValueLabels(false);
    const picker = byId("chat-model");
    const records = models || Array.from(modelCapabilitiesByName, ([name, chat_capabilities]) => ({
      name, chat_capabilities,
    }));
    const selectedName = picker.value || (
      latestStatus.active_model
      || records.find((item) => item.is_default)?.name
      || latestStatus.default_model
      || ""
    );
    const capabilities = modelCapabilitiesByName.get(selectedName);
    const hasReasoningChannel = capabilities?.supports_reasoning_channel === true;
    const hasReasoningBudget = capabilities?.supports_reasoning_budget === true;
    // A reasoning-capable template receives the explicit enable_thinking flag.
    const supported = supportsPerRequestThinking(capabilities);
    const wrap = byId("chat-thinking-wrap");
    const toggle = byId("chat-thinking");
    const note = byId("chat-thinking-note");
    wrap.hidden = !supported;
    toggle.disabled = !supported;
    note.hidden = false;
    if (supported) {
      toggle.checked = typeof thinkingPreferences[selectedName] === "boolean"
        ? thinkingPreferences[selectedName] : false;
      wrap.title = "This model's chat template supports switching thinking mode per request.";
    } else {
      toggle.checked = false;
      wrap.title = "";
    }
    if (hasReasoningChannel) {
      const reasoningBudget = Math.max(
        0, number(byId("chat-reasoning-budget").value)
      );
      const answerReserve = Math.max(
        1, number(latestConfig?.reasoning_answer_reserve_tokens ?? 128)
      );
      const transitionReserve = Math.max(
        0, number(latestConfig?.reasoning_transition_reserve_tokens ?? 8)
      );
      const maxTokens = Number(byId("chat-max-tokens").value);
      const effectiveBudget = Number.isInteger(maxTokens) && maxTokens >= 1
        ? Math.min(
          reasoningBudget,
          Math.max(0, maxTokens - answerReserve - transitionReserve)
        )
        : null;
      const effectiveAnswerReserve = Number.isInteger(maxTokens) && maxTokens >= 1
        ? Math.min(answerReserve, Math.max(0, maxTokens - transitionReserve))
        : 0;
      const policyPrefix = supported
        ? (toggle.checked ? "Thinking is enabled. " : "When Thinking is enabled, ")
        : "When this template emits reasoning, ";
      note.textContent = effectiveBudget === null
        ? "Enter a valid Max tokens value to calculate the current Thinking budget."
        : !hasReasoningBudget
          ? "The configured Thinking budget would be " + effectiveBudget
            + " tokens with at least " + effectiveAnswerReserve
            + " tokens reserved for the answer and " + transitionReserve
            + " transition tokens, but this server/template has not confirmed usable reasoning end markers. The budget will not be enforced."
          : policyPrefix + "the current Thinking budget is up to " + effectiveBudget
            + " tokens, preserving at least " + effectiveAnswerReserve
            + " tokens for the final answer plus " + transitionReserve
            + " transition tokens. The active template exposes reasoning end markers for enforcement.";
    } else {
      note.textContent = "This model/template does not expose a separate reasoning channel, so a separate Thinking budget cannot be applied.";
    }
  }

  function formatTimestamp(value) {
    const timestamp = Number(value);
    return Number.isFinite(timestamp) && timestamp > 0
      ? new Date(timestamp * 1000).toLocaleString()
      : "—";
  }

  function renderQueue(queue) {
    const summary = byId("queue-summary");
    summary.replaceChildren();
    const values = [
      ["Queued", queue.queued],
      ["Running", queue.running],
      ["Completed", queue.completed],
      ["Failed", queue.failed],
      ["Cancelled", queue.cancelled],
    ];
    for (const [label, value] of values) {
      const item = addText(summary, "div", "", "queue-stat");
      addText(item, "strong", number(value));
      addText(item, "small", label);
    }
    if (queue.worker_enabled !== undefined) {
      const item = addText(summary, "div", "", "queue-stat");
      const workerState = !queue.worker_enabled
        ? "Disabled"
        : queue.worker_running ? "Online" : "Stopped";
      addText(item, "strong", workerState);
      addText(item, "small", "API queue worker");
    }
    if (queue.worker_error) {
      const workerError = window.betterVRAMdErrors?.makeError
        ? window.betterVRAMdErrors.makeError(
          queue.worker_error_code || "api_error", queue.worker_error
        ) : null;
      if (workerError?.title) addText(summary, "p", workerError.title, "eyebrow");
      addText(summary, "p", workerError?.message || ("Queue worker error: " + queue.worker_error), "request-error");
      if (workerError?.recovery) addText(summary, "p", workerError.recovery, "muted");
    }
  }

  function requestCopyText(request, attemptLabel = "") {
    const phase = request.status === "failed" ? request.failure_phase : request.phase;
    const input = request.prompt || (Array.isArray(request.messages)
      ? [...request.messages].reverse().find((message) => Array.isArray(message) && message[0] === "user")?.[1]
      : "");
    const lines = [
      "#" + request.request_id + " - " + (request.model_name || "model")
        + " - " + String(request.status || "unknown")
        + (phase ? " - phase " + String(phase).replaceAll("_", " ") : ""),
      "Submitted: " + formatTimestamp(request.created_at),
    ];
    if (attemptLabel) lines.push(attemptLabel + " - same conversation turn");
    if (request.started_at) {
      const finished = request.finished_at || Date.now() / 1000;
      lines.push("Runtime: " + Math.max(0, finished - request.started_at).toFixed(2) + " s");
    }
    if (input) lines.push("Input:\n" + String(input));
    lines.push(
      "Options: " + number(request.max_tokens) + " max tokens"
        + " - temperature " + number(request.temperature)
        + " - top-p " + number(request.top_p)
        + " - priority " + number(request.priority)
    );
    if (request.reasoning_budget_tokens !== null && request.reasoning_budget_tokens !== undefined) {
      lines.push("Thinking budget: " + number(request.reasoning_budget_tokens) + " tokens");
    }
    if (request.result?.finish_reason) lines.push("Finish reason: " + String(request.result.finish_reason));
    if (request.result && typeof request.result.text === "string" && !request.result.text.trim()) {
      const hasReasoning = typeof request.result.reasoning_text === "string" && request.result.reasoning_text.trim();
      lines.push("Outcome: incomplete - " + (hasReasoning
        ? "reasoning ended without a final answer"
        : "no final answer text was produced"));
    }
    if (request.result && (
      request.result.prompt_tokens !== null && request.result.prompt_tokens !== undefined
      || request.result.completion_tokens !== null && request.result.completion_tokens !== undefined
    )) {
      lines.push("Usage: " + (request.result.prompt_tokens == null ? "unavailable" : number(request.result.prompt_tokens))
        + " prompt - " + (request.result.completion_tokens == null
          ? "unavailable" : number(request.result.completion_tokens)) + " generated tokens");
    }
    if (request.result?.context_diagnostics) {
      lines.push("Context diagnostics:\n" + JSON.stringify(request.result.context_diagnostics, null, 2));
    }
    if (request.result?.reasoning_text) lines.push("Thinking:\n" + String(request.result.reasoning_text));
    if (request.result?.text) lines.push("Output:\n" + String(request.result.text));
    if (request.error) lines.push("Error: " + request.error);
    if (request.cleanup_error) lines.push("Cleanup error: " + request.cleanup_error);
    if (request.phase_updated_at) lines.push("Last phase update: " + formatTimestamp(request.phase_updated_at));
    if (request.finished_at) lines.push("Finished: " + formatTimestamp(request.finished_at));
    return lines.join("\n\n");
  }

  function renderRequests(requests, listId = "requests-list", countId = "queue-pill") {
    const list = byId(listId);
    const selection = window.getSelection?.();
    if (
      selection && !selection.isCollapsed
      && (list.contains(selection.anchorNode) || list.contains(selection.focusNode))
    ) return;
    list.replaceChildren();
    byId(countId).textContent = listId === "requests-list" && requests.length < requestTotal
      ? requests.length + " shown · " + requestTotal + " total"
      : requests.length + (requests.length === 1 ? " request" : " requests");
    if (!requests.length) {
      addText(list, "p", "No requests yet.", "empty");
      return;
    }
    const attemptsByTurn = new Map();
    for (const request of requests) {
      if (!request.conversation_message_id) continue;
      const key = String(request.conversation_message_id);
      if (!attemptsByTurn.has(key)) attemptsByTurn.set(key, []);
      attemptsByTurn.get(key).push(request);
    }
    const attemptLabels = new Map();
    for (const attempts of attemptsByTurn.values()) {
      attempts.sort((left, right) =>
        (Number(left.created_at) || 0) - (Number(right.created_at) || 0)
        || (Number(left.request_id) || 0) - (Number(right.request_id) || 0)
      );
      attempts.forEach((request, index) => {
        attemptLabels.set(String(request.request_id), "Attempt " + (index + 1) + " of " + attempts.length);
      });
    }
    for (const request of requests) {
      const requestId = String(request.request_id);
      const item = addText(list, "article", "", "request-item");
      item.dataset.requestId = requestId;
      const header = addText(item, "div", "", "request-header");
      const info = addText(header, "div", "", "request-info");
      addText(info, "strong", "#" + request.request_id + " · " + (request.model_name || "model"));
      const copyButton = window.betterVRAMdMessageActions?.createCopyButton(
        () => requestCopyText(request, attemptLabels.get(requestId) || ""),
        {
          onCopied: () => notice("Request details copied."),
          onError: () => notice("Could not copy request details. Check browser clipboard permissions."),
        },
        "Copy request details"
      );
      if (copyButton) header.appendChild(copyButton);
      addText(info, "span", String(request.status || "unknown"), "request-status " + String(request.status || "unknown"));
      const phase = request.status === "failed" ? request.failure_phase : request.phase;
      if (phase) addText(info, "small", "Phase: " + String(phase).replaceAll("_", " "));
      addText(info, "small", "Submitted " + formatTimestamp(request.created_at));
      const attemptLabel = attemptLabels.get(requestId);
      if (attemptLabel) addText(info, "small", attemptLabel + " · same conversation turn");
      if (request.started_at) {
        const finished = request.finished_at || Date.now() / 1000;
        const elapsed = Math.max(0, finished - request.started_at);
        addText(info, "small", "Runtime " + elapsed.toFixed(2) + " s");
      }
      if (["queued", "running"].includes(request.status)) {
        const cancel = actionButton("Cancel", "cancel", String(request.request_id), "danger");
        cancel.title = request.status === "running"
          ? "Request cooperative cancellation of this running request."
          : "Cancel this request before it starts.";
        header.appendChild(cancel);
      } else if (["completed", "failed", "cancelled"].includes(request.status)) {
        if (window.buildConversationFromRequest(request)) {
          header.appendChild(actionButton("Continue", "continue", String(request.request_id), "secondary"));
        }
        header.appendChild(actionButton("Retry", "retry", String(request.request_id), "secondary"));
      }

      const details = addText(item, "details", "", "request-details");
      details.open = selectedRequestDetails.get(listId) === requestId;
      addText(details, "summary", "Request details");
      const detailBody = addText(details, "div", "", "request-detail-body");
      const input = request.prompt || (Array.isArray(request.messages)
        ? [...request.messages].reverse().find((message) => Array.isArray(message) && message[0] === "user")?.[1]
        : "");
      if (input) addText(detailBody, "p", "Input: " + String(input).slice(0, 320));
      addText(detailBody, "p", "Options: " + number(request.max_tokens) + " max tokens · temperature " + number(request.temperature) + " · top-p " + number(request.top_p) + " · priority " + number(request.priority));
      if (request.reasoning_budget_tokens !== null && request.reasoning_budget_tokens !== undefined) {
        addText(detailBody, "p", "Thinking budget: " + number(request.reasoning_budget_tokens) + " tokens");
      }
      if (request.result?.finish_reason) {
        addText(detailBody, "p", "Finish reason: " + String(request.result.finish_reason));
      }
      if (
        request.result
        && typeof request.result.text === "string"
        && !request.result.text.trim()
      ) {
        const hasReasoning = typeof request.result.reasoning_text === "string"
          && request.result.reasoning_text.trim();
        addText(
          detailBody,
          "p",
          hasReasoning
            ? "Outcome: incomplete · reasoning ended without a final answer"
            : "Outcome: incomplete · no final answer text was produced",
          "muted"
        );
      }
      if (
        request.result
        && (request.result.prompt_tokens !== null && request.result.prompt_tokens !== undefined
          || request.result.completion_tokens !== null && request.result.completion_tokens !== undefined)
      ) {
        const promptUsage = request.result.prompt_tokens == null
          ? "unavailable" : number(request.result.prompt_tokens);
        const completionUsage = request.result.completion_tokens == null
          ? "unavailable" : number(request.result.completion_tokens);
        addText(
          detailBody,
          "p",
          "Usage: " + promptUsage + " prompt · "
            + completionUsage + " generated tokens"
        );
      }
      const contextDiagnostics = request.result?.context_diagnostics;
      if (contextDiagnostics && typeof contextDiagnostics === "object") {
        const outcome = ({
          accepted: "accepted",
          rejected: "rejected",
          not_completed: "not completed",
        })[contextDiagnostics.outcome] || "unknown";
        addText(
          detailBody,
          "p",
          "Context Management: " + outcome
            + " · " + number(contextDiagnostics.stage_count) + " stage(s)"
            + " · " + number(contextDiagnostics.revision_count) + " revision(s)"
        );
        addText(
          detailBody,
          "p",
          "Compaction: " + number(contextDiagnostics.compacted_turn_count)
            + " historical turn(s) · "
            + number(contextDiagnostics.compacted_message_count)
            + " canonical message(s) omitted from this request"
        );
        addText(
          detailBody,
          "p",
          "Policy: " + String(contextDiagnostics.history_retention || "unknown").replaceAll("_", " ")
            + " · " + number(contextDiagnostics.safety_margin_percent) + "% safety margin"
            + (
              contextDiagnostics.history_retention === "protect_recent"
                ? " · " + number(contextDiagnostics.protected_recent_turns) + " recent turn(s) protected"
                : ""
            )
        );
        const lastStage = contextDiagnostics.last_stage;
        if (lastStage && typeof lastStage === "object") {
          addText(
            detailBody,
            "p",
            "Last stage: " + number(lastStage.model_position_count)
              + " model positions · " + number(lastStage.usable_input_budget)
              + " usable · " + number(lastStage.slot_context_capacity)
              + " capacity · " + number(lastStage.output_token_limit) + " output reserve"
          );
          addText(
            detailBody,
            "small",
            "Accounting: " + String(lastStage.modality || "unknown")
              + " · " + number(lastStage.server_token_count) + " server tokens"
              + (lastStage.media_position_count == null
                ? "" : " · " + number(lastStage.media_position_count) + " media positions")
              + (lastStage.mtmd_used ? " · MTMD path used" : "")
              + " · " + number(lastStage.safety_margin_tokens) + " safety-margin positions"
          );
        }
        if (contextDiagnostics.error_code) {
          addText(detailBody, "p", "Context error: " + String(contextDiagnostics.error_code), "request-error");
        }
      }
      if (request.result?.reasoning_text) {
        addText(detailBody, "p", "Thinking: " + String(request.result.reasoning_text).slice(0, 420), "muted");
      }
      if (request.result?.text) addText(detailBody, "p", "Output: " + String(request.result.text).slice(0, 420));
      if (request.error) addText(detailBody, "p", "Error: " + request.error, "request-error");
      if (request.cleanup_error) addText(detailBody, "p", "Cleanup error: " + request.cleanup_error, "request-error");
      if (request.phase_updated_at) addText(detailBody, "small", "Last phase update " + formatTimestamp(request.phase_updated_at));
      if (request.finished_at) addText(detailBody, "small", "Finished " + formatTimestamp(request.finished_at));
    }
  }

  function renderQueueDrawer(requests, queue) {
    const latestAttemptByTurn = new Map();
    for (const request of requests) {
      if (!request.conversation_message_id) continue;
      const key = String(request.conversation_message_id);
      const previous = latestAttemptByTurn.get(key);
      if (
        !previous
        || (Number(request.created_at) || 0) > (Number(previous.created_at) || 0)
        || (
          (Number(request.created_at) || 0) === (Number(previous.created_at) || 0)
          && (Number(request.request_id) || 0) > (Number(previous.request_id) || 0)
        )
      ) latestAttemptByTurn.set(key, request);
    }
    const latestAttempts = requests.filter((request) =>
      !request.conversation_message_id
      || latestAttemptByTurn.get(String(request.conversation_message_id)) === request
    );
    const active = latestAttempts.filter((request) =>
      request.status === "queued" || request.status === "running"
    );
    const recent = latestAttempts.filter((request) =>
      !["queued", "running"].includes(request.status)
    );
    const visible = active.concat(recent.slice(0, Math.max(0, 10 - active.length)));
    byId("queue-drawer-summary").textContent =
      number(queue.running) + " running · " + number(queue.queued) + " queued";
    renderRequests(visible, "queue-drawer-list", "queue-drawer-count");
  }

  let settingsReturnFocus = null;

  function setSettingsFeedback(message, state = "success") {
    const feedback = byId("settings-save-feedback");
    feedback.textContent = message || "";
    feedback.dataset.state = state;
    feedback.hidden = !message;
  }

  function selectSettingsCategory(selectedId) {
    const selected = ["settings-resources", "settings-inference", "settings-advanced", "settings-api"].includes(selectedId)
      ? selectedId : "settings-resources";
    document.querySelectorAll(".settings-modal-content [data-settings-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.settingsPanel !== selected;
    });
    byId("config-panel").hidden = !["settings-resources", "settings-inference"].includes(selected);
    const advancedMenu = byId("settings-advanced-submenu");
    if (advancedMenu) advancedMenu.hidden = selected !== "settings-advanced";
    if (selected === "settings-advanced" && configFieldInventory && !selectedAdvancedConfigGroup) {
      renderAdvancedConfig(advancedConfigValues, configFieldInventory);
    }
  }

  function openSettingsModal() {
    settingsReturnFocus = document.activeElement;
    closeChatConfigDrawer({restoreFocus:false});
    closeMonitoringDrawer({restoreFocus:false});
    closeQueueDrawer({restoreFocus:false});
    byId("view-settings").hidden = false;
    const categories = [...document.querySelectorAll("[data-settings-anchor]")];
    const activeCategory = categories.find((button) => button.classList.contains("is-active")) || categories[0];
    categories.forEach((button) => {
      const active = button === activeCategory;
      button.classList.toggle("is-active", active);
      if (active) button.setAttribute("aria-current", "location");
      else button.removeAttribute("aria-current");
    });
    selectSettingsCategory(activeCategory?.dataset.settingsAnchor || categories[0]?.dataset.settingsAnchor);
    byId("settings-close").focus();
  }

  function closeSettingsModal() {
    byId("view-settings").hidden = true;
    const returnTarget = settingsReturnFocus;
    settingsReturnFocus = null;
    if (returnTarget?.isConnected && typeof returnTarget.focus === "function") returnTarget.focus();
    else byId("settings-open").focus();
  }

  function selectChatConfigTab(name, moveFocus = false) {
    const selected = ["chat", "model", "tools", "advanced"].includes(name) ? name : "chat";
    document.querySelectorAll("[data-chat-config-tab]").forEach((button) => {
      const active = button.dataset.chatConfigTab === selected;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", String(active));
      button.tabIndex = active ? 0 : -1;
      if (active && moveFocus) button.focus();
    });
    document.querySelectorAll("[data-chat-config-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.chatConfigPanel !== selected;
    });
  }

  function openChatConfigDrawer() {
    closeMonitoringDrawer({restoreFocus:false});
    closeQueueDrawer({restoreFocus:false});
    byId("chat-config-drawer").hidden = false;
    byId("chat-config-backdrop").hidden = false;
    byId("chat-config-open").setAttribute("aria-expanded","true");
    byId("chat-config-close").focus();
  }

  function closeChatConfigDrawer({restoreFocus=true} = {}) {
    byId("chat-config-drawer").hidden = true;
    byId("chat-config-backdrop").hidden = true;
    byId("chat-config-open").setAttribute("aria-expanded","false");
    if (restoreFocus) byId("chat-config-open").focus();
  }

  function openMonitoringDrawer() {
    closeQueueDrawer({ restoreFocus: false });
    closeChatConfigDrawer({restoreFocus:false});
    byId("monitoring-drawer").hidden = false;
    byId("monitoring-backdrop").hidden = false;
    byId("topbar-monitor").setAttribute("aria-expanded", "true");
    byId("monitoring-close").focus();
    renderMonitoringDrawer();
    refresh(false, true);
  }

  function closeMonitoringDrawer({ restoreFocus = true } = {}) {
    byId("monitoring-drawer").hidden = true;
    byId("monitoring-backdrop").hidden = true;
    byId("topbar-monitor").setAttribute("aria-expanded", "false");
    if (restoreFocus) byId("topbar-monitor").focus();
  }

  function renderMonitoringDrawer() {
    const status = latestStatus || {};
    const resources = latestResources || {};
    const queue = latestQueue || {};
    const system = resources.system || {};
    const gpu = resources.gpu || {};
    const hasMetric = (value) => value !== null && value !== undefined && Number.isFinite(Number(value));
    const fmt = (value) => hasMetric(value) ? mb(value) : "—";
    const pct = (used, total) => hasMetric(used) && hasMetric(total) && Number(total) > 0
      ? (100 * Number(used) / Number(total)).toFixed(1) + "% used" : "Unavailable";
    byId("drawer-ram-value").textContent = system.total_ram_mb > 0
      ? fmt(system.used_ram_mb) + " / " + fmt(system.total_ram_mb) : "Unavailable";
    byId("drawer-ram-detail").textContent = pct(system.used_ram_mb, system.total_ram_mb);
    byId("drawer-vram-value").textContent = gpu.total_vram_mb > 0
      ? fmt(gpu.used_vram_mb) + " / " + fmt(gpu.total_vram_mb) : "Unavailable";
    byId("drawer-vram-detail").textContent = pct(gpu.used_vram_mb, gpu.total_vram_mb)
      + (gpu.device_name ? " · " + gpu.device_name : "");
    byId("drawer-running-count").textContent = number(queue.running);
    byId("drawer-queued-count").textContent = number(queue.queued);
    const workers = status.workers && typeof status.workers === "object" ? Object.values(status.workers) : [];
    const retained = number(status.retained_models ?? workers.length);
    const awake = workers.filter((worker) => worker.running && !worker.sleeping).length;
    const sleeping = workers.filter((worker) => worker.running && worker.sleeping).length;
    byId("drawer-worker-state").textContent = status.worker_cleanup_required
      ? "Cleanup required" : status.worker_running
        ? String(status.model_state || "Worker running").replaceAll("_", " ")
        : retained ? "Workers retained" : "No active workers";
    byId("drawer-worker-detail").textContent = retained + " retained · " + awake + " awake · " + sleeping + " sleeping"
      + (workers.some((worker) => worker.quarantined) ? " · quarantined worker present" : "");
    const awakeModel = getAwakeModelName(status);
    byId("drawer-active-model").textContent = "Active model: " + (awakeModel || "No model awake");
    const rows = Array.isArray(requestRows) ? requestRows : [];
    const active = rows.filter((request) => ["queued", "running"].includes(request.status)).length;
    byId("drawer-request-summary").textContent = active
      ? active + " active request" + (active === 1 ? "" : "s") + " · " + rows.length + " loaded"
      : rows.length ? "No active requests · " + rows.length + " recent" : "No request activity.";
    byId("monitoring-drawer-updated").textContent = resourcesUpdatedAt
      ? "Updated " + new Date(resourcesUpdatedAt).toLocaleTimeString() : "Waiting for telemetry…";
  }

  function openQueueDrawer() {
    closeMonitoringDrawer({ restoreFocus: false });
    closeChatConfigDrawer({restoreFocus:false});
    const drawer = byId("queue-drawer");
    drawer.hidden = false;
    byId("queue-backdrop").hidden = false;
    byId("queue-toggle").setAttribute("aria-expanded", "true");
    byId("queue-close").focus();
  }

  function closeQueueDrawer({ restoreFocus = true } = {}) {
    byId("queue-drawer").hidden = true;
    byId("queue-backdrop").hidden = true;
    byId("queue-toggle").setAttribute("aria-expanded", "false");
    if (restoreFocus) byId("queue-toggle").focus();
  }

  function renderOperationActivity(operations = operationFeedback.listOperations()) {
    const list = byId("activity-list");
    const activeCount = operations.filter((item) => item.active).length;
    const completedCount = operations.length - activeCount;
    byId("activity-clear").disabled = completedCount === 0;
    const count = byId("activity-count");
    count.textContent = String(activeCount);
    count.hidden = activeCount === 0;
    byId("topbar-activity").title = activeCount
      ? "Open activity: " + activeCount + " operation(s) running"
      : "Open recent operation activity";
    byId("activity-summary").textContent = activeCount
      ? activeCount + " running · " + completedCount + " completed"
      : completedCount + " completed in this session";
    byId("activity-entry-count").textContent = operations.length + " item" + (operations.length === 1 ? "" : "s");
    list.replaceChildren();
    if (!operations.length) {
      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "No operations yet.";
      list.append(empty);
      return;
    }

    for (const operation of operations) {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "activity-item";
      item.dataset.operationId = String(operation.id);
      const heading = document.createElement("span");
      heading.className = "activity-item-heading";
      const title = document.createElement("strong");
      title.textContent = operation.title;
      const state = document.createElement("span");
      state.className = "activity-item-state " + (
        operation.active ? "is-running" : operation.error ? "is-error" : "is-complete"
      );
      state.textContent = operation.active ? "Running" : operation.error ? "Failed" : "Completed";
      heading.append(title, state);
      const message = document.createElement("span");
      message.className = "activity-item-message";
      message.textContent = operation.message;
      item.append(heading, message);
      if (operation.active && Number.isFinite(operation.percentage)) {
        const progressRow = document.createElement("span");
        progressRow.className = "activity-item-progress";
        const progress = document.createElement("progress");
        progress.max = 100;
        progress.value = Math.max(0, Math.min(100, operation.percentage));
        const percentage = document.createElement("span");
        percentage.textContent = Math.round(progress.value) + "%";
        progressRow.append(progress, percentage);
        item.append(progressRow);
      }
      item.addEventListener("click", () => {
        closeActivityDrawer({restoreFocus: false});
        operationFeedback.showOperation(operation.id);
      });
      list.append(item);
    }
  }

  function openActivityDrawer() {
    closeQueueDrawer({restoreFocus: false});
    closeMonitoringDrawer({restoreFocus: false});
    closeChatConfigDrawer({restoreFocus: false});
    renderOperationActivity();
    byId("activity-drawer").hidden = false;
    byId("activity-backdrop").hidden = false;
    byId("topbar-activity").setAttribute("aria-expanded", "true");
    byId("activity-close").focus();
  }

  function closeActivityDrawer({ restoreFocus = true } = {}) {
    byId("activity-drawer").hidden = true;
    byId("activity-backdrop").hidden = true;
    byId("topbar-activity").setAttribute("aria-expanded", "false");
    if (restoreFocus) byId("topbar-activity").focus();
  }

  async function streamRetriedAssistantAttempt(button, requestId) {
    const sourceNode = button.closest(".chat-message.assistant");
    const sourceUserMessageId = sourceNode?.dataset.sourceUserMessageId
      || "request-" + String(requestId);
    const sourceUser = chatHistory.find((message) =>
      message.role === "user" && String(message.messageId) === String(sourceUserMessageId)
    );
    const conversationId = activeConversationId;
    if (!sourceNode || !/^\d+$/.test(String(requestId)) || !conversationId) {
      notice("Could not identify the saved answer attempt for regeneration.");
      return;
    }
    // The scheduler request ID is authoritative. Prompt-message metadata is
    // useful for grouping attempts, but older/live DOM nodes may not have it.
    // The retry endpoint resolves the original prompt from the saved request.
    const clientMessageId = sourceUser?.clientMessageId || "retry-" + String(requestId);
    if (sourceUser && !sourceUser.clientMessageId) {
      sourceUser.clientMessageId = clientMessageId;
    }
    const sourceUserNode = [...byId("chat-messages").querySelectorAll(".chat-message.user")]
      .find((node) => node.dataset.messageId === String(sourceUserMessageId));
    if (sourceUserNode && !sourceUserNode.dataset.clientMessageId) {
      sourceUserNode.dataset.clientMessageId = clientMessageId;
    }
    button.disabled = true;
    const area = byId("chat-messages");
    let attemptFrame = sourceNode.closest(".chat-attempt-frame");
    if (!attemptFrame) {
      attemptFrame = document.createElement("div");
      attemptFrame.className = "chat-message assistant chat-attempt-frame";
      attemptFrame.dataset.sourceUserMessageId = sourceUserMessageId;
      sourceNode.before(attemptFrame);
      sourceNode.classList.add("chat-attempt-panel");
      attemptFrame.appendChild(sourceNode);
    }
    const assistantNodes = appendMessage("assistant", "", "", null, {
      sourceUserMessageId,
    });
    assistantNodes.node.classList.add("chat-attempt-panel");
    attemptFrame.appendChild(assistantNodes.node);
    renderAssistantAttemptSelectors(area);
    scrollChatToLatest(area);

    const streamedMarkdownRenderer = window.betterVRAMdMarkdownRenderer
      ? window.betterVRAMdMarkdownRenderer.createStreamRenderer(assistantNodes.markdownNode)
      : null;
    const controller = typeof AbortController !== "undefined"
      ? new AbortController() : null;
    const startedAt = window.performance?.now?.() ?? Date.now();
    const request = {
      localId: ++activeChatRequestSequence,
      requestId: null,
      controller,
      conversationId,
      clientMessageId,
      assistantNodes,
      streamedAnswer: "",
      streamedThinking: "",
      admitted: false,
      status: "submitting",
      started: false,
      startedAt,
    };
    request.statusNode = addText(
      assistantNodes.footer, "small", "Submitting retry…", "chat-request-status"
    );
    request.cancelButton = controller
      ? addText(assistantNodes.footer, "button", "Cancel", "chat-message-action")
      : null;
    if (request.cancelButton) {
      request.cancelButton.type = "button";
      request.cancelButton.addEventListener("click", () => cancelChatRequest(request));
    }
    activeChatRequests.set(request.localId, request);
    updateChatRequestActivity();

    let succeeded = false;
    let waitForCancellationPersistence = false;
    try {
      const retryPayload = {
        model: byId("chat-model").value,
        ...currentChatGenerationOptions(),
      };
      const selectedRetryModel = retryPayload.model;
      if (!selectedRetryModel) {
        throw new Error("Select a Chat model before regenerating this answer.");
      }
      const retryThinkingToggle = byId("chat-thinking");
      if (retryThinkingToggle && !retryThinkingToggle.disabled) {
        retryPayload.thinking = retryThinkingToggle.checked;
      }
      const completion = await streamChatCompletion(
        retryPayload,
        controller?.signal,
        (token) => {
          request.streamedAnswer += token;
          request.started = true;
          if (request.status !== "cancelling") updateChatRequestStatus(request, "running");
          if (streamedMarkdownRenderer) streamedMarkdownRenderer.update(request.streamedAnswer);
          else assistantNodes.markdownNode.textContent = request.streamedAnswer;
          assistantNodes.setCopyText(request.streamedAnswer);
          if (activeConversationId === conversationId && assistantNodes.node.isConnected) {
            scrollChatRequestIntoView(area, assistantNodes.node, request.requestId);
          }
        },
        (channel, token) => {
          if (channel === "tool_activity") {
            if (activeConversationId === conversationId) {
              renderLiveToolActivity(byId("chat-messages"), token, assistantNodes.node, conversationId);
            }
            return;
          }
          if (channel === "request_started") {
            request.requestId = String(token);
            request.started = true;
            assistantNodes.setIdentity(null, request.requestId);
            updateChatRequestStatus(request, "preparing");
            void refreshTopbar();
            return;
          }
          if (channel === "progress") {
            const stage = typeof token?.stage === "string" ? token.stage : "";
            const message = typeof token?.message === "string" ? token.message : "";
          request.progressStage = stage;
            const status = ["generating", "cleaning_up", "sleeping"].includes(stage)
              ? "running" : "preparing";
            if (request.status !== "cancelling") {
              updateChatRequestStatus(request, status, message || undefined);
            }
            void refreshTopbar();
            return;
          }
          if (channel !== "thinking") return;
          request.started = true;
          request.streamedThinking += token;
          if (request.status !== "cancelling") updateChatRequestStatus(request, "running");
          if (assistantNodes.thinkingNode) {
            assistantNodes.thinkingNode.textContent = request.streamedThinking;
            assistantNodes.thinkingNode.parentElement.hidden = !request.streamedThinking;
            assistantNodes.thinkingNode.parentElement.open = true;
          }
          if (activeConversationId === conversationId && assistantNodes.node.isConnected) {
            scrollChatRequestIntoView(area, assistantNodes.node, request.requestId);
          }
        },
        (submittedRequestId) => {
          request.requestId = String(submittedRequestId);
          request.admitted = true;
          assistantNodes.setIdentity(null, request.requestId);
          updateChatRequestStatus(request, "queued");
          void refreshTopbar();
        },
        "/v1/requests/" + encodeURIComponent(requestId) + "/retry/stream",
      );
      const elapsedSeconds = Math.max(
        0,
        ((window.performance?.now?.() ?? Date.now()) - startedAt) / 1000,
      );
      const incomplete = completion?.choices?.[0]?.delta?.incomplete === true;
      if (incomplete) {
        const message = request.streamedThinking
          ? "The model ended after Thinking without a final answer. This turn is incomplete."
          : "The model ended without a final answer. This turn is incomplete.";
        if (streamedMarkdownRenderer) streamedMarkdownRenderer.flush(message);
        else assistantNodes.markdownNode.textContent = message;
        if (assistantNodes.thinkingNode && request.streamedThinking) {
          assistantNodes.thinkingNode.parentElement.open = true;
        }
        updateChatRequestStatus(request, "incomplete", "Incomplete");
      } else {
        if (streamedMarkdownRenderer) streamedMarkdownRenderer.flush(request.streamedAnswer);
        if (assistantNodes.thinkingNode && request.streamedThinking) {
          assistantNodes.thinkingNode.parentElement.open = false;
        }
        assistantNodes.setCompletionStats({
          elapsedSeconds: completion?.elapsed_seconds ?? elapsedSeconds,
          usage: completion?.usage,
          timings: completion?.timings,
        });
        updateChatRequestStatus(request, "completed", "Completed");
      }
      succeeded = true;
    } catch (error) {
      const cancelled = Boolean(controller?.signal.aborted);
      waitForCancellationPersistence = cancelled && Boolean(request.requestId);
      const interruption = cancelled ? "Generation cancelled." : "Retry failed: " + formatError(error);
      const visibleText = request.streamedAnswer
        ? request.streamedAnswer + "\n\n[" + interruption + "]"
        : interruption;
      if (streamedMarkdownRenderer) streamedMarkdownRenderer.flush(visibleText);
      else assistantNodes.markdownNode.textContent = visibleText;
      if (assistantNodes.thinkingNode && request.streamedThinking) {
        assistantNodes.thinkingNode.textContent = request.streamedThinking + "\n\n[Thinking interrupted]";
        assistantNodes.thinkingNode.parentElement.hidden = false;
      }
      updateChatRequestStatus(request, cancelled ? "cancelled" : "failed", cancelled ? "Cancelled" : "Failed");
      if (!cancelled) notice("Could not complete the answer retry: " + formatError(error));
    } finally {
      activeChatRequests.delete(request.localId);
      updateChatRequestActivity();
      button.disabled = false;
      if (waitForCancellationPersistence) {
        await monitorRetriedConversationRequest(request.requestId, conversationId, true);
      } else if (activeConversationId === conversationId) {
        try {
          // Keep a pre-admission failure visible in the live attempt panel.
          // Reloading the transcript here would immediately erase the error
          // before the user has a chance to read it.
          if (succeeded || request.requestId) {
            await loadSavedConversation(conversationId, false, "replace");
          }
          await refreshConversationHistory();
        } catch (error) {
          notice((succeeded ? "Answer attempt finished" : "Answer attempt stopped")
            + ", but the conversation could not be refreshed: " + formatError(error));
        }
      }
      await refreshTopbar();
    }
  }

  async function monitorRetriedConversationRequest(requestId, conversationId, refreshOpenChat) {
    // The queue drawer still uses the JSON retry endpoint. Poll its attempt
    // and refresh the saved transcript when the user is viewing that turn.
    for (let attempt = 0; attempt < 600; attempt += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, 1000));
      let request;
      try {
        request = await api("/v1/requests/" + encodeURIComponent(requestId));
      } catch {
        continue;
      }
      if (!["completed", "failed", "cancelled"].includes(request.status)) continue;
      await refreshTopbar();
      if (refreshOpenChat && activeConversationId === conversationId) {
        await loadSavedConversation(conversationId, false, "replace");
        await refreshConversationHistory();
      }
      return;
    }
  }

  function bindRequestList(listId) {
    const list = byId(listId);
    list.addEventListener("click", (event) => {
      const summary = event.target.closest(".request-details > summary");
      if (!summary) return;
      const details = summary.parentElement;
      const item = details.closest(".request-item");
      const requestId = item?.dataset.requestId;
      if (!requestId) return;

      if (details.open) {
        selectedRequestDetails.delete(listId);
      } else {
        selectedRequestDetails.set(listId, requestId);
        list.querySelectorAll(".request-details[open]").forEach((other) => {
          if (other !== details) other.open = false;
        });
      }
    });

    list.addEventListener("click", async (event) => {
      const button = event.target.closest("button[data-action]");
      if (!button) return;
      const action = button.dataset.action;
      if (!["cancel", "retry", "continue"].includes(action)) return;
      button.disabled = true;
      try {
        const requestId = encodeURIComponent(button.dataset.name);
        if (action === "continue") {
          const request = await api("/v1/requests/" + requestId);
          if (request.conversation_id) {
            await loadSavedConversation(request.conversation_id);
          } else {
            restoreConversation(request);
          }
          closeQueueDrawer({ restoreFocus: false });
          return;
        }
        const result = await api("/v1/requests/" + requestId + "/" + action, {
          method: "POST",
          body: "{}",
        });
        await refresh();
        if (action === "retry") {
          notice("Request #" + button.dataset.name + " re-enqueued as #" + result.data.request_id + ".");
          if (result.conversation_id) {
            void monitorRetriedConversationRequest(
              result.data.request_id,
              result.conversation_id,
              activeConversationId === result.conversation_id
            );
          }
        }
      } catch (error) { notice(error); }
      finally { button.disabled = false; }
    });
  }

  function createAdvancedConfigEditor(field, config) {
    const runtimeValue = config[field.name];
    const raw = field.persisted ? field.persisted_value : runtimeValue;
    const constraints = field.constraints || {};
    let control;

    if (field.name === "gpu_offload") {
      control = document.createElement("input");
      control.type = "text";
      control.value = raw === undefined || raw === null ? "auto" : String(raw);
      control.placeholder = "auto, off, max, or 0–1";
      control.setAttribute("aria-label", field.label);
    } else if (Array.isArray(constraints.enum) && constraints.enum.length) {
      control = document.createElement("select");
      for (const optionValue of constraints.enum) {
        const option = document.createElement("option");
        option.value = String(optionValue);
        option.textContent = String(optionValue);
        control.append(option);
      }
      control.value = raw === undefined || raw === null ? "" : String(raw);
    } else if (typeof raw === "boolean") {
      control = document.createElement("input");
      control.type = "checkbox";
      control.checked = raw;
      control.setAttribute("aria-label", field.label);
    } else if (typeof raw === "number") {
      control = document.createElement("input");
      control.type = "number";
      control.value = String(raw);
      control.step = Number.isInteger(raw) ? "1" : "any";
      if (constraints.minimum !== undefined) control.min = String(constraints.minimum);
      if (constraints.maximum !== undefined) control.max = String(constraints.maximum);
      if (constraints.exclusiveMinimum !== undefined) control.min = String(constraints.exclusiveMinimum);
      if (constraints.exclusiveMaximum !== undefined) control.max = String(constraints.exclusiveMaximum);
      control.setAttribute("aria-label", field.label);
    } else if (Array.isArray(raw)) {
      control = document.createElement("textarea");
      control.rows = 2;
      control.value = JSON.stringify(raw);
      control.setAttribute("aria-label", field.label + " (JSON array)");
    } else {
      control = document.createElement("input");
      control.type = "text";
      control.value = raw === undefined || raw === null ? "" : String(raw);
      control.placeholder = raw === null || String(field.type || "").includes("None")
        ? "Blank = not configured" : field.label;
      control.setAttribute("aria-label", field.label);
    }

    if (constraints.minLength !== undefined) control.minLength = constraints.minLength;
    if (constraints.maxLength !== undefined) control.maxLength = constraints.maxLength;
    if (constraints.pattern && control.type === "text") control.pattern = constraints.pattern;
    control.className = "config-advanced-editor";
    return control;
  }

  function readAdvancedConfigEditor(field, control, config) {
    const raw = field.persisted ? field.persisted_value : config[field.name];
    if (field.name === "gpu_offload") {
      const value = control.value.trim();
      if (!value) throw new Error("Enter auto, off, max, or a ratio from 0 to 1.");
      return value;
    }
    if (control.type === "checkbox") return control.checked;
    if (control.tagName === "SELECT") return control.value;
    if (control.type === "number") {
      if (!control.value.trim()) throw new Error("A numeric value is required.");
      const value = Number(control.value);
      if (!Number.isFinite(value)) throw new Error("Enter a finite number.");
      if (String(field.type || "").includes("int") && !Number.isInteger(value)) {
        throw new Error("This setting requires a whole number.");
      }
      return value;
    }
    if (control.tagName === "TEXTAREA") {
      let value;
      try { value = JSON.parse(control.value); }
      catch { throw new Error("Enter a valid JSON array."); }
      if (!Array.isArray(value)) throw new Error("This setting requires a JSON array.");
      return value;
    }
    const value = control.value;
    if (!value.trim() && (raw === null || String(field.type || "").includes("None"))) return null;
    return value;
  }

  function renderAdvancedConfig(config, inventory, requestedGroup = selectedAdvancedConfigGroup) {
    const container = byId("config-advanced-list");
    const submenu = byId("settings-advanced-submenu");
    advancedConfigValues = config || {};
    container.replaceChildren();
    submenu.replaceChildren();
    // Advanced is a specialist destination, not a second copy of the full
    // configuration inventory. Everyday GPU, memory, inference and API fields
    // are presented in their dedicated Settings categories.
    const advancedGroups = new Set([
      "Application",
      "Paths and storage",
      "Context Management",
      "Worker lifecycle",
      "Scheduler and queue",
      "Model registry",
      "Plugins",
      "Logging",
    ]);
    const advancedInventory = (inventory || []).filter((field) =>
      field.disposition !== "internal" && advancedGroups.has(field.group)
    );
    if (!advancedInventory.length) {
      addText(container, "p", "No specialist configuration options are available.", "muted compact");
      return;
    }
    if (configFieldInventoryUnavailable) {
      addText(
        container,
        "p",
        "The advanced configuration inventory is unavailable. The regular Settings controls remain usable; reload the page to retry the inventory.",
        "muted compact"
      );
      return;
    }
    const groups = new Map();
    for (const field of advancedInventory) {
      if (!groups.has(field.group)) groups.set(field.group, []);
      groups.get(field.group).push(field);
    }
    for (const [groupName, fields] of groups) {
      const item = addText(submenu, "button", "", "settings-advanced-subitem");
      item.type = "button";
      item.dataset.settingsGroup = groupName;
      item.classList.toggle("is-active", groupName === requestedGroup);
      addText(item, "span", groupName);
      addText(item, "small", String(fields.length));
    }
    selectedAdvancedConfigGroup = groups.has(requestedGroup)
      ? requestedGroup : groups.keys().next().value || "";
    submenu.querySelectorAll("[data-settings-group]").forEach((item) => {
      const active = item.dataset.settingsGroup === selectedAdvancedConfigGroup;
      item.classList.toggle("is-active", active);
      if (active) item.setAttribute("aria-current", "location");
      else item.removeAttribute("aria-current");
    });
    const fields = groups.get(selectedAdvancedConfigGroup) || [];
    if (selectedAdvancedConfigGroup) {
      const section = addText(container, "div", "", "config-advanced-group");
      section.dataset.configGroup = selectedAdvancedConfigGroup;
      addText(section, "h3", selectedAdvancedConfigGroup, "config-advanced-group-heading");
      const groupContent = addText(section, "div", "", "config-advanced-group-content");
      for (const field of fields) {
        const row = addText(groupContent, "div", "", "config-advanced-row");
        row.dataset.configField = field.name;
        const copy = addText(row, "div", "", "setting-copy");
        addText(copy, "strong", field.label);
        addText(copy, "small", field.description);
        const defaultValue = field.default === undefined
          ? "not declared" : JSON.stringify(field.default);
        const constraints = Object.entries(field.constraints || {})
          .map(([key, value]) => key + ": " + (Array.isArray(value) ? value.join(", ") : value))
          .join(" · ");
        addText(copy, "small", "Default: " + defaultValue
          + (constraints ? " · Valid: " + constraints : ""));
        const raw = config[field.name];
        const value = raw === undefined || raw === null
          ? (raw === null ? "Not configured" : "Unavailable")
          : (Array.isArray(raw) ? JSON.stringify(raw) : String(raw));
        addText(copy, "small", "Current runtime: " + value);
        if (field.persisted) {
          const savedValue = field.persisted_value === null
            ? "null" : (Array.isArray(field.persisted_value)
              ? JSON.stringify(field.persisted_value) : String(field.persisted_value));
          addText(copy, "small", "Saved override: " + savedValue
            + " · Environment variables take precedence at launch.");
        }
  
        const disposition = field.disposition === "internal"
          ? "Internal" : (field.editable ? "Session editable" : "Restart required");
        addText(row, "span", disposition, "pill");
  
        if (field.disposition !== "internal") {
          const editor = createAdvancedConfigEditor(field, config);
          row.append(editor);
          const actions = addText(row, "div", "", "config-advanced-actions");
          const saveButton = addText(actions, "button", "Save override", "button secondary compact-button");
          saveButton.type = "button";
          saveButton.title = "Validate and save this setting for future application launches.";
          const status = addText(actions, "small", "", "config-advanced-status");
          saveButton.addEventListener("click", async () => {
            saveButton.disabled = true;
            status.textContent = "Saving…";
            setSettingsFeedback("Saving " + field.label + "…", "info");
            const operationId = beginOperationFeedback(
              "Save configuration override",
              "Saving " + field.label + "…"
            );
            try {
              const valueToSave = readAdvancedConfigEditor(field, editor, config);
              await api("/v1/config/persist", {
                method: "POST",
                body: JSON.stringify({ settings: { [field.name]: valueToSave } }),
              });
              await refreshAdvancedConfigInventory();
              const refreshedRow = [...container.querySelectorAll(".config-advanced-row")]
                .find((item) => item.dataset.configField === field.name);
              const refreshedStatus = refreshedRow?.querySelector(".config-advanced-status");
              if (refreshedStatus) refreshedStatus.textContent = "Saved.";
              byId("config-persist-status").textContent = "Saved. Restart betterVRAMd to apply.";
              setSettingsFeedback("Saved " + field.label + ". Restart betterVRAMd to apply.", "success");
              completeOperationFeedback(
                operationId,
                "Saved " + field.label + ". Restart betterVRAMd to apply."
              );
            } catch (error) {
              status.textContent = "Save failed.";
              byId("config-persist-status").textContent = "Save failed.";
              setSettingsFeedback("Could not save " + field.label + ": " + (formatError(error) || String(error)), "error");
              failOperationFeedback(operationId, error);
            } finally {
              saveButton.disabled = false;
            }
          });
          if (field.persisted) {
            const resetButton = addText(actions, "button", "Reset override", "button quiet compact-button");
            resetButton.type = "button";
            resetButton.title = "Remove this saved user override. The base TOML value will apply after restarting betterVRAMd.";
            resetButton.addEventListener("click", async () => {
              resetButton.disabled = true;
              status.textContent = "Resetting…";
              const operationId = beginOperationFeedback(
                "Reset configuration override",
                "Removing the saved override for " + field.label + "…"
              );
              try {
                await api("/v1/config/persist/reset", {
                  method: "POST",
                  body: JSON.stringify({ settings: [field.name] }),
                });
                await refreshAdvancedConfigInventory();
                byId("config-persist-status").textContent = "Saved override removed. The base configuration value will take effect after restarting betterVRAMd.";
                setSettingsFeedback("Reset " + field.label + ". Restart betterVRAMd to apply the base value.", "success");
                completeOperationFeedback(
                  operationId,
                  "Reset " + field.label + ". Restart betterVRAMd to apply the base value."
                );
              } catch (error) {
                status.textContent = "Reset failed.";
                setSettingsFeedback("Could not reset " + field.label + ": " + (formatError(error) || "The saved override was not changed."), "error");
                failOperationFeedback(operationId, error);
              } finally {
                resetButton.disabled = false;
              }
            });
          }
        }
      }
    }
    if (!container.childElementCount) {
      addText(container, "p", "No configuration settings are available.", "muted compact");
    }
  }

  async function refreshAdvancedConfigInventory() {
    try {
      const [config, schema] = await Promise.all([
        api("/v1/config"),
        api("/v1/config/schema"),
      ]);
      if (!Array.isArray(schema.data)) {
        throw new Error("The configuration inventory response is invalid.");
      }
      configFieldInventory = schema.data;
      configFieldInventoryUnavailable = false;
      renderAdvancedConfig(config, configFieldInventory);
      advancedConfigRendered = true;
    } catch {
      configFieldInventory = null;
      configFieldInventoryUnavailable = true;
      const container = byId("config-advanced-list");
      container.replaceChildren();
      addText(
        container,
        "p",
        "The save/reset operation succeeded, but the configuration inventory could not be refreshed. Reopen Settings or retry after the API is available.",
        "muted compact"
      );
      const status = byId("config-persist-status");
      status.textContent += " The saved change succeeded; only the displayed inventory refresh failed.";
    }
  }

  function renderConfig(config, status, queue, configSchema, force = false) {
    const form = byId("config-form");
    const directoryInput = byId("model-discovery-directory");
    if (!discoveryDirectoryDirty && document.activeElement !== directoryInput) {
      directoryInput.value = config.model_directory || "";
    }
    if (force || !configDirty) {
      const policy = config.gpu_offload ?? "auto";
      const ratio = typeof policy === "number";
      byId("config-gpu-offload").value = ratio ? "ratio" : String(policy);
      byId("config-gpu-ratio").value = ratio ? policy : 0.5;
      byId("config-gpu-ratio-wrap").hidden = !ratio && byId("config-gpu-offload").value !== "ratio";
      byId("config-kv-cache-placement").value = config.kv_cache_placement ?? "gpu";
      byId("config-context-size").value = config.context_size ?? 2048;
      byId("config-threads").value = config.threads ?? 4;
      byId("config-max-vram").value = config.max_vram_mb ?? 1800;
      byId("config-min-free-vram").value = config.minimum_free_vram_mb ?? 512;
      byId("config-allow-gpu-overcommit").checked = config.allow_gpu_overcommit === true;
      byId("config-max-ram").value = config.max_ram_mb ?? 4096;
      byId("config-memory-reserve").value = config.memory_reserve_mb ?? 2048;
      byId("config-runtime-reserve").value = config.runtime_overhead_reserve_mb ?? 512;
      byId("config-estimate-safety-multiplier").value = config.estimate_safety_multiplier ?? 1.15;
      byId("config-retained-workers").value = config.max_retained_sleeping_workers ?? 2;
      byId("config-startup-timeout").value = config.worker_startup_timeout_seconds ?? 60;
      byId("config-request-timeout").value = config.worker_request_timeout_seconds ?? 300;
    }
    // Settings editors are user-owned form state. Background monitoring polls
    // configuration too, but must never rebuild these controls after their first
    // successful render. A transient schema fetch failure must not replace a
    // focused editor with an unavailable-state message or discard its caret/value.
    if (!advancedConfigRendered) {
      if (!configFieldInventoryUnavailable) {
        renderAdvancedConfig(config, configFieldInventory);
        advancedConfigRendered = true;
      }
    }
    byId("chat-priority-wrap").hidden = true;
    const workerState = status.model_state || "unloaded";
    const locked = Boolean(
      status.state !== "running" || status.worker_running || status.active_model
      || status.worker_tracked || Number(status.retained_models || 0) > 0
      || Number(status.cached_models || 0) > 0
      || workerState !== "unloaded" || queue.queued || queue.running
    );
    configLocked = locked;
    // Global resource and inference values remain editable and can always be
    // saved as persistent defaults. Applying them to the current session is a
    // separate operation and may be unavailable while workers or requests exist.
    byId("config-save").disabled = locked;
    byId("config-lock-note").textContent = locked
      ? "You can edit and save these global defaults at any time. Applying changes to the current session requires the worker to be unloaded and the queue idle; restart or the next model load may be needed for some values."
      : "You can apply changes to this session or save them as persistent defaults for future launches.";
  }



  function projectorCompatibilityLabel(status) {
    return ({
      none: "No projector",
      not_checked: "Not checked",
      structurally_compatible_unverified: "Compatible (unverified)",
      definite_mismatch: "Incompatible",
      unverified: "Unverified",
    })[status] || "Unverified";
  }

  function addProjectorCompatibility(parent, status, reasons = [], compact = false) {
    const normalized = status || "unverified";
    const colors = {
      none: "#929aa5",
      not_checked: "#929aa5",
      structurally_compatible_unverified: "#42b883",
      definite_mismatch: "#e05a5a",
      unverified: "#d5a441",
    };
    const badge = addText(
      parent, "span", projectorCompatibilityLabel(normalized),
      "projector-compatibility-status" + (compact ? " compact" : "")
    );
    badge.style.color = colors[normalized] || colors.unverified;
    badge.style.borderColor = colors[normalized] || colors.unverified;
    badge.title = Array.isArray(reasons) && reasons.length
      ? reasons.join(" ") : projectorCompatibilityLabel(normalized);
    return badge;
  }

  async function previewProjectorCompatibility(modelName, path) {
    const result = await api(
      "/v1/models/" + encodeURIComponent(modelName) + "/projector-preview?path="
        + encodeURIComponent(path)
    );
    return result.data || {};
  }

  function renderRegisteredModels(models) {
    const container = byId("registered-models");
    container.replaceChildren();
    const query = registeredModelSearchQuery.trim().toLocaleLowerCase();
    const visibleModels = query
      ? models.filter((model) => [model.name, model.path, model.mmproj_path]
        .some((value) => String(value || "").toLocaleLowerCase().includes(query)))
      : models;
    if (!models.length) {
      addText(container, "p", "No models registered yet.", "muted compact");
      return;
    }
    if (!visibleModels.length) {
      addText(container, "p", "No registered models match this search.", "muted compact");
      return;
    }
    for (const model of visibleModels) {
      const row = addText(container, "div", "", "discovered-model");
      const details = addText(row, "div", "");
      addText(details, "strong", model.name || "Unnamed model");
      addText(details, "small", model.path || "");
      addText(details, "small", model.mmproj_path
        ? "Projector: " + model.mmproj_path : "No projector associated");
      const button = actionButton("Unregister", "unregister", model.name, "danger");
      button.title = "Remove this saved registration without deleting its files";
      button.setAttribute("aria-label", "Unregister " + model.name);
      row.appendChild(button);
    }
  }

  function renderDiscoveredModels(models) {
    const container = byId("discovered-models");
    container.replaceChildren();
    const candidates = models.filter((model) => !model.registered);
    if (!candidates.length) {
      addText(container, "p", "No unregistered GGUF models were found in this directory.", "muted compact");
      return;
    }
    for (const model of candidates) {
      const row = addText(container, "div", "", "discovered-model");
      const details = addText(row, "div", "");
      addText(details, "strong", model.filename || model.name);
      addText(details, "small", model.path);
      addText(details, "small", mb(model.size_bytes / (1024 ** 2)) + (model.mmproj_path
        ? " · Projector found: " + model.mmproj_path : " · No matching projector found"));
      addProjectorCompatibility(
        details, model.projector_error ? "unverified" : (model.mmproj_compatibility || "none"),
        model.projector_error ? [model.projector_error] : (model.mmproj_compatibility_reasons || []), true
      );
      if (model.projector_error) addText(details, "small", model.projector_error + " Use advanced registration to choose a projector.", "request-error");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "button small primary";
      button.textContent = model.projector_error ? "Choose projector manually" : "Register";
      button.disabled = Boolean(model.projector_error);
      button.dataset.discoveredPath = model.path;
      button.dataset.registerModel = "true";
      if (model.mmproj_path) button.dataset.discoveredMmproj = model.mmproj_path;
      row.appendChild(button);
    }
  }

  async function loadModelDirectoryBrowser(directory = "") {
    if (directoryBrowserLoading) return;
    directoryBrowserLoading = true;
    const status = byId("model-directory-browser-status");
    const list = byId("model-directory-browser-list");
    const up = byId("model-directory-browser-up");
    const use = byId("model-directory-browser-use");
    status.textContent = "Loading folders…";
    list.replaceChildren();
    up.disabled = true;
    use.disabled = true;
    try {
      const suffix = directory ? "?directory=" + encodeURIComponent(directory) : "";
      const result = await api("/v1/models/directories" + suffix);
      const data = result.data || {};
      directoryBrowserCurrentPath = String(data.current || "");
      byId("model-directory-browser-current").textContent = directoryBrowserCurrentPath;
      up.disabled = !data.parent || data.parent === data.current;
      use.disabled = !directoryBrowserCurrentPath;
      const directories = Array.isArray(data.directories) ? data.directories : [];
      if (!directories.length) {
        addText(list, "p", "No subfolders in this directory.", "muted compact directory-browser-empty");
      } else {
        for (const directoryEntry of directories) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "directory-browser-entry";
          button.dataset.directoryPath = directoryEntry.path;
          const icon = addText(button, "span", "▸", "directory-browser-entry-icon");
          icon.setAttribute("aria-hidden", "true");
          addText(button, "span", directoryEntry.name, "directory-browser-entry-name");
          list.appendChild(button);
        }
      }
      status.textContent = directories.length
        ? directories.length + " folder" + (directories.length === 1 ? "" : "s") + " · Select a folder to open it."
        : "This folder has no subfolders. You can still use it.";
      up.dataset.parentPath = data.parent || "";
    } catch (error) {
      directoryBrowserCurrentPath = "";
      byId("model-directory-browser-current").textContent = directory || "Configured model directory";
      up.disabled = true;
      status.textContent = formatError(error);
      addText(list, "p", "Try another folder path or close the browser.", "muted compact directory-browser-empty");
    } finally {
      directoryBrowserLoading = false;
    }
  }

  function finishProjectorFileBrowser(selection) {
    const modal = byId("projector-file-browser");
    if (modal.hidden) return;
    modal.hidden = true;
    const resolve = projectorBrowserResolve;
    projectorBrowserResolve = null;
    const returnTarget = projectorBrowserReturnFocus;
    projectorBrowserReturnFocus = null;
    if (returnTarget?.isConnected && typeof returnTarget.focus === "function") returnTarget.focus();
    resolve?.(selection);
  }

  async function loadProjectorFileBrowser(modelName) {
    if (projectorBrowserLoading) return;
    projectorBrowserLoading = true;
    const status = byId("projector-file-browser-status");
    const preview = byId("projector-file-browser-preview");
    const list = byId("projector-file-browser-list");
    const use = byId("projector-file-browser-use");
    status.textContent = "Loading projector files…";
    list.replaceChildren();
    use.disabled = true;
    try {
      const result = await api("/v1/models/" + encodeURIComponent(modelName) + "/projector-files");
      const data = result.data || {};
      const files = Array.isArray(data.files) ? data.files : [];
      for (const entry of files) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "projector-file-entry";
        button.dataset.projectorFile = entry.path;
        if (entry.path === projectorBrowserSelectedPath) button.classList.add("is-selected");
        addText(button, "span", "◈", "projector-file-entry-icon").setAttribute("aria-hidden", "true");
        addText(button, "span", entry.name, "projector-file-entry-name");
        list.appendChild(button);
      }
      await Promise.all(files.map(async (entry) => {
        const button = [...list.querySelectorAll("button[data-projector-file]")]
          .find((item) => item.dataset.projectorFile === entry.path);
        if (!button) return;
        try {
          const compatibility = await previewProjectorCompatibility(modelName, entry.path);
          addProjectorCompatibility(
            button, compatibility.mmproj_compatibility,
            compatibility.mmproj_compatibility_reasons, true
          );
        } catch (error) {
          addProjectorCompatibility(button, "unverified", [formatError(error)], true);
        }
      }));
      if (!files.some((entry) => entry.path === projectorBrowserSelectedPath)) {
        projectorBrowserSelectedPath = null;
      }
      use.disabled = !projectorBrowserSelectedPath;
      status.textContent = files.length
        ? "Select a projector file."
        : "No matching projector found.";
      preview.replaceChildren();
      if (projectorBrowserSelectedPath) {
        try {
          const compatibility = await previewProjectorCompatibility(
            modelName, projectorBrowserSelectedPath
          );
          addProjectorCompatibility(
            preview, compatibility.mmproj_compatibility,
            compatibility.mmproj_compatibility_reasons
          );
          for (const reason of compatibility.mmproj_compatibility_reasons || []) {
            addText(preview, "small", reason, "muted");
          }
        } catch (error) {
          addProjectorCompatibility(preview, "unverified", [formatError(error)]);
          addText(preview, "small", formatError(error), "request-error");
        }
      } else {
        addProjectorCompatibility(preview, "none");
        addText(preview, "small", "No projector is currently associated with this model.", "muted");
      }
    } catch (error) {
      status.textContent = formatError(error);
      addText(list, "p", "Could not load projector candidates from the model directory.", "muted compact directory-browser-empty");
    } finally {
      projectorBrowserLoading = false;
    }
  }

  function openProjectorFileBrowser(modelName, currentProjectorPath, returnFocus) {
    if (projectorBrowserResolve) return Promise.resolve(null);
    projectorBrowserReturnFocus = returnFocus || document.activeElement;
    projectorBrowserModelName = modelName;
    projectorBrowserSelectedPath = currentProjectorPath || null;
    byId("projector-file-browser-preview").replaceChildren();
    const modal = byId("projector-file-browser");
    modal.hidden = false;
    byId("projector-file-browser-status").hidden = false;
    byId("projector-file-browser-list").hidden = false;
    const promise = new Promise((resolve) => { projectorBrowserResolve = resolve; });
    void loadProjectorFileBrowser(modelName);
    byId("projector-file-browser-close").focus();
    return promise;
  }

  async function openModelDirectoryBrowser() {
    directoryBrowserReturnFocus = document.activeElement;
    const modal = byId("model-directory-browser");
    modal.hidden = false;
    const startingPath = byId("model-discovery-directory").value.trim()
      || latestConfig?.model_directory || "";
    await loadModelDirectoryBrowser(startingPath);
    byId("model-directory-browser-close").focus();
  }

  function closeModelDirectoryBrowser() {
    byId("model-directory-browser").hidden = true;
    const returnTarget = directoryBrowserReturnFocus;
    directoryBrowserReturnFocus = null;
    if (returnTarget?.isConnected && typeof returnTarget.focus === "function") returnTarget.focus();
    else byId("model-directory-browse").focus();
  }

  function scanModelDirectory(directory = "") {
    if (discoveryScanPromise) {
      return discoveryScanPromise.then(() => scanModelDirectory(directory));
    }
    discoveryScanPromise = performModelDirectoryScan(directory).finally(() => {
      discoveryScanPromise = null;
    });
    return discoveryScanPromise;
  }

  async function performModelDirectoryScan(directory = "") {
    const button = byId("discover-form").querySelector('button[type="submit"]');
    const summary = byId("discovery-summary");
    button.disabled = true;
    summary.textContent = "Scanning directory…";
    try {
      const suffix = directory ? "?directory=" + encodeURIComponent(directory) : "";
      const result = await api("/v1/models/discover" + suffix);
      const models = result.data || [];
      renderDiscoveredModels(models);
      const available = models.filter((model) => !model.registered && !model.projector_error).length;
      summary.textContent = models.length
        ? models.length + " GGUF model" + (models.length === 1 ? "" : "s") + " found · " + available + " available to register."
        : "No model files found. Projector files are excluded from the model list.";
      return true;
    } catch (error) {
      byId("discovered-models").replaceChildren();
      summary.textContent = formatError(error);
      return false;
    } finally {
      button.disabled = false;
    }
  }

  function renderModelDetailsHeading(panel, eyebrow, name) {
    panel.replaceChildren();
    panel.hidden = false;
    const heading = addText(panel, "div", "", "section-heading");
    const title = addText(heading, "div", "");
    addText(title, "p", eyebrow, "eyebrow");
    addText(title, "h3", name);
    heading.appendChild(actionButton("Close", "close-details", ""));
    return panel;
  }

  function scrollMessageIntoView(node) {
    if (!node || node.hidden) return;
    node.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function renderModelActionProgress(name, action) {
    const isInspect = action === "inspect";
    const panel = renderModelDetailsHeading(
      action === "load" ? byId("model-load-feedback") : byId("model-details"),
      isInspect ? "INSPECTING MODEL" : action === "load" ? "LOADING MODEL" : "ESTIMATING RESOURCES",
      name
    );
    const message = isInspect
      ? "Reading model metadata and checking projector compatibility…"
      : action === "load"
        ? "Requesting model load and waiting for worker readiness…"
        : "Calculating RAM/VRAM placement and resource requirements…";
    addText(panel, "p", message, "chat-progress model-action-progress");
    scrollMessageIntoView(panel);
  }

  function startModelLoadProgressWatch(name, operationId) {
    const control = { stopped: false };
    let lastSignature = "";
    const delay = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));
    const renderIfChanged = (progress) => {
      if (progress?.model !== name) return;
      const signature = [
        progress.status, progress.stage, progress.message,
      ].join("\\u0000");
      if (signature === lastSignature) return;
      lastSignature = signature;
      updateOperationFeedback(
        operationId,
        progress.message || ("Model " + name + ": " + String(progress.stage || "working").replaceAll("_", " ")),
        progress.progress
      );
    };
    const task = (async () => {
      while (!control.stopped) {
        try {
          const result = await api("/v1/models/load/status");
          const progress = result?.data;
          if (progress?.status === "running") renderIfChanged(progress);
        } catch {
          // The load request remains authoritative; a transient status poll
          // failure must not cancel or misreport the backend operation.
        }
        if (!control.stopped) await delay(450);
      }
    })();
    return async () => {
      control.stopped = true;
      await task;
      try {
        const result = await api("/v1/models/load/status");
        renderIfChanged(result?.data);
      } catch {
        // The operation's POST response supplies the final success or error.
      }
    };
  }

  function renderModelActionError(name, action, error) {
    const panel = renderModelDetailsHeading(
      byId("model-details"),
      action === "inspect" ? "MODEL INSPECTION FAILED" : "RESOURCE PREFLIGHT FAILED",
      name
    );
    const normalized = window.betterVRAMdErrors
      ? window.betterVRAMdErrors.normalize(error) : error;
    if (normalized.title) addText(panel, "p", normalized.title, "eyebrow");
    addText(panel, "p", normalized.message || String(normalized), "request-error");
    if (normalized.recovery) addText(panel, "p", normalized.recovery, "muted");
    scrollMessageIntoView(panel);
  }

  function renderModelLifecycleError(name, action, error) {
    const labels = {
      load: "MODEL LOAD FAILED",
      unload: "MODEL UNLOAD FAILED",
      recover: "WORKER RECOVERY FAILED",
    };
    const panel = renderModelDetailsHeading(
      action === "load" || action === "unload"
        ? byId("model-load-feedback") : byId("model-details"),
      labels[action] || "MODEL OPERATION FAILED",
      name || "Lifecycle operation"
    );
    const normalized = window.betterVRAMdErrors
      ? window.betterVRAMdErrors.normalize(error) : error;
    if (normalized?.title) addText(panel, "p", normalized.title, "eyebrow");
    addText(panel, "p", normalized?.message || String(normalized), "request-error");
    if (normalized?.recovery) addText(panel, "p", normalized.recovery, "muted");
    if (action === "recover") {
      addText(
        panel,
        "p",
        "The registration is preserved. Refresh the Models view to check whether cleanup is still required; retry recovery only after reviewing the worker state.",
        "muted"
      );
    } else if (action === "load") {
      addText(
        panel,
        "p",
        "The model remains registered. Check its current worker state before retrying; a failed load may have left resources requiring recovery.",
        "muted"
      );
    }
    scrollMessageIntoView(panel);
  }

  function renderInspection(name, inspection) {
    const panel = renderModelDetailsHeading(byId("model-details"), "MODEL INSPECTION", name);
    const grid = addText(panel, "div", "", "estimate-grid");
    const quantization = Object.entries(inspection.quantization_types || {})
      .map(([type, count]) => type + " · " + count)
      .join(", ");
    const values = [
      ["Architecture", inspection.architecture || "Unknown"],
      ["Context length", inspection.context_length ?? "Unknown"],
      ["Parameters", inspection.parameter_count_billions == null ? "Unknown" : inspection.parameter_count_billions + " B"],
      ["Tensor count", inspection.tensor_count ?? "Unknown"],
      ["GGUF file size", inspection.size_bytes == null ? "Unknown" : mb(inspection.size_bytes / (1024 ** 2))],
      ["Tensor data", inspection.tensor_size_mb == null ? "Unknown" : mb(inspection.tensor_size_mb)],
      ["Quantization", quantization || "Unknown"],
      ["Projector", inspection.mmproj_compatibility || "No associated projector"],
    ];
    for (const [label, value] of values) {
      const item = addText(grid, "div", "", "estimate-item");
      addText(item, "small", label);
      addText(item, "strong", value);
    }
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
    if (inspection.mmproj_compatibility_reasons?.length) {
      const reasons = addText(panel, "ul", "", "estimate-warnings");
      for (const reason of inspection.mmproj_compatibility_reasons) addText(reasons, "li", reason);
    }
  }

  function renderEstimate(name, estimate) {
    const panel = renderModelDetailsHeading(byId("model-details"), "RESOURCE PREFLIGHT", name);
    const grid = addText(panel, "div", "", "estimate-grid");
    const values = [
      ["Placement", estimate.mode],
      ["GPU layers", estimate.gpu_layers + " / " + estimate.total_layers],
      ["KV-cache placement", estimate.kv_cache_placement === "ram"
        ? "System RAM only"
        : estimate.gpu_layers === 0 ? "System RAM (CPU-only)" : "GPU offload by layer"],
      ["Estimated RAM", mb(estimate.estimated_ram_mb)],
      ["Estimated VRAM", mb(estimate.estimated_vram_mb)],
      ["KV cache RAM", mb(estimate.estimated_kv_ram_mb)],
      ["KV cache VRAM", mb(estimate.estimated_kv_vram_mb)],
      ["Feasible", estimate.feasible ? "Yes" : "No"],
    ];
    if (number(estimate.estimated_auxiliary_ram_mb) > 0
      || number(estimate.estimated_auxiliary_vram_mb) > 0) {
      values.splice(values.length - 1, 0, [
        "Auxiliary GGUF file-size headroom (RAM / VRAM)",
        mb(estimate.estimated_auxiliary_ram_mb) + " / "
          + mb(estimate.estimated_auxiliary_vram_mb),
      ]);
    }
    for (const [label, value] of values) {
      const resourceClass = label === "Estimated RAM"
        ? " estimate-resource-ram"
        : label === "Estimated VRAM"
          ? " estimate-resource-vram" : "";
      const item = addText(grid, "div", "", "estimate-item" + resourceClass);
      addText(item, "small", label);
      addText(item, "strong", value == null ? "—" : value);
    }
    const workerOptions = estimate.worker_options;
    if (workerOptions) {
      const gpuLabel = typeof workerOptions.gpu === "number"
        ? "Layer ratio " + workerOptions.gpu
        : String(workerOptions.gpu ?? "Global default");
      addText(
        panel,
        "p",
        "Estimate inputs · GPU offload: " + gpuLabel
          + " · KV cache: " + (workerOptions.kv_cache_placement === "ram"
            ? "System RAM only" : "GPU offload by layer")
          + " · Context: " + workerOptions.context_size
          + " · Parallel slots: " + workerOptions.parallel_requests,
        "estimate-options-note"
      );
    }
    if (estimate.warnings?.length) {
      const warnings = addText(panel, "ul", "", "estimate-warnings");
      for (const warning of estimate.warnings) addText(warnings, "li", warning);
    }

    const llama = estimate.llama_cpp;
    if (llama) {
      addText(panel, "h4", "LLAMA.CPP NO-ALLOCATION ESTIMATE");
      addText(
        panel,
        "p",
        "Supplementary no-allocation backend estimate. It does not allocate model weights or start inference, though backend initialization may create a small driver context; betterVRAMd's RAM/VRAM budgets and reserves remain authoritative.",
        "estimate-note"
      );
      if (llama.available) {
        const llamaGrid = addText(panel, "div", "", "estimate-grid");
        const llamaValues = [
          ["llama.cpp estimated RAM", mb(llama.estimated_ram_mb)],
          ["llama.cpp estimated VRAM", mb(llama.estimated_vram_mb)],
        ];
        for (const [label, value] of llamaValues) {
          const item = addText(llamaGrid, "div", "", "estimate-item");
          addText(item, "small", label);
          addText(item, "strong", value);
        }
        for (const device of llama.devices || []) {
          const item = addText(llamaGrid, "div", "", "estimate-item");
          addText(
            item,
            "small",
            device.component === "mmproj"
              ? device.device + " · MTMD / projector"
              : device.device + " · Main model"
          );
          addText(
            item,
            "strong",
            device.component === "mmproj"
              ? "Aggregate " + mb(device.total_mb)
              : "Weights " + mb(device.model_mb) +
                " · Context " + mb(device.context_mb) +
                " · Compute " + mb(device.compute_mb)
          );
        }
      } else {
        addText(
          panel,
          "p",
          llama.warnings?.[0] || "llama-fit-params estimate is unavailable.",
          "estimate-warnings"
        );
      }
      if (llama.warnings?.length) {
        const warnings = addText(panel, "ul", "", "estimate-warnings");
        for (const warning of llama.warnings) addText(warnings, "li", warning);
      }
    }
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function loadConfigFieldInventory() {
    if (configFieldInventory !== null) return configFieldInventory;
    try {
      const result = await api("/v1/config/schema");
      if (!Array.isArray(result.data)) {
        throw new Error("The configuration schema response is invalid.");
      }
      configFieldInventory = result.data;
    } catch {
      configFieldInventoryUnavailable = true;
      return [];
    }
    configFieldInventoryUnavailable = false;
    return configFieldInventory;
  }

  async function refreshTopbar() {
    if (
      applicationShutdown || shutdownInProgress
      || topbarRefreshInProgress
    ) return;
    topbarRefreshInProgress = true;
    try {
      // Queue statistics and conversation activity use scheduler/database
      // snapshots, so they remain responsive while model lifecycle work runs.
      const [statusResult, queueResult, activityResult] = await Promise.allSettled([
        api("/v1/status"),
        api("/v1/queue"),
        api("/v1/conversations/activity"),
      ]);
      if (applicationShutdown) return;
      if (statusResult.status === "fulfilled") {
        const modelSnapshot = latestStatus.models;
        latestStatus = statusResult.value;
        if (Array.isArray(modelSnapshot)) latestStatus.models = modelSnapshot;
        updateModelResidencyIndicators(latestStatus);
      }
      if (queueResult.status === "fulfilled") latestQueue = queueResult.value;
      if (activityResult.status === "fulfilled") {
        conversationActivity = activityResult.value.data || {};
        if (conversationHistoryLoaded) renderSidebarRecentChats();
      }
      renderStatus(latestStatus);
    } catch {
      // Keep the last authoritative snapshots visible until the next poll.
    } finally {
      topbarRefreshInProgress = false;
    }
  }

  function refresh(forceConfig = false, announce = false) {
    if (refreshPromise) return refreshPromise;
    refreshPromise = performRefresh(forceConfig, announce).finally(() => {
      refreshPromise = null;
    });
    return refreshPromise;
  }

  async function performRefresh(forceConfig = false, announce = false) {
    if (applicationShutdown || shutdownInProgress || refreshInProgress) return;
    refreshInProgress = true;
    const refreshButton = byId("monitoring-refresh");
    const monitoringView = byId("view-monitoring");
    const refreshStatus = byId("monitoring-refresh-status");
    if (refreshButton) {
      refreshButton.disabled = true;
      refreshButton.textContent = "Refreshing…";
      refreshButton.setAttribute("aria-busy", "true");
    }
    if (monitoringView) monitoringView.setAttribute("aria-busy", "true");
    if (refreshStatus && announce) {
      refreshStatus.textContent = "Refreshing monitoring and operational data…";
      refreshStatus.classList.remove("request-error");
    }
    const labels = [
      "application status", "RAM/VRAM telemetry", "resource budget",
      "models", "request queue", "request history", "configuration",
    ];
    try {
      const results = await Promise.allSettled([
        api("/v1/status"),
        api("/v1/resources"),
        api("/v1/resource-budget"),
        api("/v1/models"),
        api("/v1/queue"),
        api("/v1/requests"),
        api("/v1/config"),
      ]);
      if (applicationShutdown) return;
      const failures = [];
      let succeeded = 0;
      const values = results.map((result, index) => {
        if (result.status === "fulfilled") {
          succeeded += 1;
          return result.value;
        }
        failures.push(labels[index] + ": " + formatError(result.reason));
        return null;
      });

      const [status, resources, budget, models, queue, requests, config] = values;
      if (status !== null) {
        const modelSnapshot = latestStatus.models;
        latestStatus = status;
        if (Array.isArray(modelSnapshot)) latestStatus.models = modelSnapshot;
      }
      if (config !== null) latestConfig = config;
      if (queue !== null) latestQueue = queue;
      if (budget !== null) latestBudget = budget;

      if (status !== null) renderStatus(latestStatus);
      if (resources !== null) {
        latestResources = resources;
        resourcesUpdatedAt = Date.now();
        renderResources(latestResources, resourcesUpdatedAt);
      } else if (succeeded === 0) {
        markResourcesStale("API unavailable; reconnecting automatically.");
      } else {
        const resourceFailure = failures.find((failure) => failure.startsWith("RAM/VRAM telemetry: "));
        if (resourceFailure) markResourcesStale(resourceFailure);
      }
      if (latestBudget !== null && latestConfig !== null && (budget !== null || config !== null)) {
        renderBudget(latestBudget, latestConfig);
      }
      if (models !== null) {
        latestStatus.models = models.data || [];
        renderModels(models.data || [], latestStatus);
        renderRegisteredModels(models.data || []);
        updateTokenBudgetControls();
      }
      if (requests !== null && !requestPageLoading) {
        requestRows = window.mergeRequestHistory(requestRows, requests.data || []);
        requestOffset = requestRows.length;
        requestTotal = requests.pagination?.total ?? requestRows.length;
        renderRequests(requestRows);
        byId("load-older-requests").hidden = !requests.pagination?.has_more;
        byId("load-older-requests").textContent =
          "Load older requests (" + requestRows.length + " of " + requestTotal + ")";
      }
      if (latestQueue !== null && (queue !== null || requests !== null)) {
        renderQueueDrawer(requestRows, latestQueue);
      }
      if (queue !== null) renderQueue(latestQueue);
      renderMonitoringDrawer();
      if (latestQueue !== null) {
        byId("queue-count").textContent = number(latestQueue.queued);
        byId("queue-detail").textContent =
          number(latestQueue.running) + " running · " + number(latestQueue.queued) + " queued";
      }
      if (config !== null) {
        chatContextSize = Math.max(512, number(latestConfig.context_size) || 2048);
        updateThinkingControl();
        const configSchema = await loadConfigFieldInventory();
        renderConfig(latestConfig, latestStatus, latestQueue || {}, configSchema, forceConfig);
        if (!discoveryInitialScanDone && latestConfig.model_directory) {
          discoveryInitialScanDone = true;
          void scanModelDirectory(String(latestConfig.model_directory));
        }
      }

      if (succeeded > 0) {
        const updatedAt = new Date().toLocaleTimeString();
        byId("last-updated").textContent = "Updated " + updatedAt;
        setConnection(true, failures.length ? "API partially available" : "API connected");
        if (!conversationHistoryLoaded) void refreshConversationHistory();
      } else {
        setConnection(false, "API unavailable");
      }

      const freshness = byId("monitoring-refresh-status");
      if (freshness) {
        if (failures.length && succeeded === 0) {
          const message = "API unavailable · showing last known data; retrying automatically.";
          if (freshness.textContent !== message) freshness.textContent = message;
          freshness.classList.add("request-error");
        } else if (failures.length) {
          const message = "Partially updated · stale: " + failures.join(" | ");
          if (freshness.textContent !== message) freshness.textContent = message;
          freshness.classList.add("request-error");
        } else if (announce || freshness.classList.contains("request-error")) {
          freshness.textContent = "All monitoring and operational data updated at " + new Date().toLocaleTimeString() + ".";
          freshness.classList.remove("request-error");
        }
      }
      if (failures.length && succeeded === 0) {
        notice("betterVRAMd API unavailable. Check that it is running; reconnecting automatically.");
      } else if (!failures.length) {
        notice("");
      }
    } catch (error) {
      setConnection(false, "API unavailable");
      const freshness = byId("monitoring-refresh-status");
      if (freshness) {
        const message = "Refresh failed · showing last known data; retrying automatically.";
        if (freshness.textContent !== message) freshness.textContent = message;
        freshness.classList.add("request-error");
      }
      notice("betterVRAMd API unavailable. Check that it is running; reconnecting automatically.");
    } finally {
      refreshInProgress = false;
      if (refreshButton) {
        refreshButton.disabled = applicationShutdown;
        refreshButton.textContent = applicationShutdown ? "Application closed" : "Refresh now";
        refreshButton.removeAttribute("aria-busy");
      }
      if (monitoringView) monitoringView.removeAttribute("aria-busy");
    }
  }

  function restoreConversation(request) {
    const messages = window.buildConversationFromRequest(request);
    if (!messages) throw new Error("This request does not contain a restorable chat conversation.");
    if (chatSubmissionInProgress || imageReadInProgress || libraryReadInProgress) {
      throw new Error("Wait for the current submission or attachment read to finish first.");
    }

    chatHistory = messages;
    manualImageContextAttachmentIds.clear();
    conversationImageAttachments.clear();
    renderImageContextPicker();
    activeConversationId = null;
    activeConversationTitle = null;
    updateChatHeader();
    activeConversationHasBackup = false;
    updateChatRequestActivity();
    replaceWebNavigationState("chat");
    pendingImages = [];
    pendingLibraryDocs = [];
    byId("chat-image-input").value = "";
    byId("chat-file-input").value = "";
    renderPendingImages();
    byId("chat-context-note").hidden = true;
    byId("chat-context-note").textContent = "";
    const modelPicker = byId("chat-model");
    const modelAvailable = Array.from(modelPicker.options)
      .some((option) => option.value === request.model_name);
    modelPicker.value = modelAvailable ? request.model_name : "";
    byId("chat-max-tokens").value = request.max_tokens ?? 512;
    byId("chat-temperature").value = request.temperature ?? 0.7;
    byId("chat-top-p").value = request.top_p ?? 0.95;
    applyChatGenerationOptions({
      max_tokens: request.max_tokens,
      temperature: request.temperature,
      top_p: request.top_p,
      priority: request.priority,
      reasoning_budget_tokens: request.reasoning_budget_tokens,
    });
    generationSettingsModel = selectedChatModelName();
    persistCurrentChatGenerationSettings(null, generationSettingsModel);
    setChatGenerationScopeStatus("Restored request settings for this model in a new chat.");

    const area = byId("chat-messages");
    area.replaceChildren();
    for (const message of messages) {
      appendMessage(message.role, message.content, message.thinking, message.interruption);
    }
    updateThinkingControl();
    renderConversationHistory();
    byId("chat-input").focus();
    notice(modelAvailable
      ? "Restored conversation from request #" + request.request_id + ". Add a message to continue."
      : "Restored request #" + request.request_id + ", but its original model is no longer registered. Select a model before continuing.");
  }

  function formatCompletionElapsed(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return "Time unavailable";
    if (seconds < 60) return seconds.toFixed(seconds < 10 ? 2 : 1) + "s total";
    const minutes = Math.floor(seconds / 60);
    const remainder = Math.floor(seconds % 60).toString().padStart(2, "0");
    return minutes + "m " + remainder + "s total";
  }

  function updateMessageIdentity(node, role, messageId, requestId) {
    if (!node) return;
    const footer = node.querySelector(".chat-message-footer");
    if (!footer) return;
    let identityNode = footer.querySelector(".chat-message-identity");
    if (!identityNode) {
      identityNode = addText(footer, "small", "", "chat-message-identity");
    }
    const parts = [];
    if (typeof messageId === "string" && messageId) {
      parts.push("Message ID: " + messageId);
      node.dataset.messageId = messageId;
    } else {
      delete node.dataset.messageId;
    }
    if (role === "assistant" && typeof requestId === "string" && /^\d+$/.test(requestId)) {
      parts.push("Scheduler Request ID: " + requestId);
      node.dataset.requestId = requestId;
    } else {
      delete node.dataset.requestId;
    }
    identityNode.textContent = parts.join(" · ");
    identityNode.hidden = parts.length === 0;
  }

  function renderToolEventNode(event, {
    approvalRequest = null,
    onDecision = null,
    onCancel = null,
    onForceQuit = null,
    readOnly = true,
  } = {}) {
    if (!event || typeof event !== "object" || typeof event.id !== "string") return null;
    const node = document.createElement("section");
    node.className = "chat-tool-event";
    node.dataset.toolEventId = event.id;
    node.dataset.toolEventStatus = String(event.status || "unknown");
    const header = addText(node, "div", "", "chat-tool-event-header");
    const identity = [event.component_id, event.action_id].filter(
      (value) => typeof value === "string" && value
    ).join(" · ") || "Tool action";
    addText(header, "strong", identity, "chat-tool-event-title");
    addText(header, "span", String(event.status || "unknown").replaceAll("_", " "), "chat-tool-event-status");
    if (typeof event.plugin_id === "string") {
      addText(node, "small", "Plugin: " + event.plugin_id, "chat-tool-event-plugin");
    }
    const payload = (value) => {
      if (value == null) return "";
      let rendered;
      try {
        rendered = typeof value === "string" ? value : JSON.stringify(value, null, 2);
      } catch {
        rendered = "[Payload unavailable]";
      }
      if (typeof rendered !== "string") rendered = String(rendered);
      return rendered.length > 16000
        ? rendered.slice(0, 16000) + "\\n[Display truncated]"
        : rendered;
    };
    for (const [label, value] of [
      ["Arguments", event.arguments],
      ["Result", event.result],
      ["Error", event.error],
    ]) {
      if (value == null) continue;
      const details = addText(node, "details", "", "chat-tool-event-payload");
      addText(details, "summary", label);
      addText(details, "pre", payload(value), "chat-tool-event-json");
    }
    if (
      !readOnly
      && event.status === "awaiting_approval"
      && approvalRequest
      && approvalRequest.tool_event_id === event.id
      && typeof approvalRequest.request_id === "string"
      && typeof onDecision === "function"
    ) {
      const card = addText(node, "div", "", "chat-tool-approval");
      addText(card, "strong", "Approval required", "chat-tool-approval-title");
      addText(card, "p", "This action is waiting for your decision. Review its arguments above before allowing it.", "chat-tool-approval-copy");
      const actions = addText(card, "div", "", "chat-tool-approval-actions");
      const choices = [
        ["Allow once", "allow_once"],
        ["Always allow in this chat", "remember"],
        ["Deny", "deny"],
      ];
      for (const [label, decision] of choices) {
        const buttonClass = decision === "deny"
          ? "chat-tool-approval-button danger"
          : decision === "allow_once"
            ? "chat-tool-approval-button allow-once"
            : "chat-tool-approval-button remember";
        const button = addText(actions, "button", label, buttonClass);
        button.type = "button";
        button.addEventListener("click", async () => {
          if (actions.dataset.busy === "true") return;
          actions.dataset.busy = "true";
          actions.querySelectorAll("button").forEach((item) => { item.disabled = true; });
          button.textContent = decision === "deny" ? "Denying…" : "Applying…";
          try {
            await onDecision({
              requestId: approvalRequest.request_id,
              toolEventId: event.id,
              decision,
              eventNode: node,
            });
            // Do not leave keyboard focus on a now-disabled approval button.
            // This lets keyboard scrolling return to the chat transcript after
            // the user has made their decision.
            button.blur();
          } catch (error) {
            actions.dataset.busy = "true";
            actions.querySelectorAll("button").forEach((item) => { item.disabled = true; });
            button.textContent = "Status unknown";
            addText(card, "p",
              "The decision could not be confirmed. Refresh the conversation to check its status. Do not submit this decision again.",
              "chat-tool-continuation-unavailable");
            notice("Could not confirm the Tool approval decision. Refresh the conversation before taking further action.");
          }
        });
      }
    }
    if (
      !readOnly
      && event.status === "running"
      && typeof onCancel === "function"
      && typeof onForceQuit === "function"
    ) {
      const controls = addText(node, "div", "", "chat-tool-operation-controls");
      const actions = addText(controls, "div", "", "chat-tool-approval-actions");
      const cancelButton = addText(actions, "button", "Cancel", "chat-tool-approval-button remember");
      cancelButton.type = "button";
      cancelButton.addEventListener("click", async () => {
        if (actions.dataset.cancelBusy === "true" || actions.dataset.cancelRequested === "true") return;
        actions.dataset.cancelBusy = "true";
        cancelButton.disabled = true;
        cancelButton.textContent = "Requesting…";
        try {
          await onCancel();
          actions.dataset.cancelRequested = "true";
          cancelButton.textContent = "Cancellation requested";
          addText(
            controls,
            "p",
            "Waiting for the Tool to stop. Force Quit remains available if it does not stop cooperatively.",
            "chat-tool-continuation-unavailable",
          );
        } catch (error) {
          cancelButton.disabled = false;
          cancelButton.textContent = "Cancel";
          notice("Could not request Tool cancellation: " + formatError(error));
        } finally {
          actions.dataset.cancelBusy = "false";
        }
      });
      const forceButton = addText(actions, "button", "Force Quit", "chat-tool-approval-button danger");
      forceButton.type = "button";
      forceButton.addEventListener("click", async () => {
        if (actions.dataset.forceBusy === "true") return;
        if (!await window.betterVRAMdConfirmation.confirm(
          "Force-quit this Tool operation's execution process? The Tool may not finish its work, and the operation will be recorded as interrupted.",
          {confirmLabel: "Force Quit", tone: "danger"},
        )) return;
        actions.dataset.forceBusy = "true";
        actions.querySelectorAll("button").forEach((item) => { item.disabled = true; });
        forceButton.textContent = "Stopping…";
        try {
          await onForceQuit();
          forceButton.textContent = "Process stopped";
          addText(
            controls,
            "p",
            "The execution process was stopped. Waiting for the Tool outcome to be recorded.",
            "chat-tool-continuation-unavailable",
          );
        } catch (error) {
          actions.dataset.forceBusy = "false";
          cancelButton.disabled = actions.dataset.cancelRequested === "true";
          forceButton.disabled = false;
          forceButton.textContent = "Force Quit";
          notice("Could not force-quit the Tool operation: " + formatError(error));
        }
      });
    }
    return node;
  }

  function updateChatFollowState() {
    const area = byId("chat-messages");
    const button = byId("chat-follow-latest");
    if (!area || !button) return;
    if (!area.querySelector(".chat-message")) {
      chatFollowEnabled = true;
      button.hidden = true;
      return;
    }
    const distanceFromBottom = area.scrollHeight - area.clientHeight - area.scrollTop;
    chatFollowEnabled = distanceFromBottom <= CHAT_FOLLOW_BOTTOM_THRESHOLD;
    button.hidden = chatFollowEnabled;
  }

  function scrollChatToLatest(area = byId("chat-messages")) {
    if (!area) return;
    area.scrollTop = area.scrollHeight;
    if (area === byId("chat-messages")) {
      chatFollowEnabled = true;
      byId("chat-follow-latest").hidden = true;
    }
  }

  function scrollChatRequestIntoView(area, assistantNode, requestId) {
    if (!area || area !== byId("chat-messages") || !chatFollowEnabled) return;
    const toolCard = requestId
      ? [...area.querySelectorAll(".chat-tool-event[data-request-id]")]
        .find((node) => node.dataset.requestId === String(requestId))
      : null;
    const target = toolCard || assistantNode;
    if (target?.isConnected) scrollChatToLatest(area);
  }

  function insertToolEventNode(area, node, ownerMessage, anchorNode = null, requestId = "") {
    // Regenerated answers are individual attempt panels inside a shared frame.
    // Keep each Tool card inside its owning panel so the attempt selector hides
    // and shows the answer and its Tool activity as one unit.
    if (ownerMessage?.closest(".chat-attempt-frame")) {
      ownerMessage.appendChild(node);
      return;
    }
    const anchor = ownerMessage || (
      anchorNode?.isConnected && anchorNode.parentElement === area ? anchorNode : null
    );
    if (!anchor) {
      area.appendChild(node);
      return;
    }
    let last = anchor;
    for (
      let sibling = last.nextElementSibling;
      sibling?.classList.contains("chat-tool-event")
        && (!requestId || sibling.dataset.requestId === requestId);
      sibling = last.nextElementSibling
    ) {
      last = sibling;
    }
    last.after(node);
  }

  function renderLiveToolActivity(area, activity, anchorNode = null, conversationId = null) {
    if (
      !area || !activity || typeof activity !== "object"
      || typeof activity.activity_id !== "string"
      || typeof activity.name !== "string"
    ) return;

    const requestId = activity.request_id == null ? "" : String(activity.request_id);
    const toolCallId = typeof activity.tool_call_id === "string"
      ? activity.tool_call_id : "";
    const toolEventId = typeof activity.tool_event_id === "string"
      ? activity.tool_event_id : "";
    const existing = [...area.querySelectorAll(".chat-tool-activity")]
      .find((item) => (
        item.dataset.toolActivityId === activity.activity_id
        || (toolEventId && item.dataset.toolEventId === toolEventId)
        || (
          requestId && toolCallId
          && item.dataset.requestId === requestId
          && item.dataset.toolCallId === toolCallId
        )
      ));
    const wasAwaitingApproval = existing?.dataset.toolStatus === "awaiting_approval";
    const eventId = toolEventId || activity.activity_id;
    const state = typeof activity.status === "string" ? activity.status : "running";
    const event = {
      id: eventId,
      request_id: requestId || null,
      component_id: activity.name,
      action_id: typeof activity.action_id === "string" ? activity.action_id : null,
      plugin_id: typeof activity.plugin_id === "string" ? activity.plugin_id : null,
      status: state,
      arguments: activity.arguments ?? null,
      result: activity.result ?? null,
      error: activity.error ?? null,
    };
    const approvalRequest = activity.approval_request || null;
    const canDecide = Boolean(
      conversationId
      && state === "awaiting_approval"
      && typeof activity.tool_event_id === "string"
      && typeof approvalRequest?.request_id === "string"
    );
    const canControlOperation = Boolean(
      conversationId
      && state === "running"
      && typeof activity.tool_event_id === "string"
      && /^[0-9a-f]{32}$/.test(activity.tool_event_id)
    );
    const node = renderToolEventNode(event, {
      approvalRequest: canDecide ? {
        request_id: approvalRequest.request_id,
        tool_event_id: activity.tool_event_id,
      } : null,
      onDecision: canDecide
        ? (approval) => handleToolApprovalDecision(conversationId, approval)
        : null,
      onCancel: canControlOperation
        ? () => api("/v1/plugins/operations/cancel", {
          method: "POST",
          body: JSON.stringify({
            conversation_id: conversationId,
            tool_event_id: activity.tool_event_id,
          }),
        })
        : null,
      onForceQuit: canControlOperation
        ? () => api("/v1/plugins/operations/force-quit", {
          method: "POST",
          body: JSON.stringify({
            conversation_id: conversationId,
            tool_event_id: activity.tool_event_id,
          }),
        })
        : null,
      readOnly: false,
    });
    if (!node) return;
    node.classList.add("chat-tool-activity");
    node.dataset.toolActivityId = activity.activity_id;
    node.dataset.toolStatus = state;
    if (requestId) node.dataset.requestId = requestId;
    if (toolCallId) node.dataset.toolCallId = toolCallId;
    if (toolEventId) node.dataset.toolEventId = toolEventId;
    existing?.remove();

    const ownerMessage = requestId
      ? [...area.querySelectorAll(".chat-message.assistant[data-request-id]")]
        .find((message) => message.dataset.requestId === requestId)
      : null;
    insertToolEventNode(area, node, ownerMessage, anchorNode, requestId);
    if (canDecide && !wasAwaitingApproval) {
      // A new approval decision needs attention even if the user was reading
      // earlier content. Repeated updates to the same approval must not steal it.
      scrollChatToLatest(area);
    } else if (chatFollowEnabled) {
      scrollChatToLatest(area);
    }
    if (
      state !== "running"
      && typeof activity.tool_event_id === "string"
      && activity.tool_event_id
    ) {
      void refreshLiveToolEventFromConversation(
        area,
        conversationId,
        activity.tool_event_id,
        approvalRequest,
      );
    }
  }

  async function refreshLiveToolEventFromConversation(area, conversationId, eventId, approvalRequest = null) {
    if (
      !area || !conversationId || !eventId
      || activeConversationId !== conversationId
    ) return;
    try {
      const response = await api(
        "/v1/conversations/" + encodeURIComponent(conversationId)
      );
      if (activeConversationId !== conversationId || !area.isConnected) return;
      const event = (response.data?.tool_events || []).find(
        (item) => item?.id === eventId
      );
      if (!event) return;
      const approvalRequests = new Map();
      if (
        event.status === "awaiting_approval"
        && typeof approvalRequest?.request_id === "string"
      ) {
        approvalRequests.set(eventId, {
          ...approvalRequest,
          tool_event_id: eventId,
        });
      }
      renderConversationToolEvents(area, [event], {
        approvalRequests,
        onDecision: (approval) => handleToolApprovalDecision(conversationId, approval),
        readOnly: approvalRequests.size === 0,
        onlyEventIds: new Set([eventId]),
      });
    } catch {
      // Keep the live activity card if the persisted event cannot be refreshed.
    }
  }

  function renderConversationToolEvents(area, events, {
    approvalRequests = new Map(),
    onDecision = null,
    readOnly = true,
    onlyRequestId = null,
    onlyEventIds = null,
  } = {}) {
    if (!area || !Array.isArray(events)) return;
    const selected = events.filter((event) => (
      event
      && (onlyRequestId == null || String(event.request_id ?? "") === String(onlyRequestId))
      && (onlyEventIds == null || onlyEventIds.has(event.id))
    ));
    for (const event of selected) {
      if (typeof event.id !== "string") continue;
      const requestId = event.request_id == null ? "" : String(event.request_id);
      const toolCallId = typeof event.tool_call_id === "string" ? event.tool_call_id : "";
      const existing = [...area.querySelectorAll(".chat-tool-event")]
        .find((item) => (
          item.dataset.toolEventId === event.id
          || (
            requestId && toolCallId
            && item.dataset.requestId === requestId
            && item.dataset.toolCallId === toolCallId
          )
        ));
      const wasAwaitingApproval = existing?.dataset.toolStatus === "awaiting_approval";
      existing?.remove();
      const node = renderToolEventNode(event, {
        approvalRequest: approvalRequests.get(event.id) || null,
        onDecision,
        readOnly,
      });
      if (!node) continue;
      node.dataset.toolStatus = typeof event.status === "string" ? event.status : "";
      if (requestId) node.dataset.requestId = requestId;
      if (toolCallId) node.dataset.toolCallId = toolCallId;
      const ownerMessage = requestId
        ? [...area.querySelectorAll(".chat-message.assistant[data-request-id]")]
          .find((message) => message.dataset.requestId === requestId)
        : null;
      insertToolEventNode(area, node, ownerMessage, null, requestId);
      const hasApprovalActions = Boolean(node.querySelector(".chat-tool-approval-actions"));
      if (event.status === "awaiting_approval" && hasApprovalActions && !wasAwaitingApproval) {
        scrollChatToLatest(area);
      } else if (chatFollowEnabled) {
        scrollChatToLatest(area);
      }
    }
  }

  async function handleToolApprovalDecision(conversationId, approval) {
    const eventNode = approval.eventNode;
    if (activeConversationId !== conversationId || !eventNode?.isConnected) {
      throw new Error("This approval card is no longer active in the selected conversation.");
    }
    const requestId = eventNode.dataset.requestId;
    const assistantNode = requestId
      ? [...byId("chat-messages").querySelectorAll(".chat-message.assistant[data-request-id]")]
        .find((message) => message.dataset.requestId === requestId)
      : null;
    const markdownNode = assistantNode?.querySelector(".chat-markdown");
    if (!markdownNode) {
      throw new Error("The original assistant turn is no longer available.");
    }
    const response = await api("/v1/plugins/approvals/resolve", {
      method: "POST",
      body: JSON.stringify({
        request_id: approval.requestId,
        tool_event_id: approval.toolEventId,
        decision: approval.decision,
      }),
    });
    const resolved = response.data || {};
    const resolvedEvent = resolved.tool_event;
    let currentEventNode = eventNode;
    if (
      resolvedEvent
      && resolvedEvent.id === approval.toolEventId
      && activeConversationId === conversationId
    ) {
      const area = byId("chat-messages");
      renderConversationToolEvents(area, [resolvedEvent], {readOnly: true});
      currentEventNode = [...area.querySelectorAll(".chat-tool-event[data-tool-event-id]")]
        .find((node) => node.dataset.toolEventId === approval.toolEventId) || eventNode;
    }
    const resolvedStatus = resolvedEvent?.status
      || (approval.decision === "deny" ? "cancelled" : "completed");
    if (currentEventNode) currentEventNode.dataset.toolEventStatus = resolvedStatus;
    const status = currentEventNode?.querySelector(".chat-tool-event-status");
    if (status) status.textContent = resolvedStatus.replaceAll("_", " ");
    const handle = resolved.continuation_handle;
    currentEventNode?.querySelector(".chat-tool-approval")?.remove();
    if (resolved.worker_turn_resumed === true) {
      const requestStatus = assistantNode.querySelector(".chat-request-status");
      if (requestStatus) requestStatus.textContent = "Continuing after Tool outcome…";
      return;
    }
    if (typeof handle !== "string" || !handle) {
      addText(eventNode, "p",
        "The Tool outcome was recorded, but the paused model turn is no longer available. You can continue the conversation with a new message.",
        "chat-tool-continuation-unavailable");
      if (activeConversationId === conversationId) {
        await loadSavedConversation(conversationId, false, "replace");
        await refreshConversationHistory();
      }
      return;
    }
    let answer = "";
    let thinking = "";
    const thinkingDetails = assistantNode.querySelector(".chat-thinking");
    const thinkingNode = assistantNode.querySelector(".chat-thinking-content");
    const requestStatus = assistantNode.querySelector(".chat-request-status");
    if (requestStatus) requestStatus.textContent = "Resuming after Tool outcome…";
    try {
      const completion = await streamChatCompletion(
        {conversation_id: conversationId, continuation_handle: handle},
        undefined,
        (token) => {
          answer += token;
          markdownNode.textContent = answer;
        },
        (channel, token) => {
          if (channel === "thinking") {
            thinking += token;
            if (thinkingNode) thinkingNode.textContent = thinking;
            if (thinkingDetails) {
              thinkingDetails.hidden = !thinking;
              thinkingDetails.open = true;
            }
          }
        },
        () => {},
        "/v1/chat/continuations/stream",
      );
      const paused = completion?.choices?.[0]?.delta?.paused === true;
      const incomplete = completion?.choices?.[0]?.delta?.incomplete === true;
      if (paused) {
        markdownNode.textContent = answer;
        if (requestStatus) requestStatus.textContent = "Waiting for Tool approval";
      } else if (incomplete) {
        markdownNode.textContent = answer || "The Tool outcome was returned, but the model did not produce a final answer. You can continue this conversation.";
        if (requestStatus) requestStatus.textContent = "Incomplete";
      } else {
        const renderer = window.betterVRAMdMarkdownRenderer;
        if (renderer) renderer.render(markdownNode, answer);
        else markdownNode.textContent = answer;
        if (requestStatus) requestStatus.textContent = "Completed";
        if (thinkingDetails && thinking) thinkingDetails.open = false;
      }
    } catch (error) {
      const detail = error instanceof Error && error.message
        ? " (" + error.message.slice(0, 240) + ")"
        : "";
      markdownNode.textContent = answer
        ? answer + "\\n\\nThe Tool outcome was recorded, but the follow-up response could not be confirmed. You can continue with a new message."
        : "The Tool outcome was recorded, but the follow-up response could not be confirmed. You can continue with a new message.";
      if (requestStatus) requestStatus.textContent = "Continuation unavailable";
      notice("The Tool outcome was recorded, but its follow-up response could not be confirmed" + detail + ". Do not repeat the Tool action.");
    }
    if (activeConversationId === conversationId) {
      await loadSavedConversation(conversationId, false, "replace");
      await refreshConversationHistory();
    }
  }

  function appendMessage(role, content, thinking = "", interruption = null, actionMeta = {}) {
    const area = actionMeta.targetArea || byId("chat-messages");
    const empty = area.querySelector(".chat-empty");
    if (empty) empty.remove();
    const node = addText(area, "div", "", "chat-message " + role);
    if (typeof actionMeta.sourceUserMessageId === "string") {
      node.dataset.sourceUserMessageId = actionMeta.sourceUserMessageId;
    }
    if (typeof actionMeta.clientMessageId === "string") {
      node.dataset.clientMessageId = actionMeta.clientMessageId;
    }
    node.setAttribute("role", "group");
    node.setAttribute(
      "aria-label",
      role === "user" ? "Your message" : role === "assistant" ? "Assistant response" : String(role) + " message",
    );
    let thinkingNode = null;
    let copyText = window.betterVRAMdMessageActions?.messageCopyText(content) || "";
    if (role === "assistant") {
      const details = addText(node, "details", "", "chat-thinking");
      details.hidden = !thinking;
      addText(details, "summary", "Thinking");
      thinkingNode = addText(details, "div", thinking, "chat-thinking-content");
    }
    const contentNode = addText(node, "div", "", "message-content");
    const footer = addText(node, "div", "", "chat-message-footer");
    const statsNode = addText(footer, "small", "", "chat-completion-stats");
    statsNode.hidden = true;
    let markdownNode = null;
    if (Array.isArray(content)) {
      for (const part of content) {
        if (part?.type === "text") {
          addText(contentNode, "span", part.text, "chat-message-text-part");
        } else if (part?.type === "library_document" && typeof part.filename === "string") {
          addText(contentNode, "span", "Attached Library document: " + part.filename, "chat-library-message-attachment");
        } else if (
          part?.type === "image_url"
          && typeof part.image_url?.url === "string"
          && part.image_url.url.startsWith("data:image/")
        ) {
          const image = document.createElement("img");
          image.src = part.image_url.url;
          image.alt = "Attached image";
          image.loading = "lazy";
          image.className = "chat-image-preview";
          contentNode.appendChild(image);
        }
      }
    } else if (role === "assistant") {
      markdownNode = document.createElement("div");
      markdownNode.className = "chat-markdown";
      contentNode.appendChild(markdownNode);
      const renderer = window.betterVRAMdMarkdownRenderer;
      if (renderer) renderer.render(markdownNode, content);
      else markdownNode.textContent = content == null ? "" : String(content);
    } else {
      contentNode.textContent = content == null ? "" : String(content);
    }
    if (role === "assistant" && interruption) {
      const label = interruption === "cancelled"
        ? "Generation cancelled"
        : interruption === "incomplete"
          ? "No final answer was produced. This conversation is still open."
          : "Generation interrupted";
      addText(contentNode, "small", label, "chat-interruption");
    }
    const copyButton = window.betterVRAMdMessageActions?.createCopyButton(
      () => copyText,
      {
        onCopied: () => notice("Message copied."),
        onError: () => notice("Could not copy this message. Check browser clipboard permissions."),
      },
    );
    if (copyButton) footer.appendChild(copyButton);
    if (!actionMeta.readOnly && role === "user" && typeof actionMeta.messageId === "string") {
      const editButton = addText(footer, "button", "Edit", "chat-message-action");
      editButton.type = "button";
      editButton.dataset.editMessage = actionMeta.messageId;
      editButton.setAttribute("aria-label", "Edit this prompt in the current conversation");
    } else if (
      !actionMeta.readOnly
      && role === "assistant"
      && typeof actionMeta.messageId === "string"
      && typeof actionMeta.sourceUserMessageId === "string"
      && /^\d+$/.test(String(actionMeta.requestId ?? ""))
    ) {
      const retrying = ["failed", "cancelled"].includes(actionMeta.interruption);
      const regenerateButton = addText(footer, "button", retrying ? "Retry" : "Regenerate", "chat-message-action");
      regenerateButton.type = "button";
      regenerateButton.dataset.regenerateRequestId = String(actionMeta.requestId);
      regenerateButton.setAttribute("aria-label", (retrying ? "Retry" : "Regenerate") + " this answer in the same conversation");
    }
    if (
      !actionMeta.readOnly
      && role === "assistant"
      && typeof actionMeta.messageId === "string"
      && !actionMeta.interruption
      && typeof copyText === "string"
      && copyText.trim()
    ) {
      const branchButton = addText(footer, "button", "Branch", "chat-message-action");
      branchButton.type = "button";
      branchButton.dataset.branchAssistantMessage = actionMeta.messageId;
      branchButton.setAttribute("aria-label", "Create a new conversation from this answer");
    }
    scrollChatToLatest(area);
    const messageView = {
      node,
      footer,
      contentNode,
      markdownNode: markdownNode || contentNode,
      thinkingNode,
      copyButton,
      setCopyText(value) {
        copyText = typeof value === "string" ? value : "";
        copyButton?.refresh();
      },
      setIdentity(messageId, requestId) {
        updateMessageIdentity(node, role, messageId, requestId);
      },
      setCompletionStats({elapsedSeconds, usage, timings, generationMetadata} = {}) {
        if (role !== "assistant") return;
        if (generationMetadata && generationMetadata.version === 1) {
          if (
            Number.isFinite(generationMetadata.elapsed_seconds) &&
            generationMetadata.elapsed_seconds >= 0
          ) {
            elapsedSeconds = generationMetadata.elapsed_seconds;
          }
          usage = {
            completion_tokens: Number.isInteger(generationMetadata.completion_tokens)
              ? generationMetadata.completion_tokens
              : usage?.completion_tokens,
            reasoning_tokens: Number.isInteger(generationMetadata.reasoning_tokens)
              ? generationMetadata.reasoning_tokens
              : usage?.reasoning_tokens,
          };
          timings = {
            predicted_per_second: Number.isFinite(generationMetadata.tokens_per_second)
              ? generationMetadata.tokens_per_second
              : timings?.predicted_per_second,
          };
        }
        const parts = [formatCompletionElapsed(elapsedSeconds)];
        const reasoningTokens = usage?.reasoning_tokens;
        if (Number.isInteger(reasoningTokens) && reasoningTokens >= 0) {
          parts.push(reasoningTokens + " thinking tokens");
        }
        const completionTokens = usage?.completion_tokens;
        parts.push(
          Number.isInteger(completionTokens) && completionTokens >= 0
            ? completionTokens + " tokens"
            : "Tokens unavailable",
        );
        const generationRate = timings?.predicted_per_second;
        parts.push(
          typeof generationRate === "number" && Number.isFinite(generationRate) && generationRate >= 0
            ? generationRate.toFixed(1) + " tok/s"
            : "Speed unavailable",
        );
        statsNode.textContent = parts.join(" · ");
        statsNode.hidden = false;
      },
    };
    messageView.setIdentity(actionMeta.messageId, actionMeta.requestId);
    if (actionMeta.generationMetadata) {
      messageView.setCompletionStats({generationMetadata: actionMeta.generationMetadata});
    }
    return messageView;
  }

  async function fetchConversationAttachmentDataUrl(conversationId, attachmentId) {
    const headers = {};
    if (bearerToken) headers.Authorization = "Bearer " + bearerToken;
    const response = await fetch(
      "/v1/conversations/" + encodeURIComponent(conversationId)
        + "/attachments/" + encodeURIComponent(attachmentId),
      {headers}
    );
    if (!response.ok) {
      throw new Error("Could not restore a saved image attachment (HTTP " + response.status + ").");
    }
    const blob = await response.blob();
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => typeof reader.result === "string"
        ? resolve(reader.result)
        : reject(new Error("Could not decode a saved image attachment."));
      reader.onerror = () => reject(new Error("Could not read a saved image attachment."));
      reader.readAsDataURL(blob);
    });
  }

  async function hydrateConversationContent(conversationId, content) {
    if (!Array.isArray(content)) return content == null ? "" : content;
    const parts = [];
    for (const part of content) {
      if (part?.type === "text" && typeof part.text === "string") {
        parts.push({type: "text", text: part.text});
      } else if (part?.type === "image_attachment" && typeof part.attachment_id === "string") {
        const dataUrl = await fetchConversationAttachmentDataUrl(
          conversationId, part.attachment_id
        );
        parts.push({type: "image_url", image_url: {url: dataUrl}});
      } else if (part?.type === "library_document" && typeof part.library_file_id === "string") {
        parts.push(part);
      }
    }
    return parts;
  }

  function dataUrlByteSize(value) {
    if (typeof value !== "string") return 0;
    const comma = value.indexOf(",");
    if (comma < 0) return 0;
    const encoded = value.slice(comma + 1);
    const padding = encoded.endsWith("==") ? 2 : encoded.endsWith("=") ? 1 : 0;
    return Math.max(0, Math.floor(encoded.length * 3 / 4) - padding);
  }

  function restoreMessageGenerationOptions(options) {
    if (!options || typeof options !== "object") {
      byId("chat-model").value = "";
      byId("chat-max-tokens").value = "512";
      byId("chat-temperature").value = "0.7";
      byId("chat-top-p").value = "0.95";
      byId("chat-top-k").value = "40";
      byId("chat-reasoning-budget").value = "256";
      updateThinkingControl();
      return;
    }
    if (typeof options.model === "string") {
      const picker = byId("chat-model");
      picker.value = Array.from(picker.options).some(
        (option) => option.value === options.model
      ) ? options.model : "";
    }
    if (Number.isInteger(options.max_tokens) && options.max_tokens > 0) {
      byId("chat-max-tokens").value = String(options.max_tokens);
    }
    if (typeof options.temperature === "number") {
      byId("chat-temperature").value = options.temperature.toFixed(2);
    }
    if (typeof options.top_p === "number") {
      byId("chat-top-p").value = options.top_p.toFixed(2);
    }
    if (Number.isInteger(options.top_k) && options.top_k >= 0) {
      byId("chat-top-k").value = String(options.top_k);
    }
    if (Number.isInteger(options.reasoning_budget_tokens) && options.reasoning_budget_tokens >= 0) {
      byId("chat-reasoning-budget").value = String(options.reasoning_budget_tokens);
    }
    // Persisted turn settings describe how that historical request ran.
    // They must not overwrite the user's current per-model Thinking preference
    // when a conversation is restored or refreshed after Regenerate.
    updateThinkingControl();
  }

  function restoreMessageAttachments(content) {
    const parts = Array.isArray(content) ? content : [];
    pendingImages = parts
      .filter((part) => part?.type === "image_url" && typeof part.image_url?.url === "string")
      .map((part, index) => {
        const dataUrl = part.image_url.url;
        const mimeType = /^data:(image\/(?:jpeg|png|webp));/i.exec(dataUrl)?.[1] || "image/png";
        return {
          name: "Saved image " + (index + 1),
          size: dataUrlByteSize(dataUrl),
          mimeType,
          dataUrl,
        };
      });
    pendingLibraryDocs = parts
      .filter((part) => part?.type === "library_document")
      .map((part) => ({
        id: part.library_file_id,
        filename: part.filename,
        mime_type: part.mime_type,
        size_bytes: part.size_bytes,
        sha256: part.sha256,
        content_text: part.content_text || "",
      }));
    renderPendingImages();
    byId("chat-image-input").value = "";
    byId("chat-file-input").value = "";
  }

  function setComposerEditMode(enabled) {
    const branchPromptPending = Boolean(pendingBranchTurn);
    const attachmentsLocked = enabled || branchPromptPending;
    byId("chat-editing-banner").hidden = !enabled;
    const tools = byId("chat-image-input").closest(".chat-attachment-tools");
    if (tools) tools.hidden = attachmentsLocked;
    byId("chat-attachments-preview").querySelectorAll("button").forEach((button) => {
      button.disabled = attachmentsLocked;
    });
    byId("chat-messages").querySelectorAll(
      "button[data-edit-message], button[data-regenerate-request-id], button[data-branch-assistant-message], button[data-restore-conversation-backup]"
    ).forEach((button) => {
      button.disabled = enabled;
    });
  }

  function setBranchCreationControls(disabled) {
    [
      "chat-input", "chat-model", "chat-max-tokens", "chat-temperature",
      "chat-top-p", "chat-reasoning-budget", "chat-thinking", "send-button", "chat-edit-cancel",
    ].forEach((id) => {
      const control = byId(id);
      if (control) control.disabled = disabled;
    });
    byId("chat-messages").querySelectorAll(
      "button[data-edit-message], button[data-regenerate-request-id], button[data-branch-assistant-message], button[data-restore-conversation-backup]"
    ).forEach((button) => {
      button.disabled = disabled;
    });
  }

  function beginEditingSavedMessage(messageId) {
    if (branchCreationInProgress || chatSubmissionInProgress || chatRequestInProgress || conversationLoadPending || imageReadInProgress || libraryReadInProgress) {
      notice("Wait for the current chat operation to finish before editing a saved prompt.");
      return;
    }
    const userMessage = chatHistory.find(
      (message) => message.role === "user" && message.messageId === messageId
    ) || (
      pendingBranchTurn?.message?.messageId === messageId
        ? pendingBranchTurn.message : null
    );
    if (!userMessage) return;
    editingConversationMessage = {
      userMessage,
      previousDraft: byId("chat-input").value,
      previousImages: pendingImages.slice(),
      previousLibraryDocs: pendingLibraryDocs.slice(),
      previousGenerationOptions: {
        model: byId("chat-model").value,
        max_tokens: Number(byId("chat-max-tokens").value) || 512,
        temperature: Number.isFinite(Number(byId("chat-temperature").value))
          ? Number(byId("chat-temperature").value) : 0.7,
        top_p: Number.isFinite(Number(byId("chat-top-p").value))
          ? Number(byId("chat-top-p").value) : 0.95,
        reasoning_budget_tokens: Number(byId("chat-reasoning-budget").value) || 0,
        thinking: byId("chat-thinking").checked,
      },
    };
    byId("chat-input").value = window.betterVRAMdMessageActions.messageTextForComposer(userMessage.content);
    byId("chat-input").readOnly = false;
    restoreMessageAttachments(userMessage.content);
    restoreMessageGenerationOptions(userMessage.generationOptions);
    setComposerEditMode(true);
    resizeChatInput();
    byId("chat-input").focus();
    notice("Edit the prompt and send it to replace this turn's answer in the current conversation.");
  }

  function cancelEditingSavedMessage() {
    if (!editingConversationMessage) return;
    byId("chat-input").value = editingConversationMessage.previousDraft;
    byId("chat-input").readOnly = Boolean(pendingBranchTurn);
    pendingImages = editingConversationMessage.previousImages;
    pendingLibraryDocs = editingConversationMessage.previousLibraryDocs;
    const previousGenerationOptions = editingConversationMessage.previousGenerationOptions;
    editingConversationMessage = null;
    branchOperationRetry = null;
    restoreMessageGenerationOptions(previousGenerationOptions);
    setComposerEditMode(false);
    renderPendingImages();
    resizeChatInput();
    notice("");
  }

  async function createBranchAndResubmit(operation, userMessage, editedText = null, skipConfirmation = false) {
    if (branchCreationInProgress) return;
    if (!activeConversationId || !userMessage?.messageId) return;
    if (chatSubmissionInProgress || chatRequestInProgress || conversationLoadPending || imageReadInProgress || libraryReadInProgress || modelStateChangeInProgress) {
      notice("Wait for the current chat, attachment, or model lifecycle operation to finish before creating a branch.");
      return;
    }
    const operationLabel = "edit this prompt";
    if (!skipConfirmation && !await window.betterVRAMdConfirmation.confirm(
      "Create a new conversation to " + operationLabel
      + "? The original conversation and its later messages will remain unchanged.",
      {title: "Create conversation branch", confirmLabel: "Create branch"}
    )) return;
    branchCreationInProgress = true;
    setBranchCreationControls(true);

    const savedOptions = userMessage.generationOptions || {};
    const maxTokens = Number(byId("chat-max-tokens").value);
    const temperature = Number(byId("chat-temperature").value);
    const topP = Number(byId("chat-top-p").value);
    if (!Number.isInteger(maxTokens) || maxTokens < 1 || maxTokens >= selectedChatContextSize()) {
      branchCreationInProgress = false;
      setBranchCreationControls(false);
      notice("Max tokens must be a positive integer smaller than the configured context size (" + selectedChatContextSize() + ").");
      return;
    }
    if (!Number.isFinite(temperature) || temperature < 0 || temperature > 2) {
      branchCreationInProgress = false;
      setBranchCreationControls(false);
      notice("Temperature must be between 0 and 2.");
      return;
    }
    if (!Number.isFinite(topP) || topP < 0.01 || topP > 1) {
      branchCreationInProgress = false;
      setBranchCreationControls(false);
      notice("Top-p must be between 0.01 and 1.");
      return;
    }
    try {
      const queue = await api("/v1/queue");
      if (number(queue.queued) > 0 || number(queue.running) > 0) {
        branchCreationInProgress = false;
        setBranchCreationControls(false);
        notice("Wait for queued or running requests to finish before creating a conversation branch.");
        return;
      }
    } catch (error) {
      branchCreationInProgress = false;
      setBranchCreationControls(false);
      notice("Could not verify the inference queue: " + formatError(error));
      return;
    }

    const sourceConversationId = activeConversationId;
    const sourceConversationTitle = conversationRows.find(
      (conversation) => conversation.id === sourceConversationId
    )?.title || "the original conversation";
    const picker = byId("chat-model");
    const modelName = picker.value
      || latestStatus.active_model
      || latestStatus.default_model
      || savedOptions.model;
    if (!modelName) {
      branchCreationInProgress = false;
      setBranchCreationControls(false);
      notice("Select a registered model before creating a conversation branch.");
      return;
    }
    const capabilities = modelCapabilitiesByName.get(modelName);
    const supportsThinking = supportsPerRequestThinking(capabilities);
    const generationOptions = {
      model: modelName,
      max_tokens: maxTokens,
      temperature,
      top_p: topP,
      top_k: Number(byId("chat-top-k").value),
      reasoning_budget_tokens: Number(byId("chat-reasoning-budget").value),
      ...(supportsThinking ? {thinking: byId("chat-thinking").checked} : {}),
    };
    const operationFingerprint = JSON.stringify({
      source_conversation_id: sourceConversationId,
      operation,
      message_id: userMessage.messageId,
      content: operation === "edit" ? String(editedText || "") : null,
      generation_options: generationOptions,
    });
    const operationId = branchOperationRetry?.fingerprint === operationFingerprint
      ? branchOperationRetry.operationId
      : (typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : "branch-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2));
    branchOperationRetry = {fingerprint: operationFingerprint, operationId};
    const payload = {
      operation,
      message_id: userMessage.messageId,
      operation_id: operationId,
      generation_options: generationOptions,
    };
    payload.content = String(editedText || "");
    const actionButtons = byId("chat-messages").querySelectorAll(
      "button[data-edit-message], button[data-regenerate-request-id]"
    );
    actionButtons.forEach((button) => { button.disabled = true; });
    let createdBranch = null;
    try {
      const result = await api(
        "/v1/conversations/" + encodeURIComponent(sourceConversationId) + "/branches",
        {method: "POST", body: JSON.stringify(payload)}
      );
      createdBranch = result.data || null;
      if (!createdBranch?.id) {
        throw new Error("The branch API returned no conversation ID.");
      }
      await refreshConversationHistory();
      await loadSavedConversation(createdBranch.id, true);
      if (activeConversationId !== createdBranch.id) {
        throw new Error("The new conversation was created, but could not be opened.");
      }
      const branchUserMessage = [...chatHistory].reverse().find(
        (message) => message.role === "user"
      );
      if (!branchUserMessage?.clientMessageId) {
        throw new Error("The new branch is missing its resumable prompt metadata.");
      }
      chatHistory = chatHistory.filter(
        (message) => message.messageId !== branchUserMessage.messageId
      );
      pendingBranchTurn = {message: branchUserMessage};
      editingConversationMessage = null;
      setComposerEditMode(false);
      restoreMessageAttachments(branchUserMessage.content);
      restoreMessageGenerationOptions(branchUserMessage.generationOptions);
      byId("chat-input").value = String(editedText || "");
      byId("chat-input").readOnly = true;
      resizeChatInput();
      notice("New edited conversation based on “" + sourceConversationTitle + "”. Submitting the corrected prompt…");
      branchCreationInProgress = false;
      setBranchCreationControls(false);
      branchOperationRetry = null;
      byId("chat-form").requestSubmit();
    } catch (error) {
      branchCreationInProgress = false;
      setBranchCreationControls(false);
      const detail = formatError(error);
      notice(createdBranch
        ? "The branch was created, but could not be opened. It remains available in conversation history. " + detail
        : "Could not create conversation branch: " + detail);
      if (editingConversationMessage) setComposerEditMode(true);
      await refreshConversationHistory();
    } finally {
      if (branchCreationInProgress) {
        branchCreationInProgress = false;
        if (!chatRequestInProgress) setBranchCreationControls(false);
      }
      actionButtons.forEach((button) => { button.disabled = false; });
    }
  }

  async function createAssistantAnswerBranch(messageId) {
    if (branchCreationInProgress || !activeConversationId || !messageId) return;
    if (chatSubmissionInProgress || chatRequestInProgress || conversationLoadPending
      || imageReadInProgress || libraryReadInProgress || modelStateChangeInProgress) {
      notice("Wait for the current chat, attachment, or model lifecycle operation to finish before creating a branch.");
      return;
    }
    const answer = chatHistory.find(
      (message) => message.role === "assistant" && message.messageId === messageId
    );
    if (!answer || typeof answer.content !== "string" || !answer.content.trim()) return;
    if (!await window.betterVRAMdConfirmation.confirm(
      "Create a new conversation from this answer? The original conversation and its later messages will remain unchanged.",
      {title: "Branch from this answer", confirmLabel: "Create branch"}
    )) return;

    branchCreationInProgress = true;
    setBranchCreationControls(true);
    const sourceConversationId = activeConversationId;
    const sourceTitle = conversationRows.find(
      (conversation) => conversation.id === sourceConversationId
    )?.title || "the original conversation";
    const draft = byId("chat-input").value;
    const draftImages = pendingImages.slice();
    const draftLibraryDocs = pendingLibraryDocs.slice();
    const operationFingerprint = JSON.stringify({
      source_conversation_id: sourceConversationId,
      operation: "assistant",
      message_id: messageId,
    });
    const operationId = branchOperationRetry?.fingerprint === operationFingerprint
      ? branchOperationRetry.operationId
      : (typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : "branch-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2));
    branchOperationRetry = {fingerprint: operationFingerprint, operationId};
    let createdBranch = null;
    try {
      const queue = await api("/v1/queue");
      if (number(queue.queued) > 0 || number(queue.running) > 0) {
        throw new Error("Wait for queued or running requests to finish before creating a conversation branch.");
      }
      const result = await api(
        "/v1/conversations/" + encodeURIComponent(sourceConversationId) + "/branches",
        {
          method: "POST",
          body: JSON.stringify({
            operation: "assistant",
            message_id: messageId,
            operation_id: operationId,
          }),
        }
      );
      createdBranch = result.data || null;
      if (!createdBranch?.id) throw new Error("The branch API returned no conversation ID.");
      await refreshConversationHistory();
      await loadSavedConversation(createdBranch.id, true);
      if (activeConversationId !== createdBranch.id) {
        throw new Error("The new conversation was created, but could not be opened.");
      }
      pendingBranchTurn = null;
      editingConversationMessage = null;
      setComposerEditMode(false);
      pendingImages = draftImages;
      pendingLibraryDocs = draftLibraryDocs;
      byId("chat-input").value = draft;
      byId("chat-input").readOnly = false;
      renderPendingImages();
      resizeChatInput();
      notice("New conversation branched from “" + sourceTitle + "”. The original remains unchanged.");
      branchOperationRetry = null;
    } catch (error) {
      const detail = formatError(error);
      notice(createdBranch
        ? "The branch was created, but could not be opened. It remains available in conversation history. " + detail
        : "Could not create conversation branch: " + detail);
      await refreshConversationHistory();
    } finally {
      branchCreationInProgress = false;
      setBranchCreationControls(false);
    }
  }

  async function editSavedMessageAndResubmit(userMessage, editedText, preserveFollowingAsBackup) {
    if (branchCreationInProgress || !activeConversationId || !userMessage?.messageId) return;
    if (chatSubmissionInProgress || chatRequestInProgress || conversationLoadPending || imageReadInProgress || libraryReadInProgress || modelStateChangeInProgress) {
      notice("Wait for the current chat, attachment, or model lifecycle operation to finish before editing.");
      return;
    }
    branchCreationInProgress = true;
    setBranchCreationControls(true);
    try {
      const queue = await api("/v1/queue");
      if (number(queue.queued) > 0 || number(queue.running) > 0) {
        throw new Error("Wait for queued or running requests to finish before editing conversation history.");
      }
      const maxTokens = Number(byId("chat-max-tokens").value);
      const temperature = Number(byId("chat-temperature").value);
      const topP = Number(byId("chat-top-p").value);
      const selectedContextSize = selectedChatContextSize();
      if (!Number.isInteger(maxTokens) || maxTokens < 1 || maxTokens >= selectedContextSize) {
        throw new Error("Max tokens must be a positive integer smaller than the configured context size (" + selectedContextSize + ").");
      }
      if (!Number.isFinite(temperature) || temperature < 0 || temperature > 2) {
        throw new Error("Temperature must be between 0 and 2.");
      }
      if (!Number.isFinite(topP) || topP <= 0 || topP > 1) {
        throw new Error("Top-p must be greater than 0 and no greater than 1.");
      }
      const modelName = byId("chat-model").value
        || latestStatus.active_model
        || latestStatus.default_model;
      if (!modelName) throw new Error("Select a registered model before editing this prompt.");
      const capabilities = modelCapabilitiesByName.get(modelName);
      const generationOptions = {
        model: modelName,
        max_tokens: maxTokens,
        temperature,
        top_p: topP,
        top_k: Number(byId("chat-top-k").value),
        reasoning_budget_tokens: Number(byId("chat-reasoning-budget").value),
        ...(supportsPerRequestThinking(capabilities)
          ? {thinking: byId("chat-thinking").checked} : {}),
      };
      const conversationId = activeConversationId;
      const result = await api(
        "/v1/conversations/" + encodeURIComponent(conversationId) + "/edit",
        {
          method: "POST",
          body: JSON.stringify({
            message_id: userMessage.messageId,
            content: String(editedText || ""),
            preserve_following_as_backup: preserveFollowingAsBackup,
            generation_options: generationOptions,
          }),
        }
      );
      const edited = result.data;
      if (!edited?.client_message_id) {
        throw new Error("The edit API returned no resumable prompt identity.");
      }
      editingConversationMessage = null;
      branchOperationRetry = null;
      setComposerEditMode(false);
      branchCreationInProgress = false;
      setBranchCreationControls(false);
      await loadSavedConversation(conversationId, true, "replace");
      if (activeConversationId !== conversationId) {
        throw new Error("The edited conversation could not be reopened.");
      }
      const prompt = [...chatHistory].reverse().find(
        (message) => message.role === "user"
          && message.clientMessageId === edited.client_message_id
      );
      if (!prompt) throw new Error("The edited prompt is missing from the restored conversation.");
      chatHistory = chatHistory.filter((message) => message.messageId !== prompt.messageId);
      pendingBranchTurn = {message: prompt};
      setComposerEditMode(false);
      restoreMessageAttachments(prompt.content);
      restoreMessageGenerationOptions(prompt.generationOptions);
      byId("chat-input").value = String(editedText || "");
      byId("chat-input").readOnly = true;
      resizeChatInput();
      notice(preserveFollowingAsBackup
        ? "Following messages were cleared and saved as one backup. Generating the edited continuation…"
        : "Prompt updated. Generating the replacement answer…");
      byId("chat-form").requestSubmit();
    } catch (error) {
      branchCreationInProgress = false;
      setBranchCreationControls(false);
      if (editingConversationMessage) setComposerEditMode(true);
      notice("Could not edit this conversation: " + formatError(error));
    } finally {
      if (branchCreationInProgress) {
        branchCreationInProgress = false;
        if (!chatRequestInProgress) setBranchCreationControls(false);
      }
    }
  }

  function renderAssistantAttemptSelectors(area) {
    const groups = new Map();
    for (const node of area.querySelectorAll(
      ".chat-message.assistant[data-source-user-message-id]:not(.chat-attempt-frame)"
    )) {
      const key = node.dataset.sourceUserMessageId;
      if (!key) continue;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(node);
    }
    for (const [key, nodes] of groups) {
      if (nodes.length < 2 && !nodes[0].closest(".chat-attempt-frame")) continue;
      let frame = nodes[0].closest(".chat-attempt-frame");
      if (!frame) {
        frame = document.createElement("div");
        frame.className = "chat-message assistant chat-attempt-frame";
        frame.dataset.sourceUserMessageId = key;
        nodes[0].before(frame);
      }
      for (const node of nodes) {
        node.classList.add("chat-attempt-panel");
        if (node.parentElement !== frame) frame.appendChild(node);
      }
      frame.querySelectorAll(".chat-attempt-selector").forEach((selector) => selector.remove());
      const panels = [...frame.querySelectorAll(":scope > .chat-attempt-panel")];
      if (!panels.length) continue;
      panels.sort((left, right) => {
        const a = Number(left.dataset.requestId);
        const b = Number(right.dataset.requestId);
        return Number.isFinite(a) && Number.isFinite(b) ? a - b : panels.indexOf(left) - panels.indexOf(right);
      });
      const selected = panels[panels.length - 1];
      panels.forEach((panel) => { panel.hidden = panel !== selected; });
      const selector = document.createElement("div");
      selector.className = "chat-attempt-selector";
      selector.setAttribute("role", "group");
      selector.setAttribute("aria-label", "Answer attempts");
      panels.forEach((panel, index) => {
        const button = addText(selector, "button", String(index + 1), "chat-attempt-button");
        button.type = "button";
        button.setAttribute("aria-pressed", String(panel === selected));
        button.title = "Show answer attempt " + (index + 1) + " of " + panels.length;
        button.addEventListener("click", () => {
          panels.forEach((visiblePanel) => { visiblePanel.hidden = visiblePanel !== panel; });
          selector.querySelectorAll(".chat-attempt-button").forEach((choice, choiceIndex) => {
            choice.setAttribute("aria-pressed", String(choiceIndex === index));
          });
        });
      });
      frame.appendChild(selector);
    }
  }

  function conversationTimestamp(value) {
    const timestamp = Number(value);
    if (!Number.isFinite(timestamp) || timestamp <= 0) return "Saved";
    return new Date(timestamp * 1000).toLocaleString();
  }

  function historyGroupLabel(timestamp) {
    const date = new Date(Number(timestamp || 0) * 1000);
    if (!Number.isFinite(date.getTime()) || !Number(timestamp)) return "Older";
    const now = new Date();
    // Compare local calendar dates via UTC ordinals so daylight-saving
    // transitions cannot shift a conversation into the wrong recency group.
    const day = Math.floor(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / 86400000);
    const itemDay = Math.floor(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86400000);
    const days = day - itemDay;
    if (days <= 0) return "Today";
    if (days === 1) return "Yesterday";
    if (days < 7) return "Previous 7 days";
    if (date.getFullYear() === now.getFullYear() && date.getMonth() === now.getMonth()) return "Earlier this month";
    return date.getFullYear() === now.getFullYear() ? "Earlier this year" : String(date.getFullYear());
  }

  function createSidebarConversationRow(conversation, {current = false, pinnedGroup = false} = {}) {
    const inCurrent = current || pinnedGroup;
    const row = addText(
      byId(inCurrent ? "sidebar-current-chats" : "sidebar-recent-chats"),
      "div",
      "",
      "sidebar-recent-row"
    );
    const open = addText(
      row,
      "button",
      conversation.title || "New chat",
      "sidebar-recent-item"
    );
    open.type = "button";
    open.dataset.loadConversation = conversation.id;
    open.title = conversation.title || "New chat";
    open.classList.toggle("is-active", conversation.id === activeConversationId);
    if (conversation.id === activeConversationId) open.setAttribute("aria-current", "page");

    const activity = conversationActivity[conversation.id];
    const activityStatus = activity?.running > 0
      ? "working" : activity?.queued > 0 ? "queued" : null;
    if (activityStatus) {
      const indicator = addText(row, "span", "", "sidebar-activity-indicator is-" + activityStatus);
      const activityLabel = activityStatus === "working"
        ? "Generating response" : "Waiting in inference queue";
      indicator.setAttribute("role", "img");
      indicator.setAttribute("aria-label", activityLabel);
      indicator.title = activityLabel;
      const activityIcon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      activityIcon.setAttribute("viewBox", "0 0 24 24");
      activityIcon.setAttribute("aria-hidden", "true");
      activityIcon.classList.add("ui-icon");
      if (activityStatus === "queued") {
        const clockFace = document.createElementNS("http://www.w3.org/2000/svg", "circle");
        clockFace.setAttribute("cx", "12");
        clockFace.setAttribute("cy", "12");
        clockFace.setAttribute("r", "9");
        const clockHands = document.createElementNS("http://www.w3.org/2000/svg", "path");
        clockHands.setAttribute("d", "M12 7v5l3 2");
        activityIcon.append(clockFace, clockHands);
      } else {
        const spinner = document.createElementNS("http://www.w3.org/2000/svg", "path");
        spinner.setAttribute("d", "M12 2a10 10 0 1 0 10 10");
        activityIcon.appendChild(spinner);
      }
      for (const shape of activityIcon.children) {
        shape.setAttribute("fill", "none");
        shape.setAttribute("stroke", "currentColor");
        shape.setAttribute("stroke-width", "2");
        shape.setAttribute("stroke-linecap", "round");
        shape.setAttribute("stroke-linejoin", "round");
      }
      indicator.appendChild(activityIcon);
    }

    const pinned = conversation.pinned === true;
    const pin = addText(row, "button", "", "sidebar-recent-pin");
    pin.classList.toggle("is-pinned", pinned);
    const pinIcon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    pinIcon.setAttribute("viewBox", "0 0 24 24");
    pinIcon.setAttribute("aria-hidden", "true");
    pinIcon.classList.add("ui-icon");
    const pinPath = document.createElementNS("http://www.w3.org/2000/svg", "path");
    pinPath.setAttribute("d", "M12 17v5");
    pinIcon.appendChild(pinPath);
    const pinBody = document.createElementNS("http://www.w3.org/2000/svg", "path");
    pinBody.setAttribute("d", "M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z");
    pinIcon.appendChild(pinBody);
    for (const path of [pinPath, pinBody]) {
      path.setAttribute("fill", "none");
      path.setAttribute("stroke", "currentColor");
      path.setAttribute("stroke-width", "2");
      path.setAttribute("stroke-linecap", "round");
      path.setAttribute("stroke-linejoin", "round");
    }
    pin.appendChild(pinIcon);
    pin.type = "button";
    pin.dataset.pinConversation = conversation.id;
    pin.setAttribute("aria-label", (pinned ? "Unpin " : "Pin ") + (conversation.title || "conversation"));
    pin.title = pinned ? "Unpin conversation" : "Pin conversation";
    pin.setAttribute("aria-pressed", String(pinned));

    const rename = addText(row, "button", "", "sidebar-recent-rename");
    rename.type = "button";
    rename.dataset.renameConversation = conversation.id;
    rename.setAttribute("aria-label", "Rename " + (conversation.title || "conversation"));
    rename.title = "Rename conversation";
    const renameIcon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    renameIcon.setAttribute("viewBox", "0 0 24 24");
    renameIcon.setAttribute("aria-hidden", "true");
    renameIcon.classList.add("ui-icon");
    const renamePath = document.createElementNS("http://www.w3.org/2000/svg", "path");
    renamePath.setAttribute("d", "m16 4 4 4M4 20l4.2-.8L19 8.4a2.1 2.1 0 0 0-3-3L5.2 16.2 4 20z");
    renamePath.setAttribute("fill", "none");
    renamePath.setAttribute("stroke", "currentColor");
    renamePath.setAttribute("stroke-width", "1.8");
    renamePath.setAttribute("stroke-linecap", "round");
    renamePath.setAttribute("stroke-linejoin", "round");
    renameIcon.appendChild(renamePath);
    rename.appendChild(renameIcon);

    const remove = addText(row, "button", "", "sidebar-recent-delete");
    remove.type = "button";
    remove.dataset.deleteSidebarConversation = conversation.id;
    remove.setAttribute("aria-label", "Delete " + (conversation.title || "conversation"));
    remove.title = "Delete conversation";
    const deleteIcon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    deleteIcon.setAttribute("viewBox", "0 0 24 24");
    deleteIcon.setAttribute("aria-hidden", "true");
    deleteIcon.classList.add("ui-icon");
    const deletePath = document.createElementNS("http://www.w3.org/2000/svg", "path");
    deletePath.setAttribute("d", "M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m4 4v5m4-5v5");
    deleteIcon.appendChild(deletePath);
    remove.appendChild(deleteIcon);
    return row;
  }

  function renderSidebarRecentChats() {
    const currentArea = byId("sidebar-current-chats");
    const recentArea = byId("sidebar-recent-chats");
    if (!currentArea || !recentArea) return;
    currentArea.replaceChildren();
    recentArea.replaceChildren();

    const currentConversation = conversationRows.find((item) => item.id === activeConversationId);
    if (!activeConversationId || (!currentConversation && !conversationHistoryLoaded)) {
      const row = addText(currentArea, "div", "", "sidebar-recent-row");
      const currentEntry = addText(
        row, "button", "New chat",
        "sidebar-nav-item sidebar-current-chat-entry sidebar-recent-item"
      );
      currentEntry.id = "sidebar-current-chat-entry";
      currentEntry.type = "button";
      currentEntry.dataset.viewTarget = "chat";
      currentEntry.title = "Current unsaved conversation";
      const chatViewActive = !byId("view-chat").hidden;
      currentEntry.classList.toggle("is-active", chatViewActive);
      if (chatViewActive) currentEntry.setAttribute("aria-current", "page");
    }

    // Current membership is explicit and persistent: only pinned chats live
    // here. Selecting an unpinned Recent chat changes its active styling but
    // does not promote it or disturb either list's recency order.
    const currentRows = conversationRows
      .filter((conversation) => conversation.pinned === true)
      .sort((left, right) => (
        Number(right.updated_at || 0) - Number(left.updated_at || 0)
        || String(left.id).localeCompare(String(right.id))
      ));
    for (const conversation of currentRows) {
      createSidebarConversationRow(conversation, {current: true, pinnedGroup: true});
    }
    byId("sidebar-current-count").textContent = String(currentRows.length + (!activeConversationId ? 1 : 0));
    const deleteCurrent = byId("sidebar-current-delete-all");
    if (deleteCurrent) {
      deleteCurrent.disabled = currentRows.length === 0;
      deleteCurrent.title = currentRows.length
        ? "Delete all " + currentRows.length + " Current chats"
        : "No saved Current chats to delete";
    }

    const recent = conversationRows
      .filter((conversation) => conversation.pinned !== true)
      .sort((left, right) => (
        Number(right.updated_at || 0) - Number(left.updated_at || 0)
        || String(left.id).localeCompare(String(right.id))
      ))
      .slice(0, 5);
    byId("sidebar-recent-count").textContent = String(recent.length);
    if (!recent.length) {
      addText(recentArea, "p", conversationHistoryLoaded ? "No recent conversations" : "Loading…", "sidebar-empty");
      return;
    }
    for (const conversation of recent) createSidebarConversationRow(conversation);
  }

  function renderConversationHistory() {
    renderSidebarRecentChats();
    const area = byId("conversation-history");
    area.replaceChildren();
    const query = historySearchQuery.trim().toLocaleLowerCase();
    const filtered = conversationRows.filter((conversation) =>
      String(conversation.title || "New chat").toLocaleLowerCase().includes(query)
    ).sort((left, right) => Number(right.updated_at || 0) - Number(left.updated_at || 0));
    byId("history-count").textContent = query
      ? filtered.length + " matching · " + conversationRows.length + " loaded"
      : conversationRows.length + (conversationHistoryHasMore ? "+" : "") + " conversations loaded";
    byId("history-load-more").hidden = !conversationHistoryHasMore;
    const selectedCount = historySelectedConversationIds.size;
    const deleteSelected = byId("history-delete-selected");
    const selectAll = byId("history-select-all");
    if (deleteSelected) {
      deleteSelected.hidden = selectedCount === 0;
      deleteSelected.disabled = selectedCount === 0;
      deleteSelected.textContent = selectedCount
        ? "Delete selected (" + selectedCount + ")"
        : "Delete selected";
    }
    if (selectAll) {
      const visibleIds = filtered.map((conversation) => conversation.id);
      const selectedVisible = visibleIds.filter((id) => historySelectedConversationIds.has(id)).length;
      selectAll.checked = visibleIds.length > 0 && selectedVisible === visibleIds.length;
      selectAll.indeterminate = selectedVisible > 0 && selectedVisible < visibleIds.length;
      selectAll.disabled = visibleIds.length === 0;
    }
    if (!filtered.length) {
      addText(area, "p", conversationRows.length
        ? "No conversations match that search." : "No saved conversations yet.", "sidebar-empty");
      return;
    }
    const groups = new Map();
    for (const conversation of filtered) {
      const label = historyGroupLabel(conversation.updated_at);
      if (!groups.has(label)) groups.set(label, []);
      groups.get(label).push(conversation);
    }
    for (const [label, rows] of groups) {
      const group = addText(area, "section", "", "history-group");
      const heading = addText(group, "h3", "", "history-group-heading");
      const groupSelectLabel = addText(heading, "label", "", "history-group-select-label");
      const groupSelect = document.createElement("input");
      groupSelect.type = "checkbox";
      groupSelect.className = "conversation-select history-group-select";
      groupSelect.dataset.selectHistoryGroup = label;
      const groupSelectedCount = rows.filter((conversation) =>
        historySelectedConversationIds.has(conversation.id)
      ).length;
      groupSelect.checked = rows.length > 0 && groupSelectedCount === rows.length;
      groupSelect.indeterminate = groupSelectedCount > 0 && groupSelectedCount < rows.length;
      groupSelect.disabled = rows.length === 0;
      groupSelect.setAttribute("aria-label", "Select all conversations in " + label);
      groupSelectLabel.appendChild(groupSelect);
      groupSelectLabel.appendChild(document.createTextNode(label));
      for (const conversation of rows) {
        const row = addText(group, "div", "", "conversation-row");
        const selectLabel = addText(row, "label", "", "conversation-select-label");
        const select = document.createElement("input");
        select.type = "checkbox";
        select.className = "conversation-select";
        select.dataset.selectConversation = conversation.id;
        select.checked = historySelectedConversationIds.has(conversation.id);
        select.setAttribute("aria-label", "Select " + (conversation.title || "conversation"));
        selectLabel.appendChild(select);
        const open = addText(row, "button", conversation.title || "New chat", "conversation-item");
        open.type = "button";
        open.dataset.previewConversation = conversation.id;
        open.setAttribute("aria-controls", "history-preview-panel");
        open.setAttribute("aria-pressed", String(conversation.id === historyPreviewConversationId));
        open.classList.toggle("is-preview", conversation.id === historyPreviewConversationId);
        addText(open, "small", String(conversation.message_count || 0) + " messages · " + conversationTimestamp(conversation.updated_at));
        if (conversation.parent_conversation_id) {
          const parent = conversationRows.find((item) => item.id === conversation.parent_conversation_id);
          addText(open, "small", "Based on: " + (parent?.title || "another conversation"));
        }
        const actions = addText(row, "div", "", "conversation-actions");
        const rename = addText(actions, "button", "Rename", "conversation-action");
        rename.type = "button";
        rename.dataset.renameConversation = conversation.id;
        rename.setAttribute("aria-label", "Rename " + (conversation.title || "conversation"));
        const summary = addText(actions, "button", "Summaries", "conversation-action");
        summary.type = "button";
        summary.dataset.summaryConversation = conversation.id;
        summary.setAttribute("aria-label", "View per-message summaries for " + (conversation.title || "conversation"));
        const remove = addText(actions, "button", "Delete", "conversation-action danger");
        remove.type = "button";
        remove.dataset.deleteConversation = conversation.id;
        remove.setAttribute("aria-label", "Delete " + (conversation.title || "conversation"));
      }
    }
  }

  function closeContextSummary({restoreFocus = true} = {}) {
    contextSummaryLoadSequence += 1;
    const modal = byId("context-summary-modal");
    if (modal) modal.hidden = true;
    contextSummaryConversationId = null;
    if (restoreFocus && contextSummaryReturnFocus?.isConnected) {
      contextSummaryReturnFocus.focus();
    }
    contextSummaryReturnFocus = null;
  }

  async function openContextSummary(conversationId, trigger = null) {
    const sequence = ++contextSummaryLoadSequence;
    contextSummaryConversationId = conversationId;
    const modal = byId("context-summary-modal");
    const content = byId("context-summary-content");
    const row = conversationRows.find((item) => item.id === conversationId);
    contextSummaryReturnFocus = trigger || document.activeElement;
    byId("context-summary-title").textContent = "Conversation summaries";
    byId("context-summary-subtitle").textContent = row?.title || "Conversation";
    byId("context-summary-status").textContent = "Loading saved conversation summaries…";
    content.replaceChildren();
    modal.hidden = false;
    modal.querySelector(".context-summary-dialog")?.focus();

    if (!conversationId) {
      byId("context-summary-status").textContent =
        "Save a message in this conversation before inspecting its summaries.";
      return;
    }
    try {
      const result = await api(
        "/v1/conversations/" + encodeURIComponent(conversationId) + "/message-summaries"
      );
      if (sequence !== contextSummaryLoadSequence) return;
      renderContextMessageSummaries(result.data);
    } catch (error) {
      if (sequence !== contextSummaryLoadSequence) return;
      byId("context-summary-status").textContent =
        "Could not load per-message summaries: " + formatError(error);
    }
  }

  function formatSummarySourceContent(content) {
    if (typeof content === "string") return content;
    if (content && typeof content === "object") {
      if (typeof content.text === "string") return content.text;
      if (typeof content.partial_text === "string") return content.partial_text;
      return "";
    }
    return content == null ? "" : String(content);
  }

  function renderToolCallSummaryCards(parent, toolCalls) {
    for (const toolCall of toolCalls) {
      const card = addText(parent, "article", "", "context-message-summary-card context-tool-call-summary-card");
      const heading = addText(card, "div", "", "context-message-summary-heading");
      addText(
        heading,
        "h3",
        "Tool call · " + String(toolCall.tool_name || "Tool") + " · " + String(toolCall.tool_call_id || "call"),
        "context-message-summary-identity"
      );
      const status = addText(heading, "span", "saved", "context-message-summary-status status-saved");
      status.setAttribute("aria-label", "Tool-call JSON summary status: saved");
      addText(card, "pre", typeof toolCall.summary === "string" ? toolCall.summary : JSON.stringify(toolCall.call || {}, null, 2), "context-message-summary-body");
      addText(
        card,
        "p",
        "Tool event: " + String(toolCall.tool_event_id || "unavailable")
          + " · Status: " + String(toolCall.tool_status || "unknown"),
        "context-message-summary-meta"
      );
    }
  }

  function renderContextMessageSummaries(result) {
    const content = byId("context-summary-content");
    content.replaceChildren();
    const messages = Array.isArray(result?.messages) ? result.messages : [];
    const toolCalls = Array.isArray(result?.tool_calls) ? result.tool_calls : [];
    const toolCallsByPosition = new Map();
    for (const toolCall of toolCalls) {
      const position = Number.isInteger(toolCall.assistant_position)
        ? toolCall.assistant_position
        : Number.isInteger(toolCall.request_position)
          ? toolCall.request_position
          : null;
      if (position === null) continue;
      if (!toolCallsByPosition.has(position)) toolCallsByPosition.set(position, []);
      toolCallsByPosition.get(position).push(toolCall);
    }
    const saved = Number(result?.saved_count) || 0;
    const missing = Number(result?.missing_count) || 0;
    const stale = Number(result?.stale_count) || 0;
    byId("context-summary-title").textContent = "Conversation summaries";
    const statusParts = [
      saved + " message summaries saved",
      missing + " missing",
      stale + " stale"
    ];
    if (toolCalls.length) {
      statusParts.push(toolCalls.length + " Tool-call JSON summaries");
    }
    byId("context-summary-status").textContent = statusParts.join(" · ");

    addText(
      content,
      "p",
      "Read-only view of derived summaries. Each model-generated Tool call's JSON is saved when the call is dispatched. Tool-result summaries are transient context-management output and are not saved here. Original Tool calls and results remain unchanged.",
      "context-message-summary-explainer"
    );

    const messageSection = addText(content, "section", "", "context-message-summary-section");
    addText(messageSection, "h2", "Message summaries", "context-message-summary-section-title");
    if (!messages.length) {
      addText(messageSection, "p", "This conversation has no canonical user or assistant messages yet.", "context-summary-empty");
    }

    for (const message of messages) {
      const card = addText(messageSection, "article", "", "context-message-summary-card");
      const heading = addText(card, "div", "", "context-message-summary-heading");
      const identity = addText(
        heading,
        "h3",
        "#" + String((Number(message.position) || 0) + 1) + " · " + String(message.role || "message"),
        "context-message-summary-identity"
      );
      identity.setAttribute("title", "Canonical conversation message");
      const status = addText(
        heading,
        "span",
        String(message.status || "missing"),
        "context-message-summary-status status-" + String(message.status || "missing")
      );
      status.setAttribute("aria-label", "Summary status: " + String(message.status || "missing"));

      if (message.status === "saved" && typeof message.summary === "string" && message.summary.trim()) {
        addText(card, "div", message.summary, "context-message-summary-body");
        if (Number.isFinite(message.summary_updated_at)) {
          const updated = new Date(message.summary_updated_at * 1000);
          if (!Number.isNaN(updated.getTime())) {
            addText(card, "p", "Saved " + updated.toLocaleString(), "context-message-summary-meta");
          }
        }
      } else if (message.status === "stale") {
        addText(card, "p", "A summary record exists, but its source fingerprint no longer matches this message. It is not eligible for reuse.", "context-message-summary-empty");
      } else {
        addText(card, "p", "No per-message summary has been saved.", "context-message-summary-empty");
      }

      const source = addText(card, "details", "", "context-message-summary-source");
      addText(source, "summary", "Show original message");
      addText(source, "pre", formatSummarySourceContent(message.content));
      renderToolCallSummaryCards(messageSection, toolCallsByPosition.get(message.position) || []);
    }
  }

  byId("chat-summary-open").addEventListener("click", (event) => {
    void openContextSummary(activeConversationId, event.currentTarget);
  });
  byId("context-summary-close").addEventListener("click", () => closeContextSummary());
  byId("context-summary-modal").addEventListener("click", (event) => {
    if (event.target === byId("context-summary-modal")) closeContextSummary();
  });
  byId("context-summary-modal").addEventListener("keydown", (event) => {
    if (event.key !== "Tab") return;
    const dialog = byId("context-summary-modal").querySelector(".context-summary-dialog");
    const focusable = [...dialog.querySelectorAll(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )].filter((element) => !element.hidden);
    if (!focusable.length) {
      event.preventDefault();
      dialog.focus();
      return;
    }
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialog)) {
      event.preventDefault();
      first.focus();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !byId("context-summary-modal").hidden) {
      event.preventDefault();
      closeContextSummary();
    }
  });

  function closeHistoryPreview({restoreFocus = true, restoreScroll = true} = {}) {
    historyPreviewLoadSequence += 1;
    const returnConversationId = historyPreviewConversationId;
    historyPreviewConversationId = null;
    const panel = byId("history-preview-panel");
    if (panel) panel.hidden = true;
    byId("history-workspace")?.classList.remove("has-preview");
    renderConversationHistory();
    if (restoreFocus) {
      const refreshedTrigger = returnConversationId
        ? [...byId("conversation-history").querySelectorAll("button[data-preview-conversation]")]
          .find((button) => button.dataset.previewConversation === returnConversationId)
        : null;
      (refreshedTrigger || byId("history-search"))?.focus();
    }
    if (restoreScroll && historyPreviewScrollY !== null) {
      const scrollY = historyPreviewScrollY;
      historyPreviewScrollY = null;
      window.requestAnimationFrame(() => window.scrollTo(0, scrollY));
    } else if (!restoreScroll) {
      historyPreviewScrollY = null;
    }
  }

  async function openHistoryPreview(conversationId, trigger = null) {
    if (typeof conversationId !== "string" || !conversationId) return;
    const sequence = ++historyPreviewLoadSequence;
    historyPreviewConversationId = conversationId;
    if (historyPreviewScrollY === null) historyPreviewScrollY = window.scrollY;
    const panel = byId("history-preview-panel");
    const area = byId("history-preview-messages");
    const summary = conversationRows.find((item) => item.id === conversationId);
    panel.hidden = false;
    byId("history-workspace").classList.add("has-preview");
    byId("history-preview-title").textContent = summary?.title || "Conversation preview";
    byId("history-preview-subtitle").textContent = summary
      ? String(summary.message_count || 0) + " messages · " + conversationTimestamp(summary.updated_at)
      : "Loading conversation details…";
    byId("history-preview-status").textContent = "Loading conversation…";
    area.replaceChildren();
    renderConversationHistory();
    const refreshedTrigger = [...byId("conversation-history").querySelectorAll("button[data-preview-conversation]")]
      .find((button) => button.dataset.previewConversation === conversationId);
    refreshedTrigger?.focus();
    try {
      const result = await api("/v1/conversations/" + encodeURIComponent(conversationId));
      if (sequence !== historyPreviewLoadSequence) return;
      const conversation = result.data || {};
      byId("history-preview-title").textContent = conversation.title || summary?.title || "Conversation preview";
      byId("history-preview-subtitle").textContent =
        String((conversation.messages || []).length) + " messages · "
        + conversationTimestamp(conversation.updated_at || summary?.updated_at);
      const rendered = [];
      for (const saved of conversation.messages || []) {
        if (saved.role !== "user" && saved.role !== "assistant") continue;
        if (saved.role === "user") {
          const content = await hydrateConversationContent(conversationId, saved.content);
          if (sequence !== historyPreviewLoadSequence) return;
          rendered.push({
            role: "user",
            content,
            messageId: saved.id,
          });
          continue;
        }
        const savedContent = saved.content;
        let content = savedContent;
        let interruption = null;
        if (savedContent && typeof savedContent === "object" && !Array.isArray(savedContent)) {
          content = savedContent.text || savedContent.partial_text || "";
          if (savedContent.status === "failed" || savedContent.status === "cancelled") {
            interruption = savedContent.status;
            if (!(typeof content === "string" && content.trim())) {
              content = savedContent.status === "cancelled"
                ? "Generation cancelled." : "Generation failed.";
            }
          } else if (savedContent.status === "incomplete" || savedContent.status === "interrupted") {
            interruption = savedContent.status;
            if (!content) content = savedContent.status === "interrupted"
              ? "The application restarted before this turn completed."
              : "The model ended without a final answer.";
          } else if (!content && typeof savedContent.error === "string") {
            content = savedContent.error;
          }
        }
        rendered.push({
          role: "assistant",
          content,
          interruption,
          messageId: saved.id,
          requestId: saved.request_id ?? null,
          generationMetadata: saved.generation_metadata || null,
        });
      }
      if (sequence !== historyPreviewLoadSequence) return;
      area.replaceChildren();
      if (!rendered.length) {
        addText(area, "div", "This conversation is empty.", "chat-empty");
      } else {
        for (const message of rendered) {
          appendMessage(
            message.role,
            message.content,
            "",
            message.interruption || null,
            {
              targetArea: area,
              readOnly: true,
              messageId: message.messageId,
              requestId: message.requestId,
              generationMetadata: message.generationMetadata,
            },
          );
        }
      }
      renderConversationToolEvents(area, conversation.tool_events || []);
      byId("history-preview-status").textContent = "Read-only preview";
    } catch (error) {
      if (sequence !== historyPreviewLoadSequence) return;
      area.replaceChildren();
      addText(area, "p", "Could not load this conversation: " + formatError(error), "request-error");
      byId("history-preview-status").textContent = "Preview unavailable";
    }
  }

  async function refreshConversationHistory({append = false} = {}) {
    const loadSequence = ++conversationHistoryLoadSequence;
    const offset = append ? conversationHistoryOffset : 0;
    try {
      const result = await api("/v1/conversations?limit=50&offset=" + offset);
      if (loadSequence !== conversationHistoryLoadSequence) return;
      const incoming = Array.isArray(result.data) ? result.data : [];
      if (append) {
        const existing = new Set(conversationRows.map((item) => item.id));
        conversationRows.push(...incoming.filter((item) => !existing.has(item.id)));
      } else {
        conversationRows = incoming;
      }
      const knownConversationIds = new Set(conversationRows.map((item) => item.id));
      historySelectedConversationIds = new Set(
        [...historySelectedConversationIds].filter((id) => knownConversationIds.has(id))
      );
      conversationHistoryOffset = offset + incoming.length;
      conversationHistoryHasMore = Boolean(result.pagination?.has_more ?? incoming.length === 50);
      conversationHistoryLoaded = true;
      const activeConversation = conversationRows.find(
        (item) => item.id === activeConversationId
      );
      if (activeConversation && typeof activeConversation.title === "string") {
        activeConversationTitle = activeConversation.title;
      }
      updateChatHeader();
      renderConversationHistory();
    } catch (error) {
      if (loadSequence !== conversationHistoryLoadSequence) return;
      conversationHistoryLoaded = false;
      notice("Could not load conversation history: " + formatError(error));
    }
  }

  async function ensureActiveConversation(firstMessage) {
    if (activeConversationId) {
      await applyPendingNewChatToolOverrides();
      await applyPendingNewChatIntegrationSelections();
      return activeConversationId;
    }
    const title = String(firstMessage || "New chat").trim().replace(/\s+/g, " ").slice(0, 64) || "New chat";
    const result = await api("/v1/conversations", {
      method: "POST",
      body: JSON.stringify({title, pinned: true}),
    });
    activeConversationId = result.data.id;
    activeConversationHasBackup = false;
    activeConversationTitle = title;
    updateChatHeader();
    replaceWebNavigationState("chat");
    await applyPendingNewChatToolOverrides();
    await applyPendingNewChatIntegrationSelections();
    await refreshConversationHistory();
    return activeConversationId;
  }

  async function loadSavedConversation(conversationId, allowEditSwitch = false, navigationMode = "push") {
    if (branchCreationInProgress && !allowEditSwitch) {
      notice("Wait for the conversation branch operation to finish before switching chats.");
      return;
    }
    if (editingConversationMessage && !allowEditSwitch && conversationId !== activeConversationId) {
      notice("Finish or cancel the current prompt edit before changing conversations.");
      return;
    }
    if (imageReadInProgress || libraryReadInProgress) {
      notice("Wait for the current attachment read to finish before changing conversations.");
      return;
    }
    if (!releasePendingChatSubmissionForNavigation()) {
      notice("Wait for the message to finish preparing before changing conversations.");
      return;
    }
    void queueChatDraftSave(currentChatDraftScopeKey());
    const loadSequence = ++conversationLoadSequence;
    conversationLoadPending = true;
    try {
      const result = await api("/v1/conversations/" + encodeURIComponent(conversationId));
      if (loadSequence !== conversationLoadSequence) return;
      const conversation = result.data;
      activeConversationHasBackup = conversation.has_backup === true;
      refreshConversationImageAttachments(conversationId, conversation.messages || []);
      manualImageContextAttachmentIds.clear();
      renderImageContextPicker();
      const messages = [];
      const renderedMessages = [];
      let previousUserMessageId = null;
      // Hydrate all managed images before changing the visible transcript. If
      // the user selects another conversation while an image is being read,
      // the stale load is discarded without clearing or partially replacing chat.
      for (const saved of conversation.messages || []) {
        if (saved.role !== "user" && saved.role !== "assistant") continue;
        if (saved.role === "user") {
          const content = await hydrateConversationContent(conversationId, saved.content);
          if (loadSequence !== conversationLoadSequence) return;
          messages.push({
            role: "user",
            content,
            messageId: saved.id,
            clientMessageId: saved.client_message_id || null,
            requestId: saved.request_id ?? null,
            savedContent: saved.content,
            generationOptions: saved.generation_options || null,
          });
          renderedMessages.push({
            role: "user",
            content,
            messageId: saved.id,
            clientMessageId: saved.client_message_id || null,
            generationOptions: saved.generation_options || null,
          });
          previousUserMessageId = saved.id;
        } else {
          const savedContent = saved.content;
          let content = savedContent;
          let interruption = null;
          let incomplete = false;
          if (savedContent && typeof savedContent === "object" && !Array.isArray(savedContent)) {
            content = savedContent.text || savedContent.partial_text || "";
            if (savedContent.status === "failed" || savedContent.status === "cancelled") {
              interruption = savedContent.status;
              const hasPartialAnswer = typeof content === "string" && Boolean(content.trim());
              if (!hasPartialAnswer) {
                incomplete = true;
                content = savedContent.status === "cancelled"
                  ? "Generation cancelled." : "Generation failed.";
              }
            } else if (
              savedContent.status === "incomplete"
              || savedContent.status === "interrupted"
            ) {
              interruption = savedContent.status;
              incomplete = true;
              if (!content) content = "";
            } else if (!content && typeof savedContent.error === "string") {
              content = savedContent.error;
            }
          }
          if (incomplete && messages.length && messages[messages.length - 1].role === "user") {
            messages[messages.length - 1].incomplete = true;
          }
          messages.push({
            role: "assistant",
            content,
            messageId: saved.id,
            sourceUserMessageId: previousUserMessageId,
            ...(incomplete ? {incomplete: true} : {}),
            requestId: saved.request_id ?? null,
            generationMetadata: saved.generation_metadata || null,
          });
          renderedMessages.push({
            role: "assistant",
            content: incomplete && !(typeof content === "string" && content.trim())
              ? interruption === "interrupted"
                ? "The application restarted before this turn completed. You can continue this conversation."
                : "The model ended without a final answer. You can continue this conversation."
              : content,
            interruption,
            messageId: saved.id,
            sourceUserMessageId: previousUserMessageId,
            requestId: saved.request_id ?? null,
            generationMetadata: saved.generation_metadata || null,
          });
        }
      }
      if (loadSequence !== conversationLoadSequence) return;
      const area = byId("chat-messages");
      area.replaceChildren();
      if (!renderedMessages.length) {
        addText(area, "div", "This conversation is empty. Send a message to begin.", "chat-empty");
      } else {
        for (const message of renderedMessages) {
          if (message.role === "user") {
            if (
              conversation.backup_marker_message_id
              && message.messageId === conversation.backup_marker_message_id
            ) {
              const backupMarker = addText(area, "div", "", "chat-backup-marker");
              addText(backupMarker, "span", "Earlier continuation");
              const restoreButton = addText(backupMarker, "button", "Restore backup", "chat-message-action");
              restoreButton.type = "button";
              restoreButton.dataset.restoreConversationBackup = conversationId;
            }
            appendMessage("user", message.content, "", null, {
              messageId: message.messageId,
              clientMessageId: message.clientMessageId,
            });
          } else {
            appendMessage("assistant", message.content, message.thinking, message.interruption, {
              messageId: message.messageId,
              sourceUserMessageId: message.sourceUserMessageId,
              requestId: message.requestId,
              generationMetadata: message.generationMetadata,
              interruption: message.interruption,
            });
          }
        }
        renderAssistantAttemptSelectors(area);
      }
      renderConversationToolEvents(area, conversation.tool_events || []);
      activeConversationId = conversationId;
      pendingNewChatToolOverrides.clear();
      pendingNewChatIntegrationSelections.clear();
      newChatToolDefaultsPending = false;
      activeConversationTitle = String(conversation.title || "Conversation");
      await refreshChatToolSelector();
      updateChatHeader();
      chatComposerRevision += 1;
      chatHistory = messages;
      manualImageContextAttachmentIds.clear();
      renderImageContextPicker();
      attachActiveChatRequests(conversationId);
      pendingBranchTurn = null;
      const latestUserMessage = [...messages].reverse().find(
        (message) => message.role === "user"
      );
      if (latestUserMessage?.generationOptions) {
        restoreMessageGenerationOptions(latestUserMessage.generationOptions);
      } else {
        byId("chat-model").value = "";
      }
      generationSettingsModel = selectedChatModelName();
      restoreChatGenerationSettings(
        conversationId,
        generationSettingsModel,
        latestUserMessage?.generationOptions || null,
      );
      const lastMessage = messages[messages.length - 1];
      if (
        !allowEditSwitch
        && lastMessage?.role === "user"
        && lastMessage.clientMessageId === "branch-" + conversationId
        && lastMessage.requestId == null
      ) {
        pendingBranchTurn = {message: lastMessage};
        chatHistory = messages.slice(0, -1);
      }
      pendingImages = [];
      byId("chat-input").value = "";
      chatDraftRestoreEpoch += 1;
      byId("chat-image-input").value = "";
      byId("chat-file-input").value = "";
      pendingLibraryDocs = [];
      renderPendingImages();
      if (pendingBranchTurn) {
        restoreMessageAttachments(pendingBranchTurn.message.content);
        byId("chat-input").value =
          window.betterVRAMdMessageActions.messageTextForComposer(pendingBranchTurn.message.content);
        byId("chat-input").readOnly = true;
        setComposerEditMode(false);
      } else {
        byId("chat-input").readOnly = false;
        await restoreChatDraft(currentChatDraftScopeKey());
      }
      setComposerEditMode(Boolean(editingConversationMessage));
      byId("chat-context-note").hidden = true;
      byId("chat-context-note").textContent = "";
      renderConversationHistory();
      activateView("chat");
      if (navigationMode === "push") pushWebNavigationState("chat");
      else if (navigationMode === "replace") replaceWebNavigationState("chat");
      if (window.matchMedia("(max-width: 760px)").matches) {
        byId("app-shell").classList.remove("sidebar-open");
        byId("sidebar-toggle").setAttribute("aria-expanded", "false");
      }
      byId("chat-input").focus();
      notice(pendingBranchTurn
        ? "This branch has a saved prompt awaiting submission. Press Send to continue."
        : "");
    } catch (error) {
      if (loadSequence === conversationLoadSequence) {
        notice("Could not restore conversation: " + formatError(error));
      }
    } finally {
      if (loadSequence === conversationLoadSequence) conversationLoadPending = false;
    }
  }

  async function refreshLastTurnMessageActions(requestId = null, clientMessageId = null) {
    if (!activeConversationId) return;
    const conversationId = activeConversationId;
    const loadSequence = conversationLoadSequence;
    const historySnapshot = chatHistory;
    try {
      const result = await api("/v1/conversations/" + encodeURIComponent(conversationId));
      if (
        activeConversationId !== conversationId
        || conversationLoadSequence !== loadSequence
        || chatHistory !== historySnapshot
      ) return;
      const saved = (result.data.messages || []).filter(
        (message) => message.role === "user" || message.role === "assistant"
      );
      if (!saved.length) return;
      const assistantIndex = saved.findIndex(
        (message) => message.role === "assistant"
          && (
            (requestId != null && String(message.request_id ?? "") === String(requestId))
            || (
              clientMessageId
              && message.client_message_id === "assistant-" + clientMessageId
            )
          )
      );
      const selectedAssistantIndex = assistantIndex >= 0
        ? assistantIndex
        : clientMessageId
          ? -1
          : saved.map((message) => message.role).lastIndexOf("assistant");
      const savedAssistant = selectedAssistantIndex >= 0
        ? saved[selectedAssistantIndex] : null;
      const savedUser = savedAssistant
        ? saved.slice(0, selectedAssistantIndex).reverse()
          .find((message) => message.role === "user")
        : clientMessageId
          ? saved.find((message) => message.role === "user"
            && message.client_message_id === clientMessageId)
          : saved.filter((message) => message.role === "user").at(-1);
      if (!savedUser) return;

      const userMessage = [...chatHistory].reverse().find((message) =>
        message.role === "user"
        && (!savedUser.client_message_id || message.clientMessageId === savedUser.client_message_id)
      );
      const assistantMessage = savedAssistant
        ? [...chatHistory].reverse().find((message) =>
          message.role === "assistant"
          && (requestId == null || String(message.requestId ?? "") === String(requestId))
        )
        : null;
      if (userMessage) {
        userMessage.messageId = savedUser.id;
        userMessage.savedContent = savedUser.content;
        userMessage.generationOptions = savedUser.generation_options || null;
      }
      if (assistantMessage && savedAssistant) {
        assistantMessage.messageId = savedAssistant.id;
        assistantMessage.sourceUserMessageId = savedUser.id;
        assistantMessage.requestId = savedAssistant.request_id ?? null;
        assistantMessage.generationMetadata = savedAssistant.generation_metadata || null;
      }

      const userNodes = [...byId("chat-messages").querySelectorAll(".chat-message.user")];
      const assistantNodes = [...byId("chat-messages").querySelectorAll(".chat-message.assistant")];
      if (!userNodes.length) return;
      const userNode = userNodes.find((node) =>
        savedUser.client_message_id
        && node.dataset.clientMessageId === savedUser.client_message_id
      ) || userNodes[userNodes.length - 1];
      const assistantNode = savedAssistant
        ? assistantNodes.find((node) =>
          savedAssistant.request_id != null
          && node.dataset.requestId === String(savedAssistant.request_id)
        ) || assistantNodes[assistantNodes.length - 1]
        : null;
      updateMessageIdentity(userNode, "user", savedUser.id, null);
      if (assistantNode && savedAssistant) {
        assistantNode.dataset.sourceUserMessageId = savedUser.id;
        updateMessageIdentity(
          assistantNode, "assistant", savedAssistant.id, savedAssistant.request_id ?? null
        );
      }
      const userFooter = userNode.querySelector(".chat-message-footer");
      const assistantFooter = assistantNode?.querySelector(".chat-message-footer");
      if (userFooter && !userFooter.querySelector("[data-edit-message]")) {
        const button = addText(userFooter, "button", "Edit", "chat-message-action");
        button.type = "button";
        button.dataset.editMessage = savedUser.id;
        button.setAttribute("aria-label", "Edit this prompt in the current conversation");
      }
      if (assistantFooter && !assistantFooter.querySelector("[data-regenerate-request-id]")
        && /^\d+$/.test(String(savedAssistant?.request_id ?? ""))) {
        const retrying = ["failed", "cancelled"].includes(savedAssistant?.content?.status);
        const button = addText(assistantFooter, "button", retrying ? "Retry" : "Regenerate", "chat-message-action");
        button.type = "button";
        button.dataset.regenerateRequestId = String(savedAssistant.request_id);
        button.setAttribute("aria-label", (retrying ? "Retry" : "Regenerate") + " this answer in the same conversation");
      }
    } catch (error) {
      // The response remains usable if the optional action metadata refresh fails.
      console.debug("Could not refresh saved message actions:", error);
    }
  }

  function markConversationCurrentAfterSubmission(conversationId) {
    const conversation = conversationRows.find((item) => item.id === conversationId);
    if (!conversation || conversation.pinned === true) return;
    // Reflect the accepted prompt immediately; persist the membership so it
    // survives refreshes and application restarts.
    conversation.pinned = true;
    // The accepted prompt is new activity, so this conversation should lead
    // the Current list without relying on selection to change its position.
    conversation.updated_at = Date.now() / 1000;
    renderConversationHistory();
    void api("/v1/conversations/" + encodeURIComponent(conversationId), {
      method: "PATCH",
      body: JSON.stringify({pinned: true}),
    }).catch((error) => {
      const current = conversationRows.find((item) => item.id === conversationId);
      if (current) current.pinned = false;
      renderConversationHistory();
      notice("The prompt was submitted, but this chat could not be moved to Current: " + formatError(error));
    });
  }

  async function renameSavedConversation(conversationId) {
    const conversation = conversationRows.find((item) => item.id === conversationId);
    if (!conversation) return false;
    const title = await window.betterVRAMdConfirmation.prompt(
      "Choose a name for this conversation.",
      conversation.title || "",
      {title: "Rename conversation", inputLabel: "Conversation title", confirmLabel: "Save"}
    );
    if (title === null) return false;
    const normalizedTitle = title.trim();
    if (!normalizedTitle) {
      notice("Conversation title cannot be empty.");
      return false;
    }
    if (normalizedTitle === (conversation.title || "")) return false;

    await api("/v1/conversations/" + encodeURIComponent(conversationId), {
      method: "PATCH",
      body: JSON.stringify({title: normalizedTitle}),
    });
    if (activeConversationId === conversationId) {
      activeConversationTitle = normalizedTitle;
      updateChatHeader();
    }
    await refreshConversationHistory();

    // Refresh replaces the row nodes. Restore focus to the same conversation's
    // Rename action when it is still visible, without changing active selection.
    const focusTarget = [...document.querySelectorAll("button[data-rename-conversation]")]
      .find((button) => button.dataset.renameConversation === conversationId);
    focusTarget?.focus();
    return true;
  }

  async function handleSidebarConversationAction(event) {
    const currentEntry = event.target.closest("#sidebar-current-chat-entry");
    const rename = event.target.closest("button[data-rename-conversation]");
    const open = event.target.closest("button[data-load-conversation]");
    const pin = event.target.closest("button[data-pin-conversation]");
    const remove = event.target.closest("button[data-delete-sidebar-conversation]");
    try {
      if (currentEntry && !open) {
        activateView("chat");
        pushWebNavigationState("chat");
        byId("chat-input").focus();
      } else if (rename) {
        await renameSavedConversation(rename.dataset.renameConversation);
      } else if (open) {
        await loadSavedConversation(open.dataset.loadConversation);
      } else if (pin) {
        const conversation = conversationRows.find((item) => item.id === pin.dataset.pinConversation);
        if (!conversation) return;
        pin.disabled = true;
        try {
          await api("/v1/conversations/" + encodeURIComponent(conversation.id), {
            method: "PATCH",
            body: JSON.stringify({pinned: conversation.pinned !== true}),
          });
          await refreshConversationHistory();
          notice(conversation.pinned === true ? "Chat unpinned." : "Chat pinned in Current chats.");
        } finally {
          if (pin.isConnected) pin.disabled = false;
        }
      } else if (remove) {
        if (branchCreationInProgress) {
          notice("Wait for the conversation branch operation to finish before deleting a conversation.");
          return;
        }
        const conversation = conversationRows.find((item) => item.id === remove.dataset.deleteSidebarConversation);
        if (!conversation) return;
        if (activeConversationId === conversation.id
          && (editingConversationMessage || chatSubmissionInProgress || chatRequestInProgress || conversationLoadPending || imageReadInProgress || libraryReadInProgress)) {
          notice("Finish or cancel the current operation before deleting this conversation.");
          return;
        }
        if (!await window.betterVRAMdConfirmation.confirm("Delete this conversation and its saved image attachments?", {confirmLabel: "Delete", tone: "danger"})) return;
        const operationId = beginOperationFeedback(
          "Delete conversation",
          "Deleting " + (conversation.title || "New chat") + " and saved image attachments…"
        );
        try {
          await api("/v1/conversations/" + encodeURIComponent(conversation.id), {method: "DELETE"});
          completeOperationFeedback(operationId, "Conversation deleted.");
        } catch (error) {
          failOperationFeedback(operationId, error);
          return;
        }
        if (activeConversationId === conversation.id) resetCurrentChat();
        await refreshConversationHistory();
      }
    } catch (error) {
      notice(error);
    }
  }

  async function deleteAllCurrentConversations() {
    const currentRows = conversationRows.filter((conversation) => conversation.pinned === true);
    if (!currentRows.length) return;
    if (branchCreationInProgress) {
      notice("Wait for the conversation branch operation to finish before deleting Current chats.");
      return;
    }
    const currentIds = currentRows.map((conversation) => conversation.id);
    const selectedRequest = [...activeChatRequests.values()].find(
      (request) => currentIds.includes(request.conversationId)
    );
    if (selectedRequest || (currentIds.includes(activeConversationId)
      && (editingConversationMessage || chatSubmissionInProgress || chatRequestInProgress
        || conversationLoadPending || imageReadInProgress || libraryReadInProgress))) {
      notice("Finish or cancel the current operation before deleting Current chats.");
      return;
    }
    const count = currentRows.length;
    const label = count === 1 ? "1 conversation" : count + " conversations";
    if (!await window.betterVRAMdConfirmation.confirm(
      "Delete all " + label + " in Current chats and their saved image attachments? Recent chats will not be affected. This cannot be undone.",
      {confirmLabel: "Delete all", tone: "danger"}
    )) return;

    const operationId = beginOperationFeedback(
      "Delete Current chats",
      "Deleting " + count + " Current chat(s) and their saved image attachments…"
    );
    const deletedIds = [];
    let failure = null;
    for (const [index, conversation] of currentRows.entries()) {
      updateOperationFeedback(
        operationId,
        "Deleting chat " + (index + 1) + " of " + count + "…",
        Math.round((index / count) * 100)
      );
      try {
        await api("/v1/conversations/" + encodeURIComponent(conversation.id), {
          method: "DELETE",
        });
        deletedIds.push(conversation.id);
      } catch (error) {
        failure = error;
        break;
      }
    }
    if (deletedIds.includes(activeConversationId)) resetCurrentChat();
    if (deletedIds.includes(historyPreviewConversationId)) {
      closeHistoryPreview({restoreFocus: false, restoreScroll: false});
    }
    await refreshConversationHistory();
    if (failure) {
      failOperationFeedback(
        operationId,
        new Error("Deleted " + deletedIds.length + " of " + count + " Current chats. " + formatError(failure))
      );
    } else {
      completeOperationFeedback(
        operationId,
        "Deleted all " + count + " Current chat(s). Recent chats were kept."
      );
    }
  }

  byId("sidebar-current-delete-all").addEventListener("click", () => {
    void deleteAllCurrentConversations();
  });

  byId("sidebar-current-chats").addEventListener("click", handleSidebarConversationAction);
  byId("sidebar-recent-chats").addEventListener("click", handleSidebarConversationAction);

  byId("history-preview-close").addEventListener("click", () => closeHistoryPreview());
  byId("history-preview-send").addEventListener("click", async () => {
    const conversationId = historyPreviewConversationId;
    if (!conversationId) return;
    await loadSavedConversation(conversationId);
    if (activeConversationId === conversationId) {
      closeHistoryPreview({restoreFocus: false, restoreScroll: false});
      byId("chat-input").focus();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (
      event.key === "Escape"
      && !byId("history-preview-panel").hidden
      && !byId("view-history").hidden
    ) {
      event.preventDefault();
      closeHistoryPreview();
    }
  });

  byId("conversation-history").addEventListener("change", (event) => {
    const groupCheckbox = event.target.closest("input[data-select-history-group]");
    if (groupCheckbox) {
      const group = groupCheckbox.closest(".history-group");
      group?.querySelectorAll("input[data-select-conversation]").forEach((checkbox) => {
        const id = checkbox.dataset.selectConversation;
        if (groupCheckbox.checked) historySelectedConversationIds.add(id);
        else historySelectedConversationIds.delete(id);
      });
      renderConversationHistory();
      [...byId("conversation-history").querySelectorAll("input[data-select-history-group]")]
        .find((item) => item.dataset.selectHistoryGroup === groupCheckbox.dataset.selectHistoryGroup)?.focus();
      return;
    }
    const checkbox = event.target.closest("input[data-select-conversation]");
    if (!checkbox) return;
    const selectedId = checkbox.dataset.selectConversation;
    if (checkbox.checked) historySelectedConversationIds.add(selectedId);
    else historySelectedConversationIds.delete(selectedId);
    renderConversationHistory();
    [...byId("conversation-history").querySelectorAll("input[data-select-conversation]")]
      .find((item) => item.dataset.selectConversation === selectedId)?.focus();
  });

  async function deleteSelectedHistoryConversations() {
    const selectedIds = [...historySelectedConversationIds];
    if (!selectedIds.length) return;
    if (branchCreationInProgress) {
      notice("Wait for the conversation branch operation to finish before deleting conversations.");
      return;
    }
    const selectedRequest = [...activeChatRequests.values()].find(
      (request) => selectedIds.includes(request.conversationId)
    );
    if (selectedRequest || (selectedIds.includes(activeConversationId)
      && (editingConversationMessage || chatSubmissionInProgress || chatRequestInProgress
        || conversationLoadPending || imageReadInProgress || libraryReadInProgress))) {
      notice("Finish or cancel the current operation before deleting the selected conversations.");
      return;
    }
    const selectedRows = selectedIds
      .map((id) => conversationRows.find((item) => item.id === id))
      .filter(Boolean);
    const count = selectedRows.length;
    if (!count) {
      historySelectedConversationIds.clear();
      renderConversationHistory();
      return;
    }
    const label = count === 1 ? "1 conversation" : count + " conversations";
    if (!await window.betterVRAMdConfirmation.confirm(
      "Delete " + label + " and their saved image attachments? This cannot be undone.",
      {confirmLabel: "Delete", tone: "danger"}
    )) return;

    const operationId = beginOperationFeedback(
      "Delete selected conversations",
      "Deleting " + count + " selected conversation(s) and their saved image attachments…"
    );
    const deletedIds = [];
    let failure = null;
    for (const [index, conversation] of selectedRows.entries()) {
      updateOperationFeedback(
        operationId,
        "Deleting chat " + (index + 1) + " of " + count + "…",
        Math.round((index / count) * 100)
      );
      try {
        await api("/v1/conversations/" + encodeURIComponent(conversation.id), {
          method: "DELETE",
        });
        deletedIds.push(conversation.id);
      } catch (error) {
        failure = error;
        break;
      }
    }
    deletedIds.forEach((id) => historySelectedConversationIds.delete(id));
    if (deletedIds.includes(activeConversationId)) resetCurrentChat();
    if (deletedIds.includes(historyPreviewConversationId)) {
      closeHistoryPreview({restoreFocus: false, restoreScroll: false});
    }
    await refreshConversationHistory();
    if (failure) {
      failOperationFeedback(
        operationId,
        new Error("Deleted " + deletedIds.length + " of " + count + " selected conversations. " + formatError(failure))
      );
    } else {
      historySelectedConversationIds.clear();
      renderConversationHistory();
      completeOperationFeedback(operationId, "Deleted " + count + " conversation(s).");
    }
  }

  byId("history-delete-selected").addEventListener("click", () => {
    void deleteSelectedHistoryConversations();
  });
  byId("history-select-all").addEventListener("change", (event) => {
    const query = historySearchQuery.trim().toLocaleLowerCase();
    const visible = conversationRows.filter((conversation) =>
      String(conversation.title || "New chat").toLocaleLowerCase().includes(query)
    );
    if (event.target.checked) {
      visible.forEach((conversation) => historySelectedConversationIds.add(conversation.id));
    } else {
      visible.forEach((conversation) => historySelectedConversationIds.delete(conversation.id));
    }
    renderConversationHistory();
    byId("history-select-all").focus();
  });

  byId("conversation-history").addEventListener("click", async (event) => {
    if (branchCreationInProgress) {
      notice("Wait for the conversation branch operation to finish before managing conversation history.");
      return;
    }
    const preview = event.target.closest("button[data-preview-conversation]");
    const summary = event.target.closest("button[data-summary-conversation]");
    const rename = event.target.closest("button[data-rename-conversation]");
    const remove = event.target.closest("button[data-delete-conversation]");
    try {
      if (summary) {
        await openContextSummary(summary.dataset.summaryConversation, summary);
      } else if (preview) {
        await openHistoryPreview(preview.dataset.previewConversation, preview);
      } else if (rename) {
        await renameSavedConversation(rename.dataset.renameConversation);
      } else if (remove) {
        const conversation = conversationRows.find(
          (item) => item.id === remove.dataset.deleteConversation
        );
        if (!conversation) return;
        if (
          activeConversationId === conversation.id
          && (editingConversationMessage || chatSubmissionInProgress || chatRequestInProgress || conversationLoadPending || imageReadInProgress || libraryReadInProgress)
        ) {
          notice("Finish or cancel the prompt edit, or wait for the active chat, conversation restore, or attachment read to finish before deleting this conversation.");
          return;
        }
        if (!await window.betterVRAMdConfirmation.confirm("Delete this conversation and its saved image attachments?", {confirmLabel: "Delete", tone: "danger"})) return;
        await api("/v1/conversations/" + encodeURIComponent(conversation.id), {
          method: "DELETE",
        });
        if (activeConversationId === conversation.id) resetCurrentChat();
        await refreshConversationHistory();
      }
    } catch (error) {
      notice(error);
    }
  });

  byId("chat-messages").addEventListener("scroll", updateChatFollowState, {passive: true});
  byId("chat-follow-latest").addEventListener("click", () => scrollChatToLatest());
  updateChatFollowState();

  byId("chat-messages").addEventListener("click", async (event) => {
    const edit = event.target.closest("button[data-edit-message]");
    const regenerate = event.target.closest("button[data-regenerate-request-id]");
    const branch = event.target.closest("button[data-branch-assistant-message]");
    const restore = event.target.closest("button[data-restore-conversation-backup]");
    if (edit) {
      beginEditingSavedMessage(edit.dataset.editMessage);
    } else if (regenerate) {
      await streamRetriedAssistantAttempt(
        regenerate,
        regenerate.dataset.regenerateRequestId,
      );
    } else if (branch) {
      branch.disabled = true;
      try {
        await createAssistantAnswerBranch(branch.dataset.branchAssistantMessage);
      } finally {
        if (branch.isConnected) branch.disabled = false;
      }
    } else if (restore) {
      if (branchCreationInProgress) {
        notice("Wait for the current conversation edit to finish before restoring its backup.");
        return;
      }
      if (!await window.betterVRAMdConfirmation.confirm(
        "Restoring will replace the current edited continuation with the previous conversation. Messages in the current continuation will be cleared. This cannot be undone.",
        {title: "Restore previous conversation?", confirmLabel: "Restore", tone: "danger"}
      )) return;
      restore.disabled = true;
      const conversationId = restore.dataset.restoreConversationBackup;
      try {
        await api("/v1/conversations/" + encodeURIComponent(conversationId) + "/restore-backup", {
          method: "POST",
          body: "{}",
        });
        await loadSavedConversation(conversationId, true, "replace");
        await refreshConversationHistory();
        notice("Previous conversation restored.");
      } catch (error) {
        notice("Could not restore the conversation backup: " + formatError(error));
      } finally {
        if (restore.isConnected) restore.disabled = false;
      }
    }
  });

  byId("chat-edit-cancel").addEventListener("click", cancelEditingSavedMessage);

  function readImageAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        if (typeof reader.result === "string") resolve(reader.result);
        else reject(new Error("The selected image could not be read."));
      };
      reader.onerror = () => reject(new Error("Could not read " + file.name + "."));
      reader.readAsDataURL(file);
    });
  }

  function readBlobAsDataUrl(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => typeof reader.result === "string"
        ? resolve(reader.result)
        : reject(new Error("The selected Library image could not be decoded."));
      reader.onerror = () => reject(new Error("Could not read the selected Library image."));
      reader.readAsDataURL(blob);
    });
  }

  function refreshConversationImageAttachments(conversationId, savedMessages) {
    conversationImageAttachments.clear();
    let imageNumber = 0;
    for (const message of savedMessages || []) {
      if (message.role !== "user" || !Array.isArray(message.content)) continue;
      const text = message.content
        .filter((part) => part?.type === "text" && typeof part.text === "string")
        .map((part) => part.text)
        .join(" ")
        .trim();
      for (const part of message.content) {
        if (part?.type !== "image_attachment" || typeof part.attachment_id !== "string") continue;
        if (conversationImageAttachments.has(part.attachment_id)) continue;
        imageNumber += 1;
        conversationImageAttachments.set(part.attachment_id, {
          id: part.attachment_id,
          label: "Image " + imageNumber,
          description: text ? text.replace(/\s+/g, " ").slice(0, 72) : "Image attachment",
          conversationId,
        });
      }
    }
  }

  function renderImageContextPicker() {
    const picker = byId("chat-image-context-picker");
    const options = byId("chat-image-context-options");
    if (!picker || !options) return;
    const available = conversationImageAttachments;
    manualImageContextAttachmentIds = new Set(
      [...manualImageContextAttachmentIds].filter((id) => available.has(id))
    );
    options.replaceChildren();
    if (!available.size) {
      picker.hidden = true;
      manualImageContextAttachmentIds.clear();
      return;
    }
    picker.hidden = false;
    for (const item of available.values()) {
      const label = document.createElement("label");
      label.className = "chat-image-context-option";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = item.id;
      input.checked = manualImageContextAttachmentIds.has(item.id);
      input.addEventListener("change", () => {
        if (input.checked) manualImageContextAttachmentIds.add(item.id);
        else manualImageContextAttachmentIds.delete(item.id);
      });
      const preview = document.createElement("img");
      preview.className = "chat-image-context-thumbnail";
      preview.dataset.attachmentId = item.id;
      preview.alt = item.label + " preview";
      preview.loading = "lazy";
      const caption = document.createElement("span");
      caption.className = "chat-image-context-caption";
      const title = document.createElement("strong");
      title.textContent = item.label;
      const description = document.createElement("span");
      description.textContent = item.description || "Image attachment";
      caption.append(title, description);
      label.append(input, preview, caption);
      options.appendChild(label);
      if (!item.previewPromise && item.conversationId) {
        item.previewPromise = fetchConversationAttachmentDataUrl(
          item.conversationId, item.id
        ).then((dataUrl) => {
          item.previewDataUrl = dataUrl;
          options.querySelectorAll(".chat-image-context-thumbnail").forEach((candidate) => {
            if (candidate.dataset.attachmentId === item.id) candidate.src = dataUrl;
          });
        }).catch(() => {
          preview.alt = item.label + " preview unavailable";
          preview.classList.add("is-unavailable");
        });
      } else if (item.previewDataUrl) {
        preview.src = item.previewDataUrl;
      }
    }
  }

  function hasAmbiguousImageReference(prompt) {
    if (
      !prompt
      || conversationImageAttachments.size < 2
      || manualImageContextAttachmentIds.size
      || pendingImages.length
    ) return false;
    const text = String(prompt).toLowerCase();
    if (/\b(?:your answer|the answer|your response|the response|your explanation|the explanation|subject of (?:your|the) answer|topic of (?:your|the) answer|what you said|what you wrote)\b/.test(text)) {
      return false;
    }
    if (/\b(?:image|picture|photo|photograph|screenshot|diagram)\b/.test(text)) {
      return false;
    }
    if (/\b(?:images|pictures|photos|photographs|screenshots)\b/.test(text)) {
      return false;
    }
    if (/\b(?:first|1st|second|2nd|third|3rd|fourth|4th|last|previous)\s+(?:one|image|picture|photo|photograph|screenshot)\b/.test(text)) {
      return false;
    }
    if (/\b(?:both|all|these|those|two|multiple)\s+(?:images|pictures|photos|of them|ones)\b/.test(text)) {
      return false;
    }
    return /\b(?:it|this|that|these|those|shown|depicted|visible|the same one)\b/.test(text);
  }

  function renderPendingImages() {
    const preview = byId("chat-attachments-preview");
    preview.replaceChildren();
    for (const [index, item] of pendingLibraryDocs.entries()) {
      const card = addText(preview, "div", "", "chat-attachment-preview chat-library-attachment");
      addText(card, "span", "Library · " + item.filename + " · " + Math.ceil(item.size_bytes / 1024) + " KB", "chat-attachment-name");
      const remove = addText(card, "button", "Remove", "button quiet small");
      remove.type = "button";
      remove.dataset.removeLibraryDocument = String(index);
    }
    for (const [index, item] of pendingImages.entries()) {
      const card = addText(preview, "div", "", "chat-attachment-preview");
      const image = document.createElement("img");
      image.src = item.dataUrl;
      image.alt = "Pending attachment: " + item.name;
      image.loading = "lazy";
      card.appendChild(image);
      addText(card, "span", (item.libraryId ? "Library · " : "") + item.name + " · " + Math.ceil(item.size / 1024) + " KB", "chat-attachment-name");
      const remove = addText(card, "button", "Remove", "button quiet small");
      remove.type = "button";
      remove.dataset.removeImage = String(index);
    }
    const total = pendingImages.reduce((sum, item) => sum + item.size, 0);
    byId("chat-image-note").textContent = pendingImages.length
      ? pendingImages.length + " image(s) attached · " + (total / (1024 * 1024)).toFixed(2) + " / 16 MiB"
      : "JPEG, PNG or WebP · up to 4 images · 8 MiB each · 16 MiB total";
  }

  byId("chat-file-input").addEventListener("change", async (event) => {
    const files = Array.from(event.target.files || []);
    if (!files.length) return;
    const input = event.target;
    const supportedTypes = {
      txt: "text/plain",
      md: "text/markdown",
      markdown: "text/markdown",
      pdf: "application/pdf",
    };
    const uploads = [];
    for (const file of files) {
      const extension = file.name.split(".").pop().toLowerCase();
      const mimeType = supportedTypes[extension];
      if (!mimeType) {
        notice(file.name + " is not a supported TXT, Markdown or PDF file.");
        input.value = "";
        return;
      }
      if (!file.size || file.size > 10 * 1024 * 1024) {
        notice(file.name + " must be between 1 byte and 10 MiB.");
        input.value = "";
        return;
      }
      uploads.push({file, mimeType});
    }
    if (pendingLibraryDocs.length + uploads.length > MAX_CHAT_LIBRARY_DOCUMENTS) {
      notice("A maximum of " + MAX_CHAT_LIBRARY_DOCUMENTS + " documents can be attached to one message.");
      input.value = "";
      return;
    }
    const existingTextBytes = pendingLibraryDocs.reduce(
      (sum, item) => sum + new TextEncoder().encode(String(item.content_text || "")).length, 0
    );
    const selectedTextBytes = uploads.reduce(
      (sum, item) => sum + (item.mimeType === "application/pdf" ? 0 : item.file.size), 0
    );
    if (existingTextBytes + selectedTextBytes > MAX_CHAT_LIBRARY_BYTES) {
      notice("TXT/Markdown attachments and extracted PDF text cannot exceed 128 KiB combined.");
      input.value = "";
      return;
    }

    input.disabled = true;
    libraryReadInProgress = true;
    byId("chat-file-note").textContent = "Adding files to the Library and preparing chat context…";
    byId("chat-attachments-preview").querySelectorAll("button").forEach((button) => {
      button.disabled = true;
    });
    const additions = [];
    try {
      let totalBytes = pendingLibraryDocs.reduce(
        (sum, item) => sum + new TextEncoder().encode(String(item.content_text || "")).length, 0
      );
      for (const {file, mimeType} of uploads) {
        const dataUrl = await readLibraryFile(file);
        const separator = dataUrl.indexOf(",");
        if (separator < 0) throw new Error("Could not encode " + file.name + ".");
        const stored = await api("/v1/library", {
          method: "POST",
          body: JSON.stringify({
            filename: file.name,
            mime_type: mimeType,
            data_base64: dataUrl.slice(separator + 1),
          }),
        });
        const metadata = stored?.data;
        if (!metadata?.id || typeof metadata.filename !== "string" || !metadata.filename) {
          throw new Error(file.name + " was stored but returned invalid Library metadata.");
        }

        let contentText;
        if (metadata.extension === ".pdf") {
          const extracted = await api("/v1/library/" + encodeURIComponent(metadata.id) + "/extract");
          contentText = extracted?.data?.text;
          const extractedBytes = new TextEncoder().encode(String(contentText || "")).length;
          if (
            typeof contentText !== "string"
            || extractedBytes !== Number(extracted?.data?.size_bytes)
            || extracted?.data?.sha256 !== await sha256Text(contentText)
          ) {
            throw new Error(file.name + " was saved to the Library, but its extracted text could not be verified.");
          }
        } else {
          const response = await fetchLibraryContent(metadata.id);
          contentText = await response.text();
          const sourceBytes = new TextEncoder().encode(contentText);
          if (
            sourceBytes.length !== Number(metadata.size_bytes)
            || await sha256Text(contentText) !== metadata.sha256
          ) {
            throw new Error(file.name + " was saved to the Library, but its content failed integrity verification.");
          }
        }

        const contentBytes = new TextEncoder().encode(contentText).length;
        if (totalBytes + contentBytes > MAX_CHAT_LIBRARY_BYTES) {
          throw new Error(file.name + " was saved to the Library, but attached document text cannot exceed 128 KiB combined.");
        }
        totalBytes += contentBytes;
        additions.push({...metadata, content_text: contentText});
      }

      pendingLibraryDocs = [...pendingLibraryDocs, ...additions];
      chatComposerRevision += 1;
      renderPendingImages();
      void refreshLibrary();
      byId("chat-file-note").textContent = "TXT/Markdown or text-based PDF · 4 files · 128 KiB text total · 10 MiB each · saved to Library";
      notice(additions.length
        ? additions.length + " file(s) added to this message and saved to the Library."
        : "");
    } catch (error) {
      if (additions.length) {
        pendingLibraryDocs = [...pendingLibraryDocs, ...additions];
        chatComposerRevision += 1;
        renderPendingImages();
      }
      notice("Could not add every selected file to chat: " + formatError(error));
      byId("chat-file-note").textContent = "Some uploaded files may already be saved in the Library.";
      void refreshLibrary();
    } finally {
      libraryReadInProgress = false;
      input.value = "";
      input.disabled = false;
      renderPendingImages();
    }
  });

  byId("chat-image-input").addEventListener("change", async (event) => {
    const files = Array.from(event.target.files || []);
    if (!files.length) return;
    const input = event.target;
    input.disabled = true;
    imageReadInProgress = true;
    byId("chat-image-note").textContent = "Reading image attachments…";
    byId("chat-attachments-preview").querySelectorAll("button").forEach((button) => {
      button.disabled = true;
    });
    const next = pendingImages.slice();
    let total = next.reduce((sum, item) => sum + item.size, 0);
    const supportedTypes = new Set(["image/jpeg", "image/png", "image/webp"]);
    try {
      for (const file of files) {
        if (next.length >= MAX_CHAT_IMAGES) {
          throw new Error("A maximum of " + MAX_CHAT_IMAGES + " images can be attached.");
        }
        if (!file.size || file.size > MAX_CHAT_IMAGE_BYTES) {
          throw new Error(file.name + " must be between 1 byte and 8 MiB.");
        }
        if (file.type && !supportedTypes.has(file.type.toLowerCase())) {
          throw new Error(file.name + " is not JPEG, PNG or WebP.");
        }
        if (total + file.size > MAX_CHAT_TOTAL_IMAGE_BYTES) {
          throw new Error("Combined attached images cannot exceed 16 MiB.");
        }
        const dataUrl = await readImageAsDataUrl(file);
        const imageMatch = /^data:(image\/(?:jpeg|png|webp));base64,/.exec(dataUrl);
        if (!imageMatch) {
          throw new Error(file.name + " did not produce a supported image data URL.");
        }
        const mimeType = imageMatch[1];
        const extension = {
          "image/jpeg": ".jpg",
          "image/png": ".png",
          "image/webp": ".webp",
        }[mimeType];
        const baseName = file.name.replace(/\.[^.]*$/, "");
        const existingExtension = /\.(jpe?g|png|webp)$/i.test(file.name)
          ? file.name.slice(file.name.lastIndexOf(".")).toLowerCase() : "";
        const expectedExtension = mimeType === "image/jpeg" ? [".jpg", ".jpeg"] : [extension];
        const libraryFilename = expectedExtension.includes(existingExtension)
          ? file.name : baseName + extension;
        const separator = dataUrl.indexOf(",");
        const stored = await api("/v1/library", {
          method: "POST",
          body: JSON.stringify({
            filename: libraryFilename,
            mime_type: mimeType,
            data_base64: dataUrl.slice(separator + 1),
          }),
        });
        const metadata = stored?.data;
        if (!metadata?.id || metadata.sha256 !== await sha256BinaryDataUrl(dataUrl)) {
          throw new Error(file.name + " was uploaded but its Library metadata could not be verified.");
        }
        next.push({
          name: metadata.filename,
          size: file.size,
          mimeType,
          libraryId: metadata.id,
          dataUrl,
        });
        total += file.size;
      }
      pendingImages = next;
      chatComposerRevision += 1;
      chatDraftRestoreEpoch += 1;
      renderPendingImages();
      void queueChatDraftSave();
      void refreshLibrary();
      byId("chat-image-note").textContent = "Images are attached to this message and saved in the Library.";
    } catch (error) {
      if (next.length > pendingImages.length) {
        pendingImages = next;
        chatComposerRevision += 1;
        chatDraftRestoreEpoch += 1;
        renderPendingImages();
        void queueChatDraftSave();
        void refreshLibrary();
      }
      notice(error);
    } finally {
      imageReadInProgress = false;
      input.value = "";
      input.disabled = false;
      renderPendingImages();
    }
  });

  byId("chat-attachments-preview").addEventListener("click", (event) => {
    const imageButton = event.target.closest("button[data-remove-image]");
    const documentButton = event.target.closest("button[data-remove-library-document]");
    if (imageButton) {
      pendingImages.splice(Number(imageButton.dataset.removeImage), 1);
      chatComposerRevision += 1;
      chatDraftRestoreEpoch += 1;
      renderPendingImages();
      void queueChatDraftSave();
    } else if (documentButton) {
      pendingLibraryDocs.splice(Number(documentButton.dataset.removeLibraryDocument), 1);
      chatComposerRevision += 1;
      renderPendingImages();
    }
  });

  async function sha256Text(value) {
    if (!window.crypto?.subtle) throw new Error("Secure text verification is unavailable in this browser.");
    const bytes = new TextEncoder().encode(value);
    const digest = await window.crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  async function sha256BinaryDataUrl(value) {
    if (!window.crypto?.subtle) throw new Error("Secure image verification is unavailable in this browser.");
    const match = /^data:image\/(?:jpeg|png|webp);base64,([A-Za-z0-9+/]*={0,2})$/.exec(value);
    if (!match) throw new Error("The image data could not be verified.");
    const binary = atob(match[1]);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    const digest = await window.crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  async function refreshChatLibraryPicker(append = false) {
    if (append && chatLibraryPickerAppendInProgress) return;
    if (append) chatLibraryPickerAppendInProgress = true;
    const requestId = ++chatLibraryPickerSequence;
    const select = byId("chat-library-select");
    const note = byId("chat-library-note");
    const loadMore = byId("chat-library-load-more");
    if (!append) {
      chatLibraryRows = [];
      select.replaceChildren();
      loadMore.hidden = true;
    }
    note.textContent = "Loading Library files…";
    loadMore.disabled = true;
    try {
      const offset = append ? chatLibraryRows.length : 0;
      const result = await api(
        "/v1/library?limit=200&offset=" + offset
      );
      if (requestId !== chatLibraryPickerSequence) return;
      const page = Array.isArray(result.data) ? result.data : [];
      chatLibraryRows = append ? chatLibraryRows.concat(page) : page;
      for (const file of page) {
        const option = document.createElement("option");
        option.value = file.id;
        option.textContent = file.filename + " · " + file.extension.toUpperCase().replace(".", "")
          + " · " + librarySize(file.size_bytes);
        option.disabled = ![".txt", ".md", ".markdown", ".pdf", ".jpg", ".jpeg", ".png", ".webp"].includes(file.extension);
        select.append(option);
      }
      loadMore.hidden = result.pagination?.has_more !== true;
      note.textContent = chatLibraryRows.length
        ? "Showing " + chatLibraryRows.length + " files. Attach up to "
          + MAX_CHAT_LIBRARY_DOCUMENTS + " text documents and " + MAX_CHAT_IMAGES
          + " images. Documents contribute up to " + Math.round(MAX_CHAT_LIBRARY_BYTES / 1024)
          + " KiB of extracted text; images must be JPEG, PNG or WebP and no larger than "
          + librarySize(MAX_CHAT_IMAGE_BYTES) + " each. PDFs are limited to 100 pages; scanned PDFs need OCR."
        : "Your Library is empty. Add documents or images in the Library workspace first.";
    } catch (error) {
      if (requestId === chatLibraryPickerSequence) {
        note.textContent = "Could not load Library: " + formatError(error);
      }
    } finally {
      if (append) chatLibraryPickerAppendInProgress = false;
      if (requestId === chatLibraryPickerSequence) loadMore.disabled = false;
    }
  }

  function closeComposerPickerWhenUnfocused(picker) {
    if (!picker) return;
    picker.addEventListener("focusout", (event) => {
      if (!event.relatedTarget || picker.contains(event.relatedTarget)) return;
      picker.open = false;
    });
    document.addEventListener("pointerdown", (event) => {
      if (picker.open && !picker.contains(event.target)) picker.open = false;
    });
  }

  closeComposerPickerWhenUnfocused(byId("chat-library-picker"));
  closeComposerPickerWhenUnfocused(document.querySelector(".composer-tools-menu"));
  byId("chat-library-picker").addEventListener("toggle", () => {
    if (byId("chat-library-picker").open) void refreshChatLibraryPicker();
  });
  byId("chat-library-load-more").addEventListener("click", () => {
    void refreshChatLibraryPicker(true);
  });
  byId("chat-library-add").addEventListener("click", async () => {
    const select = byId("chat-library-select");
    const button = byId("chat-library-add");
    const selected = Array.from(select.selectedOptions)
      .map((option) => chatLibraryRows.find((file) => file.id === option.value))
      .filter((file) => file);
    const documentFiles = selected.filter((file) =>
      [".txt", ".md", ".markdown", ".pdf"].includes(file.extension)
    );
    const imageFiles = selected.filter((file) =>
      [".jpg", ".jpeg", ".png", ".webp"].includes(file.extension)
    );
    const newDocuments = documentFiles.filter((file) =>
      !pendingLibraryDocs.some((item) => item.id === file.id)
    );
    const newImages = imageFiles.filter((file) =>
      !pendingImages.some((item) => item.libraryId === file.id)
    );
    if (pendingLibraryDocs.length + newDocuments.length > MAX_CHAT_LIBRARY_DOCUMENTS) {
      notice("A maximum of " + MAX_CHAT_LIBRARY_DOCUMENTS + " Library documents can be attached.");
      return;
    }
    if (pendingImages.length + newImages.length > MAX_CHAT_IMAGES) {
      notice("A maximum of " + MAX_CHAT_IMAGES + " images can be attached.");
      return;
    }
    const pendingBytes = pendingLibraryDocs.reduce(
      (sum, file) => sum + new TextEncoder().encode(String(file.content_text || "")).length, 0
    );
    const pendingImageBytes = pendingImages.reduce((sum, item) => sum + item.size, 0);
    if (pendingImageBytes + newImages.reduce((sum, file) => sum + Number(file.size_bytes || 0), 0)
      > MAX_CHAT_TOTAL_IMAGE_BYTES) {
      notice("Combined attached images cannot exceed 16 MiB.");
      return;
    }
    if (newImages.some((file) => Number(file.size_bytes) > MAX_CHAT_IMAGE_BYTES)) {
      notice("Library images larger than 8 MiB cannot be attached to chat.");
      return;
    }
    button.disabled = true;
    button.textContent = "Reading…";
    libraryReadInProgress = true;
    try {
      const documentAdditions = [];
      const imageAdditions = [];
      let totalBytes = pendingBytes;
      for (const file of newDocuments) {
        let contentText;
        if (file.extension === ".pdf") {
          const extracted = await api("/v1/library/" + encodeURIComponent(file.id) + "/extract");
          contentText = extracted?.data?.text;
          const extractedBytes = new TextEncoder().encode(String(contentText || "")).length;
          if (
            typeof contentText !== "string"
            || extractedBytes !== Number(extracted?.data?.size_bytes)
            || extracted?.data?.sha256 !== await sha256Text(contentText)
          ) {
            throw new Error(file.filename + " returned invalid extracted text. Refresh the Library and try again.");
          }
        } else {
          const response = await fetchLibraryContent(file.id);
          contentText = await response.text();
          if (new TextEncoder().encode(contentText).length !== Number(file.size_bytes)) {
            throw new Error(file.filename + " changed while it was being attached. Refresh the Library and try again.");
          }
        }
        const contentBytes = new TextEncoder().encode(contentText).length;
        if (totalBytes + contentBytes > MAX_CHAT_LIBRARY_BYTES) {
          throw new Error("Combined extracted Library document text cannot exceed 128 KiB per request.");
        }
        totalBytes += contentBytes;
        documentAdditions.push({...file, content_text: contentText});
      }
      for (const file of newImages) {
        const response = await fetchLibraryContent(file.id);
        const blob = await response.blob();
        const dataUrl = await readBlobAsDataUrl(blob);
        if (
          blob.size !== Number(file.size_bytes)
          || blob.type !== file.mime_type
          || await sha256BinaryDataUrl(dataUrl) !== file.sha256
        ) {
          throw new Error(file.filename + " failed Library image integrity verification.");
        }
        imageAdditions.push({
          name: file.filename,
          size: blob.size,
          mimeType: file.mime_type,
          libraryId: file.id,
          dataUrl,
        });
      }
      pendingLibraryDocs = [...pendingLibraryDocs, ...documentAdditions];
      pendingImages = [...pendingImages, ...imageAdditions];
      chatComposerRevision += 1;
      chatDraftRestoreEpoch += 1;
      renderPendingImages();
      void queueChatDraftSave();
      byId("chat-library-picker").open = false;
      const attachedCount = documentAdditions.length + imageAdditions.length;
      notice(attachedCount
        ? attachedCount + " Library file(s) attached to this message."
        : "");
    } catch (error) {
      notice("Could not attach Library file: " + formatError(error));
    } finally {
      libraryReadInProgress = false;
      button.disabled = false;
      button.textContent = "Attach selected files";
    }
  });

  byId("auth-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    bearerToken = byId("api-token").value.trim();
    setSettingsFeedback("Applying API access for this page…", "info");
    await refresh();
    setSettingsFeedback("API access updated for this page.", "success");
  });

  byId("recover-worker").addEventListener("click", async () => {
    const button = byId("recover-worker");
    if (branchCreationInProgress) {
      notice("Wait for the conversation branch operation to finish before changing model state.");
      return;
    }
    if (modelActionInProgress || !await window.betterVRAMdConfirmation.confirm(
      "Attempt to stop the retained worker and release any remaining model mappings? Model registrations will be preserved.",
      {title: "Recover worker", confirmLabel: "Recover"}
    )) return;
    modelActionInProgress = true;
    modelStateChangeInProgress = true;
    const operationId = beginOperationFeedback("Recover retained worker", "Stopping the retained worker and releasing remaining mappings…");
    button.disabled = true;
    button.textContent = "Recovering…";
    let actionError = "";
    try {
      await api("/v1/models/unload", { method: "POST", body: JSON.stringify({}) });
    } catch (error) {
      actionError = error;
    } finally {
      modelActionInProgress = false;
      modelStateChangeInProgress = false;
      button.disabled = false;
      button.textContent = "Recover retained worker";
      await refresh();
      if (actionError) {
        renderModelLifecycleError(latestStatus.active_model, "recover", actionError);
        failOperationFeedback(operationId, actionError);
      } else {
        byId("model-details").hidden = true;
        completeOperationFeedback(operationId, "Retained worker cleanup completed.");
      }
    }
  });

  byId("topbar-unload").addEventListener("click", async () => {
    const residentWorkers = latestStatus.workers && typeof latestStatus.workers === "object"
      ? Object.keys(latestStatus.workers).length : number(latestStatus.retained_models);
    if (branchCreationInProgress) {
      notice("Wait for the conversation branch operation to finish before changing model state.");
      return;
    }
    if ((!residentWorkers && !latestStatus.worker_tracked && !latestStatus.active_model)
      || modelActionInProgress) return;
    const count = Math.max(residentWorkers, number(latestStatus.retained_models));
    const description = count
      ? "Unload all " + count + " retained worker" + (count === 1 ? "" : "s")
        + ", including sleeping workers? Model registrations will be preserved."
      : "Release the retained worker process and any remaining model mappings? Registrations will be preserved.";
    if (!await window.betterVRAMdConfirmation.confirm(description, {
      title: "Unload all workers", confirmLabel: "Unload all", tone: "danger"
    })) return;
    modelActionInProgress = true;
    modelStateChangeInProgress = true;
    const operationId = beginOperationFeedback(
      "Unload all workers",
      "Releasing retained workers and model mappings…"
    );
    const button = byId("topbar-unload");
    button.disabled = true;
    button.textContent = "Unloading…";
    let actionError = "";
    try {
      await api("/v1/models/unload", {
        method: "POST",
        body: JSON.stringify({ all: true }),
      });
    } catch (error) {
      actionError = error;
    } finally {
      modelActionInProgress = false;
      modelStateChangeInProgress = false;
      button.textContent = "Unload all";
      await refresh();
      if (actionError) {
        renderModelLifecycleError(latestStatus.active_model, "unload", actionError);
        failOperationFeedback(operationId, actionError);
      } else {
        byId("model-details").hidden = true;
        completeOperationFeedback(operationId, "All retained workers unloaded. Model registrations were preserved.");
      }
    }
  });

  byId("refresh-button").addEventListener("click", async () => {
    const button = byId("refresh-button");
    if (button.disabled || applicationShutdown || shutdownInProgress) return;
    button.disabled = true;
    button.textContent = "Refreshing…";
    button.setAttribute("aria-busy", "true");
    const operationId = beginOperationFeedback("Refresh model data", "Refreshing application, model, and worker data…");
    try {
      await refresh();
      const scanned = await scanModelDirectory(
        byId("model-discovery-directory").value.trim() || latestConfig?.model_directory || ""
      );
      if (!scanned) throw new Error(byId("discovery-summary").textContent || "Model directory scan failed.");
      completeOperationFeedback(operationId, "Model registry and application data refreshed.");
    } catch (error) {
      failOperationFeedback(operationId, error);
    } finally {
      button.disabled = applicationShutdown || shutdownInProgress;
      button.textContent = applicationShutdown ? "Application closed" : "Refresh data";
      button.removeAttribute("aria-busy");
    }
  });
  byId("topbar-restart").addEventListener("click", async () => {
    if (shutdownInProgress || applicationShutdown) return;
    if (!await window.betterVRAMdConfirmation.confirm(
      "Restart betterVRAMd now? The restart is accepted only when the inference queue and model registration are idle. New operations will be paused while the application prepares to restart.",
      {title: "Restart betterVRAMd", confirmLabel: "Restart", tone: "warning"}
    )) return;

    const button = byId("topbar-restart");
    const restartButtonMarkup = button.innerHTML;
    const operationId = beginOperationFeedback(
      "Restart betterVRAMd",
      "Pausing new operations and preparing a clean application restart…"
    );
    shutdownInProgress = true;
    button.disabled = true;
    button.textContent = "Restarting…";
    byId("app-close").disabled = true;
    byId("connection-label").textContent = "Restarting";

    let restartAccepted = false;
    try {
      await api("/v1/app/restart", {
        method: "POST",
        body: JSON.stringify({}),
      });
      restartAccepted = true;
      byId("app-state").textContent = "Restarting";
      updateOperationFeedback(operationId, "Restart accepted. Waiting for betterVRAMd to come back online…");

      const deadline = Date.now() + 90000;
      let reconnected = false;
      while (Date.now() < deadline) {
        await new Promise((resolve) => window.setTimeout(resolve, 750));
        try {
          const response = await fetch("/health", {cache: "no-store"});
          if (response.ok) {
            reconnected = true;
            break;
          }
        } catch {
          // The API is expected to be unavailable while the process is replaced.
        }
      }
      if (!reconnected) {
        throw new Error(
          "The restart was accepted, but the API did not become available within 90 seconds. Check the application process, then refresh this page."
        );
      }

      applicationShutdown = false;
      shutdownInProgress = false;
      button.disabled = false;
      button.innerHTML = restartButtonMarkup;
      byId("app-close").disabled = false;
      document.title = "betterVRAMd";
      setConnection(true, "API connected");
      byId("app-state").textContent = "Running";
      await refresh();
      await refreshTopbar();
      completeOperationFeedback(operationId, "betterVRAMd restarted and the dashboard reconnected.");
    } catch (error) {
      if (!restartAccepted) {
        shutdownInProgress = false;
        button.disabled = false;
        button.innerHTML = restartButtonMarkup;
        byId("app-close").disabled = false;
        setConnection(true, "API connected");
      }
      failOperationFeedback(operationId, error);
    }
  });

  byId("app-close").addEventListener("click", async () => {
    if (shutdownInProgress || applicationShutdown) return;
    if (!await window.betterVRAMdConfirmation.confirm(
      "Close betterVRAMd? Active requests will be stopped and managed model resources will be released.",
      {title: "Close betterVRAMd", confirmLabel: "Close", tone: "danger"}
    )) return;
    const button = byId("app-close");
    const operationId = beginOperationFeedback("Close betterVRAMd", "Stopping active requests and releasing managed model resources…");
    shutdownInProgress = true;
    button.disabled = true;
    button.textContent = "Closing…";
    byId("connection-label").textContent = "Shutting down";
    try {
      await api("/v1/app/shutdown", { method: "POST", body: JSON.stringify({}) });
      applicationShutdown = true;
      shutdownInProgress = false;
      document.title = "betterVRAMd · Closed";
      byId("app-state").textContent = "Stopped";
      setConnection(false, "Application closed");
      byId("app-close").textContent = "Application closed";
      byId("app-close").title = "betterVRAMd has stopped.";
      byId("monitoring-refresh").disabled = true;
      byId("monitoring-refresh-status").textContent = "Application stopped. Start betterVRAMd to reconnect.";
      byId("monitoring-refresh-status").classList.remove("request-error");
      completeOperationFeedback(operationId, "betterVRAMd has shut down.");
      notice("");
    } catch (error) {
      shutdownInProgress = false;
      button.disabled = false;
      button.textContent = "⏻ Exit";
      byId("connection-label").textContent = "API unavailable";
      failOperationFeedback(operationId, error);
    }
  });

  byId("config-form").addEventListener("input", () => {
    configDirty = true;
    byId("config-apply-status").textContent = "Unsaved session changes.";
    setSettingsFeedback("Unsaved changes. Apply them to this session or save defaults for future launches.", "info");
  });
  byId("config-form").addEventListener("change", (event) => {
    configDirty = true;
    byId("config-apply-status").textContent = "Unsaved session changes.";
    setSettingsFeedback("Unsaved changes. Apply them to this session or save defaults for future launches.", "info");
    if (event.target.id === "config-gpu-offload") {
      byId("config-gpu-ratio-wrap").hidden = event.target.value !== "ratio";
    }
  });
  byId("config-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const policy = byId("config-gpu-offload").value;
    const settings = {
      gpu_offload: policy === "ratio" ? Number(byId("config-gpu-ratio").value) : policy,
      kv_cache_placement: byId("config-kv-cache-placement").value,
      context_size: Number(byId("config-context-size").value),
      threads: Number(byId("config-threads").value),
      max_vram_mb: Number(byId("config-max-vram").value),
      minimum_free_vram_mb: Number(byId("config-min-free-vram").value),
      allow_gpu_overcommit: byId("config-allow-gpu-overcommit").checked,
      max_ram_mb: Number(byId("config-max-ram").value),
      memory_reserve_mb: Number(byId("config-memory-reserve").value),
      runtime_overhead_reserve_mb: Number(byId("config-runtime-reserve").value),
      estimate_safety_multiplier: Number(byId("config-estimate-safety-multiplier").value),
      max_retained_sleeping_workers: Number(byId("config-retained-workers").value),
      worker_startup_timeout_seconds: Number(byId("config-startup-timeout").value),
      worker_request_timeout_seconds: Number(byId("config-request-timeout").value),
    };
    const button = byId("config-save");
    const originalLabel = button.textContent;
    button.disabled = true;
    button.textContent = "Applying…";
    byId("config-apply-status").textContent = "Applying…";
    setSettingsFeedback("Applying session settings…", "info");
    const operationId = beginOperationFeedback("Apply session settings", "Applying configuration changes…");
    try {
      await api("/v1/config", { method: "PATCH", body: JSON.stringify(settings) });
      configDirty = false;
      byId("config-apply-status").textContent = "Session settings are active. They have not been saved as persistent defaults.";
      await refresh(true);
      setSettingsFeedback("Session settings applied.", "success");
      completeOperationFeedback(operationId, "Session settings applied.");
    } catch (error) {
      byId("config-apply-status").textContent = "Apply failed.";
      setSettingsFeedback("Could not apply session settings: " + (formatError(error) || "The settings were not changed."), "error");
      failOperationFeedback(operationId, error);
    } finally {
      button.textContent = originalLabel;
      button.disabled = configLocked;
    }
  });

  byId("config-persist-save").addEventListener("click", async () => {
    const policy = byId("config-gpu-offload").value;
    const settings = {
      gpu_offload: policy === "ratio" ? Number(byId("config-gpu-ratio").value) : policy,
      kv_cache_placement: byId("config-kv-cache-placement").value,
      context_size: Number(byId("config-context-size").value),
      threads: Number(byId("config-threads").value),
      max_vram_mb: Number(byId("config-max-vram").value),
      minimum_free_vram_mb: Number(byId("config-min-free-vram").value),
      allow_gpu_overcommit: byId("config-allow-gpu-overcommit").checked,
      max_ram_mb: Number(byId("config-max-ram").value),
      memory_reserve_mb: Number(byId("config-memory-reserve").value),
      runtime_overhead_reserve_mb: Number(byId("config-runtime-reserve").value),
      estimate_safety_multiplier: Number(byId("config-estimate-safety-multiplier").value),
      max_retained_sleeping_workers: Number(byId("config-retained-workers").value),
      worker_startup_timeout_seconds: Number(byId("config-startup-timeout").value),
      worker_request_timeout_seconds: Number(byId("config-request-timeout").value),
    };
    const button = byId("config-persist-save");
    const status = byId("config-persist-status");
    button.disabled = true;
    const originalLabel = button.textContent;
    button.textContent = "Saving…";
    status.textContent = "Saving…";
    setSettingsFeedback("Saving persistent defaults…", "info");
    const operationId = beginOperationFeedback("Save persistent settings", "Saving defaults for future launches…");
    try {
      await api("/v1/config/persist", {
        method: "POST",
        body: JSON.stringify({ settings }),
      });
      await refreshAdvancedConfigInventory();
      status.textContent = "Saved.";
      setSettingsFeedback("Saved for future launches. Restart betterVRAMd to apply.", "success");
      completeOperationFeedback(operationId, "Persistent defaults saved. Restart betterVRAMd to apply.");
    } catch (error) {
      status.textContent = "Save failed.";
      setSettingsFeedback("Could not save persistent defaults: " + (formatError(error) || "Persistent settings were not changed."), "error");
      failOperationFeedback(operationId, error);
    } finally {
      button.textContent = originalLabel;
      button.disabled = false;
    }
  });

  byId("projector-file-browser-close").addEventListener("click", () => finishProjectorFileBrowser(null));
  byId("projector-file-browser-cancel").addEventListener("click", () => finishProjectorFileBrowser(null));
  byId("projector-file-browser-clear").addEventListener("click", () => finishProjectorFileBrowser({path:null}));
  byId("projector-file-browser-use").addEventListener("click", () => {
    if (!projectorBrowserSelectedPath) return;
    finishProjectorFileBrowser({path: projectorBrowserSelectedPath});
  });
  byId("projector-file-browser-list").addEventListener("click", async (event) => {
    const file = event.target.closest("button[data-projector-file]");
    if (!file || projectorBrowserLoading) return;
    projectorBrowserSelectedPath = file.dataset.projectorFile;
    byId("projector-file-browser-use").disabled = false;
    byId("projector-file-browser-list").querySelectorAll("[data-projector-file]").forEach((item) => {
      item.classList.toggle("is-selected", item === file);
    });
    const preview = byId("projector-file-browser-preview");
    preview.replaceChildren();
    addText(preview, "small", "Checking projector metadata…", "muted");
    try {
      const compatibility = await previewProjectorCompatibility(
        projectorBrowserModelName, projectorBrowserSelectedPath
      );
      if (projectorBrowserSelectedPath !== file.dataset.projectorFile) return;
      preview.replaceChildren();
      addProjectorCompatibility(
        preview, compatibility.mmproj_compatibility,
        compatibility.mmproj_compatibility_reasons
      );
      for (const reason of compatibility.mmproj_compatibility_reasons || []) {
        addText(preview, "small", reason, "muted");
      }
    } catch (error) {
      preview.replaceChildren();
      addProjectorCompatibility(preview, "unverified", [formatError(error)]);
      addText(preview, "small", formatError(error), "request-error");
    }
  });
  byId("projector-file-browser").addEventListener("click", (event) => {
    if (event.target === byId("projector-file-browser")) finishProjectorFileBrowser(null);
  });
  byId("projector-file-browser").addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      finishProjectorFileBrowser(null);
      return;
    }
    if (event.key !== "Tab") return;
    const dialog = byId("projector-file-browser").querySelector('[role="dialog"]');
    const focusable = [...dialog.querySelectorAll('button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])')]
      .filter((node) => !node.closest("[hidden]"));
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });

  byId("registered-model-search").addEventListener("input", (event) => {
    registeredModelSearchQuery = event.target.value;
    renderRegisteredModels(latestStatus.models || []);
  });
  byId("managed-model-search").addEventListener("input", (event) => {
    managedModelSearchQuery = event.target.value;
    renderModels(latestStatus.models || [], latestStatus);
  });

  byId("model-directory-browse").addEventListener("click", () => {
    void openModelDirectoryBrowser();
  });
  byId("model-directory-browser-close").addEventListener("click", closeModelDirectoryBrowser);
  byId("model-directory-browser-cancel").addEventListener("click", closeModelDirectoryBrowser);
  byId("model-directory-browser").addEventListener("click", (event) => {
    if (event.target === byId("model-directory-browser")) closeModelDirectoryBrowser();
  });
  byId("model-directory-browser-up").addEventListener("click", () => {
    const parent = byId("model-directory-browser-up").dataset.parentPath;
    if (parent && parent !== directoryBrowserCurrentPath) void loadModelDirectoryBrowser(parent);
  });
  byId("model-directory-browser-list").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-directory-path]");
    if (button && !directoryBrowserLoading) void loadModelDirectoryBrowser(button.dataset.directoryPath);
  });
  byId("model-directory-browser-use").addEventListener("click", () => {
    if (!directoryBrowserCurrentPath) return;
    byId("model-discovery-directory").value = directoryBrowserCurrentPath;
    discoveryDirectoryDirty = true;
    closeModelDirectoryBrowser();
  });

  byId("model-discovery-directory").addEventListener("input", () => {
    discoveryDirectoryDirty = true;
  });
  byId("discover-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    discoveryDirectoryDirty = true;
    await scanModelDirectory(byId("model-discovery-directory").value.trim());
  });
  byId("discovered-models").addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-discovered-path][data-register-model]");
    if (!button || button.disabled || modelRegistrationInProgress) return;
    await registerModelWithProgress({
      path: button.dataset.discoveredPath,
      ...(button.dataset.discoveredMmproj
        ? { mmproj_path: button.dataset.discoveredMmproj } : {}),
    });
  });

  byId("registered-models").addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-action='unregister']");
    if (!button || button.disabled) return;
    const name = button.dataset.name;
    if (!await window.betterVRAMdConfirmation.confirm(
      "Unregister " + name + "? This removes its saved registration but does not delete the model or projector files.",
      {confirmLabel: "Unregister", tone: "danger"}
    )) return;
    button.disabled = true;
    const operationId = beginOperationFeedback("Unregister model", "Removing " + name + " from the model registry…");
    try {
      await api("/v1/models/" + encodeURIComponent(name), {method: "DELETE"});
      await refresh();
      await scanModelDirectory(byId("model-discovery-directory").value.trim() || latestConfig?.model_directory || "");
      completeOperationFeedback(operationId, "Model " + name + " unregistered.");
    } catch (error) {
      failOperationFeedback(operationId, error);
      button.disabled = false;
    }
  });

  byId("register-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (modelRegistrationInProgress) return;
    const path = byId("model-path").value.trim();
    const mmproj = byId("mmproj-path").value.trim();
    const succeeded = await registerModelWithProgress({
      path,
      ...(mmproj ? { mmproj_path: mmproj } : {}),
    });
    if (succeeded) {
      byId("model-path").value = "";
      byId("mmproj-path").value = "";
    }
  });

  byId("view-models").addEventListener("change", (event) => {
    const policy = event.target.closest("[data-load-gpu-policy]");
    if (!policy) return;
    const fields = policy.closest(".model-load-advanced-fields");
    const ratioLabel = Array.from(fields?.querySelectorAll("label") || [])
      .find((label) => label.querySelector("[data-load-gpu-ratio]"));
    if (ratioLabel) ratioLabel.hidden = policy.value !== "ratio";
  });

  byId("view-models").addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    const { action, name } = button.dataset;
    // Closing a details panel is presentation-only and must remain available
    // while another model operation is running.
    if (action === "close-details") {
      button.closest(".model-details")?.setAttribute("hidden", "");
      return;
    }
    if (branchCreationInProgress) {
      notice("Wait for the conversation branch operation to finish before changing model state.");
      return;
    }
    if (modelActionInProgress) return;
    const previousName = action === "load" ? getAwakeModelName(latestStatus) : null;
    let projectorPath = null;
    if (action === "projector") {
      const selection = await openProjectorFileBrowser(
        name,
        button.dataset.projector || "",
        button
      );
      if (selection === null) return;
      projectorPath = selection.path;
    }
    if (action === "load" && previousName && previousName !== name) {
      if (!await window.betterVRAMdConfirmation.confirm(
        "Switch to " + name + "? The current model will be put to sleep before the new model is loaded. It may remain as a retained sleeping worker or be unloaded if its placement or resource policy requires it; its registration is preserved.",
        {title: "Switch active model", confirmLabel: "Switch"}
      )) return;
    } else if (action === "unload") {
      if (!await window.betterVRAMdConfirmation.confirm(
        "Unload " + name + "? The worker and model mapping will be released; the model registration will be kept.",
        {confirmLabel: "Unload", tone: "danger"}
      )) return;
    } else if (action === "remove") {
      if (!await window.betterVRAMdConfirmation.confirm(
        "Unregister " + name + "? This also removes its saved registration, unlike unloading.",
        {confirmLabel: "Unregister", tone: "danger"}
      )) return;
    }
    const changesModelState = ["load", "sleep", "unload", "remove", "projector"].includes(action);
    const usesOperationPopup = ["default", "projector", "load", "sleep", "unload", "remove"].includes(action);
    const operationId = usesOperationPopup
      ? beginOperationFeedback(
        action === "default" ? "Set default model"
          : action === "projector" ? "Update projector association"
            : action === "load" ? (previousName && previousName !== name ? "Switch model" : "Load model")
              : action === "sleep" ? "Sleep model"
                : action === "unload" ? "Unload model" : "Unregister model",
        action === "default" ? "Updating the default model…"
          : action === "projector" ? "Updating the projector association…"
            : action === "load" ? "Preparing model load…"
              : action === "sleep" ? "Putting model to sleep…"
                : action === "unload" ? "Unloading model…"
                  : "Removing model registration…"
      ) : null;
    if (changesModelState) modelStateChangeInProgress = true;
    modelActionInProgress = true;
    // Only disable model-row actions. Details-panel Close buttons are
    // presentation controls and must never be disabled by lifecycle work.
    for (const control of byId("models-load-body").querySelectorAll("button[data-action]")) {
      control.disabled = true;
    }
    let successMessage = "";
    let actionError = "";
    const originalLabel = button.textContent;
    button.disabled = true;
    if (action === "inspect" || action === "estimate") {
      button.textContent = action === "inspect" ? "Inspecting…" : "Estimating…";
      // Replace the previous result immediately so stale details cannot be
      // mistaken for the result of the operation currently being requested.
      renderModelActionProgress(name, action);
    }
    try {
      if (action === "inspect") {
        const inspection = await api("/v1/models/" + encodeURIComponent(name) + "/inspect");
        renderInspection(name, inspection);
      } else if (action === "estimate") {
        const modelRow = button.closest("tr");
        const advancedOptions = readModelAdvancedOptions(
          modelRow?.querySelector(".model-load-advanced")
        );
        const estimateQuery = new URLSearchParams(
          Object.entries(advancedOptions).map(([key, value]) => [key, String(value)])
        );
        const estimatePath = "/v1/models/" + encodeURIComponent(name) + "/estimate";
        const estimateQueryString = estimateQuery.toString();
        const estimate = await api(
          estimateQueryString ? estimatePath + "?" + estimateQueryString : estimatePath
        );
        renderEstimate(name, estimate);
      } else if (action === "default") {
        await api("/v1/models/default", { method: "POST", body: JSON.stringify({ name }) });
        successMessage = "Default model updated.";
      } else if (action === "projector") {
        await api("/v1/models/" + encodeURIComponent(name) + "/projector", {
          method: "PATCH",
          body: JSON.stringify({ path: projectorPath }),
        });
        successMessage = projectorPath ? "Projector association updated. Inspect the model to check compatibility." : "Projector association cleared.";
      } else if (action === "load") {
        button.textContent = previousName && previousName !== name ? "Switching…" : "Loading…";
        const stopProgressWatch = startModelLoadProgressWatch(name, operationId);
        try {
          const modelRow = button.closest("tr");
          const loadPayload = {
            name,
            ...readModelAdvancedOptions(modelRow?.querySelector(".model-load-advanced")),
          };
          await api("/v1/models/load", {
            method: "POST",
            body: JSON.stringify(loadPayload),
          });
        } finally {
          await stopProgressWatch();
        }
        successMessage = previousName && previousName !== name
          ? "Model " + name + " is loaded and ready. " + previousName
            + " was transitioned out of active use according to lifecycle policy."
          : "Model " + name + " is loaded and ready.";
      } else if (action === "sleep") {
        button.textContent = "Sleeping…";
        const result = await api("/v1/models/sleep", {
          method: "POST",
          body: JSON.stringify({ name }),
        });
        successMessage = result.retained
          ? "Model " + name + " is sleeping and remains loaded."
          : "Model " + name + " could not remain asleep and was unloaded. Registration was preserved.";
      } else if (action === "unload") {
        button.textContent = "Unloading…";
        await api("/v1/models/unload", { method: "POST", body: JSON.stringify({ name }) });
        successMessage = "Model " + name + " unloaded. Registration was preserved.";
      } else if (action === "remove") {
        button.textContent = "Removing…";
        await api("/v1/models/" + encodeURIComponent(name), { method: "DELETE" });
        successMessage = "Model " + name + " unregistered.";
      }
    } catch (error) {
      if (action === "inspect" || action === "estimate") {
        renderModelActionError(name, action, error);
      } else {
        actionError = error;
        if (action === "load" || action === "unload") {
          renderModelLifecycleError(name, action, error);
        }
      }
    } finally {
      modelActionInProgress = false;
      if (changesModelState) modelStateChangeInProgress = false;
      button.textContent = originalLabel;
      button.disabled = false;
      await refresh();
      if (action === "remove") {
        await scanModelDirectory(
          byId("model-discovery-directory").value.trim() || latestConfig?.model_directory || ""
        );
      }
      if (operationId !== null) {
        if (actionError) failOperationFeedback(operationId, actionError);
        else if (successMessage) completeOperationFeedback(operationId, successMessage);
      }
    }
  });

  byId("model-details").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-action='close-details']");
    if (button) byId("model-details").hidden = true;
  });
  byId("model-load-feedback").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-action='close-details']");
    if (button) byId("model-load-feedback").hidden = true;
  });

  byId("load-older-requests").addEventListener("click", async () => {
    const button = byId("load-older-requests");
    if (requestPageLoading || refreshInProgress) return;
    requestPageLoading = true;
    button.disabled = true;
    try {
      const page = await api("/v1/requests?limit=" + requestPageSize + "&offset=" + requestOffset);
      requestRows = requestRows.concat(page.data || []);
      requestOffset += (page.data || []).length;
      requestTotal = page.pagination?.total ?? requestTotal;
      renderRequests(requestRows);
      button.hidden = !page.pagination?.has_more;
      button.textContent = "Load older requests (" + requestRows.length + " of " + requestTotal + ")";
    } catch (error) {
      notice(error);
    } finally {
      requestPageLoading = false;
      button.disabled = false;
    }
  });

  bindRequestList("requests-list");
  bindRequestList("queue-drawer-list");

  byId("queue-toggle").addEventListener("click", () => {
    if (byId("queue-drawer").hidden) openQueueDrawer();
    else closeQueueDrawer();
  });
  byId("topbar-activity").addEventListener("click", () => {
    if (byId("activity-drawer").hidden) openActivityDrawer();
    else closeActivityDrawer();
  });
  byId("activity-clear").addEventListener("click", () => operationFeedback.clearFinishedOperations());
  byId("activity-close").addEventListener("click", () => closeActivityDrawer());
  byId("activity-backdrop").addEventListener("click", () => closeActivityDrawer());
  operationFeedback.subscribe(renderOperationActivity);
  renderOperationActivity();
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !byId("activity-drawer").hidden) closeActivityDrawer();
  });
  byId("queue-close").addEventListener("click", () => closeQueueDrawer());
  byId("queue-backdrop").addEventListener("click", () => closeQueueDrawer());
  document.addEventListener("keydown", (event) => {
    const directoryBrowserOpen = !byId("model-directory-browser").hidden;
    if (directoryBrowserOpen && event.key === "Tab") {
      const dialog = byId("model-directory-browser").querySelector(".model-directory-browser-dialog");
      const focusable = [...dialog.querySelectorAll(
        "button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex='-1'])"
      )].filter((element) => !element.hidden && element.getClientRects().length > 0);
      if (focusable.length) {
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && (document.activeElement === first || !dialog.contains(document.activeElement))) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && (document.activeElement === last || !dialog.contains(document.activeElement))) {
          event.preventDefault();
          first.focus();
        }
      }
      return;
    }
    if (directoryBrowserOpen && event.key === "Escape") {
      closeModelDirectoryBrowser();
      return;
    }
    const settingsOpen = !byId("view-settings").hidden;
    if (settingsOpen && event.key === "Tab") {
      const dialog = byId("view-settings").querySelector(".settings-modal-dialog");
      const focusable = [...dialog.querySelectorAll(
        "button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex='-1'])"
      )].filter((element) => !element.hidden && element.getClientRects().length > 0);
      if (focusable.length) {
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && (document.activeElement === first || !dialog.contains(document.activeElement))) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && (document.activeElement === last || !dialog.contains(document.activeElement))) {
          event.preventDefault();
          first.focus();
        }
      } else {
        event.preventDefault();
      }
      return;
    }
    if (event.key !== "Escape") return;
    if (settingsOpen) closeSettingsModal();
    else if (!byId("chat-config-drawer").hidden) closeChatConfigDrawer();
    else if (!byId("monitoring-drawer").hidden) closeMonitoringDrawer();
    else if (!byId("queue-drawer").hidden) closeQueueDrawer();
  });

  function selectedChatModelName() {
    return byId("chat-model").value || latestStatus.active_model || latestStatus.default_model || "";
  }

  function selectedChatContextSize() {
    const selectedName = selectedChatModelName();
    const workerContext = Number(latestStatus.workers?.[selectedName]?.context_size);
    if (Number.isInteger(workerContext) && workerContext >= 512) return workerContext;
    const selectedModel = Array.isArray(latestStatus.models)
      ? latestStatus.models.find((model) => model?.name === selectedName)
      : null;
    const modelContext = Number(
      selectedModel?.context_size
      ?? selectedModel?.startup_initialization_options?.context_size
    );
    return Math.max(512, Number.isInteger(modelContext) && modelContext >= 512
      ? modelContext : chatContextSize);
  }

  function reasoningBudgetTokenLimit() {
    const maxTokens = Number(byId("chat-max-tokens").value);
    if (!Number.isInteger(maxTokens) || maxTokens < 1) return 0;
    const answerReserve = Math.max(1, number(latestConfig?.reasoning_answer_reserve_tokens ?? 128));
    const transitionReserve = Math.max(0, number(latestConfig?.reasoning_transition_reserve_tokens ?? 8));
    return Math.max(0, maxTokens - answerReserve - transitionReserve);
  }

  function updateTokenBudgetControls(changedControl = null) {
    const maxTokenInput = byId("chat-max-tokens");
    const maxTokenSlider = byId("chat-max-tokens-percent");
    const outputLimit = Math.max(1, selectedChatContextSize() - 1);
    maxTokenInput.max = String(outputLimit);
    const maxValue = Number(maxTokenInput.value);
    if (changedControl === "chat-max-tokens-percent") {
      maxTokenInput.value = String(Math.max(1, Math.round(1 + (outputLimit - 1) * Number(maxTokenSlider.value) / 100)));
    } else if (Number.isInteger(maxValue) && maxValue >= 1) {
      maxTokenInput.value = String(Math.min(outputLimit, maxValue));
      const resolved = Number(maxTokenInput.value);
      maxTokenSlider.value = String(outputLimit <= 1 ? 100 : Math.round((resolved - 1) * 100 / (outputLimit - 1)));
    } else {
      maxTokenSlider.value = "0";
    }

    const reasoningInput = byId("chat-reasoning-budget");
    const reasoningSlider = byId("chat-reasoning-budget-percent");
    const reasoningLimit = reasoningBudgetTokenLimit();
    reasoningInput.max = String(reasoningLimit);
    const reasoningValue = Number(reasoningInput.value);
    if (changedControl === "chat-reasoning-budget-percent") {
      reasoningInput.value = String(Math.round(reasoningLimit * Number(reasoningSlider.value) / 100));
    } else if (Number.isInteger(reasoningValue) && reasoningValue >= 0) {
      reasoningInput.value = String(Math.min(reasoningLimit, reasoningValue));
      const resolved = Number(reasoningInput.value);
      reasoningSlider.value = String(reasoningLimit > 0 ? Math.round(resolved * 100 / reasoningLimit) : 0);
    } else {
      reasoningSlider.value = "0";
    }
  }

  function updateSamplingValueLabels(formatValues = false) {
    ["chat-temperature", "chat-top-p"].forEach((id) => {
      const control = byId(id);
      const value = Number(control.value);
      if (Number.isFinite(value) && formatValues) control.value = value.toFixed(2);
    });
  }

  ["chat-max-tokens-percent", "chat-reasoning-budget-percent"].forEach((id) => {
    byId(id).addEventListener("input", () => {
      updateTokenBudgetControls(id);
      updateThinkingControl();
      markChatGenerationOverride();
    });
  });
  ["chat-temperature", "chat-top-p"].forEach((id) => {
    byId(id).addEventListener("input", () => updateSamplingValueLabels(false));
    byId(id).addEventListener("change", () => updateSamplingValueLabels(true));
  });
  byId("chat-model").addEventListener("change", () => {
    const modelName = selectedChatModelName();
    restoreChatGenerationSettings(activeConversationId, modelName);
    updateTokenBudgetControls();
    updateThinkingControl();
  });
  ["chat-max-tokens", "chat-reasoning-budget", "chat-temperature", "chat-top-p", "chat-top-k", "chat-priority"].forEach((id) => {
    byId(id).addEventListener("input", () => {
      if (id === "chat-max-tokens" || id === "chat-reasoning-budget") {
        updateTokenBudgetControls(id);
        updateThinkingControl();
      }
      markChatGenerationOverride();
    });
    byId(id).addEventListener("change", () => {
      if (id === "chat-temperature" || id === "chat-top-p") updateSamplingValueLabels(true);
      markChatGenerationOverride();
    });
  });
  byId("chat-reset-defaults").addEventListener("click", () => {
    applyChatGenerationOptions(BUILTIN_CHAT_GENERATION_DEFAULTS);
    persistCurrentChatGenerationSettings();
    setChatGenerationScopeStatus("Built-in settings restored for this conversation and model.");
  });
  byId("chat-thinking").addEventListener("change", () => {
    const selectedName = byId("chat-model").value || latestStatus.active_model || latestStatus.default_model;
    if (!selectedName) return;
    thinkingPreferences[selectedName] = byId("chat-thinking").checked;
    saveThinkingPreferences();
    updateThinkingControl();
  });

  byId("chat-input").addEventListener("input", () => {
    chatComposerRevision += 1;
    chatDraftRestoreEpoch += 1;
    resizeChatInput();
    void queueChatDraftSave();
  });
  updateTokenBudgetControls();
  updateSamplingValueLabels(true);
  updateThinkingControl();
  resizeChatInput();

  byId("chat-input").addEventListener("keydown", (event) => {
    if (event.__betterVRAMdSyntheticEnter) return;
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    byId("chat-form").requestSubmit();
  });

  byId("chat-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (chatSubmissionInProgress) return;
    const input = byId("chat-input");
    const message = input.value.trim();
    if (conversationLoadPending) {
      notice("Wait for the selected conversation to finish restoring before sending.");
      return;
    }
    if (imageReadInProgress) {
      notice("Wait for image attachments to finish reading before sending.");
      return;
    }
    if (libraryReadInProgress) {
      notice("Wait for Library attachments to finish reading before sending.");
      return;
    }
    if (
      !pendingBranchTurn
      && !message
      && pendingImages.length === 0
      && pendingLibraryDocs.length === 0
    ) return;
    if (!pendingBranchTurn && hasAmbiguousImageReference(message)) {
      const picker = byId("chat-image-context-picker");
      if (picker) picker.open = true;
      notice("Which previous image do you mean? Select it under Previous images, then send again.");
      return;
    }
    if (editingConversationMessage) {
      const editState = editingConversationMessage;
      const latestUserMessage = [...chatHistory].reverse().find((item) => item.role === "user");
      const isLatest = latestUserMessage?.messageId === editState.userMessage.messageId;
      if (isLatest) {
        await editSavedMessageAndResubmit(editState.userMessage, message, false);
      } else {
        const choice = await window.betterVRAMdConfirmation.choose(
          activeConversationHasBackup
            ? "This conversation already has a backup. Branching leaves it untouched. Choosing Backup and replace following messages saves the current continuation instead, permanently replacing the previous backup."
            : "This message has later turns. Branching creates a separate chat and leaves this conversation intact. Choosing Backup and replace following messages saves the entire later continuation, then replaces it here with the edited prompt and a fresh answer.",
          {
            title: "Edit an earlier message",
            confirmLabel: "Branch conversation",
            alternateLabel: "Backup and replace",
            alternateTone: "danger",
          }
        );
        if (choice === "branch") {
          await createBranchAndResubmit("edit", editState.userMessage, message, true);
        } else if (choice === "clear") {
          await editSavedMessageAndResubmit(editState.userMessage, message, true);
        }
      }
      return;
    }

    const answerStartedAt = window.performance?.now?.() ?? Date.now();
    const branchTurn = pendingBranchTurn;
    const model = byId("chat-model").value;
    const maxTokens = Number(byId("chat-max-tokens").value);
    const temperature = Number(byId("chat-temperature").value);
    const topP = Number(byId("chat-top-p").value);
    const priority = Number(byId("chat-priority").value);
    const selectedContextSize = selectedChatContextSize();
    if (!Number.isInteger(maxTokens) || maxTokens < 1 || maxTokens >= selectedContextSize) {
      notice("Max tokens must be a positive integer smaller than the configured context size (" + selectedContextSize + ").");
      return;
    }
    if (!Number.isFinite(temperature) || temperature < 0 || temperature > 2) {
      notice("Temperature must be between 0 and 2.");
      return;
    }
    if (!Number.isFinite(topP) || topP <= 0 || topP > 1) {
      notice("Top-p must be greater than 0 and no greater than 1.");
      return;
    }
    if (![-1, 0, 1].includes(priority)) {
      notice("Queue priority must be Low, Normal, or High.");
      return;
    }

    const submittedImages = pendingImages.slice();
    const submittedLibraryDocs = pendingLibraryDocs.slice();
    const submittedImageContextAttachmentIds = [
      ...manualImageContextAttachmentIds,
    ];
    const hasComposerAttachments = submittedImages.length > 0 || submittedLibraryDocs.length > 0;
    const libraryReferences = submittedLibraryDocs.map((file) => ({
      type: "library_document",
      library_file_id: file.id,
      filename: file.filename,
      mime_type: file.mime_type,
      size_bytes: file.size_bytes,
      sha256: file.sha256,
    }));
    const libraryContextParts = submittedLibraryDocs.map((file, index) => ({
      ...libraryReferences[index],
      content_text: file.content_text,
    }));
    const userContent = branchTurn
      ? branchTurn.message.content
      : hasComposerAttachments
        ? [
          ...(message ? [{type: "text", text: message}] : []),
          ...libraryContextParts,
          ...submittedImages.map((item) => ({
            type: "image_url",
            image_url: {url: item.dataUrl},
          })),
        ]
        : message;
    const previousHistory = chatHistory;
    let persistentTurnSubmitted = false;
    let conversationId = null;
    let request = null;
    const draftScopeKey = currentChatDraftScopeKey();
    const pending = [...chatHistory, {role: "user", content: userContent}];

    const clientMessageId = branchTurn
      ? branchTurn.message.clientMessageId
      : typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : "turn-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
    const currentContextMessage = pending[pending.length - 1];
    if (currentContextMessage) currentContextMessage.clientMessageId = clientMessageId;
    chatHistory = pending;

    // The server selects the complete active canonical conversation history.

    const contextNote = byId("chat-context-note");
    contextNote.hidden = true;
    contextNote.textContent = "";

    const userNodes = branchTurn
      ? null
      : appendMessage("user", userContent, "", null, {clientMessageId});
    const assistantNodes = appendMessage("assistant", "");
    const assistantContent = assistantNodes.markdownNode;
    const thinkingContent = assistantNodes.thinkingNode;
    const streamedMarkdownRenderer = window.betterVRAMdMarkdownRenderer
      ? window.betterVRAMdMarkdownRenderer.createStreamRenderer(assistantContent)
      : null;
    let streamedAnswer = "";
    let streamedThinking = "";

    const submissionId = ++activeChatRequestSequence;
    const composerRevisionAtSubmit = chatComposerRevision;
    const draftSnapshot = {
      text: message,
      images: submittedImages.map((item) => ({
        name: item.name,
        size: item.size,
        mimeType: item.mimeType,
        libraryId: item.libraryId || null,
        dataUrl: item.dataUrl,
      })),
    };
    chatSubmissionInProgress = true;
    chatSubmissionOwnerId = submissionId;
    setChatComposerLocked(true);
    byId("send-button").querySelector(".send-button-label").textContent = "Queueing…";
    byId("chat-status").hidden = false;
    byId("chat-status").textContent = "Submitting request to scheduler…";

    try {
      conversationId = branchTurn
        ? activeConversationId
        : await ensureActiveConversation(
          message || (submittedImages.length ? "Image conversation" : "File conversation")
        );
      const selectedModel = model || latestStatus.active_model || Array.from(modelCapabilitiesByName.keys()).find((name) =>
        latestStatus.default_model === name
      );
      // Resolve the active/default placeholder to an explicit model before
      // submission. Otherwise the UI can display the resident model while the
      // API silently falls back to the registry default.
      if (selectedModel && Array.from(byId("chat-model").options).some(
        (option) => option.value === selectedModel
      )) byId("chat-model").value = selectedModel;
      generationSettingsModel = selectedModel || "";
      persistCurrentChatGenerationSettings(conversationId, generationSettingsModel);
      const selectedCapabilities = modelCapabilitiesByName.get(selectedModel);
      const thinkingEnabled = supportsPerRequestThinking(selectedCapabilities)
        ? byId("chat-thinking").checked : undefined;
      // Persistent chat history is rebuilt from the conversation database by
      // the server. Send only this turn's text here; attachments and all prior
      // messages are resolved from their canonical stored records.
      const requestMessages = [{role: "user", content: message}];
    // Branches intentionally retain their explicit prefix. Ordinary chats leave
    // history selection to the server, which loads the complete canonical timeline.
    const branchContextClientMessageIds = branchTurn
      ? pending
        .filter((item) => item.role === "user")
        .map((item) => item.clientMessageId)
        .filter((item) => typeof item === "string" && item.length > 0)
      : null;

      let persistedContent = branchTurn
        ? branchTurn.message.savedContent
        : hasComposerAttachments
          ? [
            ...(message ? [{type: "text", text: message}] : []),
            ...libraryReferences,
          ]
          : message;
      if (submittedImages.length && !branchTurn) {
        const attachmentParts = [];
        for (const item of submittedImages) {
          const uploaded = await api(
            "/v1/conversations/" + encodeURIComponent(conversationId) + "/attachments",
            {
              method: "POST",
              body: JSON.stringify({data_url: item.dataUrl}),
            }
          );
          const attachment = uploaded.data;
          attachmentParts.push({
            type: "image_attachment",
            attachment_id: attachment.attachment_id,
            mime_type: attachment.mime_type,
            size_bytes: attachment.size_bytes,
            sha256: attachment.sha256,
          });
        }
        persistedContent = [
          ...(message ? [{type: "text", text: message}] : []),
          ...libraryReferences,
          ...attachmentParts,
        ];
      }

      if (currentContextMessage) currentContextMessage.savedContent = persistedContent;
      if (Array.isArray(persistedContent)) {
        const imageText = persistedContent
          .filter((part) => part?.type === "text" && typeof part.text === "string")
          .map((part) => part.text)
          .join(" ")
          .trim();
        for (const part of persistedContent) {
          if (part?.type !== "image_attachment" || typeof part.attachment_id !== "string") continue;
          if (!conversationImageAttachments.has(part.attachment_id)) {
            conversationImageAttachments.set(part.attachment_id, {
              id: part.attachment_id,
              label: "Image " + (conversationImageAttachments.size + 1),
              description: imageText ? imageText.replace(/\s+/g, " ").slice(0, 72) : "Image attachment",
              conversationId,
            });
          }
        }
      }
      renderImageContextPicker();

      const controller = typeof AbortController !== "undefined"
        ? new AbortController() : null;
      request = {
        localId: submissionId,
        composerRevisionAtSubmit,
        draftSnapshot,
        modelName: selectedModel,
        conversationId,
        draftScopeKey,
        clientMessageId,
        imageContextAttachmentIds: submittedImageContextAttachmentIds,
        requestId: null,
        controller,
        assistantNodes,
        streamedAnswer: "",
        streamedThinking: "",
        admitted: false,
        status: "submitting",
        started: false,
        startedAt: answerStartedAt,
      };
      request.statusNode = addText(
        assistantNodes.footer, "small", "Submitting…", "chat-request-status"
      );
      request.cancelButton = controller
        ? addText(assistantNodes.footer, "button", "Cancel", "chat-message-action")
        : null;
      if (request.cancelButton) {
        request.cancelButton.type = "button";
        request.cancelButton.addEventListener("click", () => cancelChatRequest(request));
      }
      activeChatRequests.set(request.localId, request);
      updateChatRequestActivity();

      persistentTurnSubmitted = true;
      const completion = await streamChatCompletion({
        ...(selectedModel ? {model: selectedModel} : {}),
        conversation_id: conversationId,
        client_message_id: clientMessageId,
        conversation_content: persistedContent,
        messages: requestMessages,
        ...(branchContextClientMessageIds?.length
          ? {context_client_message_ids: branchContextClientMessageIds}
          : {}),
        ...(submittedImageContextAttachmentIds.length
          ? {image_context_attachment_ids: submittedImageContextAttachmentIds}
          : {}),
        ...(thinkingEnabled !== undefined ? {thinking: thinkingEnabled} : {}),
        max_tokens: maxTokens,
        temperature,
        top_p: topP,
        top_k: Number(byId("chat-top-k").value),
        priority,
        reasoning_budget_tokens: Number(byId("chat-reasoning-budget").value),
      }, controller?.signal, (token) => {
        streamedAnswer += token;
        request.streamedAnswer = streamedAnswer;
        request.started = true;
        if (request.status !== "cancelling") updateChatRequestStatus(request, "running");
        if (streamedMarkdownRenderer) streamedMarkdownRenderer.update(streamedAnswer);
        else assistantContent.textContent = streamedAnswer;
        assistantNodes.setCopyText(streamedAnswer);
        if (activeConversationId === conversationId && assistantNodes.node.isConnected) {
          const area = byId("chat-messages");
          scrollChatRequestIntoView(area, assistantNodes.node, request.requestId);
        }
      }, (channel, token) => {
        if (channel === "tool_activity") {
          if (activeConversationId === conversationId) {
            renderLiveToolActivity(byId("chat-messages"), token, assistantNodes.node, conversationId);
          }
          return;
        }
        if (channel === "request_started") {
          request.requestId = String(token);
          request.started = true;
          assistantNodes.setIdentity(null, request.requestId);
          updateChatRequestStatus(request, "preparing");
          return;
        }
        if (channel === "progress") {
          const stage = typeof token?.stage === "string" ? token.stage : "";
          const message = typeof token?.message === "string" ? token.message : "";
            request.progressStage = stage;
          const status = ["generating", "cleaning_up", "sleeping"].includes(stage)
            ? "running"
            : "preparing";
          if (request.status !== "cancelling") {
            updateChatRequestStatus(request, status, message || undefined);
          }
          return;
        }
        if (channel !== "thinking") return;
        request.started = true;
        streamedThinking += token;
        request.streamedThinking = streamedThinking;
        if (request.status !== "cancelling") updateChatRequestStatus(request, "running");
        if (thinkingContent) {
          thinkingContent.textContent = streamedThinking;
          thinkingContent.parentElement.hidden = !streamedThinking;
          thinkingContent.parentElement.open = true;
        }
        if (activeConversationId === conversationId && assistantNodes.node.isConnected) {
          const area = byId("chat-messages");
          scrollChatRequestIntoView(area, assistantNodes.node, request.requestId);
        }
      }, (requestId) => {
        request.requestId = String(requestId);
        assistantNodes.setIdentity(null, request.requestId);
        setChatRequestComposerReady(request);
        markConversationCurrentAfterSubmission(conversationId);
      });

      const streamedToolResults = completion?.choices?.[0]?.tool_results;
      const liveApprovalRequests = new Map();
      for (const outcome of Array.isArray(streamedToolResults) ? streamedToolResults : []) {
        const approvalRequest = outcome?.approval_request;
        if (
          outcome?.status === "awaiting_approval"
          && typeof outcome.tool_event_id === "string"
          && typeof approvalRequest?.request_id === "string"
        ) {
          liveApprovalRequests.set(outcome.tool_event_id, {
            ...approvalRequest,
            tool_event_id: outcome.tool_event_id,
          });
        }
      }
      const liveToolEventIds = new Set(
        (Array.isArray(streamedToolResults) ? streamedToolResults : [])
          .map((outcome) => outcome?.tool_event_id)
          .filter((eventId) => typeof eventId === "string")
      );
      if (liveToolEventIds.size && activeConversationId === conversationId) {
        try {
          const savedConversation = await api(
            "/v1/conversations/" + encodeURIComponent(conversationId)
          );
          renderConversationToolEvents(
            byId("chat-messages"),
            savedConversation.data?.tool_events || [],
            {
              approvalRequests: liveApprovalRequests,
              onDecision: (approval) => handleToolApprovalDecision(conversationId, approval),
              readOnly: liveApprovalRequests.size === 0,
              onlyEventIds: liveToolEventIds,
            },
          );
          byId("chat-messages").querySelectorAll(".chat-tool-activity[data-tool-event-id]").forEach((activityNode) => {
            if (liveToolEventIds.has(activityNode.dataset.toolEventId)) activityNode.remove();
          });
        } catch (activityError) {
          notice("The response is waiting for Tool approval, but its activity card could not be loaded: " + formatError(activityError));
        }
      }

      if (
        activeConversationId === conversationId
        && pendingBranchTurn?.message?.clientMessageId === clientMessageId
      ) pendingBranchTurn = null;
      const answerElapsedSeconds = Math.max(
        0,
        ((window.performance?.now?.() ?? Date.now()) - answerStartedAt) / 1000,
      );
      const paused = completion?.choices?.[0]?.delta?.paused === true;
      const incomplete = completion?.choices?.[0]?.delta?.incomplete === true
        || completion?.choices?.[0]?.message?.incomplete === true;
      if (paused) {
        if (streamedMarkdownRenderer) streamedMarkdownRenderer.flush(streamedAnswer);
        else assistantContent.textContent = streamedAnswer;
        if (thinkingContent && streamedThinking) thinkingContent.parentElement.open = true;
        if (activeConversationId === conversationId) {
          chatHistory = window.betterVRAMdChatContext.insertAssistantAfterUser(
            chatHistory,
            clientMessageId,
            {
              role: "assistant",
              content: streamedAnswer,
              ...(streamedThinking ? {thinking: streamedThinking} : {}),
              requestId: request.requestId,
            }
          );
        }
        updateChatRequestStatus(request, "waiting", "Waiting for Tool approval");
      } else if (incomplete) {
        const incompleteNotice = streamedThinking
          ? "The model ended after Thinking without a final answer. This turn is incomplete; the conversation remains open. Send a follow-up or retry."
          : "The model ended without a final answer. This turn is incomplete; the conversation remains open. Send a follow-up or retry.";
        if (streamedMarkdownRenderer) streamedMarkdownRenderer.flush(incompleteNotice);
        else assistantContent.textContent = incompleteNotice;
        if (thinkingContent && streamedThinking) thinkingContent.parentElement.open = true;
        const incompleteUser = currentContextMessage;
        if (activeConversationId === conversationId && incompleteUser?.role === "user") {
          chatHistory = chatHistory.map((item) => (
            item.role === "user" && item.clientMessageId === clientMessageId
              ? {...item, incomplete: true} : item
          ));
          chatHistory = window.betterVRAMdChatContext.insertAssistantAfterUser(
            chatHistory,
            clientMessageId,
            {
              role: "assistant",
              content: "",
              ...(streamedThinking ? {thinking: streamedThinking} : {}),
              incomplete: true,
              requestId: request.requestId,
            }
          );
        }
        if (thinkingContent && streamedThinking) thinkingContent.parentElement.open = true;
        notice("The model ended without a final answer. You can continue in this conversation.");
        updateChatRequestStatus(request, "incomplete", "Incomplete");
      } else {
        if (streamedMarkdownRenderer) streamedMarkdownRenderer.flush(streamedAnswer);
        if (thinkingContent && streamedThinking) thinkingContent.parentElement.open = false;
        assistantNodes.setCompletionStats({
          elapsedSeconds: completion?.elapsed_seconds ?? answerElapsedSeconds,
          usage: completion?.usage,
          timings: completion?.timings,
        });
        if (activeConversationId === conversationId) {
          chatHistory = window.betterVRAMdChatContext.insertAssistantAfterUser(
            chatHistory,
            clientMessageId,
            {
              role: "assistant",
              content: streamedAnswer,
              ...(streamedThinking ? {thinking: streamedThinking} : {}),
              requestId: request.requestId,
            }
          );
        }
        updateChatRequestStatus(request, "completed", "Completed");
      }
      try {
        await refresh();
        await refreshConversationHistory();
      } catch (refreshError) {
        if (activeConversationId === conversationId) {
          notice("Response completed, but dashboard refresh failed: " + refreshError.message);
        }
      }
    } catch (error) {
      const cancelled = Boolean(request?.controller?.signal.aborted);
      if (persistentTurnSubmitted) {
        const failedTurn = window.betterVRAMdChatContext.appendFailedTurn(
          [currentContextMessage],
          {
            answer: streamedAnswer,
            thinking: streamedThinking,
            interruption: cancelled ? "cancelled" : "failed",
          }
        );
        const assistantOutcome = failedTurn[failedTurn.length - 1];
        if (!streamedAnswer.trim() && activeConversationId === conversationId) {
          chatHistory = chatHistory.map((item) => (
            item.role === "user" && item.clientMessageId === clientMessageId
              ? {...item, incomplete: true} : item
          ));
        }
        if (activeConversationId === conversationId) {
          chatHistory = window.betterVRAMdChatContext.insertAssistantAfterUser(
            chatHistory,
            clientMessageId,
            {...assistantOutcome, requestId: request?.requestId ?? null}
          );
        }
        const interruptedAnswer = streamedAnswer
          ? streamedAnswer + (cancelled
            ? "\n\n[Generation cancelled]"
            : "\n\n[Generation interrupted: " + formatError(error) + "]")
          : cancelled ? "Generation cancelled." : "Request failed: " + formatError(error);
        if (streamedMarkdownRenderer) streamedMarkdownRenderer.flush(interruptedAnswer);
        else assistantContent.textContent = interruptedAnswer;
        if (thinkingContent && streamedThinking) {
          thinkingContent.textContent = streamedThinking + (cancelled
            ? "\n\n[Thinking interrupted]" : "\n\n[Thinking interrupted]");
          thinkingContent.parentElement.hidden = false;
        }
        if (request) {
          updateChatRequestStatus(
            request,
            cancelled ? "cancelled" : "failed",
            cancelled ? "Cancelled" : "Failed"
          );
        }
        if (activeConversationId === conversationId) {
          notice(cancelled
            ? "Generation cancelled. Worker cleanup continues under manager control."
            : error);
        }
        if (
          activeConversationId === conversationId
          && pendingBranchTurn?.message?.clientMessageId === clientMessageId
        ) pendingBranchTurn = null;
      } else {
        const composerStillOwned = window.betterVRAMdChatContext.chatRequestOwnsComposer(
          activeConversationId,
          chatComposerRevision,
          request || {conversationId, composerRevisionAtSubmit}
        );
        assistantNodes.node.remove();
        userNodes?.node.remove();
        if (composerStillOwned) {
          chatHistory = previousHistory;
          if (!branchTurn) {
            input.value = message;
            void queueChatDraftSave(draftScopeKey);
          } else {
            input.value = window.betterVRAMdMessageActions.messageTextForComposer(
              branchTurn.message.content
            );
            restoreMessageAttachments(branchTurn.message.content);
            input.readOnly = true;
          }
        }
        if (request) updateChatRequestStatus(request, "failed", "Not queued");
        notice(error);
      }
    } finally {
      const ownsSubmission = chatSubmissionOwnerId === submissionId;
      if (!request?.admitted && ownsSubmission) {
        chatSubmissionInProgress = false;
        chatSubmissionOwnerId = null;
        setChatComposerLocked(false);
      }
      if (request) activeChatRequests.delete(request.localId);
      updateChatRequestActivity();
      if (!request?.admitted && ownsSubmission) {
        byId("send-button").querySelector(".send-button-label").textContent = "Send";
      }
      if (activeConversationId === conversationId && !pendingBranchTurn) {
        input.readOnly = false;
      }
      if (activeConversationId === conversationId && conversationId && request?.clientMessageId) {
        void refreshLastTurnMessageActions(
          request.requestId ?? null,
          request.clientMessageId
        );
      }
      void refreshConversationHistory();
    }
  });

  function resetCurrentChat() {
    if (branchCreationInProgress) {
      notice("Wait for the conversation branch operation to finish before starting a new chat.");
      return false;
    }
    if (editingConversationMessage) {
      notice("Finish or cancel the current prompt edit before starting a new chat.");
      return false;
    }
    if (imageReadInProgress || libraryReadInProgress) {
      notice("Wait for attachments to finish reading before starting a new chat.");
      return false;
    }
    if (!releasePendingChatSubmissionForNavigation()) {
      notice("Wait for the message to finish preparing before starting a new chat.");
      return false;
    }
    // Preserve the outgoing conversation's composer before switching to the
    // independent New Chat draft. The save captures its snapshot immediately.
    void queueChatDraftSave(currentChatDraftScopeKey());
    // A New Chat intentionally supersedes a pending conversation restore,
    // but only after every condition that can reject the reset has passed.
    conversationLoadSequence += 1;
    conversationLoadPending = false;
    chatHistory = [];
    manualImageContextAttachmentIds.clear();
    conversationImageAttachments.clear();
    renderImageContextPicker();
    activeConversationId = null;
    activeConversationTitle = null;
    newChatGenerationSettingsScopeId = createNewChatGenerationSettingsScope();
    pendingNewChatToolOverrides.clear();
    pendingNewChatIntegrationSelections.clear();
    newChatToolDefaultsPending = true;
    chatToolRows = [];
    chatToolRowsLoaded = false;
    void refreshChatToolSelector();
    updateChatHeader();
    chatComposerRevision += 1;
    updateChatRequestActivity();
    editingConversationMessage = null;
    pendingBranchTurn = null;
    setComposerEditMode(false);
    byId("chat-input").value = "";
    chatDraftRestoreEpoch += 1;
    byId("chat-input").readOnly = false;
    // A new conversation should target the worker that is already resident,
    // including a retained worker that is currently sleeping. Do not carry
    // over a model selection from the conversation we just left.
    selectPreferredNewChatModel();
    generationSettingsModel = selectedChatModelName();
    restoreChatGenerationSettings(null, generationSettingsModel);
    updateThinkingControl();
    pendingImages = [];
    pendingLibraryDocs = [];
    byId("chat-image-input").value = "";
    byId("chat-file-input").value = "";
    renderPendingImages();
    void restoreChatDraft("new-chat");
    byId("chat-context-note").hidden = true;
    byId("chat-context-note").textContent = "";
    byId("chat-messages").replaceChildren();
    scrollChatToLatest();
    addText(byId("chat-messages"), "div", "New conversation. Select a model, then send a message to begin.", "chat-empty");
    renderConversationHistory();
    notice("");
    return true;
  }

  byId("new-chat").addEventListener("click", () => {
    if (!resetCurrentChat()) return;
    activateView("chat");
    pushWebNavigationState("chat");
    byId("chat-input").focus();
  });
  byId("history-search").addEventListener("input", () => {
    historySearchQuery = byId("history-search").value;
    renderConversationHistory();
  });
  byId("history-load-more").addEventListener("click", async () => {
    const button = byId("history-load-more");
    button.disabled = true;
    button.textContent = "Loading…";
    await refreshConversationHistory({append:true});
    button.disabled = false;
    button.textContent = "Load older conversations";
  });

  byId("history-new-chat").addEventListener("click", () => {
    if (!resetCurrentChat()) return;
    activateView("chat");
    pushWebNavigationState("chat");
    byId("chat-input").focus();
  });
  byId("sidebar-toggle").addEventListener("click", () => {
    const shell = byId("app-shell");
    const isNarrow = window.matchMedia("(max-width: 760px)").matches;
    const className = isNarrow ? "sidebar-open" : "sidebar-collapsed";
    shell.classList.toggle(className);
    byId("sidebar-toggle").setAttribute("aria-expanded", String(
      isNarrow ? shell.classList.contains("sidebar-open") : !shell.classList.contains("sidebar-collapsed")
    ));
  });
  document.querySelectorAll(".sidebar-nav-item").forEach((button) => {
    button.addEventListener("click", () => {
      if (window.matchMedia("(max-width: 760px)").matches) {
        byId("app-shell").classList.remove("sidebar-open");
        byId("sidebar-toggle").setAttribute("aria-expanded", "false");
      }
    });
  });

  byId("monitoring-refresh").addEventListener("click", () => refresh(false, true));
  byId("terminal-pause").addEventListener("click", () => {
    terminalPaused = !terminalPaused;
    byId("terminal-pause").textContent = terminalPaused ? "Resume" : "Pause";
    byId("terminal-status").textContent = terminalPaused ? "Paused" : "Live";
    if (!terminalPaused) void refreshTerminal();
  });
  byId("terminal-clear").addEventListener("click", () => {
    terminalOutputLines = [];
    terminalPendingEntries = [];
    terminalPendingDropped = 0;
    byId("terminal-output").textContent = "Console view cleared. New output will appear here.";
  });
  byId("terminal-latest").addEventListener("click", () => {
    const output = byId("terminal-output");
    output.scrollTop = output.scrollHeight;
  });
  document.addEventListener("selectionchange", () => {
    if (activeViewName === "terminal") {
      const output = byId("terminal-output");
      const detail = byId("terminal-detail");
      if (hasActiveSelectionWithin(output)) {
        byId("terminal-status").textContent = "Selection preserved";
        detail.textContent = "Refresh is waiting until the selected terminal text is no longer selected.";
        detail.classList.add("is-selection-paused");
        detail.hidden = false;
        return;
      }
      if (detail?.classList.contains("is-selection-paused")) {
        detail.classList.remove("is-selection-paused");
        detail.hidden = true;
        appendTerminalEntries();
        byId("terminal-status").textContent = terminalPaused ? "Paused" : "Live";
      }
      return;
    }
    if (activeViewName !== "logs") return;
    const output = byId("logs-output");
    const detail = byId("logs-detail");
    if (hasActiveSelectionWithin(output)) {
      byId("logs-status").textContent = "Selection preserved";
      detail.textContent = "Refresh is waiting until the selected log text is no longer selected.";
      detail.classList.add("is-selection-paused");
      return;
    }
    if (detail?.classList.contains("is-selection-paused")) {
      void refreshSelectedLog().catch((error) => {
        byId("logs-status").textContent = "Unavailable";
        detail.textContent = error.message || "Could not read the selected log file.";
        detail.classList.remove("is-selection-paused");
      });
    }
  });
    byId("logs-refresh").addEventListener("click", () => void refreshLogs(true));
  byId("logs-file-select").addEventListener("change", () => void refreshSelectedLog(true).catch((error) => {
    byId("logs-status").textContent = "Unavailable";
    byId("logs-detail").textContent = error.message || "Could not read the selected log file.";
  }));
  byId("logs-line-count").addEventListener("change", () => void refreshSelectedLog().catch((error) => {
    byId("logs-status").textContent = "Unavailable";
    byId("logs-detail").textContent = error.message || "Could not read the selected log file.";
  }));

  window.addEventListener("bettervramd:code-copied", () => notice("Code block copied."));
  window.addEventListener("bettervramd:code-copy-failed", () => notice("Could not copy this code block. Check browser clipboard permissions."));

  initializeNavigation();
  void refreshChatToolSelector();
  void refreshToolboxManage();
  void restoreChatDraft();
  void checkApiConnection();
  refresh();
  window.setInterval(() => {
    if (!applicationShutdown && !shutdownInProgress) void refreshTopbar();
  }, 2000);
  window.setInterval(() => {
    if (!applicationShutdown && !shutdownInProgress) refresh();
  }, 5000);
  window.setInterval(() => {
    if (!applicationShutdown && !shutdownInProgress && activeViewName === "terminal" && !terminalPaused) {
      void refreshTerminal();
    }
  }, 1000);
  window.setInterval(() => {
    if (!applicationShutdown && !shutdownInProgress && activeViewName === "logs") {
      void refreshLogs(true);
    }
  }, 5000);
})();
