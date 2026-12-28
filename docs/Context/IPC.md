# Private llama.cpp worker IPC protocol

**Protocol:** v1  
**Transport:** inherited AF_UNIX stream socketpairs  
**Scope:** managed betterVRAMd worker only

## Purpose and boundaries

betterVRAMd starts and exclusively owns its custom llama.cpp worker. The worker remains a separate process so model, context, and CUDA VMM allocations retain one clear owner.

The private IPC protocol carries inference, lifecycle, readiness, and cancellation operations. It does not require a TCP listener or HTTP connection in managed worker mode.

This protocol is separate from the optional public betterVRAMd application HTTP API. The public API delegates operations to VRAMDManager.

## Transport and framing

WorkerProcess creates two connected AF_UNIX SOCK_STREAM socketpairs:

1. **Command channel:** request/response messages and correlated streaming events.
2. **Cancellation channel:** fixed-width request-ID cancellation signals.

The child descriptors are passed with Popen(pass_fds=...) and the environment variables VRAMD_CONTROL_FD and VRAMD_CANCEL_FD. The parent retains the other descriptors.

Command-channel framing:

- Each message is one UTF-8 JSON object preceded by a four-byte unsigned big-endian payload length.
- The header is not included in the length.
- Maximum payload is 32 MiB. Zero-length and oversized frames are rejected.
- Reads and writes must handle partial stream operations and EINTR.
- Multiple commands may be outstanding concurrently. Each request and its events/response are correlated by a monotonically increasing positive integer ID.
- Python's client tracks independent pending requests and has a dedicated reader thread. The native reader dispatches ordinary commands independently; writes are serialized so frames cannot interleave.
- A command's completion releases only that request. It does not reserve or release the channel for other requests.

Cancellation-channel framing:

- Each cancellation signal is one unsigned 64-bit big-endian request ID.
- The cancellation channel carries no command payloads or responses.
- The worker compares the ID with the active completion, chat-completion, or logical model-turn request. A stale cancellation cannot affect a later request.

## Message envelopes

Worker startup event:

~~~json
{"version":1,"type":"ready","status":"awake"}
~~~

Request:

~~~json
{"version":1,"id":1,"command":"chat_completion","payload":{"messages":[{"role":"user","content":"Hello"}],"stream":true}}
~~~

Streaming chunk event:

~~~json
{"version":1,"id":1,"event":"chunk","data":"Hello"}
~~~

Successful terminal response:

~~~json
{"version":1,"id":1,"ok":true,"result":{"streamed":true}}
~~~

Failed response:

~~~json
{"version":1,"id":1,"ok":false,"error":{"code":"sleep_failed","message":"The model could not be put to sleep."}}
~~~

The version must be the integer 1, not a boolean or string. Response IDs must match the outstanding request. Unknown versions, malformed JSON, invalid envelopes, truncated frames, invalid event fields, or mismatched IDs are protocol failures.

## Commands

| Command | Purpose |
| --- | --- |
| apply_template | Apply the model chat template. |
| tokenize | Tokenize the supplied prompt/content. |
| props | Return cached model and chat-template properties, including reasoning-channel and thinking-toggle capabilities; safe while the worker sleeps. |
| completion | Plain completion; supports stream=true. |
| chat_completion | Structured chat completion; supports stream=true for text-only content. |
| summary | Dedicated non-streaming summary of exactly one text message. Used for eligible per-message and transient Tool-result summaries; payload contains only message and success returns summary content plus native token/timing metrics. |
| model_turn | Worker-owned logical model turn, including sequential inference rounds and Tool-result waits. Emits correlated typed turn_event frames. |
| tool_result | Deliver a correlated Toolbox outcome to a pending logical model turn. |
| context_prepared | Return a prepared structured candidate and provenance, or a typed preparation failure, to a pending managed Context stage. |
| context_decision | Accept, revise, or fail the exact candidate revision at a pending managed Context validation gate. |
| sleep | Request manager-controlled SLEEP 2.0 in the worker. |
| wake | Restore retained model/context and report awake only after successful reconstruction. |
| shutdown | Acknowledge and begin orderly worker-loop termination. |

Only completion and chat_completion emit `chunk` stream events, and only when stream=true is explicitly requested. The `model_turn` command emits correlated `turn_event` frames for its logical-turn events, independent of the stream=true option. All events carry the originating request ID. The final ordinary response frame terminates that request. Other requests may continue concurrently on the same command channel.

The `model_turn` request emits `turn_event` frames for public turn events and private Context stage events. Context events are consumed only by the Worker-owned Context executor; they never enter the public API turn-event/Tool-call stream. The native dispatcher registers a matching pending Context operation before emitting each event. Reply commands are independent IPC requests and are correlated to the original model-turn request and exact stage/candidate.


## Managed Context stage gate

Persistent managed `model_turn` requests carry `conversation_id`, `context_source`, and `context_provenance` together. The three fields are an all-or-nothing contract. The native dispatcher validates and pins the canonical source snapshot for the lifetime of the logical turn. Legacy non-persistent `model_turn` requests may omit all three and bypass the Context gate. Ordinary HTTP routes and standalone `completion`/`chat_completion` requests are not gated.

Each managed inference stage follows this sequence:

1. Native creates a stage ID and increments `stage_sequence`; `candidate_revision` starts at zero.
2. Before invoking the chat route, native emits one private `context_prepare` event containing the conversation/source identity, structured candidate messages and aligned provenance, request instructions/configuration, and dependency envelope.
3. Python's Worker-owned Context executor handles the event off the IPC reader and replies with `context_prepared`. A `ready` reply supplies the prepared structured messages and provenance. A typed `fail` terminates the logical turn before route submission.
4. The native chat route performs its normal parsing, template rendering, media processing, tokenization and task construction. Immediately before task submission, it emits `context_validate` with measurements from the processed task.
5. Python replies with `context_decision`:
   - `accept`: the processed task is submitted. The reply may include `effective_output_token_limit`, a positive integer no greater than the measured/requested `output_token_limit`. Native applies it to the processed task's `n_predict` before task submission.
   - `revise`: the rejected task is not submitted. Native validates the replacement candidate, advances `candidate_revision` by exactly one, updates the structured messages, and invokes the same complete chat route again. The revised candidate is re-templated, reprocessed and re-tokenized; processed task/media state is not reused. The stage ID and sequence remain unchanged, and `context_prepare` is not repeated.
   - `fail`: native returns the typed logical-turn error without submitting the task.

A Tool-result continuation begins a new stage with a new stage ID and incremented `stage_sequence`, resets candidate revision to zero, retains the same pinned canonical source snapshot, and adds the ordered native assistant Tool-call and Tool-result messages with their provenance. This repeats for every Tool continuation.

In managed mode, the Worker-owned policy budgets each processed stage using native `model_position_count`, effective per-slot capacity, the stage's positive requested output-token limit, and the configured safety margin. It first preserves the complete candidate and reduces the effective output-token limit when the prompt fits with at least one generation position after the safety margin. Native applies that accepted limit to the actual task's `n_predict` before submission. Only when the prompt itself leaves no safe generation position does Context compact history. When Strategy 3 is active and its aggregate is over budget, Context first removes exactly the oldest aggregate entry and requests a fresh native measurement. This aggregate reduction is not filtered by `protect_recent`. Once the aggregate is exhausted, ordinary trimming removes one oldest eligible historical message (or its summary representation) per revision and lets native rerun the full route. Persisted Tool protocol components owned by a removed historical assistant message are removed with that message. Request instructions, the current user message, and all active-turn additions remain protected.

Compaction and Tool-result summary substitution change only the inference candidate; they do not edit canonical conversation records. After eligible historical context has been reduced, Context may summarise a completed active-turn Tool result only when its originating Tool's effective `summary_enabled` preference is true. The summary is generated from the pinned original result, with its source identity bound to the original call arguments, and kept only in the active Context session, and substituted for the model-facing result in the current inference candidate. It is never persisted, exposed as a saved Summary Catalog record, looked up, reused across turns, or included in historical aggregation. If the original result fits, it is sent unchanged. If the preference is disabled or generation fails, the original result remains. If the protected current request and active Tool exchange still exceed the usable budget after this optional reduction, the Worker returns `context_budget_exceeded` before task submission. This is not a reason to discard active Tool protocol.

### Context event correlation

Every Context event and reply is correlated by the complete tuple:

- `model_turn_request_id`: the outer IPC request ID of the original `model_turn`.
- `turn_id`: the logical assistant turn.
- `stage_id`: the native-generated inference-stage identity.
- `stage_sequence`: the positive stage order within the logical turn.
- `candidate_revision`: the exact structured candidate revision being prepared or validated.

The reply command's own outer IPC request ID is independent and acknowledges only that reply command. It does not replace `model_turn_request_id`. The ordinary public event `sequence` remains distinct from `stage_sequence`.

### Native validation measurements

`context_validate` reports measurements after native request processing and before task submission:

| Field | Meaning |
| --- | --- |
| `server_token_count` | Processed server token-list size (`task.tokens.size()`); may include multimodal placeholders. |
| `model_position_count` | Model positions after multimodal accounting (`task.tokens.pos_next()`). Keep distinct from token-list size. |
| `slot_context_capacity` | Effective per-slot context capacity (`meta->slot_n_ctx`). |
| `output_token_limit` | Requested/evaluated `n_predict` before the Context policy applies an effective cap; `-1` is the native unbounded sentinel, otherwise non-negative. |
| `modality` | `text` when no media files contribute, otherwise `multimodal`. |
| `mtmd_used` | Whether the route actually used the MTMD prompt-processing path. This can be true even for text-only input when an MTMD context is loaded. |
| `media_position_count` | `null` until the native path exposes a reliable media-only subtotal. Do not substitute total model positions. |

Context waits are separate from Tool-result waits. Cancellation, peer disconnect and Worker shutdown wake pending Context operations and release logical-turn stage/source state. No arbitrary Context IPC timeout is introduced. Context Management does not own model sleep/wake; Scheduler/Worker lifecycle ownership remains unchanged.

Image-bearing chat uses the non-streaming chat_completion path. Multimodal image streaming is not implemented. The public application API and browser choose the non-streaming route for image-bearing conversations.

## Cooperative cancellation

Cancellation is independent of the command channel:

1. WorkerIPCClient records the active request ID and command.
2. cancel_active() sends that ID over the cancellation socket.
3. The C++ worker control thread records the requested ID.
4. The active completion, chat-completion, or logical model-turn request's stop callback observes the matching ID.
5. The native server cancellation path stops the active inference at its normal cancellation checkpoint.
6. The command channel returns a correlated cancelled error; the worker process and loaded model remain available.

A disconnect from a public SSE client is translated into this cooperative cancellation request. The inference IPC command channel is not closed to interrupt generation.

## Failure and lifecycle rules

- The worker sends ready only after model/context startup, metadata preparation, and task-loop readiness.
- Sleep/wake operations execute inside the worker, which owns the model and VMM allocations.
- A valid remote operation error does not by itself corrupt the IPC channel; the manager applies lifecycle policy.
- On an inference request timeout, the client attempts cooperative cancellation and drains the correlated terminal response. If cancellation cannot be confirmed, the client closes its channels; the manager quarantines and stops the worker before releasing model mappings.
- Protocol/transport errors and unexpected EOF make the channel unusable. Do not retry another command on that channel.
- Graceful shutdown is handled by the native command-reader thread rather than queued behind an in-flight inference dispatcher. Closing the channels remains the fallback that makes the worker observe EOF and enter teardown.
- Process-group termination escalation remains the fallback if the worker does not exit.
- Never clear worker/model ownership until the worker process group has actually exited.

## Verification status

- Protocol v1, Python client, WorkerProcess integration, and C++ dispatcher are implemented.
- The custom CUDA llama-server build and a Qwen2.5-0.5B text inference/SLEEP/WAKE/shutdown smoke test passed at the recorded IPC verification milestone.
- That smoke test exercised structured chat formatting, tokenization, completion, sleep, same-process wake, another completion, another sleep, and graceful process-group shutdown. The worker PID was retained across sleep/wake; GPU memory returned to 0 MiB after shutdown.
- Streaming and cancellation support were added after the original non-streaming IPC milestone. The latest SSE/API/browser feature slice has no recorded test pass; see betterVRAMd DEVELOPMENT_STATUS.md.
- The current image path uses non-streaming chat_completion. Do not claim image streaming support.
