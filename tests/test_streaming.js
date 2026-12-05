"use strict";

const assert = require("node:assert/strict");
const { consumeSSE } = require("../vramd/web/streaming.js");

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
    'data: {"error":{"message":"generation failed"}}\n\n',
    "data: [DONE]\n\n",
  ]);
  await assert.rejects(consumeSSE(response, () => {}), /generation failed/);
}

async function testMissingDoneMarkerIsRejected() {
  const response = responseFromChunks([
    'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n',
  ]);
  await assert.rejects(
    consumeSSE(response, () => {}),
    /ended before the \[DONE\] marker/,
  );
}

async function testHTTPErrorUsesAPIErrorEnvelope() {
  const response = new Response(
    JSON.stringify({ error: { message: "queue is busy" } }),
    { status: 409, headers: { "Content-Type": "application/json" } },
  );
  await assert.rejects(consumeSSE(response, () => {}), /queue is busy/);
}

(async () => {
  await testIncrementalSSEParsingAcrossArbitraryChunks();
  await testSSEErrorEventIsRaised();
  await testMissingDoneMarkerIsRejected();
  await testHTTPErrorUsesAPIErrorEnvelope();
  process.stdout.write("Streaming parser mock tests passed.\n");
})().catch((error) => {
  process.stderr.write(String(error.stack || error) + "\n");
  process.exitCode = 1;
});



test("consumeSSE preserves separate reasoning and answer deltas", async () => {
  const events = [];
  const tokens = [];
  const body = [
    'data: {"choices":[{"delta":{"role":"assistant"}}]}',
    'data: {"choices":[{"delta":{"reasoning_content":"think "}}]}',
    'data: {"choices":[{"delta":{"reasoning_content":"through"}}]}',
    'data: {"choices":[{"delta":{"content":"answer"}}]}',
    'data: [DONE]',
    '',
  ].join("\n\n");
  const response = new Response(body, {
    status: 200,
    headers: {"Content-Type": "text/event-stream"},
  });

  await consumeSSE(response, token => tokens.push(token), (channel, text) => {
    events.push({channel, text});
  });

  assert.deepEqual(tokens, ["answer"]);
  assert.deepEqual(events, [
    {channel: "thinking", text: "think "},
    {channel: "thinking", text: "through"},
    {channel: "content", text: "answer"},
  ]);
});
