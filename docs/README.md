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

The root-level PROJECT_*.txt files are migration sources, not maintained documentation. They will be moved intact under docs/legacy/ only after their unique content and the local Commander-only edits have been reconciled into the canonical documents. Do not update them as parallel sources of truth. The local checkout currently contains uncommitted edits in PROJECT_DEV.txt, PROJECT_ROADMAP.txt, and PROJECT_MEMORY_FUTURE.txt; preserve those edits during reconciliation. Once archival is complete, this index will point to docs/legacy/README.md for historical material.
