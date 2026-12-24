(() => {
  "use strict";

  function createOperationFeedback(doc) {
    const panel = doc.getElementById("operation-feedback");
    const title = doc.getElementById("operation-feedback-title");
    const message = doc.getElementById("operation-feedback-message");
    const progress = doc.getElementById("operation-feedback-progress");
    const value = doc.getElementById("operation-feedback-value");
    const dismissButton = doc.getElementById("operation-feedback-dismiss");
    if (!panel || !title || !message || !progress || !value || !dismissButton) {
      throw new Error("The operation feedback popup markup is incomplete.");
    }

    const operations = new Map();
    let nextId = 0;
    let updateSequence = 0;
    let dismissedThrough = 0;
    let visibleId = null;

    function pruneFinished() {
      const finished = [...operations.values()]
        .filter((item) => !item.active)
        .sort((left, right) => left.updatedSequence - right.updatedSequence);
      while (finished.length > 20) {
        const oldest = finished.shift();
        operations.delete(oldest.id);
      }
    }

    function selectedOperation() {
      const rows = [...operations.values()];
      const active = rows.filter((item) => item.active && !item.dismissed)
        .sort((left, right) => left.updatedSequence - right.updatedSequence).at(-1);
      if (active) return active;
      const latest = rows
        .filter((item) => !item.active && !item.dismissed && item.updatedSequence > dismissedThrough)
        .sort((left, right) => left.updatedSequence - right.updatedSequence).at(-1);
      return latest || null;
    }

    function render() {
      const current = selectedOperation();
      if (!current) {
        visibleId = null;
        panel.hidden = true;
        return;
      }
      visibleId = current.id;
      panel.hidden = false;
      panel.dataset.state = current.error ? "error" : current.active ? "running" : "success";
      title.textContent = current.title;
      message.textContent = current.message;
      progress.hidden = !current.active;
      if (current.active && Number.isFinite(current.percentage)) {
        progress.value = Math.max(0, Math.min(100, current.percentage));
        value.textContent = Math.round(progress.value) + "%";
        value.hidden = false;
      } else {
        progress.removeAttribute("value");
        value.textContent = "";
        value.hidden = true;
      }
      panel.setAttribute("role", current.error ? "alert" : "status");
      panel.setAttribute("aria-live", current.error ? "assertive" : "polite");
      dismissButton.hidden = current.active;
    }

    function start(operationTitle, initialMessage) {
      const id = ++nextId;
      operations.set(id, {
        id,
        title: String(operationTitle || "Operation"),
        message: String(initialMessage || "Working…"),
        active: true,
        error: false,
        percentage: null,
        dismissed: false,
        updatedSequence: ++updateSequence,
      });
      pruneFinished();
      render();
      return id;
    }

    function update(id, nextMessage, percentage = null) {
      const current = operations.get(id);
      if (!current || !current.active) return false;
      current.message = String(nextMessage || "Working…");
      current.percentage = Number.isFinite(percentage) ? percentage : null;
      current.updatedSequence = ++updateSequence;
      render();
      return true;
    }

    function finish(id, finalMessage, error = false) {
      const current = operations.get(id);
      if (!current || !current.active) return false;
      current.message = String(finalMessage || (error ? "Operation failed." : "Completed."));
      current.active = false;
      current.error = Boolean(error);
      current.percentage = null;
      current.updatedSequence = ++updateSequence;
      pruneFinished();
      render();
      return true;
    }

    function complete(id, finalMessage) {
      return finish(id, finalMessage, false);
    }

    function fail(id, finalMessage) {
      return finish(id, finalMessage, true);
    }

    function notify(notificationMessage, error = false) {
      const id = ++nextId;
      operations.set(id, {
        id,
        title: error ? "Attention" : "Notification",
        message: String(notificationMessage || ""),
        active: false,
        error: Boolean(error),
        percentage: null,
        dismissed: false,
        updatedSequence: ++updateSequence,
      });
      pruneFinished();
      render();
      return id;
    }

    function dismiss(id = visibleId) {
      const current = operations.get(id);
      if (!current || current.active) return false;
      current.dismissed = true;
      dismissedThrough = Math.max(dismissedThrough, current.updatedSequence);
      for (const [operationId, item] of operations) {
        if (!item.active && item.updatedSequence <= dismissedThrough) operations.delete(operationId);
      }
      render();
      return true;
    }

    dismissButton.addEventListener("click", () => dismiss());
    return {start, update, complete, fail, notify, dismiss};
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {createOperationFeedback};
  }
  if (typeof window !== "undefined" && window.document) {
    window.betterVRAMdOperationFeedback = createOperationFeedback(window.document);
  }
})();
