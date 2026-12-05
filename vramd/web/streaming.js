"use strict";

(function () {
  async function consumeSSE(response, onToken, onEvent) {
    if (!response || !response.ok) {
      let payload = {};
      try { payload = await response.json(); } catch {}
      throw new Error(payload?.error?.message || ("HTTP " + (response?.status || "error")));
    }
    if (typeof onToken !== "function") {
      throw new TypeError("onToken must be a function.");
    }

    let completed = false;
    let lastPayload = null;

    function dispatch(eventText) {
      const data = eventText.split(/\r?\n/)
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).replace(/^ /, ""))
        .join("\n");
      if (!data) return;
      if (data === "[DONE]") {
        completed = true;
        return;
      }
      let payload;
      try { payload = JSON.parse(data); }
      catch { throw new Error("The API returned an invalid SSE event."); }
      if (payload?.error) {
        throw new Error(payload.error.message || "Streaming inference failed.");
      }
      lastPayload = payload;
      const choice = payload?.choices?.[0];
      const reasoning = choice?.delta?.reasoning_content;
      if (typeof reasoning === "string" && reasoning && typeof onEvent === "function") {
        onEvent("thinking", reasoning);
      }
      const token = choice?.delta?.content ?? choice?.text;
      if (typeof token === "string" && token) {
        onToken(token);
        if (typeof onEvent === "function") onEvent("content", token);
      }
    }

    if (!response.body || typeof response.body.getReader !== "function") {
      const body = await response.text();
      const normalized = body.replace(/\r\n/g, "\n");
      for (const eventText of normalized.split("\n\n")) {
        if (completed) break;
        if (eventText.trim()) dispatch(eventText);
      }
    } else {
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      try {
        while (true) {
          const { value, done } = await reader.read();
          buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
          buffer = buffer.replace(/\r\n/g, "\n");
          let boundary;
          while ((boundary = buffer.indexOf("\n\n")) !== -1) {
            const eventText = buffer.slice(0, boundary);
            buffer = buffer.slice(boundary + 2);
            if (!completed && eventText.trim()) dispatch(eventText);
          }
          if (done) break;
        }
        if (!completed && buffer.trim()) dispatch(buffer);
      } catch (error) {
        try { await reader.cancel(); } catch {}
        throw error;
      }
    }

    if (!completed) {
      throw new Error("The streaming response ended before the [DONE] marker.");
    }
    return lastPayload;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { consumeSSE };
  } else if (typeof window !== "undefined") {
    window.betterVRAMdConsumeSSE = consumeSSE;
  }
})();
