/* ==========================================================================
   Module 2: Smart File Manager
   ========================================================================== */

(function () {
  let currentPath = "";
  let inSearchMode = false;
  let searchDebounce = null;

  function getFileIcon(item) {
    if (item.is_dir) return "folder";
    const ext = (item.extension || "").toLowerCase();
    if (ext === ".pdf") return "file-text";
    if ([".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"].includes(ext)) return "image";
    if ([".mp4", ".mkv", ".avi", ".mov", ".webm"].includes(ext)) return "film";
    if ([".mp3", ".wav", ".flac", ".m4a", ".ogg"].includes(ext)) return "music";
    if ([".py", ".js", ".ts", ".html", ".css", ".json"].includes(ext)) return "file-code";
    return "file";
  }

  function hasActiveFilters() {
    const q = document.getElementById("files-search-input").value.trim();
    const cat = document.getElementById("files-type-filter").value;
    const dt = document.getElementById("files-date-filter").value;
    const ext = document.getElementById("files-custom-ext").value.trim();
    return Boolean(q || cat || dt || ext);
  }

  function updateClearButton() {
    const btn = document.getElementById("files-clear-filters-btn");
    btn.classList.toggle("hidden", !hasActiveFilters() && !inSearchMode);
  }

  function renderBreadcrumbs(crumbs) {
    const nav = document.getElementById("files-breadcrumbs");
    nav.innerHTML = "";
    (crumbs || [{ name: "Root", path: "" }]).forEach((c, idx, arr) => {
      const btn = document.createElement("button");
      btn.className = `crumb-btn ${idx === arr.length - 1 ? "active" : ""}`;
      btn.textContent = c.name;
      btn.addEventListener("click", () => {
        resetFiltersState();
        loadDirectory(c.path);
      });
      nav.appendChild(btn);

      if (idx < arr.length - 1) {
        const sep = document.createElement("span");
        sep.className = "crumb-sep";
        sep.textContent = "/";
        nav.appendChild(sep);
      }
    });
  }

  function renderItems(items) {
    const tbody = document.getElementById("files-table-body");
    const emptyEl = document.getElementById("files-empty-state");
    const esc = window.Lumen.escapeHtml;

    tbody.innerHTML = "";
    if (!items || !items.length) {
      emptyEl.classList.remove("hidden");
      window.Lumen.refreshIcons();
      return;
    }
    emptyEl.classList.add("hidden");

    items.forEach((item) => {
      const tr = document.createElement("tr");
      const iconName = getFileIcon(item);

      tr.innerHTML = `
        <td>
          <div class="file-name-cell ${item.is_dir ? "is-folder" : ""}" data-open-target="${esc(item.relative_path)}" data-is-dir="${item.is_dir ? "1" : "0"}">
            <i data-lucide="${iconName}"></i>
            <span title="${esc(item.relative_path)}">${esc(item.name)}</span>
          </div>
        </td>
        <td>${esc(item.type_label)}</td>
        <td>${esc(item.size_formatted)}</td>
        <td>${esc(item.modified_formatted)}</td>
        <td class="col-actions">
          <div class="row-actions">
            <button class="row-action-btn" data-act="open" title="Open in Windows"><i data-lucide="external-link"></i></button>
            <button class="row-action-btn" data-act="rename" title="Rename"><i data-lucide="pencil"></i></button>
            <button class="row-action-btn" data-act="copy" title="Copy to folder"><i data-lucide="copy"></i></button>
            <button class="row-action-btn" data-act="move" title="Move to folder"><i data-lucide="folder-input"></i></button>
            <button class="row-action-btn danger" data-act="delete" title="Delete"><i data-lucide="trash-2"></i></button>
          </div>
        </td>
      `;

      tr.querySelector(".file-name-cell").addEventListener("click", () => {
        if (item.is_dir) {
          resetFiltersState();
          loadDirectory(item.relative_path);
        } else {
          openItemInWindows(item.relative_path);
        }
      });

      tr.querySelector('[data-act="open"]').addEventListener("click", () => openItemInWindows(item.relative_path));
      tr.querySelector('[data-act="rename"]').addEventListener("click", () => openRenameModal(item));
      tr.querySelector('[data-act="copy"]').addEventListener("click", () => openTransferModal(item, "copy"));
      tr.querySelector('[data-act="move"]').addEventListener("click", () => openTransferModal(item, "move"));
      tr.querySelector('[data-act="delete"]').addEventListener("click", () => openDeleteModal(item));

      tbody.appendChild(tr);
    });

    window.Lumen.refreshIcons();
  }

  async function loadDirectory(subpath = currentPath) {
    inSearchMode = false;
    document.getElementById("files-ai-banner").classList.add("hidden");
    updateClearButton();

    try {
      const data = await window.Lumen.apiFetch(`/api/files/list?path=${encodeURIComponent(subpath)}`);
      currentPath = data.current_path || "";
      document.getElementById("files-root-label").textContent = data.permitted_root;
      document.getElementById("files-count-label").textContent = `${data.total_folders} folders, ${data.total_files} files`;
      renderBreadcrumbs(data.breadcrumbs);
      renderItems(data.items);
    } catch (err) {
      window.Lumen.showToast(err.message, "error");
    }
  }

  async function runStandardSearch() {
    updateClearButton();
    if (!hasActiveFilters()) {
      loadDirectory(currentPath);
      return;
    }

    inSearchMode = true;
    document.getElementById("files-ai-banner").classList.add("hidden");

    const params = new URLSearchParams({
      query: document.getElementById("files-search-input").value.trim(),
      category: document.getElementById("files-type-filter").value,
      date_filter: document.getElementById("files-date-filter").value,
      extension: document.getElementById("files-custom-ext").value.trim(),
      path: currentPath,
    });

    try {
      const data = await window.Lumen.apiFetch(`/api/files/search?${params.toString()}`);
      document.getElementById("files-count-label").textContent =
        `${data.count} match(es)${data.truncated ? " (showing first 200)" : ""}`;
      renderItems(data.items);
    } catch (err) {
      window.Lumen.showToast(err.message, "error");
    }
  }

  async function runNaturalLanguageSearch() {
    const query = document.getElementById("files-search-input").value.trim();
    if (!query) {
      window.Lumen.showToast("Type a natural-language search like 'PDFs modified last week'", "info");
      return;
    }

    const btn = document.getElementById("files-nl-search-btn");
    const banner = document.getElementById("files-ai-banner");
    btn.disabled = true;
    banner.textContent = "Interpreting search with local Ollama...";
    banner.classList.remove("hidden");

    try {
      const data = await window.Lumen.apiFetch("/api/files/nl-search", {
        method: "POST",
        body: JSON.stringify({ query, path: currentPath }),
      });
      inSearchMode = true;
      updateClearButton();

      const f = data.filters || {};
      const summary = [
        f.query ? `name="${f.query}"` : "",
        f.extension ? `ext=${f.extension}` : f.category ? `type=${f.category}` : "",
        f.date_filter ? `date=${f.date_filter}` : "",
      ]
        .filter(Boolean)
        .join(" • ");

      banner.textContent = `AI Filters Applied: ${summary || "All files"} (${data.count} result${data.count === 1 ? "" : "s"})`;
      document.getElementById("files-count-label").textContent = `${data.count} AI match(es)`;
      renderItems(data.items);
    } catch (err) {
      banner.classList.add("hidden");
      window.Lumen.showToast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  function resetFiltersState() {
    document.getElementById("files-search-input").value = "";
    document.getElementById("files-type-filter").value = "";
    document.getElementById("files-date-filter").value = "";
    document.getElementById("files-custom-ext").value = "";
    document.getElementById("files-ai-banner").classList.add("hidden");
    inSearchMode = false;
    updateClearButton();
  }

  async function openItemInWindows(relativePath) {
    try {
      await window.Lumen.apiFetch("/api/files/open", {
        method: "POST",
        body: JSON.stringify({ relative_path: relativePath }),
      });
      window.Lumen.showToast("Opened in default Windows application", "success");
    } catch (err) {
      window.Lumen.showToast(err.message, "error");
    }
  }

  function openNewFolderModal() {
    window.Lumen.openModal({
      title: "Create New Folder",
      bodyHtml: `
        <div class="field-row">
          <label for="new-folder-name">Folder Name</label>
          <input id="new-folder-name" type="text" placeholder="Projects" />
        </div>
      `,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: window.Lumen.closeModal },
        {
          label: "Create",
          className: "btn btn-primary",
          onClick: async (btn, bodyEl) => {
            const name = bodyEl.querySelector("#new-folder-name").value.trim();
            if (!name) return;
            btn.disabled = true;
            try {
              await window.Lumen.apiFetch("/api/files/folder", {
                method: "POST",
                body: JSON.stringify({ folder_name: name, parent_path: currentPath }),
              });
              window.Lumen.closeModal();
              window.Lumen.showToast(`Created folder '${name}'`, "success");
              refresh();
            } catch (err) {
              btn.disabled = false;
              window.Lumen.showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  function openRenameModal(item) {
    const esc = window.Lumen.escapeHtml;
    window.Lumen.openModal({
      title: `Rename ${item.is_dir ? "Folder" : "File"}`,
      bodyHtml: `
        <div class="field-row">
          <label for="rename-input">New Name</label>
          <input id="rename-input" type="text" value="${esc(item.name)}" />
        </div>
      `,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: window.Lumen.closeModal },
        {
          label: "Rename",
          className: "btn btn-primary",
          onClick: async (btn, bodyEl) => {
            const newName = bodyEl.querySelector("#rename-input").value.trim();
            btn.disabled = true;
            try {
              await window.Lumen.apiFetch("/api/files/rename", {
                method: "POST",
                body: JSON.stringify({ relative_path: item.relative_path, new_name: newName }),
              });
              window.Lumen.closeModal();
              window.Lumen.showToast("Renamed successfully", "success");
              refresh();
            } catch (err) {
              btn.disabled = false;
              window.Lumen.showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  function openTransferModal(item, mode) {
    const esc = window.Lumen.escapeHtml;
    const isMove = mode === "move";
    window.Lumen.openModal({
      title: `${isMove ? "Move" : "Copy"} '${item.name}'`,
      bodyHtml: `
        <div class="field-row">
          <label for="dest-dir-input">Destination Folder (relative to permitted root; leave blank for Root)</label>
          <input id="dest-dir-input" type="text" value="${esc(currentPath)}" placeholder="e.g. Projects/Archive" />
        </div>
      `,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: window.Lumen.closeModal },
        {
          label: isMove ? "Move Here" : "Copy Here",
          className: "btn btn-primary",
          onClick: async (btn, bodyEl) => {
            const destDir = bodyEl.querySelector("#dest-dir-input").value.trim();
            btn.disabled = true;
            try {
              await window.Lumen.apiFetch(`/api/files/${mode}`, {
                method: "POST",
                body: JSON.stringify({ source_path: item.relative_path, dest_dir_path: destDir }),
              });
              window.Lumen.closeModal();
              window.Lumen.showToast(`${isMove ? "Moved" : "Copied"} '${item.name}'`, "success");
              refresh();
            } catch (err) {
              btn.disabled = false;
              window.Lumen.showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  function openDeleteModal(item) {
    const esc = window.Lumen.escapeHtml;
    window.Lumen.openModal({
      title: "Confirm Deletion",
      bodyHtml: `
        <p>Are you sure you want to permanently delete <strong>${esc(item.name)}</strong>${
        item.is_dir ? " and all of its contents" : ""
      }?</p>
        <p class="muted-text">Path: <code>${esc(item.relative_path)}</code></p>
      `,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: window.Lumen.closeModal },
        {
          label: "Delete Permanently",
          className: "btn btn-danger",
          onClick: async (btn) => {
            btn.disabled = true;
            try {
              await window.Lumen.apiFetch("/api/files/delete", {
                method: "POST",
                body: JSON.stringify({ relative_path: item.relative_path, confirm: true }),
              });
              window.Lumen.closeModal();
              window.Lumen.showToast(`Deleted '${item.name}'`, "info");
              refresh();
            } catch (err) {
              btn.disabled = false;
              window.Lumen.showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  function refresh() {
    if (inSearchMode && hasActiveFilters()) {
      runStandardSearch();
    } else {
      loadDirectory(currentPath);
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("files-change-root-btn").addEventListener("click", () => {
      window.Lumen.navigateTo("settings");
    });

    document.getElementById("files-up-btn").addEventListener("click", () => {
      if (!currentPath) return;
      const parts = currentPath.split("/");
      parts.pop();
      resetFiltersState();
      loadDirectory(parts.join("/"));
    });

    document.getElementById("files-new-folder-btn").addEventListener("click", openNewFolderModal);
    document.getElementById("files-refresh-btn").addEventListener("click", refresh);
    document.getElementById("files-nl-search-btn").addEventListener("click", runNaturalLanguageSearch);

    document.getElementById("files-search-input").addEventListener("input", () => {
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(runStandardSearch, 260);
    });
    document.getElementById("files-type-filter").addEventListener("change", runStandardSearch);
    document.getElementById("files-date-filter").addEventListener("change", runStandardSearch);
    document.getElementById("files-custom-ext").addEventListener("input", () => {
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(runStandardSearch, 280);
    });

    document.getElementById("files-clear-filters-btn").addEventListener("click", () => {
      resetFiltersState();
      loadDirectory(currentPath);
    });
  });

  window.LumenFiles = { refresh, loadDirectory };
})();
