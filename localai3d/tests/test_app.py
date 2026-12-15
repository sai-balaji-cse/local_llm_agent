"""Unit and API integration tests for AI Personal Assistant."""

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import config
from app import create_app
from services import app_service, email_service, file_service, intent_service


class AssistantTestCase(unittest.TestCase):
    """Test core security boundaries, services, and Flask endpoints."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="lumen_test_"))
        self.root_dir = self.temp_dir / "permitted_root"
        self.outside_dir = self.temp_dir / "outside_secret"
        self.root_dir.mkdir()
        self.outside_dir.mkdir()

        # Sample files inside permitted root
        (self.root_dir / "report.pdf").write_bytes(b"%PDF-1.4 test")
        (self.root_dir / "notes.txt").write_text("hello world", encoding="utf-8")
        (self.root_dir / "docs").mkdir()
        (self.root_dir / "docs" / "summary.pdf").write_bytes(b"%PDF-1.4 nested")
        (self.outside_dir / "secret.txt").write_text("top secret", encoding="utf-8")

        self.settings_file = self.temp_dir / "user_settings.json"
        self.custom_apps_file = self.temp_dir / "custom_apps.json"

        self.patches = [
            patch.object(config, "USER_SETTINGS_FILE", self.settings_file),
            patch.object(config, "CUSTOM_APPS_FILE", self.custom_apps_file),
            patch.object(app_service, "CUSTOM_APPS_FILE", self.custom_apps_file),
        ]
        for p in self.patches:
            p.start()

        config.save_user_settings({
            "ollama_model": "llama3.2",
            "ollama_base_url": "http://localhost:11434",
            "permitted_root": str(self.root_dir),
        })

        self.app = create_app()
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # --- File Manager Security & Operations ---

    def test_path_traversal_blocked(self) -> None:
        resp = self.client.get("/api/files/list?path=../../outside_secret")
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(resp.get_json()["ok"])

        with self.assertRaises(PermissionError):
            file_service.resolve_safe_path(str(self.outside_dir))

    def test_file_list_and_search_filters(self) -> None:
        resp = self.client.get("/api/files/list")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["total_folders"], 1)
        self.assertEqual(data["total_files"], 2)

        pdf_resp = self.client.get("/api/files/search?category=pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        pdf_data = pdf_resp.get_json()
        self.assertEqual(pdf_data["count"], 2)
        names = {item["name"] for item in pdf_data["items"]}
        self.assertEqual(names, {"report.pdf", "summary.pdf"})

    def test_folder_create_rename_copy_move_and_delete_confirmation(self) -> None:
        # Create folder
        r1 = self.client.post("/api/files/folder", json={"folder_name": "Projects", "parent_path": ""})
        self.assertEqual(r1.status_code, 200)
        self.assertTrue((self.root_dir / "Projects").is_dir())

        # Copy notes.txt into Projects
        r2 = self.client.post("/api/files/copy", json={"source_path": "notes.txt", "dest_dir_path": "Projects"})
        self.assertEqual(r2.status_code, 200)
        self.assertTrue((self.root_dir / "Projects" / "notes.txt").exists())

        # Rename copied file
        r3 = self.client.post("/api/files/rename", json={"relative_path": "Projects/notes.txt", "new_name": "notes_v2.txt"})
        self.assertEqual(r3.status_code, 200)
        self.assertTrue((self.root_dir / "Projects" / "notes_v2.txt").exists())

        # Move renamed file into docs
        r4 = self.client.post("/api/files/move", json={"source_path": "Projects/notes_v2.txt", "dest_dir_path": "docs"})
        self.assertEqual(r4.status_code, 200)
        self.assertTrue((self.root_dir / "docs" / "notes_v2.txt").exists())

        # Delete without confirm must fail
        r5 = self.client.post("/api/files/delete", json={"relative_path": "docs/notes_v2.txt", "confirm": False})
        self.assertEqual(r5.status_code, 400)
        self.assertTrue((self.root_dir / "docs" / "notes_v2.txt").exists())

        # Delete with explicit confirm succeeds
        r6 = self.client.post("/api/files/delete", json={"relative_path": "docs/notes_v2.txt", "confirm": True})
        self.assertEqual(r6.status_code, 200)
        self.assertFalse((self.root_dir / "docs" / "notes_v2.txt").exists())

    # --- Intent Validation & Chat Routing ---

    def test_intent_validation_rejects_arbitrary_actions(self) -> None:
        validated = intent_service._validate_intent_payload(
            {
                "intent": "execute_shell",
                "parameters": {"cmd": "rm -rf /"},
                "reply": "ok",
            },
            fallback_text="fallback",
        )
        self.assertEqual(validated["intent"], "chat")
        self.assertEqual(validated["parameters"], {})

    @patch("services.ollama_service.chat")
    def test_chat_routes_pdf_search(self, mock_ollama_chat) -> None:
        mock_ollama_chat.return_value = {
            "ok": True,
            "content": json.dumps({
                "intent": "search_files",
                "parameters": {"query": "", "extension": ".pdf", "category": "pdf", "date_filter": "", "subpath": ""},
                "reply": "Searching PDFs",
            }),
            "error": None,
        }
        resp = self.client.post("/api/chat", json={"message": "Find my PDF files."})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["intent"], "search_files")
        self.assertEqual(data["action_result"]["type"], "files")
        self.assertEqual(data["action_result"]["data"]["count"], 2)

    # --- App Launcher Security ---

    def test_unknown_app_rejected(self) -> None:
        resp = self.client.post("/api/apps/launch", json={"query": "powershell -enc evil"})
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    @patch("services.app_service.subprocess.Popen")
    def test_allowlisted_app_launch(self, mock_popen) -> None:
        resp = self.client.post("/api/apps/nl-launch", json={"command": "Open Notepad"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["launched"])
        self.assertEqual(data["app"]["id"], "notepad")
        mock_popen.assert_called_once()

    def test_custom_app_rejects_shell_characters(self) -> None:
        resp = self.client.post(
            "/api/apps/custom",
            json={"name": "BadApp", "executable": "notepad.exe & calc.exe"},
        )
        self.assertEqual(resp.status_code, 400)

    # --- Email Security ---

    def test_email_requires_confirmation_and_hides_credentials(self) -> None:
        status_resp = self.client.get("/api/email/status")
        self.assertEqual(status_resp.status_code, 200)
        status_json = status_resp.get_json()
        self.assertNotIn("password", json.dumps(status_json).lower())

        send_resp = self.client.post(
            "/api/email/send",
            json={"to": "user@example.com", "subject": "Hi", "body": "Test", "confirmed": False},
        )
        self.assertEqual(send_resp.status_code, 403)

    # --- UI & Core Route Smoke Tests ---

    def test_index_and_static_assets_and_settings(self) -> None:
        index_resp = self.client.get("/")
        self.assertEqual(index_resp.status_code, 200)
        html = index_resp.get_data(as_text=True)
        self.assertIn("Lumen", html)
        self.assertIn("data-theme", html)

        for asset in (
            "/static/css/style.css",
            "/static/js/app.js",
            "/static/js/chat.js",
            "/static/js/files.js",
            "/static/js/settings.js",
            "/static/js/lucide.min.js",
            "/static/assets/logo.svg",
        ):
            r = self.client.get(asset)
            status = r.status_code
            r.close()
            self.assertEqual(status, 200, f"Missing asset: {asset}")

        apps_resp = self.client.get("/api/apps")
        self.assertEqual(apps_resp.status_code, 200)
        self.assertTrue(len(apps_resp.get_json()["apps"]) >= 10)

        settings_resp = self.client.get("/api/settings")
        self.assertEqual(settings_resp.status_code, 200)
        self.assertEqual(settings_resp.get_json()["settings"]["ollama_model"], "llama3.2")

        ollama_resp = self.client.get("/api/ollama/status")
        self.assertEqual(ollama_resp.status_code, 200)
        self.assertIn("connected", ollama_resp.get_json())


if __name__ == "__main__":
    unittest.main()
