"use strict";

(function () {
  const ERROR_GUIDANCE = {
    manager_status_failed: ["Application status is unavailable.", "Refresh the dashboard and check whether the manager is still running."],
    resource_monitoring_failed: ["Resource monitoring failed.", "Check system/GPU monitor availability and review the application logs."],
    resource_budget_calculation_failed: ["Resource budget could not be calculated.", "Refresh resource measurements and verify the configured RAM/VRAM reserves."],
    scheduler_status_failed: ["Scheduler status is unavailable.", "Refresh the queue view and check scheduler/worker health."],
    queue_worker_execution_failed: ["Queue worker execution failed.", "Check the application logs and worker/manager health; the worker will retry after a short cooldown."],
    request_cancelled: ["Request cancelled.", "Submit a new request when you are ready; partial output may be retained in request history."],
    inference_failed: ["Inference failed.", "Check model and worker status, resource availability, and application logs before retrying."],
    context_overflow: ["The prompt exceeds the available context window.", "Shorten the latest prompt or reduce attached content, or adjust the context and max-token settings."],
    model_discovery_failed: ["Model discovery failed.", "Check that the selected directory exists and is readable, then retry."],
    model_registration_failed: ["Model registration failed.", "Check the model and projector paths, file permissions, and model metadata."],
    model_lookup_failed: ["Model lookup failed.", "Refresh the model list and verify that the model is still registered."],
    model_listing_failed: ["Model list is unavailable.", "Refresh the Models view and check the application logs."],
    request_history_failed: ["Request history is unavailable.", "Refresh the request history and check scheduler/manager health."],
    request_lookup_failed: ["Request details are unavailable.", "Refresh request history and verify that the request still exists."],
    configuration_read_failed: ["Configuration could not be read.", "Check manager health and the application logs."],
    model_inspection_failed: ["Model inspection failed.", "Verify the registered model file is accessible and check the application logs."],
    resource_estimation_failed: ["Resource estimation failed.", "Verify the model metadata and refresh GPU/system resource information."],
    model_load_failed: ["Model loading failed.", "Check available RAM/VRAM, model paths, worker status, and the application logs before retrying."],
    model_unload_failed: ["Model unload failed.", "Check worker and retained-mapping status before retrying; avoid forcing a second unload."],
    model_unregistration_failed: ["Model unregistration failed.", "Check whether a worker or retained mapping still references this model."],
    default_model_update_failed: ["Default model update failed.", "Refresh the registered model list and select an available model."],
    default_model_lookup_failed: ["Default model could not be determined.", "Refresh the Models view, verify a default model is selected, and check the application logs."],
    request_submission_failed: ["Request could not be queued.", "Check that the model is registered and the scheduler is running."],
    conversation_submission_failed: ["The message was saved, but inference was not queued.", "Retry using the same client message ID so the saved turn is reused instead of duplicated."],
    request_cancellation_failed: ["Request cancellation failed.", "Refresh request status; the request may already have completed or stopped."],
    request_retry_failed: ["Request retry failed.", "Check the original request status and model availability before retrying."],
    projector_update_failed: ["Projector association update failed.", "Check the projector file and ensure no active or retained worker prevents editing."],
    configuration_update_failed: ["Configuration update failed.", "Review the setting values and current manager state, then retry."],
    configuration_persistence_failed: ["Persistent settings could not be saved.", "Check the user configuration directory permissions and available disk space, then retry."],
    library_listing_failed: ["The Library could not be loaded.", "Refresh the Library and check that its storage directory and metadata database are accessible."],
    library_read_failed: ["The Library document could not be read.", "Check the document's integrity and local storage permissions, then retry."],
    library_upload_failed: ["The Library document could not be saved.", "Check the file type, size limit, available disk space, and Library directory permissions."],
    library_delete_failed: ["The Library document could not be deleted.", "Check the Library storage permissions and refresh the document list."],
    invalid_request: ["Check the submitted values and try again.", "Review the highlighted fields or request parameters."],
    unauthorized: ["The API rejected the access token.", "Check the API token in Settings and try again."],
    forbidden: ["The API does not permit this operation.", "Check the configured API permissions."],
    not_found: ["The requested resource could not be found.", "Refresh the view and check that the model or request still exists."],
    method_not_allowed: ["This operation is not supported by the API endpoint.", "Refresh the application; if it persists, check the client/API versions."],
    conflict: ["The operation conflicts with the current model or worker state.", "Check the current status and retry when the conflicting operation has finished."],
    not_implemented: ["This operation is not supported yet.", "Use an available operation or update betterVRAMd when support is released."],
    internal_error: ["The API encountered an internal error.", "Check the application logs for details, then retry."],
    network_unavailable: ["The betterVRAMd API could not be reached.", "Check that betterVRAMd is running and that this page is still connected to it."],
    request_timeout: ["The request took too long to complete.", "Check the application status and retry; a long-running operation may still be active."],
    malformed_response: ["The API returned a response the application could not read.", "Refresh the page and check the application logs if this continues."],
    stream_interrupted: ["The response stream ended unexpectedly.", "Check worker and API status before retrying the request."],
    api_error: ["The API request failed.", "Check the application status and logs, then retry."]
  };

  function makeError(code, message, status, requestId) {
    const guidance = ERROR_GUIDANCE[code] || ERROR_GUIDANCE.api_error;
    const error = new Error(message || guidance[0]);
    error.code = code in ERROR_GUIDANCE ? code : "api_error";
    error.title = guidance[0];
    error.recovery = guidance[1];
    if (Number.isInteger(status)) error.status = status;
    if (typeof requestId === "string" && requestId) error.requestId = requestId;
    return error;
  }

  function fromResponse(status, payload) {
    const apiError = payload && payload.error && typeof payload.error === "object"
      ? payload.error : {};
    const code = typeof apiError.code === "string" ? apiError.code : "api_error";
    return makeError(code, apiError.message || ("HTTP " + status), status, apiError.request_id);
  }

  function normalize(error) {
    if (error && error.name === "AbortError") return error;
    if (error && error.name === "TimeoutError") {
      return makeError("request_timeout");
    }
    if (error && error.code && error.recovery) return error;
    if (error instanceof TypeError) {
      return makeError("network_unavailable");
    }
    return makeError("api_error", error && error.message ? error.message : String(error));
  }

  function malformedResponse() {
    return makeError("malformed_response");
  }

  function normalizeLineEndings(value, final = false) {
    const normalized = value.replace(/\r\n/g, "\n");
    return final ? normalized.replace(/\r/g, "\n") : normalized.replace(/\r(?!$)/g, "\n");
  }

  async function consumeSSE(response, onToken, onEvent, onSubmitted) {
    if (!response || !response.ok) {
      let payload = {};
      try { payload = await response.json(); } catch {}
      throw fromResponse(response?.status || 0, payload);
    }
    if (typeof onToken !== "function") {
      throw new TypeError("onToken must be a function.");
    }

    let completed = false;
    let lastPayload = null;
    let lastChoicePayload = null;
    let usagePayload = null;
    const accumulatedChoiceMetadata = {};
    const accumulatedDeltaMetadata = {};
    const accumulatedMessageMetadata = {};
    const choiceMetadataKeys = [
      "tool_results", "tool_rounds", "tool_loop_status",
      "incomplete", "incomplete_reason", "finish_reason",
    ];
    const nestedMetadataKeys = [
      "tool_results", "tool_rounds", "tool_loop_status",
      "incomplete", "incomplete_reason",
    ];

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
      catch { throw malformedResponse(); }
      if (payload?.error) {
        throw fromResponse(200, payload);
      }
      if (
        payload?.object === "bettervramd.request"
        && payload?.type === "submitted"
      ) {
        if (typeof onSubmitted === "function") onSubmitted(payload.request_id);
        return;
      }
      if (
        payload?.object === "bettervramd.request"
        && payload?.type === "started"
      ) {
        if (typeof onEvent === "function") {
          onEvent("request_started", payload.request_id);
        }
        return;
      }
      if (
        payload?.object === "bettervramd.request"
        && payload?.type === "progress"
      ) {
        if (typeof onEvent === "function") {
          onEvent("progress", {
            stage: typeof payload.stage === "string" ? payload.stage : "",
            message: typeof payload.message === "string" ? payload.message : "",
          });
        }
        return;
      }
      lastPayload = payload;
      if (Array.isArray(payload?.choices) && payload.choices.length > 0) {
        lastChoicePayload = payload;
        const choice = payload.choices[0];
        for (const key of choiceMetadataKeys) {
          if (Object.prototype.hasOwnProperty.call(choice, key)) {
            accumulatedChoiceMetadata[key] = choice[key];
          }
        }
        for (const key of nestedMetadataKeys) {
          if (Object.prototype.hasOwnProperty.call(choice?.delta || {}, key)) {
            accumulatedDeltaMetadata[key] = choice.delta[key];
          }
          if (Object.prototype.hasOwnProperty.call(choice?.message || {}, key)) {
            accumulatedMessageMetadata[key] = choice.message[key];
          }
        }
      }
      if (payload?.usage && typeof payload.usage === "object") {
        usagePayload = payload;
      }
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
      const normalized = normalizeLineEndings(body, true);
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
          buffer = normalizeLineEndings(buffer, done);
          let boundary;
          while ((boundary = buffer.indexOf("\n\n")) !== -1) {
            const eventText = buffer.slice(0, boundary);
            buffer = buffer.slice(boundary + 2);
            if (!completed && eventText.trim()) dispatch(eventText);
          }
          if (completed) {
            try { await reader.cancel(); } catch {}
            break;
          }
          if (done) break;
        }
        if (!completed && buffer.trim()) dispatch(buffer);
      } catch (error) {
        try { await reader.cancel(); } catch {}
        throw normalize(error);
      }
    }

    if (!completed) {
      throw makeError("stream_interrupted");
    }
    if (lastChoicePayload) {
      const latestChoice = lastChoicePayload.choices[0];
      const mergedChoice = {
        ...latestChoice,
        ...accumulatedChoiceMetadata,
      };
      if (Object.keys(accumulatedDeltaMetadata).length > 0) {
        mergedChoice.delta = {
          ...(latestChoice.delta || {}),
          ...accumulatedDeltaMetadata,
        };
      }
      if (Object.keys(accumulatedMessageMetadata).length > 0) {
        mergedChoice.message = {
          ...(latestChoice.message || {}),
          ...accumulatedMessageMetadata,
        };
      }
      return {
        ...lastChoicePayload,
        choices: [mergedChoice, ...lastChoicePayload.choices.slice(1)],
        ...(usagePayload ? {usage: usagePayload.usage} : {}),
        ...(usagePayload?.timings ? {timings: usagePayload.timings} : {}),
        ...(typeof usagePayload?.elapsed_seconds === "number"
          && Number.isFinite(usagePayload.elapsed_seconds)
          && usagePayload.elapsed_seconds >= 0
          ? {elapsed_seconds: usagePayload.elapsed_seconds} : {}),
      };
    }
    return lastPayload;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { consumeSSE, fromResponse, normalize, malformedResponse, makeError };
  } else if (typeof window !== "undefined") {
    window.betterVRAMdConsumeSSE = consumeSSE;
    window.betterVRAMdErrors = { fromResponse, normalize, malformedResponse, makeError };
  }
})();
