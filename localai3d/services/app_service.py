"""Allowlisted Windows application launcher with custom shortcut support."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from config import CUSTOM_APPS_FILE, ensure_data_dir

ALLOWED_SHORTCUT_EXTENSIONS = {".exe", ".lnk", ".bat", ".cmd", ".msc"}

# Predefined safe Windows applications with executable resolution hints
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


def _resolve_candidate(candidate: str) -> str | None:
    """Resolve an executable path or PATH command safely."""
    expanded = os.path.expandvars(candidate.strip())
    p = Path(expanded)
    if p.is_absolute():
        if p.exists() and p.is_file():
            return str(p)
        return None
    found = shutil.which(expanded)
    return found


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


def list_apps() -> list[dict[str, Any]]:
    """Return built-in and custom applications with availability status."""
    items: list[dict[str, Any]] = []

    for app in BUILTIN_APPS:
        resolved = None
        for cand in app["candidates"]:
            resolved = _resolve_candidate(cand)
            if resolved:
                break
        items.append({
            "id": app["id"],
            "name": app["name"],
            "category": app["category"],
            "icon": app["icon"],
            "aliases": app["aliases"],
            "available": resolved is not None,
            "executable": resolved or app["candidates"][-1],
            "is_custom": False,
        })

    for custom in _load_custom_apps():
        exe = custom.get("executable", "")
        resolved = _resolve_candidate(exe)
        items.append({
            "id": custom["id"],
            "name": custom["name"],
            "category": "Custom",
            "icon": "app-window",
            "aliases": custom.get("aliases", [custom["name"].lower()]),
            "available": resolved is not None,
            "executable": resolved or exe,
            "is_custom": True,
        })

    return items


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
    app_id = f"custom_{slug}_{len(custom_apps) + 1}"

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
    """Match a natural-language app name or ID strictly against the allowlist."""
    needle = (query or "").strip().lower()
    if not needle:
        return None

    # Reject strings containing shell metacharacters or CLI flags
    if any(ch in needle for ch in ("&", "|", ";", ">", "<", "$", "`", "\\", "/")):
        return None
    if any(part.startswith("-") for part in needle.split()):
        return None

    # Strip common polite/command prefixes (supports chained phrases like "please open notepad")
    prefixes = ("please ", "can you ", "could you ", "open ", "launch ", "start ", "run ")
    changed = True
    while changed:
        changed = False
        for prefix in prefixes:
            if needle.startswith(prefix):
                needle = needle[len(prefix):].strip()
                changed = True

    apps = list_apps()

    # Exact ID or name match first
    for app in apps:
        if needle == app["id"].lower() or needle == app["name"].lower():
            return app

    # Alias exact match
    for app in apps:
        if any(needle == alias.lower() for alias in app["aliases"]):
            return app

    # Substring match across app name or exact whole-word alias match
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
    """Launch an allowlisted application safely without shell execution."""
    match = find_matching_app(app_identifier)
    if not match:
        raise LookupError(
            f"Application '{app_identifier}' is not in the allowed applications list. "
            "You can add a custom shortcut in the App Launcher module."
        )

    if not match["available"]:
        raise FileNotFoundError(
            f"{match['name']} could not be found on this PC ({match['executable']}). "
            "Check that it is installed or add its exact path in App Launcher."
        )

    exe_path = match["executable"]
    ext = Path(exe_path).suffix.lower()

    if ext == ".lnk" and hasattr(os, "startfile"):
        os.startfile(exe_path)
    elif ext in {".bat", ".cmd"}:
        subprocess.Popen(["cmd.exe", "/c", exe_path], shell=False)
    else:
        subprocess.Popen([exe_path], shell=False)

    return {
        "launched": True,
        "app": {
            "id": match["id"],
            "name": match["name"],
            "executable": exe_path,
        },
    }
