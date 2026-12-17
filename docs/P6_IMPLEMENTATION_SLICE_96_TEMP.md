# P6 Implementation Slice 96: CLI and WebUI submission through Manager

**Status:** Implemented; focused user validation pending.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Section C, first item: verify that WebUI and CLI user messages enter the Manager rather than independently invoking inference backends or owning model execution.

## Verified paths

- CLI `run` and interactive `chat` call `VRAMDManager.run()` with the submitted user message.
- `VRAMDManager.run()` resolves the selected model, submits the request through `submit_request()` to Scheduler, and executes the scheduled request through Manager's inference execution path.
- WebUI queued chat calls `VRAMDManager.submit_request()`; API queue workers use the Manager dispatch entry point to process the queued request.
- Existing API regression test `test_streaming_chat_submits_to_scheduler_and_relays_worker_events` verifies that the WebUI chat request is submitted to Scheduler and that the synchronous `manager.run()` path is not used.

## Changes

No runtime change was required. Expanded CLI tests to explicitly record and assert that both `run` and interactive `chat` call the supplied Manager's `run()` method with the expected user message.

## Focused validation

Run:

```bash
.venv/bin/python -m pytest -q tests/test_cli_inference.py -k 'non_tty_chat_omits_banner_and_prompt or run_passes_prompt_as_chat_message_and_reports_lifecycle'
.venv/bin/python -m pytest -q tests/test_api_server.py -k 'streaming_chat_submits_to_scheduler_and_relays_worker_events'
.venv/bin/python -m compileall -q vramd/cli/inference.py vramd/core/manager.py vramd/api/server.py
```
