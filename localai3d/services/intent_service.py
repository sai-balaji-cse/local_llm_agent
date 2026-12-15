"""Structured intent interpretation and strict validation for local LLM outputs."""

from typing import Any

from config import Config
from services import ollama_service
from services.file_service import EXTENSION_GROUPS

ALLOWED_INTENTS = {
    "chat",
    "search_files",
    "list_files",
    "create_folder",
    "create_file",
    "open_file",
    "move_item",
    "copy_item",
    "rename_item",
    "delete_item",
    "launch_app",
    "find_app",
    "compose_email",
    "help",
}

ALLOWED_DATE_FILTERS = {"", "today", "yesterday", "last_7_days", "last_30_days"}

INTENT_SYSTEM_PROMPT = """You are Lumen, a concise local AI personal assistant on Windows.
Analyze the user's message and respond ONLY with one valid JSON object:

{
  "intent": "<one of: chat, search_files, list_files, create_folder, create_file, open_file, move_item, copy_item, rename_item, delete_item, launch_app, find_app, compose_email, help>",
  "parameters": { ... },
  "reply": "<concise helpful reply>"
}

Intent rules:
1. "search_files": Find files or folders.
   parameters: {"query":"", "extension":"", "category":"|pdf|images|documents|videos|audio|archives|code|folders|recent", "date_filter":"|today|yesterday|last_7_days|last_30_days", "subpath":""}
2. "list_files": List files in a folder.
   parameters: {"subpath":""}
3. "create_folder": Create a new folder.
   parameters: {"folder_name":"", "parent_path":""}
4. "create_file": Create a new text file.
   parameters: {"file_name":"", "parent_path":"", "content":""}
5. "open_file": Open a file.
   parameters: {"query":""}
6. "move_item": Move a file or folder (requires user confirmation in UI).
   parameters: {"source":"", "dest_dir":""}
7. "copy_item": Copy a file or folder (requires user confirmation in UI).
   parameters: {"source":"", "dest_dir":""}
8. "rename_item": Rename a file or folder (requires user confirmation in UI).
   parameters: {"source":"", "new_name":""}
9. "delete_item": Delete a file or folder (ALWAYS requires explicit user confirmation in UI).
   parameters: {"target":""}
10. "launch_app": Launch a Windows application (e.g. Chrome, Notepad, Calculator).
    parameters: {"app_name":""}
11. "find_app": Search installed Windows applications without launching yet.
    parameters: {"query":""}
12. "compose_email": Draft or rewrite an email.
    parameters: {"to":"", "cc":"", "bcc":"", "subject":"", "body":""}
13. "help": User asks what Lumen can do. parameters: {}
14. "chat": General conversation/questions. parameters: {}

Safety rules:
- NEVER output shell commands, PowerShell commands, or Python code to execute.
- Keep responses concise and structured."""

FILE_SEARCH_SYSTEM_PROMPT = """Translate the natural-language file search request into one JSON object:
{
  "query": "<filename keyword or empty string>",
  "extension": "<optional .ext like .pdf or empty string>",
  "category": "<one of: '', 'pdf', 'images', 'documents', 'videos', 'audio', 'archives', 'code', 'folders', 'recent'>",
  "date_filter": "<one of: '', 'today', 'yesterday', 'last_7_days', 'last_30_days'>"
}
Respond ONLY with valid JSON."""


def _sanitize_str(value: Any, max_len: int = 500) -> str:
    """Convert to trimmed string bounded by max_len."""
    if value is None:
        return ""
    return str(value).strip()[:max_len]


def _validate_intent_payload(raw: dict[str, Any] | None, fallback_text: str) -> dict[str, Any]:
    """Validate LLM-generated intent JSON against strict allowlists."""
    if not raw:
        return {
            "intent": "chat",
            "parameters": {},
            "reply": fallback_text or "I processed your message.",
        }

    intent = _sanitize_str(raw.get("intent"), 40).lower()
    if intent not in ALLOWED_INTENTS:
        intent = "chat"

    params_in = raw.get("parameters")
    if not isinstance(params_in, dict):
        params_in = {}

    reply = _sanitize_str(raw.get("reply"), 4000)
    validated_params: dict[str, Any] = {}

    if intent == "search_files":
        ext = _sanitize_str(params_in.get("extension"), 16).lower()
        if ext and not ext.startswith("."):
            ext = f".{ext}"
        if ext and not ext[1:].isalnum():
            ext = ""

        allowed_cats = set(EXTENSION_GROUPS) | {"folders", "recent"}
        cat = _sanitize_str(params_in.get("category"), 20).lower()
        if cat not in allowed_cats:
            cat = ""

        date_filter = _sanitize_str(params_in.get("date_filter"), 20).lower()
        if date_filter not in ALLOWED_DATE_FILTERS:
            date_filter = ""

        validated_params = {
            "query": _sanitize_str(params_in.get("query"), 120),
            "extension": ext,
            "category": cat,
            "date_filter": date_filter,
            "subpath": _sanitize_str(params_in.get("subpath"), 240),
        }
    elif intent == "list_files":
        validated_params = {
            "subpath": _sanitize_str(params_in.get("subpath"), 240),
        }
    elif intent == "create_folder":
        validated_params = {
            "folder_name": _sanitize_str(params_in.get("folder_name"), 120),
            "parent_path": _sanitize_str(params_in.get("parent_path"), 240),
        }
    elif intent == "create_file":
        validated_params = {
            "file_name": _sanitize_str(params_in.get("file_name"), 120),
            "parent_path": _sanitize_str(params_in.get("parent_path"), 240),
            "content": _sanitize_str(params_in.get("content"), 4000),
        }
    elif intent == "open_file":
        validated_params = {
            "query": _sanitize_str(params_in.get("query") or params_in.get("filename") or params_in.get("path"), 240),
        }
    elif intent in {"move_item", "copy_item"}:
        validated_params = {
            "source": _sanitize_str(params_in.get("source") or params_in.get("file") or params_in.get("path"), 240),
            "dest_dir": _sanitize_str(params_in.get("dest_dir") or params_in.get("destination") or "", 240),
        }
    elif intent == "rename_item":
        validated_params = {
            "source": _sanitize_str(params_in.get("source") or params_in.get("path") or "", 240),
            "new_name": _sanitize_str(params_in.get("new_name") or "", 120),
        }
    elif intent == "delete_item":
        validated_params = {
            "target": _sanitize_str(params_in.get("target") or params_in.get("path") or params_in.get("query"), 240),
        }
    elif intent == "launch_app":
        validated_params = {
            "app_name": _sanitize_str(params_in.get("app_name") or params_in.get("app"), 80),
        }
    elif intent == "find_app":
        validated_params = {
            "query": _sanitize_str(params_in.get("query") or params_in.get("app_name") or params_in.get("app"), 80),
        }
    elif intent == "compose_email":
        validated_params = {
            "to": _sanitize_str(params_in.get("to"), 300),
            "cc": _sanitize_str(params_in.get("cc"), 300),
            "bcc": _sanitize_str(params_in.get("bcc"), 300),
            "subject": _sanitize_str(params_in.get("subject"), 200),
            "body": _sanitize_str(params_in.get("body"), 4000),
        }

    if not reply:
        reply = "Done."

    return {
        "intent": intent,
        "parameters": validated_params,
        "reply": reply,
    }


def interpret_message(user_message: str, history: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Send user message + recent history to Ollama and return validated intent."""
    messages: list[dict[str, str]] = []
    if history:
        for item in history[-Config.MAX_CHAT_HISTORY:]:
            role = item.get("role", "user")
            content = _sanitize_str(item.get("content"), 2000)
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})

    messages.append({"role": "user", "content": user_message})

    llm_resp = ollama_service.chat(
        messages=messages,
        system_prompt=INTENT_SYSTEM_PROMPT,
        json_mode=True,
        temperature=0.15,
    )

    if not llm_resp["ok"]:
        return {
            "ok": False,
            "intent": "chat",
            "parameters": {},
            "reply": "",
            "error": llm_resp["error"],
        }

    parsed = ollama_service.extract_json(llm_resp["content"])
    validated = _validate_intent_payload(parsed, llm_resp["content"])
    return {"ok": True, **validated, "error": None}


def parse_file_search_query(natural_query: str) -> dict[str, Any]:
    """Use the local LLM to convert a natural-language file query into structured filters."""
    llm_resp = ollama_service.chat(
        messages=[{"role": "user", "content": natural_query}],
        system_prompt=FILE_SEARCH_SYSTEM_PROMPT,
        json_mode=True,
        temperature=0.1,
    )
    if not llm_resp["ok"]:
        return {"ok": False, "filters": None, "error": llm_resp["error"]}

    parsed = ollama_service.extract_json(llm_resp["content"]) or {}
    validated = _validate_intent_payload(
        {"intent": "search_files", "parameters": parsed, "reply": "ok"},
        "",
    )
    return {"ok": True, "filters": validated["parameters"], "error": None}


def generate_or_refine_email(
    prompt: str = "",
    mode: str = "generate",
    current_subject: str = "",
    current_body: str = "",
) -> dict[str, Any]:
    """Generate, rewrite, shorten, or improve an email draft using local Ollama."""
    allowed_modes = {"generate", "rewrite", "shorten", "improve", "formal", "friendly"}
    clean_mode = mode if mode in allowed_modes else "generate"

    system_prompt = (
        "You are an expert email writing assistant. Respond ONLY with valid JSON:\n"
        '{"subject": "<concise subject>", "body": "<clean email body>"}\n'
        "Keep the tone clear, natural, and ready to review."
    )

    if clean_mode == "generate":
        user_prompt = f"Write a clear email based on this request:\n{prompt}"
    else:
        instructions = {
            "rewrite": "Rewrite this email cleanly while keeping the core meaning.",
            "shorten": "Make this email noticeably shorter and more concise without losing key details.",
            "improve": "Improve the clarity, grammar, spelling, flow, and professionalism of this email.",
            "formal": "Rewrite this email in a polite, professional, formal tone.",
            "friendly": "Rewrite this email in a warm, friendly, yet clear tone.",
        }
        user_prompt = (
            f"{instructions[clean_mode]}\n"
            f"Extra instruction: {prompt or 'None'}\n\n"
            f"Current Subject: {current_subject}\n"
            f"Current Body:\n{current_body}"
        )

    llm_resp = ollama_service.chat(
        messages=[{"role": "user", "content": user_prompt}],
        system_prompt=system_prompt,
        json_mode=True,
        temperature=0.35,
    )
    if not llm_resp["ok"]:
        return {"ok": False, "subject": current_subject, "body": current_body, "error": llm_resp["error"]}

    parsed = ollama_service.extract_json(llm_resp["content"])
    if not parsed:
        return {
            "ok": True,
            "subject": current_subject or "Draft Email",
            "body": llm_resp["content"],
            "error": None,
        }

    return {
        "ok": True,
        "subject": _sanitize_str(parsed.get("subject"), 200) or current_subject,
        "body": _sanitize_str(parsed.get("body"), 6000) or current_body,
        "error": None,
    }
