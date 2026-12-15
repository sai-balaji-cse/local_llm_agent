"""Safe local file management within a user-selected permitted root directory."""

from datetime import datetime, timedelta
import os
from pathlib import Path
import shutil
from typing import Any

from config import Config, get_permitted_root

EXTENSION_GROUPS: dict[str, set[str]] = {
    "pdf": {".pdf"},
    "images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".ico"},
    "documents": {
        ".doc", ".docx", ".txt", ".md", ".rtf", ".odt",
        ".xlsx", ".xls", ".csv", ".pptx", ".ppt", ".pdf",
    },
    "videos": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm"},
    "audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"},
    "code": {".py", ".js", ".ts", ".html", ".css", ".json", ".xml", ".yaml", ".yml"},
}

IGNORED_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "$RECYCLE.BIN",
    "System Volume Information",
}

INVALID_NAME_CHARS = set('<>:"/\\|?*')


def _validate_single_name(name: str) -> str:
    """Validate a single file or folder name without path separators or traversal."""
    cleaned = (name or "").strip()
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError("Please provide a valid file or folder name.")
    if any(ch in INVALID_NAME_CHARS for ch in cleaned):
        raise ValueError('Name cannot contain invalid characters: <>:"/\\|?*')
    if "\x00" in cleaned:
        raise ValueError("Invalid null character in name.")
    return cleaned


def resolve_safe_path(relative_path: str = "", root: Path | None = None) -> tuple[Path, Path]:
    """
    Resolve a relative path strictly inside the permitted root directory.
    Prevents path traversal and unrestricted filesystem access.
    """
    base_root = (root or get_permitted_root()).resolve()
    raw = (relative_path or "").strip().replace("\\", "/")

    if "\x00" in raw:
        raise PermissionError("Invalid path.")

    # Strip leading slashes so "/" means permitted root rather than C:\
    raw = raw.lstrip("/")
    if not raw or raw == ".":
        return base_root, base_root

    candidate = Path(raw)
    if candidate.is_absolute():
        # Only allow if the absolute path actually resides inside base_root
        resolved = candidate.resolve()
    else:
        resolved = (base_root / candidate).resolve()

    if not resolved.is_relative_to(base_root):
        raise PermissionError("Access denied: path is outside the permitted root directory.")

    return resolved, base_root


def _format_size(num_bytes: int | None) -> str:
    """Format byte size into a readable string."""
    if num_bytes is None:
        return "—"
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{num_bytes} B"


def _describe_type(path: Path, is_dir: bool) -> str:
    """Return a clean human-readable type label."""
    if is_dir:
        return "Folder"
    ext = path.suffix.lower().lstrip(".")
    return f"{ext.upper()} File" if ext else "File"


def _entry_to_dict(path: Path, base_root: Path, stat_result: os.stat_result | None = None) -> dict[str, Any]:
    """Serialize a filesystem entry with metadata."""
    st = stat_result or path.stat()
    is_dir = path.is_dir()
    rel = path.relative_to(base_root).as_posix()
    modified_dt = datetime.fromtimestamp(st.st_mtime)

    return {
        "name": path.name,
        "relative_path": "" if rel == "." else rel,
        "is_dir": is_dir,
        "extension": "" if is_dir else path.suffix.lower(),
        "type_label": _describe_type(path, is_dir),
        "size": None if is_dir else st.st_size,
        "size_formatted": "—" if is_dir else _format_size(st.st_size),
        "modified_ts": st.st_mtime,
        "modified_formatted": modified_dt.strftime("%Y-%m-%d %H:%M"),
    }


def _build_breadcrumbs(relative_path: str) -> list[dict[str, str]]:
    """Build clickable breadcrumbs from a relative path."""
    crumbs = [{"name": "Root", "path": ""}]
    if not relative_path:
        return crumbs
    parts = [p for p in relative_path.split("/") if p and p != "."]
    accum = []
    for part in parts:
        accum.append(part)
        crumbs.append({"name": part, "path": "/".join(accum)})
    return crumbs


def list_directory(subpath: str = "") -> dict[str, Any]:
    """List folders and files inside a permitted directory."""
    target, base_root = resolve_safe_path(subpath)
    if not target.exists():
        raise FileNotFoundError("Directory does not exist.")
    if not target.is_dir():
        raise NotADirectoryError("Selected path is not a folder.")

    folders: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []

    with os.scandir(target) as entries:
        for entry in entries:
            try:
                entry_path = Path(entry.path)
                st = entry.stat(follow_symlinks=False)
                item = _entry_to_dict(entry_path, base_root, st)
                if entry.is_dir(follow_symlinks=False):
                    folders.append(item)
                else:
                    files.append(item)
            except (OSError, PermissionError):
                continue

    folders.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: x["name"].lower())

    rel_current = target.relative_to(base_root).as_posix()
    if rel_current == ".":
        rel_current = ""

    return {
        "permitted_root": str(base_root),
        "current_path": rel_current,
        "breadcrumbs": _build_breadcrumbs(rel_current),
        "items": folders + files,
        "total_folders": len(folders),
        "total_files": len(files),
    }


def _get_date_cutoff(date_filter: str) -> float | None:
    """Return a UNIX timestamp cutoff for supported date filters."""
    now = datetime.now()
    normalized = (date_filter or "").strip().lower()
    if normalized == "today":
        start_of_day = datetime(now.year, now.month, now.day)
        return start_of_day.timestamp()
    if normalized == "last_7_days":
        return (now - timedelta(days=7)).timestamp()
    if normalized == "last_30_days":
        return (now - timedelta(days=30)).timestamp()
    return None


def search_files(
    query: str = "",
    category: str = "",
    extension: str = "",
    date_filter: str = "",
    subpath: str = "",
    max_results: int = Config.MAX_SEARCH_RESULTS,
) -> dict[str, Any]:
    """Recursively search files inside the permitted root with filters."""
    start_dir, base_root = resolve_safe_path(subpath)
    if not start_dir.exists() or not start_dir.is_dir():
        raise FileNotFoundError("Search directory does not exist.")

    q = (query or "").strip().lower()
    cat = (category or "").strip().lower()
    ext = (extension or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = f".{ext}"

    allowed_exts: set[str] | None = None
    if ext:
        allowed_exts = {ext}
    elif cat and cat in EXTENSION_GROUPS:
        allowed_exts = EXTENSION_GROUPS[cat]

    cutoff_ts = _get_date_cutoff(date_filter)
    results: list[dict[str, Any]] = []
    truncated = False

    def _walk(current_dir: Path, depth: int) -> None:
        nonlocal truncated
        if truncated or depth > 10:
            return
        try:
            with os.scandir(current_dir) as it:
                for entry in it:
                    if len(results) >= max_results:
                        truncated = True
                        return
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        if is_dir and entry.name in IGNORED_DIRS:
                            continue
                        st = entry.stat(follow_symlinks=False)
                        entry_path = Path(entry.path)

                        # When filtering by extension/category, only match files
                        matches_type = True
                        if allowed_exts is not None:
                            matches_type = (not is_dir) and (entry_path.suffix.lower() in allowed_exts)

                        matches_name = (not q) or (q in entry.name.lower())
                        matches_date = (cutoff_ts is None) or (st.st_mtime >= cutoff_ts)

                        if matches_type and matches_name and matches_date:
                            results.append(_entry_to_dict(entry_path, base_root, st))

                        if is_dir:
                            _walk(entry_path, depth + 1)
                    except (OSError, PermissionError):
                        continue
        except (OSError, PermissionError):
            return

    _walk(start_dir, 0)
    results.sort(key=lambda x: x["modified_ts"], reverse=True)

    return {
        "permitted_root": str(base_root),
        "items": results,
        "count": len(results),
        "truncated": truncated,
    }


def create_folder(folder_name: str, parent_path: str = "") -> dict[str, Any]:
    """Create a new folder inside the permitted directory."""
    safe_name = _validate_single_name(folder_name)
    parent_dir, base_root = resolve_safe_path(parent_path)
    if not parent_dir.exists() or not parent_dir.is_dir():
        raise NotADirectoryError("Parent folder does not exist.")

    new_dir = (parent_dir / safe_name).resolve()
    if not new_dir.is_relative_to(base_root):
        raise PermissionError("Access denied.")
    if new_dir.exists():
        raise FileExistsError(f"A file or folder named '{safe_name}' already exists.")

    new_dir.mkdir(parents=False, exist_ok=False)
    return _entry_to_dict(new_dir, base_root)


def rename_item(relative_path: str, new_name: str) -> dict[str, Any]:
    """Rename a file or folder inside the permitted root."""
    target, base_root = resolve_safe_path(relative_path)
    if target == base_root:
        raise PermissionError("Cannot rename the permitted root directory.")
    if not target.exists():
        raise FileNotFoundError("Item not found.")

    safe_name = _validate_single_name(new_name)
    destination = (target.parent / safe_name).resolve()
    if not destination.is_relative_to(base_root):
        raise PermissionError("Access denied.")
    if destination.exists():
        raise FileExistsError(f"An item named '{safe_name}' already exists here.")

    target.rename(destination)
    return _entry_to_dict(destination, base_root)


def copy_item(source_path: str, dest_dir_path: str) -> dict[str, Any]:
    """Copy a file or folder to another folder inside the permitted root."""
    source, base_root = resolve_safe_path(source_path)
    dest_dir, _ = resolve_safe_path(dest_dir_path, root=base_root)

    if source == base_root:
        raise PermissionError("Cannot copy the permitted root directory.")
    if not source.exists():
        raise FileNotFoundError("Source item not found.")
    if not dest_dir.exists() or not dest_dir.is_dir():
        raise NotADirectoryError("Destination folder does not exist.")

    destination = (dest_dir / source.name).resolve()
    if not destination.is_relative_to(base_root):
        raise PermissionError("Access denied.")
    if destination.exists():
        raise FileExistsError(f"'{source.name}' already exists in the destination folder.")

    if source.is_dir():
        if dest_dir.is_relative_to(source):
            raise ValueError("Cannot copy a folder into itself.")
        shutil.copytree(source, destination)
    else:
        shutil.copy2(source, destination)

    return _entry_to_dict(destination, base_root)


def move_item(source_path: str, dest_dir_path: str) -> dict[str, Any]:
    """Move a file or folder to another folder inside the permitted root."""
    source, base_root = resolve_safe_path(source_path)
    dest_dir, _ = resolve_safe_path(dest_dir_path, root=base_root)

    if source == base_root:
        raise PermissionError("Cannot move the permitted root directory.")
    if not source.exists():
        raise FileNotFoundError("Source item not found.")
    if not dest_dir.exists() or not dest_dir.is_dir():
        raise NotADirectoryError("Destination folder does not exist.")

    destination = (dest_dir / source.name).resolve()
    if not destination.is_relative_to(base_root):
        raise PermissionError("Access denied.")
    if source.is_dir() and dest_dir.is_relative_to(source):
        raise ValueError("Cannot move a folder into itself.")
    if destination.exists():
        raise FileExistsError(f"'{source.name}' already exists in the destination folder.")

    shutil.move(str(source), str(destination))
    return _entry_to_dict(destination, base_root)


def delete_item(relative_path: str, confirm: bool = False) -> dict[str, str]:
    """Delete a file or folder only when explicit confirmation is provided."""
    if not confirm:
        raise ValueError("Explicit confirmation is required before deleting files.")

    target, base_root = resolve_safe_path(relative_path)
    if target == base_root:
        raise PermissionError("Cannot delete the permitted root directory.")
    if not target.exists():
        raise FileNotFoundError("Item not found.")

    deleted_name = target.name
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()

    return {"deleted": deleted_name, "relative_path": relative_path}


def open_item(relative_path: str) -> dict[str, str]:
    """Open a file or folder using its default Windows application."""
    target, _ = resolve_safe_path(relative_path)
    if not target.exists():
        raise FileNotFoundError("File or folder not found.")

    if hasattr(os, "startfile"):
        os.startfile(str(target))
    else:
        raise OSError("os.startfile is only supported on Windows.")

    return {"opened": target.name, "relative_path": relative_path}


def list_root_presets() -> list[dict[str, str]]:
    """Return common user directories on Windows as safe root directory presets."""
    home = Path.home()
    candidates = [
        ("Documents", home / "Documents"),
        ("Desktop", home / "Desktop"),
        ("Downloads", home / "Downloads"),
        ("Pictures", home / "Pictures"),
        ("User Home", home),
    ]
    presets = []
    for label, path in candidates:
        if path.exists() and path.is_dir():
            presets.append({"label": label, "path": str(path.resolve())})
    return presets
