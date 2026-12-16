# P6 Implementation Slice 54: Demo request ID assertion

**Status:** Implemented; focused test validation pending.  
**Date:** 2026-12-16  
**Branch:** `vmm-sleep-wake`

## Finding

After Slice 53, the HTTP endpoint regression completed the full Tool round-trip and produced the expected final streamed answer. It failed only while checking the submitted-request SSE event because the test expected a `demo-` string prefix.

The Demo request allocator actually uses integer request IDs in a reserved high range (the observed ID was `1000000003`). The implementation was emitting the submitted event correctly; the regression asserted the wrong representation.

## Change

- Updated the endpoint test to require a `bettervramd.request` event of type `submitted`.
- It now verifies that the request ID is numeric and in the reserved Demo range (at least `1_000_000_000`).
- Retained assertions for the final Tool-round-trip answer, durable completed Tool event, and absence of inference-manager requests or model Sleep operations.

## Validation

```bash
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py -k 'demo_tool_round_trip_through_real_chat_stream_endpoint'
```

User validation pending. This is a test expectation correction, not an application behavior change.
