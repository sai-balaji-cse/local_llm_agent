# Lumen — Local AI Personal Assistant (Windows)

A desktop-grade, privacy-first AI Personal Assistant built with **Python 3**, **Flask**, **Ollama**, and **Vanilla JavaScript**, designed for Windows 10/11 (optimized for Intel Core i5 13th Gen / 16 GB RAM without requiring a dedicated GPU).

## Core Modules

1. **AI Assistance**
   - Central natural-language assistant powered locally by **Ollama** (`llama3.2`, `qwen2.5:3b`, etc.).
   - Structured JSON intent routing (`search_files`, `list_files`, `create_folder`, `create_file`, `open_file`, `move_item`, `copy_item`, `rename_item`, `delete_item`, `launch_app`, `find_app`, `compose_email`, `help`, `chat`).
   - Strict Python allowlist validation — the LLM never executes arbitrary shell commands, PowerShell, or raw Python code.
   - Explicit user confirmation cards for destructive actions, file overwrites, and email sending.

2. **File Browsing & Management**
   - Desktop-style file explorer: Back/Forward/Up navigation, editable address bar, clickable breadcrumbs, List & Grid views, and column/dropdown sorting (Name, Modified, Size, Type).
   - Left navigation sidebar (Permitted Locations + Quick Filters) and right-hand File Information inspector panel.
   - Right-click context menu and multi-selection toolbar (Open, Reveal in Windows File Explorer, Copy, Move, Delete).
   - Advanced search by filename, extension, category (`PDF`, `Documents`, `Images`, `Videos`, `Audio`, `Archives`, `Code`, `Folders`, `Recently Modified`), date (`Today`, `Yesterday`, `Last 7 Days`, `Last 30 Days`, `Custom Range`), and file size, plus **AI Search**.
   - High-performance `os.scandir` traversal, TTL directory caching with automatic invalidation, pagination for large folders, background worker execution with progress & cancellation, conflict resolution (`Skip`, `Auto-Rename`, `Replace`), and symlink/traversal/protected-path security.

3. **App Browsing & Launching**
   - Automatically discovers installed Windows applications via Start Menu shortcuts and Windows Registry `App Paths`, combined with built-in allowlisted utilities and custom shortcuts.
   - Search, category filtering, alphabetical sorting, Grid/List toggle, and Recently Launched quick-access chips.
   - Accessible both visually in **App Browsing** and via natural language in **AI Assistance** (e.g., *"Open Chrome"*, *"Find Notepad"*).

4. **Email Assistant**
   - Compose with To, CC, BCC, Subject, and Message body.
   - Local AI writing assistant: Generate Draft, Rewrite, Improve Grammar, Make Professional, Make Shorter, Make Friendlier.
   - Mandatory Preview & Confirm modal before sending via Gmail SMTP using `.env` credentials.

5. **Themes & Settings**
   - Five persistent themes: **Midnight**, **Light**, **Nord**, **Forest**, and **Lavender**.
   - Runtime configuration for Ollama URL, active model, and permitted root directories.

---

## Project Structure

```text
localai3d/
├── app.py
├── config.py
├── requirements.txt
├── .env.example
├── run.bat
├── services/
│   ├── ollama_service.py
│   ├── intent_service.py
│   ├── file_service.py
│   ├── app_service.py
│   └── email_service.py
├── routes/
│   ├── chat_routes.py
│   ├── file_routes.py
│   ├── app_routes.py
│   └── email_routes.py
├── templates/
│   └── index.html
├── static/
│   ├── css/style.css
│   ├── js/
│   │   ├── app.js
│   │   ├── chat.js
│   │   ├── files.js
│   │   ├── apps.js
│   │   ├── email.js
│   │   ├── settings.js
│   │   └── lucide.min.js
│   └── assets/logo.svg
└── tests/
    └── test_app.py
```

---

## Windows Installation & Setup

### 1. Prerequisites
- **Windows 10 or 11**
- **Python 3.10+** from [python.org](https://www.python.org/downloads/) (check **"Add Python to PATH"** during setup)
- **Ollama** from [ollama.com/download](https://ollama.com/download)

### 2. Ollama Configuration
1. Install Ollama for Windows and verify it is running (`http://localhost:11434`).
2. Pull a fast local model suited for 16 GB RAM:
   ```powershell
   ollama pull qwen2.5:3b
   ```
   *(Or `ollama pull llama3.2`.)*
3. Check installed models:
   ```powershell
   ollama list
   ```

### 3. Run the Application
Double-click `run.bat`, or run from Command Prompt / PowerShell:
```bat
cd localai3d
run.bat
```
`run.bat` detects Python (`python`, `py -3`, or standard Windows install folders), creates `.venv`, installs `requirements.txt`, ensures `.env` exists, opens `http://127.0.0.1:5000`, and starts Flask.

### 4. Gmail SMTP Setup (Optional)
1. Enable **2-Step Verification** on your Google Account.
2. Create a 16-character **App Password** under **Google Account → Security → App Passwords**.
3. Update `.env`:
   ```env
   EMAIL_ADDRESS=yourname@gmail.com
   EMAIL_APP_PASSWORD=abcd efgh ijkl mnop
   ```
4. Restart the Flask server.

---

## Running Tests

Run the automated test suite using temporary directories (safe — never touches real user files):
```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```
