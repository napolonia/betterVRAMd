# betterVRAMd HTTP API

The HTTP API is a separate application-facing service. It delegates model,
resource, scheduler and inference operations to one `VRAMDManager`; it does
not create or control llama-server processes directly.

## Enable and start

In `config/default.toml`:

```toml
[api]
enabled = true
host = "127.0.0.1"
port = 8765
authentication = false
# api_key_file = "~/.config/vramd/api-key"
```

Start the service from the project environment:

```bash
.venv/bin/python -m vramd.api
```

The service creates and starts the manager, starts the HTTP listener, and
stops both on shutdown. It is currently launched as a standalone service;
it is not automatically started by the normal CLI entry point.

Keep the listener on loopback unless access is protected by an appropriately
configured TLS reverse proxy and network controls. The built-in server does
not provide TLS. For bearer-token authentication, set `authentication = true`
and configure `api_key_file` with a file containing a non-empty token. Send
the token as `Authorization: Bearer <token>`. The key file path is not exposed
by the configuration endpoint.

## Browser interface

The same service serves a browser dashboard at `/` and its local assets at
`/assets/app.js` and `/assets/style.css`. Open the service URL in a browser
to inspect application state, RAM/VRAM usage and safe allocation budgets,
register and manage models, view request history, manage local Library documents,
cancel queued work, retry terminal requests, restore completed chat conversations and use structured
chat with incremental token streaming, a capability-aware Thinking toggle,
and separately displayed model-emitted reasoning. The chat cancel action interrupts an
active stream; the dashboard refreshes status and resource data periodically.
If bearer authentication is enabled, enter the token in the dashboard; it is
kept in page memory only and is not written to browser storage.

## Tools and plugin catalog

The plugin catalog is a local, persistent metadata and permission-configuration
foundation. Descriptors are stored in the user's
`~/.config/bettervramd/plugins.json` file (or the equivalent
`XDG_CONFIG_HOME` location) with owner-only file permissions.

A descriptor declares an identifier, display name, description, and requested
permissions. Entries are disabled by default. A user may enable an entry and
grant only permissions that the descriptor requested. Supported permission
identifiers are `models.read`, `library.read`, `library.write`,
`chat.context`, and `inference.submit`.

**Important:** this phase does not install or import plugin code, connect to
external services, expose secrets, or execute tools. Grants are dormant
configuration and the API always reports `execution_available: false`.
Model tool-calling, resource-aware scheduling, SLEEP/WAKE coordination,
timeouts, cancellation, and execution provenance remain outside this phase
and require a separately approved design.

## Endpoints

Non-streaming responses use JSON. Streaming completion requests use
Server-Sent Events (SSE) over HTTP/1.1 chunked transfer encoding. JSON errors
before a stream starts retain the normal API error envelope. Request bodies
are limited to 24 MiB to accommodate bounded base64 image requests.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Liveness |
| GET | `/v1/status` | Application and lifecycle status |
| GET | `/v1/resources` | Current RAM and GPU measurements |
| GET | `/v1/resource-budget` | Current calculated resource budget |
| GET | `/v1/models` | Registered models, including cached chat-template reasoning/toggle capabilities |
| GET | `/v1/models/{name}` | Registered model metadata |
| GET | `/v1/models/{name}/inspect` | Read model metadata inspection |
| GET | `/v1/models/{name}/estimate` | Resource-aware memory estimate; does not load the model |
| POST | `/v1/models` | Register a model; JSON: `{"path":"...","mmproj_path":"..." }` |
| PATCH | `/v1/models/{name}/projector` | Set or clear a projector association; JSON: `{"path":"...gguf"}` or `{"path":null}` |
| DELETE | `/v1/models/{name}` | Unregister a model |
| POST | `/v1/models/default` | Set default model; JSON: `{"name":"..." }` |
| POST | `/v1/models/load` | Load/wake a model; optional `name`, `gpu`, `force` |
| POST | `/v1/models/unload` | Unload the active model; optional `name` |
| GET | `/v1/queue` | Queue counts and scheduler status |
| GET | `/v1/requests?limit=50&offset=0` | Newest-first request snapshots with pagination (`limit` 1–200) |
| POST | `/v1/requests` | Enqueue a request using `model` plus exactly one of `prompt` or `messages`; optional integer `priority` |
| POST | `/v1/requests/{id}/cancel` | Cancel a queued request or request cooperative cancellation during preparation/generation |
| POST | `/v1/requests/{id}/retry` | Re-enqueue a completed, failed or cancelled request with its original input and generation options |
| POST | `/v1/completions` | Synchronous plain-prompt completion |
| POST | `/v1/chat/completions` | Synchronous structured chat completion |
| GET | `/v1/plugins` | Declarative plugin catalog and supported permission identifiers; execution availability is explicit |
| POST | `/v1/plugins` | Add a catalog descriptor; JSON: `{"id":"vendor.plugin","name":"Plugin","description":"…","requested_permissions":["models.read"]}` |
| PATCH | `/v1/plugins/{id}` | Configure descriptor enablement and grant a subset of its requested permissions |
| DELETE | `/v1/plugins/{id}` | Remove a catalog descriptor and its grants |
| GET | `/v1/config` | Active configuration, with API/backend key-file paths redacted |
| PATCH | `/v1/config` | Apply allowlisted session-only runtime settings; requires no active worker/model or queued requests |
| POST | `/v1/config/persist` | Atomically save validated user-level configuration overrides; restart required |

Configuration PATCH accepts only `gpu_offload`, `context_size`, `threads`,
`max_vram_mb`, `minimum_free_vram_mb`, `max_ram_mb`, `memory_reserve_mb`,
`runtime_overhead_reserve_mb`, `max_retained_sleeping_workers`,
`worker_startup_timeout_seconds` and `worker_request_timeout_seconds`. Values
are validated through `VRAMdConfig`. The retention limit defaults to two,
accepts zero to disable sleeping-worker retention, and evicts only confirmed
sleeping workers after a successful model-local unload.
Updates are session-only and are not written to `config/default.toml`; worker
settings can only be changed after the active model, worker and RAM cache have
been fully unloaded and the request queue is idle. Paths, credentials, API
listener settings and GPU device selection are not editable through this route.

Persistent configuration is separate from the session-only PATCH route. Send
`POST /v1/config/persist` with `{"settings":{"api_port":9000,"max_vram_mb":2400}}`
to save validated settings in the user's private
`~/.config/bettervramd/config-overrides.json` file (or the equivalent
`XDG_CONFIG_HOME` location). The override file is written atomically with
owner-only permissions and is applied after the base TOML file but before
`VRAMD_*` environment overrides. It does not modify `config/default.toml`
or any explicitly selected alternative TOML file. The endpoint returns
`restart_required: true`; persistent settings are not applied to the current
manager instance. Internal identity fields and the hidden API key-file path
cannot be written through this endpoint.


Projector association updates are also session-independent registry metadata:
`PATCH /v1/models/{name}/projector` accepts a non-empty GGUF `path` or `null`
to clear the association. The model must be unloaded, its mapping released, and
no worker process may remain tracked. The registry manifest is updated
transactionally. A projector path is passed to the owned llama.cpp worker on
model startup; browser image attachments use the multimodal path described
below, while audio input remains unsupported.

Queued requests accept an optional integer `priority`. Higher values are
scheduled first when scheduler priority support is enabled; equal priorities
retain FIFO ordering. When priority support is disabled, submitted priorities
are normalized to zero by the scheduler. Queue priority applies to requests
submitted through the asynchronous request API; synchronous browser chat
streaming does not use a queue priority.

Retrying a terminal request creates a new queue entry and leaves the original
history record unchanged. The new entry reuses the original model, prompt or
structured messages, priority and generation options. Only completed, failed
and cancelled requests can be retried; queued and running requests are rejected.

Completed chat requests and cancelled/failed requests with retained partial output can
also be restored into the browser chat. The dashboard rebuilds the conversation,
selects the original model when it is still registered, and restores its
generation settings. This is a client-side restore from request history; it
does not create a new inference request until the user sends another message.

Request snapshots include a diagnostic `phase` in addition to the terminal
`status`. A running request progresses through `preparing`, `generating`
and, when a model was prepared, `cleaning_up`. Terminal requests use phase
`finished`; failed requests retain the phase in `failure_phase`. The
`phase_updated_at` timestamp identifies the last phase transition. If worker
cleanup also fails, `cleanup_error` is exposed separately from the primary
`error` so the original inference failure is not obscured. When generation
fails and cleanup fails afterward, `failure_phase` remains `generating`;
when inference succeeds but post-generation cleanup itself fails, it is
`cleaning_up`.

Synchronous completion and queued API execution share the same scheduler
state machine and manager execution path. The manager's operation lock
serializes synchronous `run()` against the API queue worker, so a synchronous
request cannot be accidentally claimed by the background queue worker.
Synchronous calls still return the completion directly; queued calls return a
request ID and expose subsequent state through request history.

The browser chat consumes the SSE completion route and appends assistant text
as deltas arrive. Its cancel button aborts the HTTP stream, which causes the
API to request cooperative worker cancellation through the independent IPC
control channel. The browser uses the synchronous manager path for streaming,
so it checks that the inference queue is idle before submitting; it does not
require the background queue worker to be enabled. Browsers without
ReadableStream/AbortController support fall back to a normal non-streaming
completion. Completed streamed conversations remain in ordinary request
history and can be restored using the existing history workflow.

Request history is returned newest-first. `limit` defaults to 50 and is
bounded to 200; `offset` defaults to 0. Responses include `pagination` with the
requested limit/offset, total retained requests and a `has_more` flag. The
dashboard loads older pages on demand rather than rendering the entire history
on every refresh.

The queue endpoint also reports API queue-worker health through
`worker_enabled`, `worker_running`, `worker_error` and
`worker_error_at`. An unexpected exception in the background execution loop
is logged and exposed here instead of being visible only in server logs. A
subsequent successfully returned request clears the prior worker error.
The dashboard shows whether the API queue worker is online, disabled or
stopped, and displays any retained worker error. Manager-level startup or
shutdown errors are surfaced separately from the request history.

The request queue is serviced by a background thread that calls
`VRAMDManager.execute_next()`. Queue ordering, model preparation, resource
preflight, inference and post-inference SLEEP 2.0 remain manager-controlled.
The synchronous completion endpoints call `VRAMDManager.run()` directly and
return the completed result.

The model estimate response combines betterVRAMd's resource-policy estimate
with an optional `llama_cpp` breakdown from the sibling
`llama-fit-params` executable (or the `llama_fit_params` configuration
override). That utility uses llama.cpp's no-allocation model/context path and
reports per-device model, context and compute memory plus host memory. When a
multimodal projector is associated, it also reports aggregate MTMD projector
and compute-buffer memory per backend device. These rows are tagged with
`component: "mmproj"`; the nested `llama_cpp` object exposes
`projector_estimated_ram_mb`, `projector_estimated_vram_mb` and
`projector_included`. MTMD provides aggregate projector totals, not a
model/context/compute split. The helper does not start the owned inference
worker or allocate model/projector tensor weights. Backend initialization may
still create a small driver/device context. If projector rows are unavailable,
the response marks them unknown and explains why; betterVRAMd's primary
admission estimate continues to include its conservative projector file-size
allowance. If the helper itself is missing or fails, the primary betterVRAMd
estimate remains available. Neither estimate guarantees runtime usage: actual
telemetry and lifecycle allocation checks remain authoritative.

The status response distinguishes `worker_running` from `worker_tracked`.
A tracked worker can remain after it has stopped; in that state the application
must complete cleanup before reusing or editing resources. The dashboard offers
an explicit recovery action when such a worker has no active model identity.

The completion endpoints accept `model`, `max_tokens`, `temperature`,
`top_p`, `stop`, `timeout`, `force` and the boolean `stream` flag. Sampling
options and timeouts are validated at the API boundary (`max_tokens` must be
a positive integer, `temperature` non-negative, `top_p` between 0 and 1,
and `timeout` positive). Chat completion accepts a `messages` array with supported roles
`system`, `developer`, `user` and `assistant`. Message content may be a
plain text string or an ordered list of `text` and `image_url` parts. Image
parts accept only base64 data URLs for JPEG, PNG or WebP; remote image URLs,
tool calls and extra message fields are rejected. Image input is available on
non-streaming chat completions only. Plain completion accepts a `prompt`.

When `stream: true`, both completion endpoints return
`text/event-stream` and emit OpenAI-style `data: {json}

Persistent configuration is separate from the session-only PATCH route. Send
`POST /v1/config/persist` with `{"settings":{"api_port":9000,"max_vram_mb":2400}}`
to save validated settings in the user's private
`~/.config/bettervramd/config-overrides.json` file (or the equivalent
`XDG_CONFIG_HOME` location). The override file is written atomically with
owner-only permissions and is applied after the base TOML file but before
`VRAMD_*` environment overrides. It does not modify `config/default.toml`
or any explicitly selected alternative TOML file. The endpoint returns
`restart_required: true`; persistent settings are not applied to the current
manager instance. Internal identity fields and the hidden API key-file path
cannot be written through this endpoint.
\n\n` events followed
by `data: [DONE]`. Chat streams begin with an assistant-role delta, then
content deltas, and finish with the backend finish reason. Plain completion
streams emit text deltas and a final finish-reason chunk. The HTTP response
uses chunked transfer encoding so token events are flushed as they arrive.

Chat completion also accepts the betterVRAMd-specific optional boolean field
`thinking`. It is valid only when the selected model's chat template advertises
a genuine per-request thinking toggle; unsupported requests are rejected rather
than silently ignored. When omitted, the template's default mode is used.
The model listing exposes chat_capabilities.supports_reasoning_channel and
chat_capabilities.supports_thinking_toggle. The browser's Thinking control is
shown only when both an explicit reasoning channel and a real mode toggle are supported. Its per-model preference defaults
to off and is saved in browser storage. A model that emits a reasoning channel
but cannot switch modes still has that channel separated, without a toggle.

Only the model's explicit reasoning channel is exposed: non-streaming chat
responses add `message.reasoning_content`, while SSE chat chunks use
`delta.reasoning_content` separately from `delta.content`. The final answer
remains in `content`. Request history stores reasoning as `reasoning_text`
separately from the answer, including partial output retained on cancellation
or failure. Ordinary answer text containing literal or incomplete think markers
is never reclassified as reasoning; hidden internal reasoning is not exposed.
If generation fails after headers have been sent, the stream receives an
error event followed by the terminal marker. If the client disconnects during
generation, betterVRAMd requests cooperative worker cancellation through the
separate IPC control channel; normal manager cleanup and SLEEP 2.0 handling
remain in force. Streaming is currently text-only; tool calls and multimodal media streaming
are not part of this API slice. Non-streaming image input is bounded to 8 MiB
per image, four images and 16 MiB total decoded image bytes per request.
The API validates base64 strictly, detects the actual format from file
signatures and rejects MIME mismatches. Image bytes are staged in private
temporary files for the synchronous manager call; request history retains only
temporary path, MIME, size and SHA-256 metadata, never image bytes or data URLs.
Temporary image files are removed when the call completes. Image-bearing
history is not restorable through the text-only browser history restore flow.
The browser chat now exposes local JPEG, PNG and WebP attachments, enforces the
same count/size limits before upload, and previews files in the current page.
Image turns use the non-streaming chat route; text-only turns continue to
stream. This existing browser composer path still sends data URLs directly to
chat completions and keeps attachment bytes in page memory; it is not yet
connected to persistent conversation IDs or managed attachment storage.
Audio input remains unsupported.

## Persistent conversations and managed image attachments

Conversation history is stored separately from scheduler request diagnostics.
The authenticated API exposes:

- `GET /v1/conversations?limit=50&offset=0` to list conversations.
- `POST /v1/conversations` with an optional `title` to create one.
- `GET /v1/conversations/{conversation_id}` to read its ordered messages.
- `PATCH /v1/conversations/{conversation_id}` to update its title and
  `DELETE` on the same path to delete it and its managed attachments.
- `POST /v1/conversations/{conversation_id}/attachments` with exactly one
  `data_url` field to store a bounded JPEG, PNG or WebP image. The response
  contains a conversation-scoped attachment reference.
- `GET` and `DELETE /v1/conversations/{conversation_id}/attachments/{attachment_id}`
  to read or remove a stored image.
- `POST /v1/conversations/{conversation_id}/turns` to persist and submit a
  text or structured multimodal user turn through the manager queue. A
  non-empty `client_message_id` is required for idempotent retry. Optional
  model, priority and generation settings follow the normal request validation
  rules.
- `POST /v1/conversations/{conversation_id}/branches` to create a
  non-destructive Edit or Regenerate branch. The JSON body requires
  `operation` (`edit` or `regenerate`), `message_id`, and a client-generated
  `operation_id`. Edit also requires replacement prompt-text `content`; the
  server merges it into the saved message so trusted image references and
  immutable Library snapshots are retained. Regenerate must omit it and is
  accepted only after the selected user turn has a persisted
  terminal assistant outcome. The response contains the new conversation,
  including its `parent_conversation_id` and `forked_from_message_id`.
  Repeating the same operation ID for the same action returns the existing
  branch; reusing it for another source or action is rejected. The optional
  `include_target_message` boolean defaults to true. Clients that set it to
  false receive a branch containing only the eligible prefix and must submit
  the selected prompt as the next turn themselves. Optional `generation_options`
  stores the selected prompt's effective model, max tokens, temperature, top-p,
  and Thinking state. When the target prompt is copied, it receives a fresh
  branch-scoped `client_message_id`; a client can submit that existing prompt
  through the normal chat completion endpoint using that ID and its saved
  `conversation_content`, without appending a duplicate message.

A branch is a separate conversation. The source conversation and its later
messages are never changed. The server copies only the eligible prefix before
the selected user message, adds the selected (or edited) user message, gives
every copied message a new ID, and does not copy scheduler request IDs. Prior
incomplete/unanswered exchanges are excluded; useful partial output from a
failed, cancelled or interrupted exchange can remain as context. Managed images
are integrity-verified and cloned into storage owned by the new branch.
Library document text snapshots and provenance are copied as immutable message
content, so the source Library file need not remain present. A branch operation
is atomic at the database level and cleans staged image files if creation
fails. The client should switch to the branch only after a successful response.

For browser chat that uses the synchronous inference/SSE path,
`POST /v1/chat/completions` also accepts the optional trio
`conversation_id`, `client_message_id`, and `conversation_content`. Supply
all three together. The server validates and stores the user message before
inference, links it to the manager request ID when available, and stores the
assistant result or failure/cancellation outcome afterward. The same metadata
is supported for non-streaming multimodal chat completions, so image turns
can remain in the same persistent history without changing the existing
text-streaming experience. Replayed client message IDs are rejected rather
than triggering duplicate inference.

A turn response includes the durable user message and scheduler `request_id`.
The queue worker persists the terminal assistant result or failure/cancellation
outcome. Clients can inspect the associated scheduler request through the
existing request endpoints. Image references are validated against the
conversation and stored metadata before they are resolved into inference
inputs. A user may also include explicit Library document references in a
conversation turn using a content part with type `library_document` and the
fields `library_file_id`, `filename`, `mime_type`, `size_bytes`, and
`sha256`. TXT, Markdown and text-based PDF documents are accepted for chat context;
up to four documents and 128 KiB of extracted UTF-8 text combined are allowed
per request. PDF source files remain subject to the 10 MiB Library file limit
and a 100-page extraction limit. PDF text is extracted on explicit attachment
using the optional `pypdf` dependency; password-protected, malformed, empty,
and scanned/image-only PDFs are rejected. OCR is not provided. Install the
optional dependency with `pip install -r requirements-pdf.txt`. The API
verifies the reference against the Library store and snapshots the verified
text (plus an extracted-text digest for PDFs) into the conversation record, so
later Library deletion does not break saved chat history. Snapshot content is
server-managed and cannot be supplied by the client. Attached document text is
treated as untrusted context. Documents are never automatically added to
prompts; the browser composer requires explicit selection.

## Local document Library

The Library stores user-selected documents separately from conversation image
attachments. Its storage directory defaults to
`~/.local/share/vramd/library` and can be changed with
`paths.library_directory`. The directory and stored files are private to the
local user. Supported uploads are UTF-8 TXT/Markdown and PDF, up to 10 MiB per
file. The API accepts only base64 file data, never arbitrary filesystem paths.

- `GET /v1/library?limit=50&offset=0` lists document metadata.
- `POST /v1/library` accepts exactly `filename`, `mime_type` and
  `data_base64`; it stores the file and returns its ID and integrity metadata.
- `GET /v1/library/{file_id}` returns metadata only.
- `GET /v1/library/{file_id}/content` returns the verified original bytes.
- `GET /v1/library/{file_id}/extract` extracts bounded UTF-8 text from a PDF
  and returns its byte count and SHA-256 digest. It rejects non-PDF files.
- `DELETE /v1/library/{file_id}` deletes the document and its stored bytes.

PDF extraction is performed only after explicit user selection. The extractor
limits the source to the Library's 10 MiB file cap, 100 pages and 128 KiB of
UTF-8 text. It does not OCR scanned pages. The optional pypdf parser runs
in-process; these limits bound input, pages and returned text, but do not
provide a hard CPU-time or memory sandbox for a malicious PDF. Automatic
indexing, embeddings, retrieval and background prompt injection remain
unimplemented. Retrieval requires a separate explicit design and permission
boundary.

## OpenAI compatibility scope

The `/v1/chat/completions` and `/v1/completions` routes provide synchronous
request/response shapes when `stream` is false and SSE token streams when
`stream` is true. This is not yet a complete OpenAI API implementation:
tool/function calls, logprobs, multiple choices, embeddings, model-list
compatibility and full error/schema parity are not implemented.

## Operational boundaries

- The API service must be the only BetterVRAMd manager controlling the
  configured model/worker at a time. Running multiple independent service or
  CLI instances against the same GPU/model runtime is not coordinated.
- Model load/unload, registration, default selection, queueing and inference
  all go through manager methods.
- The API never talks directly to llama-server for managed operations.
- No model is loaded merely by starting the API service.

### Queue worker lifecycle and diagnostics

The API queue worker is a single consumer. During shutdown, the API first rejects
new requests and stops accepting HTTP connections. It waits for request handlers
that were already in progress to finish before signalling the queue worker, so
an active handler cannot enqueue work after the only queue consumer has exited.
The API then waits up to five seconds for the worker's current manager operation
to return.
If the worker is still alive after that wait, its thread reference is retained
and a subsequent API start is rejected until that worker exits; this prevents a
second queue consumer from being started against the same manager. A normal
scheduler poll clears a previously recorded queue-worker infrastructure error,
even when the queue is empty. After an unexpected execution exception, the
worker waits up to one second for a new wakeup and then retries, so already
queued work is not stranded if the original wakeup was consumed. A new
submission wakes it sooner; the cooldown prevents a tight retry loop. An
exception raised after shutdown has been signalled is treated as an expected
stop race rather than a worker-health failure.
Individual inference failures remain attached to their request records and
are not treated as queue-worker failures.

### Dashboard request history

The dashboard refreshes the newest request page while preserving any older
pages the user has already loaded. Request records are merged by request ID,
newer server snapshots replace stale copies, and the combined list is sorted
newest-first. This prevents newly submitted requests from shifting the page
boundary and causing previously loaded records to disappear or be duplicated.

API startup is transactional. If either the HTTP serving thread or the
background queue-worker thread fails to start, the API closes its bound socket,
signals and joins any thread that did start, clears partial server state, and
re-raises the original startup exception. The same API instance can then be
started again after the failure is resolved.


### Configuration inventory

- `GET /v1/config/schema` returns the non-secret configuration field inventory,
  grouped by TOML section and labelled with its editability disposition. Each field includes its declared default and applicable Pydantic validation constraints.
- Runtime-editable fields are marked `session_only`; other user-managed fields
  are marked `restart_required`; application-owned fields are marked
  `internal`.
- Credential file paths are excluded from the inventory. This endpoint does
  not expose secret contents and does not change configuration.



Persistent chat turns atomically claim the durable user message before
scheduler submission. Concurrent requests reusing a client message ID cannot
both start inference; the losing submission receives HTTP 409. A process restart
before scheduler linkage is reconciled as an interrupted turn. If an SSE client
disconnects before inference starts, the pending turn is persisted as cancelled.


Library operations use the following additional stable error codes:
`library_listing_failed`, `library_read_failed`,
`library_upload_failed`, `library_delete_failed`,
`pdf_extraction_failed`, and `pdf_extraction_unavailable`. These codes
identify the failed operation while keeping internal filesystem/database
details out of the public message. The unavailable code indicates that the
optional pypdf dependency must be installed; extraction failures identify
invalid, unsupported or over-limit PDF content.


When a conversation turn has been saved but inference could not be queued, the
API returns `conversation_submission_failed`. Retry with the same
`client_message_id`; do not create a new ID for that retry, because the saved
user message is intended to be reused.


### Per-model startup initialization

- `POST /v1/models/{name}/startup-initialization` accepts exactly
  `{"enabled": true}` or `{"enabled": false}` and persists the preference in that
  model's registry entry.
- Enabled models are initialized sequentially during manager startup and then
  put to sleep while their worker remains retained. The configured
  `max_retained_sleeping_workers` limit is enforced; selected models beyond
  the limit are reported as skipped rather than initialized and immediately
  evicted.
- `GET /v1/models` reports `startup_initialize` and the per-model
  `startup_initialization_status` (`scheduled`, `loading`, `ready`,
  `failed` or `skipped`). `GET /v1/status` includes the startup
  initialization status map.
