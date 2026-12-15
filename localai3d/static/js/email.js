/* ==========================================================================
   Module 4: Email Assistant
   ========================================================================== */

(function () {
  async function refreshStatus() {
    const badge = document.getElementById("email-config-badge");
    const text = document.getElementById("email-config-text");
    try {
      const data = await window.Lumen.apiFetch("/api/email/status");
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

  function openDraft(draft) {
    if (draft.to !== undefined) document.getElementById("email-to").value = draft.to || "";
    if (draft.cc !== undefined) document.getElementById("email-cc").value = draft.cc || "";
    if (draft.bcc !== undefined) document.getElementById("email-bcc").value = draft.bcc || "";
    if (draft.cc || draft.bcc) {
      document.getElementById("email-cc-bcc-wrap").classList.remove("hidden");
    }
    if (draft.subject !== undefined) document.getElementById("email-subject").value = draft.subject || "";
    if (draft.body !== undefined) document.getElementById("email-body").value = draft.body || "";
    window.Lumen.navigateTo("email");
  }

  function openGuideModal() {
    window.Lumen.openModal({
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
      buttons: [{ label: "Got it", className: "btn btn-primary", onClick: window.Lumen.closeModal }],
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
      const res = await window.Lumen.apiFetch("/api/email/ai", {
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
      statusEl.textContent = "Draft updated. Review carefully before sending.";
    } catch (err) {
      statusEl.className = "inline-status error";
      statusEl.textContent = err.message;
    } finally {
      buttons.forEach((b) => (b.disabled = false));
    }
  }

  function openPreviewModal() {
    const to = document.getElementById("email-to").value.trim();
    const cc = document.getElementById("email-cc").value.trim();
    const bcc = document.getElementById("email-bcc").value.trim();
    const subject = document.getElementById("email-subject").value.trim();
    const body = document.getElementById("email-body").value.trim();
    const esc = window.Lumen.escapeHtml;

    if (!to || !subject || !body) {
      window.Lumen.showToast("Please fill in recipient, subject, and message before previewing.", "error");
      return;
    }

    window.Lumen.openModal({
      title: "Preview & Confirm Email",
      bodyHtml: `
        <div class="field-row"><label>To</label><div>${esc(to)}</div></div>
        ${cc ? `<div class="field-row"><label>CC</label><div>${esc(cc)}</div></div>` : ""}
        ${bcc ? `<div class="field-row"><label>BCC</label><div>${esc(bcc)}</div></div>` : ""}
        <div class="field-row"><label>Subject</label><div><strong>${esc(subject)}</strong></div></div>
        <div class="field-row"><label>Message</label><div class="preview-box">${esc(body)}</div></div>
        <p class="muted-text">No email is ever sent automatically. Click Confirm &amp; Send below to deliver via Gmail SMTP.</p>
      `,
      buttons: [
        { label: "Back to Edit", className: "btn btn-ghost", onClick: window.Lumen.closeModal },
        {
          label: "Confirm & Send",
          className: "btn btn-primary",
          onClick: async (btn) => {
            btn.disabled = true;
            btn.textContent = "Sending...";
            try {
              await window.Lumen.apiFetch("/api/email/send", {
                method: "POST",
                body: JSON.stringify({ to, cc, bcc, subject, body, confirmed: true }),
              });
              window.Lumen.closeModal();
              window.Lumen.showToast(`Email sent to ${to}`, "success");
            } catch (err) {
              btn.disabled = false;
              btn.textContent = "Confirm & Send";
              window.Lumen.showToast(err.message, "error");
            }
          },
        },
      ],
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("email-guide-btn").addEventListener("click", openGuideModal);
    const settingsGuideBtn = document.getElementById("settings-email-guide-btn");
    if (settingsGuideBtn) settingsGuideBtn.addEventListener("click", openGuideModal);

    document.getElementById("email-toggle-cc-btn").addEventListener("click", () => {
      document.getElementById("email-cc-bcc-wrap").classList.toggle("hidden");
    });

    document.getElementById("email-ai-generate-btn").addEventListener("click", () => runEmailAi("generate"));
    document.querySelectorAll(".email-refine-btn").forEach((btn) => {
      btn.addEventListener("click", () => runEmailAi(btn.getAttribute("data-mode")));
    });

    document.getElementById("email-clear-btn").addEventListener("click", () => {
      document.getElementById("email-to").value = "";
      document.getElementById("email-cc").value = "";
      document.getElementById("email-bcc").value = "";
      document.getElementById("email-subject").value = "";
      document.getElementById("email-body").value = "";
      document.getElementById("email-ai-status").classList.add("hidden");
    });

    document.getElementById("email-preview-btn").addEventListener("click", openPreviewModal);
    refreshStatus();
  });

  window.LumenEmail = { refreshStatus, openDraft, openGuideModal };
})();
