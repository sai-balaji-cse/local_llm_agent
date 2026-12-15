"""Email Assistant API routes."""

from flask import Blueprint, jsonify, request

from services import email_service, intent_service

email_bp = Blueprint("email", __name__, url_prefix="/api/email")


@email_bp.get("/status")
def email_status():
    """Return non-sensitive Gmail SMTP configuration status."""
    return jsonify({"ok": True, **email_service.get_email_config_status()})


@email_bp.post("/ai")
def email_ai_assist():
    """Generate, rewrite, shorten, or improve an email draft using local Ollama."""
    data = request.get_json(silent=True) or {}
    mode = str(data.get("mode", "generate")).strip().lower()
    prompt = str(data.get("prompt", "")).strip()
    subject = str(data.get("subject", "")).strip()
    body = str(data.get("body", "")).strip()

    if mode == "generate" and not prompt:
        return jsonify({"ok": False, "error": "Describe what the email should say."}), 400
    if mode != "generate" and not body:
        return jsonify({"ok": False, "error": "Write or generate an email body before refining it."}), 400

    res = intent_service.generate_or_refine_email(
        prompt=prompt,
        mode=mode,
        current_subject=subject,
        current_body=body,
    )
    if not res["ok"]:
        return jsonify({"ok": False, "error": res["error"]}), 503

    return jsonify({"ok": True, "subject": res["subject"], "body": res["body"]})


@email_bp.post("/send")
def send_email():
    """Send an email through Gmail SMTP only after explicit confirmation."""
    data = request.get_json(silent=True) or {}
    try:
        res = email_service.send_email(
            to_address=str(data.get("to", "")),
            cc_address=str(data.get("cc", "")),
            bcc_address=str(data.get("bcc", "")),
            subject=str(data.get("subject", "")),
            body=str(data.get("body", "")),
            confirmed=data.get("confirmed") is True,
        )
        return jsonify({"ok": True, **res})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
