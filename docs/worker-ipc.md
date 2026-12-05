# Private llama.cpp worker IPC protocol

**Status:** Protocol v1 is implemented and verified on WSL with the custom
CUDA llama.cpp worker. The full Python suite, CUDA build and a small-model
end-to-end inference/SLEEP/WAKE/shutdown smoke test passed.

## Purpose and boundaries

betterVRAMd starts and exclusively owns its custom llama.cpp worker. The worker
remains a separate process so model, context and CUDA VMM allocations retain a
single clear owner. Internal inference and SLEEP 2.0 / WAKE commands use this
private channel; they do not require a TCP listener or an HTTP connection.

This protocol is unrelated to the optional betterVRAMd application HTTP API.
That API remains an external application interface and delegates operations to
`VRAMDManager`.

## Transport and framing

- Create a connected `AF_UNIX`, `SOCK_STREAM` socketpair in the Python parent.
- Pass only the child descriptor to the worker using `Popen(pass_fds=...)` and
  a dedicated inherited-descriptor environment variable.
- The parent retains the other descriptor. No filesystem socket path, TCP port,
  listener, or endpoint-permission race is required.
- Each message is one UTF-8 JSON object preceded by a four-byte unsigned
  big-endian payload length. The header is not included in the length.
- Protocol v1 maximum payload is 32 MiB. Both peers must reject zero-length or
  oversized frames before allocating/reading the body.
- A stream may split headers and bodies across reads; both sides must use
  exact-length read/write loops and handle `EINTR`.
- Only one request may be outstanding on the command channel. Requests and
  responses are correlated by a monotonically increasing positive integer ID.
- The cancellation channel carries a fixed-width, unsigned 64-bit big-endian
  request ID. It never carries inference commands or responses. A cancellation
  for a request that has already completed cannot affect a later request.

## Message envelopes

Worker startup event:

```json
{"version":1,"type":"ready","status":"awake"}
```

Request:

```json
{"version":1,"id":1,"command":"completion","payload":{"prompt":"Hello","n_predict":64,"temperature":0.7,"top_p":0.95,"stream":false}}
```

Successful response:

```json
{"version":1,"id":1,"ok":true,"result":{"content":"Hello"}}
```

Failed response:

```json
{"version":1,"id":1,"ok":false,"error":{"code":"sleep_failed","message":"The model could not be put to sleep."}}
```

The `version` field is mandatory and must be the integer `1` (not a boolean or
string). A response ID must match the outstanding request. Unknown versions,
malformed JSON, invalid envelopes, truncated frames and mismatched IDs are
protocol failures; the client closes the channel and the manager must treat the
worker as uncertain and follow existing quarantine/full-unload safeguards.

## Commands in the initial scope

| Command | Payload | Result |
| --- | --- | --- |
| `apply_template` | Same JSON fields currently sent to `/apply-template` | Formatted prompt object |
| `tokenize` | Same JSON fields currently sent to `/tokenize` | Tokenization result object |
| `completion` | Same non-streaming JSON payload currently sent to `/completion` | Completion content and timing/token metadata |
| `sleep` | Empty object | `{"status":"sleeping"}` on success |
| `wake` | Empty object | `{"status":"awake"}` only after weights and context are ready |
| `shutdown` | Empty object | Acknowledgement before orderly worker-loop termination |

Protocol v1 supports non-streaming inference and cooperative cancellation.
The cancellation channel is independent of the single-flight command channel;
a matching request ID causes the worker's existing request stop callback to
fire. The llama.cpp response reader then posts its native high-priority cancel
task, allowing the inference loop to release the active slot at its normal
scheduler/decode checkpoint. Cancellation is acknowledged with a remote error
whose code is cancelled; the worker process and loaded model remain alive.
Closing either parent channel still signals worker shutdown. Streaming,
multiple outstanding commands and concurrent inference are not supported.

## Failure and lifecycle rules

- The worker sends the ready event only after the model and initial context are
  fully loaded, metadata is prepared, and the task queue has entered its running
  state. A process exit or EOF before that event is startup
  failure.
- Sleep/wake operations execute inside the worker, which owns the model and
  VMM allocations. Python only sends commands and validates responses.
- A remote operation error is a valid response and does not by itself corrupt
  the channel. The manager applies the existing sleep/wake failure policy.
- A request timeout makes the in-flight operation's final state uncertain. The
  Python client closes the channel; the manager must quarantine and stop the
  worker before releasing model mappings. Channel close is thread-safe and can
  interrupt a request blocked in another thread.
- Graceful shutdown never waits behind an in-flight inference command. If the
  single-flight channel is busy, the manager closes it so the worker observes
  EOF, aborts the active operation and enters normal teardown.
- Unexpected EOF on either channel, transport errors or protocol errors also
  make the worker unusable. Do not retry another command on the same channel.
- A cancellation message includes the active command request ID. The worker
  compares that ID against the dispatched completion, so a delayed cancellation
  cannot spill into a subsequent request.
- Closing the parent channel is a graceful-shutdown signal. The worker should
  stop accepting work, terminate the server task loop and release resources.
  Existing process-group escalation remains the fallback if it does not exit.

## Implementation status

- Python framed client and mock protocol tests: implemented; full suite passed
  (161 tests).
- WorkerProcess socketpair creation and inherited-FD setup: built and exercised.
- Custom llama.cpp worker IPC mode and C++ dispatcher: CUDA build passed for
  compute capability 6.1.
- LlamaCppBackend uses private IPC; standalone llama-server HTTP mode remains
  available outside betterVRAMd's private worker mode.
- End-to-end smoke test passed with Qwen2.5-0.5B-Instruct Q4_K_M: structured
  chat template, tokenization, completion, SLEEP 2.0, same-process WAKE,
  completion after wake, second SLEEP and graceful process-group shutdown.
- Worker log confirmed pageable-RAM backups for CUDA VMM weights and VMM unmap
  operations during both sleep transitions. GPU memory returned to 0 MiB after
  worker shutdown.

- Dedicated request-ID cancellation channel added in llama.cpp commit
  8e4ab7147. The CUDA llama-server target compiled successfully after the
  change. Live inference cancellation and worker-reuse acceptance remain
  gated; no model was launched for this implementation step.
