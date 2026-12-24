# Context Manager

This directory contains the maintained design and technical reference for betterVRAMd's Context Manager.

## Read in this order

1. [DESIGN.md](DESIGN.md) — current strategies, ordering, budgets, configuration, and deliberate exclusions.
2. [ARCHITECTURE.md](ARCHITECTURE.md) — subsystem boundaries, data ownership, persistence, lifecycle, native stage gate, and invariants.
3. [IPC.md](IPC.md) — implemented native ↔ Worker protocol.
4. [IMPLEMENTATION.md](IMPLEMENTATION.md) — source-code map, runtime boundaries, diagnostics, and focused tests.
5. [TESTING.md](TESTING.md) — latest recorded automated and live acceptance evidence.

## Current implementation at a glance

The accepted production strategy combination is **Strategy 0 + Strategy 1 + Strategy 3**:

- Strategy 0: oldest-first, message-granular, request-only history trimming and remeasurement.
- Strategy 1: separately persisted per-message summaries with source-fingerprint validation.
- Strategy 3: deterministic, ephemeral aggregation of valid historical per-message summaries immediately before inference.

Strategy 2 map/reduce remains in the codebase but is disabled in the production Worker path.

Canonical conversation history is authoritative. Summaries are derived records; the aggregate and trimmed candidates are temporary inference representations. See [DESIGN.md](DESIGN.md) for the exact behavior and configuration gates.
