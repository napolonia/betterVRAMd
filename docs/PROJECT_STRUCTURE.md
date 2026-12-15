# Project structure

This is a source-reviewed snapshot of the betterVRAMd repository at the documentation baseline. It describes the committed tree, not every local uncommitted file. Package `__init__.py` files are omitted from the compact tree for readability. Update it when files or responsibilities are added, removed, or reorganized.

~~~text
betterVRAMd/
├── README.md
├── requirements-plugins.txt     # optional Linux Secret Service credential dependency
├── config/
│   └── default.toml
├── docs/
│   ├── ARCHITECTURE.md
│   ├── CONFIGURATION.md
│   ├── DEVELOPMENT_LOG.md
│   ├── DEVELOPMENT_STATUS.md
│   ├── FUTURE_IDEAS.md
│   ├── PROJECT_STRUCTURE.md
│   ├── README.md
│   ├── ROADMAP.md
│   ├── WORKFLOW.md
│   ├── legacy/                 # archived PROJECT_*.txt source documents
│   ├── http-api.md
│   └── worker-ipc.md
├── scripts/
│   ├── gpu_probe.py
│   └── update_dev.py
├── tests/
│   ├── browser/               # standalone headless-browser acceptance fixtures
│   ├── Python unit and integration-mock tests
│   └── JavaScript browser utility tests
└── vramd/
    ├── __init__.py
    ├── __main__.py
    ├── main.py
    ├── api/
    │   ├── __init__.py
    │   ├── __main__.py
    │   └── server.py
    ├── cli/
    │   ├── application.py
    │   ├── cache.py
    │   ├── commands.py
    │   ├── config.py
    │   ├── execution.py
    │   ├── inference.py
    │   ├── main.py
    │   ├── model.py
    │   ├── queue.py
    │   ├── resource.py
    │   ├── shell.py
    │   └── utils.py
    ├── db/
    │   ├── attachments.py
    │   ├── database.py
    │   ├── library.py
    │   └── pdf.py
    ├── core/
    │   ├── budget.py
    │   ├── config.py
    │   ├── lifecycle.py
    │   ├── logging.py
    │   ├── manager.py
    │   └── scheduler.py
    ├── inference/
    │   ├── base.py
    │   ├── llama_cpp.py
    │   ├── llama_cli.py          # empty placeholder / not an active backend
    │   └── media.py
    ├── models/
    │   ├── cache.py
    │   ├── estimator.py
    │   ├── llama_estimator.py
    │   ├── metadata.py
    │   ├── mmproj.py
    │   ├── registry.py
    │   └── selector.py
    ├── monitor/
    │   ├── gpu.py
    │   └── system.py
    ├── plugins/
    │   ├── configuration.py       # ordinary non-secret per-plugin settings
    │   ├── credential_linux.py    # Linux Secret Service adapter
    │   ├── credential_windows.py # Windows Credential Manager adapter
    │   ├── credentials.py         # plugin-scoped credential service
    │   ├── discovery.py
    │   ├── installation.py
    │   ├── manifest.py
    │   ├── package.py
    │   ├── registry.py
    │   ├── transaction.py
    │   ├── uninstallation.py
    │   └── validation.py
    ├── web/
    │   ├── app.js
    │   ├── markdown-renderer.js
    │   ├── vendor/                # pinned local Markdown parser and HTML sanitizer
    │   ├── index.html
    │   ├── request-history.js
    │   ├── streaming.js
    │   └── style.css
    └── worker/
        ├── ipc.py
        ├── pool.py
        └── process.py
~~~

## Package responsibilities

| Area | Responsibility |
| --- | --- |
| \`vramd/main.py\`, \`__main__.py\` | Application entry points. |
| \`vramd/cli/\` | CLI commands, interactive shell, and command-specific presentation. |
| \`vramd/core/manager.py\` | Central application coordination and dependency ownership. |
| \`vramd/core/lifecycle.py\` | Model registration/load/wake/sleep/unload transitions and retained worker-pool policy. |
| \`vramd/core/budget.py\` | Resource budget calculation from current measurements and configured limits/reserves. |
| \`vramd/core/config.py\` | Pydantic configuration model, TOML mapping, and environment overrides. |
| \`vramd/db/\` | SQLite conversation and Library metadata, managed attachment files, and bounded optional PDF text extraction. |
| \`vramd/core/scheduler.py\` | Request queue, state tracking, cancellation and bounded request history. |
| \`vramd/models/\` | Registry, GGUF metadata, model/projector compatibility, memory estimates, GPU-layer selection, and mmap management. |
| \`vramd/monitor/\` | Passive system RAM and GPU monitoring. Monitoring does not own lifecycle decisions. |
| \`vramd/worker/process.py\` | Exclusive ownership of the llama.cpp subprocess and process group. |
| \`vramd/worker/ipc.py\` | Private IPC framing, command/response handling, streaming events and cancellation. |
| \`vramd/worker/pool.py\` | Per-model worker retention and lookup. |
| \`vramd/inference/\` | Backend contract, custom llama.cpp adapter and media normalization/input validation. |
| \`vramd/api/\` | Optional application HTTP API. |
| \`vramd/web/\` | Browser dashboard, chat, streaming, request-history UI, safe assistant Markdown rendering, and pinned local vendor assets. |
| \`config/\` | Default application TOML configuration. |
| \`tests/\` | Focused Python and JavaScript tests; test existence does not imply execution. |
| \`scripts/\` | Development and diagnostic utilities. |

## Repository boundary

This tree describes only betterVRAMd. The custom llama.cpp fork is a separate repository and has its own structure and architecture documentation under [docs/bettervramd-vmm](https://github.com/napolonia/llama.cpp/tree/bettervramd-vmm/docs/bettervramd-vmm).

Do not add llama.cpp implementation files to this tree. Do not list planned files as present until they exist in the repository.
