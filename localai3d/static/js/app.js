/* ==========================================================================
   Lumen Core App, Navigation, Theme Engine, App Launcher & Email Assistant
   ========================================================================== */

(function () {
  const THEMES = [
    { id: "midnight", label: "Midnight" },
    { id: "light", label: "Light" },
    { id: "nord", label: "Nord" },
    { id: "forest", label: "Forest" },
    { id: "lavender", label: "Lavender" },
  ];

  const VIEW_META = {
    chat: {
      title: "Chat Assistant",
      subtitle: "Natural-language local workspace control",
    },
    files: {
      title: "File Manager",
      subtitle: "Sandboxed browsing, filters, and AI search",
    },
    apps: {
      title: "App Launcher",
      subtitle: "Allowlisted Windows applications & custom shortcuts",
    },
    email: {
      title: "Email Assistant",
      subtitle: "Draft with local AI and send via Gmail SMTP",
    },
    settings: {
      title: "Settings",
      subtitle: "Local Ollama model, permitted folder, and themes",
    },
  };

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function refreshIcons() {
    if (window.lucide && typeof window.lucide.createIcons === "function") {
      window.lucide.createIcons();
    }
  }

  async function apiFetch(url, options = {}) {
    const config = {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    };
    const resp = await fetch(url, config);
    let data = {};
    try {
      data = await resp.json();
    } catch {
      data = {};
    }
    if (!resp.ok || data.ok === false) {
      const msg = data.error || data.reply || `Request failed (${resp.status})`;
      const err = new Error(msg);
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function showToast(message, type = "info") {
    const container = document.getElementById("toast-container");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
      toast.remove();
    }, 3600);
  }

  function closeModal() {
    const overlay = document.getElementById("modal-overlay");
    overlay.classList.add("hidden");
    document.getElementById("modal-body").innerHTML = "";
    document.getElementById("modal-footer").innerHTML = "";
  }

  function openModal({ title, bodyHtml, buttons = [] }) {
    const overlay = document.getElementById("modal-overlay");
    const titleEl = document.getElementById("modal-title");
    const bodyEl = document.getElementById("modal-body");
    const footerEl = document.getElementById("modal-footer");

    titleEl.textContent = title;
    bodyEl.innerHTML = bodyHtml;
    footerEl.innerHTML = "";

    buttons.forEach((btnCfg) => {
      const btn = document.createElement("button");
      btn.className = btnCfg.className || "btn btn-secondary";
      btn.textContent = btnCfg.label;
      btn.addEventListener("click", async () => {
        if (btnCfg.onClick) {
          await btnCfg.onClick(btn, bodyEl);
        } else {
          closeModal();
        }
      });
      footerEl.appendChild(btn);
    });

    overlay.classList.remove("hidden");
    refreshIcons();
  }

  /* ---- Theme Management ---- */
  function applyTheme(themeId) {
    const valid = THEMES.find((t) => t.id === themeId) ? themeId : "midnight";
    document.documentElement.setAttribute("data-theme", valid);
    localStorage.setItem("lumen_theme", valid);

    const themeObj = THEMES.find((t) => t.id === valid);
    const labelEl = document.getElementById("sidebar-theme-label");
    if (labelEl && themeObj) labelEl.textContent = themeObj.label;

    document.querySelectorAll("[data-theme-choice]").forEach((el) => {
      el.classList.toggle("active", el.getAttribute("data-theme-choice") === valid);
    });
  }

  function toggleLightDarkTheme() {
    const current = document.documentElement.getAttribute("data-theme") || "midnight";
    const isLight = current === "light" || current === "lavender";
    applyTheme(isLight ? "midnight" : "light");
  }

  /* ---- Navigation ---- */
  function navigateTo(viewName) {
    if (!VIEW_META[viewName]) return;

    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-view") === viewName);
    });
    document.querySelectorAll(".module-view").forEach((view) => {
      view.classList.toggle("active", view.id === `view-${viewName}`);
    });

    document.getElementById("header-title").textContent = VIEW_META[viewName].title;
    document.getElementById("header-subtitle").textContent = VIEW_META[viewName].subtitle;

    // Close mobile sidebar
    document.getElementById("sidebar").classList.remove("open");
    document.getElementById("sidebar-backdrop").classList.add("hidden");

    if (viewName === "files" && window.LumenFiles) {
      window.LumenFiles.refresh();
    } else if (viewName === "apps") {
      loadApps();
    } else if (viewName === "email") {
      refreshEmailStatus();
    } else if (viewName === "settings" && window.LumenSettings) {
      window.LumenSettings.load();
    }
  }

  /* ---- Ollama Status ---- */
  async function checkOllamaStatus() {
    const pill = document.getElementById("ollama-status-pill");
    const text = document.getElementById("ollama-status-text");
    const modelLabel = document.getElementById("active-model-label");

    pill.className = "status-pill checking";
    text.textContent = "Checking Ollama...";

    try {
      const resp = await fetch("/api/ollama/status");
      const data = await resp.json();

      if (modelLabel && data.active_model) {
        modelLabel.textContent = data.active_model;
      }

      if (data.connected && data.model_installed) {
        pill.className = "status-pill online";
        text.textContent = "Ollama Connected";
        pill.title = `Connected to ${data.base_url} (${data.models.length} models installed)`;
      } else if (data.connected && !data.model_installed) {
        pill.className = "status-pill warning";
        text.textContent = "Model Not Pulled";
        pill.title = `Ollama is running, but '${data.active_model}' is not pulled yet.`;
      } else {
        pill.className = "status-pill offline";
        text.textContent = "Ollama Offline";
        pill.title = data.error || "Ollama server unreachable";
      }
      return data;
    } catch {
      pill.className = "status-pill offline";
      text.textContent = "Ollama Offline";
      return { connected: false, models: [] };
    }
  }

  /* ========================================================================
     MODULE 3: APPLICATION LAUNCHER
     ======================================================================== */
  let cachedApps = [];
  let selectedAppCategory = "All";

  async function loadApps() {
    try {
      const data = await apiFetch("/api/apps");
      cachedApps = data.apps || [];
      renderAppCategories();
      renderAppsGrid();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function renderAppCategories() {
    const container = document.getElementById("app-category-pills");
    const categories = ["All", ...new Set(cachedApps.map((a) => a.category))];
    container.innerHTML = "";
    categories.forEach((cat) => {
      const btn = document.createElement("button");
      btn.className = `filter-pill ${selectedAppCategory === cat ? "active" : ""}`;
      btn.textContent = cat;
      btn.addEventListener("click", () => {
        selectedAppCategory = cat;
        renderAppCategories();
        renderAppsGrid();
      });
      container.appendChild(btn);
    });
  }

  function renderAppsGrid() {
    const grid = document.getElementById("apps-grid");
    const filtered =
      selectedAppCategory === "All"
        ? cachedApps
        : cachedApps.filter((a) => a.category === selectedAppCategory);

    if (!filtered.length) {
      grid.innerHTML = `<div class="empty-state"><i data-lucide="app-window"></i><h3>No applications</h3><p>Add a custom Windows shortcut to get started.</p></div>`;
      refreshIcons();
      return;
    }

    grid.innerHTML = "";
    filtered.forEach((app) => {
      const tile = document.createElement("div");
      tile.className = "app-tile";
      tile.innerHTML = `
        <div class="app-tile-top">
          <div class="app-tile-info">
            <div class="app-icon-box"><i data-lucide="${escapeHtml(app.icon || "app-window")}"></i></div>
            <div>
              <div class="app-name">${escapeHtml(app.name)}</div>
              <div class="app-cat">${escapeHtml(app.category)}</div>
            </div>
          </div>
          ${
            app.is_custom
              ? `<button class="row-action-btn danger" data-remove-app="${escapeHtml(app.id)}" title="Remove custom shortcut"><i data-lucide="trash-2"></i></button>`
              : ""
          }
        </div>
        <div class="app-tile-bottom">
          <span class="avail-tag ${app.available ? "" : "missing"}" title="${escapeHtml(app.executable)}">
            <span class="dot"></span>
            ${app.available ? "Ready" : "Not detected"}
          </span>
          <button class="btn btn-secondary btn-xs" data-launch-app="${escapeHtml(app.id)}">
            <i data-lucide="external-link"></i>
            <span>Launch</span>
          </button>
        </div>
      `;
      grid.appendChild(tile);
    });

    grid.querySelectorAll("[data-launch-app]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const appId = btn.getAttribute("data-launch-app");
        try {
          const res = await apiFetch("/api/apps/launch", {
            method: "POST",
            body: JSON.stringify({ app_id: appId }),
          });
          showToast(`Launched ${res.app.name}`, "success");
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });

    grid.querySelectorAll("[data-remove-app]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const appId = btn.getAttribute("data-remove-app");
        try {
          await apiFetch(`/api/apps/custom/${encodeURIComponent(appId)}`, { method: "DELETE" });
          showToast("Custom shortcut removed", "info");
          loadApps();
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });

    refreshIcons();
  }

  function openAddAppModal() {
    openModal({
      title: "Add Application Shortcut",
      bodyHtml: `
        <div class="field-row">
          <label for="custom-app-name">Application Name</label>
          <input id="custom-app-name" type="text" placeholder="e.g. VLC Media Player" />
        </div>
        <div class="field-row">
          <label for="custom-app-exe">Windows Executable Path (.exe / .lnk)</label>
          <input id="custom-app-exe" type="text" placeholder="C:\\Program Files\\VideoLAN\\VLC\\vlc.exe" />
        </div>
        <div class="field-row">
          <label for="custom-app-aliases">Voice / Chat Keywords (comma-separated, optional)</label>
          <input id="custom-app-aliases" type="text" placeholder="vlc, media player, video player" />
        </div>
      `,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: closeModal },
        {
          label: "Add Shortcut",
          className: "btn btn-primary",
          onClick: async (btn, bodyEl) => {
            const name = bodyEl.querySelector("#custom-app-name").value.trim();
            const executable = bodyEl.querySelector("#custom-app-exe").value.trim();
            const aliases = bodyEl.querySelector("#custom-app-aliases").value.trim();
            btn.disabled = true;
            try {
              await apiFetch("/api/apps/custom", {
                method: "POST",
                body: JSON.stringify({ name, executable, aliases }),
              });
              closeModal();
              showToast(`Added shortcut '${name}'`, "success");
              loadApps();
            } catch (err) {
              btn.disabled = false;
              showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  /* ========================================================================
     MODULE 4: EMAIL ASSISTANT
     ======================================================================== */
  async function refreshEmailStatus() {
    const badge = document.getElementById("email-config-badge");
    const text = document.getElementById("email-config-text");
    try {
      const data = await apiFetch("/api/email/status");
      if (data.configured) {
        badge.className = "status-pill online";
        text.textContent = `SMTP ready (${data.sender_hint})`;
      } else {
        badge.className = "status-pill warning";
        text.textContent = "SMTP not configured (.env)";
      }
    } catch {
      badge.className = "status-pill offline";
      text.textContent = "SMTP status unavailable";
    }
  }

  function openEmailDraft(draft) {
    if (draft.to !== undefined) document.getElementById("email-to").value = draft.to || "";
    if (draft.subject !== undefined) document.getElementById("email-subject").value = draft.subject || "";
    if (draft.body !== undefined) document.getElementById("email-body").value = draft.body || "";
    navigateTo("email");
  }

  function openEmailGuideModal() {
    openModal({
      title: "Gmail SMTP Configuration Guide",
      bodyHtml: `
        <p class="muted-text">Credentials are stored strictly in environment variables (<code>.env</code>) and never exposed to the browser.</p>
        <ol class="guide-steps">
          <li>Enable <strong>2-Step Verification</strong> on your Google Account.</li>
          <li>Visit <strong>Google Account → Security → App Passwords</strong> and create a 16-character App Password for Mail.</li>
          <li>Copy <code>.env.example</code> to <code>.env</code> in the project root.</li>
          <li>Set <code>EMAIL_ADDRESS=yourname@gmail.com</code> and <code>EMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx</code>.</li>
          <li>Restart the Flask application so the new environment variables take effect.</li>
        </ol>
      `,
      buttons: [{ label: "Got it", className: "btn btn-primary", onClick: closeModal }],
    });
  }

  async function runEmailAi(mode) {
    const promptEl = document.getElementById("email-ai-prompt");
    const subjectEl = document.getElementById("email-subject");
    const bodyEl = document.getElementById("email-body");
    const statusEl = document.getElementById("email-ai-status");

    statusEl.className = "inline-status";
    statusEl.textContent = "Generating with local Ollama...";
    statusEl.classList.remove("hidden");

    const buttons = document.querySelectorAll("#email-ai-generate-btn, .email-refine-btn");
    buttons.forEach((b) => (b.disabled = true));

    try {
      const res = await apiFetch("/api/email/ai", {
        method: "POST",
        body: JSON.stringify({
          mode,
          prompt: promptEl.value.trim(),
          subject: subjectEl.value.trim(),
          body: bodyEl.value.trim(),
        }),
      });
      if (res.subject) subjectEl.value = res.subject;
      if (res.body) bodyEl.value = res.body;
      statusEl.textContent = "Draft updated. Review before sending.";
    } catch (err) {
      statusEl.className = "inline-status error";
      statusEl.textContent = err.message;
    } finally {
      buttons.forEach((b) => (b.disabled = false));
    }
  }

  function openEmailPreviewModal() {
    const to = document.getElementById("email-to").value.trim();
    const subject = document.getElementById("email-subject").value.trim();
    const body = document.getElementById("email-body").value.trim();

    if (!to || !subject || !body) {
      showToast("Please fill in recipient, subject, and message before previewing.", "error");
      return;
    }

    openModal({
      title: "Preview & Confirm Email",
      bodyHtml: `
        <div class="field-row"><label>To</label><div>${escapeHtml(to)}</div></div>
        <div class="field-row"><label>Subject</label><div><strong>${escapeHtml(subject)}</strong></div></div>
        <div class="field-row"><label>Message</label><div class="preview-box">${escapeHtml(body)}</div></div>
        <p class="muted-text">No email is ever sent automatically. Click Confirm &amp; Send below to deliver via Gmail SMTP.</p>
      `,
      buttons: [
        { label: "Back to Edit", className: "btn btn-ghost", onClick: closeModal },
        {
          label: "Confirm & Send",
          className: "btn btn-primary",
          onClick: async (btn) => {
            btn.disabled = true;
            btn.textContent = "Sending...";
            try {
              await apiFetch("/api/email/send", {
                method: "POST",
                body: JSON.stringify({ to, subject, body, confirmed: true }),
              });
              closeModal();
              showToast(`Email sent to ${to}`, "success");
            } catch (err) {
              btn.disabled = false;
              btn.textContent = "Confirm & Send";
              showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  /* ---- Bootstrap Event Listeners ---- */
  document.addEventListener("DOMContentLoaded", () => {
    const savedTheme = localStorage.getItem("lumen_theme") || "midnight";
    applyTheme(savedTheme);

    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => navigateTo(btn.getAttribute("data-view")));
    });

    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      btn.addEventListener("click", () => applyTheme(btn.getAttribute("data-theme-choice")));
    });

    document.getElementById("theme-toggle-btn").addEventListener("click", toggleLightDarkTheme);
    document.getElementById("ollama-status-pill").addEventListener("click", checkOllamaStatus);
    document.getElementById("model-pill").addEventListener("click", () => navigateTo("settings"));

    // Mobile sidebar controls
    const sidebar = document.getElementById("sidebar");
    const backdrop = document.getElementById("sidebar-backdrop");
    document.getElementById("sidebar-open-btn").addEventListener("click", () => {
      sidebar.classList.add("open");
      backdrop.classList.remove("hidden");
    });
    const closeSidebar = () => {
      sidebar.classList.remove("open");
      backdrop.classList.add("hidden");
    };
    document.getElementById("sidebar-close-btn").addEventListener("click", closeSidebar);
    backdrop.addEventListener("click", closeSidebar);

    // Modal close
    document.getElementById("modal-close-btn").addEventListener("click", closeModal);
    document.getElementById("modal-overlay").addEventListener("click", (e) => {
      if (e.target.id === "modal-overlay") closeModal();
    });

    // App Launcher events
    document.getElementById("add-app-btn").addEventListener("click", openAddAppModal);
    document.getElementById("app-nl-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = document.getElementById("app-nl-input");
      const cmd = input.value.trim();
      if (!cmd) return;
      try {
        const res = await apiFetch("/api/apps/nl-launch", {
          method: "POST",
          body: JSON.stringify({ command: cmd }),
        });
        showToast(`Launched ${res.app.name}`, "success");
        input.value = "";
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    // Email events
    document.getElementById("email-guide-btn").addEventListener("click", openEmailGuideModal);
    document.getElementById("settings-email-guide-btn").addEventListener("click", openEmailGuideModal);
    document.getElementById("email-ai-generate-btn").addEventListener("click", () => runEmailAi("generate"));
    document.querySelectorAll(".email-refine-btn").forEach((btn) => {
      btn.addEventListener("click", () => runEmailAi(btn.getAttribute("data-mode")));
    });
    document.getElementById("email-clear-btn").addEventListener("click", () => {
      document.getElementById("email-to").value = "";
      document.getElementById("email-subject").value = "";
      document.getElementById("email-body").value = "";
      document.getElementById("email-ai-status").classList.add("hidden");
    });
    document.getElementById("email-preview-btn").addEventListener("click", openEmailPreviewModal);

    refreshIcons();
    checkOllamaStatus();
    refreshEmailStatus();
  });

  window.Lumen = {
    apiFetch,
    showToast,
    openModal,
    closeModal,
    escapeHtml,
    refreshIcons,
    navigateTo,
    applyTheme,
    checkOllamaStatus,
    openEmailDraft,
    openEmailGuideModal,
  };
})();
