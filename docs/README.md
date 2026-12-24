# Documentation index

This directory contains the maintained documentation for betterVRAMd.

## Read in this order

1. [Architecture](ARCHITECTURE.md) — system architecture, component responsibilities, memory model, and canonical SLEEP 2.0 / WAKE lifecycle.
2. [Configuration](CONFIGURATION.md) — committed TOML defaults, environment overrides, and runtime session settings.
3. [Project structure](PROJECT_STRUCTURE.md) — current source tree and package responsibilities.
4. [Context Manager](Context/README.md) — Context Manager design, architecture, IPC, implementation map, and validation.
5. [Development status](DEVELOPMENT_STATUS.md) — what is implemented and what has actually been verified.
6. [Workflow](WORKFLOW.md) — how development, review, testing, Git operations, and documentation updates must be handled.
7. [Roadmap](ROADMAP.md) — current work and validation priorities.
8. [Development log](DEVELOPMENT_LOG.md) — dated record of significant changes and test evidence.
9. [Future ideas](FUTURE_IDEAS.md) — exploratory ideas spanning betterVRAMd and llama.cpp.

## Technical references

- [HTTP API](http-api.md)
- [Context Manager IPC](Context/IPC.md)
- [Controlled multimodal calibration runbook](CALIBRATION_RUNBOOK.md) — gated hardware procedure, completed-matrix disposition, retained-worker lifecycle follow-up, and fail-closed acceptance criteria.
- [P4 calibration results](P4_CALIBRATION_RESULTS.md) — immutable 2026-12-13 JPEG/PNG matrix archive identity, workload envelope, CUDA sample summary, and lifecycle caveat.
- [P4 VRAM audit ledger](P4_VRAM_AUDIT_TEMP.md) — detailed historical source investigation and hardware evidence; its opening handover snapshot is authoritative for that ledger, while current project status remains in DEVELOPMENT_STATUS.md and ROADMAP.md.
- [Custom llama.cpp VMM project](https://github.com/napolonia/llama.cpp/tree/bettervramd-vmm/docs/bettervramd-vmm)

## Documentation ownership

| Subject | Canonical location |
| --- | --- |
| betterVRAMd architecture and integration policy | This repository, ARCHITECTURE.md |
| Configuration defaults and override behavior | This repository, CONFIGURATION.md |
| Source tree and package responsibilities | This repository, PROJECT_STRUCTURE.md |
| betterVRAMd implementation and validation status | This repository, DEVELOPMENT_STATUS.md |
| Development procedures for both repositories | This repository, WORKFLOW.md |
| Current tasks | This repository, ROADMAP.md |
| Cross-project exploratory ideas | This repository, FUTURE_IDEAS.md |
| CUDA VMM and llama.cpp server internals | llama.cpp fork, docs/bettervramd-vmm/ |
| HTTP API contract | This repository, http-api.md |
| Context Manager architecture and design | This repository, Context/ |
| Worker IPC contract | This repository, Context/IPC.md |

All former root-level PROJECT_*.txt documents have been moved to [legacy/](legacy/README.md). They are retained as historical source material only and are not maintained. The canonical documents listed above are the sole source of truth; historical and temporary investigation ledgers must not override their current status.
