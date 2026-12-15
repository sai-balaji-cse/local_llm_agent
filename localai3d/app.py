"""Main Flask application entry point for AI Personal Assistant."""

from pathlib import Path
from flask import Flask, jsonify, render_template, request

from config import Config, load_user_settings, save_user_settings
from routes.app_routes import app_bp
from routes.chat_routes import chat_bp
from routes.email_routes import email_bp
from routes.file_routes import file_bp
from services import email_service, file_service


def create_app() -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(Config)

    app.register_blueprint(chat_bp)
    app.register_blueprint(file_bp)
    app.register_blueprint(app_bp)
    app.register_blueprint(email_bp)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/settings")
    def get_settings():
        settings = load_user_settings()
        return jsonify({
            "ok": True,
            "settings": settings,
            "presets": file_service.list_root_presets(),
            "email_status": email_service.get_email_config_status(),
        })

    @app.post("/api/settings")
    def update_settings():
        data = request.get_json(silent=True) or {}
        current = load_user_settings()

        ollama_model = str(data.get("ollama_model", current["ollama_model"])).strip()
        ollama_base_url = str(data.get("ollama_base_url", current["ollama_base_url"])).strip().rstrip("/")
        permitted_root_raw = str(data.get("permitted_root", current["permitted_root"])).strip()

        if not ollama_model:
            return jsonify({"ok": False, "error": "Ollama model name cannot be empty."}), 400
        if not (ollama_base_url.startswith("http://") or ollama_base_url.startswith("https://")):
            return jsonify({"ok": False, "error": "Ollama URL must start with http:// or https://."}), 400

        root_path = Path(permitted_root_raw).expanduser()
        if not root_path.exists() or not root_path.is_dir():
            return jsonify({
                "ok": False,
                "error": f"Permitted root directory does not exist: {permitted_root_raw}",
            }), 400

        saved = save_user_settings({
            "ollama_model": ollama_model,
            "ollama_base_url": ollama_base_url,
            "permitted_root": str(root_path.resolve()),
        })
        return jsonify({"ok": True, "settings": saved})

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host=Config.HOST, port=Config.PORT, debug=Config.DEBUG)
