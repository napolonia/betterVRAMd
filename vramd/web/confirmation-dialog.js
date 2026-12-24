(() => {
  "use strict";

  function createConfirmationDialog(doc) {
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
    let dismissedThrough = 0;
    let visibleOperationId = null;
    let statusSuppressed = false;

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
      const rows = [...operations.values()];
      const active = rows.filter((item) => item.active && !item.dismissed)
        .sort((left, right) => left.updatedSequence - right.updatedSequence).at(-1);
      if (active) return active;
      return rows
        .filter((item) => !item.active && !item.dismissed && item.updatedSequence > dismissedThrough)
        .sort((left, right) => left.updatedSequence - right.updatedSequence).at(-1) || null;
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
    }

    function settle(result) {
      if (!pending) return;
      const current = pending;
      pending = null;
      overlay.hidden = true;
      statusSuppressed = false;
      restoreConfirmationPresentation();
      current.resolve(result);
      if (current.returnFocus?.isConnected) current.returnFocus.focus();
      renderStatus();
    }

    function open(text, options, mode, initialValue = "") {
      if (pending) return Promise.resolve(mode === "confirm" ? false : null);

      statusSuppressed = true;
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

    function startOperation(operationTitle, initialMessage) {
      const id = ++nextOperationId;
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
      return id;
    }

    function updateOperation(id, nextMessage, percentage = null) {
      const current = operations.get(id);
      if (!current || !current.active) return false;
      current.message = String(nextMessage || "Working…");
      current.percentage = Number.isFinite(percentage) ? percentage : null;
      current.updatedSequence = ++updateSequence;
      renderStatus();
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
      pruneFinishedOperations();
      renderStatus();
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
      return id;
    }

    function dismissOperation(id = visibleOperationId) {
      const current = operations.get(id);
      if (!current || current.active) return false;
      current.dismissed = true;
      dismissedThrough = Math.max(dismissedThrough, current.updatedSequence);
      for (const [operationId, item] of operations) {
        if (!item.active && item.updatedSequence <= dismissedThrough) operations.delete(operationId);
      }
      renderStatus();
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
    };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {createConfirmationDialog};
  }
  if (typeof window !== "undefined" && window.document) {
    window.betterVRAMdConfirmation = createConfirmationDialog(window.document);
  }
})();
