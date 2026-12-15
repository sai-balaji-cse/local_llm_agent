"""Safe, cached, high-performance local file management within permitted root directories."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import logging
import os
from pathlib import Path
import shutil
import stat
import subprocess
import threading
import time
from typing import Any, Callable
import uuid

from config import Config, get_permitted_root, get_permitted_roots

logger = logging.getLogger("lumen.files")

EXTENSION_GROUPS: dict[str, set[str]] = {
    "pdf": {".pdf"},
    "images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".ico", ".tiff"},
    "documents": {
        ".doc", ".docx", ".txt", ".md", ".rtf", ".odt",
        ".xlsx", ".xls", ".csv", ".pptx", ".ppt", ".pdf",
    },
    "videos": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".m4v"},
    "audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"},
    "archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"},
    "code": {".py", ".js", ".ts", ".html", ".css", ".json", ".xml", ".yaml", ".yml", ".sql", ".ps1"},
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
VALID_CONFLICT_POLICIES = {"fail", "skip", "rename", "replace"}

# Directory listing TTL cache: {(root_str, rel_path): (timestamp, folders, files)}
_CACHE_LOCK = threading.Lock()
_DIR_CACHE: dict[tuple[str, str], tuple[float, list[dict[str, Any]], list[dict[str, Any]]]] = {}

# Background job registry for long searches and bulk file operations
_EXECUTOR = ThreadPoolExecutor(max_workers=3, thread_name_prefix="lumen_files")
_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_MAX_STORED_JOBS = 40


def _get_protected_paths() -> set[str]:
    """Return normalized absolute paths of Windows/system directories that cannot be deleted."""
    raw_paths = [
        os.environ.get("SystemRoot", r"C:\Windows"),
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.environ.get("ProgramData", r"C:\ProgramData"),
        r"C:\Users",
        str(Path.home()),
    ]
    protected: set[str] = set()
    for item in raw_paths:
        if not item:
            continue
        try:
            p = Path(item).resolve()
            protected.add(os.path.normcase(str(p)))
            protected.add(os.path.normcase(str(Path(p.anchor))))
        except OSError:
            continue
    return protected


def _is_protected_path(target: Path) -> bool:
    """Return True if target is a drive root, user home root, or critical OS folder."""
    try:
        resolved = target.resolve()
    except OSError:
        resolved = target
    norm = os.path.normcase(str(resolved))
    if resolved == Path(resolved.anchor):
        return True
    if norm in _get_protected_paths():
        return True
    # Also block immediate system subtrees inside Windows directory
    win_dir = os.path.normcase(os.environ.get("SystemRoot", r"C:\Windows"))
    if norm == win_dir or norm.startswith(win_dir + os.sep):
        return True
    return False


def _is_reparse_or_symlink(path: Path) -> bool:
    """Detect symlinks and Windows NTFS junctions/reparse points safely."""
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
        return bool(attrs & reparse_flag)
    except OSError:
        return False


def invalidate_cache(root: Path | None = None) -> None:
    """Clear cached directory listings (optionally scoped to a specific root)."""
    with _CACHE_LOCK:
        if root is None:
            _DIR_CACHE.clear()
        else:
            root_key = str(root.resolve())
            stale_keys = [k for k in _DIR_CACHE if k[0] == root_key]
            for k in stale_keys:
                _DIR_CACHE.pop(k, None)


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
    Prevents path traversal, symlink/junction escapes, and unrestricted filesystem access.
    """
    base_root = (root or get_permitted_root()).resolve()
    raw = (relative_path or "").strip().replace("\\", "/")

    if "\x00" in raw:
        raise PermissionError("Invalid path.")

    raw = raw.lstrip("/")
    if not raw or raw == ".":
        return base_root, base_root

    candidate = Path(raw)
    if candidate.is_absolute():
        resolved = candidate.resolve()
        lexical = candidate
    else:
        lexical = base_root / candidate
        resolved = lexical.resolve()

    if not resolved.is_relative_to(base_root):
        raise PermissionError("Access denied: path is outside the permitted root directory.")

    # Verify intermediate symlinks/junctions do not escape base_root
    check_path = lexical
    while True:
        if check_path.exists() and _is_reparse_or_symlink(check_path):
            link_target = check_path.resolve()
            if not link_target.is_relative_to(base_root):
                raise PermissionError("Access denied: symbolic link points outside permitted root.")
        if check_path == base_root or check_path.parent == check_path:
            break
        check_path = check_path.parent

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


def _entry_to_dict(
    path: Path,
    base_root: Path,
    stat_result: os.stat_result | None = None,
    is_dir_hint: bool | None = None,
) -> dict[str, Any]:
    """Serialize a filesystem entry with metadata."""
    st = stat_result or path.stat()
    is_dir = is_dir_hint if is_dir_hint is not None else path.is_dir()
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


def _sort_entries(items: list[dict[str, Any]], sort_by: str, sort_dir: str) -> list[dict[str, Any]]:
    """Sort a list of item dicts by name, modified, size, or type."""
    reverse = (sort_dir or "asc").strip().lower() == "desc"
    key_name = (sort_by or "name").strip().lower()

    if key_name in {"modified", "date", "modified_ts"}:
        return sorted(items, key=lambda x: (x["modified_ts"], x["name"].lower()), reverse=reverse)
    if key_name == "size":
        return sorted(items, key=lambda x: (x["size"] if x["size"] is not None else -1, x["name"].lower()), reverse=reverse)
    if key_name == "type":
        return sorted(items, key=lambda x: (x["type_label"].lower(), x["name"].lower()), reverse=reverse)
    return sorted(items, key=lambda x: x["name"].lower(), reverse=reverse)


def list_directory(
    subpath: str = "",
    sort_by: str = "name",
    sort_dir: str = "asc",
    page: int = 1,
    page_size: int = Config.DEFAULT_PAGE_SIZE,
    use_cache: bool = True,
) -> dict[str, Any]:
    """List folders and files inside a permitted directory with caching, sorting, and pagination."""
    target, base_root = resolve_safe_path(subpath)
    if not target.exists():
        raise FileNotFoundError("Directory does not exist.")
    if not target.is_dir():
        raise NotADirectoryError("Selected path is not a folder.")

    rel_current = target.relative_to(base_root).as_posix()
    if rel_current == ".":
        rel_current = ""

    cache_key = (str(base_root), rel_current)
    now_ts = time.monotonic()
    folders: list[dict[str, Any]] | None = None
    files: list[dict[str, Any]] | None = None

    if use_cache and Config.DIRECTORY_CACHE_TTL > 0:
        with _CACHE_LOCK:
            cached = _DIR_CACHE.get(cache_key)
            if cached and (now_ts - cached[0]) <= Config.DIRECTORY_CACHE_TTL:
                folders = list(cached[1])
                files = list(cached[2])

    if folders is None or files is None:
        folders = []
        files = []
        try:
            with os.scandir(target) as entries:
                for entry in entries:
                    try:
                        entry_path = Path(entry.path)
                        if _is_reparse_or_symlink(entry_path):
                            resolved_link = entry_path.resolve()
                            if not resolved_link.is_relative_to(base_root):
                                continue
                        st = entry.stat(follow_symlinks=False)
                        is_dir = entry.is_dir(follow_symlinks=False)
                        item = _entry_to_dict(entry_path, base_root, st, is_dir_hint=is_dir)
                        if is_dir:
                            folders.append(item)
                        else:
                            files.append(item)
                    except (OSError, PermissionError) as exc:
                        logger.debug("Skipping inaccessible entry in %s: %s", target, exc)
                        continue
        except PermissionError as exc:
            raise PermissionError(f"Access denied to directory: {rel_current or 'Root'}") from exc

        if use_cache and Config.DIRECTORY_CACHE_TTL > 0:
            with _CACHE_LOCK:
                _DIR_CACHE[cache_key] = (now_ts, list(folders), list(files))

    sorted_folders = _sort_entries(folders, sort_by, sort_dir)
    sorted_files = _sort_entries(files, sort_by, sort_dir)
    combined = sorted_folders + sorted_files

    safe_page_size = max(10, min(int(page_size or Config.DEFAULT_PAGE_SIZE), 1000))
    safe_page = max(1, int(page or 1))
    total_items = len(combined)
    total_pages = max(1, (total_items + safe_page_size - 1) // safe_page_size)
    if safe_page > total_pages:
        safe_page = total_pages

    start = (safe_page - 1) * safe_page_size
    end = start + safe_page_size
    paged_items = combined[start:end]

    return {
        "permitted_root": str(base_root),
        "current_path": rel_current,
        "breadcrumbs": _build_breadcrumbs(rel_current),
        "items": paged_items,
        "total_items": total_items,
        "total_folders": len(folders),
        "total_files": len(files),
        "page": safe_page,
        "page_size": safe_page_size,
        "total_pages": total_pages,
        "has_more": safe_page < total_pages,
    }


def _get_date_range(
    date_filter: str = "",
    date_from: str = "",
    date_to: str = "",
) -> tuple[float | None, float | None]:
    """Return (start_ts, end_ts) bounds for supported date filters."""
    now = datetime.now()
    today_start = datetime(now.year, now.month, now.day)
    normalized = (date_filter or "").strip().lower()

    if normalized == "today":
        return today_start.timestamp(), None
    if normalized == "yesterday":
        yest_start = today_start - timedelta(days=1)
        return yest_start.timestamp(), today_start.timestamp()
    if normalized == "last_7_days":
        return (now - timedelta(days=7)).timestamp(), None
    if normalized == "last_30_days":
        return (now - timedelta(days=30)).timestamp(), None
    if normalized == "custom" or date_from or date_to:
        start_ts: float | None = None
        end_ts: float | None = None
        if date_from:
            try:
                start_ts = datetime.strptime(date_from.strip(), "%Y-%m-%d").timestamp()
            except ValueError:
                pass
        if date_to:
            try:
                end_dt = datetime.strptime(date_to.strip(), "%Y-%m-%d") + timedelta(days=1)
                end_ts = end_dt.timestamp()
            except ValueError:
                pass
        return start_ts, end_ts
    return None, None


def search_files(
    query: str = "",
    category: str = "",
    extension: str = "",
    date_filter: str = "",
    subpath: str = "",
    date_from: str = "",
    date_to: str = "",
    min_size: int | None = None,
    max_size: int | None = None,
    sort_by: str = "modified",
    sort_dir: str = "desc",
    max_results: int = Config.MAX_SEARCH_RESULTS,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Recursively search files and folders inside the permitted root with rich filters."""
    start_dir, base_root = resolve_safe_path(subpath)
    if not start_dir.exists() or not start_dir.is_dir():
        raise FileNotFoundError("Search directory does not exist.")

    q = (query or "").strip().lower()
    cat = (category or "").strip().lower()
    ext = (extension or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = f".{ext}"

    allowed_exts: set[str] | None = None
    folders_only = cat == "folders"
    recent_mode = cat == "recent"

    if ext:
        allowed_exts = {ext}
    elif cat and cat in EXTENSION_GROUPS:
        allowed_exts = EXTENSION_GROUPS[cat]

    effective_date_filter = date_filter or ("last_7_days" if recent_mode and not (date_from or date_to) else "")
    start_ts, end_ts = _get_date_range(effective_date_filter, date_from, date_to)

    results: list[dict[str, Any]] = []
    truncated = False
    cancelled = False
    scanned = 0

    def _walk(current_dir: Path, depth: int) -> None:
        nonlocal truncated, cancelled, scanned
        if truncated or cancelled or depth > 12:
            return
        if cancel_event and cancel_event.is_set():
            cancelled = True
            return
        try:
            with os.scandir(current_dir) as it:
                for entry in it:
                    if cancel_event and cancel_event.is_set():
                        cancelled = True
                        return
                    if len(results) >= max_results:
                        truncated = True
                        return
                    scanned += 1
                    if progress_cb and scanned % 200 == 0:
                        progress_cb(scanned, len(results))
                    try:
                        entry_path = Path(entry.path)
                        if _is_reparse_or_symlink(entry_path):
                            continue
                        is_dir = entry.is_dir(follow_symlinks=False)
                        if is_dir and entry.name in IGNORED_DIRS:
                            continue
                        st = entry.stat(follow_symlinks=False)

                        matches_type = True
                        if folders_only:
                            matches_type = is_dir
                        elif allowed_exts is not None:
                            matches_type = (not is_dir) and (entry_path.suffix.lower() in allowed_exts)
                        elif recent_mode or min_size is not None or max_size is not None:
                            matches_type = not is_dir

                        matches_name = (not q) or (q in entry.name.lower())
                        matches_date = True
                        if start_ts is not None and st.st_mtime < start_ts:
                            matches_date = False
                        if end_ts is not None and st.st_mtime >= end_ts:
                            matches_date = False

                        matches_size = True
                        if (min_size is not None or max_size is not None) and not is_dir:
                            if min_size is not None and st.st_size < min_size:
                                matches_size = False
                            if max_size is not None and st.st_size > max_size:
                                matches_size = False

                        if matches_type and matches_name and matches_date and matches_size:
                            results.append(_entry_to_dict(entry_path, base_root, st, is_dir_hint=is_dir))

                        if is_dir:
                            _walk(entry_path, depth + 1)
                    except (OSError, PermissionError) as exc:
                        logger.debug("Skipping inaccessible search entry: %s", exc)
                        continue
        except (OSError, PermissionError) as exc:
            logger.debug("Skipping inaccessible directory %s: %s", current_dir, exc)
            return

    _walk(start_dir, 0)
    sorted_results = _sort_entries(results, sort_by, sort_dir)

    return {
        "permitted_root": str(base_root),
        "items": sorted_results,
        "count": len(sorted_results),
        "scanned": scanned,
        "truncated": truncated,
        "cancelled": cancelled,
    }


def _resolve_conflict(destination: Path, conflict: str) -> tuple[Path | None, str]:
    """Apply conflict policy ('fail', 'skip', 'rename', 'replace') to destination path."""
    policy = (conflict or "fail").strip().lower()
    if policy not in VALID_CONFLICT_POLICIES:
        policy = "fail"

    if not destination.exists():
        return destination, "proceed"

    if policy == "fail":
        raise FileExistsError(f"'{destination.name}' already exists in the destination folder.")
    if policy == "skip":
        return None, "skipped"
    if policy == "replace":
        return destination, "replaced"

    # policy == "rename"
    parent = destination.parent
    is_dir = destination.is_dir()
    stem = destination.name if is_dir else destination.stem
    suffix = "" if is_dir else destination.suffix
    counter = 1
    while counter < 10000:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate, "renamed"
        counter += 1
    raise FileExistsError(f"Could not generate a unique name for '{destination.name}'.")


def _translate_os_error(exc: OSError, action: str, name: str) -> OSError:
    """Provide clear human-readable errors for locked or inaccessible Windows files."""
    winerr = getattr(exc, "winerror", None)
    if winerr in {32, 33}:
        return PermissionError(
            f"Cannot {action} '{name}' because it is currently open or locked by another application."
        )
    if isinstance(exc, PermissionError) or winerr == 5:
        return PermissionError(f"Permission denied while trying to {action} '{name}'.")
    return OSError(f"Failed to {action} '{name}': {exc}")


def create_file(
    file_name: str,
    parent_path: str = "",
    content: str = "",
    conflict: str = "fail",
) -> dict[str, Any]:
    """Create a new text file inside the permitted directory."""
    safe_name = _validate_single_name(file_name)
    parent_dir, base_root = resolve_safe_path(parent_path)
    if not parent_dir.exists() or not parent_dir.is_dir():
        raise NotADirectoryError("Parent folder does not exist.")

    candidate = (parent_dir / safe_name).resolve()
    if not candidate.is_relative_to(base_root):
        raise PermissionError("Access denied.")

    target, resolution = _resolve_conflict(candidate, conflict)
    if target is None:
        raise FileExistsError(f"A file named '{safe_name}' already exists.")

    try:
        target.write_text(content or "", encoding="utf-8")
    except OSError as exc:
        raise _translate_os_error(exc, "create", safe_name) from exc

    invalidate_cache(base_root)
    result = _entry_to_dict(target, base_root, is_dir_hint=False)
    result["resolution"] = resolution
    return result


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

    try:
        new_dir.mkdir(parents=False, exist_ok=False)
    except OSError as exc:
        raise _translate_os_error(exc, "create folder", safe_name) from exc

    invalidate_cache(base_root)
    return _entry_to_dict(new_dir, base_root, is_dir_hint=True)


def rename_item(relative_path: str, new_name: str) -> dict[str, Any]:
    """Rename a file or folder inside the permitted root."""
    target, base_root = resolve_safe_path(relative_path)
    if target == base_root or _is_protected_path(target):
        raise PermissionError("Cannot rename the permitted root or a protected system directory.")
    if not target.exists():
        raise FileNotFoundError("Item not found.")

    safe_name = _validate_single_name(new_name)
    destination = (target.parent / safe_name).resolve()
    if not destination.is_relative_to(base_root):
        raise PermissionError("Access denied.")
    if destination.exists() and destination != target:
        raise FileExistsError(f"An item named '{safe_name}' already exists here.")

    try:
        target.rename(destination)
    except OSError as exc:
        raise _translate_os_error(exc, "rename", target.name) from exc

    invalidate_cache(base_root)
    return _entry_to_dict(destination, base_root)


def copy_item(
    source_path: str,
    dest_dir_path: str,
    conflict: str = "fail",
) -> dict[str, Any]:
    """Copy a file or folder to another folder inside the permitted root with conflict handling."""
    source, base_root = resolve_safe_path(source_path)
    dest_dir, _ = resolve_safe_path(dest_dir_path, root=base_root)

    if source == base_root:
        raise PermissionError("Cannot copy the permitted root directory.")
    if not source.exists():
        raise FileNotFoundError("Source item not found.")
    if not dest_dir.exists() or not dest_dir.is_dir():
        raise NotADirectoryError("Destination folder does not exist.")
    if source.is_dir() and dest_dir.is_relative_to(source):
        raise ValueError("Cannot copy a folder into itself.")

    raw_dest = (dest_dir / source.name).resolve()
    if not raw_dest.is_relative_to(base_root):
        raise PermissionError("Access denied.")

    destination, resolution = _resolve_conflict(raw_dest, conflict)
    if destination is None:
        return {
            **_entry_to_dict(raw_dest, base_root),
            "skipped": True,
            "resolution": "skipped",
        }

    try:
        if source.is_dir():
            if destination.exists() and resolution == "replaced":
                shutil.copytree(source, destination, copy_function=shutil.copy2, dirs_exist_ok=True)
            else:
                shutil.copytree(source, destination, copy_function=shutil.copy2)
        else:
            if destination.exists() and resolution == "replaced" and destination.is_dir():
                raise IsADirectoryError(f"Cannot replace folder '{destination.name}' with a file.")
            shutil.copy2(source, destination)
    except OSError as exc:
        logger.warning("Copy failed for %s -> %s: %s", source, destination, exc)
        raise _translate_os_error(exc, "copy", source.name) from exc

    invalidate_cache(base_root)
    result = _entry_to_dict(destination, base_root)
    result["resolution"] = resolution
    return result


def move_item(
    source_path: str,
    dest_dir_path: str,
    conflict: str = "fail",
) -> dict[str, Any]:
    """Move a file or folder inside the permitted root, supporting cross-drive and conflicts."""
    source, base_root = resolve_safe_path(source_path)
    dest_dir, _ = resolve_safe_path(dest_dir_path, root=base_root)

    if source == base_root or _is_protected_path(source):
        raise PermissionError("Cannot move the permitted root or a protected system directory.")
    if not source.exists():
        raise FileNotFoundError("Source item not found.")
    if not dest_dir.exists() or not dest_dir.is_dir():
        raise NotADirectoryError("Destination folder does not exist.")
    if source.is_dir() and dest_dir.is_relative_to(source):
        raise ValueError("Cannot move a folder into itself.")

    raw_dest = (dest_dir / source.name).resolve()
    if not raw_dest.is_relative_to(base_root):
        raise PermissionError("Access denied.")

    if raw_dest == source:
        if (conflict or "").strip().lower() == "skip":
            return {**_entry_to_dict(source, base_root), "skipped": True, "resolution": "skipped"}
        if (conflict or "").strip().lower() != "rename":
            raise FileExistsError(f"'{source.name}' is already in the destination folder.")

    destination, resolution = _resolve_conflict(raw_dest, conflict)
    if destination is None:
        return {
            **_entry_to_dict(raw_dest, base_root),
            "skipped": True,
            "resolution": "skipped",
        }

    try:
        if destination.exists() and resolution == "replaced":
            if source.is_dir() != destination.is_dir():
                raise ValueError(f"Cannot replace '{destination.name}' with a different item type.")
            if destination.is_dir():
                shutil.copytree(source, destination, copy_function=shutil.copy2, dirs_exist_ok=True)
                shutil.rmtree(source)
            else:
                shutil.move(str(source), str(destination))
        else:
            shutil.move(str(source), str(destination))
    except OSError as exc:
        logger.warning("Move failed for %s -> %s: %s", source, destination, exc)
        raise _translate_os_error(exc, "move", source.name) from exc

    invalidate_cache(base_root)
    result = _entry_to_dict(destination, base_root)
    result["resolution"] = resolution
    return result


def delete_item(relative_path: str, confirm: bool = False) -> dict[str, str]:
    """Delete a file or folder only when explicit confirmation is provided."""
    if not confirm:
        raise ValueError("Explicit confirmation is required before deleting files.")

    target, base_root = resolve_safe_path(relative_path)
    if target == base_root or _is_protected_path(target):
        raise PermissionError("Cannot delete the permitted root or a protected system directory.")
    if not target.exists():
        raise FileNotFoundError("Item not found.")

    deleted_name = target.name
    try:
        if target.is_dir() and not _is_reparse_or_symlink(target):
            shutil.rmtree(target)
        else:
            target.unlink()
    except OSError as exc:
        logger.warning("Delete failed for %s: %s", target, exc)
        raise _translate_os_error(exc, "delete", deleted_name) from exc

    invalidate_cache(base_root)
    return {"deleted": deleted_name, "relative_path": relative_path}


def check_conflicts(items: list[str], dest_dir_path: str) -> dict[str, Any]:
    """Inspect whether copying/moving items into dest_dir_path would collide with existing names."""
    dest_dir, base_root = resolve_safe_path(dest_dir_path)
    if not dest_dir.exists() or not dest_dir.is_dir():
        raise NotADirectoryError("Destination folder does not exist.")

    conflicts: list[dict[str, str]] = []
    for rel in items:
        try:
            src, _ = resolve_safe_path(rel, root=base_root)
        except PermissionError:
            continue
        if not src.exists():
            continue
        target = (dest_dir / src.name).resolve()
        if target.exists():
            conflicts.append({
                "source": rel,
                "name": src.name,
                "existing_type": "Folder" if target.is_dir() else "File",
            })
    return {"conflicts": conflicts, "has_conflicts": len(conflicts) > 0}


def batch_operation(
    operation: str,
    items: list[str],
    dest_dir_path: str = "",
    conflict: str = "fail",
    confirm: bool = False,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Execute copy, move, or delete across multiple items with partial-failure reporting."""
    op = (operation or "").strip().lower()
    if op not in {"copy", "move", "delete"}:
        raise ValueError(f"Unsupported batch operation: {operation}")
    if not items:
        raise ValueError("No items selected.")
    if op == "delete" and confirm is not True:
        raise ValueError("Explicit confirmation is required before deleting files.")
    if op in {"copy", "move"} and conflict == "replace" and confirm is not True:
        raise ValueError("Explicit confirmation is required before replacing existing files.")

    succeeded: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []
    total = len(items)

    for idx, rel in enumerate(items, start=1):
        if cancel_event and cancel_event.is_set():
            break
        if progress_cb:
            progress_cb(idx - 1, total, rel)
        try:
            if op == "copy":
                res = copy_item(rel, dest_dir_path, conflict=conflict)
                if res.get("skipped"):
                    skipped.append({"path": rel, "reason": "Skipped existing item"})
                else:
                    succeeded.append(res)
            elif op == "move":
                res = move_item(rel, dest_dir_path, conflict=conflict)
                if res.get("skipped"):
                    skipped.append({"path": rel, "reason": "Skipped existing item"})
                else:
                    succeeded.append(res)
            elif op == "delete":
                res = delete_item(rel, confirm=True)
                succeeded.append(res)
        except Exception as exc:
            failed.append({"path": rel, "error": str(exc)})

    if progress_cb:
        progress_cb(len(succeeded) + len(skipped) + len(failed), total, "")

    return {
        "operation": op,
        "total": total,
        "succeeded": succeeded,
        "skipped": skipped,
        "failed": failed,
        "cancelled": bool(cancel_event and cancel_event.is_set()),
    }


def _prune_old_jobs() -> None:
    """Keep background job dictionary bounded in memory."""
    if len(_JOBS) <= _MAX_STORED_JOBS:
        return
    finished = [jid for jid, info in _JOBS.items() if info["status"] in {"completed", "failed", "cancelled"}]
    for jid in finished[: max(0, len(_JOBS) - _MAX_STORED_JOBS)]:
        _JOBS.pop(jid, None)


def start_background_search(params: dict[str, Any]) -> str:
    """Launch a recursive search in a background worker and return its job_id."""
    job_id = uuid.uuid4().hex[:12]
    cancel_event = threading.Event()

    with _JOBS_LOCK:
        _prune_old_jobs()
        _JOBS[job_id] = {
            "id": job_id,
            "kind": "search",
            "status": "running",
            "scanned": 0,
            "matched": 0,
            "progress": 0,
            "message": "Searching...",
            "result": None,
            "error": None,
            "cancel_event": cancel_event,
            "created_at": time.time(),
        }

    def _runner() -> None:
        def _on_progress(scanned: int, matched: int) -> None:
            with _JOBS_LOCK:
                if job_id in _JOBS:
                    _JOBS[job_id]["scanned"] = scanned
                    _JOBS[job_id]["matched"] = matched
                    _JOBS[job_id]["message"] = f"Scanned {scanned} items ({matched} matches)..."

        try:
            res = search_files(
                query=params.get("query", ""),
                category=params.get("category", ""),
                extension=params.get("extension", ""),
                date_filter=params.get("date_filter", ""),
                subpath=params.get("subpath", ""),
                date_from=params.get("date_from", ""),
                date_to=params.get("date_to", ""),
                min_size=params.get("min_size"),
                max_size=params.get("max_size"),
                sort_by=params.get("sort_by", "modified"),
                sort_dir=params.get("sort_dir", "desc"),
                cancel_event=cancel_event,
                progress_cb=_on_progress,
            )
            with _JOBS_LOCK:
                if job_id in _JOBS:
                    _JOBS[job_id]["status"] = "cancelled" if res.get("cancelled") else "completed"
                    _JOBS[job_id]["result"] = res
                    _JOBS[job_id]["progress"] = 100
                    _JOBS[job_id]["message"] = f"Found {res['count']} item(s)"
        except Exception as exc:
            logger.exception("Background search job %s failed", job_id)
            with _JOBS_LOCK:
                if job_id in _JOBS:
                    _JOBS[job_id]["status"] = "failed"
                    _JOBS[job_id]["error"] = str(exc)

    _EXECUTOR.submit(_runner)
    return job_id


def start_background_batch(
    operation: str,
    items: list[str],
    dest_dir_path: str = "",
    conflict: str = "fail",
    confirm: bool = False,
) -> str:
    """Launch a multi-file copy/move/delete operation in a background worker."""
    job_id = uuid.uuid4().hex[:12]
    cancel_event = threading.Event()

    with _JOBS_LOCK:
        _prune_old_jobs()
        _JOBS[job_id] = {
            "id": job_id,
            "kind": f"batch_{operation}",
            "status": "running",
            "processed": 0,
            "total": len(items),
            "progress": 0,
            "message": f"Starting {operation}...",
            "result": None,
            "error": None,
            "cancel_event": cancel_event,
            "created_at": time.time(),
        }

    def _runner() -> None:
        def _on_progress(done: int, total: int, current: str) -> None:
            pct = int((done / total) * 100) if total else 100
            with _JOBS_LOCK:
                if job_id in _JOBS:
                    _JOBS[job_id]["processed"] = done
                    _JOBS[job_id]["total"] = total
                    _JOBS[job_id]["progress"] = pct
                    _JOBS[job_id]["message"] = f"{operation.title()} ({done}/{total}) {current}".strip()

        try:
            res = batch_operation(
                operation=operation,
                items=items,
                dest_dir_path=dest_dir_path,
                conflict=conflict,
                confirm=confirm,
                cancel_event=cancel_event,
                progress_cb=_on_progress,
            )
            with _JOBS_LOCK:
                if job_id in _JOBS:
                    _JOBS[job_id]["status"] = "cancelled" if res.get("cancelled") else "completed"
                    _JOBS[job_id]["result"] = res
                    _JOBS[job_id]["progress"] = 100
                    _JOBS[job_id]["message"] = (
                        f"Done: {len(res['succeeded'])} succeeded, "
                        f"{len(res['skipped'])} skipped, {len(res['failed'])} failed"
                    )
        except Exception as exc:
            logger.exception("Background batch job %s failed", job_id)
            with _JOBS_LOCK:
                if job_id in _JOBS:
                    _JOBS[job_id]["status"] = "failed"
                    _JOBS[job_id]["error"] = str(exc)

    _EXECUTOR.submit(_runner)
    return job_id


def get_job_status(job_id: str) -> dict[str, Any] | None:
    """Return non-internal status snapshot of a background file job."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return None
        return {k: v for k, v in job.items() if k != "cancel_event"}


def cancel_job(job_id: str) -> bool:
    """Request cancellation of a running background file job."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return False
        event = job.get("cancel_event")
        if event:
            event.set()
        if job["status"] == "running":
            job["status"] = "cancelling"
            job["message"] = "Cancelling..."
        return True


def get_item_details(relative_path: str) -> dict[str, Any]:
    """Return extended metadata for the File Information inspector panel."""
    target, base_root = resolve_safe_path(relative_path)
    if not target.exists():
        raise FileNotFoundError("Item not found.")

    st = target.stat()
    is_dir = target.is_dir()
    base = _entry_to_dict(target, base_root, st, is_dir_hint=is_dir)
    created_ts = getattr(st, "st_birthtime", st.st_ctime)
    base["created_formatted"] = datetime.fromtimestamp(created_ts).strftime("%Y-%m-%d %H:%M")
    base["readonly"] = not os.access(target, os.W_OK)
    base["full_safe_label"] = str(target)

    if is_dir:
        child_count = 0
        try:
            with os.scandir(target) as it:
                for _ in it:
                    child_count += 1
                    if child_count >= 5000:
                        break
        except OSError:
            child_count = -1
        base["child_count"] = child_count
    return base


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


def reveal_item(relative_path: str) -> dict[str, str]:
    """Reveal a file or folder in Windows File Explorer."""
    target, _ = resolve_safe_path(relative_path)
    if not target.exists():
        raise FileNotFoundError("File or folder not found.")

    if os.name != "nt":
        raise OSError("Reveal in Explorer is only supported on Windows.")

    subprocess.Popen(["explorer.exe", f"/select,{str(target)}"], shell=False)
    return {"revealed": target.name, "relative_path": relative_path}


def list_root_presets() -> list[dict[str, str]]:
    """Return common user directories and configured permitted roots."""
    home = Path.home()
    candidates = [
        ("Documents", home / "Documents"),
        ("Desktop", home / "Desktop"),
        ("Downloads", home / "Downloads"),
        ("Pictures", home / "Pictures"),
        ("User Home", home),
    ]
    presets: list[dict[str, str]] = []
    seen: set[str] = set()
    for label, path in candidates:
        if path.exists() and path.is_dir():
            resolved = str(path.resolve())
            seen.add(resolved.lower())
            presets.append({"label": label, "path": resolved})

    for root in get_permitted_roots():
        resolved = str(root)
        if resolved.lower() not in seen:
            seen.add(resolved.lower())
            presets.append({"label": root.name or resolved, "path": resolved})

    return presets
