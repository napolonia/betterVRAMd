# P6 Implementation Slice 42: Live Tool Approval Pause Rendering

**Status:** Implemented; focused user validation pending  
**Branch:** vmm-sleep-wake  
**Predecessor:** Slice 41, Runtime-Verified Tool-Call Support

## Finding

The server's terminal streaming choice stores tool_results at the choice's top level, beside delta. The chat UI read only choices[0].delta.tool_results. A valid structured Tool call could therefore create a durable awaiting_approval event while the live client failed to associate the response with that event. A subsequent conversation refresh loaded the durable event and displayed its approval card.

The same response correctly identifies the pause with delta.incomplete_reason = tool_approval_required, but the UI rendered the generic "model ended without a final answer" message.

## Implementation

- Read terminal Tool outcomes from choice.tool_results, with compatibility fallbacks for choice.delta.tool_results and choice.message.tool_results.
- Use the terminal choice consistently when reading incomplete state and reason.
- Treat tool_approval_required as an expected paused state and show an explicit approval message.
- Mark the chat request activity as awaiting_approval / "Awaiting approval", rather than generic incomplete.
- Preserve the existing durable event lookup and exact approval-request/event matching before rendering actionable controls.

## Security

- No plain-text or fenced-JSON parsing was added.
- No change was made to model-call validation, request-owned catalog resolution, Tool availability, authorization, approval, or sandbox execution.
- A model response with finish_reason="stop" and no structured tool_calls remains ordinary assistant text.

## Focused validation

- .venv/bin/python -m pytest tests/test_plugin_chat_tool_loop.py -q
- node --check vramd/web/app.js
- node --test tests/test_webui_chat_interactions.js

## Acceptance

- [x] Terminal top-level Tool outcomes are consumed by the live chat UI.
- [x] Approval pauses are not described as generic model failures.
- [x] Live approval rendering still requires the exact durable event and matching approval request.
- [x] No text-scraping fallback or authorization bypass is introduced.
- [ ] User validates the focused suites and confirms an approval card appears without refreshing.
