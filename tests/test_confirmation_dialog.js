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
      add(name) { classes.add(name); },
      remove(name) { classes.delete(name); },
      contains(name) { return classes.has(name); },
    };
    this.isConnected = true;
    this.focusCount = 0;
    this.value = 0;
    this.dataset = {};
    this.attributes = {};
  }

  setAttribute(name, value) { this.attributes[name] = String(value); }
  removeAttribute(name) { delete this.attributes[name]; if (name === "data-state") delete this.dataset.state; }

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
    "confirmation-eyebrow",
    "confirmation-progress-row",
    "confirmation-progress",
    "confirmation-progress-value",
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
  return {
    doc,
    elements,
    trigger,
    api: createConfirmationDialog(doc, {
      setTimeout() { return {}; },
      clearTimeout() {},
    }),
  };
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


test("the existing custom popup presents live operation progress and a terminal result", () => {
  const {api, elements} = createHarness();
  const overlay = elements.get("confirmation-modal");
  const dialog = elements.get("confirmation-dialog");
  const progress = elements.get("confirmation-progress");
  const progressValue = elements.get("confirmation-progress-value");
  const dismiss = elements.get("confirmation-ok");

  const operationId = api.startOperation("Load model", "Preparing worker…");
  assert.equal(overlay.hidden, false);
  assert.equal(overlay.classList.contains("is-status"), true);
  assert.equal(dialog.attributes.role, "status");
  assert.equal(dialog.attributes["aria-modal"], undefined);
  assert.equal(elements.get("confirmation-title").textContent, "Load model");
  assert.equal(elements.get("confirmation-progress-row").hidden, false);
  assert.equal(progress.hidden, false);
  assert.equal(dismiss.hidden, true);

  assert.equal(api.updateOperation(operationId, "Loading model weights…", 37), true);
  assert.equal(progress.value, 37);
  assert.equal(progressValue.textContent, "37%");

  assert.equal(api.completeOperation(operationId, "Model ready."), true);
  assert.equal(dialog.dataset.state, "success");
  assert.equal(elements.get("confirmation-message").textContent, "Model ready.");
  assert.equal(elements.get("confirmation-progress-row").hidden, true);
  assert.equal(dismiss.hidden, false);
  assert.equal(dismiss.textContent, "Dismiss");
  dismiss.dispatch("click");
  assert.equal(overlay.hidden, true);
});

test("operation failures use alert semantics and stale progress cannot replace a result", () => {
  const {api, elements} = createHarness();
  const operationId = api.startOperation("Install plugin", "Reading package…");
  assert.equal(api.failOperation(operationId, "Package validation failed."), true);
  const dialog = elements.get("confirmation-dialog");
  assert.equal(dialog.dataset.state, "error");
  assert.equal(dialog.attributes.role, "alert");
  assert.equal(dialog.attributes["aria-live"], "assertive");
  assert.equal(api.updateOperation(operationId, "Late progress", 80), false);
  assert.equal(elements.get("confirmation-message").textContent, "Package validation failed.");
});

test("operation feedback is suspended while a confirmation is open and restored afterward", async () => {
  const {api, elements} = createHarness();
  const operationId = api.startOperation("Model load", "Loading…");
  const confirmation = api.confirm("Continue with another action?");
  assert.equal(elements.get("confirmation-modal").classList.contains("is-status"), false);
  assert.equal(elements.get("confirmation-message").textContent, "Continue with another action?");
  elements.get("confirmation-ok").dispatch("click");
  assert.equal(await confirmation, true);
  assert.equal(elements.get("confirmation-modal").classList.contains("is-status"), true);
  assert.equal(elements.get("confirmation-title").textContent, "Model load");
  api.completeOperation(operationId, "Model ready.");
  assert.equal(elements.get("confirmation-message").textContent, "Model ready.");
});

test("concurrent operation progress remains associated with its originating operation", () => {
  const {api, elements} = createHarness();
  const first = api.startOperation("Model load", "Preparing model…");
  const second = api.startOperation("Plugin update", "Reading package…");
  api.updateOperation(first, "Loading model weights…", 42);
  assert.equal(elements.get("confirmation-title").textContent, "Model load");
  api.completeOperation(second, "Plugin updated.");
  assert.equal(elements.get("confirmation-title").textContent, "Plugin update");
  assert.equal(elements.get("confirmation-message").textContent, "Plugin updated.");
  api.updateOperation(first, "Finishing model load…", 88);
  assert.equal(elements.get("confirmation-title").textContent, "Model load");
  api.completeOperation(first, "Model ready.");
  assert.equal(elements.get("confirmation-message").textContent, "Model ready.");
});

test("transient notices use the same popup and dismiss without resurrecting older results", () => {
  const {api, elements} = createHarness();
  const first = api.startOperation("First operation", "Working…");
  api.completeOperation(first, "First done.");
  const noticeId = api.notify("Copied to clipboard.");
  assert.equal(elements.get("confirmation-title").textContent, "Notification");
  api.dismissOperation(noticeId);
  assert.equal(elements.get("confirmation-modal").hidden, true);
});

test("WebUI operation feedback reuses the confirmation popup rather than a separate banner", () => {
  const root = path.join(__dirname, "..", "vramd", "web");
  const app = fs.readFileSync(path.join(root, "app.js"), "utf8");
  const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
  assert.match(app, /const operationFeedback = window\.betterVRAMdConfirmation/);
  assert.match(app, /operationFeedback\.startOperation\(/);
  assert.match(app, /operationFeedback\.updateOperation\(/);
  assert.match(app, /operationFeedback\.completeOperation\(/);
  assert.match(app, /operationFeedback\.failOperation\(/);
  assert.match(app, /operationFeedback\.notify\(text, isError\)/);
  assert.match(html, /id="confirmation-progress-row"/);
  assert.doesNotMatch(html, /id="notice"/);
  assert.doesNotMatch(html, /operation-feedback\.js/);
  assert.match(html, /id="topbar-activity"/);
  assert.match(html, /id="activity-drawer"/);
  assert.match(html, /id="activity-clear"/);
  assert.match(app, /operationFeedback\.clearFinishedOperations\(\)/);
  assert.match(app, /operationFeedback\.subscribe\(renderOperationActivity\)/);
  assert.match(app, /operationFeedback\.showOperation\(operation\.id\)/);
  assert.match(app, /if \(pageChanged\) operationFeedback\.hideStatus\(\)/);
});


test("a confirmation does not reopen a previously hidden activity popup", async () => {
  const {api, elements} = createHarness();
  const id = api.startOperation("Register model", "Hashing model files…");
  assert.equal(api.hideStatus(), true);
  assert.equal(elements.get("confirmation-modal").hidden, true);
  assert.equal(api.listOperations()[0].id, id);
  assert.equal(api.listOperations()[0].active, true);

  const confirmation = api.confirm("Delete another item?");
  assert.equal(elements.get("confirmation-modal").hidden, false);
  elements.get("confirmation-ok").dispatch("click");
  assert.equal(await confirmation, true);
  assert.equal(elements.get("confirmation-modal").hidden, true);

  assert.equal(api.showOperation(id), true);
  assert.equal(elements.get("confirmation-modal").hidden, false);
  assert.equal(elements.get("confirmation-message").textContent, "Hashing model files…");
});

test("activity updates during a confirmation reopen the latest operation status", async () => {
  const {api, elements} = createHarness();
  const id = api.startOperation("Register model", "Hashing model files…");
  assert.equal(api.hideStatus(), true);

  const confirmation = api.confirm("Delete another item?");
  assert.equal(api.updateOperation(id, "Registering model…", 82), true);
  assert.equal(elements.get("confirmation-message").textContent, "Delete another item?");
  elements.get("confirmation-ok").dispatch("click");
  assert.equal(await confirmation, true);

  assert.equal(elements.get("confirmation-modal").hidden, false);
  assert.equal(elements.get("confirmation-title").textContent, "Register model");
  assert.equal(elements.get("confirmation-message").textContent, "Registering model…");
  assert.equal(elements.get("confirmation-progress").value, 82);
});

test("a dismissed completed activity stays dismissed after a confirmation", async () => {
  const {api, elements} = createHarness();
  const id = api.startOperation("Install plugin", "Installing…");
  api.completeOperation(id, "Plugin installed.");
  assert.equal(api.dismissOperation(id), true);
  assert.equal(elements.get("confirmation-modal").hidden, true);

  const confirmation = api.confirm("Remove another plugin?");
  elements.get("confirmation-ok").dispatch("click");
  assert.equal(await confirmation, true);
  assert.equal(elements.get("confirmation-modal").hidden, true);

  assert.equal(api.showOperation(id), true);
  assert.equal(elements.get("confirmation-modal").hidden, false);
  assert.equal(elements.get("confirmation-message").textContent, "Plugin installed.");
});

test("completed popup auto-dismisses but remains in the session activity log", () => {
  const {doc, elements} = createHarness();
  const scheduled = [];
  const api = createConfirmationDialog(doc, {
    successAutoDismissMs: 25,
    errorAutoDismissMs: 40,
    setTimeout(callback, delay) {
      const timer = {callback, delay, cancelled: false};
      scheduled.push(timer);
      return timer;
    },
    clearTimeout(timer) {
      if (timer) timer.cancelled = true;
    },
  });
  const id = api.startOperation("Load model", "Loading…");
  api.completeOperation(id, "Model ready.");
  assert.equal(scheduled.at(-1).delay, 25);
  scheduled.at(-1).callback();
  assert.equal(elements.get("confirmation-modal").hidden, true);
  assert.equal(api.listOperations()[0].id, id);
  assert.equal(api.listOperations()[0].message, "Model ready.");
});

test("failed popup uses the longer error auto-dismiss and remains recoverable", () => {
  const {doc, elements} = createHarness();
  const scheduled = [];
  const api = createConfirmationDialog(doc, {
    successAutoDismissMs: 25,
    errorAutoDismissMs: 40,
    setTimeout(callback, delay) {
      const timer = {callback, delay};
      scheduled.push(timer);
      return timer;
    },
    clearTimeout() {},
  });
  const id = api.startOperation("Install plugin", "Installing…");
  api.failOperation(id, "Installation failed.");
  assert.equal(scheduled.at(-1).delay, 40);
  scheduled.at(-1).callback();
  assert.equal(elements.get("confirmation-modal").hidden, true);
  assert.equal(api.showOperation(id), true);
  assert.equal(elements.get("confirmation-message").textContent, "Installation failed.");
  assert.equal(elements.get("confirmation-dialog").dataset.state, "error");
});

test("clearing activity removes only finished entries and preserves running operations", () => {
  const {api, elements} = createHarness();
  const running = api.startOperation("Running", "Working");
  const done = api.startOperation("Done", "Working");
  api.completeOperation(done, "Done");
  const failed = api.notify("Failed", true);
  let snapshot;
  const unsubscribe = api.subscribe((items) => { snapshot = items; });
  assert.equal(api.clearFinishedOperations(), 2);
  assert.deepEqual(api.listOperations().map((item) => item.id), [running]);
  assert.deepEqual(snapshot.map((item) => item.id), [running]);
  assert.equal(api.showOperation(failed), false);
  assert.equal(elements.get("confirmation-modal").hidden, true);
  assert.equal(api.updateOperation(running, "Still working", 50), true);
  assert.equal(api.completeOperation(running, "Finished"), true);
  assert.equal(api.clearFinishedOperations(), 1);
  assert.equal(api.clearFinishedOperations(), 0);
  unsubscribe();
});
