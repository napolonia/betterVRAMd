import test from "node:test";
import assert from "node:assert/strict";
import { installComposerEditing } from "../vramd/web/composer-editor.mjs";

class FakeEvent {
  constructor(type, options = {}) {
    this.type = type;
    this.key = options.key;
    this.code = options.code;
    this.shiftKey = Boolean(options.shiftKey);
    this.isComposing = Boolean(options.isComposing);
    this.keyCode = options.keyCode || 0;
    this.bubbles = Boolean(options.bubbles);
    this.cancelable = Boolean(options.cancelable);
    this.defaultPrevented = false;
    this.propagationStopped = false;
  }
  preventDefault() { this.defaultPrevented = true; }
  stopImmediatePropagation() { this.propagationStopped = true; }
}

class FakeTextarea {
  constructor(value = "") {
    this.value = value;
    this.selectionStart = value.length;
    this.selectionEnd = value.length;
    this.ownerDocument = {
      defaultView: {
        Event: FakeEvent,
        KeyboardEvent: FakeEvent,
        HTMLTextAreaElement: FakeTextarea,
      },
    };
    this.listeners = new Map();
  }
  addEventListener(type, callback, options = false) {
    const listeners = this.listeners.get(type) || [];
    listeners.push({
      callback,
      capture: typeof options === "boolean" ? options : Boolean(options.capture),
      once: typeof options === "object" && Boolean(options.once),
    });
    this.listeners.set(type, listeners);
  }
  removeEventListener(type, callback, capture = false) {
    this.listeners.set(type, (this.listeners.get(type) || []).filter(
      (entry) => entry.callback !== callback || entry.capture !== capture
    ));
  }
  dispatchEvent(event) {
    for (const entry of [...(this.listeners.get(event.type) || [])]) {
      entry.callback(event);
      if (entry.once) {
        this.listeners.set(event.type, (this.listeners.get(event.type) || []).filter(
          (candidate) => candidate !== entry
        ));
      }
      if (event.propagationStopped) break;
    }
    return !event.defaultPrevented;
  }
  setRangeText(text, start, end, selectionMode) {
    this.value = this.value.slice(0, start) + text + this.value.slice(end);
    const cursor = start + text.length;
    this.selectionStart = selectionMode === "end" ? cursor : start;
    this.selectionEnd = selectionMode === "select" ? cursor : this.selectionStart;
  }
  setSelectionRange(start, end) {
    this.selectionStart = start;
    this.selectionEnd = end;
  }
}

function createEditor(value = "", { continueLists = true } = {}) {
  const textarea = new FakeTextarea(value);
  let submits = 0;
  let tabEvents = 0;
  let disposed = false;

  const bootstrapTextareaMarkdown = (element) => {
    if (continueLists) {
      element.addEventListener("keydown", (event) => {
        if (event.code !== "Enter") return;
        const cursor = element.selectionStart;
        const lineStart = element.value.lastIndexOf("\n", cursor - 1) + 1;
        const line = element.value.slice(lineStart, cursor);
        const bullet = /^(\s*)([-*])\s+.*$/.exec(line);
        const ordered = /^(\s*)(\d+)\.\s+.*$/.exec(line);
        if (!bullet && !ordered) return;
        element.addEventListener("input", () => {
          const position = element.selectionStart;
          const prefix = ordered
            ? `${ordered[1]}${Number(ordered[2]) + 1}. `
            : `${bullet[1]}${bullet[2]} `;
          element.setRangeText(prefix, position, position, "end");
        }, { once: true });
      });
    }
    element.addEventListener("keydown", (event) => {
      if (event.key !== "Tab") return;
      tabEvents += 1;
      const start = element.selectionStart;
      const end = element.selectionEnd;
      const selected = element.value.slice(start, end);
      const updated = selected.split("\n").map((line) => (
        event.shiftKey ? line.replace(/^ {0,4}/, "") : "    " + line
      )).join("\n");
      element.setRangeText(updated, start, end, "select");
      event.preventDefault();
    });
    return { dispose() { disposed = true; } };
  };

  const editor = installComposerEditing(textarea, {
    bootstrapTextareaMarkdown,
    onSubmit: () => { submits += 1; },
  });
  return {
    textarea,
    editor,
    get submits() { return submits; },
    get tabEvents() { return tabEvents; },
    get disposed() { return disposed; },
  };
}

test("Enter submits and does not alter the textarea", () => {
  const state = createEditor("prompt");
  const event = new FakeEvent("keydown", { key: "Enter", code: "Enter", cancelable: true });
  state.textarea.dispatchEvent(event);
  assert.equal(state.submits, 1);
  assert.equal(state.textarea.value, "prompt");
  assert.equal(event.defaultPrevented, true);
});

test("Shift+Enter forwards the editor event and lets its list handler add a prefix", () => {
  const state = createEditor("- item");
  state.textarea.dispatchEvent(new FakeEvent("keydown", {
    key: "Enter", code: "Enter", shiftKey: true, cancelable: true,
  }));
  assert.equal(state.submits, 0);
  assert.equal(state.textarea.value, "- item\n- ");
});

test("Shift+Enter continues an ordered Markdown list", () => {
  const state = createEditor("1. first item");
  state.textarea.dispatchEvent(new FakeEvent("keydown", {
    key: "Enter", code: "Enter", shiftKey: true, cancelable: true,
  }));
  assert.equal(state.textarea.value, "1. first item\n2. ");
});

test("Shift+Enter preserves a selected range replacement", () => {
  const state = createEditor("before selected after");
  state.textarea.selectionStart = 7;
  state.textarea.selectionEnd = 15;
  state.textarea.dispatchEvent(new FakeEvent("keydown", {
    key: "Enter", code: "Enter", shiftKey: true, cancelable: true,
  }));
  assert.equal(state.textarea.value, "before \n after");
});

test("Shift+Enter falls back to a plain newline outside a list", () => {
  const state = createEditor("paragraph", { continueLists: false });
  state.textarea.dispatchEvent(new FakeEvent("keydown", {
    key: "Enter", code: "Enter", shiftKey: true, cancelable: true,
  }));
  assert.equal(state.textarea.value, "paragraph\n");
});

test("Tab indents the current line and restores the caret", async () => {
  const state = createEditor("- item");
  state.textarea.dispatchEvent(new FakeEvent("keydown", {
    key: "Tab", code: "Tab", cancelable: true,
  }));
  await new Promise((resolve) => queueMicrotask(resolve));
  assert.equal(state.textarea.value, "    - item");
  assert.equal(state.textarea.selectionStart, 10);
  assert.equal(state.tabEvents, 1);
});

test("Shift+Tab outdents the current line and restores the caret", async () => {
  const state = createEditor("    - item");
  state.textarea.dispatchEvent(new FakeEvent("keydown", {
    key: "Tab", code: "Tab", shiftKey: true, cancelable: true,
  }));
  await new Promise((resolve) => queueMicrotask(resolve));
  assert.equal(state.textarea.value, "- item");
  assert.equal(state.textarea.selectionStart, 6);
  assert.equal(state.tabEvents, 1);
});

test("IME composition Enter is left untouched", () => {
  const state = createEditor("composing");
  const event = new FakeEvent("keydown", {
    key: "Enter", code: "Enter", isComposing: true, cancelable: true,
  });
  state.textarea.dispatchEvent(event);
  assert.equal(state.submits, 0);
  assert.equal(state.textarea.value, "composing");
  assert.equal(event.defaultPrevented, false);
});

test("IME keyCode 229 is left untouched", () => {
  const state = createEditor("composing");
  const event = new FakeEvent("keydown", {
    key: "Enter", code: "Enter", keyCode: 229, cancelable: true,
  });
  state.textarea.dispatchEvent(event);
  assert.equal(state.submits, 0);
  assert.equal(event.defaultPrevented, false);
});

test("dispose removes the adapter and disposes the editor", () => {
  const state = createEditor("prompt");
  state.editor.dispose();
  const event = new FakeEvent("keydown", { key: "Enter", code: "Enter", cancelable: true });
  state.textarea.dispatchEvent(event);
  assert.equal(state.submits, 0);
  assert.equal(state.disposed, true);
});
