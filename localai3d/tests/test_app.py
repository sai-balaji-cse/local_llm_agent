"""Comprehensive unit and integration tests for Lumen AI Personal Assistant."""

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

import config
from app import create_app
from services import app_service, email_service, file_service, intent_service


class AssistantTestCase(unittest.TestCase):
    """Test core security boundaries, all four modules, and Flask endpoints."""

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
        self.app_history_file = self.temp_dir / "app_history.json"

        self.patches = [
            patch.object(config, "USER_SETTINGS_FILE", self.settings_file),
            patch.object(config, "CUSTOM_APPS_FILE", self.custom_apps_file),
            patch.object(config, "APP_HISTORY_FILE", self.app_history_file),
            patch.object(app_service, "CUSTOM_APPS_FILE", self.custom_apps_file),
            patch.object(app_service, "APP_HISTORY_FILE", self.app_history_file),
        ]
        for p in self.patches:
            p.start()

        file_service.invalidate_cache()

        config.save_user_settings({
            "ollama_model": "llama3.2",
            "ollama_base_url": "http://localhost:11434",
            "permitted_root": str(self.root_dir),
            "permitted_roots": [str(self.root_dir)],
        })

        self.app = create_app()
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        file_service.invalidate_cache()
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # --- File Management Tests ---

    def test_path_traversal_and_protected_paths_blocked(self) -> None:
        resp = self.client.get("/api/files/list?path=../../outside_secret")
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(resp.get_json()["ok"])

        with self.assertRaises(PermissionError):
            file_service.resolve_safe_path(str(self.outside_dir))

        self.assertTrue(file_service._is_protected_path(Path.home()))
        if os.name == "nt":
            self.assertTrue(file_service._is_protected_path(Path("C:\\Windows")))

    def test_file_list_sort_and_search_filters(self) -> None:
        resp = self.client.get("/api/files/list?sort_by=name&sort_dir=asc")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["total_folders"], 1)
        self.assertEqual(data["total_files"], 2)

        # Navigate nested folder
        nested = self.client.get("/api/files/list?path=docs")
        self.assertEqual(nested.status_code, 200)
        self.assertEqual(nested.get_json()["items"][0]["name"], "summary.pdf")

        # Search PDFs
        pdf_resp = self.client.get("/api/files/search?category=pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        pdf_data = pdf_resp.get_json()
        self.assertEqual(pdf_data["count"], 2)
        self.assertEqual({item["name"] for item in pdf_data["items"]}, {"report.pdf", "summary.pdf"})

    def test_search_by_modified_date_yesterday_and_size(self) -> None:
        old_file = self.root_dir / "yesterday_log.txt"
        old_file.write_text("x" * 2048, encoding="utf-8")
        yest_dt = datetime.now() - timedelta(days=1)
        yest_noon = datetime(yest_dt.year, yest_dt.month, yest_dt.day, 12, 0, 0).timestamp()
        os.utime(old_file, (yest_noon, yest_noon))

        yest_resp = self.client.get("/api/files/search?date_filter=yesterday")
        self.assertEqual(yest_resp.status_code, 200)
        names = {i["name"] for i in yest_resp.get_json()["items"]}
        self.assertIn("yesterday_log.txt", names)
        self.assertNotIn("notes.txt", names)

        size_resp = self.client.get("/api/files/search?min_size=1000")
        self.assertEqual(size_resp.status_code, 200)
        size_names = {i["name"] for i in size_resp.get_json()["items"]}
        self.assertIn("yesterday_log.txt", size_names)
        self.assertNotIn("notes.txt", size_names)

    def test_create_file_folder_rename_copy_move_conflicts_and_delete(self) -> None:
        # Create file
        rf = self.client.post("/api/files/file", json={"file_name": "todo.txt", "content": "item 1"})
        self.assertEqual(rf.status_code, 200)
        self.assertTrue((self.root_dir / "todo.txt").exists())

        # Create folder & rename folder
        r1 = self.client.post("/api/files/folder", json={"folder_name": "Projects", "parent_path": ""})
        self.assertEqual(r1.status_code, 200)
        r_ren_dir = self.client.post("/api/files/rename", json={"relative_path": "Projects", "new_name": "College Projects"})
        self.assertEqual(r_ren_dir.status_code, 200)
        self.assertTrue((self.root_dir / "College Projects").is_dir())

        # Copy notes.txt into College Projects
        r2 = self.client.post("/api/files/copy", json={"source_path": "notes.txt", "dest_dir_path": "College Projects"})
        self.assertEqual(r2.status_code, 200)
        self.assertTrue((self.root_dir / "College Projects" / "notes.txt").exists())

        # Duplicate filename conflict: fail, skip, rename, replace
        r_fail = self.client.post("/api/files/copy", json={"source_path": "notes.txt", "dest_dir_path": "College Projects"})
        self.assertEqual(r_fail.status_code, 400)

        r_skip = self.client.post("/api/files/copy", json={"source_path": "notes.txt", "dest_dir_path": "College Projects", "conflict": "skip"})
        self.assertEqual(r_skip.status_code, 200)
        self.assertTrue(r_skip.get_json()["item"]["skipped"])

        r_rename = self.client.post("/api/files/copy", json={"source_path": "notes.txt", "dest_dir_path": "College Projects", "conflict": "rename"})
        self.assertEqual(r_rename.status_code, 200)
        self.assertTrue((self.root_dir / "College Projects" / "notes (1).txt").exists())

        # Replace requires explicit confirmation
        r_rep_noconf = self.client.post("/api/files/copy", json={"source_path": "notes.txt", "dest_dir_path": "College Projects", "conflict": "replace"})
        self.assertEqual(r_rep_noconf.status_code, 400)

        r_rep_conf = self.client.post("/api/files/copy", json={"source_path": "notes.txt", "dest_dir_path": "College Projects", "conflict": "replace", "confirm": True})
        self.assertEqual(r_rep_conf.status_code, 200)

        # Move renamed file into docs
        r4 = self.client.post("/api/files/move", json={"source_path": "College Projects/notes (1).txt", "dest_dir_path": "docs"})
        self.assertEqual(r4.status_code, 200)
        self.assertTrue((self.root_dir / "docs" / "notes (1).txt").exists())

        # Delete without confirm must fail
        r5 = self.client.post("/api/files/delete", json={"relative_path": "docs/notes (1).txt", "confirm": False})
        self.assertEqual(r5.status_code, 400)
        self.assertTrue((self.root_dir / "docs" / "notes (1).txt").exists())

        # Delete with explicit confirm succeeds
        r6 = self.client.post("/api/files/delete", json={"relative_path": "docs/notes (1).txt", "confirm": True})
        self.assertEqual(r6.status_code, 200)
        self.assertFalse((self.root_dir / "docs" / "notes (1).txt").exists())

    def test_large_directory_pagination_and_inaccessible_handling(self) -> None:
        big_dir = self.root_dir / "large_dir"
        big_dir.mkdir()
        for idx in range(35):
            (big_dir / f"file_{idx:03d}.txt").write_text("data", encoding="utf-8")

        p1 = self.client.get("/api/files/list?path=large_dir&page=1&page_size=20").get_json()
        self.assertEqual(p1["total_items"], 35)
        self.assertEqual(len(p1["items"]), 20)
        self.assertTrue(p1["has_more"])
        self.assertEqual(p1["total_pages"], 2)

        p2 = self.client.get("/api/files/list?path=large_dir&page=2&page_size=20").get_json()
        self.assertEqual(len(p2["items"]), 15)
        self.assertFalse(p2["has_more"])

        # Search should gracefully skip inaccessible directory
        with patch("services.file_service.os.scandir", side_effect=PermissionError("Denied")):
            res = file_service.search_files(query="report")
            self.assertEqual(res["count"], 0)

    def test_async_search_job_lifecycle(self) -> None:
        start = self.client.post("/api/files/search/async", json={"category": "pdf"})
        self.assertEqual(start.status_code, 200)
        job_id = start.get_json()["job_id"]

        final_job = None
        for _ in range(30):
            poll = self.client.get(f"/api/files/jobs/{job_id}").get_json()["job"]
            if poll["status"] in {"completed", "failed", "cancelled"}:
                final_job = poll
                break
            time.sleep(0.05)

        self.assertIsNotNone(final_job)
        self.assertEqual(final_job["status"], "completed")
        self.assertEqual(final_job["result"]["count"], 2)

    # --- App Browsing & Launching Tests ---

    @patch("services.app_service.discover_windows_apps")
    def test_discover_search_and_sort_apps(self, mock_discover) -> None:
        mock_discover.return_value = [
            {
                "id": "win_vlc",
                "name": "VLC Media Player",
                "category": "Media",
                "icon": "play-circle",
                "aliases": ["vlc", "media player"],
                "available": True,
                "executable": r"C:\Program Files\VideoLAN\VLC\vlc.exe",
                "is_custom": False,
                "source": "Start Menu",
            }
        ]
        resp = self.client.get("/api/apps?query=vlc&sort=name_asc")
        self.assertEqual(resp.status_code, 200)
        apps = resp.get_json()["apps"]
        self.assertTrue(any(a["id"] == "win_vlc" for a in apps))

    def test_unknown_app_rejected(self) -> None:
        resp = self.client.post("/api/apps/launch", json={"query": "powershell -enc evil"})
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    @patch("services.app_service.subprocess.Popen")
    def test_valid_app_launch_and_recent_history(self, mock_popen) -> None:
        resp = self.client.post("/api/apps/launch", json={"app_id": "notepad"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["launched"])
        self.assertEqual(data["app"]["id"], "notepad")
        mock_popen.assert_called_once()

        apps_resp = self.client.get("/api/apps")
        recent = apps_resp.get_json()["recent"]
        self.assertTrue(any(r["id"] == "notepad" for r in recent))

    def test_custom_app_rejects_shell_characters(self) -> None:
        resp = self.client.post(
            "/api/apps/custom",
            json={"name": "BadApp", "executable": "notepad.exe & calc.exe"},
        )
        self.assertEqual(resp.status_code, 400)

    # --- Email Assistant Tests ---

    @patch("services.ollama_service.chat")
    def test_email_generate_draft(self, mock_chat) -> None:
        mock_chat.return_value = {
            "ok": True,
            "content": json.dumps({"subject": "Project Update", "body": "Dear Professor,\n\nHere is our update."}),
            "error": None,
        }
        resp = self.client.post("/api/email/ai", json={"mode": "generate", "prompt": "Email my professor"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["subject"], "Project Update")

    def test_email_validation_confirmation_and_cc_bcc(self) -> None:
        status_resp = self.client.get("/api/email/status")
        self.assertEqual(status_resp.status_code, 200)
        self.assertNotIn("password", json.dumps(status_resp.get_json()).lower())

        # Unconfirmed send blocked
        send_resp = self.client.post(
            "/api/email/send",
            json={"to": "user@example.com", "subject": "Hi", "body": "Test", "confirmed": False},
        )
        self.assertEqual(send_resp.status_code, 403)

        # Invalid CC blocked
        bad_cc = self.client.post(
            "/api/email/send",
            json={"to": "user@example.com", "cc": "not-an-email", "subject": "Hi", "body": "Test", "confirmed": True},
        )
        self.assertEqual(bad_cc.status_code, 400)

        # Confirmed send with mocked SMTP
        with patch.dict(os.environ, {"EMAIL_ADDRESS": "sender@gmail.com", "EMAIL_APP_PASSWORD": "abcd efgh ijkl mnop"}):
            with patch("services.email_service.smtplib.SMTP") as mock_smtp:
                smtp_inst = MagicMock()
                mock_smtp.return_value.__enter__.return_value = smtp_inst
                ok_resp = self.client.post(
                    "/api/email/send",
                    json={
                        "to": "user@example.com",
                        "cc": "cc@example.com",
                        "bcc": "bcc@example.com",
                        "subject": "Hello",
                        "body": "Body text",
                        "confirmed": True,
                    },
                )
                self.assertEqual(ok_resp.status_code, 200)
                self.assertTrue(ok_resp.get_json()["sent"])
                smtp_inst.send_message.assert_called_once()

    # --- AI Assistance & Intent Validation Tests ---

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

        bad_json = intent_service._validate_intent_payload(None, "Plain text fallback")
        self.assertEqual(bad_json["intent"], "chat")
        self.assertEqual(bad_json["reply"], "Plain text fallback")

    @patch("services.ollama_service.chat")
    def test_chat_routes_file_app_email_and_delete_preview(self, mock_ollama_chat) -> None:
        # 1. File search intent
        mock_ollama_chat.return_value = {
            "ok": True,
            "content": json.dumps({
                "intent": "search_files",
                "parameters": {"query": "", "extension": ".pdf", "category": "pdf", "date_filter": "", "subpath": ""},
                "reply": "Searching PDFs",
            }),
            "error": None,
        }
        r_file = self.client.post("/api/chat", json={"message": "Find all my PDF files."})
        self.assertEqual(r_file.status_code, 200)
        self.assertEqual(r_file.get_json()["action_result"]["data"]["count"], 2)

        # 2. Delete intent MUST return confirmation preview and NOT delete immediately
        mock_ollama_chat.return_value = {
            "ok": True,
            "content": json.dumps({
                "intent": "delete_item",
                "parameters": {"target": "notes.txt"},
                "reply": "Confirm delete",
            }),
            "error": None,
        }
        r_del = self.client.post("/api/chat", json={"message": "Delete notes.txt"})
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(r_del.get_json()["action_result"]["type"], "confirm_operation")
        self.assertTrue((self.root_dir / "notes.txt").exists())

        # 3. App find intent
        mock_ollama_chat.return_value = {
            "ok": True,
            "content": json.dumps({
                "intent": "find_app",
                "parameters": {"query": "notepad"},
                "reply": "Found Notepad",
            }),
            "error": None,
        }
        r_app = self.client.post("/api/chat", json={"message": "Find Notepad."})
        self.assertEqual(r_app.status_code, 200)
        self.assertEqual(r_app.get_json()["action_result"]["type"], "apps")

        # 4. Email compose intent
        mock_ollama_chat.return_value = {
            "ok": True,
            "content": json.dumps({
                "intent": "compose_email",
                "parameters": {"to": "prof@uni.edu", "subject": "Meeting", "body": "Dear Professor,"},
                "reply": "Draft ready",
            }),
            "error": None,
        }
        r_email = self.client.post("/api/chat", json={"message": "Help me write a professional email."})
        self.assertEqual(r_email.status_code, 200)
        self.assertEqual(r_email.get_json()["action_result"]["type"], "email_draft")

    @patch("services.ollama_service.chat")
    def test_chat_handles_unavailable_ollama_gracefully(self, mock_ollama_chat) -> None:
        mock_ollama_chat.return_value = {
            "ok": False,
            "content": "",
            "error": "Ollama is offline or unreachable at http://localhost:11434.",
        }
        resp = self.client.post("/api/chat", json={"message": "Hello"})
        self.assertEqual(resp.status_code, 503)
        self.assertFalse(resp.get_json()["ok"])

    # --- UI & Core Route Smoke Tests ---

    def test_index_four_modules_and_static_assets(self) -> None:
        index_resp = self.client.get("/")
        self.assertEqual(index_resp.status_code, 200)
        html = index_resp.get_data(as_text=True)
        self.assertIn("AI Assistance", html)
        self.assertIn("File Browsing", html)
        self.assertIn("App Browsing", html)
        self.assertIn("Email Assistant", html)
        self.assertNotIn("App Launcher", html)

        for asset in (
            "/static/css/style.css",
            "/static/js/app.js",
            "/static/js/chat.js",
            "/static/js/files.js",
            "/static/js/apps.js",
            "/static/js/email.js",
            "/static/js/settings.js",
            "/static/js/lucide.min.js",
            "/static/assets/logo.svg",
        ):
            r = self.client.get(asset)
            status = r.status_code
            r.close()
            self.assertEqual(status, 200, f"Missing asset: {asset}")


if __name__ == "__main__":
    unittest.main()
