"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {createOperationFeedback} = require("../vramd/web/operation-feedback.js");

class FakeElement {
  constructor() {
    this.hidden = false;
    this.textContent = "";
    this.value = 0;
    this.dataset = {};
    this.attributes = {};
    this.listeners = new Map();
    const classes = new Set();
    this.classList = {
      toggle(name, force) { if (force) classes.add(name); else classes.delete(name); },
      contains(name) { return classes.has(name); },
    };
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(name, callback) {
    const listeners = this.listeners.get(name) || [];
    listeners.push(callback);
    this.listeners.set(name, listeners);
  }
  dispatch(name) {
    for (const callback of this.listeners.get(name) || []) callback({target: this});
  }
}

function createHarness() {
  const elements = new Map();
  const doc = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, new FakeElement());
      return elements.get(id);
    },
  };
  [
    "operation-feedback",
    "operation-feedback-title",
    "operation-feedback-message",
    "operation-feedback-progress",
    "operation-feedback-value",
    "operation-feedback-dismiss",
  ].forEach((id) => doc.getElementById(id));
  return {elements, api: createOperationFeedback(doc)};
}

test("operation popup shows progress and then a persistent success result", () => {
  const {elements, api} = createHarness();
  const id = api.start("Loading model", "Preparing worker…");
  const panel = elements.get("operation-feedback");
  const progress = elements.get("operation-feedback-progress");
  const value = elements.get("operation-feedback-value");

  assert.equal(panel.hidden, false);
  assert.equal(panel.dataset.state, "running");
  assert.equal(elements.get("operation-feedback-title").textContent, "Loading model");
  assert.equal(progress.hidden, false);
  assert.equal(progress.attributes.value, undefined);

  assert.equal(api.update(id, "Loading model weights…", 42), true);
  assert.equal(elements.get("operation-feedback-message").textContent, "Loading model weights…");
  assert.equal(progress.value, 42);
  assert.equal(value.textContent, "42%");

  assert.equal(api.complete(id, "Model is ready."), true);
  assert.equal(panel.dataset.state, "success");
  assert.equal(elements.get("operation-feedback-message").textContent, "Model is ready.");
  assert.equal(progress.hidden, true);
  assert.equal(elements.get("operation-feedback-dismiss").hidden, false);
  assert.equal(api.update(id, "Late progress", 80), false);
});

test("operation popup reports failure distinctly and can be dismissed", () => {
  const {elements, api} = createHarness();
  const id = api.start("Plugin installation", "Reading package…");
  assert.equal(api.fail(id, "Package validation failed."), true);
  const panel = elements.get("operation-feedback");
  assert.equal(panel.dataset.state, "error");
  assert.equal(panel.attributes.role, "alert");
  assert.equal(panel.attributes["aria-live"], "assertive");
  elements.get("operation-feedback-dismiss").dispatch("click");
  assert.equal(panel.hidden, true);
});

test("concurrent operation updates stay associated with their own operation", () => {
  const {elements, api} = createHarness();
  const first = api.start("Model load", "Preparing…");
  const second = api.start("Plugin update", "Downloading…");

  api.update(first, "Loading weights…", 35);
  assert.equal(elements.get("operation-feedback-title").textContent, "Plugin update");

  api.complete(second, "Plugin updated.");
  assert.equal(elements.get("operation-feedback-title").textContent, "Model load");
  assert.equal(elements.get("operation-feedback-message").textContent, "Loading weights…");

  api.complete(first, "Model ready.");
  assert.equal(elements.get("operation-feedback-title").textContent, "Model load");
  assert.equal(elements.get("operation-feedback-message").textContent, "Model ready.");
});

test("dismissing the latest result does not resurrect an older result", () => {
  const {elements, api} = createHarness();
  const first = api.start("First", "Working…");
  api.complete(first, "First done.");
  const second = api.start("Second", "Working…");
  api.complete(second, "Second done.");
  elements.get("operation-feedback-dismiss").dispatch("click");
  assert.equal(elements.get("operation-feedback").hidden, true);
});

test("operation popup markup and styles are loaded by the WebUI", () => {
  const root = path.join(__dirname, "..", "vramd", "web");
  const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
  const css = fs.readFileSync(path.join(root, "style.css"), "utf8");
  assert.match(html, /operation-feedback\.js/);
  assert.match(html, /id="operation-feedback"[^>]*role="status"[^>]*aria-live="polite"/);
  assert.match(html, /id="operation-feedback-progress"/);
  assert.match(css, /\.operation-feedback-popup/);
  assert.match(css, /pointer-events: none/);
});


test("transient notices share the operation popup instead of a page banner", () => {
  const root = path.join(__dirname, "..", "vramd", "web");
  const app = fs.readFileSync(path.join(root, "app.js"), "utf8");
  const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
  assert.match(app, /operationFeedback\.notify\(text, isError\)/);
  assert.match(app, /operationFeedback\.dismiss\(noticeOperationId\)/);
  assert.doesNotMatch(html, /id="notice"/);
});

test("model and Toolbox operations publish progress and one terminal result", () => {
  const root = path.join(__dirname, "..", "vramd", "web");
  const app = fs.readFileSync(path.join(root, "app.js"), "utf8");
  const html = fs.readFileSync(path.join(root, "index.html"), "utf8");

  const loadWatch = app.slice(
    app.indexOf("function startModelLoadProgressWatch("),
    app.indexOf("\n  function renderModelLifecycleError", app.indexOf("function startModelLoadProgressWatch("))
  );
  assert.match(loadWatch, /updateOperationFeedback\(operationId/);

  const runtimeStart = app.indexOf("async function setToolboxPluginRuntime(");
  const runtimeEnd = app.indexOf("\n  async function updateToolboxPlugin", runtimeStart);
  const runtime = app.slice(runtimeStart, runtimeEnd);
  assert.match(runtime, /beginOperationFeedback\(/);
  assert.match(runtime, /completeOperationFeedback\(/);
  assert.match(runtime, /failOperationFeedback\(/);

  const installStart = app.indexOf('byId("toolbox-plugin-install-form")?.addEventListener');
  const installEnd = app.indexOf("\n  let toolboxSettingsRows", installStart);
  const install = app.slice(installStart, installEnd);
  assert.match(install, /updateOperationFeedback\(operationId/);
  assert.match(install, /completeOperationFeedback\(operationId/);
  assert.match(install, /failOperationFeedback\(operationId/);

  assert.doesNotMatch(html, /id="model-operation-feedback"/);
  assert.doesNotMatch(html, /id="model-registration-progress"/);
  assert.doesNotMatch(html, /id="toolbox-install-progress"/);
});
