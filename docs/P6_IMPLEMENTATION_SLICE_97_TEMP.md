# P6 Implementation Slice 97: Streaming display stays in application clients

**Status:** Reviewed; focused user validation pending.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Section C, second item: keep streaming display in application clients.

## Verified ownership

- CLI `handle_run()` and `handle_chat()` provide Manager event callbacks and render incremental output through CLI `InferenceStream`.
- API emits request lifecycle, reasoning, answer, and Tool activity events as SSE. It transports events and does not render the chat transcript.
- WebUI `streaming.js` parses SSE and forwards reasoning, content, request progress, and Tool activity to callbacks. `app.js` owns the visible chat experience.
- Manager and Worker remain responsible for inference execution and logical-turn continuation; the clients own presentation.

## Existing regression coverage

- `tests/test_cli_inference_streaming.py`: `test_cli_run_prints_incremental_output`, `test_cli_chat_prints_incremental_output_and_keeps_final_transcript`, and `test_cli_chat_separates_model_emitted_reasoning_from_answer`.
- `tests/test_api_server.py`: `test_streaming_completion_emits_sse_chunks` and `test_chat_completion_sse_keeps_reasoning_and_answer_deltas_separate`.
- `tests/test_streaming.js`: SSE parsing, incremental reasoning/content forwarding, request progress, and Tool activity forwarding.

No runtime changes were needed for this architecture item.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_cli_inference_streaming.py
.venv/bin/python -m pytest -q tests/test_api_server.py -k 'streaming_completion_emits_sse_chunks or chat_completion_sse_keeps_reasoning_and_answer_deltas_separate'
node --test tests/test_streaming.js
node --check vramd/web/streaming.js
node --check vramd/web/app.js
```
