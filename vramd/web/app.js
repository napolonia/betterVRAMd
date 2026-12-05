(() => {
  "use strict";

  let bearerToken = "";
  let chatHistory = [];
  let refreshInProgress = false;

  const byId = (id) => document.getElementById(id);
  const number = (value) => Number.isFinite(Number(value)) ? Number(value) : 0;
  const mb = (value) => {
    const n = number(value);
    return n >= 1024 ? (n / 1024).toFixed(2) + " GiB" : n.toFixed(0) + " MiB";
  };
  const percent = (used, total) => total > 0 ? Math.max(0, Math.min(100, used / total * 100)) : 0;

  function notice(message) {
    const node = byId("notice");
    node.textContent = message;
    node.hidden = !message;
  }

  async function api(path, options = {}) {
    const headers = { "Accept": "application/json", ...(options.headers || {}) };
    if (options.body !== undefined) headers["Content-Type"] = "application/json";
    if (bearerToken) headers.Authorization = "Bearer " + bearerToken;
    const response = await fetch(path, { ...options, headers });
    const text = await response.text();
    let payload = {};
    try { payload = text ? JSON.parse(text) : {}; }
    catch { throw new Error("The API returned an invalid response."); }
    if (!response.ok) {
      throw new Error(payload?.error?.message || ("HTTP " + response.status));
    }
    return payload;
  }

  function setConnection(online, label) {
    byId("connection-dot").className = "dot " + (online ? "online" : "offline");
    byId("connection-label").textContent = label;
  }

  function renderStatus(status) {
    byId("app-state").textContent = status.state || "unknown";
    byId("app-version").textContent = (status.application || "betterVRAMd") + " · " + (status.version || "");
    byId("active-model").textContent = status.active_model || "None";
    byId("model-state").textContent = status.model_state || (status.worker_running ? "Worker running" : "No model active");
    const scheduler = status.scheduler || {};
    byId("queue-count").textContent = number(scheduler.queued);
    byId("queue-detail").textContent = number(scheduler.running) + " running · " + number(scheduler.queued) + " queued";
  }

  function renderResources(snapshot) {
    const system = snapshot.system || {};
    const ramTotal = number(system.total_ram_mb);
    const ramUsed = number(system.used_ram_mb);
    const ramAvailable = number(system.available_ram_mb);
    const ramPercent = percent(ramUsed, ramTotal);
    byId("ram-meter").value = ramPercent;
    byId("ram-percent").textContent = ramPercent.toFixed(1) + "% used";
    byId("ram-used").textContent = mb(ramUsed) + " used";
    byId("ram-total").textContent = mb(ramTotal) + " total";
    byId("ram-available").textContent = "Available " + mb(ramAvailable);

    const gpu = snapshot.gpu;
    if (!gpu) {
      byId("vram-meter").value = 0;
      byId("vram-percent").textContent = "Unavailable";
      byId("vram-used").textContent = "—";
      byId("vram-total").textContent = "—";
      byId("gpu-name").textContent = "GPU monitoring is disabled or unavailable";
      return;
    }
    const total = number(gpu.total_vram_mb);
    const used = number(gpu.used_vram_mb);
    const usage = percent(used, total);
    byId("vram-meter").value = usage;
    byId("vram-percent").textContent = usage.toFixed(1) + "% used";
    byId("vram-used").textContent = mb(used) + " used";
    byId("vram-total").textContent = mb(total) + " total";
    byId("gpu-name").textContent = gpu.device_name || "GPU";
  }

  function addText(parent, tag, text, className) {
    const node = document.createElement(tag);
    node.textContent = text == null ? "" : String(text);
    if (className) node.className = className;
    parent.appendChild(node);
    return node;
  }

  function actionButton(label, action, name, extraClass = "secondary") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button small " + extraClass;
    button.textContent = label;
    button.dataset.action = action;
    button.dataset.name = name;
    return button;
  }

  function renderBudget(budget) {
    byId("ram-budget").textContent = "Safe allocation budget " + mb(budget.allocatable_ram_mb);
    byId("vram-budget").textContent = budget.gpu_allowed
      ? "Safe allocation budget " + mb(budget.allocatable_vram_mb)
      : "Safe GPU allocation unavailable";
  }

  function renderModels(models) {
    const body = byId("models-body");
    const picker = byId("chat-model");
    body.replaceChildren();
    const previous = picker.value;
    picker.replaceChildren(new Option("Use default model", ""));
    if (!models.length) {
      const row = body.insertRow();
      const cell = row.insertCell();
      cell.colSpan = 4;
      cell.className = "empty";
      cell.textContent = "No models registered yet.";
      return;
    }
    for (const model of models) {
      const name = model.name || "Unnamed model";
      const option = new Option(name, name);
      picker.add(option);
      const row = body.insertRow();
      const nameCell = row.insertCell();
      addText(nameCell, "span", name);
      addText(nameCell, "small", model.path || model.filename || "", "muted");
      const state = model.state || model.model_state || model.residency || "registered";
      addText(row.insertCell(), "span", state, "pill");
      addText(row.insertCell(), "span", model.is_default ? "Default" : "—", model.is_default ? "default-label" : "muted");
      const actions = addText(row.insertCell(), "div", "", "actions");
      if (!model.is_default) actions.appendChild(actionButton("Set default", "default", name));
      actions.appendChild(actionButton("Inspect", "inspect", name));
      actions.appendChild(actionButton("Estimate", "estimate", name));
      actions.appendChild(actionButton("Load / wake", "load", name, "primary"));
      actions.appendChild(actionButton("Unload", "unload", name));
      actions.appendChild(actionButton("Remove", "remove", name, "danger"));
    }
    if (models.some((item) => item.name === previous)) picker.value = previous;
  }

  function renderRequests(requests) {
    const list = byId("requests-list");
    list.replaceChildren();
    byId("queue-pill").textContent = requests.length + (requests.length === 1 ? " request" : " requests");
    if (!requests.length) {
      addText(list, "p", "No requests yet.", "empty");
      return;
    }
    for (const request of requests.slice().reverse()) {
      const item = addText(list, "div", "", "request-item");
      const info = addText(item, "div", "");
      addText(info, "strong", "#" + request.request_id + " · " + (request.model_name || "model"));
      addText(info, "small", String(request.status || "unknown") + (request.error ? " · " + request.error : ""));
      if (request.status === "queued") {
        item.appendChild(actionButton("Cancel", "cancel", String(request.request_id), "danger"));
      }
    }
  }

  function renderModelDetailsHeading(panel, eyebrow, name) {
    panel.replaceChildren();
    panel.hidden = false;
    const heading = addText(panel, "div", "", "section-heading");
    const title = addText(heading, "div", "");
    addText(title, "p", eyebrow, "eyebrow");
    addText(title, "h3", name);
    heading.appendChild(actionButton("Close", "close-details", ""));
    return panel;
  }

  function renderInspection(name, inspection) {
    const panel = renderModelDetailsHeading(byId("model-details"), "MODEL INSPECTION", name);
    const grid = addText(panel, "div", "", "estimate-grid");
    const quantization = Object.entries(inspection.quantization_types || {})
      .map(([type, count]) => type + " · " + count)
      .join(", ");
    const values = [
      ["Architecture", inspection.architecture || "Unknown"],
      ["Context length", inspection.context_length ?? "Unknown"],
      ["Parameters", inspection.parameter_count_billions == null ? "Unknown" : inspection.parameter_count_billions + " B"],
      ["Tensor count", inspection.tensor_count ?? "Unknown"],
      ["GGUF file size", inspection.size_bytes == null ? "Unknown" : mb(inspection.size_bytes / (1024 ** 2))],
      ["Tensor data", inspection.tensor_size_mb == null ? "Unknown" : mb(inspection.tensor_size_mb)],
      ["Quantization", quantization || "Unknown"],
      ["Projector", inspection.mmproj_compatibility || "No associated projector"],
    ];
    for (const [label, value] of values) {
      const item = addText(grid, "div", "", "estimate-item");
      addText(item, "small", label);
      addText(item, "strong", value);
    }
    if (inspection.mmproj_compatibility_reasons?.length) {
      const reasons = addText(panel, "ul", "", "estimate-warnings");
      for (const reason of inspection.mmproj_compatibility_reasons) addText(reasons, "li", reason);
    }
  }

  function renderEstimate(name, estimate) {
    const panel = renderModelDetailsHeading(byId("model-details"), "RESOURCE PREFLIGHT", name);
    const grid = addText(panel, "div", "", "estimate-grid");
    const values = [
      ["Placement", estimate.mode],
      ["GPU layers", estimate.gpu_layers + " / " + estimate.total_layers],
      ["Estimated RAM", mb(estimate.estimated_ram_mb)],
      ["Estimated VRAM", mb(estimate.estimated_vram_mb)],
      ["KV cache RAM", mb(estimate.estimated_kv_ram_mb)],
      ["KV cache VRAM", mb(estimate.estimated_kv_vram_mb)],
      ["Feasible", estimate.feasible ? "Yes" : "No"],
    ];
    for (const [label, value] of values) {
      const item = addText(grid, "div", "", "estimate-item");
      addText(item, "small", label);
      addText(item, "strong", value == null ? "—" : value);
    }
    if (estimate.warnings?.length) {
      const warnings = addText(panel, "ul", "", "estimate-warnings");
      for (const warning of estimate.warnings) addText(warnings, "li", warning);
    }
  }

  async function refresh() {
    if (refreshInProgress) return;
    refreshInProgress = true;
    try {
      const [status, resources, budget, models, queue, requests] = await Promise.all([
        api("/v1/status"),
        api("/v1/resources"),
        api("/v1/resource-budget"),
        api("/v1/models"),
        api("/v1/queue"),
        api("/v1/requests"),
      ]);
      renderStatus(status);
      renderResources(resources);
      renderBudget(budget);
      renderModels(models.data || []);
      renderRequests(requests.data || []);
      byId("queue-count").textContent = number(queue.queued);
      byId("queue-detail").textContent = number(queue.running) + " running · " + number(queue.queued) + " queued";
      byId("last-updated").textContent = "Updated " + new Date().toLocaleTimeString();
      setConnection(true, "API connected");
      notice("");
    } catch (error) {
      setConnection(false, "API unavailable");
      notice(error.message + (error.message === "Unauthorized" ? " · Enter the API bearer token above." : ""));
    } finally {
      refreshInProgress = false;
    }
  }

  function appendMessage(role, content) {
    const area = byId("chat-messages");
    const empty = area.querySelector(".chat-empty");
    if (empty) empty.remove();
    const node = addText(area, "div", "", "chat-message " + role);
    addText(node, "span", role === "user" ? "YOU" : "ASSISTANT", "role");
    addText(node, "div", content);
    area.scrollTop = area.scrollHeight;
  }

  byId("auth-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    bearerToken = byId("api-token").value.trim();
    await refresh();
  });

  byId("refresh-button").addEventListener("click", refresh);

  byId("register-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const path = byId("model-path").value.trim();
    const mmproj = byId("mmproj-path").value.trim();
    try {
      await api("/v1/models", {
        method: "POST",
        body: JSON.stringify({ path, ...(mmproj ? { mmproj_path: mmproj } : {}) }),
      });
      byId("model-path").value = "";
      byId("mmproj-path").value = "";
      notice("Model registered.");
      await refresh();
    } catch (error) { notice(error.message); }
  });

  byId("models-body").addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    const { action, name } = button.dataset;
    if (action === "close-details") {
      byId("model-details").hidden = true;
      return;
    }
    button.disabled = true;
    try {
      if (action === "inspect") {
        const inspection = await api("/v1/models/" + encodeURIComponent(name) + "/inspect");
        renderInspection(name, inspection);
      } else if (action === "estimate") {
        const estimate = await api("/v1/models/" + encodeURIComponent(name) + "/estimate");
        renderEstimate(name, estimate);
      } else if (action === "default") {
        await api("/v1/models/default", { method: "POST", body: JSON.stringify({ name }) });
      } else if (action === "load") {
        await api("/v1/models/load", { method: "POST", body: JSON.stringify({ name }) });
      } else if (action === "unload") {
        await api("/v1/models/unload", { method: "POST", body: JSON.stringify({ name }) });
      } else if (action === "remove") {
        if (!window.confirm("Unregister " + name + "?")) return;
        await api("/v1/models/" + encodeURIComponent(name), { method: "DELETE" });
      }
      await refresh();
    } catch (error) { notice(error.message); }
    finally { button.disabled = false; }
  });

  byId("model-details").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-action='close-details']");
    if (button) byId("model-details").hidden = true;
  });

  byId("requests-list").addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-action='cancel']");
    if (!button) return;
    button.disabled = true;
    try {
      await api("/v1/requests/" + encodeURIComponent(button.dataset.name) + "/cancel", {
        method: "POST",
      });
      await refresh();
    } catch (error) { notice(error.message); }
    finally { button.disabled = false; }
  });

  byId("chat-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = byId("chat-input");
    const message = input.value.trim();
    if (!message) return;
    const model = byId("chat-model").value;
    const pending = [...chatHistory, { role: "user", content: message }];
    appendMessage("user", message);
    input.value = "";
    byId("send-button").disabled = true;
    try {
      const payload = await api("/v1/chat/completions", {
        method: "POST",
        body: JSON.stringify({
          ...(model ? { model } : {}),
          messages: pending,
          max_tokens: 512,
        }),
      });
      const answer = payload.choices?.[0]?.message?.content;
      if (typeof answer !== "string") throw new Error("The API response did not contain an assistant message.");
      appendMessage("assistant", answer);
      chatHistory = [...pending, { role: "assistant", content: answer }];
      await refresh();
    } catch (error) {
      appendMessage("assistant", "Request failed: " + error.message);
      notice(error.message);
    } finally {
      byId("send-button").disabled = false;
      input.focus();
    }
  });

  byId("clear-chat").addEventListener("click", () => {
    chatHistory = [];
    byId("chat-messages").replaceChildren();
    addText(byId("chat-messages"), "div", "Conversation cleared.", "chat-empty");
  });

  refresh();
  window.setInterval(refresh, 5000);
})();
