"use strict";

function buildConversationFromRequest(request) {
  if (!request || request.status !== "completed" || !Array.isArray(request.messages)) {
    return null;
  }
  const messages = [];
  for (const item of request.messages) {
    if (!Array.isArray(item) || item.length !== 2) return null;
    const [role, content] = item;
    if (!["system", "developer", "user", "assistant"].includes(role)
      || typeof content !== "string" || !content.trim()) return null;
    messages.push({ role, content });
  }
  if (!messages.some((item) => item.role === "user")
    || typeof request.result?.text !== "string") return null;
  const assistant = { role: "assistant", content: request.result.text };
  if (typeof request.result.reasoning_text === "string" && request.result.reasoning_text) {
    assistant.thinking = request.result.reasoning_text;
  }
  messages.push(assistant);
  return messages;
}

function mergeRequestHistory(existing, newest) {
  const byId = new Map();
  for (const request of existing || []) {
    if (request && request.request_id != null) {
      byId.set(request.request_id, request);
    }
  }
  // Prefer fresh server snapshots for records already present in the UI.
  for (const request of newest || []) {
    if (request && request.request_id != null) {
      byId.set(request.request_id, request);
    }
  }
  return Array.from(byId.values()).sort((left, right) => {
    const leftTime = Number(left.created_at) || 0;
    const rightTime = Number(right.created_at) || 0;
    if (leftTime !== rightTime) return rightTime - leftTime;
    return (Number(right.request_id) || 0) - (Number(left.request_id) || 0);
  });
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { mergeRequestHistory, buildConversationFromRequest };
} else if (typeof window !== "undefined") {
  window.mergeRequestHistory = mergeRequestHistory;
  window.buildConversationFromRequest = buildConversationFromRequest;
}
