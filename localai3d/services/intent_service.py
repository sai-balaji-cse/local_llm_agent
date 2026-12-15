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
    "open_file",
    "launch_app",
    "compose_email",
    "help",
}

ALLOWED_DATE_FILTERS = {"", "today", "last_7_days", "last_30_days"}

INTENT_SYSTEM_PROMPT = """You are a helpful, concise local AI personal assistant running on Windows.
Analyze the user's message and respond ONLY with a single valid JSON object matching this schema:

{
  "intent": "<one of: chat, search_files, list_files, create_folder, open_file, launch_app, compose_email, help>",
  "parameters": { ... },
  "reply": "<concise natural-language reply to display to the user>"
}

Intent rules and parameters:
1. "search_files": User wants to find files or folders.
   parameters:
   - "query": optional filename keyword string (empty string "" if searching all files of a type)
   - "extension": optional file extension like ".pdf", ".docx", ".jpg"
   - "category": optional category from ["pdf", "images", "documents", "videos", "audio", "code"]
   - "date_filter": one of ["", "today", "last_7_days", "last_30_days"]
   - "subpath": optional relative folder path (default "")
2. "list_files": User wants to see files/folders inside a directory.
   parameters:
   - "subpath": relative folder path (default "")
3. "create_folder": User wants to create a new folder.
   parameters:
   - "folder_name": string name of the folder
   - "parent_path": optional relative parent folder (default "")
4. "open_file": User wants to open a specific file.
   parameters:
   - "query": filename or relative path
5. "launch_app": User wants to open or launch a Windows application (e.g. Notepad, Calculator, Chrome, File Explorer, VS Code).
   parameters:
   - "app_name": name of the application
6. "compose_email": User wants help writing or drafting an email.
   parameters:
   - "to": recipient email if provided, else ""
   - "subject": clear subject line
   - "body": well-written email draft body
7. "help": User asks what you can do.
   parameters: {}
8. "chat": General conversation or questions.
   parameters: {}

Safety rule:
- Never output a delete action. If the user asks to delete a file, set intent to "search_files" (to help locate it) or "chat", and explain in "reply" that deletion must be confirmed manually in the File Manager for safety.
- Never output shell commands or Python code to execute.

Examples:
User: "Find my PDF files."
{"intent":"search_files","parameters":{"query":"","extension":".pdf","category":"pdf","date_filter":"","subpath":""},"reply":"Searching for PDF files in your permitted directory."}

User: "Open Notepad."
{"intent":"launch_app","parameters":{"app_name":"Notepad"},"reply":"Opening Notepad for you."}

User: "Create a folder named Projects."
{"intent":"create_folder","parameters":{"folder_name":"Projects","parent_path":""},"reply":"Creating the Projects folder."}

User: "Help me compose an email to my professor asking for an extension."
{"intent":"compose_email","parameters":{"to":"","subject":"Request for Assignment Extension","body":"Dear Professor,\\n\\nI hope this email finds you well. I am writing to respectfully request a short extension on our upcoming assignment...\\n\\nBest regards,"},"reply":"I drafted an email for you. Review and edit it in the Email Assistant before sending."}
"""

FILE_SEARCH_SYSTEM_PROMPT = """Translate the user's natural-language file search request into a single JSON object:
{
  "query": "<filename keyword or empty string>",
  "extension": "<optional .ext like .pdf or empty string>",
  "category": "<one of: '', 'pdf', 'images', 'documents', 'videos', 'audio', 'code'>",
  "date_filter": "<one of: '', 'today', 'last_7_days', 'last_30_days'>"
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

        cat = _sanitize_str(params_in.get("category"), 20).lower()
        if cat not in EXTENSION_GROUPS:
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
    elif intent == "open_file":
        validated_params = {
            "query": _sanitize_str(params_in.get("query") or params_in.get("filename") or params_in.get("path"), 240),
        }
    elif intent == "launch_app":
        validated_params = {
            "app_name": _sanitize_str(params_in.get("app_name") or params_in.get("app"), 80),
        }
    elif intent == "compose_email":
        validated_params = {
            "to": _sanitize_str(params_in.get("to"), 160),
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
            "improve": "Improve the clarity, flow, grammar, and professionalism of this email.",
            "formal": "Rewrite this email in a polite, formal tone.",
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
