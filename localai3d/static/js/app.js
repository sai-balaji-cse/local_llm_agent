/* ==========================================================================
   Lumen Core App Shell, Navigation, Theme Engine, Modals & API Helpers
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
      title: "AI Assistance",
      subtitle: "Local natural-language workspace assistant",
    },
    files: {
      title: "File Browsing",
      subtitle: "Desktop-style sandboxed file explorer & management",
    },
    apps: {
      title: "App Browsing",
      subtitle: "Browse installed Windows applications & custom shortcuts",
    },
    email: {
      title: "Email Assistant",
      subtitle: "Draft with local AI and send via Gmail SMTP",
    },
    settings: {
      title: "Settings",
      subtitle: "Local Ollama model, permitted directories, and themes",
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

  function applyTheme(themeId) {
    const valid = THEMES.find((t) => t.id === themeId) ? themeId : "midnight";
    document.documentElement.setAttribute("data-theme", valid);
    localStorage.setItem("lumen_theme", valid);

    const themeObj = THEMES.find((t) => t.id === valid);
    const labelEl = document.getElementById("sidebar-theme-label");
    if (labelEl && themeObj) labelEl.textContent = themeObj.label;

    const headerSelect = document.getElementById("header-theme-select");
    if (headerSelect && headerSelect.value !== valid) {
      headerSelect.value = valid;
    }

    document.querySelectorAll("[data-theme-choice]").forEach((el) => {
      el.classList.toggle("active", el.getAttribute("data-theme-choice") === valid);
    });
  }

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

    document.getElementById("sidebar").classList.remove("open");
    document.getElementById("sidebar-backdrop").classList.add("hidden");

    if (viewName === "files" && window.LumenFiles) {
      window.LumenFiles.refresh();
    } else if (viewName === "apps" && window.LumenApps) {
      window.LumenApps.load();
    } else if (viewName === "email" && window.LumenEmail) {
      window.LumenEmail.refreshStatus();
    } else if (viewName === "settings" && window.LumenSettings) {
      window.LumenSettings.load();
    }
  }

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

  document.addEventListener("DOMContentLoaded", () => {
    const savedTheme = localStorage.getItem("lumen_theme") || "midnight";
    applyTheme(savedTheme);

    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => navigateTo(btn.getAttribute("data-view")));
    });

    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      btn.addEventListener("click", () => applyTheme(btn.getAttribute("data-theme-choice")));
    });

    const headerThemeSelect = document.getElementById("header-theme-select");
    if (headerThemeSelect) {
      headerThemeSelect.addEventListener("change", (e) => applyTheme(e.target.value));
    }

    document.getElementById("ollama-status-pill").addEventListener("click", checkOllamaStatus);
    document.getElementById("model-pill").addEventListener("click", () => navigateTo("settings"));
    document.getElementById("header-settings-btn").addEventListener("click", () => navigateTo("settings"));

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
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeModal();
    });

    refreshIcons();
    checkOllamaStatus();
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
  };
})();
