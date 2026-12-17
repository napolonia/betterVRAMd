# P6 Implementation Slice 64: single assistant turn, unbounded Tool wait, and failure cleanup

## User-observed failures

- Approval continuation produced two assistant messages: an empty/incomplete initial Tool-call response and a second assistant response containing the resumed model answer.
- The model could remain awake after a Tool/runtime failure or when an approval continuation could not be preserved.
- A plugin process killed with SIGKILL was not reliably surfaced to the waiting Tool RPC, so the model did not receive a normal Tool failure result and continue.
- Tool action invocation still had an application-defined deadline, contrary to the requested behavior.

## Changes

### One logical assistant response

- _persist_conversation_request now skips scheduler results that contain structured Tool calls (or finish with tool_calls). These are intermediate steps in the same logical assistant turn, not empty assistant answers.
- The final resumed model request remains the persisted assistant answer for the original user message. This prevents the false incomplete message from appearing as a second tab/attempt after conversation reload.

### Tool process failure and waiting

- Removed the 30-second Tool action timeout from PluginRuntimeService.invoke_action and PluginProcessHost.call_action.
- Action RPC now waits without a deadline. The RPC reader checks the child process while waiting, so process exit is surfaced even if a descendant keeps the stdout pipe open.
- SIGKILL/abnormal exit becomes a PluginHostError, then a PluginRuntimeServiceError, then a failed Tool outcome. The existing model Tool loop adds that failure as a role=tool message and submits follow-up inference.
- Startup/shutdown lifecycle RPCs retain their existing lifecycle handling. The Tool action itself has no deadline.

### Model lease cleanup

- Approval pauses transfer the awake-model lease only after the continuation snapshot has actually been stored and bound to its approval/event identity.
- If continuation preservation fails, the turn is marked rejected/incomplete and the stream finalizer releases the lease. It no longer leaves the model awake with no usable continuation.
- Successful continuation, failed Tool outcome, and incomplete final-answer paths use the same stream-finalization lease release. Normal manager queue-aware Sleep remains authoritative.

## Regression coverage added/updated

- Intermediate structured Tool-call requests are not persisted as incomplete assistant answers.
- Tool process SIGKILL is surfaced from an unbounded RPC request.
- Host/runtime action calls pass no timeout.
- A failed Tool result is fed back to the model and follow-up inference runs.
- Failure to store an approval continuation does not report an active approval pause that would retain the model lease.

## Focused validation

Pending user run:

```bash
{
  .venv/bin/python -m pytest -q tests/test_api_server.py -k 'tool_call_request_is_not_persisted or saved_continuation_options'
  .venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop.py
  .venv/bin/python -m pytest -q tests/test_plugin_process_connection.py tests/test_plugin_host.py tests/test_plugin_runtime_service.py
  .venv/bin/python -m compileall -q vramd/api/server.py vramd/plugins/host.py vramd/plugins/process_connection.py vramd/plugins/runtime_service.py
  node --check vramd/web/app.js
} | wl-copy
```

## Acceptance

1. New chat -> model calls Echo -> approval appears in the original assistant turn.
2. Allow -> Tool result is returned to the same model turn -> model produces final answer in that same assistant message.
3. No extra incomplete assistant message/tab is persisted.
4. After final answer, manager queue state determines Sleep. With no queued work, the model sleeps.
5. Kill the plugin process with SIGKILL during an action -> the model receives a failed Tool result, continues inference, produces a final answer, then sleeps when the queue is empty.
6. If the model produces no final answer, the conversation remains open and the model lease is still released.
7. No Tool action deadline is applied.

## Status

Implementation committed. Automated tests and real-model acceptance are pending.