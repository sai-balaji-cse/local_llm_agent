/* ==========================================================================
   Module 3: App Browsing & Launching
   ========================================================================== */

(function () {
  let cachedApps = [];
  let recentApps = [];
  let selectedCategory = "All";
  let viewMode = localStorage.getItem("lumen_apps_view") || "grid";
  let searchDebounce = null;

  async function loadApps(forceRefresh = false) {
    const query = (document.getElementById("apps-search-input")?.value || "").trim();
    const sort = document.getElementById("apps-sort-select")?.value || "name_asc";
    const params = new URLSearchParams({
      query,
      sort,
      refresh: forceRefresh ? "1" : "0",
    });

    try {
      const data = await window.Lumen.apiFetch(`/api/apps?${params.toString()}`);
      cachedApps = data.apps || [];
      recentApps = data.recent || [];
      renderRecentApps();
      renderCategories();
      renderApps();
    } catch (err) {
      window.Lumen.showToast(err.message, "error");
    }
  }

  async function launchById(appId) {
    try {
      const res = await window.Lumen.apiFetch("/api/apps/launch", {
        method: "POST",
        body: JSON.stringify({ app_id: appId }),
      });
      window.Lumen.showToast(`Launched ${res.app.name}`, "success");
      loadApps(false);
    } catch (err) {
      window.Lumen.showToast(err.message, "error");
    }
  }

  function renderRecentApps() {
    const section = document.getElementById("apps-recent-section");
    const row = document.getElementById("apps-recent-row");
    const esc = window.Lumen.escapeHtml;

    if (!recentApps.length) {
      section.classList.add("hidden");
      return;
    }

    section.classList.remove("hidden");
    row.innerHTML = recentApps
      .map(
        (app) => `
        <button class="recent-app-chip" data-recent-launch="${esc(app.id)}" title="Launch ${esc(app.name)}">
          <i data-lucide="${esc(app.icon || "app-window")}"></i>
          <span>${esc(app.name)}</span>
        </button>`
      )
      .join("");

    row.querySelectorAll("[data-recent-launch]").forEach((btn) => {
      btn.addEventListener("click", () => launchById(btn.getAttribute("data-recent-launch")));
    });
  }

  function renderCategories() {
    const container = document.getElementById("app-category-pills");
    const categories = ["All", ...new Set(cachedApps.map((a) => a.category))];
    if (!categories.includes(selectedCategory)) selectedCategory = "All";

    container.innerHTML = "";
    categories.forEach((cat) => {
      const btn = document.createElement("button");
      btn.className = `filter-pill ${selectedCategory === cat ? "active" : ""}`;
      btn.textContent = cat;
      btn.addEventListener("click", () => {
        selectedCategory = cat;
        renderCategories();
        renderApps();
      });
      container.appendChild(btn);
    });
  }

  function renderApps() {
    const container = document.getElementById("apps-container");
    const esc = window.Lumen.escapeHtml;

    container.className = viewMode === "list" ? "apps-list" : "apps-grid";

    const filtered =
      selectedCategory === "All"
        ? cachedApps
        : cachedApps.filter((a) => a.category === selectedCategory);

    if (!filtered.length) {
      container.innerHTML = `<div class="empty-state"><i data-lucide="app-window"></i><h3>No matching applications</h3><p>Try another search term or add a custom Windows shortcut.</p></div>`;
      window.Lumen.refreshIcons();
      return;
    }

    container.innerHTML = "";
    filtered.forEach((app) => {
      const tile = document.createElement("div");
      tile.className = "app-tile";
      tile.innerHTML = `
        <div class="app-tile-top">
          <div class="app-tile-info">
            <div class="app-icon-box"><i data-lucide="${esc(app.icon || "app-window")}"></i></div>
            <div>
              <div class="app-name">${esc(app.name)}</div>
              <div class="app-cat">${esc(app.category)} • ${esc(app.source || "Windows")}</div>
            </div>
          </div>
          ${
            app.is_custom
              ? `<button class="row-action-btn danger" data-remove-app="${esc(app.id)}" title="Remove custom shortcut"><i data-lucide="trash-2"></i></button>`
              : ""
          }
        </div>
        <div class="app-tile-bottom">
          <span class="avail-tag ${app.available ? "" : "missing"}" title="${esc(app.executable)}">
            <span class="dot"></span>
            ${app.available ? "Ready" : "Not detected"}
          </span>
          <button class="btn btn-secondary btn-xs" data-launch-app="${esc(app.id)}">
            <i data-lucide="external-link"></i>
            <span>Launch</span>
          </button>
        </div>
      `;
      container.appendChild(tile);
    });

    container.querySelectorAll("[data-launch-app]").forEach((btn) => {
      btn.addEventListener("click", () => launchById(btn.getAttribute("data-launch-app")));
    });

    container.querySelectorAll("[data-remove-app]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const appId = btn.getAttribute("data-remove-app");
        try {
          await window.Lumen.apiFetch(`/api/apps/custom/${encodeURIComponent(appId)}`, { method: "DELETE" });
          window.Lumen.showToast("Custom shortcut removed", "info");
          loadApps(false);
        } catch (err) {
          window.Lumen.showToast(err.message, "error");
        }
      });
    });

    window.Lumen.refreshIcons();
  }

  function setViewMode(mode) {
    viewMode = mode === "list" ? "list" : "grid";
    localStorage.setItem("lumen_apps_view", viewMode);
    document.getElementById("apps-view-grid-btn").classList.toggle("active", viewMode === "grid");
    document.getElementById("apps-view-list-btn").classList.toggle("active", viewMode === "list");
    renderApps();
  }

  function openAddAppModal() {
    window.Lumen.openModal({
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
          <label for="custom-app-aliases">Chat Keywords (comma-separated, optional)</label>
          <input id="custom-app-aliases" type="text" placeholder="vlc, media player, video player" />
        </div>
      `,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: window.Lumen.closeModal },
        {
          label: "Add Shortcut",
          className: "btn btn-primary",
          onClick: async (btn, bodyEl) => {
            const name = bodyEl.querySelector("#custom-app-name").value.trim();
            const executable = bodyEl.querySelector("#custom-app-exe").value.trim();
            const aliases = bodyEl.querySelector("#custom-app-aliases").value.trim();
            btn.disabled = true;
            try {
              await window.Lumen.apiFetch("/api/apps/custom", {
                method: "POST",
                body: JSON.stringify({ name, executable, aliases }),
              });
              window.Lumen.closeModal();
              window.Lumen.showToast(`Added shortcut '${name}'`, "success");
              loadApps(false);
            } catch (err) {
              btn.disabled = false;
              window.Lumen.showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    setViewMode(viewMode);
    document.getElementById("add-app-btn").addEventListener("click", openAddAppModal);
    document.getElementById("apps-refresh-btn").addEventListener("click", () => loadApps(true));
    document.getElementById("apps-view-grid-btn").addEventListener("click", () => setViewMode("grid"));
    document.getElementById("apps-view-list-btn").addEventListener("click", () => setViewMode("list"));
    document.getElementById("apps-sort-select").addEventListener("change", () => loadApps(false));
    document.getElementById("apps-search-input").addEventListener("input", () => {
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(() => loadApps(false), 180);
    });
  });

  window.LumenApps = { load: () => loadApps(false) };
})();
