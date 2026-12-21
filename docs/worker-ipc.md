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
| model_turn | Worker-owned logical model turn, including sequential inference rounds and Tool-result waits. Emits correlated typed turn_event frames. |
| tool_result | Deliver a correlated Toolbox outcome to a pending logical model turn. |
| context_prepared | Native reply parsing/correlation and Python submission implemented in P8.4.1. Requires a live native Context prepare gate; event emission is not connected yet. |
| context_decision | Native reply parsing/correlation and Python submission implemented in P8.4.1. Requires a live native Context validation gate; event emission is not connected yet. |
| sleep | Request manager-controlled SLEEP 2.0 in the worker. |
| wake | Restore retained model/context and report awake only after successful reconstruction. |
| shutdown | Acknowledge and begin orderly worker-loop termination. |

Only completion and chat_completion emit `chunk` stream events, and only when stream=true is explicitly requested. The `model_turn` command emits correlated `turn_event` frames for its logical-turn events, independent of the stream=true option. All events carry the originating request ID. The final ordinary response frame terminates that request. Other requests may continue concurrently on the same command channel.

The existing `model_turn` request currently emits `turn_event` frames for public turn events only. P8.4.1 adds Python-side recognition/routing for internal `context_prepare` and `context_validate` event types, the Worker-owned queue/executor boundary, and native `context_prepared`/`context_decision` reply-command parsing, correlation, and acknowledgements. The native model-turn dispatcher does not emit the Context events yet, and no route validation gate or Context policy is connected. Until a later slice connects those pieces, the new reply commands can only be accepted when a matching native Context operation has been registered. Context events must never enter the public API turn-event/Tool-call stream.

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
