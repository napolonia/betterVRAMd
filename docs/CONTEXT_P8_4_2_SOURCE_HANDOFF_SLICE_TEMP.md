# P8.4.2 — Request-Scoped Context Source Handoff (Temporary Implementation Slice)

**Status:** Groups A-D implemented and user-verified; Group E implemented; focused native build/test verification pending  
**Branch:** `vmm-sleep-wake`  
**Scope:** Trace and implement the request-scoped handoff of canonical conversation source identity from the API execution-time refresh to the native `model_turn` dispatcher.  
**Prerequisites:** P8.3.1 protocol types, P8.3.2 source mapping, P8.3.3 implementation-boundary review, and P8.4.1 IPC Context transport.

## 1. Objective

Carry the authoritative source snapshot required by Context Management alongside the model-visible structured messages, without reconstructing identity from the rendered prompt and without changing canonical conversation history.

The handoff must preserve:
- the existing `conversation_id`;
- ordered canonical database message IDs;
- the agreed source fingerprints and dependency revisions;
- the distinction between canonical source material and transient active-turn Tool-protocol additions.

The snapshot is pinned for the lifetime of one logical `model_turn`. Later Tool-resumed stages reuse that same canonical snapshot and add their current active-turn material separately.

This slice establishes identity transport only. It does **not** emit Context events, activate the native route gate, implement compaction, generate summaries, or change inference behavior.

## 2. Fixed architecture and constraints

- Canonical conversation history remains owned by `ConversationDatabase`.
- The source snapshot is created from the execution-time conversation refresh, not from stale request-construction state.
- The API refresh point is `_prepare_queued_conversation_context()`, subject to source re-verification.
- The API retains the source snapshot separately from `request.structured_messages`.
- Scheduler preserves the opaque snapshot and does not interpret or mutate it.
- Manager forwards `conversation_id` and the source snapshot separately from messages, Tools, and generation options.
- The native `model_turn` dispatcher pins the snapshot for the logical turn; it must not regenerate or infer canonical IDs from message content.
- Canonical database message `id` is the identity used for coverage. `client_message_id` is secondary provenance only.
- Persisted assistant Tool protocol belongs to the canonical source fingerprint. Transient Tool-call/result additions belong to the active-turn payload and are not silently folded into the pinned canonical snapshot.
- Attachment/document dependency identity and revision are represented separately from resolved inference payload bytes/content.
- No new conversation or message identity system is introduced.
- Existing public HTTP behavior, model-visible messages, Tool flow, cancellation identity, and Scheduler-owned sleep/wake behavior remain unchanged.
- Do not connect Context policy or native route validation in this slice.

## 3. Task list

Work in order. Complete and review one task group before moving to the next. Record changed files, exact functions, tests, and decisions under each group.

### A. Reconfirm the current source path

- [x] Inspect the current API execution-time refresh and identify where canonical DB rows, persisted Tool protocol, transient Tool protocol, and resolved attachments are available.
- [x] Inspect the current request/Scheduler/Manager data structures and confirm whether an opaque source snapshot already exists in whole or in part.
- [x] Inspect the current native `model_turn` payload parser and dispatcher state.
- [x] Re-read the P8.3.3 canonical serialization, fingerprint, and dependency-identity decisions before implementing any helper.
- [x] Confirm the current branch revisions and exact insertion points; do not rely solely on this task description.
- [x] Record the source-to-native data flow and any already-implemented portions here.

**Checkpoint A:** Current source path and implementation state are verified. No duplicate or conflicting snapshot mechanism is introduced.

#### Task Group A findings (verified against current branch source)

**Inspected revisions**

- Application branch `vmm-sleep-wake`: HEAD `774d2c28bc4dcf63551fba9ae9875e4bd43192df`.
- Native fork branch `bettervramd-vmm`: HEAD `51602ac0e402bd7d310f5ac04d4081111f571b17`.
- Key source files inspected: `vramd/api/server.py`, `vramd/core/scheduler.py`, `vramd/core/manager.py`, `vramd/db/database.py`, `vramd/worker/process.py`, `vramd/inference/llama_cpp.py`, `vramd/worker/ipc.py`, `tools/server/server-ipc.cpp`, and `tools/server/server-ipc.h`.
- Architecture decisions cross-checked against P8.3.2 source mapping, P8.3.3 implementation-boundary review, and the Context Management architecture/budgeting documents.

**Verified current data flow**

1. The API queue worker passes `self._prepare_queued_conversation_context` to Manager as `prepare_request`. Manager invokes it on the claimed `InferenceRequest` before model execution/native payload construction (`VRAMDManager.execute_next()`).
2. The helper retrieves the queued selection metadata from `_queued_conversation_contexts`, reloads the conversation, resolves image selection, expands selected user-message context where selected images require it, and calls `ConversationDatabase.get_context_messages_for_turn()`.
3. The DB method resolves selected user messages by `client_message_id`, then includes eligible completed assistant outcomes. Returned rows are full message dictionaries from `_message()`, retaining canonical DB `id`, `conversation_id`, `position`, `role`, stored `content`, `request_id`, `client_message_id`, generation/retry metadata, and persisted `tool_protocol`.
4. The API resolves user image and Library-document references into inference payload content. Image metadata includes attachment identity and SHA-256/size/MIME metadata. Library-document references include file identity and SHA-256/size/MIME metadata; PDF extraction also has a text digest, size, and extraction-method marker. The helper currently materializes these into model input; it does not return a separate dependency manifest.
5. For each persisted assistant row, the API restores its saved `tool_protocol` messages into the prepared structured prompt. Separately, it appends the server-owned transient `context["tool_protocol_messages"]` tail after canonical selected rows. The transient tail is explicitly not persisted conversation history.
6. The helper replaces `request.messages` and `request.structured_messages`. It does not currently attach `conversation_id`, canonical message IDs, fingerprints, dependency revisions, or any `context_source` field.
7. `InferenceRequest` is defined in `vramd/core/scheduler.py`; it currently has no conversation/source metadata field. Scheduler request creation and claim/snapshot/result paths use `dataclasses.replace()`, often explicitly copying messages/structured messages/tools. A future field will be carried by `replace()` unless a call overrides it, but current copy paths have not yet been adapted or tested for an opaque snapshot.
8. Manager builds the native payload with exactly the current logical fields `turn_id`, `messages`, `tools`, and `generation`. It does not forward conversation identity or source metadata. The Worker/backend IPC path forwards that payload unchanged as `model_turn`.
9. Native `server_ipc_context::dispatch_model_turn()` validates the current turn/messages/tools/generation fields, registers the logical turn, and keeps the initial structured messages in a dispatcher-local `messages` JSON value. During Tool continuation it appends generated assistant Tool-call messages and returned Tool-result messages to that mutable array before the next round. No canonical source snapshot is currently parsed or pinned separately. The active native dispatcher stack is the natural logical-turn lifetime boundary; the existing `pending_turn` structure currently tracks Tool results, not canonical source identity.

**Important source-path observations and open points**

- The API currently calls `database.get_conversation(conversation_id)` to determine image context, then `get_context_messages_for_turn()` internally calls `get_conversation()` again. The selected rows therefore come from a second DB read, not literally the same read as the initial image-selection snapshot. This is a potential consistency boundary to resolve before claiming that source identity and selection were built from one coherent snapshot. Do not silently paper over it in the snapshot helper.
- The DB selection API takes client message IDs, but the selected returned rows expose canonical DB IDs. Canonical coverage must use each selected row's `id`; client IDs remain secondary provenance.
- Persisted assistant Tool protocol is attached to canonical assistant rows and must contribute to their source identity. The transient Tool tail is appended separately and must remain outside canonical source coverage.
- Request-supplied system/developer messages are kept separately at the front of the prepared prompt. Their provenance/classification must not be accidentally represented as canonical DB message rows.
- Attachment/document resolution currently produces inference payloads but no explicit dependency collection. Task Group B/C must establish how to retain dependency identity/revision without hashing only the resolved prompt bytes. The existing verified metadata gives candidate revision inputs; do not assume one generic revision rule covers images, Library text files, and extracted PDFs.
- The source docs define the intended separate source snapshot and its broad contents, but the exact canonical serialization/hash contract is still open. P8.3.2 explicitly leaves fingerprint and dependency fingerprint details for the later boundary; P8.3.3 confirms the API/Manager/native seam but does not define a final schema.
- The same preparation helper is also used by a streamed-message refresh path before queue submission. P8.4.2 must preserve existing behavior there and distinguish that pre-submit refresh from the authoritative claimed-request refresh used for native execution.

**Task Group A outcome**

The expected source path is confirmed, and the source-identity gap remains present exactly where the design anticipated. No existing end-to-end source snapshot mechanism was found in the inspected request, Manager, Worker IPC, or native dispatcher boundaries. No production code was changed. The two-read consistency point and exact fingerprint/dependency contract are carried into Task Group B rather than resolved by assumption.

### B. Define and verify the snapshot contract

- [x] Confirm the exact serialized fields and canonical ordering against P8.3.3 and the architecture's ordered source-coverage requirements.
- [x] Define canonical DB identity, role/content/persisted Tool-protocol fingerprinting, and separate dependency revisions.
- [x] Define transient active-turn Tool protocol as structured request/turn state outside canonical source coverage.
- [x] Define version, identity, ordering, digest, dependency, and association validation behavior.
- [x] Keep the snapshot opaque to Scheduler and unrelated Manager logic.

**Checkpoint B:** A single, documented request-scoped source snapshot contract is established, consistent with P8.3.3.

#### Task Group B findings and agreed v1 contract

**B1. One authoritative conversation read**

The current two-read path is not acceptable as the source boundary: the API obtains all conversation messages with `get_conversation()`, then `get_context_messages_for_turn()` calls `get_conversation()` again. In addition, `get_conversation()` executes multiple SELECT statements on a connection without explicitly opening a read transaction, so the method does not itself guarantee that all returned rows came from one SQLite read snapshot under concurrent writes.

P8.4.2 must introduce/use one ConversationDatabase read-snapshot operation for the execution-time refresh. It must:

- Open an explicit SQLite read transaction before reading conversation/message state.
- Read the active conversation row and ordered non-backup message rows once.
- Capture all active messages and their request-link associations in that same read transaction/connection. After the read closes, apply the existing selection/eligibility rules as a pure operation over that captured snapshot; do not query the database again.
- Return the conversation snapshot and request-link map together, so image-context selection, eligible-row selection, and source-manifest construction all derive from the same captured rows.
- Preserve the existing public `get_conversation()` and `get_context_messages_for_turn()` behavior for unrelated callers unless a narrowly tested shared internal helper is appropriate.

Attachment bytes and Library file bytes remain independently resolved and integrity-verified by their owning stores. Their immutable source IDs and content digests are recorded as dependencies; a missing or changed dependency must fail the current preparation rather than silently changing the pinned revision. Cross-database atomicity between the conversation DB and Library DB is not claimed.

**B2. Snapshot boundary and versioning**

The API attaches a JSON-safe `context_source` object to the claimed request. The existing `conversation_id` remains a separate field and is forwarded separately in native `model_turn`. The v1 object is:

```json
{
  "schema_version": 1,
  "selection_rules_version": "conversation_turn_selection_v1",
  "message_fingerprint_version": 1,
  "dependency_revision_version": 1,
  "messages": [],
  "dependencies": []
}
```

The exact arrays are populated as follows.

**Canonical message entries** are in ascending database `position` order and contain:

- `message_id`: canonical database `id` (required; this is the identity).
- `client_message_id`: existing client ID when present, secondary provenance only.
- `position`: canonical integer position.
- `role`: stored role.
- `selection_kind`: `current_user` for the current submitted user message, otherwise `eligible_historical_turn_member` for a selected historical row.
- `turn_outcome`: explicit outcome derived from the persisted assistant outcome where applicable; retain the actual outcome classification (including partial failed/cancelled outcomes accepted by the existing eligibility helper) rather than relabeling every selected pair as completed.
- `fingerprint`: lowercase SHA-256 hex digest of the canonical source payload defined below.

The selected rows, not prompt-message count, determine this array. Persisted assistant `tool_protocol` is part of the corresponding assistant row's fingerprint. The order inside that protocol array is preserved. The current user row is included even though its assistant outcome does not yet exist.

**Message fingerprint v1** is SHA-256 over UTF-8 bytes of canonical JSON for this envelope:

```json
{
  "fingerprint_version": 1,
  "role": "<stored role>",
  "content": "<unmodified parsed DB content>",
  "tool_protocol": null
}
```

For an assistant row, `tool_protocol` is the exact parsed persisted value (including the distinction between null and an empty array); for other rows it is the stored value, normally null. The canonical JSON encoding is UTF-8, object keys sorted lexicographically, array order preserved, no insignificant whitespace (`separators=(',', ':')`), non-ASCII characters emitted directly (`ensure_ascii=False`), and non-finite numbers rejected (`allow_nan=False`). The fingerprint is computed from the unmodified DB row before image filtering, Library resolution, or any inference-payload transformation. Canonical DB ID is carried separately and is not substituted with a client ID. Position, selection kind, outcome, and rules version remain explicit manifest metadata rather than being mixed into the content fingerprint.

Do not include request-level system/developer messages, generation options, Tool definitions, transient Tool protocol, or resolved prompt text in this fingerprint. A change to stored content or persisted assistant Tool protocol changes the fingerprint. Eligibility/selection changes are detected by the explicit selection metadata/rules version and ordered manifest membership.

**Dependency entries** are deduplicated by dependency kind + source ID + content revision, and ordered by first occurrence while walking canonical message rows and their content parts:

- Image attachment: `kind=image_attachment`, `source_id=attachment_id`, source `sha256`, `size_bytes`, and `mime_type`, taken from the verified attachment metadata/reference. The attachment's stored content digest is the revision; the verified bytes must match it.
- Library document: `kind=library_document`, `source_id=library_file_id`, source `sha256`, `size_bytes`, and `mime_type`, plus the digest and byte size of the exact materialized text supplied to inference. For PDF, also record the extraction method/version marker (currently `pypdf`). For TXT/Markdown, the materialized text digest must match the source-file digest under the existing UTF-8 resolution path.

Only dependencies that survive the existing image-context filtering and actually contribute to the prepared candidate are included. Keep source-file revision separate from materialized-text revision: a PDF extractor change can change the text supplied to inference without changing the original PDF bytes. Never use resolved prompt bytes as a replacement for source identity.

**Transient and request-only material** stays outside `context_source`:

- Request-level system/developer instructions remain request inputs.
- The server-owned transient Tool protocol tail remains in the structured active-turn messages and is not added to canonical source coverage.
- Native Tool calls/results produced during the turn are appended to the mutable active-turn message sequence; the native dispatcher keeps the original `context_source` pinned and unchanged across continuations.
- Tool definitions and generation options remain separate native payload fields.

**Validation contract**

- Require the supported schema/rules/fingerprint/dependency versions; unknown versions fail explicitly rather than being guessed.
- Require the separate non-empty `conversation_id`, a non-empty message array containing the current user row, unique non-empty canonical message IDs, strictly increasing non-negative positions, valid roles/selection kinds, and 64-character lowercase SHA-256 fingerprints.
- Client IDs are optional secondary provenance and never satisfy the canonical ID requirement.
- Require dependency entries to have a supported kind, non-empty source ID, valid MIME type, positive integer size, and valid SHA-256 digests; PDF extraction metadata is required only for PDF dependencies and must be internally consistent.
- Reject duplicate/conflicting dependency identities, malformed entries, missing required source metadata, or inconsistent conversation/source associations. Do not fabricate an empty snapshot for a persistent conversation request.
- Native validates the transport shape and pins the JSON snapshot; it does not recompute Python fingerprints or query the DB.

**B3. Existing helper assessment**

The relevant DB and API code uses JSON serialization and SHA-256 for individual integrity/idempotency checks, but the inspected source did not expose a shared canonical JSON fingerprint helper suitable for this contract. Implement the canonical encoder in a small Context/source-manifest helper with explicit versioning; do not broaden this into a generic serialization refactor.

**Task Group B outcome**

The source snapshot contract and consistency boundary are now specified. The two-read issue is resolved at the design level by requiring one explicit DB read-snapshot operation followed by pure selection over that captured data. The exact v1 fingerprint and dependency revision inputs are recorded above. No production code was changed and no tests/builds were run.

### C. Attach the snapshot at API execution-time refresh

- [x] Build or refresh the snapshot from the same canonical DB rows selected for the inference request.
- [x] Preserve canonical database message IDs before row identity is discarded during structured-message construction.
- [x] Include the agreed source fingerprints and dependency revisions.
- [x] Keep transient Tool-protocol tail/additions distinct from canonical source coverage.
- [x] Attach the snapshot and existing `conversation_id` to the claimed `InferenceRequest` without inserting them into model-visible messages.
- [x] Preserve current attachment/document resolution and request preparation behavior.

**Checkpoint C:** The claimed request carries structured inference messages plus a separate authoritative source snapshot from the same execution-time database read.

#### Task Group C implementation record

**Database snapshot boundary**

- Added `ConversationDatabase.get_context_source_snapshot()`: explicitly begins one SQLite read transaction and captures the active conversation row, ordered non-backup message rows, and all message-to-request links.
- Added `select_context_messages_from_snapshot()`: applies the existing client-ID selection, request-link matching, and eligibility behavior using only the captured snapshot. It does not open another database connection.
- `get_context_messages_for_turn()` now delegates through the same snapshot/selection path, retaining its public return shape.
- The selection result carries two distinct row sets: inference-selected rows (which preserve existing transformations such as failed-attempt partial-text recovery) and untouched canonical source rows. This distinction is essential because the eligibility helper can rewrite assistant content for inference.

**Source manifest and API attachment**

- Added `vramd/context/source_manifest.py` with versioned canonical JSON/SHA-256 message fingerprints, ordered canonical DB IDs, client-ID provenance, selection/outcome metadata, dependency revision validation, deterministic dependency de-duplication, and conflict rejection.
- The API now captures conversation history once, derives image selection and eligible context from that same snapshot, deep-copies untouched source rows before document resolution mutates in-memory message parts, and collects only verified image/Library dependencies that enter the prepared candidate.
- Image dependencies use verified attachment ID/content digest/size/MIME metadata.
- Library dependencies preserve source-file digest/size/MIME separately from the materialized text digest/size; PDF dependencies also record the current `pypdf` extraction marker.
- The claimed request receives separate `conversation_id` and `context_source` fields. System/developer instructions and transient Tool protocol remain in structured request messages, not in canonical source coverage.
- Added optional `conversation_id` and `context_source` fields at the end of `InferenceRequest` to preserve its existing positional constructor compatibility. Scheduler/Manager forwarding and copy-path verification remain Task Group D.

**Regression tests authored (not executed)**

- Canonical DB snapshot selection returns raw source rows separately from inference-transformed rows, including persisted Tool protocol and partial failed outcomes.
- Source manifest tests cover canonical IDs, stable JSON fingerprints, persisted Tool-protocol fingerprint changes, dependency ordering/de-duplication, conflicting revisions, PDF source/materialized revisions, and invalid source entries.
- API tests cover the separate request fields, system instruction exclusion, transient Tool protocol separation, and image/Library dependency revisions. Library fingerprint coverage verifies that the fingerprint is computed before server-resolved text is added to the in-memory message part.

**Focused commands for user verification (not run by assistant)**

```bash
.venv/bin/python -m pytest tests/test_context_source_manifest.py -q
.venv/bin/python -m pytest tests/test_conversation_database.py -k 'context_source_snapshot or queued_turn_context or tool_protocol_is_restored' -q
.venv/bin/python -m pytest tests/test_api_server.py -k 'queued_conversation_context_is_refreshed_from_database_before_execution' -q
.venv/bin/python -m pytest tests/test_conversation_api.py -k 'queued_context_refresh_applies_manual_image_override or queued_context_refresh_records_library_source_and_materialized_revisions' -q
```

All results remain pending the user's local execution and report.

**Files changed**

- `vramd/db/database.py`
- `vramd/context/__init__.py`
- `vramd/context/source_manifest.py`
- `vramd/api/server.py`
- `vramd/core/scheduler.py`
- `tests/test_context_source_manifest.py`
- `tests/test_conversation_database.py`
- `tests/test_api_server.py`
- `tests/test_conversation_api.py`

**Implementation commits on `vmm-sleep-wake`**

- Database snapshot/selection: `128bf455`, `b83eb346`, `570ff300`.
- Source manifest package/helper and validation: `f0bf8b73`, `39fd2878`, `c7fd6d10`, `196e4de0`, `559cd027`, `f4e401b2`.
- API capture, dependency collection and request attachment: `dcd5c6d9`, `2c596364`.
- Request metadata fields and positional compatibility: `e9ea1eed`, `dc10f930`.
- Focused regression tests: `d59ea9ae`, `69d09377`, `182bf870`, `a02fb4f9`, `df998092`, `756e33c7`, `85785f7f`, `d40e06f3`, `0da0e5b6`, `40c541e1`.

**Review notes / remaining boundary**

- The API source snapshot is now based on one coherent conversation DB read. Attachment and Library bytes are still resolved by their owning stores and checked against the source revisions; cross-database atomicity is not claimed.
- Scheduler request copies and Manager/native payload forwarding have not yet been audited or changed. That is Task Group D, not assumed complete because the new fields exist on the dataclass.
- Native parsing and logical-turn pinning remain Task Group E.
- No production inference policy, Context events, route gate, compaction, or summary behavior was activated.
- No tests/builds were run. The user must run the focused commands recorded in the handoff before implementation is considered verified.

**Next action:** Task Group D begins by enumerating every `InferenceRequest` construction/copy/claim/retry path and confirming the new opaque fields survive each one before changing Manager payload construction.

### D. Preserve the snapshot through Scheduler and Manager

- [x] Trace the relevant request copy/claim/retry boundaries. The API preparation callback runs after Scheduler claim; Manager then forwards the prepared execution request.
- [x] Preserve the snapshot opaquely through Scheduler request snapshots. Scheduler copy/claim/status-return paths now deep-copy `context_source` when present; they do not inspect its contents.
- [x] Forward `conversation_id` and the source snapshot as separate native `model_turn` payload fields.
- [x] Edit and assistant-branch flows create a separate branch conversation; the WebUI then submits its turn through the same persistent `/v1/chat/completions` queued path and execution-time preparation callback.
- [x] Regeneration and retry submissions use fresh queued requests. The dedicated request-retry route now restores selection metadata from persisted `retry_context` when its in-memory context has expired; if neither exists, it rejects the retry rather than guessing.
- [x] Avoid reusing an admission-time snapshot: queued persistent requests invoke the common preparation callback at execution time, including retry, edit, regeneration, and branch submissions.
- [x] Do not alter request queueing, Worker selection, or lifecycle ownership.

#### Task Group D implementation record

**Execution boundary**

- `BetterVRAMDAPI._run_queue_worker()` supplies `_prepare_queued_conversation_context` to Manager dispatch/execute.
- `VRAMDManager.execute_next()` retrieves the claimed Scheduler request, invokes that preparation callback, and then constructs the native Worker payload from the prepared request.
- The API attaches `conversation_id` and `context_source` only after execution-time DB refresh. They remain separate from `messages`, Tools, and generation options.
- Persistent native turns now require both a non-empty conversation ID and a non-empty source snapshot. Manager forwards them as separate payload fields and deep-copies the snapshot so the Worker cannot mutate the request's source object.
- Non-persistent native turns omit both new fields, preserving their existing payload shape.
- Scheduler's request-copy return paths now deep-copy `context_source` when present, preserving it as opaque metadata without interpreting it.

**Retry path review**

- The chat-completions retry/regenerate closure creates a fresh queued request and restores the original conversation-selection context. The separate `/v1/requests/{id}/retry` endpoint also creates a fresh request; it now restores context from persisted `retry_context` if the bounded in-memory context map no longer contains it.
- `VRAMDManager.retry_request()` now preserves `native_model_turn`, causing a native request retry to receive a new Worker turn ID rather than silently falling back to ordinary backend generation.
- Both retry paths pass through the common queue-worker preparation callback, rebuilding the source manifest from the canonical conversation read at execution time rather than copying the earlier manifest.
- Dedicated request retries now pass through `_fresh_retry_conversation_context()`, which removes prior-attempt Tool protocol and continuation state. A persistent retry with neither an in-memory selection snapshot nor valid persisted `retry_context` fails with HTTP 409 rather than being submitted without canonical source coverage.
- WebUI edit and assistant-branch operations create a branch conversation. The subsequent turn submission uses the persistent chat-completions path, so the branch's own canonical history is snapshotted at execution time.
- The older `/v1/conversations/{id}/turns` endpoint is not used by the current WebUI and submits non-native requests. It can build the request-side snapshot through the shared preparation callback, but does not use the native `model_turn` payload; retain this as a separate compatibility-path review rather than changing its behavior in this slice.

**Files changed**

- `vramd/core/scheduler.py`
- `vramd/core/manager.py`
- `tests/test_manager_parallel_inference.py`
- `tests/test_manager_queue_submission.py`
- `tests/test_scheduler_parallel.py`
- `tests/test_api_server.py`

**Implementation commits on `vmm-sleep-wake`**

- `93b63917`: Manager forwards separate persistent conversation/source fields to native Worker turns and rejects incomplete metadata pairs.
- `ebdfe3e1`: regression test for source-field forwarding.
- `06cf1fba`: regression test confirms the Worker receives a detached source snapshot.
- `85f669d1`, `c4ae3141`: Scheduler request copies deep-copy the opaque source snapshot and clarify copy semantics.
- `9081129c`: Manager retries preserve native Worker-turn ownership and receive a fresh turn ID.
- `38f364f0`: regression test for native Worker-turn retry ownership.
- `0bd36af7`, `166d49f3`: dedicated retry endpoint restores conversation-selection context from persisted message metadata, clears prior Tool state, or fails explicitly when unavailable.
- `8e90cf05`, `f511d5ac`, `2e39b3d0`, `92f82807`, `8fe69c78`: retry-route regression coverage for persisted-context recovery, fail-closed behavior, prior Tool-state removal, and restoration of the invalid-ID test parametrization.
- `439a9650`: Scheduler regression test confirms request snapshots detach nested source metadata.

**Focused commands for user verification (not run by assistant)**

```bash
.venv/bin/python -m pytest tests/test_manager_parallel_inference.py -k 'dispatches_native_model_turn_through_queued_worker_path' -q
.venv/bin/python -m pytest tests/test_manager_queue_submission.py -k 'native_model_turn or retry_submission' -q
.venv/bin/python -m pytest tests/test_api_server.py -k 'request_retry_relinks_existing_conversation_turn_and_context or request_retry_drops_previous_attempt_tool_state or request_retry_requires_persisted_context_when_memory_snapshot_is_missing' -q
.venv/bin/python -m pytest tests/test_scheduler_parallel.py -q
```

**Review boundary**

- No Scheduler admission-time source snapshot was added: the authoritative source is created only after the request is claimed and refreshed immediately before inference.
- No queueing, Worker selection, lifecycle, or sleep/wake policy changed. Retry requests now retain their original native-versus-non-native execution mode.
- Native IPC parsing/retention is Task Group E and has not yet been changed.
- No tests/builds were run by the assistant.

**Checkpoint D:** Manager now forwards the prepared source snapshot separately to the selected Worker, native retries retain Worker ownership, and persistent retry context can be recovered after an in-memory context-map miss. The edit/regenerate/branch route audit is complete. User verification: Manager native dispatch 1 passed; Manager retry ownership 4 passed; API persistent retry handling 3 passed; Scheduler snapshot isolation 29 passed. Total: 37 passed.

### E. Native payload retention

- [x] Parse and validate the new `model_turn` source fields in the native IPC boundary.
- [x] Retain the pinned `conversation_id` and source snapshot for the lifetime of the logical turn.
- [x] Make the pinned source identity available to later stage construction through a copy-returning logical-turn accessor; do not regenerate it from the mutable active-turn message array.
- [x] Keep later Tool-result additions separate and ordered in the existing mutable active-turn message array; they do not alter the pinned source manifest.
- [x] Reject incomplete conversation/source pairs and malformed or unsupported v1 source manifests with explicit typed IPC errors. Legacy non-persistent model turns may omit both fields.
- [x] Preserve existing `model_turn`, Tool-result, cancellation, and response behavior. No Context events or route gate were connected.

#### Task Group E implementation record

**Native state and validation**

- `server_ipc_context::dispatch_model_turn()` now accepts the separate `conversation_id` and `context_source` fields as an all-or-nothing pair.
- Persistent payloads are validated before logical-turn registration: supported schema/rules/fingerprint/dependency versions; canonical message entry shape, role, selection kind, unique IDs, ordered non-negative positions, one current user entry and lowercase SHA-256 fingerprints; supported dependency kinds/MIME types, source IDs/digests/sizes, materialized Library text revisions and PDF extraction metadata.
- Native code does not recompute Python fingerprints or query the conversation database. It validates transport shape only.
- `pending_turn` owns the conversation ID and a JSON copy of the validated source manifest for the complete dispatcher lifetime.
- `get_turn_context_source()` returns a detached copy for future Context stage construction. Mutating a returned copy cannot mutate the pinned turn state.
- The existing active-turn `messages` array continues to accumulate assistant Tool calls and Tool results independently. The pinned source manifest is not rebuilt or changed between rounds.
- `end_turn()` releases the pinned source state on normal completion, error, cancellation, and teardown through the existing dispatcher cleanup.

**Native files changed**

- `tools/server/server-ipc.h`
- `tools/server/server-ipc.cpp`
- `tests/test-server-ipc.cpp`

**Implementation commits on `bettervramd-vmm`**

- `b3352a60`: add conversation/source fields to native logical-turn state and accessor declaration.
- `a639f3bc`: store source identity in pending native turns and expose a detached accessor.
- `b0e812e7`: validate v1 Context source manifest transport shape and dependency revisions.
- `6f110c93`: require and pin the conversation/source pair during native `model_turn` dispatch.
- `9b5ef7c7`, `6d94ff1e`, `a9c720b8`: native validation and Tool-continuation pinning regression tests, including image/PDF dependency fixtures.
- `917f76de`: enforce exact canonical message-entry field shape.
- `6e2d146a`: assert pinned source state is released when the logical turn completes.

**Focused command for user verification (not run by assistant)**

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc

### F. Focused regression coverage

- [x] Test API snapshot construction from canonical DB rows, including canonical IDs versus client IDs (authored; Group C focused tests passed).
- [x] Test persisted Tool protocol inclusion and transient Tool protocol separation (authored; Group C focused tests passed).
- [x] Test dependency revision/fingerprint representation (authored; Group C focused tests passed).
- [x] Test opaque preservation through Scheduler and Manager (authored; Group D focused tests passed).
- [x] Test native payload validation and turn-lifetime retention (authored; user build/test run pending).
- [x] Test that Tool-result continuation reuses the pinned source snapshot while active-turn additions evolve (authored; user build/test run pending).
- [x] Test retry/edit/regenerate/branch refresh behavior where the current architecture routes through this handoff (retry tests authored and Group D focused tests passed; edit/branch use the same persistent execution-time preparation path).
- [x] Test that public/model-visible message payloads and existing Tool protocol behavior remain unchanged (authored; existing native Tool continuation tests retained).
- [x] Review tests against every task above (execution results are still pending).

**Checkpoint F:** Focused source-handoff behavior and failure cases are covered. Test execution/build verification remains under the user's control.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.2:

- [ ] Native `context_prepare` or `context_validate` event emission.
- [ ] Native route control/gate integration or proceed/revise/fail behavior.
- [ ] Context preparation or validation policy.
- [ ] Token accounting, budget calculation, or compaction.
- [ ] Summary generation, summary persistence, or summary reuse.
- [ ] Conversation Context database schema or persistence adapter.
- [ ] Tool-result summarization or changes to Tool execution.
- [ ] Changes to canonical conversation history or public HTTP/SSE behavior.
- [ ] Scheduler/Manager lifecycle or sleep/wake changes.

These belong to later bounded slices.

## 5. Acceptance criteria

P8.4.2 is complete only when:

1. The source snapshot is built from the authoritative execution-time canonical conversation read.
2. Canonical DB message IDs and agreed fingerprints/dependency revisions are preserved.
3. Persisted Tool protocol and transient active-turn Tool additions remain distinguishable.
4. The snapshot is carried separately from model-visible structured messages.
5. Scheduler preserves it opaquely and Manager forwards it with the existing conversation ID.
6. Native `model_turn` state pins it for the complete logical turn and all Tool continuations.
7. Retry/edit/regenerate/branch paths receive a fresh, correct snapshot.
8. Focused tests cover construction, transport, validation, and continuation behavior.
9. No Context event, route gate, compaction policy, summary behavior, or inference behavior is activated.

## 6. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated API, Scheduler, Manager, Worker, or IPC behavior.
- Do not assume a current code path is correct without tracing it.
- Do not run tests, builds, model loads, inference, benchmarks, GPU queries, or hardware checks unless explicitly authorized by the user.
- After each task group, report changed files, completed checklist items, unresolved decisions, and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 7. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. The task list and this section are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Implement against `napolonia/betterVRAMd`, branch `vmm-sleep-wake`, and the corresponding `napolonia/llama.cpp` branch `bettervramd-vmm` when native changes are required.
- Use GitHub repository tools to inspect files, make edits, and commit implementation changes. Do **not** use Desktop Commander or remote desktop access for this slice.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries, or hardware checks. The user will perform all build and test execution and report the results.
- Tests may be authored or updated as part of implementation. Record the exact commands the user should run, but do not execute them.
- Keep commits scoped to the task group and repository being changed. Record each commit SHA and its purpose below or in the relevant task-group checkpoint.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group and checkpoint, including any partially completed checklist items.
2. The exact files/functions changed and the relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions, and any discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply that unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.

A new ChatGPT session should read this slice document first, then inspect the current GitHub branch state and the referenced architecture/P8.3.3 decisions before continuing. It must resume from the recorded checkpoint, use GitHub tools for implementation, avoid Desktop Commander, and leave all test/build execution to the user. Do not restart completed task groups or assume unverified local state.

## 8. Completion record

| Item | Result |
|---|---|
| Implementation commits | API/DB/manifest, Scheduler/Manager, and native IPC implementation commits recorded under Groups C-E; latest app-doc commit `2457a85e`, latest native implementation commit `6e2d146a` |
| Focused test commits/results | Groups C and D user-run verification passed (15 + 37 tests); Group E native regression tests authored, execution pending |
| Runtime/build validation | Pending user-run native `test-server-ipc` build and CTest |
| Review outcome | Groups A-D verified; Group E implementation review recorded, pending native build/test result |
| Follow-up slice | Native Context stage event emission and route-gate integration, subject to P8.4.2 completion and review |
 --output-on-failure
```

**Review boundary**

- No Context events, native route gate, compaction, summary behavior, or Context policy were connected.
- No changes were made to the Worker IPC Python reader; it already forwards the generic `model_turn` payload without filtering the new fields.
- No tests/builds were run by the assistant.

**Checkpoint E:** Native logical-turn state now validates and pins one canonical source snapshot for the full turn, makes a detached copy available for later stage construction, and retains it across Tool continuations. Focused native build/test verification remains pending.

### F. Focused regression coverage

- [ ] Test API snapshot construction from canonical DB rows, including canonical IDs versus client IDs.
- [ ] Test persisted Tool protocol inclusion and transient Tool protocol separation.
- [ ] Test dependency revision/fingerprint representation.
- [ ] Test opaque preservation through Scheduler and Manager.
- [ ] Test native payload validation and turn-lifetime retention.
- [ ] Test that Tool-result continuation reuses the pinned source snapshot while active-turn additions evolve.
- [ ] Test retry/edit/regenerate/branch refresh behavior where the current architecture routes through this handoff.
- [ ] Test that public/model-visible message payloads and existing Tool protocol behavior remain unchanged.
- [ ] Review tests against every task above.

**Checkpoint F:** Focused source-handoff behavior and failure cases are covered. Test execution/build verification remains under the user's control.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.2:

- [ ] Native `context_prepare` or `context_validate` event emission.
- [ ] Native route control/gate integration or proceed/revise/fail behavior.
- [ ] Context preparation or validation policy.
- [ ] Token accounting, budget calculation, or compaction.
- [ ] Summary generation, summary persistence, or summary reuse.
- [ ] Conversation Context database schema or persistence adapter.
- [ ] Tool-result summarization or changes to Tool execution.
- [ ] Changes to canonical conversation history or public HTTP/SSE behavior.
- [ ] Scheduler/Manager lifecycle or sleep/wake changes.

These belong to later bounded slices.

## 5. Acceptance criteria

P8.4.2 is complete only when:

1. The source snapshot is built from the authoritative execution-time canonical conversation read.
2. Canonical DB message IDs and agreed fingerprints/dependency revisions are preserved.
3. Persisted Tool protocol and transient active-turn Tool additions remain distinguishable.
4. The snapshot is carried separately from model-visible structured messages.
5. Scheduler preserves it opaquely and Manager forwards it with the existing conversation ID.
6. Native `model_turn` state pins it for the complete logical turn and all Tool continuations.
7. Retry/edit/regenerate/branch paths receive a fresh, correct snapshot.
8. Focused tests cover construction, transport, validation, and continuation behavior.
9. No Context event, route gate, compaction policy, summary behavior, or inference behavior is activated.

## 6. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated API, Scheduler, Manager, Worker, or IPC behavior.
- Do not assume a current code path is correct without tracing it.
- Do not run tests, builds, model loads, inference, benchmarks, GPU queries, or hardware checks unless explicitly authorized by the user.
- After each task group, report changed files, completed checklist items, unresolved decisions, and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 7. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. The task list and this section are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Implement against `napolonia/betterVRAMd`, branch `vmm-sleep-wake`, and the corresponding `napolonia/llama.cpp` branch `bettervramd-vmm` when native changes are required.
- Use GitHub repository tools to inspect files, make edits, and commit implementation changes. Do **not** use Desktop Commander or remote desktop access for this slice.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries, or hardware checks. The user will perform all build and test execution and report the results.
- Tests may be authored or updated as part of implementation. Record the exact commands the user should run, but do not execute them.
- Keep commits scoped to the task group and repository being changed. Record each commit SHA and its purpose below or in the relevant task-group checkpoint.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group and checkpoint, including any partially completed checklist items.
2. The exact files/functions changed and the relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions, and any discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply that unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.

A new ChatGPT session should read this slice document first, then inspect the current GitHub branch state and the referenced architecture/P8.3.3 decisions before continuing. It must resume from the recorded checkpoint, use GitHub tools for implementation, avoid Desktop Commander, and leave all test/build execution to the user. Do not restart completed task groups or assume unverified local state.

## 8. Completion record

| Item | Result |
|---|---|
| Implementation commits | Pending |
| Focused test commits/results | Pending |
| Runtime/build validation | Pending user-authorized run |
| Review outcome | Pending |
| Follow-up slice | Native Context stage event emission and route-gate integration, subject to P8.4.2 findings |
