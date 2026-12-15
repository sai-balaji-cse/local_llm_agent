/* ==========================================================================
   Module 2: Desktop File Browsing & Management
   ========================================================================== */

(function () {
  let currentPath = "";
  let currentPermittedRoot = "";
  let inSearchMode = false;
  let searchDebounce = null;

  let navHistory = [""];
  let navIndex = 0;

  let viewMode = localStorage.getItem("lumen_files_view") || "list";
  let sortBy = "name";
  let sortDir = "asc";
  let currentPage = 1;
  let totalPages = 1;
  const PAGE_SIZE = 150;

  let currentItems = [];
  let selectedPaths = new Set();
  let inspectedItemPath = "";
  let contextTarget = null;
  let activeJobId = null;
  let jobPollTimer = null;

  function getFileIcon(item) {
    if (item.is_dir) return "folder";
    const ext = (item.extension || "").toLowerCase();
    if (ext === ".pdf") return "file-text";
    if ([".doc", ".docx", ".txt", ".md", ".rtf", ".odt"].includes(ext)) return "file-text";
    if ([".xls", ".xlsx", ".csv"].includes(ext)) return "file-spreadsheet";
    if ([".ppt", ".pptx"].includes(ext)) return "presentation";
    if ([".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".tiff"].includes(ext)) return "image";
    if ([".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".m4v"].includes(ext)) return "film";
    if ([".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".wma"].includes(ext)) return "music";
    if ([".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"].includes(ext)) return "archive";
    if ([".py", ".js", ".ts", ".html", ".css", ".json", ".xml", ".yaml", ".yml", ".sql", ".ps1"].includes(ext)) return "file-code";
    if ([".exe", ".msi", ".bat", ".cmd"].includes(ext)) return "app-window";
    return "file";
  }

  function getSizeBounds(preset) {
    if (preset === "small") return { min: null, max: 100 * 1024 };
    if (preset === "medium") return { min: 100 * 1024, max: 5 * 1024 * 1024 };
    if (preset === "large") return { min: 5 * 1024 * 1024, max: null };
    return { min: null, max: null };
  }

  function hasActiveFilters() {
    const q = document.getElementById("files-search-input").value.trim();
    const cat = document.getElementById("files-type-filter").value;
    const dt = document.getElementById("files-date-filter").value;
    const sz = document.getElementById("files-size-filter").value;
    const ext = document.getElementById("files-custom-ext").value.trim();
    return Boolean(q || cat || dt || sz || ext);
  }

  function updateClearButton() {
    const btn = document.getElementById("files-clear-filters-btn");
    btn.classList.toggle("hidden", !hasActiveFilters() && !inSearchMode);
  }

  function updateHistoryButtons() {
    document.getElementById("files-back-btn").disabled = navIndex <= 0;
    document.getElementById("files-forward-btn").disabled = navIndex >= navHistory.length - 1;
    document.getElementById("files-up-btn").disabled = !currentPath;
  }

  function pushHistory(path) {
    if (navHistory[navIndex] === path) return;
    navHistory = navHistory.slice(0, navIndex + 1);
    navHistory.push(path);
    navIndex = navHistory.length - 1;
    updateHistoryButtons();
  }

  function updateSelectionBar() {
    const bar = document.getElementById("files-selection-bar");
    const countEl = document.getElementById("files-selection-count");
    const selectAll = document.getElementById("files-select-all");

    const count = selectedPaths.size;
    bar.classList.toggle("hidden", count === 0);
    countEl.textContent = `${count} item${count === 1 ? "" : "s"} selected`;

    if (selectAll) {
      selectAll.checked = currentItems.length > 0 && currentItems.every((it) => selectedPaths.has(it.relative_path));
    }
  }

  function toggleItemSelection(relPath, checked) {
    if (checked) selectedPaths.add(relPath);
    else selectedPaths.delete(relPath);
    updateSelectionBar();
    syncSelectedClasses();
  }

  function syncSelectedClasses() {
    document.querySelectorAll("[data-item-path]").forEach((el) => {
      const p = el.getAttribute("data-item-path");
      const isSel = selectedPaths.has(p);
      el.classList.toggle("selected", isSel);
      const cb = el.querySelector(".item-check");
      if (cb) cb.checked = isSel;
    });
  }

  async function loadSidebarPlaces() {
    try {
      const data = await window.Lumen.apiFetch("/api/files/presets");
      const list = document.getElementById("files-places-list");
      const esc = window.Lumen.escapeHtml;
      list.innerHTML = "";

      (data.presets || []).forEach((preset) => {
        const btn = document.createElement("button");
        const isActive = currentPermittedRoot && preset.path.toLowerCase() === currentPermittedRoot.toLowerCase();
        btn.className = `side-filter-btn ${isActive ? "active" : ""}`;
        btn.title = preset.path;
        btn.innerHTML = `<i data-lucide="hard-drive"></i><span>${esc(preset.label)}</span>`;
        btn.addEventListener("click", async () => {
          try {
            await window.Lumen.apiFetch("/api/files/switch-root", {
              method: "POST",
              body: JSON.stringify({ permitted_root: preset.path }),
            });
            navHistory = [""];
            navIndex = 0;
            resetFiltersState();
            loadDirectory("", { push: false, bypassCache: true });
          } catch (err) {
            window.Lumen.showToast(err.message, "error");
          }
        });
        list.appendChild(btn);
      });
      window.Lumen.refreshIcons();
    } catch {
      // Ignore sidebar preset load errors
    }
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

  function handleItemOpenOrNavigate(item) {
    if (item.is_dir) {
      resetFiltersState();
      loadDirectory(item.relative_path);
    } else {
      openItemInWindows(item.relative_path);
    }
  }

  function renderItems(items) {
    currentItems = items || [];
    const tbody = document.getElementById("files-table-body");
    const grid = document.getElementById("files-grid-container");
    const listWrap = document.getElementById("files-list-container");
    const emptyEl = document.getElementById("files-empty-state");
    const esc = window.Lumen.escapeHtml;

    tbody.innerHTML = "";
    grid.innerHTML = "";

    if (!currentItems.length) {
      listWrap.classList.add("hidden");
      grid.classList.add("hidden");
      emptyEl.classList.remove("hidden");
      updateSelectionBar();
      window.Lumen.refreshIcons();
      return;
    }

    emptyEl.classList.add("hidden");
    listWrap.classList.toggle("hidden", viewMode !== "list");
    grid.classList.toggle("hidden", viewMode !== "grid");

    if (viewMode === "list") {
      currentItems.forEach((item) => {
        const tr = document.createElement("tr");
        const iconName = getFileIcon(item);
        const isSel = selectedPaths.has(item.relative_path);
        tr.setAttribute("data-item-path", item.relative_path);
        if (isSel) tr.classList.add("selected");

        tr.innerHTML = `
          <td class="col-check"><input type="checkbox" class="item-check" ${isSel ? "checked" : ""} aria-label="Select ${esc(item.name)}" /></td>
          <td>
            <div class="file-name-cell ${item.is_dir ? "is-folder" : ""}">
              <i data-lucide="${iconName}"></i>
              <span title="${esc(item.relative_path)}">${esc(item.name)}</span>
            </div>
          </td>
          <td>${esc(item.type_label)}</td>
          <td>${esc(item.size_formatted)}</td>
          <td>${esc(item.modified_formatted)}</td>
          <td class="col-actions">
            <div class="row-actions">
              <button class="row-action-btn" data-act="open" title="Open"><i data-lucide="external-link"></i></button>
              <button class="row-action-btn" data-act="details" title="Details"><i data-lucide="info"></i></button>
              <button class="row-action-btn" data-act="rename" title="Rename"><i data-lucide="pencil"></i></button>
              <button class="row-action-btn" data-act="copy" title="Copy"><i data-lucide="copy"></i></button>
              <button class="row-action-btn" data-act="move" title="Move"><i data-lucide="folder-input"></i></button>
              <button class="row-action-btn danger" data-act="delete" title="Delete"><i data-lucide="trash-2"></i></button>
            </div>
          </td>
        `;

        tr.querySelector(".item-check").addEventListener("change", (e) => {
          e.stopPropagation();
          toggleItemSelection(item.relative_path, e.target.checked);
        });
        tr.querySelector(".file-name-cell").addEventListener("click", () => handleItemOpenOrNavigate(item));
        tr.addEventListener("contextmenu", (e) => showContextMenu(e, item));

        tr.querySelector('[data-act="open"]').addEventListener("click", () => openItemInWindows(item.relative_path));
        tr.querySelector('[data-act="details"]').addEventListener("click", () => inspectItem(item.relative_path));
        tr.querySelector('[data-act="rename"]').addEventListener("click", () => openRenameModal(item));
        tr.querySelector('[data-act="copy"]').addEventListener("click", () => openTransferModal([item.relative_path], "copy"));
        tr.querySelector('[data-act="move"]').addEventListener("click", () => openTransferModal([item.relative_path], "move"));
        tr.querySelector('[data-act="delete"]').addEventListener("click", () => openDeleteModal([item.relative_path], item.name));

        tbody.appendChild(tr);
      });
    } else {
      currentItems.forEach((item) => {
        const card = document.createElement("div");
        const iconName = getFileIcon(item);
        const isSel = selectedPaths.has(item.relative_path);
        card.className = `file-card${isSel ? " selected" : ""}`;
        card.setAttribute("data-item-path", item.relative_path);

        card.innerHTML = `
          <div class="file-card-top">
            <div class="file-card-icon ${item.is_dir ? "is-folder" : ""}"><i data-lucide="${iconName}"></i></div>
            <input type="checkbox" class="item-check" ${isSel ? "checked" : ""} aria-label="Select ${esc(item.name)}" />
          </div>
          <div class="file-card-name" title="${esc(item.name)}">${esc(item.name)}</div>
          <div class="file-card-meta">
            <span>${esc(item.type_label)}</span>
            <span>${esc(item.size_formatted)}</span>
          </div>
        `;

        card.querySelector(".item-check").addEventListener("click", (e) => e.stopPropagation());
        card.querySelector(".item-check").addEventListener("change", (e) => {
          toggleItemSelection(item.relative_path, e.target.checked);
        });
        card.addEventListener("dblclick", () => handleItemOpenOrNavigate(item));
        card.addEventListener("click", () => inspectItem(item.relative_path, false));
        card.addEventListener("contextmenu", (e) => showContextMenu(e, item));

        grid.appendChild(card);
      });
    }

    updateSelectionBar();
    window.Lumen.refreshIcons();
  }

  function renderPagination(page, pages) {
    const bar = document.getElementById("files-pagination");
    const info = document.getElementById("files-page-info");
    currentPage = page || 1;
    totalPages = pages || 1;
    bar.classList.toggle("hidden", totalPages <= 1);
    info.textContent = `Page ${currentPage} of ${totalPages}`;
    document.getElementById("files-prev-page").disabled = currentPage <= 1;
    document.getElementById("files-next-page").disabled = currentPage >= totalPages;
  }

  async function loadDirectory(subpath = currentPath, opts = {}) {
    const { push = true, page = 1, bypassCache = false } = opts;
    inSearchMode = false;
    selectedPaths.clear();
    document.getElementById("files-ai-banner").classList.add("hidden");
    updateClearButton();

    const params = new URLSearchParams({
      path: subpath,
      sort_by: sortBy,
      sort_dir: sortDir,
      page: String(page),
      page_size: String(PAGE_SIZE),
      refresh: bypassCache ? "1" : "0",
    });

    try {
      const data = await window.Lumen.apiFetch(`/api/files/list?${params.toString()}`);
      currentPath = data.current_path || "";
      currentPermittedRoot = data.permitted_root || "";
      if (push) pushHistory(currentPath);
      updateHistoryButtons();

      document.getElementById("files-address-input").value = currentPath;
      document.getElementById("files-root-label").textContent = currentPermittedRoot;
      document.getElementById("files-count-label").textContent = `${data.total_folders} folders, ${data.total_files} files`;

      renderBreadcrumbs(data.breadcrumbs);
      renderItems(data.items);
      renderPagination(data.page, data.total_pages);
      loadSidebarPlaces();
    } catch (err) {
      window.Lumen.showToast(err.message, "error");
    }
  }

  function stopPollingJob() {
    if (jobPollTimer) {
      clearInterval(jobPollTimer);
      jobPollTimer = null;
    }
    activeJobId = null;
    document.getElementById("files-job-banner").classList.add("hidden");
  }

  function monitorJob(jobId, onComplete) {
    stopPollingJob();
    activeJobId = jobId;
    const banner = document.getElementById("files-job-banner");
    const textEl = document.getElementById("files-job-text");
    const barEl = document.getElementById("files-job-bar");
    banner.classList.remove("hidden");
    barEl.style.width = "10%";
    textEl.textContent = "Starting background task...";

    jobPollTimer = setInterval(async () => {
      try {
        const res = await window.Lumen.apiFetch(`/api/files/jobs/${encodeURIComponent(jobId)}`);
        const job = res.job;
        textEl.textContent = job.message || "Working...";
        barEl.style.width = `${job.progress || (job.status === "running" ? 45 : 100)}%`;

        if (job.status === "completed" || job.status === "cancelled" || job.status === "failed") {
          stopPollingJob();
          if (job.status === "failed") {
            window.Lumen.showToast(job.error || "Background job failed", "error");
          } else if (onComplete) {
            onComplete(job);
          }
        }
      } catch {
        stopPollingJob();
      }
    }, 350);
  }

  async function runStandardSearch() {
    updateClearButton();
    if (!hasActiveFilters()) {
      loadDirectory(currentPath, { push: false });
      return;
    }

    inSearchMode = true;
    selectedPaths.clear();
    document.getElementById("files-ai-banner").classList.add("hidden");
    document.getElementById("files-pagination").classList.add("hidden");

    const sizePreset = document.getElementById("files-size-filter").value;
    const bounds = getSizeBounds(sizePreset);

    const payload = {
      query: document.getElementById("files-search-input").value.trim(),
      category: document.getElementById("files-type-filter").value,
      date_filter: document.getElementById("files-date-filter").value,
      date_from: document.getElementById("files-date-from").value,
      date_to: document.getElementById("files-date-to").value,
      min_size: bounds.min,
      max_size: bounds.max,
      extension: document.getElementById("files-custom-ext").value.trim(),
      sort_by: sortBy,
      sort_dir: sortDir,
      path: currentPath,
    };

    try {
      const startRes = await window.Lumen.apiFetch("/api/files/search/async", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      monitorJob(startRes.job_id, (job) => {
        const data = job.result || { items: [], count: 0 };
        document.getElementById("files-count-label").textContent =
          `${data.count} match(es)${data.truncated ? " (limit reached)" : ""}`;
        renderItems(data.items);
      });
    } catch (err) {
      window.Lumen.showToast(err.message, "error");
    }
  }

  async function runNaturalLanguageSearch() {
    const query = document.getElementById("files-search-input").value.trim();
    if (!query) {
      window.Lumen.showToast("Type a natural-language search like 'PDFs modified yesterday'", "info");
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
      document.getElementById("files-pagination").classList.add("hidden");

      const f = data.filters || {};
      const summary = [
        f.query ? `name="${f.query}"` : "",
        f.extension ? `ext=${f.extension}` : f.category ? `type=${f.category}` : "",
        f.date_filter ? `date=${f.date_filter}` : "",
      ]
        .filter(Boolean)
        .join(" • ");

      banner.textContent = `AI Filters: ${summary || "All files"} (${data.count} result${data.count === 1 ? "" : "s"})`;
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
    document.getElementById("files-size-filter").value = "";
    document.getElementById("files-custom-ext").value = "";
    document.getElementById("files-date-from").value = "";
    document.getElementById("files-date-to").value = "";
    document.getElementById("files-custom-date-row").classList.add("hidden");
    document.getElementById("files-ai-banner").classList.add("hidden");
    document.querySelectorAll("#files-quick-filters .side-filter-btn").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-quick-cat") === "");
    });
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

  async function revealItemInExplorer(relativePath) {
    try {
      await window.Lumen.apiFetch("/api/files/reveal", {
        method: "POST",
        body: JSON.stringify({ relative_path: relativePath }),
      });
    } catch (err) {
      window.Lumen.showToast(err.message, "error");
    }
  }

  async function inspectItem(relativePath, openPanel = true) {
    inspectedItemPath = relativePath;
    const panel = document.getElementById("files-inspector");
    if (openPanel) panel.classList.remove("hidden");
    if (panel.classList.contains("hidden")) return;

    const body = document.getElementById("files-inspector-body");
    const esc = window.Lumen.escapeHtml;
    body.innerHTML = `<div class="empty-state-mini">Loading details...</div>`;

    try {
      const res = await window.Lumen.apiFetch(`/api/files/details?path=${encodeURIComponent(relativePath)}`);
      const item = res.item;
      const iconName = getFileIcon(item);

      body.innerHTML = `
        <div class="inspector-hero">
          <div class="inspector-hero-icon"><i data-lucide="${iconName}"></i></div>
          <strong>${esc(item.name)}</strong>
          <span class="muted-text">${esc(item.type_label)}</span>
        </div>
        <div class="inspector-kv">
          <span class="inspector-k">Path</span><span class="inspector-v">${esc(item.relative_path || "Root")}</span>
          <span class="inspector-k">Size</span><span class="inspector-v">${esc(item.size_formatted)}</span>
          <span class="inspector-k">Modified</span><span class="inspector-v">${esc(item.modified_formatted)}</span>
          <span class="inspector-k">Created</span><span class="inspector-v">${esc(item.created_formatted)}</span>
          <span class="inspector-k">Access</span><span class="inspector-v">${item.readonly ? "Read-only" : "Read / Write"}</span>
          ${item.is_dir ? `<span class="inspector-k">Contents</span><span class="inspector-v">${item.child_count >= 0 ? item.child_count + " item(s)" : "Inaccessible"}</span>` : ""}
        </div>
        <div class="inspector-actions">
          <button class="btn btn-secondary btn-sm" id="insp-open-btn"><i data-lucide="external-link"></i><span>Open</span></button>
          <button class="btn btn-ghost btn-sm" id="insp-reveal-btn"><i data-lucide="folder-search"></i><span>Reveal in Explorer</span></button>
          <button class="btn btn-ghost btn-sm" id="insp-rename-btn"><i data-lucide="pencil"></i><span>Rename</span></button>
          <button class="btn btn-danger btn-sm" id="insp-delete-btn"><i data-lucide="trash-2"></i><span>Delete</span></button>
        </div>
      `;

      body.querySelector("#insp-open-btn").addEventListener("click", () => openItemInWindows(item.relative_path));
      body.querySelector("#insp-reveal-btn").addEventListener("click", () => revealItemInExplorer(item.relative_path));
      body.querySelector("#insp-rename-btn").addEventListener("click", () => openRenameModal(item));
      body.querySelector("#insp-delete-btn").addEventListener("click", () => openDeleteModal([item.relative_path], item.name));
      window.Lumen.refreshIcons();
    } catch (err) {
      body.innerHTML = `<div class="empty-state-mini">${esc(err.message)}</div>`;
    }
  }

  function showContextMenu(event, item) {
    event.preventDefault();
    contextTarget = item;
    const menu = document.getElementById("file-context-menu");
    menu.classList.remove("hidden");

    const x = Math.min(event.clientX, window.innerWidth - 210);
    const y = Math.min(event.clientY, window.innerHeight - 260);
    menu.style.left = `${x}px`;
    menu.style.top = `${y}px`;
    window.Lumen.refreshIcons();
  }

  function hideContextMenu() {
    document.getElementById("file-context-menu").classList.add("hidden");
  }

  function openNewFileModal() {
    window.Lumen.openModal({
      title: "Create New File",
      bodyHtml: `
        <div class="field-row">
          <label for="new-file-name">File Name</label>
          <input id="new-file-name" type="text" placeholder="notes.txt" />
        </div>
        <div class="field-row">
          <label for="new-file-content">Initial Content (optional)</label>
          <textarea id="new-file-content" rows="5" placeholder="Write initial text..."></textarea>
        </div>
      `,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: window.Lumen.closeModal },
        {
          label: "Create File",
          className: "btn btn-primary",
          onClick: async (btn, bodyEl) => {
            const name = bodyEl.querySelector("#new-file-name").value.trim();
            const content = bodyEl.querySelector("#new-file-content").value;
            if (!name) return;
            btn.disabled = true;
            try {
              await window.Lumen.apiFetch("/api/files/file", {
                method: "POST",
                body: JSON.stringify({ file_name: name, parent_path: currentPath, content }),
              });
              window.Lumen.closeModal();
              window.Lumen.showToast(`Created '${name}'`, "success");
              refresh(true);
            } catch (err) {
              btn.disabled = false;
              window.Lumen.showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  function openNewFolderModal() {
    window.Lumen.openModal({
      title: "Create New Folder",
      bodyHtml: `
        <div class="field-row">
          <label for="new-folder-name">Folder Name</label>
          <input id="new-folder-name" type="text" placeholder="College Projects" />
        </div>
      `,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: window.Lumen.closeModal },
        {
          label: "Create Folder",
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
              refresh(true);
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
              refresh(true);
            } catch (err) {
              btn.disabled = false;
              window.Lumen.showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  async function executeTransfer(items, mode, destDir, conflictPolicy, confirmReplace) {
    const useAsync = items.length > 2;
    const res = await window.Lumen.apiFetch("/api/files/batch", {
      method: "POST",
      body: JSON.stringify({
        operation: mode,
        items,
        dest_dir_path: destDir,
        conflict: conflictPolicy,
        confirm: confirmReplace,
        async: useAsync,
      }),
    });

    if (res.async && res.job_id) {
      monitorJob(res.job_id, (job) => {
        const r = job.result || {};
        window.Lumen.showToast(
          `${mode === "move" ? "Moved" : "Copied"} ${r.succeeded?.length || 0} item(s)`,
          r.failed?.length ? "info" : "success"
        );
        selectedPaths.clear();
        refresh(true);
      });
    } else {
      const okCount = res.succeeded?.length || 0;
      const failCount = res.failed?.length || 0;
      if (failCount) {
        window.Lumen.showToast(`${okCount} succeeded, ${failCount} failed: ${res.failed[0].error}`, "error");
      } else {
        window.Lumen.showToast(`${mode === "move" ? "Moved" : "Copied"} ${okCount} item(s)`, "success");
      }
      selectedPaths.clear();
      refresh(true);
    }
  }

  function openConflictModal(items, mode, destDir, conflicts) {
    const esc = window.Lumen.escapeHtml;
    const listHtml = conflicts.map((c) => `<li><code>${esc(c.name)}</code> (${esc(c.existing_type)})</li>`).join("");
    window.Lumen.openModal({
      title: "Destination Name Conflict",
      bodyHtml: `
        <p>${conflicts.length} item(s) already exist in <code>${esc(destDir || "Root")}</code>:</p>
        <ul class="guide-steps">${listHtml}</ul>
        <p class="muted-text">Choose how to resolve duplicate filenames:</p>
      `,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: window.Lumen.closeModal },
        {
          label: "Skip Duplicates",
          className: "btn btn-secondary",
          onClick: async () => {
            window.Lumen.closeModal();
            await executeTransfer(items, mode, destDir, "skip", false);
          },
        },
        {
          label: "Auto-Rename",
          className: "btn btn-primary",
          onClick: async () => {
            window.Lumen.closeModal();
            await executeTransfer(items, mode, destDir, "rename", false);
          },
        },
        {
          label: "Replace Existing",
          className: "btn btn-danger",
          onClick: async () => {
            window.Lumen.closeModal();
            await executeTransfer(items, mode, destDir, "replace", true);
          },
        },
      ],
    });
  }

  function openTransferModal(items, mode) {
    const esc = window.Lumen.escapeHtml;
    const isMove = mode === "move";
    const label = items.length === 1 ? `'${items[0]}'` : `${items.length} selected items`;

    window.Lumen.openModal({
      title: `${isMove ? "Move" : "Copy"} ${label}`,
      bodyHtml: `
        <div class="field-row">
          <label for="dest-dir-input">Destination Folder (relative to permitted root; blank = Root)</label>
          <input id="dest-dir-input" type="text" value="${esc(currentPath)}" placeholder="e.g. College Projects" />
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
              const chk = await window.Lumen.apiFetch("/api/files/conflicts", {
                method: "POST",
                body: JSON.stringify({ items, dest_dir_path: destDir }),
              });
              window.Lumen.closeModal();
              if (chk.has_conflicts) {
                openConflictModal(items, mode, destDir, chk.conflicts);
              } else {
                await executeTransfer(items, mode, destDir, "fail", false);
              }
            } catch (err) {
              btn.disabled = false;
              window.Lumen.showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  function openDeleteModal(items, singleLabel = "") {
    const esc = window.Lumen.escapeHtml;
    const previewList = items
      .slice(0, 8)
      .map((p) => `<li><code>${esc(p)}</code></li>`)
      .join("");
    const extra = items.length > 8 ? `<li class="muted-text">...and ${items.length - 8} more</li>` : "";

    window.Lumen.openModal({
      title: "Confirm Permanent Deletion",
      bodyHtml: `
        <p>Are you sure you want to permanently delete ${
          items.length === 1 ? `<strong>${esc(singleLabel || items[0])}</strong>` : `<strong>${items.length} selected items</strong>`
        }?</p>
        <ul class="guide-steps">${previewList}${extra}</ul>
      `,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: window.Lumen.closeModal },
        {
          label: "Delete Permanently",
          className: "btn btn-danger",
          onClick: async (btn) => {
            btn.disabled = true;
            try {
              const useAsync = items.length > 3;
              const res = await window.Lumen.apiFetch("/api/files/batch", {
                method: "POST",
                body: JSON.stringify({ operation: "delete", items, confirm: true, async: useAsync }),
              });
              window.Lumen.closeModal();
              if (res.async && res.job_id) {
                monitorJob(res.job_id, (job) => {
                  const r = job.result || {};
                  window.Lumen.showToast(`Deleted ${r.succeeded?.length || 0} item(s)`, "info");
                  selectedPaths.clear();
                  refresh(true);
                });
              } else {
                window.Lumen.showToast(`Deleted ${res.succeeded?.length || 0} item(s)`, "info");
                selectedPaths.clear();
                refresh(true);
              }
            } catch (err) {
              btn.disabled = false;
              window.Lumen.showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  function setFileView(mode) {
    viewMode = mode === "grid" ? "grid" : "list";
    localStorage.setItem("lumen_files_view", viewMode);
    document.getElementById("files-view-list-btn").classList.toggle("active", viewMode === "list");
    document.getElementById("files-view-grid-btn").classList.toggle("active", viewMode === "grid");
    renderItems(currentItems);
  }

  function toggleSortDir() {
    sortDir = sortDir === "asc" ? "desc" : "asc";
    const btn = document.getElementById("files-sort-dir-btn");
    btn.innerHTML = `<i data-lucide="${sortDir === "asc" ? "arrow-up-narrow-wide" : "arrow-down-wide-narrow"}"></i>`;
    window.Lumen.refreshIcons();
    refresh();
  }

  function refresh(bypassCache = false) {
    if (inSearchMode && hasActiveFilters()) {
      runStandardSearch();
    } else {
      loadDirectory(currentPath, { push: false, page: currentPage, bypassCache });
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    setFileView(viewMode);

    document.getElementById("files-back-btn").addEventListener("click", () => {
      if (navIndex > 0) {
        navIndex--;
        resetFiltersState();
        loadDirectory(navHistory[navIndex], { push: false });
      }
    });

    document.getElementById("files-forward-btn").addEventListener("click", () => {
      if (navIndex < navHistory.length - 1) {
        navIndex++;
        resetFiltersState();
        loadDirectory(navHistory[navIndex], { push: false });
      }
    });

    document.getElementById("files-up-btn").addEventListener("click", () => {
      if (!currentPath) return;
      const parts = currentPath.split("/");
      parts.pop();
      resetFiltersState();
      loadDirectory(parts.join("/"));
    });

    document.getElementById("files-refresh-btn").addEventListener("click", () => refresh(true));

    document.getElementById("files-address-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const target = document.getElementById("files-address-input").value.trim();
      resetFiltersState();
      loadDirectory(target);
    });

    document.getElementById("files-new-file-btn").addEventListener("click", openNewFileModal);
    document.getElementById("files-new-folder-btn").addEventListener("click", openNewFolderModal);
    document.getElementById("files-view-list-btn").addEventListener("click", () => setFileView("list"));
    document.getElementById("files-view-grid-btn").addEventListener("click", () => setFileView("grid"));

    document.getElementById("files-inspector-toggle-btn").addEventListener("click", () => {
      const panel = document.getElementById("files-inspector");
      panel.classList.toggle("hidden");
      if (!panel.classList.contains("hidden") && inspectedItemPath) {
        inspectItem(inspectedItemPath, true);
      }
    });
    document.getElementById("files-inspector-close").addEventListener("click", () => {
      document.getElementById("files-inspector").classList.add("hidden");
    });

    // Quick filters sidebar
    document.querySelectorAll("#files-quick-filters .side-filter-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cat = btn.getAttribute("data-quick-cat") || "";
        document.querySelectorAll("#files-quick-filters .side-filter-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        document.getElementById("files-type-filter").value = cat;
        runStandardSearch();
      });
    });

    // Sort controls
    document.getElementById("files-sort-by").addEventListener("change", (e) => {
      sortBy = e.target.value;
      refresh();
    });
    document.getElementById("files-sort-dir-btn").addEventListener("click", toggleSortDir);
    document.querySelectorAll(".sortable-th").forEach((th) => {
      th.addEventListener("click", () => {
        const col = th.getAttribute("data-sort-col");
        if (sortBy === col) {
          toggleSortDir();
        } else {
          sortBy = col;
          document.getElementById("files-sort-by").value = col;
          refresh();
        }
      });
    });

    // Search & filter triggers
    document.getElementById("files-nl-search-btn").addEventListener("click", runNaturalLanguageSearch);
    document.getElementById("files-search-input").addEventListener("input", () => {
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(runStandardSearch, 280);
    });
    document.getElementById("files-type-filter").addEventListener("change", runStandardSearch);
    document.getElementById("files-size-filter").addEventListener("change", runStandardSearch);
    document.getElementById("files-date-filter").addEventListener("change", (e) => {
      const isCustom = e.target.value === "custom";
      document.getElementById("files-custom-date-row").classList.toggle("hidden", !isCustom);
      if (!isCustom) runStandardSearch();
    });
    document.getElementById("files-apply-date-btn").addEventListener("click", runStandardSearch);
    document.getElementById("files-custom-ext").addEventListener("input", () => {
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(runStandardSearch, 280);
    });
    document.getElementById("files-clear-filters-btn").addEventListener("click", () => {
      resetFiltersState();
      loadDirectory(currentPath, { push: false });
    });

    // Selection bar
    document.getElementById("files-select-all").addEventListener("change", (e) => {
      const checked = e.target.checked;
      currentItems.forEach((it) => {
        if (checked) selectedPaths.add(it.relative_path);
        else selectedPaths.delete(it.relative_path);
      });
      syncSelectedClasses();
      updateSelectionBar();
    });
    document.getElementById("files-clear-selection-btn").addEventListener("click", () => {
      selectedPaths.clear();
      syncSelectedClasses();
      updateSelectionBar();
    });
    document.getElementById("files-batch-open-btn").addEventListener("click", async () => {
      const list = Array.from(selectedPaths).slice(0, 5);
      for (const p of list) {
        await openItemInWindows(p);
      }
    });
    document.getElementById("files-batch-copy-btn").addEventListener("click", () => {
      if (selectedPaths.size) openTransferModal(Array.from(selectedPaths), "copy");
    });
    document.getElementById("files-batch-move-btn").addEventListener("click", () => {
      if (selectedPaths.size) openTransferModal(Array.from(selectedPaths), "move");
    });
    document.getElementById("files-batch-delete-btn").addEventListener("click", () => {
      if (selectedPaths.size) openDeleteModal(Array.from(selectedPaths));
    });

    // Job cancellation
    document.getElementById("files-job-cancel-btn").addEventListener("click", async () => {
      if (!activeJobId) return;
      try {
        await window.Lumen.apiFetch(`/api/files/jobs/${encodeURIComponent(activeJobId)}/cancel`, { method: "POST" });
      } catch {
        stopPollingJob();
      }
    });

    // Pagination
    document.getElementById("files-prev-page").addEventListener("click", () => {
      if (currentPage > 1) loadDirectory(currentPath, { push: false, page: currentPage - 1 });
    });
    document.getElementById("files-next-page").addEventListener("click", () => {
      if (currentPage < totalPages) loadDirectory(currentPath, { push: false, page: currentPage + 1 });
    });

    // Context Menu
    document.addEventListener("click", hideContextMenu);
    document.querySelectorAll("#file-context-menu .ctx-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!contextTarget) return;
        const act = btn.getAttribute("data-ctx");
        const target = contextTarget;
        hideContextMenu();
        if (act === "open") handleItemOpenOrNavigate(target);
        else if (act === "reveal") revealItemInExplorer(target.relative_path);
        else if (act === "details") inspectItem(target.relative_path, true);
        else if (act === "rename") openRenameModal(target);
        else if (act === "copy") openTransferModal([target.relative_path], "copy");
        else if (act === "move") openTransferModal([target.relative_path], "move");
        else if (act === "delete") openDeleteModal([target.relative_path], target.name);
      });
    });
  });

  window.LumenFiles = {
    refresh: () => refresh(false),
    loadDirectory: (p) => loadDirectory(p),
  };
})();
