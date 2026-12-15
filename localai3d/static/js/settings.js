/* ==========================================================================
   Module 5: Settings & Preferences
   ========================================================================== */

(function () {
  async function loadSettings() {
    try {
      const data = await window.Lumen.apiFetch("/api/settings");
      const s = data.settings || {};

      document.getElementById("setting-ollama-url").value = s.ollama_base_url || "http://localhost:11434";
      document.getElementById("setting-ollama-model").value = s.ollama_model || "llama3.2";
      document.getElementById("setting-permitted-root").value = s.permitted_root || "";

      const extraRoots = (s.permitted_roots || []).filter(
        (r) => r.toLowerCase() !== (s.permitted_root || "").toLowerCase()
      );
      document.getElementById("setting-additional-roots").value = extraRoots.join("\n");

      const presetsRow = document.getElementById("setting-root-presets");
      presetsRow.innerHTML = `<span class="muted-text">Quick presets:</span>`;
      (data.presets || []).forEach((preset) => {
        const btn = document.createElement("button");
        btn.className = "btn btn-ghost btn-xs";
        btn.type = "button";
        btn.textContent = preset.label;
        btn.title = preset.path;
        btn.addEventListener("click", () => {
          document.getElementById("setting-permitted-root").value = preset.path;
        });
        presetsRow.appendChild(btn);
      });

      const emailStatus = data.email_status || {};
      const emailEl = document.getElementById("setting-email-status-text");
      emailEl.textContent = emailStatus.configured
        ? `Configured for ${emailStatus.sender_hint} (${emailStatus.smtp_host}:${emailStatus.smtp_port})`
        : "Not configured. Add EMAIL_ADDRESS and EMAIL_APP_PASSWORD in .env.";

      populateInstalledModels();
    } catch (err) {
      window.Lumen.showToast(err.message, "error");
    }
  }

  async function populateInstalledModels() {
    const select = document.getElementById("setting-installed-models");
    const statusMsg = document.getElementById("setting-ollama-test-msg");
    const status = await window.Lumen.checkOllamaStatus();

    select.innerHTML = `<option value="">Installed models...</option>`;
    if (status.connected && Array.isArray(status.models)) {
      status.models.forEach((modelName) => {
        const opt = document.createElement("option");
        opt.value = modelName;
        opt.textContent = modelName;
        select.appendChild(opt);
      });
      statusMsg.textContent = `Connected (${status.models.length} model${status.models.length === 1 ? "" : "s"} found)`;
    } else {
      statusMsg.textContent = status.error || "Ollama unreachable";
    }
  }

  async function saveSettings() {
    const btn = document.getElementById("settings-save-btn");
    btn.disabled = true;
    try {
      const primaryRoot = document.getElementById("setting-permitted-root").value.trim();
      const additionalRaw = document.getElementById("setting-additional-roots").value;
      const additionalRoots = additionalRaw
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean);

      const payload = {
        ollama_base_url: document.getElementById("setting-ollama-url").value.trim(),
        ollama_model: document.getElementById("setting-ollama-model").value.trim(),
        permitted_root: primaryRoot,
        permitted_roots: [primaryRoot, ...additionalRoots],
      };
      const res = await window.Lumen.apiFetch("/api/settings", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      document.getElementById("active-model-label").textContent = res.settings.ollama_model;
      window.Lumen.showToast("Settings saved", "success");
      await window.Lumen.checkOllamaStatus();
    } catch (err) {
      window.Lumen.showToast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("setting-installed-models").addEventListener("change", (e) => {
      if (e.target.value) {
        document.getElementById("setting-ollama-model").value = e.target.value;
      }
    });

    document.getElementById("setting-test-ollama-btn").addEventListener("click", populateInstalledModels);
    document.getElementById("settings-save-btn").addEventListener("click", saveSettings);
  });

  window.LumenSettings = { load: loadSettings };
})();
