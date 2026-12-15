"""Application Launcher API routes."""

from flask import Blueprint, jsonify, request

from services import app_service, intent_service

app_bp = Blueprint("apps", __name__, url_prefix="/api/apps")


@app_bp.get("")
def get_apps():
    """List built-in and custom allowlisted Windows applications."""
    return jsonify({"ok": True, "apps": app_service.list_apps()})


@app_bp.post("/launch")
def launch_app():
    """Launch an allowlisted application by ID or name."""
    data = request.get_json(silent=True) or {}
    identifier = str(data.get("app_id") or data.get("query") or "").strip()
    if not identifier:
        return jsonify({"ok": False, "error": "Application identifier is required."}), 400

    try:
        res = app_service.launch_app(identifier)
        return jsonify({"ok": True, **res})
    except (LookupError, FileNotFoundError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except OSError as exc:
        return jsonify({"ok": False, "error": f"Failed to launch application: {exc}"}), 500


@app_bp.post("/nl-launch")
def nl_launch_app():
    """Launch an allowlisted app from natural language."""
    data = request.get_json(silent=True) or {}
    command = str(data.get("command", "")).strip()
    if not command:
        return jsonify({"ok": False, "error": "Please enter an application command."}), 400

    # Try direct deterministic allowlist match first for speed & offline reliability
    direct_match = app_service.find_matching_app(command)
    target_name = direct_match["id"] if direct_match else ""

    if not target_name:
        interpreted = intent_service.interpret_message(command)
        if not interpreted["ok"]:
            return jsonify({
                "ok": False,
                "error": (
                    f"Could not match '{command}' to an allowed app, and Ollama is unavailable "
                    f"({interpreted['error']})."
                ),
            }), 404
        if interpreted["intent"] == "launch_app":
            target_name = interpreted["parameters"].get("app_name", "")

    if not target_name:
        return jsonify({
            "ok": False,
            "error": (
                f"Could not identify a permitted application from '{command}'. "
                "Choose one from the list or add a custom shortcut."
            ),
        }), 404

    try:
        res = app_service.launch_app(target_name)
        return jsonify({"ok": True, **res})
    except (LookupError, FileNotFoundError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except OSError as exc:
        return jsonify({"ok": False, "error": f"Failed to launch application: {exc}"}), 500


@app_bp.post("/custom")
def add_custom_app():
    """Add a validated custom Windows application shortcut."""
    data = request.get_json(silent=True) or {}
    try:
        created = app_service.add_custom_app(
            name=str(data.get("name", "")),
            executable_path=str(data.get("executable", "")),
            aliases=str(data.get("aliases", "")),
        )
        return jsonify({"ok": True, "app": created})
    except (ValueError, FileNotFoundError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app_bp.delete("/custom/<app_id>")
def delete_custom_app(app_id: str):
    """Remove a user-added custom shortcut."""
    removed = app_service.remove_custom_app(app_id)
    if not removed:
        return jsonify({"ok": False, "error": "Custom application not found."}), 404
    return jsonify({"ok": True})
