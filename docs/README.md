# Documentation index

This directory contains the maintained documentation for betterVRAMd.

## Read in this order

1. [Architecture](ARCHITECTURE.md) — system architecture, component responsibilities, memory model, and canonical SLEEP 2.0 / WAKE lifecycle.
2. [Configuration](CONFIGURATION.md) — committed TOML defaults, environment overrides, and runtime session settings.
3. [Project structure](PROJECT_STRUCTURE.md) — current source tree and package responsibilities.
4. [Development status](DEVELOPMENT_STATUS.md) — what is implemented and what has actually been verified.
5. [Workflow](WORKFLOW.md) — how development, review, testing, Git operations, and documentation updates must be handled.
6. [Roadmap](ROADMAP.md) — current work and validation priorities.
7. [Development log](DEVELOPMENT_LOG.md) — dated record of significant changes and test evidence.
8. [Future ideas](FUTURE_IDEAS.md) — exploratory ideas spanning betterVRAMd and llama.cpp.

## Technical references

- [HTTP API](http-api.md)
- [Private worker IPC](worker-ipc.md)
- [Controlled multimodal calibration runbook](CALIBRATION_RUNBOOK.md) — gated hardware procedure, evidence capture, synchronized measurement requirements, and fail-closed acceptance criteria.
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
| Worker IPC contract | This repository, worker-ipc.md |

All former root-level PROJECT_*.txt documents have been moved to [legacy/](legacy/README.md). They are retained as historical source material only and are not maintained. The local Commander checkout still contains uncommitted changes to its older copies; those files were not modified locally. Their unique additions have been reconciled into the canonical documents. Preserve the local working tree and reconcile the branch before pulling the remote root-file deletions.
