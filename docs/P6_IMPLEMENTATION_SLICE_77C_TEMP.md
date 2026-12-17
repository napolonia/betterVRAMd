# P6 Implementation Slice 77C: Live Worker approval presentation

**Status:** Implemented; awaiting user validation.  
**Branch:** `vmm-sleep-wake`

## Scope

Connect the live native Worker approval event to the existing WebUI approval controls and keep the original assistant stream as the sole continuation path.

## Changes

- Native Tool activity events include the Tool arguments for user review.
- WebUI renders approval controls as soon as the live native approval event arrives.
- The decision handler recognizes `worker_turn_resumed`, updates the existing activity/request status, and does not submit a legacy continuation request.
- Approval resolution returns its resolved object without recursive self-calls; live Worker delivery is explicitly identified in the response.
- Architecture addendum now marks client approval presentation and decision relay complete.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_api_server.py -k 'native_worker_approval_resolution_reports_live_turn_resume or native_worker_tool_call'
node --test tests/test_webui_chat_interactions.js
node --check vramd/web/app.js
.venv/bin/python -m compileall -q vramd/api/server.py
```
