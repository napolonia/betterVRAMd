"use strict";

(() => {
  function writeClipboard(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      return navigator.clipboard.writeText(text);
    }

    const field = document.createElement("textarea");
    field.value = text;
    field.setAttribute("readonly", "");
    field.style.position = "fixed";
    field.style.opacity = "0";
    document.body.appendChild(field);
    field.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } finally {
      field.remove();
    }
    return copied ? Promise.resolve() : Promise.reject(new Error("Clipboard access is unavailable."));
  }

  function messageCopyText(content) {
    if (typeof content === "string") return content;
    if (!Array.isArray(content)) return "";
    return content.flatMap((part) => {
      if (part?.type === "text" && typeof part.text === "string") return [part.text];
      if (part?.type === "library_document" && typeof part.filename === "string") {
        return ["Attached Library document: " + part.filename];
      }
      if (part?.type === "image_url" || part?.type === "image_attachment") {
        return ["[Attached image]"];
      }
      return [];
    }).join("\n\n");
  }

  function messageTextForComposer(content) {
    if (typeof content === "string") return content;
    if (!Array.isArray(content)) return "";
    return content
      .filter((part) => part?.type === "text" && typeof part.text === "string")
      .map((part) => part.text)
      .join("\n");
  }

  function createCopyButton(getText, callbacks = {}, label = "Copy message") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "chat-copy-button";
    button.textContent = "⧉";
    button.title = label;
    button.setAttribute("aria-label", label);

    button.refresh = () => {
      const text = getText();
      button.disabled = typeof text !== "string" || text.trim().length === 0;
    };
    button.refresh();

    button.addEventListener("click", async () => {
      const text = getText();
      if (typeof text !== "string" || !text.trim()) return;
      button.disabled = true;
      try {
        await writeClipboard(text);
        if (typeof callbacks.onCopied === "function") callbacks.onCopied();
      } catch (error) {
        if (typeof callbacks.onError === "function") callbacks.onError(error);
      } finally {
        button.refresh();
      }
    });

    return button;
  }

  window.betterVRAMdMessageActions = {
    createCopyButton,
    messageCopyText,
    messageTextForComposer,
  };
})();
