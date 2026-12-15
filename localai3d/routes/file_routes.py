"""Smart File Manager API routes."""

from pathlib import Path
from flask import Blueprint, jsonify, request

from config import load_user_settings, save_user_settings
from services import file_service, intent_service

file_bp = Blueprint("files", __name__, url_prefix="/api/files")


def _parse_optional_int(raw: str | None) -> int | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return int(raw)
    except ValueError:
        return None


@file_bp.get("/list")
def list_files():
    """List directory contents inside permitted root with sorting and pagination."""
    subpath = request.args.get("path", "")
    sort_by = request.args.get("sort_by", "name")
    sort_dir = request.args.get("sort_dir", "asc")
    page = _parse_optional_int(request.args.get("page")) or 1
    page_size = _parse_optional_int(request.args.get("page_size")) or 200
    use_cache = request.args.get("refresh", "0") != "1"
    try:
        return jsonify({
            "ok": True,
            **file_service.list_directory(
                subpath=subpath,
                sort_by=sort_by,
                sort_dir=sort_dir,
                page=page,
                page_size=page_size,
                use_cache=use_cache,
            ),
        })
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (FileNotFoundError, NotADirectoryError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@file_bp.get("/search")
def search_files():
    """Search files by name, category/extension, date range, and size."""
    try:
        res = file_service.search_files(
            query=request.args.get("query", ""),
            category=request.args.get("category", ""),
            extension=request.args.get("extension", ""),
            date_filter=request.args.get("date_filter", ""),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
            min_size=_parse_optional_int(request.args.get("min_size")),
            max_size=_parse_optional_int(request.args.get("max_size")),
            sort_by=request.args.get("sort_by", "modified"),
            sort_dir=request.args.get("sort_dir", "desc"),
            subpath=request.args.get("path", ""),
        )
        return jsonify({"ok": True, **res})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@file_bp.post("/search/async")
def start_async_search():
    """Start a background recursive search job that supports progress & cancellation."""
    data = request.get_json(silent=True) or {}
    subpath = str(data.get("path", "")).strip()
    try:
        target, _ = file_service.resolve_safe_path(subpath)
        if not target.exists() or not target.is_dir():
            return jsonify({"ok": False, "error": "Search directory does not exist."}), 404
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403

    job_id = file_service.start_background_search({
        "query": str(data.get("query", "")),
        "category": str(data.get("category", "")),
        "extension": str(data.get("extension", "")),
        "date_filter": str(data.get("date_filter", "")),
        "date_from": str(data.get("date_from", "")),
        "date_to": str(data.get("date_to", "")),
        "min_size": _parse_optional_int(data.get("min_size")),
        "max_size": _parse_optional_int(data.get("max_size")),
        "sort_by": str(data.get("sort_by", "modified")),
        "sort_dir": str(data.get("sort_dir", "desc")),
        "subpath": subpath,
    })
    return jsonify({"ok": True, "job_id": job_id})


@file_bp.get("/jobs/<job_id>")
def get_file_job(job_id: str):
    """Get progress or completion result of a background file job."""
    job = file_service.get_job_status(job_id)
    if not job:
        return jsonify({"ok": False, "error": "Job not found."}), 404
    return jsonify({"ok": True, "job": job})


@file_bp.post("/jobs/<job_id>/cancel")
def cancel_file_job(job_id: str):
    """Cancel a running background file job."""
    cancelled = file_service.cancel_job(job_id)
    if not cancelled:
        return jsonify({"ok": False, "error": "Job not found."}), 404
    return jsonify({"ok": True, "cancelled": True})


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


@file_bp.post("/file")
def create_file():
    """Create a new file inside the permitted directory."""
    data = request.get_json(silent=True) or {}
    try:
        item = file_service.create_file(
            file_name=str(data.get("file_name", "")),
            parent_path=str(data.get("parent_path", "")),
            content=str(data.get("content", "")),
            conflict=str(data.get("conflict", "fail")),
        )
        return jsonify({"ok": True, "item": item})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (ValueError, FileExistsError, NotADirectoryError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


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
    conflict = str(data.get("conflict", "fail"))
    if conflict == "replace" and data.get("confirm") is not True:
        return jsonify({"ok": False, "error": "Explicit confirmation is required to replace existing files."}), 400
    try:
        item = file_service.copy_item(
            source_path=str(data.get("source_path", "")),
            dest_dir_path=str(data.get("dest_dir_path", "")),
            conflict=conflict,
        )
        return jsonify({"ok": True, "item": item})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (ValueError, FileNotFoundError, FileExistsError, NotADirectoryError, IsADirectoryError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@file_bp.post("/move")
def move_item():
    """Move a file or folder inside the permitted root."""
    data = request.get_json(silent=True) or {}
    conflict = str(data.get("conflict", "fail"))
    if conflict == "replace" and data.get("confirm") is not True:
        return jsonify({"ok": False, "error": "Explicit confirmation is required to replace existing files."}), 400
    try:
        item = file_service.move_item(
            source_path=str(data.get("source_path", "")),
            dest_dir_path=str(data.get("dest_dir_path", "")),
            conflict=conflict,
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


@file_bp.post("/conflicts")
def check_conflicts():
    """Detect destination collisions before copy or move."""
    data = request.get_json(silent=True) or {}
    items = data.get("items") or []
    dest_dir_path = str(data.get("dest_dir_path", ""))
    if not isinstance(items, list):
        return jsonify({"ok": False, "error": "Invalid items list."}), 400
    try:
        res = file_service.check_conflicts([str(i) for i in items], dest_dir_path)
        return jsonify({"ok": True, **res})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except NotADirectoryError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@file_bp.post("/batch")
def batch_file_operation():
    """Perform copy, move, or delete across multiple selected items."""
    data = request.get_json(silent=True) or {}
    operation = str(data.get("operation", "")).strip().lower()
    items = data.get("items") or []
    dest_dir_path = str(data.get("dest_dir_path", ""))
    conflict = str(data.get("conflict", "fail"))
    confirm = data.get("confirm") is True
    run_async = data.get("async") is True

    if not isinstance(items, list) or not items:
        return jsonify({"ok": False, "error": "Please select at least one item."}), 400

    clean_items = [str(i) for i in items]
    if run_async:
        if operation == "delete" and not confirm:
            return jsonify({"ok": False, "error": "Explicit confirmation is required before deleting files."}), 400
        if operation in {"copy", "move"} and conflict == "replace" and not confirm:
            return jsonify({"ok": False, "error": "Explicit confirmation is required before replacing existing files."}), 400
        job_id = file_service.start_background_batch(
            operation=operation,
            items=clean_items,
            dest_dir_path=dest_dir_path,
            conflict=conflict,
            confirm=confirm,
        )
        return jsonify({"ok": True, "async": True, "job_id": job_id})

    try:
        res = file_service.batch_operation(
            operation=operation,
            items=clean_items,
            dest_dir_path=dest_dir_path,
            conflict=conflict,
            confirm=confirm,
        )
        return jsonify({"ok": True, **res})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@file_bp.get("/details")
def get_item_details():
    """Return extended metadata for a file or folder."""
    relative_path = request.args.get("path", "")
    try:
        details = file_service.get_item_details(relative_path)
        return jsonify({"ok": True, "item": details})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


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


@file_bp.post("/reveal")
def reveal_item():
    """Reveal a file or folder in Windows File Explorer."""
    data = request.get_json(silent=True) or {}
    try:
        res = file_service.reveal_item(str(data.get("relative_path", "")))
        return jsonify({"ok": True, **res})
    except PermissionError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403
    except (FileNotFoundError, OSError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@file_bp.get("/presets")
def get_presets():
    """Return available safe root directory presets."""
    return jsonify({"ok": True, "presets": file_service.list_root_presets()})


@file_bp.post("/switch-root")
def switch_root():
    """Switch active permitted root directory to a valid preset or permitted root."""
    data = request.get_json(silent=True) or {}
    target_raw = str(data.get("permitted_root", "")).strip()
    if not target_raw:
        return jsonify({"ok": False, "error": "Root path is required."}), 400

    candidate = Path(target_raw).expanduser()
    if not candidate.exists() or not candidate.is_dir():
        return jsonify({"ok": False, "error": f"Directory does not exist: {target_raw}"}), 400

    resolved = str(candidate.resolve())
    current = load_user_settings()
    roots = list(current.get("permitted_roots", []))
    if resolved not in roots:
        roots.append(resolved)

    saved = save_user_settings({
        **current,
        "permitted_root": resolved,
        "permitted_roots": roots,
    })
    file_service.invalidate_cache()
    return jsonify({"ok": True, "settings": saved})
