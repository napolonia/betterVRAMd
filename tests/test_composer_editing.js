"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { getMarkdownListEnterAction } = require("../vramd/web/composer-editing.js");

test("continues ordered Markdown lists and increments the number", () => {
  const value = "1. First item";
  assert.deepEqual(getMarkdownListEnterAction(value, value.length), {
    replaceStart: value.length,
    replaceEnd: value.length,
    insertText: "\n2. ",
    kind: "continue",
  });
});

test("continues ordered lists with indentation and closing parenthesis", () => {
  const value = "  9) Nested item";
  assert.equal(
    getMarkdownListEnterAction(value, value.length).insertText,
    "\n  10) "
  );
});

test("continues unordered lists while preserving their marker", () => {
  const value = "  * Keep going";
  assert.equal(
    getMarkdownListEnterAction(value, value.length).insertText,
    "\n  * "
  );
});

test("pressing Enter on an empty list marker exits the list", () => {
  const value = "1. First item\n2. ";
  assert.deepEqual(getMarkdownListEnterAction(value, value.length), {
    replaceStart: "1. First item\n".length,
    replaceEnd: value.length,
    insertText: "\n",
    kind: "exit",
  });
});

test("ordinary text, mid-line cursors, and selected text retain Enter-to-submit behavior", () => {
  const value = "A normal prompt";
  assert.equal(getMarkdownListEnterAction(value, value.length), null);
  assert.equal(getMarkdownListEnterAction("1. item more", 5), null);
  assert.equal(getMarkdownListEnterAction("1. item", 7, 6), null);
});

test("list continuation handles ordered values beyond the safe integer range", () => {
  const value = "9007199254740993. Large number";
  assert.equal(
    getMarkdownListEnterAction(value, value.length).insertText,
    "\n9007199254740994. "
  );
});
