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
    this.selectionEnd = this.selectionStart;
  }
}

function createEditor(value = "") {
  const textarea = new FakeTextarea(value);
  let submits = 0;
  let disposed = false;
  const bootstrapTextareaMarkdown = (element) => {
    element.addEventListener("keydown", (event) => {
      if (event.code === "Enter") {
        element.addEventListener("input", () => {
          element.value = element.value.replace(/\n$/, "\n- ");
        }, { once: true });
      }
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

test("Shift+Enter inserts a newline and forwards the editor key event", () => {
  const state = createEditor("prompt");
  const event = new FakeEvent("keydown", {
    key: "Enter", code: "Enter", shiftKey: true, cancelable: true,
  });
  state.textarea.dispatchEvent(event);
  assert.equal(state.submits, 0);
  assert.equal(state.textarea.value, "prompt\n- ");
});

test("Shift+Enter preserves a selected range replacement", () => {
  const state = createEditor("before selected after");
  state.textarea.selectionStart = 7;
  state.textarea.selectionEnd = 15;
  state.textarea.dispatchEvent(new FakeEvent("keydown", {
    key: "Enter", code: "Enter", shiftKey: true, cancelable: true,
  }));
  assert.equal(state.textarea.value, "before\n-  after");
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

test("Shift+Enter falls back to a plain newline outside a list", () => {
  const state = createEditor("paragraph", { continueLists: false });
  state.textarea.dispatchEvent(new FakeEvent("keydown", {
    key: "Enter", code: "Enter", shiftKey: true, cancelable: true,
  }));
  assert.equal(state.textarea.value, "paragraph\\n");
});

test("Tab reaches the editor indentation handler", () => {
  const state = createEditor("item");
  const event = new FakeEvent("keydown", { key: "Tab", code: "Tab", cancelable: true });
  state.textarea.dispatchEvent(event);
  assert.equal(state.tabEvents, 1);
  assert.equal(event.defaultPrevented, true);
});
