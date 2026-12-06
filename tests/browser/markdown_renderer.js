"use strict";

(() => {
  const output = document.getElementById("result");
  const fixture = document.getElementById("fixture");
  const checks = [];
  function check(name, condition) {
    checks.push({ name, passed: Boolean(condition) });
  }

  const renderer = window.betterVRAMdMarkdownRenderer;
  check("renderer dependencies are available", Boolean(renderer && renderer.isReady));

  const markdown = [
    "# Renderer acceptance",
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
    "> A blockquote.",
    "",
    "```python",
    "print('safe')",
    "```",
    "",
    "<script>window.__markdownPwned = true</script>",
    "<img src=x onerror=window.__markdownPwned=true>",
    "",
    "[unsafe](javascript:window.__markdownPwned=true)",
    "[external](https://example.com)",
    "![remote image](https://example.invalid/image.png)"
  ].join("\n");

  if (renderer) renderer.render(fixture, markdown);
  check("semantic heading", Boolean(fixture.querySelector("h1")));
  check("semantic table", Boolean(fixture.querySelector("table th") && fixture.querySelector("table td")));
  check("unordered and ordered lists", Boolean(fixture.querySelector("ul li") && fixture.querySelector("ol li")));
  check("emphasis and inline code", Boolean(fixture.querySelector("strong") && fixture.querySelector("em") && fixture.querySelector("code")));
  check("blockquote", Boolean(fixture.querySelector("blockquote")));
  check("fenced code", Boolean(fixture.querySelector("pre code.language-python")));
  check("raw HTML is not interpreted", fixture.querySelectorAll("script, img").length === 0);
  check("raw HTML did not execute", window.__markdownPwned !== true);
  check("unsafe URL is not retained", !Array.from(fixture.querySelectorAll("a")).some(a => /^javascript:/i.test(a.getAttribute("href") || "")));
  const external = Array.from(fixture.querySelectorAll("a")).find(a => a.href === "https://example.com/");
  check("external links are isolated", Boolean(external && external.target === "_blank" && /noopener/.test(external.rel)));
  check("Markdown images do not initiate remote loads", fixture.querySelectorAll("img").length === 0);

  const sanitizerTarget = document.createElement("div");
  const unsafeFragment = window.DOMPurify.sanitize(
    '<p onclick="window.__markdownPwned=true">safe<img src=x onerror="window.__markdownPwned=true"><a href="javascript:window.__markdownPwned=true">unsafe</a><script>window.__markdownPwned=true</script></p>',
    { ALLOWED_TAGS: ["p", "a"], ALLOWED_ATTR: ["href"], RETURN_DOM_FRAGMENT: true }
  );
  sanitizerTarget.appendChild(unsafeFragment);
  check("sanitizer removes dangerous elements and event attributes",
    sanitizerTarget.querySelectorAll("script, img, [onclick], [onerror]").length === 0);
  check("sanitizer removes unsafe URL schemes",
    !sanitizerTarget.querySelector("a") || !sanitizerTarget.querySelector("a").hasAttribute("href"));

  const asciiTarget = document.createElement("div");
  if (renderer) renderer.render(asciiTarget, "Model | State\\n------+------\\nQwen  | Ready");
  check("plain ASCII table remains plain text", !asciiTarget.querySelector("table"));

  const restoredTarget = document.createElement("div");
  if (renderer) renderer.render(restoredTarget, markdown);
  check("restored message can use the same structured renderer", Boolean(restoredTarget.querySelector("table th") && restoredTarget.querySelector("pre code")));

  const streamTarget = document.createElement("div");
  const stream = renderer && renderer.createStreamRenderer(streamTarget);
  if (stream) {
    stream.update("# Partial");
    stream.update("# Streamed final\n\n| A | B |\n| --- | --- |\n| 1 | 2 |");
    stream.flush();
  }
  check("stream flush settles final Markdown", Boolean(streamTarget.querySelector("h1") && streamTarget.querySelector("table")));

  const passed = checks.every(item => item.passed);
  output.textContent = JSON.stringify({ passed, checks }, null, 2);
  document.documentElement.dataset.testResult = passed ? "passed" : "failed";
  if (!passed) throw new Error("Markdown renderer browser acceptance failed");
})();
