"""Validated Windows application discovery, browsing, recent history, and safe launching."""

import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from typing import Any

from config import APP_HISTORY_FILE, CUSTOM_APPS_FILE, ensure_data_dir

logger = logging.getLogger("lumen.apps")

ALLOWED_SHORTCUT_EXTENSIONS = {".exe", ".lnk", ".bat", ".cmd", ".msc"}
SKIP_DISCOVERED_KEYWORDS = (
    "uninstall",
    "unins000",
    "setup",
    "readme",
    "release notes",
    "license",
    "manual",
    "documentation",
    "help",
    "website",
    "update",
    "updater",
)

# Predefined core Windows applications with executable resolution hints
BUILTIN_APPS: list[dict[str, Any]] = [
    {
        "id": "notepad",
        "name": "Notepad",
        "category": "Utilities",
        "icon": "file-text",
        "aliases": ["notepad", "text editor", "note pad"],
        "candidates": ["notepad.exe"],
    },
    {
        "id": "calculator",
        "name": "Calculator",
        "category": "Utilities",
        "icon": "calculator",
        "aliases": ["calculator", "calc"],
        "candidates": ["calc.exe"],
    },
    {
        "id": "explorer",
        "name": "File Explorer",
        "category": "System",
        "icon": "folder",
        "aliases": ["file explorer", "explorer", "windows explorer", "files"],
        "candidates": ["explorer.exe"],
    },
    {
        "id": "chrome",
        "name": "Google Chrome",
        "category": "Browser",
        "icon": "globe",
        "aliases": ["chrome", "google chrome", "browser"],
        "candidates": [
            r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe",
            r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe",
            r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
            "chrome.exe",
        ],
    },
    {
        "id": "edge",
        "name": "Microsoft Edge",
        "category": "Browser",
        "icon": "compass",
        "aliases": ["edge", "microsoft edge", "msedge"],
        "candidates": [
            r"%PROGRAMFILES(X86)%\Microsoft\Edge\Application\msedge.exe",
            r"%PROGRAMFILES%\Microsoft\Edge\Application\msedge.exe",
            "msedge.exe",
        ],
    },
    {
        "id": "vscode",
        "name": "VS Code",
        "category": "Development",
        "icon": "code-2",
        "aliases": ["vs code", "vscode", "visual studio code", "code"],
        "candidates": [
            r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
            r"%PROGRAMFILES%\Microsoft VS Code\Code.exe",
            "Code.exe",
        ],
    },
    {
        "id": "paint",
        "name": "Paint",
        "category": "Creative",
        "icon": "palette",
        "aliases": ["paint", "mspaint", "ms paint"],
        "candidates": ["mspaint.exe"],
    },
    {
        "id": "terminal",
        "name": "Windows Terminal",
        "category": "System",
        "icon": "terminal",
        "aliases": ["terminal", "windows terminal", "wt"],
        "candidates": [
            r"%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe",
            "wt.exe",
        ],
    },
    {
        "id": "cmd",
        "name": "Command Prompt",
        "category": "System",
        "icon": "square-terminal",
        "aliases": ["cmd", "command prompt"],
        "candidates": ["cmd.exe"],
    },
    {
        "id": "powershell",
        "name": "PowerShell",
        "category": "System",
        "icon": "terminal-square",
        "aliases": ["powershell", "ps"],
        "candidates": ["powershell.exe"],
    },
    {
        "id": "snipping_tool",
        "name": "Snipping Tool",
        "category": "Utilities",
        "icon": "scissors",
        "aliases": ["snipping tool", "screenshot", "snip"],
        "candidates": [
            r"%LOCALAPPDATA%\Microsoft\WindowsApps\SnippingTool.exe",
            "SnippingTool.exe",
        ],
    },
    {
        "id": "task_manager",
        "name": "Task Manager",
        "category": "System",
        "icon": "activity",
        "aliases": ["task manager", "taskmgr"],
        "candidates": ["taskmgr.exe"],
    },
]

_DISCOVERY_LOCK = threading.Lock()
_DISCOVERY_CACHE: tuple[float, list[dict[str, Any]]] | None = None
_DISCOVERY_TTL_SECONDS = 90


def _resolve_candidate(candidate: str) -> str | None:
    """Resolve an executable path or PATH command safely."""
    expanded = os.path.expandvars(candidate.strip())
    p = Path(expanded)
    if p.is_absolute():
        if p.exists() and p.is_file():
            return str(p)
        return None
    return shutil.which(expanded)


def _guess_category_and_icon(name: str) -> tuple[str, str]:
    """Assign a clean category and Lucide icon name from an application name."""
    lower = name.lower()
    if any(k in lower for k in ("chrome", "firefox", "edge", "brave", "opera", "browser")):
        return "Browser", "globe"
    if any(k in lower for k in ("code", "studio", "python", "git", "node", "docker", "terminal", "postman", "pycharm")):
        return "Development", "code-2"
    if any(k in lower for k in ("word", "excel", "powerpoint", "onenote", "outlook", "notion", "obsidian", "acrobat", "office", "libreoffice")):
        return "Productivity", "file-spreadsheet"
    if any(k in lower for k in ("vlc", "spotify", "music", "media", "obs", "audacity", "player", "video")):
        return "Media", "play-circle"
    if any(k in lower for k in ("photoshop", "gimp", "blender", "figma", "paint", "inkscape")):
        return "Creative", "palette"
    if any(k in lower for k in ("setting", "control", "registry", "manager", "defender", "system", "cmd", "powershell")):
        return "System", "settings"
    return "Installed", "app-window"


def _scan_start_menu_shortcuts() -> list[dict[str, Any]]:
    """Discover installed Windows applications from Start Menu .lnk shortcuts."""
    if os.name != "nt":
        return []

    roots = [
        os.environ.get("APPDATA", "") + r"\Microsoft\Windows\Start Menu\Programs",
        os.environ.get("PROGRAMDATA", "") + r"\Microsoft\Windows\Start Menu\Programs",
    ]
    discovered: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    def _walk(folder: Path, depth: int) -> None:
        if depth > 3:
            return
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            _walk(Path(entry.path), depth + 1)
                        elif entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(".lnk"):
                            stem = Path(entry.name).stem.strip()
                            lower = stem.lower()
                            if not stem or any(skip in lower for skip in SKIP_DISCOVERED_KEYWORDS):
                                continue
                            if lower in seen_names:
                                continue
                            seen_names.add(lower)
                            category, icon = _guess_category_and_icon(stem)
                            slug = "".join(ch if ch.isalnum() else "_" for ch in lower).strip("_") or "app"
                            discovered.append({
                                "id": f"win_{slug}",
                                "name": stem,
                                "category": category,
                                "icon": icon,
                                "aliases": [lower],
                                "available": True,
                                "executable": str(Path(entry.path).resolve()),
                                "is_custom": False,
                                "source": "Start Menu",
                            })
                    except OSError:
                        continue
        except OSError:
            return

    for raw_root in roots:
        if not raw_root:
            continue
        p = Path(raw_root)
        if p.exists() and p.is_dir():
            _walk(p, 0)

    return discovered


def _scan_registry_app_paths() -> list[dict[str, Any]]:
    """Discover executables registered in Windows App Paths registry keys."""
    if os.name != "nt":
        return []
    try:
        import winreg
    except ImportError:
        return []

    results: list[dict[str, Any]] = []
    subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, subkey) as root_key:
                idx = 0
                while True:
                    try:
                        exe_name = winreg.EnumKey(root_key, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(root_key, exe_name) as app_key:
                            val, _ = winreg.QueryValueEx(app_key, "")
                    except OSError:
                        continue
                    clean_path = os.path.expandvars(str(val or "").strip().strip('"'))
                    if not clean_path:
                        continue
                    p = Path(clean_path)
                    if p.exists() and p.is_file() and p.suffix.lower() in ALLOWED_SHORTCUT_EXTENSIONS:
                        stem = p.stem.strip()
                        lower = stem.lower()
                        if not stem or any(skip in lower for skip in SKIP_DISCOVERED_KEYWORDS):
                            continue
                        category, icon = _guess_category_and_icon(stem)
                        slug = "".join(ch if ch.isalnum() else "_" for ch in lower).strip("_") or "app"
                        results.append({
                            "id": f"reg_{slug}",
                            "name": stem.title() if stem.islower() else stem,
                            "category": category,
                            "icon": icon,
                            "aliases": [lower, exe_name.lower()],
                            "available": True,
                            "executable": str(p.resolve()),
                            "is_custom": False,
                            "source": "Windows Registry",
                        })
        except OSError:
            continue
    return results


def discover_windows_apps(force_refresh: bool = False) -> list[dict[str, Any]]:
    """Return cached list of discovered Windows applications."""
    global _DISCOVERY_CACHE
    now = time.monotonic()
    with _DISCOVERY_LOCK:
        if not force_refresh and _DISCOVERY_CACHE and (now - _DISCOVERY_CACHE[0]) <= _DISCOVERY_TTL_SECONDS:
            return list(_DISCOVERY_CACHE[1])

    merged: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for entry in _scan_start_menu_shortcuts() + _scan_registry_app_paths():
        key = entry["name"].lower()
        if key not in seen_names:
            seen_names.add(key)
            merged.append(entry)

    with _DISCOVERY_LOCK:
        _DISCOVERY_CACHE = (now, merged)
    return list(merged)


def _load_custom_apps() -> list[dict[str, Any]]:
    """Load user-added custom shortcuts from disk."""
    ensure_data_dir()
    if not CUSTOM_APPS_FILE.exists():
        return []
    try:
        with CUSTOM_APPS_FILE.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save_custom_apps(apps: list[dict[str, Any]]) -> None:
    """Persist user-added custom shortcuts to disk."""
    ensure_data_dir()
    with CUSTOM_APPS_FILE.open("w", encoding="utf-8") as fh:
        json.dump(apps, fh, indent=2)


def _load_app_history() -> list[dict[str, Any]]:
    """Load recently launched applications from disk."""
    ensure_data_dir()
    if not APP_HISTORY_FILE.exists():
        return []
    try:
        with APP_HISTORY_FILE.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _record_app_launch(app: dict[str, Any]) -> None:
    """Record a launched application at the top of recent history."""
    ensure_data_dir()
    history = [h for h in _load_app_history() if h.get("id") != app["id"]]
    history.insert(0, {
        "id": app["id"],
        "name": app["name"],
        "icon": app.get("icon", "app-window"),
        "category": app.get("category", "Utilities"),
        "launched_at": time.time(),
    })
    try:
        with APP_HISTORY_FILE.open("w", encoding="utf-8") as fh:
            json.dump(history[:10], fh, indent=2)
    except OSError as exc:
        logger.debug("Could not write app history: %s", exc)


def get_recent_apps() -> list[dict[str, Any]]:
    """Return recently launched applications with current availability."""
    history = _load_app_history()
    if not history:
        return []
    catalog = {a["id"]: a for a in list_apps(include_discovered=True)}
    recent: list[dict[str, Any]] = []
    for entry in history:
        app_id = entry.get("id")
        if app_id in catalog:
            recent.append({**catalog[app_id], "launched_at": entry.get("launched_at")})
    return recent[:6]


def list_apps(
    query: str = "",
    category: str = "",
    sort: str = "name_asc",
    include_discovered: bool = True,
    force_refresh: bool = False,
) -> list[dict[str, Any]]:
    """Return built-in, discovered Windows, and custom applications with optional filter & sort."""
    items: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    seen_ids: set[str] = set()

    for app in BUILTIN_APPS:
        resolved = None
        for cand in app["candidates"]:
            resolved = _resolve_candidate(cand)
            if resolved:
                break
        seen_names.add(app["name"].lower())
        seen_ids.add(app["id"])
        items.append({
            "id": app["id"],
            "name": app["name"],
            "category": app["category"],
            "icon": app["icon"],
            "aliases": app["aliases"],
            "available": resolved is not None,
            "executable": resolved or app["candidates"][-1],
            "is_custom": False,
            "source": "Built-in",
        })

    for custom in _load_custom_apps():
        exe = custom.get("executable", "")
        resolved = _resolve_candidate(exe)
        seen_names.add(custom["name"].lower())
        seen_ids.add(custom["id"])
        items.append({
            "id": custom["id"],
            "name": custom["name"],
            "category": "Custom",
            "icon": "app-window",
            "aliases": custom.get("aliases", [custom["name"].lower()]),
            "available": resolved is not None,
            "executable": resolved or exe,
            "is_custom": True,
            "source": "Custom Shortcut",
        })

    if include_discovered:
        for disc in discover_windows_apps(force_refresh=force_refresh):
            if disc["name"].lower() in seen_names or disc["id"] in seen_ids:
                continue
            seen_names.add(disc["name"].lower())
            seen_ids.add(disc["id"])
            items.append(disc)

    q = (query or "").strip().lower()
    cat = (category or "").strip()

    if q:
        items = [
            a for a in items
            if q in a["name"].lower()
            or q in a["category"].lower()
            or any(q in al.lower() for al in a.get("aliases", []))
        ]

    if cat and cat.lower() != "all":
        items = [a for a in items if a["category"].lower() == cat.lower()]

    if sort == "name_desc":
        items.sort(key=lambda x: x["name"].lower(), reverse=True)
    elif sort == "available_first":
        items.sort(key=lambda x: (not x["available"], x["name"].lower()))
    elif sort == "name_asc":
        items.sort(key=lambda x: x["name"].lower())

    return items


def search_apps(query: str) -> list[dict[str, Any]]:
    """Search allowlisted and discovered applications by name or alias."""
    return list_apps(query=query, sort="available_first")


def add_custom_app(name: str, executable_path: str, aliases: str = "") -> dict[str, Any]:
    """Validate and store a custom Windows application shortcut."""
    clean_name = (name or "").strip()
    clean_path = (executable_path or "").strip().strip('"')
    if not clean_name:
        raise ValueError("Application name is required.")
    if not clean_path:
        raise ValueError("Executable path is required.")
    if any(bad in clean_path for bad in ("&", "|", ";", ">", "<", "\n", "\r")):
        raise ValueError("Executable path contains disallowed characters.")

    expanded = os.path.expandvars(clean_path)
    path_obj = Path(expanded)
    resolved = None

    if path_obj.is_absolute():
        if not path_obj.exists() or not path_obj.is_file():
            raise FileNotFoundError(f"Executable not found at: {expanded}")
        if path_obj.suffix.lower() not in ALLOWED_SHORTCUT_EXTENSIONS:
            raise ValueError(
                f"Only Windows executables or shortcuts ({', '.join(sorted(ALLOWED_SHORTCUT_EXTENSIONS))}) are allowed."
            )
        resolved = str(path_obj.resolve())
    else:
        found = shutil.which(expanded)
        if not found:
            raise FileNotFoundError(f"Could not find executable '{expanded}' on PATH.")
        if Path(found).suffix.lower() not in ALLOWED_SHORTCUT_EXTENSIONS:
            raise ValueError("Target is not an allowed executable type.")
        resolved = found

    alias_list = [a.strip().lower() for a in aliases.split(",") if a.strip()]
    if clean_name.lower() not in alias_list:
        alias_list.insert(0, clean_name.lower())

    custom_apps = _load_custom_apps()
    slug = "".join(ch if ch.isalnum() else "_" for ch in clean_name.lower()).strip("_") or "app"
    app_id = f"custom_{slug}_{int(time.time() * 1000) % 100000}"

    new_entry = {
        "id": app_id,
        "name": clean_name,
        "executable": resolved,
        "aliases": alias_list,
    }
    custom_apps.append(new_entry)
    _save_custom_apps(custom_apps)

    return {
        **new_entry,
        "category": "Custom",
        "icon": "app-window",
        "available": True,
        "is_custom": True,
        "source": "Custom Shortcut",
    }


def remove_custom_app(app_id: str) -> bool:
    """Remove a user-added custom shortcut by ID."""
    custom_apps = _load_custom_apps()
    remaining = [a for a in custom_apps if a.get("id") != app_id]
    if len(remaining) == len(custom_apps):
        return False
    _save_custom_apps(remaining)
    return True


def find_matching_app(query: str) -> dict[str, Any] | None:
    """Match a natural-language app name or ID strictly against the validated catalog."""
    needle = (query or "").strip().lower()
    if not needle:
        return None

    # Reject strings containing shell metacharacters or CLI flags
    if any(ch in needle for ch in ("&", "|", ";", ">", "<", "$", "`", "\\", "/")):
        return None
    if any(part.startswith("-") for part in needle.split()):
        return None

    prefixes = ("please ", "can you ", "could you ", "open ", "launch ", "start ", "run ", "find ")
    changed = True
    while changed:
        changed = False
        for prefix in prefixes:
            if needle.startswith(prefix):
                needle = needle[len(prefix):].strip()
                changed = True

    if not needle:
        return None

    apps = list_apps(include_discovered=True)

    # Exact ID or name match first
    for app in apps:
        if needle == app["id"].lower() or needle == app["name"].lower():
            return app

    # Alias exact match
    for app in apps:
        if any(needle == alias.lower() for alias in app["aliases"]):
            return app

    # Substring match across app name or whole-word alias match
    needle_tokens = set(needle.split())
    for app in apps:
        if needle in app["name"].lower():
            return app
        for alias in app["aliases"]:
            alias_l = alias.lower()
            if needle in alias_l:
                return app
            alias_tokens = set(alias_l.split())
            if alias_tokens.issubset(needle_tokens) and len(needle_tokens) <= len(alias_tokens) + 2:
                return app

    return None


def launch_app(app_identifier: str) -> dict[str, Any]:
    """Launch a validated application safely without shell execution."""
    match = find_matching_app(app_identifier)
    if not match:
        raise LookupError(
            f"Application '{app_identifier}' is not in the recognized applications list. "
            "You can add a custom shortcut in App Browsing."
        )

    if not match["available"]:
        raise FileNotFoundError(
            f"{match['name']} could not be found on this PC ({match['executable']}). "
            "Check that it is installed or add its exact path in App Browsing."
        )

    exe_path = match["executable"]
    ext = Path(exe_path).suffix.lower()

    try:
        if ext == ".lnk" and hasattr(os, "startfile"):
            os.startfile(exe_path)
        elif ext in {".bat", ".cmd"}:
            subprocess.Popen(["cmd.exe", "/c", exe_path], shell=False)
        else:
            subprocess.Popen([exe_path], shell=False)
    except OSError as exc:
        logger.warning("Failed to launch %s (%s): %s", match["name"], exe_path, exc)
        raise

    _record_app_launch(match)

    return {
        "launched": True,
        "app": {
            "id": match["id"],
            "name": match["name"],
            "executable": exe_path,
            "category": match.get("category", ""),
        },
    }
