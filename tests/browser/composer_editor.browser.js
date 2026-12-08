(async () => {
  const results = [];
  const textarea = document.getElementById("chat-input");
  const form = document.getElementById("chat-form");
  let submissions = 0;
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    submissions += 1;
  });

  const check = (name, condition, detail = "") => {
    results.push({ name, passed: Boolean(condition), detail });
  };
  const key = (keyName, { shiftKey = false, isComposing = false, keyCode = 0 } = {}) => {
    const event = new KeyboardEvent("keydown", {
      key: keyName,
      code: keyName === "Enter" ? "Enter" : keyName,
      shiftKey,
      bubbles: true,
      cancelable: true,
      isComposing,
    });
    if (keyCode) Object.defineProperty(event, "keyCode", { get: () => keyCode });
    textarea.dispatchEvent(event);
    return event;
  };
  const tick = () => new Promise((resolve) => queueMicrotask(resolve));

  try {
    textarea.value = "prompt";
    textarea.setSelectionRange(6, 6);
    key("Enter");
    check("Enter submits", submissions === 1 && textarea.value === "prompt", `${submissions} submit(s), value=${JSON.stringify(textarea.value)}`);

    textarea.value = "- first";
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    key("Enter", { shiftKey: true });
    check("Shift+Enter continues unordered list", textarea.value === "- first\n- ", JSON.stringify(textarea.value));

    textarea.value = "1. first";
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    key("Enter", { shiftKey: true });
    check("Shift+Enter continues ordered list", textarea.value === "1. first\n2. ", JSON.stringify(textarea.value));

    textarea.value = "ordinary text";
    textarea.setSelectionRange(8, 8);
    key("Enter", { shiftKey: true });
    check("Shift+Enter inserts plain newline outside list", textarea.value === "ordinary\n text", JSON.stringify(textarea.value));

    textarea.value = "- item";
    textarea.setSelectionRange(3, 3);
    const tabEvent = key("Tab");
    await tick();
    check("Tab indents current Markdown line", tabEvent.defaultPrevented && textarea.value.startsWith("    - item"), `${JSON.stringify(textarea.value)}; prevented=${tabEvent.defaultPrevented}`);

    const outdentEvent = key("Tab", { shiftKey: true });
    await tick();
    check("Shift+Tab outdents current Markdown line", outdentEvent.defaultPrevented && textarea.value === "- item", `${JSON.stringify(textarea.value)}; prevented=${outdentEvent.defaultPrevented}`);

    textarea.value = "compose";
    textarea.setSelectionRange(7, 7);
    key("Enter", { isComposing: true });
    check("IME composition Enter is untouched", submissions === 1 && textarea.value === "compose", `${submissions} submit(s), value=${JSON.stringify(textarea.value)}`);

    textarea.value = "replace me";
    textarea.setSelectionRange(8, 10);
    key("Enter", { shiftKey: true });
    check("Shift+Enter replaces selected text", textarea.value === "replace \n", JSON.stringify(textarea.value));
  } catch (error) {
    check("browser harness execution", false, error?.stack || String(error));
  }

  const passed = results.filter((result) => result.passed).length;
  document.getElementById("results").textContent = results.map((result) =>
    `${result.passed ? "PASS" : "FAIL"} ${result.name}${result.detail ? `: ${result.detail}` : ""}`
  ).join("\n") + `\n${passed}/${results.length} passed`;
  document.body.dataset.result = passed === results.length ? "passed" : "failed";
  document.title = `${passed}/${results.length} composer browser checks`;
})();
