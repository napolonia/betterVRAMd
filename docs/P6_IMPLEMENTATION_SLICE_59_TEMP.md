# P6 Implementation Slice 59: Real-model Tool-call protocol and approval response contract

## Objective

Fix the missing Allow/Deny controls in real model-driven chat and establish the correct reference behavior for model-native Tool-call formatting. Keep protocol diagnosis separate from application authorization and UI rendering.

## Findings from reference implementations

### LM Studio

Official reference: https://lmstudio.ai/docs/developer/openai-compat/tools

- Receives ordinary OpenAI-style `tools` function definitions.
- Native mode formats those definitions using the model's Tool-capable chat template and parses the model's native Tool-call envelope into `choices[0].message.tool_calls`.
- If parsing fails, the generated output remains in `choices[0].message.content`; arbitrary JSON-looking assistant text is not treated as an executable Tool call.
- Default mode uses a separate generic prompt/call format and adapts Tool history for models/templates without native Tool-use support. It is not equivalent to native mode.

### vLLM

Official reference: https://docs.vllm.ai/en/latest/features/tool_calling/

- Automatic function calling requires `--enable-auto-tool-choice` and an explicitly selected `--tool-call-parser`.
- The parser must match the model's generated Tool-call format. A compatible chat template may also be needed to format Tool definitions and prior Tool-call/result history.
- vLLM documents Qwen2.5 with the Hermes parser and its Tool-capable tokenizer template. This is a version-specific mapping, not a universal rule for all Qwen models.

### llama.cpp, the current betterVRAMd backend

Official references:
- https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md
- https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md

- OpenAI-style function calling uses `--jinja`; a custom template override may be needed when model metadata does not provide a compatible Tool-use template.
- llama.cpp has native output-format handlers and a Generic handler for unrecognized templates. Its logs identify the selected chat format. Generic mode may use more tokens and be less efficient.
- The server parses recognized Tool output into structured `tool_calls`. `--skip-chat-parsing` disables that extraction and leaves generated tool/reasoning content in ordinary content.
- betterVRAMd sends the Tool definitions with `tool_choice: auto` through the OpenAI-compatible chat-completion request. It also calls `/apply-template` with the same Tool definitions for prompt/token accounting and debug inspection.
- Existing DEBUG logs capture the rendered prompt, raw response content and `tool_calls`, plus the normalized calls. This allows us to distinguish an actual structured Tool call from JSON that the model merely wrote as text.
- The application deliberately does not parse arbitrary JSON from assistant text. That would be unsafe and would confuse ordinary JSON answers with Tool invocations.

## Confirmed application defect and correction

The API serializes the final streamed outcome as `choices[0].tool_results` on the choice object. The WebUI incorrectly looked for `choices[0].delta.tool_results`.

As a result, the UI did not receive the approval request ID, created an empty approval map, and rendered the durable `awaiting_approval` event read-only. This explains the missing Allow/Deny controls without changing the backend authorization or approval policy.

Correction:
- `vramd/web/app.js` now reads the choice-level `tool_results` field.
- Added a regression to `tests/test_toolbox_navigation.js` that asserts the backend/frontend payload contract and prevents the old nested lookup from returning.

## Template capability correction

The llama.cpp backend reports separate `supports_tools` and `supports_tool_calls` template capabilities. The previous capability gate accepted an unknown `supports_tool_calls` value when `supports_tools` was true, despite the code comment and fail-closed design saying unknown combinations are unsupported.

Correction:
- The OpenAI Chat Completions Tool protocol is now selected only when both `supports_tools` and `supports_tool_calls` are explicitly true and the active chat template is present.
- Added a capability-matrix regression covering true, false, and unknown values.
- Updated existing Tool-protocol fixtures to provide both positive capability flags.

This is a stricter capability gate, not a model-family special case. It does not claim that every model trained for Tool use has a compatible template or that every compatible-looking template will reliably call Tools.

## Implementation commits

- Frontend choice-level approval outcome lookup: `fcda9a6`
- Frontend/API payload-contract regression: `99011b7`, `2fb36df`, `a33ac12`
- Require explicit llama.cpp Tool template capabilities: `3b0b967`
- Capability-matrix and fixture tests: `ffc7ade`
- Reference comparison in the canonical design: `3a4b17b`

## Focused automated validation

User should run:

```bash
{
  git pull
  node --test tests/test_toolbox_navigation.js
  node --check vramd/web/app.js
  .venv/bin/python -m pytest -q tests/test_llama_cpp_chat.py
} | wl-copy
```

## Real-model acceptance still required

After the focused tests pass:

1. Start a new chat with the real model and enable the installed Echo Tool for that chat.
2. Explicitly ask the model to use Echo with a unique short string, so the test is not dependent on the model independently deciding a Tool is useful.
3. Confirm the chat displays the pending approval card with Allow once, Always allow in this chat, and Deny.
4. Choose Allow once and confirm the same turn resumes with the Tool result and a normal assistant response.
5. Also send an ordinary text-only question with Tools enabled and confirm the model can answer normally without being forced to output JSON or call a Tool.

If the model still displays JSON as ordinary assistant text or no Tool activity appears, capture only the relevant DEBUG records:
- `Tool-enabled chat request ... rendered /apply-template prompt`
- `Tool-enabled chat request ... llama.cpp response: protocol=... content=... raw_tool_calls=...`
- `Tool-enabled chat request ... parsed Tool calls`
- llama.cpp's `Chat format: ...` startup/request log, if present

Redact private prompt text and Tool arguments before sharing. The key distinction is whether the backend returns a populated structured `tool_calls` array or places the JSON in ordinary `content`. Do not add a generic JSON-text parser as a workaround.

## Status

Implementation and focused regression tests are committed. Automated and real-model user validation are pending. Real-model/backend compatibility must not be marked complete until the actual active model/template produces structured Tool calls and the approval/resume UX works end-to-end.
