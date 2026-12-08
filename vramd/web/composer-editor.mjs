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

  const keydownCapture = (event) => {
    if (event[SYNTHETIC_ENTER_FLAG]) return;

    // The library indents selected lines. Promote a collapsed caret to its
    // current line so Tab creates a nested Markdown item rather than inserting
    // spaces at an arbitrary point in the text.
    if (event.key === "Tab" && textarea.selectionStart === textarea.selectionEnd) {
      const value = textarea.value;
      const caret = textarea.selectionStart;
      const lineStart = value.lastIndexOf("\\n", caret - 1) + 1;
      const nextBreak = value.indexOf("\\n", caret);
      const lineEnd = nextBreak === -1 ? value.length : nextBreak;
      if (lineEnd > lineStart) {
        const line = value.slice(lineStart, lineEnd);
        const removedIndent = event.shiftKey
          ? (line.match(/^ {0,4}/)?.[0].length || 0)
          : 0;
        textarea.setSelectionRange(lineStart, lineEnd);
        const restoredCaret = event.shiftKey
          ? Math.max(lineStart, caret - removedIndent)
          : caret + 4;
        queueMicrotask(() => textarea.setSelectionRange(
          Math.min(restoredCaret, textarea.value.length),
          Math.min(restoredCaret, textarea.value.length),
        ));
      }
      return;
    }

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

    textarea.dispatchEvent(forwarded);
    if (!forwarded.defaultPrevented) {
      insertNewline(textarea);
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
