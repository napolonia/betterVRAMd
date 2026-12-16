"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(root, "vramd/web/index.html"), "utf8");
const app = fs.readFileSync(path.join(root, "vramd/web/app.js"), "utf8");

test("Toolbox navigation exposes only Manage, Settings, and Mock-test", () => {
  const nav = html.match(/<div class="sidebar-nav-submenu" id="tools-submenu" hidden>([\s\S]*?)<\/div>/);
  assert.ok(nav, "Toolbox submenu exists");
  assert.match(nav[1], /data-view-anchor="toolbox-manage">Manage<\/button>/);
  assert.match(nav[1], /data-view-anchor="toolbox-settings">Settings<\/button>/);
  assert.match(nav[1], /data-view-anchor="toolbox-mock-test">Mock-test<\/button>/);
  assert.doesNotMatch(nav[1], /tools-discover|tools-registry|tools-manage/);
  assert.match(html, /<span>Toolbox<\/span>/);
});

test("Toolbox has three distinct page shells and defaults to Manage", () => {
  assert.match(html, /<section id="toolbox-manage"[^>]*data-toolbox-subview="toolbox-manage">/);
  assert.match(html, /<section id="toolbox-settings"[^>]*data-toolbox-subview="toolbox-settings" hidden>/);
  assert.match(html, /<section id="toolbox-mock-test"[^>]*data-toolbox-subview="toolbox-mock-test" hidden>/);
  assert.match(html, /<h2 id="tools-page-title">Manage<\/h2>/);
  assert.match(app, /const selectedToolboxView = toolboxViews\.includes\(selectedAnchor\) \? selectedAnchor : "toolbox-manage"/);
});

test("legacy catalog handlers retain their required DOM identities", () => {
  for (const id of [
    "tools-discover",
    "tools-registry",
    "tools-manage",
    "plugin-add-form",
    "plugins-registry-list",
    "plugins-manage-list",
    "plugins-status",
    "plugins-refresh",
  ]) {
    assert.match(html, new RegExp(`id="${id}"`), `missing legacy element #${id}`);
  }
  assert.match(html, /id="toolbox-legacy-catalog" hidden/);
});

test("Toolbox route activation updates its visible shell and title", () => {
  assert.match(app, /const toolboxViews = \["toolbox-manage", "toolbox-settings", "toolbox-mock-test"\]/);
  assert.match(app, /panel\.hidden = panel\.dataset\.toolboxSubview !== selectedToolboxView/);
  assert.match(app, /"toolbox-manage": "Manage"/);
  assert.match(app, /"toolbox-settings": "Settings"/);
  assert.match(app, /"toolbox-mock-test": "Mock-test"/);
  assert.match(app, /window\\.addEventListener\\("popstate"/);
  assert.match(app, /button\\.setAttribute\\("aria-current", "page"\\)/);
});
