"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

class FakeButton {
  constructor() {
    this.attributes = {};
    this.listeners = {};
    this.disabled = false;
    this.textContent = "";
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  async click() { await this.listeners.click(); }
}

function loadActions({clipboard, execCommand = () => true} = {}) {
  const document = {
    createElement(tag) {
      if (tag === "button") return new FakeButton();
      return {
        value: "",
        style: {},
        setAttribute() {},
        select() {},
        remove() {},
      };
    },
    body: {appendChild() {}},
    execCommand,
  };
  const navigator = clipboard === undefined ? {} : {clipboard};
  const window = {};
  const source = fs.readFileSync("vramd/web/message-actions.js", "utf8");
  vm.runInNewContext(source, {window, document, navigator, Promise, Error});
  return window.betterVRAMdMessageActions;
}

async function main() {
  const actions = loadActions();
  const plain = (value) => JSON.parse(JSON.stringify(value));
  assert.equal(actions.messageCopyText("plain prompt"), "plain prompt");
  assert.equal(actions.messageCopyText([
    {type: "text", text: "Summarize this"},
    {type: "library_document", filename: "notes.pdf"},
    {type: "image_attachment"},
  ]), "Summarize this\n\nAttached Library document: notes.pdf\n\n[Attached image]");
  assert.equal(actions.messageCopyText([{type: "unsupported"}]), "");

  assert.equal(actions.messageTextForComposer("Original prompt"), "Original prompt");
  assert.equal(actions.messageTextForComposer([
    {type: "text", text: "First line"},
    {type: "library_document", filename: "notes.txt"},
    {type: "text", text: "Second line"},
  ]), "First line\\nSecond line");
  assert.deepEqual(
    actions.buildEditedPersistedContent("Original prompt", "Corrected prompt"),
    "Corrected prompt",
  );
  const savedParts = [
    {type: "text", text: "Old wording"},
    {type: "library_document", library_file_id: "library-1", content_text: "Saved snapshot"},
    {type: "image_attachment", attachment_id: "a".repeat(32), sha256: "b".repeat(64)},
  ];
  const editedParts = actions.buildEditedPersistedContent(savedParts, "New wording");
  assert.deepEqual(plain(editedParts), [
    {type: "text", text: "New wording"},
    savedParts[1],
    savedParts[2],
  ]);
  assert.deepEqual(
    plain(actions.buildEditedPersistedContent(savedParts, "")),
    savedParts.slice(1),
  );
  assert.deepEqual(
    plain(actions.buildEditedPersistedContent([
      {type: "library_document", library_file_id: "library-2"},
    ], "Add context")),
    [
      {type: "text", text: "Add context"},
      {type: "library_document", library_file_id: "library-2"},
    ],
  );

  let copied = "";
  let copiedCount = 0;
  let failure = null;
  const button = actions.createCopyButton(
    () => "assistant answer",
    {
      onCopied: () => { copiedCount += 1; },
      onError: (error) => { failure = error; },
    },
  );
  assert.equal(button.textContent, "⧉");
  assert.equal(button.attributes["aria-label"], "Copy message");
  assert.equal(button.disabled, false);

  const withClipboard = loadActions({
    clipboard: {writeText: async (value) => { copied = value; }},
  });
  const clipboardButton = withClipboard.createCopyButton(
    () => "copy me",
    {onCopied: () => { copiedCount += 1; }},
  );
  await clipboardButton.click();
  assert.equal(copied, "copy me");
  assert.equal(copiedCount, 1);
  assert.equal(clipboardButton.disabled, false);

  const denied = loadActions({
    clipboard: {writeText: async () => { throw new Error("denied"); }},
  });
  const deniedButton = denied.createCopyButton(
    () => "still here",
    {onError: (error) => { failure = error; }},
  );
  await deniedButton.click();
  assert.equal(failure.message, "denied");
  assert.equal(deniedButton.disabled, false);

  let fallbackUsed = false;
  const fallback = loadActions({execCommand: () => { fallbackUsed = true; return true; }});
  const fallbackButton = fallback.createCopyButton(() => "fallback text");
  await fallbackButton.click();
  assert.equal(fallbackUsed, true);

  const disabled = actions.createCopyButton(() => "");
  assert.equal(disabled.disabled, true);
  console.log("Message action tests passed (copy formatting, accessibility, clipboard success/failure, fallback, disabled state).");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
