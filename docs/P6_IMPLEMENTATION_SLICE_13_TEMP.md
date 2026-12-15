# betterVRAMd P6 Implementation Slice 13: Integration Instances and Selection

**Status:** Complete; user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 12, Component Catalog and Dependency Resolution  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> Scope boundary: this slice defines Integration instance identity, validates configured-instance snapshots, resolves global and chat-specific selections, and tracks active use. It does not persist instances or configuration, connect to external services, start plugin processes, or execute Tools.

## 1. Purpose

Define how a Tool dependency resolves to a configured Integration instance when one or more instances can satisfy that dependency. Preserve shared instances while active operations use them, without coupling Tool invocation to a particular Integration implementation.

## 2. Included

- Stable Integration instance identity: the owning Integration component reference plus a caller-supplied instance ID.
- Multiple configured instances for one installed Integration component.
- Instance metadata limited to Integration type and enabled state. Secrets and configuration payloads are deliberately excluded.
- Validation that each instance belongs to an installed, enabled, dependency-ready Integration component and matches its declared Integration type.
- Deterministic candidate ordering.
- Selection precedence:
  1. Chat-specific override.
  2. Global default.
  3. Automatic selection when exactly one enabled candidate exists.
  4. Explicit selection required when multiple candidates exist.
  5. Unavailable when no enabled candidate exists.
- Invalid explicit selections fail closed. An invalid chat override does not silently fall back to the global default.
- Selection is constrained to the exact Integration component declared as a dependency by the Tool. This follows manifest v1's exact component-reference dependency contract.
- Thread-safe shared-use reference counting. An instance cannot be removed while one or more active operations hold it.
- Public exports through `vramd.plugins`.

## 3. Excluded

- Persistence/API for Integration instances or global/chat selection settings.
- Plugin-defined Integration configuration schemas, config inheritance/field-level overlays, and migrations.
- Credential creation, retrieval, deletion, or secret delivery to a running Integration.
- Runtime connection startup, health checks, pooling, reconnect, or shutdown.
- Native MCP, direct HTTP/API, or built-in Integration adapters.
- Tool invocation, approvals, cancellation, and sandbox enforcement.
- Cross-component capability matching. Under manifest v1, a Tool dependency identifies one exact Integration component; compatible instances are multiple instances of that component.

## 4. Selection contract

For each Tool-to-Integration dependency:

- If a chat override exists, it is authoritative for that chat.
- Otherwise, use the configured global default when present.
- Otherwise, select automatically only when exactly one enabled instance exists.
- If more than one enabled instance exists and no selection was supplied, return `selection_required`.
- If no enabled instance exists, return `unavailable`.
- If an explicit selection references another Integration component, a disabled instance, or an unknown instance, return `invalid_selection`. Do not guess or silently fall back.
- A Tool or Integration component that is not dependency-ready cannot resolve to a usable instance.

A chat override is an input to resolution; it does not mutate the global default.

## 5. Shared instance use

The `IntegrationUsageTracker` provides operation leases:

- Each active operation acquires the selected instance.
- Each completed, failed, or cancelled operation releases its lease.
- The same instance can be held by multiple Tools or operations.
- Removal is allowed only when the usage count is zero.
- An unmatched release is an error.

This tracker is an in-memory lifecycle primitive, not a connection manager. A future runtime owner must guarantee release in all operation exit paths.

## 6. Implementation checklist

- [x] Add stable Integration instance references and non-secret metadata records.
- [x] Validate instances against the component catalog and declared Integration type.
- [x] Implement deterministic global/chat/automatic selection.
- [x] Require explicit choice when multiple enabled instances are available.
- [x] Fail closed for invalid explicit choices and unavailable instances.
- [x] Add shared-use reference counting and removal guard.
- [x] Export the public Integration contracts.
- [x] User-run focused validation: `tests/test_plugin_integrations.py` — **13 passed in 0.12s**.
- [ ] Reconcile the implementation contract with the master design.

## 7. Validation

Run:

```bash
.venv/bin/python -m pytest tests/test_plugin_integrations.py -q
```

The tests cover deterministic selection, global defaults, chat overrides, invalid selections, readiness, instance validation, and shared-use leases. They do not validate persistence, external connections, credentials, or runtime integration adapters.

## 8. Changelog

- 2026-12-15: Added Integration instance metadata, deterministic selection, and shared-use tracking.
