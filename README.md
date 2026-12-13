# betterVRAMd

betterVRAMd is a resource-aware inference manager for local GGUF models. It coordinates model registration, memory preflight, worker lifecycle, request scheduling, and a custom llama.cpp backend.

The initial backend uses a private worker process and a custom CUDA VMM implementation. betterVRAMd owns the lifecycle policy; llama.cpp owns the model, context, CUDA allocations, and backend-side sleep/wake operations.
Vibe-coded with chatgpt.

## Current implementation

- Persistent model registry and default-model selection; registration does not load model weights.
- Resource monitoring, conservative RAM/VRAM admission estimates, and read-only model inspection.
- Per-model worker management with one active awake model and a configurable pool of retained sleeping workers.
- Manager-controlled SLEEP 2.0 / WAKE, with full unload/reload recovery when a transition is unsafe or fails.
- Private inherited-descriptor IPC between betterVRAMd and its custom llama.cpp worker.
- CLI, optional application HTTP API, and browser dashboard.
- Queued requests, request history and pagination, retries, cooperative cancellation, text SSE streaming, bounded image input, and capability-aware Thinking with separate model-emitted reasoning and final-answer channels.
- Persistent conversations with managed image attachments, startup reconciliation, rename/delete, and restored chat history.
- A local document Library for TXT, Markdown, and PDF storage; explicit bounded TXT/Markdown/PDF text attachments are snapshotted into conversation history. PDF extraction is optional via pypdf; automatic retrieval is not implemented.
- Persistent user configuration overrides, session-versus-restart-aware Settings, and a schema-driven advanced configuration editor.
- A permissioned Tools/Plugins descriptor catalog with dormant grants. Catalog entries are metadata only; plugin installation, external connections, and execution are unavailable.
- An ASCII-oriented CLI with JSON/quiet output, interactive shell history/completion, configuration editing, and per-model load overrides.
- Image attachments in browser chat and image input through CLI/API. Image-bearing requests are non-streaming.

See the status document and roadmap for validation boundaries. Real multimodal image inference and repeated SLEEP/WAKE have been demonstrated historically on the tested Qwen3.5 + matching BF16 mmproj pair, but the 2026-12-13 16-layer / 6,144-context calibration matrix used one request per process and does not prove managed retained-worker lifecycle. Its measured JPEG/PNG envelope retained at least 512 MiB CUDA free in all 543 samples; the retained-worker calibration path is now implemented in source but remains unvalidated, so production image admission stays fail-closed until software validation and managed lifecycle acceptance are complete.

## Documentation

Start with [the documentation index](docs/README.md).

| Document | Purpose |
| --- | --- |
| [Architecture](docs/ARCHITECTURE.md) | System architecture, memory model, and SLEEP 2.0 / WAKE lifecycle |
| [Configuration](docs/CONFIGURATION.md) | TOML defaults, environment overrides, and runtime settings |
| [Project structure](docs/PROJECT_STRUCTURE.md) | Current source tree and package responsibilities |
| [Development status](docs/DEVELOPMENT_STATUS.md) | Implemented, tested, partial, and unverified features |
| [Development log](docs/DEVELOPMENT_LOG.md) | Dated milestones and verification history |
| [Workflow](docs/WORKFLOW.md) | Required development and documentation procedure |
| [Roadmap](docs/ROADMAP.md) | Current priorities and next validation steps |
| [Future ideas](docs/FUTURE_IDEAS.md) | Cross-project ideas for betterVRAMd and llama.cpp |
| [HTTP API](docs/http-api.md) | Public application API and browser behavior |
| [Worker IPC](docs/worker-ipc.md) | Private worker protocol |

The custom memory/VMM implementation has its own documentation in the separate [llama.cpp fork](https://github.com/napolonia/llama.cpp/tree/bettervramd-vmm/docs/bettervramd-vmm).

## Repository boundaries

- This repository owns the Python application, CLI, scheduler, resource policy, model registry, public API, dashboard, and worker supervision.
- The custom llama.cpp fork owns CUDA VMM buffers, server/context lifecycle, MTMD lifecycle, and the native private IPC dispatcher.
- The shared future-ideas document is maintained here and labels the project(s) affected by each idea.

The former root-level PROJECT_*.txt documents are preserved under [docs/legacy/](docs/legacy/README.md) for historical reference only. The maintained documentation linked above is the sole source of truth.
