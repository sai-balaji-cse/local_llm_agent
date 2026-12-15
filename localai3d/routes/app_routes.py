"""Application Browsing & Launching API routes."""

from flask import Blueprint, jsonify, request

from services import app_service, intent_service

app_bp = Blueprint("apps", __name__, url_prefix="/api/apps")


@app_bp.get("")
def get_apps():
    """List built-in, discovered Windows, and custom applications with optional search/sort."""
    query = request.args.get("query", "")
    category = request.args.get("category", "")
    sort = request.args.get("sort", "name_asc")
    force_refresh = request.args.get("refresh", "0") == "1"
    apps = app_service.list_apps(
        query=query,
        category=category,
        sort=sort,
        include_discovered=True,
        force_refresh=force_refresh,
    )
    recent = app_service.get_recent_apps()
    return jsonify({"ok": True, "apps": apps, "recent": recent})


@app_bp.post("/launch")
def launch_app():
    """Launch a validated application by ID or name."""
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
    """Launch a validated app from natural language (used by AI/chat flows)."""
    data = request.get_json(silent=True) or {}
    command = str(data.get("command", "")).strip()
    if not command:
        return jsonify({"ok": False, "error": "Please enter an application command."}), 400

    direct_match = app_service.find_matching_app(command)
    target_name = direct_match["id"] if direct_match else ""

    if not target_name:
        interpreted = intent_service.interpret_message(command)
        if not interpreted["ok"]:
            return jsonify({
                "ok": False,
                "error": (
                    f"Could not match '{command}' to a recognized app, and Ollama is unavailable "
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
                "Browse available apps or add a custom shortcut in App Browsing."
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
