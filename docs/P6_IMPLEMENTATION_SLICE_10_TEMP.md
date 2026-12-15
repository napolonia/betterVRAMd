# betterVRAMd P6 Implementation Slice 10: Plugin JSON-RPC stdio protocol

**Status:** Complete; implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 09, safe plugin package updates  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## 1. Purpose

Establish the standard process communication contract for plugins before adding plugin activation or execution. The protocol is JSON-RPC 2.0 over newline-delimited UTF-8 JSON on stdin/stdout.

This is a protocol/framing slice only. It does not launch installed plugins, create a plugin host, or weaken the requirement that sandbox enforcement must precede execution of third-party code.

## 2. Agreed protocol decisions

- Use JSON-RPC 2.0.
- Use newline-delimited UTF-8 JSON messages over the child process stdin/stdout pipes.
- Plugin stdout is reserved exclusively for protocol messages. Human-readable diagnostics and logs go to stderr.
- Each message is one compact JSON object followed by a newline.
- Individual messages are limited to 8 MiB by default.
- Reject duplicate JSON object keys, non-finite numbers, invalid UTF-8, malformed JSON-RPC envelopes, unknown envelope fields, and oversized/unterminated messages.
- Support JSON-RPC requests, notifications, success responses, and error responses.
- Batch messages are not supported in this initial contract.
- Protocol validation/framing is independent of plugin method semantics. Component discovery, lifecycle methods, cancellation, and action contracts are later slices.

## 3. Implementation scope

Included:
- Strict message validation and JSON encoding/decoding.
- Bounded line-oriented binary stream read/write helpers.
- Clean EOF handling.
- Focused tests for envelope validation, framing, size limits, malformed JSON, duplicate keys, non-finite values, and stream errors.

Excluded:
- Starting or supervising plugin processes.
- Executing installed package entrypoints.
- Sandbox implementation or policy.
- Request multiplexing, cancellation, heartbeat, or lifecycle method definitions.
- MCP adapter and Tool invocation.

## 4. Security boundary

The module treats messages as untrusted input and validates them before exposing parsed objects. It never evaluates payloads, imports plugin modules, reads credentials, accesses the filesystem on behalf of a plugin, or starts a process.

A later host must own the child process, keep protocol traffic separate from stderr diagnostics, enforce message/time/resource limits, and apply the application sandbox before launching any installed plugin.

## 5. Implementation checklist

- [x] Confirm JSON-RPC 2.0 stdio as the plugin protocol.
- [x] Implement strict JSON-RPC envelope validation.
- [x] Implement bounded newline-delimited UTF-8 framing.
- [x] Keep plugin stdout protocol-only and stderr diagnostics-only in the contract.
- [x] Add focused protocol/framing tests.
- [x] User-run focused validation: `tests/test_plugin_rpc.py` — **21 passed in 0.07s**.
- [x] Reconcile implementation and protocol decision with the master design.

## 6. Acceptance criteria

- Valid JSON-RPC 2.0 requests, notifications, and responses round-trip.
- Invalid IDs, methods, params, response shapes, error objects, and extra fields fail closed.
- Duplicate keys, non-finite constants, invalid UTF-8, empty lines, oversized messages, and unterminated messages are rejected.
- Read helpers distinguish clean EOF between messages from malformed/truncated input.
- Write helpers emit one compact newline-terminated message and flush.
- No plugin package code is executed.

## 7. Validation

Run:

```bash
.venv/bin/python -m pytest tests/test_plugin_rpc.py -q
```

Cross-platform process-pipe behavior and native sandbox enforcement are not covered by this slice.

## 8. Changelog

- 2026-12-15: JSON-RPC 2.0 over stdio selected as the plugin process protocol.
- 2026-12-15: Added strict message validation and bounded newline-delimited framing.
- 2026-12-15: Corrected a test fixture that used a literal backslash-n instead of a newline byte; user validation then passed: **21 passed in 0.07s**.
