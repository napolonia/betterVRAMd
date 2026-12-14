(() => {
  "use strict";

  function createConfirmationDialog(doc) {
    const overlay = doc.getElementById("confirmation-modal");
    const dialog = doc.getElementById("confirmation-dialog");
    const title = doc.getElementById("confirmation-title");
    const message = doc.getElementById("confirmation-message");
    const input = doc.getElementById("confirmation-input");
    const cancelButton = doc.getElementById("confirmation-cancel");
    const confirmButton = doc.getElementById("confirmation-ok");
    const alternateButton = doc.getElementById("confirmation-alternate");
    let pending = null;

    if (!overlay || !dialog || !title || !message || !input || !cancelButton || !confirmButton || !alternateButton) {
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

    function settle(result) {
      if (!pending) return;
      const current = pending;
      pending = null;
      overlay.hidden = true;
      confirmButton.classList.remove("danger");
      alternateButton.classList.remove("danger");
      current.resolve(result);
      if (current.returnFocus?.isConnected) current.returnFocus.focus();
    }

    function open(text, options, mode, initialValue = "") {
      if (pending) return Promise.resolve(mode === "confirm" ? false : null);

      const returnFocus = doc.activeElement;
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
      // Destructive confirmations default to Cancel; text-entry dialogs focus
      // the field so the user can edit the supplied value immediately.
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

    cancelButton.addEventListener("click", cancel);
    confirmButton.addEventListener("click", () => {
      if (!pending) return;
      settle(pending.mode === "prompt" ? pending.input.value : pending.mode === "choose" ? "branch" : true);
    });
    alternateButton.addEventListener("click", () => {
      if (pending?.mode === "choose") settle("clear");
    });
    overlay.addEventListener("click", (event) => {
      if (event.target === overlay) cancel();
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

    return {confirm, prompt, choose};
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {createConfirmationDialog};
  }
  if (typeof window !== "undefined" && window.document) {
    window.betterVRAMdConfirmation = createConfirmationDialog(window.document);
  }
})();
