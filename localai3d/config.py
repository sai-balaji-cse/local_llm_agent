"""Application configuration, logging setup, and persistent user preferences."""

import json
import logging
import os
from pathlib import Path
from typing import Any
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
LOG_DIR = DATA_DIR / "logs"
USER_SETTINGS_FILE = DATA_DIR / "user_settings.json"
CUSTOM_APPS_FILE = DATA_DIR / "custom_apps.json"
APP_HISTORY_FILE = DATA_DIR / "app_history.json"

load_dotenv(BASE_DIR / ".env")


def configure_logging() -> logging.Logger:
    """Configure application-wide structured logging once."""
    logger = logging.getLogger("lumen")
    if logger.handlers:
        return logger

    level_name = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    level = getattr(logging, level_name, logging.INFO)
    logger.setLevel(level)

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(LOG_DIR / "lumen.log", encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        # Continue with console logging if log file cannot be opened
        pass

    return logger



configure_logging()


def get_default_permitted_root() -> Path:
    """Return a safe default root directory on Windows (Documents or User Home)."""
    env_root = os.getenv("PERMITTED_ROOT_DIR", "").strip()
    if env_root:
        candidate = Path(env_root).expanduser()
        if candidate.exists() and candidate.is_dir():
            return candidate.resolve()

    documents = Path.home() / "Documents"
    if documents.exists() and documents.is_dir():
        return documents.resolve()

    return Path.home().resolve()


class Config:
    """Centralized configuration for Flask, Ollama, Files, and Email."""

    SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "local-ai-assistant-dev-key")
    HOST = os.getenv("FLASK_HOST", "127.0.0.1")
    PORT = int(os.getenv("FLASK_PORT", "5000"))
    DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"

    OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    DEFAULT_OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")
    OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "60"))
    OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "4096"))
    OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "10m")

    SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS", "").strip()
    EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD", "").strip()

    MAX_SEARCH_RESULTS = int(os.getenv("MAX_SEARCH_RESULTS", "500"))
    DEFAULT_PAGE_SIZE = int(os.getenv("DEFAULT_PAGE_SIZE", "200"))
    DIRECTORY_CACHE_TTL = int(os.getenv("DIRECTORY_CACHE_TTL", "15"))
    MAX_CHAT_HISTORY = 12


def ensure_data_dir() -> None:
    """Create the local data directory if it does not exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _normalize_roots(primary: str, extra_roots: list[str] | None = None) -> list[str]:
    """Return deduplicated list of existing resolved root directories."""
    seen: set[str] = set()
    normalized: list[str] = []
    candidates = [primary, *(extra_roots or [])]
    for raw in candidates:
        text = str(raw or "").strip()
        if not text:
            continue
        try:
            p = Path(text).expanduser().resolve()
            if p.exists() and p.is_dir():
                key = str(p).lower()
                if key not in seen:
                    seen.add(key)
                    normalized.append(str(p))
        except OSError:
            continue
    return normalized


def load_user_settings() -> dict[str, Any]:
    """Load non-sensitive runtime preferences (model, permitted root(s))."""
    ensure_data_dir()
    default_root = str(get_default_permitted_root())
    defaults: dict[str, Any] = {
        "ollama_model": Config.DEFAULT_OLLAMA_MODEL,
        "ollama_base_url": Config.OLLAMA_BASE_URL,
        "permitted_root": default_root,
        "permitted_roots": [default_root],
    }
    if not USER_SETTINGS_FILE.exists():
        save_user_settings(defaults)
        return defaults

    try:
        with USER_SETTINGS_FILE.open("r", encoding="utf-8") as fh:
            stored = json.load(fh)
        if not isinstance(stored, dict):
            return defaults
        merged: dict[str, Any] = {**defaults, **stored}
        root_path = Path(str(merged["permitted_root"])).expanduser()
        if not root_path.exists() or not root_path.is_dir():
            merged["permitted_root"] = default_root
        else:
            merged["permitted_root"] = str(root_path.resolve())

        extra = merged.get("permitted_roots") if isinstance(merged.get("permitted_roots"), list) else []
        merged["permitted_roots"] = _normalize_roots(merged["permitted_root"], extra) or [merged["permitted_root"]]
        return merged
    except (OSError, json.JSONDecodeError):
        return defaults


def save_user_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Persist non-sensitive runtime preferences to disk."""
    ensure_data_dir()
    primary_root = str(settings.get("permitted_root") or get_default_permitted_root()).strip()
    try:
        primary_resolved = str(Path(primary_root).expanduser().resolve())
    except OSError:
        primary_resolved = str(get_default_permitted_root())

    extra = settings.get("permitted_roots") if isinstance(settings.get("permitted_roots"), list) else []
    roots = _normalize_roots(primary_resolved, extra)
    if not roots:
        roots = [primary_resolved]

    current: dict[str, Any] = {
        "ollama_model": str(settings.get("ollama_model") or Config.DEFAULT_OLLAMA_MODEL).strip(),
        "ollama_base_url": str(settings.get("ollama_base_url") or Config.OLLAMA_BASE_URL).strip().rstrip("/"),
        "permitted_root": primary_resolved,
        "permitted_roots": roots,
    }
    with USER_SETTINGS_FILE.open("w", encoding="utf-8") as fh:
        json.dump(current, fh, indent=2)
    return current


def get_permitted_root() -> Path:
    """Return the currently configured and validated active permitted root directory."""
    settings = load_user_settings()
    candidate = Path(settings["permitted_root"]).resolve()
    if candidate.exists() and candidate.is_dir():
        return candidate
    return get_default_permitted_root()


def get_permitted_roots() -> list[Path]:
    """Return all configured permitted root directories."""
    settings = load_user_settings()
    roots: list[Path] = []
    for raw in settings.get("permitted_roots", []):
        p = Path(raw)
        if p.exists() and p.is_dir():
            roots.append(p.resolve())
    if not roots:
        roots.append(get_permitted_root())
    return roots


def get_active_ollama_config() -> tuple[str, str]:
    """Return active (base_url, model_name) from saved settings."""
    settings = load_user_settings()
    return settings["ollama_base_url"], settings["ollama_model"]
