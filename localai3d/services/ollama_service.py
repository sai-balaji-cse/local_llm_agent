"""Local Ollama API client with connection pooling, timeout handling, and JSON extraction."""

import json
import logging
import re
from typing import Any
import requests

from config import Config, get_active_ollama_config

logger = logging.getLogger("lumen.ollama")

# Shared HTTP session avoids repeated TCP/socket setup across requests
_SESSION = requests.Session()


def check_connection() -> dict[str, Any]:
    """Check whether the local Ollama server is reachable and list available models."""
    base_url, active_model = get_active_ollama_config()
    try:
        resp = _SESSION.get(f"{base_url}/api/tags", timeout=3)
        resp.raise_for_status()
        payload = resp.json()
        models = [m.get("name", "") for m in payload.get("models", []) if m.get("name")]
        return {
            "connected": True,
            "base_url": base_url,
            "active_model": active_model,
            "models": models,
            "model_installed": any(
                m == active_model or m.startswith(f"{active_model}:") for m in models
            ),
            "error": None,
        }
    except requests.exceptions.ConnectionError:
        return {
            "connected": False,
            "base_url": base_url,
            "active_model": active_model,
            "models": [],
            "model_installed": False,
            "error": f"Could not connect to Ollama at {base_url}. Ensure Ollama is running.",
        }
    except requests.exceptions.Timeout:
        return {
            "connected": False,
            "base_url": base_url,
            "active_model": active_model,
            "models": [],
            "model_installed": False,
            "error": f"Timed out connecting to Ollama at {base_url}.",
        }
    except Exception as exc:
        logger.warning("Ollama status check failed: %s", exc)
        return {
            "connected": False,
            "base_url": base_url,
            "active_model": active_model,
            "models": [],
            "model_installed": False,
            "error": f"Ollama status check failed: {exc}",
        }


def chat(
    messages: list[dict[str, str]],
    system_prompt: str | None = None,
    json_mode: bool = False,
    temperature: float = 0.2,
    timeout: int | None = None,
) -> dict[str, Any]:
    """Send a chat completion request to the local Ollama API."""
    base_url, active_model = get_active_ollama_config()
    request_timeout = timeout or Config.OLLAMA_TIMEOUT

    formatted_messages: list[dict[str, str]] = []
    if system_prompt:
        formatted_messages.append({"role": "system", "content": system_prompt})

    for msg in messages:
        role = msg.get("role", "user")
        if role not in {"user", "assistant", "system"}:
            role = "user"
        content = str(msg.get("content", "")).strip()
        if content:
            formatted_messages.append({"role": role, "content": content})

    payload: dict[str, Any] = {
        "model": active_model,
        "messages": formatted_messages,
        "stream": False,
        "keep_alive": Config.OLLAMA_KEEP_ALIVE,
        "options": {
            "temperature": temperature,
            "num_ctx": Config.OLLAMA_NUM_CTX,
        },
    }
    if json_mode:
        payload["format"] = "json"

    try:
        resp = _SESSION.post(
            f"{base_url}/api/chat",
            json=payload,
            timeout=request_timeout,
        )
        if resp.status_code == 404:
            return {
                "ok": False,
                "content": "",
                "error": (
                    f"Model '{active_model}' was not found in Ollama. "
                    f"Run 'ollama pull {active_model}' or select an installed model in Settings."
                ),
            }
        resp.raise_for_status()
        data = resp.json()
        content = data.get("message", {}).get("content", "").strip()
        return {"ok": True, "content": content, "error": None}
    except requests.exceptions.ConnectionError:
        return {
            "ok": False,
            "content": "",
            "error": (
                f"Ollama is offline or unreachable at {base_url}. "
                "Start Ollama to use AI features; File Browsing, App Browsing, "
                "and manual Email features remain available."
            ),
        }
    except requests.exceptions.Timeout:
        logger.warning("Ollama request timed out after %ss (model=%s)", request_timeout, active_model)
        return {
            "ok": False,
            "content": "",
            "error": (
                f"Ollama took longer than {request_timeout}s to respond. "
                "Try a lighter model or a shorter request."
            ),
        }
    except Exception as exc:
        logger.exception("Ollama chat request failed")
        return {"ok": False, "content": "", "error": f"Ollama request error: {exc}"}


def extract_json(raw_text: str) -> dict[str, Any] | None:
    """Safely parse a JSON object from LLM output, stripping markdown code fences."""
    if not raw_text:
        return None

    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    brace_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if brace_match:
        try:
            parsed = json.loads(brace_match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None

    return None
