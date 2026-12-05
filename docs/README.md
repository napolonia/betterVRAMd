# Documentation index

This directory contains the maintained documentation for betterVRAMd.

## Read in this order

1. [Architecture](ARCHITECTURE.md) — what the system is and which repository owns each responsibility.
2. [Development status](DEVELOPMENT_STATUS.md) — what is implemented and what has actually been verified.
3. [Workflow](WORKFLOW.md) — how development, review, testing, Git operations, and documentation updates must be handled.
4. [Roadmap](ROADMAP.md) — current work and validation priorities.
5. [Development log](DEVELOPMENT_LOG.md) — dated record of significant changes and test evidence.
6. [Future ideas](FUTURE_IDEAS.md) — exploratory ideas spanning betterVRAMd and llama.cpp.

## Technical references

- [HTTP API](http-api.md)
- [Private worker IPC](worker-ipc.md)
- [Custom llama.cpp VMM project](https://github.com/napolonia/llama.cpp/tree/bettervramd-vmm/docs/bettervramd-vmm)

## Documentation ownership

| Subject | Canonical location |
| --- | --- |
| betterVRAMd architecture and integration policy | This repository, ARCHITECTURE.md |
| betterVRAMd implementation and validation status | This repository, DEVELOPMENT_STATUS.md |
| Development procedures for both repositories | This repository, WORKFLOW.md |
| Current tasks | This repository, ROADMAP.md |
| Cross-project exploratory ideas | This repository, FUTURE_IDEAS.md |
| CUDA VMM and llama.cpp server internals | llama.cpp fork, docs/bettervramd-vmm/ |
| HTTP API contract | This repository, http-api.md |
| Worker IPC contract | This repository, worker-ipc.md |

The root-level PROJECT_*.txt files are historical/legacy material pending final archival. PROJECT_CONTEXT, PROJECT_WORKFLOW, PROJECT_MEMORY_ARCHITECTURE, and PROJECT_MEMORY_IMPLEMENTATION are marked as superseded. PROJECT_DEV, PROJECT_ROADMAP, and PROJECT_MEMORY_FUTURE are intentionally left untouched for now because the local Commander checkout contains uncommitted edits in those files; reconcile and preserve those edits before adding deprecation banners or archiving them. Do not update legacy files as parallel sources of truth. If a useful fact exists only in a legacy file, reconcile it into the canonical document that owns that subject.
