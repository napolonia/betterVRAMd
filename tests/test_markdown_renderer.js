"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");
const markdownit = require("../vramd/web/vendor/markdown-it.min.js");

test("vendored markdown-it renders the supported structured Markdown fixture", () => {
  const md = markdownit({ html: false, linkify: true, breaks: false, typographer: false });
  md.disable("image");
  const source = [
    "# Release notes",
    "",
    "A **bold** and *italic* paragraph with `inline code`.",
    "",
    "| Model | State |",
    "| --- | --- |",
    "| Qwen | Ready |",
    "",
    "- First item",
    "- Second item",
    "",
    "1. Ordered one",
    "2. Ordered two",
    "",
    "> A useful quotation.",
    "",
    "```python",
    "print('safe')",
    "```",
    "",
    "<script>window.pwned = true</script>",
    "",
    "![remote image](https://example.invalid/image.png)",
    "",
    "[unsafe](javascript:alert(1))",
    "[safe](https://example.com)"
  ].join("\n");

  const html = md.render(source);
  assert.match(html, /<h1>Release notes<\/h1>/);
  assert.match(html, /<table>/);
  assert.match(html, /<th>Model<\/th>/);
  assert.match(html, /<strong>bold<\/strong>/);
  assert.match(html, /<em>italic<\/em>/);
  assert.match(html, /<code>inline code<\/code>/);
  assert.match(html, /<ul>/);
  assert.match(html, /<ol>/);
  assert.match(html, /<blockquote>/);
  assert.match(html, /<pre><code class="language-python">/);
  assert.match(html, /&lt;script&gt;/);
  assert.doesNotMatch(html, /<script>/);
  assert.doesNotMatch(html, /<img\b/i);
  assert.doesNotMatch(html, /href="javascript:/i);
  assert.match(html, /href="https:\/\/example\.com"/);
});

test("plain ASCII tables are not converted into semantic Markdown tables", () => {
  const md = markdownit({ html: false });
  const html = md.render("Model | State\n------+------\nQwen  | Ready");
  assert.doesNotMatch(html, /<table>/);
  assert.match(html, /Model \| State/);
});
