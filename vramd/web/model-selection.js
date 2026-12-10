"use strict";

function preferredNewChatModel(status = {}) {
  const workers = status.workers && typeof status.workers === "object"
    ? Object.entries(status.workers) : [];
  const awake = workers.find(([, worker]) => (
    worker && worker.running === true && worker.sleeping !== true
  ));
  if (awake) return awake[0];

  const activeResident = workers.find(([name, worker]) => (
    name === status.active_model && worker && worker.running === true
  ));
  if (activeResident) return activeResident[0];

  const retained = workers.find(([, worker]) => (
    worker && worker.running === true
  ));
  if (retained) return retained[0];

  // Compatibility with older status payloads that do not expose per-worker
  // state. Do not select an active model that is explicitly asleep.
  if (
    workers.length === 0
    && typeof status.active_model === "string"
    && status.active_model
    && status.worker_running === true
    && status.model_state !== "sleeping"
  ) return status.active_model;

  return typeof status.default_model === "string" ? status.default_model : "";
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {preferredNewChatModel};
}
if (typeof window !== "undefined") {
  window.betterVRAMdModelSelection = {preferredNewChatModel};
}
