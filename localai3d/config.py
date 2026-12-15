"""Application configuration and persistent user preferences."""

import json
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
USER_SETTINGS_FILE = DATA_DIR / "user_settings.json"
CUSTOM_APPS_FILE = DATA_DIR / "custom_apps.json"

load_dotenv(BASE_DIR / ".env")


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

    SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS", "").strip()
    EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD", "").strip()

    MAX_SEARCH_RESULTS = 200
    MAX_CHAT_HISTORY = 12


def ensure_data_dir() -> None:
    """Create the local data directory if it does not exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_user_settings() -> dict:
    """Load non-sensitive runtime preferences (model, permitted root)."""
    ensure_data_dir()
    defaults = {
        "ollama_model": Config.DEFAULT_OLLAMA_MODEL,
        "ollama_base_url": Config.OLLAMA_BASE_URL,
        "permitted_root": str(get_default_permitted_root()),
    }
    if not USER_SETTINGS_FILE.exists():
        save_user_settings(defaults)
        return defaults

    try:
        with USER_SETTINGS_FILE.open("r", encoding="utf-8") as fh:
            stored = json.load(fh)
        if not isinstance(stored, dict):
            return defaults
        merged = {**defaults, **stored}
        root_path = Path(merged["permitted_root"])
        if not root_path.exists() or not root_path.is_dir():
            merged["permitted_root"] = defaults["permitted_root"]
        return merged
    except (OSError, json.JSONDecodeError):
        return defaults


def save_user_settings(settings: dict) -> dict:
    """Persist non-sensitive runtime preferences to disk."""
    ensure_data_dir()
    current = {
        "ollama_model": str(settings.get("ollama_model") or Config.DEFAULT_OLLAMA_MODEL).strip(),
        "ollama_base_url": str(settings.get("ollama_base_url") or Config.OLLAMA_BASE_URL).strip().rstrip("/"),
        "permitted_root": str(settings.get("permitted_root") or get_default_permitted_root()).strip(),
    }
    with USER_SETTINGS_FILE.open("w", encoding="utf-8") as fh:
        json.dump(current, fh, indent=2)
    return current


def get_permitted_root() -> Path:
    """Return the currently configured and validated permitted root directory."""
    settings = load_user_settings()
    candidate = Path(settings["permitted_root"]).resolve()
    if candidate.exists() and candidate.is_dir():
        return candidate
    return get_default_permitted_root()


def get_active_ollama_config() -> tuple[str, str]:
    """Return active (base_url, model_name) from saved settings."""
    settings = load_user_settings()
    return settings["ollama_base_url"], settings["ollama_model"]
