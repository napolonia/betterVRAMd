"use strict";

(async () => {
  const output = document.getElementById("result");
  const fixture = document.getElementById("fixture");
  const checks = [];
  const check = (name, passed) => checks.push({name, passed: Boolean(passed)});
  const originalClipboard = navigator.clipboard;
  let copied = "";
  let copyError = null;
  let copiedCount = 0;

  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: {writeText: async (value) => { copied = value; }},
  });

  const actions = window.betterVRAMdMessageActions;
  check("message action helper loads", Boolean(actions?.createCopyButton));

  let message = "";
  const button = actions.createCopyButton(
    () => message,
    {
      onCopied: () => { copiedCount += 1; },
      onError: (error) => { copyError = error; },
    },
  );
  fixture.appendChild(button);
  check("copy control is icon-only and accessible",
    button.textContent === "⧉"
    && button.getAttribute("aria-label") === "Copy message"
    && !button.textContent.includes("Copy"));
  check("empty streaming response starts disabled", button.disabled);

  message = "A **formatted** response\n\nSecond paragraph.";
  button.refresh();
  check("copy control enables when streamed content arrives", !button.disabled);
  button.click();
  await new Promise((resolve) => setTimeout(resolve, 0));
  check("copies exact plain-text Markdown source", copied === message);
  check("successful copy callback fires once", copiedCount === 1 && copyError === null);

  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: {writeText: async () => { throw new Error("denied"); }},
  });
  button.click();
  await new Promise((resolve) => setTimeout(resolve, 0));
  check("clipboard failure is reported", copyError?.message === "denied");
  check("failed copy leaves message action usable", !button.disabled);

  if (originalClipboard === undefined) {
    delete navigator.clipboard;
  } else {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: originalClipboard,
    });
  }

  const passed = checks.every((item) => item.passed);
  output.textContent = JSON.stringify({passed, checks}, null, 2);
  document.documentElement.dataset.testResult = passed ? "passed" : "failed";
  if (!passed) throw new Error("Message action browser acceptance failed");
})();
