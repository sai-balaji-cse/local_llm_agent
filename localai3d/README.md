# Lumen — AI Personal Assistant (Windows Web Prototype)

A lightweight, locally powered AI Personal Assistant built with **Python 3**, **Flask**, **Ollama**, and **Vanilla JS**. Designed for Windows 10/11 with a clean Linear/Notion/Raycast-inspired interface and five customizable themes.

## Features

1. **AI Chat Assistant**
   - Natural-language command understanding powered locally by Ollama (`llama3.2` by default).
   - Structured JSON intent parsing (`search_files`, `list_files`, `create_folder`, `open_file`, `launch_app`, `compose_email`, `chat`).
   - Strict Python allowlist validation — the LLM never executes arbitrary shell commands or Python code.
   - Session conversation history, Clear Chat, and New Conversation controls.

2. **Smart File Manager**
   - Browse folders and files inside a user-selected **permitted root directory** (with strict path traversal protection).
   - Search by name, extension/type category (`PDF`, `Images`, `Documents`, `Videos`, `Audio`, `Code`), custom `.ext`, and modified date (`Today`, `Last 7 Days`, `Last 30 Days`).
   - Natural-language file search using Ollama (with instant non-AI fallback when Ollama is offline).
   - Create folders, rename, copy, move, open in default Windows apps, and delete (always requires explicit confirmation).

3. **Application Launcher**
   - Predefined allowlist of common Windows apps (Notepad, Calculator, File Explorer, Chrome, Edge, VS Code, Paint, Windows Terminal, PowerShell, Snipping Tool, Task Manager).
   - Natural-language launching (`"Open Notepad"`, `"Launch Calculator"`) and custom validated `.exe` / `.lnk` shortcuts.

4. **Email Assistant**
   - Draft manually or generate, rewrite, shorten, and polish emails using local Ollama.
   - Mandatory preview & confirmation modal before sending.
   - Sends via Gmail SMTP using environment variables (`EMAIL_ADDRESS` and `EMAIL_APP_PASSWORD`) — never exposed to the frontend.

5. **Themes & Settings**
   - Five complete themes saved in `localStorage`: **Midnight**, **Light**, **Nord**, **Forest**, and **Lavender**.
   - Runtime configuration for Ollama URL, model name, and permitted root directory.

---

## Project Structure

```text
ai_personal_assistant/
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
- **Python 3.10+** ([python.org](https://www.python.org/downloads/) — check *"Add Python to PATH"* during installation)
- **Ollama** for local AI processing

### 2. Install & Configure Ollama
1. Download and install Ollama for Windows from [https://ollama.com/download](https://ollama.com/download).
2. Open **Command Prompt** or **PowerShell** and pull the default model (`llama3.2`, ~2 GB, runs smoothly on 16 GB RAM without a dedicated GPU):
   ```powershell
   ollama pull llama3.2
   ```
3. Verify Ollama is running:
   ```powershell
   ollama list
   ```
   *(Optional lighter model if you want even faster responses: `ollama pull llama3.2:1b` and change the model in **Settings**.)*

### 3. Quick Launch (Recommended)
Double-click `run.bat` in the project folder, or run it from PowerShell:
```powershell
.\run.bat
```
This automatically creates `.venv`, installs `requirements.txt`, creates `.env` from `.env.example`, opens your browser at `http://127.0.0.1:5000`, and starts the Flask server.

### 4. Manual Setup (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python app.py
```
Then open **http://127.0.0.1:5000** in your browser.

---

## Gmail SMTP Configuration (Email Assistant)

To send emails through Gmail without exposing credentials:
1. Enable **2-Step Verification** on your Google Account.
2. Go to **Google Account → Security → App Passwords** and generate a 16-character App Password.
3. Edit `.env` in the project root:
   ```env
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   EMAIL_ADDRESS=yourname@gmail.com
   EMAIL_APP_PASSWORD=abcd efgh ijkl mnop
   ```
4. Restart the Flask server.

---

## Running Tests

Run the automated backend & security test suite:
```powershell
python -m unittest discover -s tests -v
```

## Manual Verification Checklist
- **Chat Assistant**: Try *"Find my PDF files."*, *"Open Notepad."*, *"Create a folder named Projects."*, *"Help me compose an email."*
- **File Manager**: Browse folders, test extension/date filters, try **AI Search**, create/rename/copy/move a test folder, and verify delete prompts for confirmation.
- **App Launcher**: Click **Calculator** or enter *"Open Notepad"* in the launch bar; add and remove a custom `.exe` shortcut.
- **Email Assistant**: Draft an email with **AI Assist**, click **Preview & Send**, and verify credentials are never visible in browser DevTools.
- **Themes**: Switch between Midnight, Light, Nord, Forest, and Lavender and reload the page to verify `localStorage` persistence.
