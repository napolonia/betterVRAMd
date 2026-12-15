# betterVRAMd P6 Implementation Slice 19: Private Credential Delivery Channel

**Status:** Complete, reconciled, and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 18, Integration Credential Binding and Resolution  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## 1. Goal

Define a bounded, process-bound private binary channel for delivering resolved Integration credentials to the owning sandboxed plugin process, without using JSON-RPC or ordinary process startup parameters.

## 2. Wire contract

- Binary frame magic: `BVRCRD1\0`; protocol version: 1.
- Network-byte-order fixed header carries version, credential count, identity-field lengths, and payload length.
- Identity fields carry plugin ID, Integration component ID, and Integration instance ID.
- Each credential entry carries a bounded ASCII binding name and raw secret bytes. Secret values are never JSON encoded.
- Maximum 64 credentials per frame; maximum 2,500 bytes per credential; maximum frame size 256 KiB; delivery timeout is capped at 30 seconds.
- Decoder rejects wrong magic/version, malformed identity, invalid/duplicate names, invalid lengths, truncation, and trailing data.
- The encoder returns a mutable frame buffer. Temporary payload and frame buffers are overwritten after frame construction/delivery.

## 3. Process/channel contract

- `PrivatePluginCredentialChannel` is an abstract trusted transport interface. It is process-scoped, bound to one plugin ID and exact PID, and remains open for multiple Integration deliveries during that process lifetime.
- Implementations must synchronously write each complete frame before returning, never retain the mutable frame buffer, serialize concurrent frames, enforce bounded writes/timeouts, keep the endpoint inaccessible to unrelated processes/users, and make close idempotent.
- `PluginProcessHost.credential_channel` exposes only a channel matching the active host plugin ID and child PID.
- Host cleanup closes the channel on normal exit, unexpected exit, startup failure, and shutdown escalation.
- `deliver_integration_credentials` verifies plugin/PID binding, encodes the bundle, writes one frame, and always closes/zeroes the resolved credential bundle. A channel mismatch or delivery failure closes the channel; successful delivery leaves it open for later frames.
- Transport errors are sanitized; secret values and backend exception details are not included in error messages.

## 4. Security boundary and exclusions

- No concrete OS pipe/socket/named-pipe implementation is supplied.
- No production launcher exists, and no plugin process can receive secrets yet.
- A real implementation must be created only by the sandbox-enforcing launcher, which must create and securely bind the private endpoint to the exact child process. The receiving endpoint must not be inherited or discoverable by unrelated processes.
- The private channel must not use plugin stdio, JSON-RPC, command-line arguments, environment variables, ordinary files, or logs.
- The fake transport in tests validates protocol/lifecycle behavior only. It is not a security boundary and does not authorize plugin execution.
- Encryption is not added as a substitute for OS endpoint isolation; the future transport must rely on an OS-protected local capability/handle and document its platform-specific guarantees.

## 5. Implementation

- `vramd/plugins/credential_channel.py`: binary frame codec, strict decoder, abstract process-bound channel, bounded sender and cleanup.
- `vramd/plugins/integration_config.py`: resolved credential bundles carry their exact Integration instance reference.
- `vramd/plugins/host.py`: expose the launcher-provided private channel only while running and close it with the process connection.
- `vramd/plugins/__init__.py`: export the channel contract and codec/delivery APIs.
- `tests/test_plugin_credential_channel.py`: framing, malformed frames, exact plugin/PID binding, sanitized failures, frame/bundle zeroing.
- `tests/test_plugin_host.py`: channel visibility and process-exit cleanup.

## 6. Focused validation

```bash
.venv/bin/python -m pytest tests/test_plugin_credential_channel.py tests/test_plugin_host.py tests/test_plugin_integration_config.py -q
```

## 7. Checklist

- [x] Define bounded binary credential frame format.
- [x] Add strict frame decoder and validation.
- [x] Bind resolved bundles to exact Integration instance identity.
- [x] Add process-scoped private channel abstraction.
- [x] Verify plugin ID and PID before delivery.
- [x] Tie channel closure to process lifecycle.
- [x] Wipe temporary frame/payload and resolved bundle buffers.
- [x] Add focused tests.
- [x] User-run focused validation.
- [x] Reconcile Slice 19 with master design.

## 8. Changelog

- 2026-12-15: Implemented private binary channel contract and fake transport coverage. User-run focused validation: **64 passed in 0.50s**. A production OS channel and sandbox-enforcing launcher remain explicitly blocked.
