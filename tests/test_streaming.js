"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");
const { consumeSSE, fromResponse, normalize, malformedResponse } = require("../vramd/web/streaming.js");

function responseFromChunks(chunks, status = 200) {
  const encoder = new TextEncoder();
  const body = new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(body, {
    status,
    headers: { "Content-Type": "text/event-stream" },
  });
}

async function testIncrementalSSEParsingAcrossArbitraryChunks() {
  const wire = [
    'data: {"id":"one","choices":[{"delta":{"role":"assistant"}}]}\r\n\r\n',
    'data: {"id":"one","choices":[{"delta":{"content":"Hello "}}]}\n\n',
    'data: {"id":"one","choices":[{"delta":{"content":"world"},"finish_reason":"stop"}]}\n\n',
    "data: [DONE]\n\n",
  ].join("");
  const chunks = [];
  for (let index = 0; index < wire.length; index += 7) {
    chunks.push(wire.slice(index, index + 7));
  }
  const tokens = [];
  await consumeSSE(responseFromChunks(chunks), (token) => tokens.push(token));
  assert.deepEqual(tokens, ["Hello ", "world"]);
}

async function testSSEErrorEventIsRaised() {
  const response = responseFromChunks([
    'data: {"error":{"message":"generation failed","request_id":"stream-trace"}}\n\n',
    "data: [DONE]\n\n",
  ]);
  await assert.rejects(
    consumeSSE(response, () => {}),
    (error) => error.message === "generation failed" && error.requestId === "stream-trace",
  );
}

async function testMissingDoneMarkerIsRejected() {
  const response = responseFromChunks([
    'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n',
  ]);
  await assert.rejects(
    consumeSSE(response, () => {}),
    (error) => error.code === "stream_interrupted",
  );
}

async function testHTTPErrorUsesAPIErrorEnvelope() {
  const response = new Response(
    JSON.stringify({ error: { message: "queue is busy" } }),
    { status: 409, headers: { "Content-Type": "application/json" } },
  );
  await assert.rejects(consumeSSE(response, () => {}), /queue is busy/);
}

test("SSE parser handles chunking, error events, missing DONE, and HTTP errors", async () => {
  await testIncrementalSSEParsingAcrossArbitraryChunks();
  await testSSEErrorEventIsRaised();
  await testMissingDoneMarkerIsRejected();
  await testHTTPErrorUsesAPIErrorEnvelope();
});



test("consumeSSE reports scheduler admission before generation starts", async () => {
  const response = responseFromChunks([
    'data: {"object":"bettervramd.request","type":"submitted","request_id":"91"}\n\n',
    'data: {"object":"bettervramd.request","type":"started","request_id":"91"}\n\n',
    'data: {"choices":[{"delta":{"content":"answer"}}]}\n\n',
    "data: [DONE]\n\n",
  ]);
  const submitted = [];
  const events = [];
  const tokens = [];
  await consumeSSE(
    response,
    (token) => tokens.push(token),
    (name, value) => events.push([name, value]),
    (requestId) => submitted.push(requestId),
  );
  assert.deepEqual(submitted, ["91"]);
  assert.deepEqual(events, [["request_started", "91"], ["content", "answer"]]);
  assert.deepEqual(tokens, ["answer"]);
});

test("consumeSSE forwards live Tool activity lifecycle events", async () => {
  const activity = {
    activity_id: "104:call-1",
    tool_call_id: "call-1",
    request_id: "104",
    name: "Echo",
    status: "running",
  };
  const completed = {...activity, status: "completed", result: {message: "hello"}};
  const response = responseFromChunks([
    'data: ' + JSON.stringify({
      object: "bettervramd.request", type: "tool_activity", activity,
    }) + "\n\n",
    'data: ' + JSON.stringify({
      object: "bettervramd.request", type: "tool_activity", activity: completed,
    }) + "\n\n",
    "data: [DONE]\n\n",
  ]);
  const events = [];
  await consumeSSE(response, () => {}, (name, value) => events.push([name, value]));
  assert.deepEqual(events, [
    ["tool_activity", activity],
    ["tool_activity", completed],
  ]);
});

test("consumeSSE forwards request lifecycle progress events", async () => {
  const response = responseFromChunks([
    'data: {"object":"bettervramd.request","type":"submitted","request_id":"92"}\n\n',
    'data: {"object":"bettervramd.request","type":"started","request_id":"92"}\n\n',
    'data: {"object":"bettervramd.request","type":"progress","request_id":"92","stage":"waking_model","message":"Waking retained worker."}\n\n',
    'data: {"choices":[{"delta":{"content":"answer"}}]}\n\n',
    "data: [DONE]\n\n",
  ]);
  const events = [];
  await consumeSSE(
    response,
    () => {},
    (name, value) => events.push([name, value]),
  );
  assert.deepEqual(events, [
    ["request_started", "92"],
    ["progress", {
      stage: "waking_model",
      message: "Waking retained worker.",
    }],
    ["content", "answer"],
  ]);
});


test("consumeSSE preserves validated elapsed completion time", async () => {
  const response = new Response([
    'data: {"choices":[{"delta":{"content":"answer"}}]}\n\n',
    'data: {"choices":[],"usage":{"completion_tokens":2},"timings":{"predicted_per_second":2.5},"elapsed_seconds":1.25}\n\n',
    'data: [DONE]\n\n',
  ].join(""));
  const result = await consumeSSE(response, () => {});
  assert.equal(result.elapsed_seconds, 1.25);
});

test("consumeSSE cancels the reader as soon as DONE arrives", async () => {
  let cancelled = false;
  const encoder = new TextEncoder();
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode("data: [DONE]\n\n"));
    },
    cancel() {
      cancelled = true;
    },
  });
  const response = new Response(body, {
    status: 200,
    headers: {"Content-Type": "text/event-stream"},
  });

  const completion = await consumeSSE(response, () => {});
  assert.equal(completion, null);
  assert.equal(cancelled, true);
});

test("consumeSSE preserves CRLF pairs split across stream chunks", async () => {
  const first = 'data: {"choices":[{"delta":{"content":"split"}}]}\r';
  const second = '\n\r';
  const third = '\ndata: [DONE]\r\n\r';
  const tokens = [];
  await consumeSSE(responseFromChunks([first, second, third]), token => tokens.push(token));
  assert.deepEqual(tokens, ["split"]);
});

test("consumeSSE accepts CR-only separators across arbitrary stream chunks", async () => {
  const wire = [
    'data: {"choices":[{"delta":{"content":"first"}}]}\r\r',
    'data: {"choices":[{"delta":{"content":"second"}}]}\r\r',
    "data: [DONE]\r\r",
  ].join("");
  const chunks = [];
  for (let index = 0; index < wire.length; index += 5) {
    chunks.push(wire.slice(index, index + 5));
  }
  const tokens = [];
  await consumeSSE(responseFromChunks(chunks), token => tokens.push(token));
  assert.deepEqual(tokens, ["first", "second"]);
});

test("consumeSSE accepts CR-only separators without a readable stream", async () => {
  const body = [
    'data: {"choices":[{"delta":{"content":"fallback"}}]}\r\r',
    "data: [DONE]\r\r",
  ].join("");
  const response = { ok: true, body: null, text: async () => body };
  const tokens = [];
  await consumeSSE(response, token => tokens.push(token));
  assert.deepEqual(tokens, ["fallback"]);
});




test("shared API error formatter classifies HTTP, network, timeout, and malformed responses", () => {
  const conflict = fromResponse(409, {
    error: { code: "conflict", message: "worker is retained" },
  });
  assert.equal(conflict.code, "conflict");
  assert.equal(conflict.message, "worker is retained");
  assert.match(conflict.recovery, /current status/);

  const correlated = fromResponse(500, {
    error: {
      code: "internal_error",
      message: "Internal server error",
      request_id: "trace-123",
    },
  });
  assert.equal(correlated.requestId, "trace-123");

  const savedTurn = fromResponse(409, {
    error: {
      code: "conversation_submission_failed",
      message: "The user message was saved, but inference could not be queued.",
    },
  });
  assert.equal(savedTurn.code, "conversation_submission_failed");
  assert.match(savedTurn.title, /message was saved/);
  assert.match(savedTurn.recovery, /same client message ID/);

  const unauthorized = fromResponse(401, {
    error: { code: "unauthorized", message: "Unauthorized" },
  });
  assert.equal(unauthorized.title, "The API rejected the access token.");

  const offline = normalize(new TypeError("Failed to fetch"));
  assert.equal(offline.code, "network_unavailable");
  assert.match(offline.recovery, /betterVRAMd is running/);

  const timeout = normalize(Object.assign(new Error("timed out"), { name: "TimeoutError" }));
  assert.equal(timeout.code, "request_timeout");

  for (const [code, title, recoveryPattern] of [
    ["context_overflow", "The prompt exceeds the available context window.", /Shorten the latest prompt/],
    ["configuration_persistence_failed", "Persistent settings could not be saved.", /configuration directory permissions/],
    ["library_listing_failed", "The Library could not be loaded.", /storage directory/],
    ["library_read_failed", "The Library document could not be read.", /integrity/],
    ["library_upload_failed", "The Library document could not be saved.", /file type/],
    ["library_delete_failed", "The Library document could not be deleted.", /storage permissions/],
  ]) {
    const error = fromResponse(500, {
      error: { code, message: "Safe server message" },
    });
    assert.equal(error.code, code);
    assert.equal(error.title, title);
    assert.match(error.recovery, recoveryPattern);
  }

  assert.equal(malformedResponse().code, "malformed_response");
  assert.equal(normalize(Object.assign(new Error("cancelled"), { name: "AbortError" })).name, "AbortError");
});

test("consumeSSE preserves the final incomplete-turn marker", async () => {
  const response = responseFromChunks([
    'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n',
    'data: {"choices":[{"delta":{"incomplete":true,"incomplete_reason":"no_final_answer"},"finish_reason":"length"}]}\n\n',
    'data: {"choices":[],"usage":{"prompt_tokens":8,"completion_tokens":12,"total_tokens":20}}\n\n',
    "data: [DONE]\n\n",
  ]);
  const completion = await consumeSSE(response, () => {});

  assert.equal(completion.choices[0].delta.incomplete, true);
  assert.equal(completion.choices[0].delta.incomplete_reason, "no_final_answer");
  assert.equal(completion.choices[0].finish_reason, "length");
  assert.equal(completion.usage.completion_tokens, 12);
});


test("consumeSSE preserves separate reasoning and answer deltas", async () => {
  const events = [];
  const tokens = [];
  const body = [
    'data: {"choices":[{"delta":{"role":"assistant"}}]}',
    'data: {"choices":[{"delta":{"reasoning_content":"think "}}]}',
    'data: {"choices":[{"delta":{"reasoning_content":"through"}}]}',
    'data: {"choices":[{"delta":{"content":"answer"}}]}',
    'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
    'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":4,"total_tokens":14},"timings":{"predicted_per_second":25.5}}',
    'data: [DONE]',
    '',
  ].join("\n\n");
  const response = new Response(body, {
    status: 200,
    headers: {"Content-Type": "text/event-stream"},
  });

  const completion = await consumeSSE(response, token => tokens.push(token), (channel, text) => {
    events.push({channel, text});
  });

  assert.equal(completion.choices[0].finish_reason, "stop");
  assert.equal(completion.usage.completion_tokens, 4);
  assert.equal(completion.timings.predicted_per_second, 25.5);
  assert.deepEqual(tokens, ["answer"]);
  assert.deepEqual(events, [
    {channel: "thinking", text: "think "},
    {channel: "thinking", text: "through"},
    {channel: "content", text: "answer"},
  ]);
});


test("consumeSSE reports when a request has been accepted by the scheduler", async () => {
  const submitted = [];
  const events = [];
  const response = responseFromChunks([
    'data: {"object":"bettervramd.request","type":"submitted","request_id":"73"}\n\n',
    'data: {"object":"bettervramd.request","type":"started","request_id":"73"}\n\n',
    'data: {"choices":[{"delta":{"content":"answer"}}]}\n\n',
    'data: {"choices":[],"usage":{"prompt_tokens":2,"completion_tokens":1,"total_tokens":3}}\n\n',
    "data: [DONE]\n\n",
  ]);

  const completion = await consumeSSE(
    response,
    () => {},
    (channel, requestId) => events.push([channel, requestId]),
    (requestId) => submitted.push(requestId),
  );

  assert.deepEqual(submitted, ["73"]);
  assert.deepEqual(events, [
    ["request_started", "73"],
    ["content", "answer"],
  ]);
  assert.equal(completion.choices[0].delta.content, "answer");
  assert.equal(completion.usage.total_tokens, 3);
});


test("consumeSSE forwards elapsed time on live progress events", async () => {
  const events = [];
  const response = responseFromChunks([
    'data: {"object":"bettervramd.request","type":"progress","stage":"summary_model_generation","message":"Generating summary.","elapsed_seconds":2.5}\n\n',
    "data: [DONE]\n\n",
  ]);
  await consumeSSE(
    response,
    () => {},
    (name, value) => events.push([name, value]),
  );
  assert.deepEqual(events, [[
    "progress",
    {
      stage: "summary_model_generation",
      message: "Generating summary.",
      elapsed_seconds: 2.5,
    },
  ]]);
});
