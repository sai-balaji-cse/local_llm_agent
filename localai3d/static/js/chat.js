/* ==========================================================================
   Module 1: AI Chat Assistant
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

  function renderActionCard(msg) {
    const action = msg.action_result;
    if (!action || !action.type) return "";
    const esc = window.Lumen.escapeHtml;

    if (action.type === "files" && action.data && Array.isArray(action.data.items)) {
      const items = action.data.items.slice(0, 10);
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
            <button class="btn btn-ghost btn-xs" data-chat-open-file="${esc(item.relative_path)}">Open</button>
          </div>`
        )
        .join("");

      return `
        <div class="action-card">
          <div class="action-card-header">
            <span>Matching Items (${action.data.count ?? items.length})</span>
            <button class="btn btn-ghost btn-xs" data-chat-goto-files="1">View in File Manager</button>
          </div>
          <div class="chat-file-list">${rows}</div>
        </div>`;
    }

    if (action.type === "app_launched" && action.data) {
      return `
        <div class="action-card">
          <div class="action-card-header">
            <span>Application Launched: ${esc(action.data.name)}</span>
          </div>
        </div>`;
    }

    if (action.type === "folder_created" && action.data) {
      return `
        <div class="action-card">
          <div class="action-card-header">
            <span>Created Folder: ${esc(action.data.name)}</span>
            <button class="btn btn-ghost btn-xs" data-chat-goto-files="1">Open File Manager</button>
          </div>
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
          <h2>What would you like to do?</h2>
          <p>Ask in plain English. Lumen interprets your intent locally via Ollama and runs safe, validated Windows actions.</p>
          <div class="suggestion-grid">
            <button class="suggestion-chip" data-suggest="Find my PDF files.">
              <i data-lucide="file-search"></i><span>"Find my PDF files."</span>
            </button>
            <button class="suggestion-chip" data-suggest="Open Notepad.">
              <i data-lucide="app-window"></i><span>"Open Notepad."</span>
            </button>
            <button class="suggestion-chip" data-suggest="Create a folder named Projects.">
              <i data-lucide="folder-plus"></i><span>"Create a folder named Projects."</span>
            </button>
            <button class="suggestion-chip" data-suggest="Help me compose an email.">
              <i data-lucide="mail"></i><span>"Help me compose an email."</span>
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
            ${renderActionCard(msg)}
          </div>`;

        row.querySelectorAll("[data-chat-open-file]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              await window.Lumen.apiFetch("/api/files/open", {
                method: "POST",
                body: JSON.stringify({ relative_path: btn.getAttribute("data-chat-open-file") }),
              });
              window.Lumen.showToast("Opened file in Windows", "success");
            } catch (err) {
              window.Lumen.showToast(err.message, "error");
            }
          });
        });

        row.querySelectorAll("[data-chat-goto-files]").forEach((btn) => {
          btn.addEventListener("click", () => window.Lumen.navigateTo("files"));
        });

        row.querySelectorAll("[data-chat-open-email]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const draft = messages[index]?.action_result?.data;
            if (draft) window.Lumen.openEmailDraft(draft);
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
