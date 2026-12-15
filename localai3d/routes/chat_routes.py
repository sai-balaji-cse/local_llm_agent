"""Chat assistant and Ollama status routes."""

from flask import Blueprint, jsonify, request

from services import app_service, file_service, intent_service, ollama_service

chat_bp = Blueprint("chat", __name__, url_prefix="/api")


def _find_best_file_match(query: str) -> tuple[dict | None, list[dict]]:
    """Locate an exact or single matching item inside the permitted root."""
    q = (query or "").strip()
    if not q:
        return None, []
    try:
        resolved, base_root = file_service.resolve_safe_path(q)
        if resolved.exists() and resolved != base_root:
            details = file_service.get_item_details(resolved.relative_to(base_root).as_posix())
            return details, [details]
    except (PermissionError, FileNotFoundError, OSError):
        pass

    matches = file_service.search_files(query=q, max_results=10)["items"]
    exact = [m for m in matches if m["name"].lower() == q.lower()]
    if len(exact) == 1:
        return exact[0], matches
    if len(matches) == 1:
        return matches[0], matches
    return None, matches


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
            reply = f"Listed {res['total_items']} item(s) in {res['current_path'] or 'Root'}."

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

        elif intent == "create_file":
            file_name = params.get("file_name", "").strip()
            if not file_name:
                action_error = "Please specify a file name to create."
            else:
                created = file_service.create_file(
                    file_name=file_name,
                    parent_path=params.get("parent_path", ""),
                    content=params.get("content", ""),
                )
                action_result = {"type": "file_created", "data": created}
                reply = f"Created file '{created['name']}'."

        elif intent == "open_file":
            query = params.get("query", "").strip()
            if not query:
                action_error = "Please specify which file to open."
            else:
                chosen, matches = _find_best_file_match(query)
                if chosen:
                    opened = file_service.open_item(chosen["relative_path"])
                    action_result = {"type": "file_opened", "data": chosen, "meta": opened}
                    reply = f"Opened '{chosen['name']}' with its default Windows application."
                elif matches:
                    action_result = {"type": "files", "data": {"items": matches, "count": len(matches)}}
                    reply = f"Found {len(matches)} matching files. Click one below to open it."
                else:
                    action_error = f"Could not find a file matching '{query}' in your permitted directory."

        elif intent in {"move_item", "copy_item"}:
            source_q = params.get("source", "").strip()
            dest_dir = params.get("dest_dir", "").strip()
            if not source_q:
                action_error = "Please specify which file or folder to transfer."
            else:
                chosen, matches = _find_best_file_match(source_q)
                if chosen:
                    conflicts = file_service.check_conflicts([chosen["relative_path"]], dest_dir)
                    op_name = "move" if intent == "move_item" else "copy"
                    action_result = {
                        "type": "confirm_operation",
                        "data": {
                            "operation": op_name,
                            "source_path": chosen["relative_path"],
                            "source_name": chosen["name"],
                            "dest_dir_path": dest_dir,
                            "has_conflict": conflicts["has_conflicts"],
                        },
                    }
                    reply = (
                        f"Preview ready: {op_name} '{chosen['name']}' to "
                        f"'{dest_dir or 'Root'}'. Confirm below to proceed."
                    )
                elif matches:
                    action_result = {"type": "files", "data": {"items": matches, "count": len(matches)}}
                    reply = f"Found {len(matches)} matching items. Use File Browsing to select the exact item."
                else:
                    action_error = f"Could not find '{source_q}' in your permitted directory."

        elif intent == "rename_item":
            source_q = params.get("source", "").strip()
            new_name = params.get("new_name", "").strip()
            if not source_q or not new_name:
                action_error = "Please specify both the item and its new name."
            else:
                chosen, matches = _find_best_file_match(source_q)
                if chosen:
                    action_result = {
                        "type": "confirm_operation",
                        "data": {
                            "operation": "rename",
                            "source_path": chosen["relative_path"],
                            "source_name": chosen["name"],
                            "new_name": new_name,
                        },
                    }
                    reply = f"Preview ready: rename '{chosen['name']}' to '{new_name}'. Confirm below to proceed."
                elif matches:
                    action_result = {"type": "files", "data": {"items": matches, "count": len(matches)}}
                    reply = f"Found {len(matches)} matching items. Please clarify which item to rename."
                else:
                    action_error = f"Could not find '{source_q}' in your permitted directory."

        elif intent == "delete_item":
            target_q = params.get("target", "").strip()
            if not target_q:
                action_error = "Please specify which file or folder you want to delete."
            else:
                chosen, matches = _find_best_file_match(target_q)
                if chosen:
                    action_result = {
                        "type": "confirm_operation",
                        "data": {
                            "operation": "delete",
                            "source_path": chosen["relative_path"],
                            "source_name": chosen["name"],
                            "is_dir": chosen["is_dir"],
                        },
                    }
                    reply = f"Confirmation required before deleting '{chosen['name']}'."
                elif matches:
                    action_result = {"type": "files", "data": {"items": matches, "count": len(matches)}}
                    reply = f"Found {len(matches)} matching items. Review them in File Browsing before deleting."
                else:
                    action_error = f"Could not find '{target_q}' in your permitted directory."

        elif intent == "launch_app":
            app_name = params.get("app_name", "").strip()
            if not app_name:
                action_error = "Please specify which application to launch."
            else:
                launched = app_service.launch_app(app_name)
                action_result = {"type": "app_launched", "data": launched["app"]}
                reply = f"Launched {launched['app']['name']}."

        elif intent == "find_app":
            query = params.get("query", "").strip()
            matches = app_service.search_apps(query)[:8]
            action_result = {"type": "apps", "data": {"apps": matches, "query": query}}
            if matches:
                reply = f"Found {len(matches)} matching application(s)."
            else:
                reply = f"No installed or allowlisted application matched '{query}'."

        elif intent == "compose_email":
            action_result = {
                "type": "email_draft",
                "data": {
                    "to": params.get("to", ""),
                    "cc": params.get("cc", ""),
                    "bcc": params.get("bcc", ""),
                    "subject": params.get("subject", ""),
                    "body": params.get("body", ""),
                },
            }

        elif intent == "help":
            reply = (
                "I can search, browse, create, organize, and open files in your permitted directory, "
                "find or launch Windows applications (e.g. 'Open Chrome', 'Find Notepad'), "
                "and draft or polish emails for your review."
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
