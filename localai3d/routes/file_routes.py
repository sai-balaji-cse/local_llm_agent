"""Smart File Manager API routes."""

from flask import Blueprint, jsonify, request

from services import file_service, intent_service

file_bp = Blueprint("files", __name__, url_prefix="/api/files")


@file_bp.get("/list")
def list_files():
    """List directory contents inside permitted root."""
    subpath = request.args.get("path", "")
    try:
        return jsonify({"ok": True, **file_service.list_directory(subpath)})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (FileNotFoundError, NotADirectoryError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@file_bp.get("/search")
def search_files():
    """Search files by name, category/extension, and date filter."""
    query = request.args.get("query", "")
    category = request.args.get("category", "")
    extension = request.args.get("extension", "")
    date_filter = request.args.get("date_filter", "")
    subpath = request.args.get("path", "")
    try:
        res = file_service.search_files(
            query=query,
            category=category,
            extension=extension,
            date_filter=date_filter,
            subpath=subpath,
        )
        return jsonify({"ok": True, **res})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@file_bp.post("/nl-search")
def nl_search_files():
    """Translate natural-language file query with Ollama, then run validated Python search."""
    data = request.get_json(silent=True) or {}
    nl_query = str(data.get("query", "")).strip()
    subpath = str(data.get("path", "")).strip()
    if not nl_query:
        return jsonify({"ok": False, "error": "Please enter a natural-language search query."}), 400

    parsed = intent_service.parse_file_search_query(nl_query)
    if not parsed["ok"]:
        return jsonify({"ok": False, "error": parsed["error"]}), 503

    filters = parsed["filters"]
    try:
        res = file_service.search_files(
            query=filters.get("query", ""),
            category=filters.get("category", ""),
            extension=filters.get("extension", ""),
            date_filter=filters.get("date_filter", ""),
            subpath=subpath,
        )
        return jsonify({"ok": True, "filters": filters, **res})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403


@file_bp.post("/folder")
def create_folder():
    """Create a folder inside the permitted directory."""
    data = request.get_json(silent=True) or {}
    try:
        item = file_service.create_folder(
            folder_name=str(data.get("folder_name", "")),
            parent_path=str(data.get("parent_path", "")),
        )
        return jsonify({"ok": True, "item": item})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (ValueError, FileExistsError, NotADirectoryError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@file_bp.post("/rename")
def rename_item():
    """Rename a file or folder."""
    data = request.get_json(silent=True) or {}
    try:
        item = file_service.rename_item(
            relative_path=str(data.get("relative_path", "")),
            new_name=str(data.get("new_name", "")),
        )
        return jsonify({"ok": True, "item": item})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (ValueError, FileNotFoundError, FileExistsError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@file_bp.post("/copy")
def copy_item():
    """Copy a file or folder inside the permitted root."""
    data = request.get_json(silent=True) or {}
    try:
        item = file_service.copy_item(
            source_path=str(data.get("source_path", "")),
            dest_dir_path=str(data.get("dest_dir_path", "")),
        )
        return jsonify({"ok": True, "item": item})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (ValueError, FileNotFoundError, FileExistsError, NotADirectoryError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@file_bp.post("/move")
def move_item():
    """Move a file or folder inside the permitted root."""
    data = request.get_json(silent=True) or {}
    try:
        item = file_service.move_item(
            source_path=str(data.get("source_path", "")),
            dest_dir_path=str(data.get("dest_dir_path", "")),
        )
        return jsonify({"ok": True, "item": item})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (ValueError, FileNotFoundError, FileExistsError, NotADirectoryError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@file_bp.post("/delete")
def delete_item():
    """Delete a file or folder only with explicit confirmation."""
    data = request.get_json(silent=True) or {}
    try:
        res = file_service.delete_item(
            relative_path=str(data.get("relative_path", "")),
            confirm=data.get("confirm") is True,
        )
        return jsonify({"ok": True, **res})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (ValueError, FileNotFoundError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@file_bp.post("/open")
def open_item():
    """Open a file using its default Windows application."""
    data = request.get_json(silent=True) or {}
    try:
        res = file_service.open_item(str(data.get("relative_path", "")))
        return jsonify({"ok": True, **res})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (FileNotFoundError, OSError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@file_bp.get("/presets")
def get_presets():
    """Return available safe root directory presets."""
    return jsonify({"ok": True, "presets": file_service.list_root_presets()})
