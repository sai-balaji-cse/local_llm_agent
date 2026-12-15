/* ==========================================================================
   Module 1: AI Assistance
   ========================================================================== */

(function () {
  const STORAGE_KEY = "lumen_chat_history_v1";
  let messages = [];
  let isBusy = false;

  function loadSessionMessages() {
    try {
      const raw = sessionStorage.getItem(STORAGE_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      messages = Array.isArray(parsed) ? parsed : [];
    } catch {
      messages = [];
    }
  }

  function saveSessionMessages() {
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify(messages.slice(-40)));
    } catch {
      // Ignore storage quota errors
    }
  }

  async function executeConfirmedOperation(opData, conflictPolicy = "fail") {
    const op = opData.operation;
    if (op === "delete") {
      return window.Lumen.apiFetch("/api/files/delete", {
        method: "POST",
        body: JSON.stringify({ relative_path: opData.source_path, confirm: true }),
      });
    }
    if (op === "rename") {
      return window.Lumen.apiFetch("/api/files/rename", {
        method: "POST",
        body: JSON.stringify({ relative_path: opData.source_path, new_name: opData.new_name }),
      });
    }
    if (op === "move" || op === "copy") {
      return window.Lumen.apiFetch(`/api/files/${op}`, {
        method: "POST",
        body: JSON.stringify({
          source_path: opData.source_path,
          dest_dir_path: opData.dest_dir_path || "",
          conflict: conflictPolicy,
          confirm: conflictPolicy === "replace",
        }),
      });
    }
    throw new Error("Unsupported operation");
  }

  function renderActionCard(msg, msgIndex) {
    const action = msg.action_result;
    if (!action || !action.type) return "";
    const esc = window.Lumen.escapeHtml;

    if (action.type === "files" && action.data && Array.isArray(action.data.items)) {
      const items = action.data.items.slice(0, 12);
      if (!items.length) return "";
      const rows = items
        .map(
          (item) => `
          <div class="chat-file-row">
            <div class="chat-file-name">
              <i data-lucide="${item.is_dir ? "folder" : "file-text"}"></i>
              <span title="${esc(item.relative_path)}">${esc(item.name)}</span>
              <span class="muted-text">${esc(item.size_formatted)}</span>
            </div>
            <div class="row-actions">
              <button class="btn btn-ghost btn-xs" data-chat-open-file="${esc(item.relative_path)}">Open</button>
              <button class="btn btn-ghost btn-xs" data-chat-reveal-file="${esc(item.relative_path)}" title="Reveal in Explorer">Reveal</button>
            </div>
          </div>`
        )
        .join("");

      return `
        <div class="action-card">
          <div class="action-card-header">
            <span>Matching Items (${action.data.count ?? items.length})</span>
            <button class="btn btn-ghost btn-xs" data-chat-goto-files="1">Open File Browsing</button>
          </div>
          <div class="chat-file-list">${rows}</div>
        </div>`;
    }

    if (action.type === "apps" && action.data && Array.isArray(action.data.apps)) {
      const apps = action.data.apps;
      if (!apps.length) return "";
      const rows = apps
        .map(
          (app) => `
          <div class="chat-file-row">
            <div class="chat-file-name">
              <i data-lucide="${esc(app.icon || "app-window")}"></i>
              <span>${esc(app.name)}</span>
              <span class="muted-text">${esc(app.category)}</span>
            </div>
            <button class="btn btn-secondary btn-xs" data-chat-launch-app="${esc(app.id)}">Launch</button>
          </div>`
        )
        .join("");
      return `
        <div class="action-card">
          <div class="action-card-header">
            <span>Installed Applications (${apps.length})</span>
            <button class="btn btn-ghost btn-xs" data-chat-goto-apps="1">Browse All Apps</button>
          </div>
          <div class="chat-file-list">${rows}</div>
        </div>`;
    }

    if (action.type === "app_launched" && action.data) {
      return `
        <div class="action-card">
          <div class="action-card-header">
            <span>Application Launched: ${esc(action.data.name)}</span>
            <button class="btn btn-ghost btn-xs" data-chat-goto-apps="1">App Browsing</button>
          </div>
        </div>`;
    }

    if ((action.type === "folder_created" || action.type === "file_created") && action.data) {
      const label = action.type === "folder_created" ? "Created Folder" : "Created File";
      return `
        <div class="action-card">
          <div class="action-card-header">
            <span>${label}: ${esc(action.data.name)}</span>
            <button class="btn btn-ghost btn-xs" data-chat-goto-files="1">Open File Browsing</button>
          </div>
        </div>`;
    }

    if (action.type === "confirm_operation" && action.data) {
      const d = action.data;
      if (d.completed) {
        return `
          <div class="action-card">
            <div class="action-card-header">
              <span>${esc(d.completed_text || "Operation completed.")}</span>
            </div>
          </div>`;
      }

      let desc = "";
      if (d.operation === "delete") {
        desc = `Permanently delete <strong>${esc(d.source_name)}</strong> (${esc(d.source_path)})`;
      } else if (d.operation === "rename") {
        desc = `Rename <strong>${esc(d.source_name)}</strong> to <strong>${esc(d.new_name)}</strong>`;
      } else {
        desc = `${d.operation === "move" ? "Move" : "Copy"} <strong>${esc(d.source_name)}</strong> to <code>${esc(d.dest_dir_path || "Root")}</code>`;
      }

      const buttonsHtml = d.has_conflict
        ? `
          <span class="muted-text">Destination already contains a file/folder with this name:</span>
          <div class="confirm-action-row">
            <button class="btn btn-secondary btn-xs" data-confirm-op="${msgIndex}" data-conflict="rename">Auto-Rename</button>
            <button class="btn btn-danger btn-xs" data-confirm-op="${msgIndex}" data-conflict="replace">Replace Existing</button>
            <button class="btn btn-ghost btn-xs" data-cancel-op="${msgIndex}">Skip / Cancel</button>
          </div>`
        : `
          <div class="confirm-action-row">
            <button class="btn ${d.operation === "delete" ? "btn-danger" : "btn-primary"} btn-xs" data-confirm-op="${msgIndex}" data-conflict="fail">
              Confirm ${esc(d.operation.charAt(0).toUpperCase() + d.operation.slice(1))}
            </button>
            <button class="btn btn-ghost btn-xs" data-cancel-op="${msgIndex}">Cancel</button>
          </div>`;

      return `
        <div class="action-card">
          <div class="action-card-header"><span>Confirmation Required</span></div>
          <div>${desc}</div>
          ${buttonsHtml}
        </div>`;
    }

    if (action.type === "email_draft" && action.data) {
      const d = action.data;
      return `
        <div class="action-card">
          <div class="action-card-header">
            <span>Email Draft Ready</span>
            <button class="btn btn-secondary btn-xs" data-chat-open-email="1">Open in Email Assistant</button>
          </div>
          <div class="muted-text"><strong>Subject:</strong> ${esc(d.subject || "(No subject)")}</div>
          <div class="preview-box" style="margin-top:6px;">${esc(d.body || "")}</div>
        </div>`;
    }

    return "";
  }

  function renderMessages() {
    const container = document.getElementById("chat-messages");
    const esc = window.Lumen.escapeHtml;

    if (!messages.length && !isBusy) {
      container.innerHTML = `
        <div class="chat-empty">
          <div class="chat-empty-icon"><i data-lucide="sparkles"></i></div>
          <h2>How can I help today?</h2>
          <p>Ask in natural language. Lumen routes requests locally through Ollama and validates every action before execution.</p>
          <div class="suggestion-grid">
            <button class="suggestion-chip" data-suggest="Find all my PDF files.">
              <i data-lucide="file-search"></i><span>"Find all my PDF files."</span>
            </button>
            <button class="suggestion-chip" data-suggest="Show me files modified yesterday.">
              <i data-lucide="clock"></i><span>"Show me files modified yesterday."</span>
            </button>
            <button class="suggestion-chip" data-suggest="Create a folder called College Projects.">
              <i data-lucide="folder-plus"></i><span>"Create a folder called College Projects."</span>
            </button>
            <button class="suggestion-chip" data-suggest="Open Chrome.">
              <i data-lucide="globe"></i><span>"Open Chrome."</span>
            </button>
            <button class="suggestion-chip" data-suggest="Find Notepad.">
              <i data-lucide="app-window"></i><span>"Find Notepad."</span>
            </button>
            <button class="suggestion-chip" data-suggest="Help me write a professional email.">
              <i data-lucide="mail"></i><span>"Help me write a professional email."</span>
            </button>
          </div>
        </div>`;

      container.querySelectorAll("[data-suggest]").forEach((btn) => {
        btn.addEventListener("click", () => {
          sendMessage(btn.getAttribute("data-suggest"));
        });
      });
      window.Lumen.refreshIcons();
      return;
    }

    container.innerHTML = "";
    messages.forEach((msg, index) => {
      const row = document.createElement("div");
      row.className = `chat-msg ${msg.role}${msg.isError ? " error" : ""}`;

      if (msg.role === "user") {
        row.innerHTML = `<div class="chat-bubble"><div class="chat-text">${esc(msg.content)}</div></div>`;
      } else {
        const badge = msg.intent ? `<div class="chat-meta-row"><span class="intent-badge">${esc(msg.intent)}</span></div>` : "";
        row.innerHTML = `
          <div class="chat-avatar"><i data-lucide="bot"></i></div>
          <div class="chat-bubble">
            ${badge}
            <div class="chat-text">${esc(msg.content)}</div>
            ${renderActionCard(msg, index)}
          </div>`;

        row.querySelectorAll("[data-chat-open-file]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              await window.Lumen.apiFetch("/api/files/open", {
                method: "POST",
                body: JSON.stringify({ relative_path: btn.getAttribute("data-chat-open-file") }),
              });
              window.Lumen.showToast("Opened in default Windows application", "success");
            } catch (err) {
              window.Lumen.showToast(err.message, "error");
            }
          });
        });

        row.querySelectorAll("[data-chat-reveal-file]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              await window.Lumen.apiFetch("/api/files/reveal", {
                method: "POST",
                body: JSON.stringify({ relative_path: btn.getAttribute("data-chat-reveal-file") }),
              });
            } catch (err) {
              window.Lumen.showToast(err.message, "error");
            }
          });
        });

        row.querySelectorAll("[data-chat-launch-app]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              const res = await window.Lumen.apiFetch("/api/apps/launch", {
                method: "POST",
                body: JSON.stringify({ app_id: btn.getAttribute("data-chat-launch-app") }),
              });
              window.Lumen.showToast(`Launched ${res.app.name}`, "success");
            } catch (err) {
              window.Lumen.showToast(err.message, "error");
            }
          });
        });

        row.querySelectorAll("[data-confirm-op]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const idx = Number(btn.getAttribute("data-confirm-op"));
            const conflictPolicy = btn.getAttribute("data-conflict") || "fail";
            const targetMsg = messages[idx];
            if (!targetMsg?.action_result?.data) return;
            btn.disabled = true;
            try {
              await executeConfirmedOperation(targetMsg.action_result.data, conflictPolicy);
              targetMsg.action_result.data.completed = true;
              targetMsg.action_result.data.completed_text = `Confirmed and completed ${targetMsg.action_result.data.operation}.`;
              saveSessionMessages();
              renderMessages();
              window.Lumen.showToast("Operation completed", "success");
            } catch (err) {
              btn.disabled = false;
              window.Lumen.showToast(err.message, "error");
            }
          });
        });

        row.querySelectorAll("[data-cancel-op]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const idx = Number(btn.getAttribute("data-cancel-op"));
            const targetMsg = messages[idx];
            if (!targetMsg?.action_result?.data) return;
            targetMsg.action_result.data.completed = true;
            targetMsg.action_result.data.completed_text = "Cancelled by user.";
            saveSessionMessages();
            renderMessages();
          });
        });

        row.querySelectorAll("[data-chat-goto-files]").forEach((btn) => {
          btn.addEventListener("click", () => window.Lumen.navigateTo("files"));
        });
        row.querySelectorAll("[data-chat-goto-apps]").forEach((btn) => {
          btn.addEventListener("click", () => window.Lumen.navigateTo("apps"));
        });
        row.querySelectorAll("[data-chat-open-email]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const draft = messages[index]?.action_result?.data;
            if (draft && window.LumenEmail) window.LumenEmail.openDraft(draft);
          });
        });
      }

      container.appendChild(row);
    });

    if (isBusy) {
      const loadingRow = document.createElement("div");
      loadingRow.className = "chat-msg assistant";
      loadingRow.innerHTML = `
        <div class="chat-avatar"><i data-lucide="bot"></i></div>
        <div class="chat-bubble">
          <div class="typing-dots" aria-label="Processing"><span></span><span></span><span></span></div>
        </div>`;
      container.appendChild(loadingRow);
    }

    container.scrollTop = container.scrollHeight;
    window.Lumen.refreshIcons();
  }

  async function sendMessage(rawText) {
    const text = (rawText || "").trim();
    if (!text || isBusy) return;

    const historyPayload = messages
      .filter((m) => !m.isError)
      .slice(-10)
      .map((m) => ({ role: m.role, content: m.content }));

    messages.push({ role: "user", content: text });
    saveSessionMessages();
    isBusy = true;
    renderMessages();

    const sendBtn = document.getElementById("chat-send-btn");
    sendBtn.disabled = true;

    try {
      const data = await window.Lumen.apiFetch("/api/chat", {
        method: "POST",
        body: JSON.stringify({ message: text, history: historyPayload }),
      });
      messages.push({
        role: "assistant",
        content: data.reply || "Done.",
        intent: data.intent,
        action_result: data.action_result,
        isError: Boolean(data.action_error),
      });
    } catch (err) {
      messages.push({
        role: "assistant",
        content: err.message || "Could not reach assistant backend.",
        intent: "error",
        isError: true,
      });
    } finally {
      isBusy = false;
      sendBtn.disabled = false;
      saveSessionMessages();
      renderMessages();
    }
  }

  function clearConversation() {
    messages = [];
    saveSessionMessages();
    renderMessages();
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadSessionMessages();
    renderMessages();

    const input = document.getElementById("chat-input");
    const form = document.getElementById("chat-form");

    input.addEventListener("input", () => {
      input.style.height = "auto";
      input.style.height = Math.min(input.scrollHeight, 150) + "px";
    });

    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        form.requestSubmit();
      }
    });

    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const val = input.value;
      if (!val.trim() || isBusy) return;
      input.value = "";
      input.style.height = "auto";
      sendMessage(val);
    });

    document.getElementById("clear-chat-btn").addEventListener("click", clearConversation);
    document.getElementById("new-chat-btn").addEventListener("click", () => {
      clearConversation();
      window.Lumen.showToast("Started a new conversation", "info");
    });
  });
})();
