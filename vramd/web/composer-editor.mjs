const SYNTHETIC_ENTER_FLAG = "__betterVRAMdSyntheticEnter";

function isImeKey(event) {
  return event.isComposing || event.keyCode === 229;
}

function dispatchInput(textarea) {
  const EventConstructor = textarea.ownerDocument?.defaultView?.Event || Event;
  textarea.dispatchEvent(new EventConstructor("input", { bubbles: true }));
}

function insertNewline(textarea) {
  const start = textarea.selectionStart;
  const end = textarea.selectionEnd;
  textarea.setRangeText("\n", start, end, "end");
  dispatchInput(textarea);
}

/**
 * Attach Markdown editing behavior to the existing native chat textarea.
 *
 * Ordinary Enter remains the form submission shortcut. Shift+Enter is sent
 * through the editor's existing Enter extension so list prefixes are handled
 * by the library; a newline and input event are supplied for its browser path.
 */
export function installComposerEditing(
  textarea,
  { bootstrapTextareaMarkdown, onSubmit },
) {
  if (!(textarea instanceof textarea.ownerDocument.defaultView.HTMLTextAreaElement)) {
    throw new TypeError("Composer editing requires a textarea element.");
  }
  if (typeof bootstrapTextareaMarkdown !== "function") {
    throw new TypeError("A Markdown textarea bootstrap function is required.");
  }
  if (typeof onSubmit !== "function") {
    throw new TypeError("A composer submit callback is required.");
  }

  let forwardingShiftEnter = false;

  const keydownCapture = (event) => {
    if (event[SYNTHETIC_ENTER_FLAG]) return;
    if (event.key !== "Enter" || isImeKey(event)) return;

    event.preventDefault();
    event.stopImmediatePropagation();

    if (!event.shiftKey) {
      onSubmit();
      return;
    }

    const KeyboardEventConstructor = textarea.ownerDocument.defaultView.KeyboardEvent;
    const forwarded = new KeyboardEventConstructor("keydown", {
      key: "Enter",
      code: "Enter",
      bubbles: true,
      cancelable: true,
    });
    Object.defineProperty(forwarded, SYNTHETIC_ENTER_FLAG, { value: true });

    forwardingShiftEnter = true;
    try {
      textarea.dispatchEvent(forwarded);
      if (!forwarded.defaultPrevented) {
        insertNewline(textarea);
      }
    } finally {
      forwardingShiftEnter = false;
    }
  };

  // Capture runs before the library's target/bubble key handlers. This keeps
  // ordinary Enter from ever reaching its list-continuation extension.
  textarea.addEventListener("keydown", keydownCapture, true);

  const editor = bootstrapTextareaMarkdown(textarea, {
    options: {
      enableIndentExtension: true,
      enablePrefixWrappingExtension: true,
      enableLinkPasteExtension: false,
      enableEmDashExtension: false,
      enableProperLineRemoveBehaviorExtension: false,
      enableOrderedListAutoCorrectExtension: false,
    },
  });

  return {
    dispose() {
      textarea.removeEventListener("keydown", keydownCapture, true);
      editor?.dispose?.();
    },
  };
}
