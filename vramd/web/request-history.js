"use strict";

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
  module.exports = mergeRequestHistory;
} else if (typeof window !== "undefined") {
  window.mergeRequestHistory = mergeRequestHistory;
}
