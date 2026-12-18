"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {createConfirmationDialog} = require("../vramd/web/confirmation-dialog.js");

class FakeElement {
  constructor() {
    this.hidden = false;
    this.textContent = "";
    this.listeners = new Map();
    const classes = new Set();
    this.classList = {
      toggle(name, force) {
        if (force) classes.add(name);
        else classes.delete(name);
      },
      remove(name) { classes.delete(name); },
      contains(name) { return classes.has(name); },
    };
    this.isConnected = true;
    this.focusCount = 0;
    this.value = "";
  }

  setAttribute() {}

  select() {
    this.selected = true;
  }

  addEventListener(name, callback) {
    const listeners = this.listeners.get(name) || [];
    listeners.push(callback);
    this.listeners.set(name, listeners);
  }

  dispatch(name, event = {}) {
    for (const callback of this.listeners.get(name) || []) {
      callback({target: this, preventDefault() {}, ...event});
    }
  }

  focus() {
    this.focusCount += 1;
    this.ownerDocument.activeElement = this;
  }

  getClientRects() {
    return [{}];
  }

  querySelectorAll() {
    return this.focusables || [];
  }

  contains(element) {
    return (this.focusables || []).includes(element);
  }
}

function createHarness() {
  const elements = new Map();
  const doc = {
    activeElement: null,
    listeners: new Map(),
    getElementById(id) {
      if (!elements.has(id)) {
        const element = new FakeElement();
        element.ownerDocument = doc;
        elements.set(id, element);
      }
      return elements.get(id);
    },
    addEventListener(name, callback) {
      const listeners = this.listeners.get(name) || [];
      listeners.push(callback);
      this.listeners.set(name, listeners);
    },
    dispatch(name, event) {
      for (const callback of this.listeners.get(name) || []) {
        callback({preventDefault() {}, ...event});
      }
    },
  };

  [
    "confirmation-modal",
    "confirmation-dialog",
    "confirmation-title",
    "confirmation-message",
    "confirmation-input",
    "confirmation-cancel",
    "confirmation-alternate",
    "confirmation-ok",
  ].forEach((id) => doc.getElementById(id));

  doc.getElementById("confirmation-dialog").focusables = [
    doc.getElementById("confirmation-cancel"),
    doc.getElementById("confirmation-input"),
    doc.getElementById("confirmation-alternate"),
    doc.getElementById("confirmation-ok"),
  ];
  const trigger = new FakeElement();
  trigger.ownerDocument = doc;
  doc.activeElement = trigger;
  return {doc, elements, trigger, api: createConfirmationDialog(doc)};
}

test("OK confirms explicitly and focus returns to the invoking control", async () => {
  const {api, elements, trigger} = createHarness();
  const promise = api.confirm("Delete this item?", {
    title: "Delete item",
    confirmLabel: "Delete",
    tone: "danger",
  });

  assert.equal(elements.get("confirmation-modal").hidden, false);
  assert.equal(elements.get("confirmation-title").textContent, "Delete item");
  assert.equal(elements.get("confirmation-message").textContent, "Delete this item?");
  assert.equal(elements.get("confirmation-ok").textContent, "Delete");
  assert.equal(elements.get("confirmation-cancel").focusCount, 1);

  elements.get("confirmation-ok").dispatch("click");
  assert.equal(await promise, true);
  assert.equal(elements.get("confirmation-modal").hidden, true);
  assert.equal(trigger.focusCount, 1);
});

test("Cancel, Escape, and backdrop dismissal resolve false", async () => {
  for (const mode of ["button", "escape", "backdrop"]) {
    const {api, doc, elements} = createHarness();
    const promise = api.confirm("Continue?");

    if (mode === "button") elements.get("confirmation-cancel").dispatch("click");
    if (mode === "escape") doc.dispatch("keydown", {key: "Escape"});
    if (mode === "backdrop") {
      elements.get("confirmation-modal").dispatch("click", {
        target: elements.get("confirmation-modal"),
      });
    }

    assert.equal(await promise, false, mode);
    assert.equal(elements.get("confirmation-modal").hidden, true);
  }
});

test("Tab and Shift+Tab remain inside the dialog", () => {
  const {api, doc, elements} = createHarness();
  void api.confirm("Stay in this dialog");
  const cancel = elements.get("confirmation-cancel");
  const ok = elements.get("confirmation-ok");

  doc.activeElement = ok;
  doc.dispatch("keydown", {key: "Tab"});
  assert.equal(cancel.focusCount, 2);

  doc.activeElement = cancel;
  doc.dispatch("keydown", {key: "Tab", shiftKey: true});
  assert.equal(ok.focusCount, 1);
});


test("text-entry dialog returns the edited value and restores focus", async () => {
  const {api, elements, trigger} = createHarness();
  const input = elements.get("confirmation-input");
  const promise = api.prompt("Projector GGUF path", "/models/mmproj.gguf", {
    title: "Set projector",
    inputLabel: "Projector GGUF path",
    confirmLabel: "Save",
  });

  assert.equal(elements.get("confirmation-modal").hidden, false);
  assert.equal(elements.get("confirmation-title").textContent, "Set projector");
  assert.equal(input.hidden, false);
  assert.equal(input.value, "/models/mmproj.gguf");
  assert.equal(input.focusCount, 1);
  assert.equal(input.selected, true);

  input.value = "/models/new-mmproj.gguf";
  elements.get("confirmation-ok").dispatch("click");
  assert.equal(await promise, "/models/new-mmproj.gguf");
  assert.equal(elements.get("confirmation-modal").hidden, true);
  assert.equal(trigger.focusCount, 1);
});

test("text-entry dialog cancellation returns null for button, Escape, and backdrop", async () => {
  for (const mode of ["button", "escape", "backdrop"]) {
    const {api, doc, elements} = createHarness();
    const promise = api.prompt("Conversation title", "Draft");

    if (mode === "button") elements.get("confirmation-cancel").dispatch("click");
    if (mode === "escape") doc.dispatch("keydown", {key: "Escape"});
    if (mode === "backdrop") {
      elements.get("confirmation-modal").dispatch("click", {
        target: elements.get("confirmation-modal"),
      });
    }
    assert.equal(await promise, null, mode);
    assert.equal(elements.get("confirmation-modal").hidden, true);
  }
});

test("all WebUI confirmation sites use the reusable dialog", () => {
  const root = path.join(__dirname, "..", "vramd", "web");
  const app = fs.readFileSync(path.join(root, "app.js"), "utf8");
  const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
  const css = fs.readFileSync(path.join(root, "style.css"), "utf8");

  assert.doesNotMatch(app, /window\.confirm\s*\(/);
  const reusableConfirmCalls = app.match(/betterVRAMdConfirmation\.confirm\s*\(/g) || [];
  const allConfirmCalls = app.match(/\.confirm\s*\(/g) || [];
  assert.ok(reusableConfirmCalls.length >= 15, "expected the existing WebUI confirmation coverage");
  assert.equal(allConfirmCalls.length, reusableConfirmCalls.length, "every confirmation call must use the reusable dialog");
  assert.match(html, /confirmation-dialog[\s\S]*?role="dialog"[\s\S]*?aria-modal="true"/);
  assert.match(html, /confirmation-dialog\.js/);
  assert.match(css, /\.confirmation-modal-dialog/);
  assert.match(css, /prefers-reduced-motion: reduce/);

  const modelHandlerStart = app.indexOf('byId("view-models").addEventListener("click", async (event) => {');
  const modelHandlerEnd = app.indexOf('\n  byId("model-details").addEventListener', modelHandlerStart);
  const modelHandler = app.slice(modelHandlerStart, modelHandlerEnd);
  assert.ok(modelHandler.indexOf("betterVRAMdConfirmation.confirm") < modelHandler.indexOf("modelActionInProgress = true;"));
});


test("choice dialog distinguishes branch, clear-following, and cancel", async () => {
  {
    const {api, elements} = createHarness();
    const promise = api.choose("How should the edited prompt continue?", {
      title: "Edit earlier message",
      confirmLabel: "Branch",
      alternateLabel: "Clear following messages",
      alternateTone: "danger",
    });
    assert.equal(elements.get("confirmation-alternate").hidden, false);
    assert.equal(elements.get("confirmation-alternate").classList.contains("danger"), true);
    elements.get("confirmation-ok").dispatch("click");
    assert.equal(await promise, "branch");
  }
  {
    const {api, elements} = createHarness();
    const promise = api.choose("How should the edited prompt continue?");
    elements.get("confirmation-alternate").dispatch("click");
    assert.equal(await promise, "clear");
  }
  {
    const {api, elements} = createHarness();
    const promise = api.choose("How should the edited prompt continue?");
    elements.get("confirmation-cancel").dispatch("click");
    assert.equal(await promise, null);
  }
});



test("three-way choice keeps all visible actions inside the focus trap", () => {
  const {api, doc, elements} = createHarness();
  void api.choose("Choose how to continue");
  const cancel = elements.get("confirmation-cancel");
  const alternate = elements.get("confirmation-alternate");
  const ok = elements.get("confirmation-ok");

  doc.activeElement = alternate;
  doc.dispatch("keydown", {key: "Tab"});
  assert.equal(ok.focusCount, 1);

  doc.activeElement = ok;
  doc.dispatch("keydown", {key: "Tab"});
  assert.equal(cancel.focusCount, 2);
});
