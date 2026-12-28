(() => {
  "use strict";

  function createConfirmationDialog(doc, options = {}) {
    const overlay = doc.getElementById("confirmation-modal");
    const dialog = doc.getElementById("confirmation-dialog");
    const eyebrow = doc.getElementById("confirmation-eyebrow");
    const title = doc.getElementById("confirmation-title");
    const message = doc.getElementById("confirmation-message");
    const input = doc.getElementById("confirmation-input");
    const cancelButton = doc.getElementById("confirmation-cancel");
    const confirmButton = doc.getElementById("confirmation-ok");
    const alternateButton = doc.getElementById("confirmation-alternate");
    const progressRow = doc.getElementById("confirmation-progress-row");
    const progress = doc.getElementById("confirmation-progress");
    const progressValue = doc.getElementById("confirmation-progress-value");
    let pending = null;
    const operations = new Map();
    let nextOperationId = 0;
    let updateSequence = 0;
    let visibleOperationId = null;
    let statusSuppressed = false;
    let statusTimer = null;
    let statusTimerOperationId = null;
    const subscribers = new Set();
    const scheduleTimeout = options.setTimeout || setTimeout;
    const cancelTimeout = options.clearTimeout || clearTimeout;
    const successAutoDismissMs = Number.isFinite(options.successAutoDismissMs)
      ? Math.max(0, options.successAutoDismissMs) : 8000;
    const errorAutoDismissMs = Number.isFinite(options.errorAutoDismissMs)
      ? Math.max(0, options.errorAutoDismissMs) : 12000;

    if (!overlay || !dialog || !eyebrow || !title || !message || !input || !cancelButton || !confirmButton || !alternateButton
      || !progressRow || !progress || !progressValue) {
      throw new Error("The confirmation dialog markup is incomplete.");
    }

    function focusableElements() {
      const selector = [
        "button:not([disabled])",
        "input:not([disabled])",
        "select:not([disabled])",
        "textarea:not([disabled])",
        "a[href]",
        "[tabindex]:not([tabindex='-1'])",
      ].join(", ");
      return [...dialog.querySelectorAll(selector)]
        .filter((element) => !element.hidden && element.getClientRects().length > 0);
    }

    function pruneFinishedOperations() {
      const finished = [...operations.values()]
        .filter((item) => !item.active)
        .sort((left, right) => left.updatedSequence - right.updatedSequence);
      while (finished.length > 20) {
        const oldest = finished.shift();
        operations.delete(oldest.id);
      }
    }

    function selectedOperation() {
      const visible = operations.get(visibleOperationId);
      if (visible && !visible.dismissed) return visible;
      return [...operations.values()]
        .filter((item) => !item.dismissed)
        .sort((left, right) => left.updatedSequence - right.updatedSequence).at(-1) || null;
    }

    function clearStatusTimer() {
      if (statusTimer !== null) cancelTimeout(statusTimer);
      statusTimer = null;
      statusTimerOperationId = null;
    }

    function emitChange() {
      const snapshot = listOperations();
      for (const listener of subscribers) listener(snapshot);
    }

    function scheduleAutoDismiss(current) {
      if (!current || current.active || current.dismissed) {
        clearStatusTimer();
        return;
      }
      if (statusTimer !== null && statusTimerOperationId === current.id) return;
      clearStatusTimer();
      const duration = current.error ? errorAutoDismissMs : successAutoDismissMs;
      if (duration <= 0) {
        hideStatus();
        return;
      }
      statusTimerOperationId = current.id;
      statusTimer = scheduleTimeout(() => {
        if (visibleOperationId === current.id && !pending) hideStatus();
      }, duration);
    }

    function listOperations() {
      return [...operations.values()]
        .sort((left, right) => right.updatedSequence - left.updatedSequence)
        .map((item) => ({
          id: item.id,
          title: item.title,
          message: item.message,
          active: item.active,
          error: item.error,
          percentage: item.percentage,
          dismissed: item.dismissed,
          updatedSequence: item.updatedSequence,
        }));
    }

    function subscribe(listener) {
      if (typeof listener !== "function") return () => {};
      subscribers.add(listener);
      return () => subscribers.delete(listener);
    }

    function restoreConfirmationPresentation() {
      overlay.classList.remove("is-status");
      dialog.setAttribute("role", "dialog");
      dialog.setAttribute("aria-modal", "true");
      dialog.setAttribute("aria-labelledby", "confirmation-title");
      dialog.setAttribute("aria-describedby", "confirmation-message");
      dialog.removeAttribute("aria-live");
      dialog.removeAttribute("data-state");
      eyebrow.textContent = "CONFIRM ACTION";
      confirmButton.classList.remove("danger");
      alternateButton.classList.remove("danger");
      cancelButton.hidden = false;
      confirmButton.hidden = false;
      alternateButton.hidden = true;
      progressRow.hidden = true;
      progress.hidden = true;
      progress.removeAttribute("value");
      progressValue.hidden = true;
      progressValue.textContent = "";
    }

    function renderStatus() {
      if (pending || statusSuppressed) return;
      const current = selectedOperation();
      if (!current) {
        visibleOperationId = null;
        clearStatusTimer();
        overlay.hidden = true;
        overlay.classList.remove("is-status");
        return;
      }
      visibleOperationId = current.id;
      overlay.hidden = false;
      overlay.classList.add("is-status");
      dialog.setAttribute("role", current.error ? "alert" : "status");
      dialog.removeAttribute("aria-modal");
      dialog.setAttribute("aria-labelledby", "confirmation-title");
      dialog.setAttribute("aria-describedby", "confirmation-message");
      dialog.dataset.state = current.error ? "error" : current.active ? "running" : "success";
      eyebrow.textContent = "OPERATION";
      title.textContent = current.title;
      message.textContent = current.message;
      input.hidden = true;
      cancelButton.hidden = true;
      alternateButton.hidden = true;
      confirmButton.hidden = current.active;
      confirmButton.textContent = "Dismiss";
      confirmButton.classList.remove("danger");
      progressRow.hidden = !current.active;
      progress.hidden = !current.active;
      if (current.active && Number.isFinite(current.percentage)) {
        progress.value = Math.max(0, Math.min(100, current.percentage));
        progressValue.textContent = Math.round(progress.value) + "%";
        progressValue.hidden = false;
      } else {
        progress.removeAttribute("value");
        progressValue.textContent = "";
        progressValue.hidden = true;
      }
      dialog.setAttribute("aria-live", current.error ? "assertive" : "polite");
      scheduleAutoDismiss(current);
    }

    function hideStatus() {
      if (pending) return false;
      statusSuppressed = true;
      clearStatusTimer();
      overlay.hidden = true;
      overlay.classList.remove("is-status");
      return true;
    }

    function showOperation(id) {
      const current = operations.get(id);
      if (!current) return false;
      current.dismissed = false;
      visibleOperationId = id;
      statusSuppressed = false;
      clearStatusTimer();
      renderStatus();
      return true;
    }

    function settle(result) {
      if (!pending) return;
      const current = pending;
      pending = null;
      overlay.hidden = true;
      statusSuppressed = current.activityChanged ? false : current.previousStatusSuppressed;
      restoreConfirmationPresentation();
      current.resolve(result);
      if (current.returnFocus?.isConnected) current.returnFocus.focus();
      renderStatus();
    }

    function open(text, options, mode, initialValue = "") {
      if (pending) return Promise.resolve(mode === "confirm" ? false : null);

      const previousStatusSuppressed = statusSuppressed;
      statusSuppressed = true;
      clearStatusTimer();
      restoreConfirmationPresentation();
      const returnFocus = doc.activeElement;
      eyebrow.textContent = "CONFIRM ACTION";
      title.textContent = options.title || (mode === "prompt" ? "Enter a value" : "Please confirm");
      message.textContent = String(text ?? "");
      cancelButton.textContent = options.cancelLabel || "Cancel";
      confirmButton.textContent = options.confirmLabel || (mode === "prompt" ? "Save" : "OK");
      confirmButton.classList.toggle("danger", options.tone === "danger");
      alternateButton.hidden = mode !== "choose";
      alternateButton.textContent = options.alternateLabel || "Clear following messages";
      alternateButton.classList.toggle("danger", mode === "choose" && options.alternateTone === "danger");
      input.hidden = mode !== "prompt";
      input.value = mode === "prompt" ? String(initialValue ?? "") : "";
      input.setAttribute("aria-label", options.inputLabel || "Value");
      overlay.hidden = false;

      const promise = new Promise((resolve) => {
        pending = {
          resolve,
          returnFocus,
          mode,
          input,
          previousStatusSuppressed,
          activityChanged: false,
        };
      });
      if (mode === "prompt") {
        input.focus();
        input.select?.();
      } else {
        cancelButton.focus();
      }
      return promise;
    }

    function confirm(text, options = {}) {
      return open(text, options, "confirm");
    }

    function prompt(text, initialValue = "", options = {}) {
      return open(text, options, "prompt", initialValue);
    }

    function choose(text, options = {}) {
      return open(text, options, "choose");
    }

    function cancel() {
      settle(pending?.mode === "prompt" || pending?.mode === "choose" ? null : false);
    }

    function markActivityChanged() {
      if (pending) pending.activityChanged = true;
      statusSuppressed = false;
    }

    function startOperation(operationTitle, initialMessage) {
      const id = ++nextOperationId;
      clearStatusTimer();
      markActivityChanged();
      visibleOperationId = id;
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
      pruneFinishedOperations();
      renderStatus();
      emitChange();
      return id;
    }

    function updateOperation(id, nextMessage, percentage = null) {
      const current = operations.get(id);
      if (!current || !current.active) return false;
      current.message = String(nextMessage || "Working…");
      current.percentage = Number.isFinite(percentage) ? percentage : null;
      markActivityChanged();
      current.updatedSequence = ++updateSequence;
      visibleOperationId = id;
      renderStatus();
      emitChange();
      return true;
    }

    function finishOperation(id, finalMessage, error = false) {
      const current = operations.get(id);
      if (!current || !current.active) return false;
      current.message = String(finalMessage || (error ? "Operation failed." : "Completed."));
      current.active = false;
      current.error = Boolean(error);
      current.percentage = null;
      current.updatedSequence = ++updateSequence;
      markActivityChanged();
      visibleOperationId = id;
      pruneFinishedOperations();
      renderStatus();
      emitChange();
      return true;
    }

    function completeOperation(id, finalMessage) {
      return finishOperation(id, finalMessage, false);
    }

    function failOperation(id, finalMessage) {
      return finishOperation(id, finalMessage, true);
    }

    function notify(notificationMessage, error = false) {
      const id = ++nextOperationId;
      clearStatusTimer();
      markActivityChanged();
      visibleOperationId = id;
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
      pruneFinishedOperations();
      renderStatus();
      emitChange();
      return id;
    }

    function clearFinishedOperations() {
      let removed = 0;
      for (const [id, item] of operations) {
        if (item.active) continue;
        operations.delete(id);
        removed++;
        if (visibleOperationId === id) {
          visibleOperationId = null;
          hideStatus();
        }
      }
      if (removed) emitChange();
      return removed;
    }

    function dismissOperation(id = visibleOperationId) {
      const current = operations.get(id);
      if (!current || current.active) return false;
      current.dismissed = true;
      if (visibleOperationId === id) hideStatus();
      else renderStatus();
      emitChange();
      return true;
    }

    cancelButton.addEventListener("click", cancel);
    confirmButton.addEventListener("click", () => {
      if (!pending) {
        dismissOperation();
        return;
      }
      settle(pending.mode === "prompt" ? pending.input.value : pending.mode === "choose" ? "branch" : true);
    });
    alternateButton.addEventListener("click", () => {
      if (pending?.mode === "choose") settle("clear");
    });
    overlay.addEventListener("click", (event) => {
      if (event.target === overlay && pending) cancel();
    });

    doc.addEventListener("focusin", (event) => {
      if (pending && !dialog.contains(event.target)) cancelButton.focus();
    });

    doc.addEventListener("keydown", (event) => {
      if (!pending) return;
      if (event.key === "Escape") {
        event.preventDefault();
        cancel();
        return;
      }
      if (event.key !== "Tab") return;

      const focusable = focusableElements();
      if (!focusable.length) {
        event.preventDefault();
        dialog.focus();
        return;
      }
      const currentIndex = focusable.indexOf(doc.activeElement);
      const step = event.shiftKey ? -1 : 1;
      const nextIndex = currentIndex < 0
        ? (event.shiftKey ? focusable.length - 1 : 0)
        : (currentIndex + step + focusable.length) % focusable.length;
      event.preventDefault();
      focusable[nextIndex].focus();
    });

    return {
      confirm,
      prompt,
      choose,
      startOperation,
      updateOperation,
      completeOperation,
      failOperation,
      notify,
      dismissOperation,
      hideStatus,
      showOperation,
      listOperations,
      clearFinishedOperations,
      subscribe,
    };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {createConfirmationDialog};
  }
  if (typeof window !== "undefined" && window.document) {
    window.betterVRAMdConfirmation = createConfirmationDialog(window.document);
  }
})();
