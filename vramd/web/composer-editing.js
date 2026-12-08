"use strict";

function getMarkdownListEnterAction(value, selectionStart, selectionEnd = selectionStart) {
  if (typeof value !== "string"
    || !Number.isInteger(selectionStart)
    || selectionStart !== selectionEnd
    || selectionStart < 0
    || selectionStart > value.length) {
    return null;
  }

  const lineStart = value.lastIndexOf("\n", selectionStart - 1) + 1;
  const nextLineBreak = value.indexOf("\n", selectionStart);
  const lineEnd = nextLineBreak < 0 ? value.length : nextLineBreak;
  if (selectionStart !== lineEnd) return null;

  const line = value.slice(lineStart, selectionStart);
  const ordered = line.match(/^([ \t]*)(\d+)([.)])\s+(.+)$/);
  if (ordered) {
    const nextNumber = (BigInt(ordered[2]) + 1n).toString();
    return {
      replaceStart: selectionStart,
      replaceEnd: selectionEnd,
      insertText: "\n" + ordered[1] + nextNumber + ordered[3] + " ",
      kind: "continue",
    };
  }

  const unordered = line.match(/^([ \t]*)([-*+])\s+(.+)$/);
  if (unordered) {
    return {
      replaceStart: selectionStart,
      replaceEnd: selectionEnd,
      insertText: "\n" + unordered[1] + unordered[2] + " ",
      kind: "continue",
    };
  }

  if (/^[ \t]*(?:[-*+]|\d+[.)])\s*$/.test(line)) {
    return {
      replaceStart: lineStart,
      replaceEnd: selectionEnd,
      insertText: "\n",
      kind: "exit",
    };
  }

  return null;
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { getMarkdownListEnterAction };
} else if (typeof window !== "undefined") {
  window.betterVRAMdComposerEditing = { getMarkdownListEnterAction };
}
