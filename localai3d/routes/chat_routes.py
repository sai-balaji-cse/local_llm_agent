"""Chat assistant and Ollama status routes."""

from flask import Blueprint, jsonify, request

from services import app_service, file_service, intent_service, ollama_service

chat_bp = Blueprint("chat", __name__, url_prefix="/api")


@chat_bp.get("/ollama/status")
def ollama_status():
    """Return current Ollama connection status and installed models."""
    return jsonify(ollama_service.check_connection())


@chat_bp.post("/chat")
def handle_chat():
    """Interpret natural-language user message and execute validated local action."""
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    history = data.get("history", [])

    if not message:
        return jsonify({"ok": False, "error": "Message cannot be empty."}), 400
    if not isinstance(history, list):
        history = []

    interpreted = intent_service.interpret_message(message, history)
    if not interpreted["ok"]:
        return jsonify({
            "ok": False,
            "intent": "error",
            "reply": interpreted["error"],
            "error": interpreted["error"],
            "action_result": None,
        }), 503

    intent = interpreted["intent"]
    params = interpreted["parameters"]
    reply = interpreted["reply"]
    action_result = None
    action_error = None

    try:
        if intent == "search_files":
            res = file_service.search_files(
                query=params.get("query", ""),
                category=params.get("category", ""),
                extension=params.get("extension", ""),
                date_filter=params.get("date_filter", ""),
                subpath=params.get("subpath", ""),
            )
            action_result = {"type": "files", "data": res}
            if res["count"] == 0:
                reply = "No matching files were found in your permitted directory."
            else:
                reply = f"Found {res['count']} matching item(s) in your permitted directory."

        elif intent == "list_files":
            res = file_service.list_directory(params.get("subpath", ""))
            action_result = {"type": "files", "data": res}
            reply = f"Listed {len(res['items'])} item(s) in {res['current_path'] or 'Root'}."

        elif intent == "create_folder":
            folder_name = params.get("folder_name", "").strip()
            if not folder_name:
                action_error = "Please specify a folder name to create."
            else:
                created = file_service.create_folder(
                    folder_name=folder_name,
                    parent_path=params.get("parent_path", ""),
                )
                action_result = {"type": "folder_created", "data": created}
                reply = f"Created folder '{created['name']}'."

        elif intent == "open_file":
            query = params.get("query", "").strip()
            if not query:
                action_error = "Please specify which file to open."
            else:
                matches = file_service.search_files(query=query, max_results=10)["items"]
                exact = [m for m in matches if m["name"].lower() == query.lower()]
                chosen = exact[0] if exact else (matches[0] if len(matches) == 1 else None)
                if chosen:
                    opened = file_service.open_item(chosen["relative_path"])
                    action_result = {"type": "file_opened", "data": chosen, "meta": opened}
                    reply = f"Opened '{chosen['name']}' with its default Windows application."
                elif matches:
                    action_result = {"type": "files", "data": {"items": matches, "count": len(matches)}}
                    reply = f"Found {len(matches)} matching files. Click one below to open it."
                else:
                    action_error = f"Could not find a file matching '{query}' in your permitted directory."

        elif intent == "launch_app":
            app_name = params.get("app_name", "").strip()
            if not app_name:
                action_error = "Please specify which application to launch."
            else:
                launched = app_service.launch_app(app_name)
                action_result = {"type": "app_launched", "data": launched["app"]}
                reply = f"Launched {launched['app']['name']}."

        elif intent == "compose_email":
            action_result = {
                "type": "email_draft",
                "data": {
                    "to": params.get("to", ""),
                    "subject": params.get("subject", ""),
                    "body": params.get("body", ""),
                },
            }

        elif intent == "help":
            reply = (
                "I can help you search and organize files in your permitted folder, "
                "open Windows applications (like Notepad, Calculator, or Chrome), "
                "draft or polish emails, and answer general questions."
            )

    except (ValueError, PermissionError, FileNotFoundError, FileExistsError, LookupError, OSError) as exc:
        action_error = str(exc)

    return jsonify({
        "ok": True,
        "intent": intent,
        "parameters": params,
        "reply": action_error if action_error else reply,
        "action_result": action_result,
        "action_error": action_error,
    })
