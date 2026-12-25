"""Flask application factory for the RoomSplit single-service web app & API."""

from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, send_from_directory
from sqlalchemy import event, inspect, text
from sqlalchemy.engine import Engine

from config import Config
from errors import register_error_handlers
from extensions import db, migrate
from routes.auth import auth_bp
from routes.balances import balances_bp
from routes.expenses import expenses_bp
from routes.groups import groups_bp
from routes.notifications import notifications_bp
from routes.profile import profile_bp
from routes.search import search_bp
from routes.settlements import settlements_bp

load_dotenv()

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    # Ensure SQLite enforces foreign key constraints & ON DELETE rules.
    module = dbapi_connection.__class__.__module__
    if module.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.from_object(config_class)

    # Same-origin single service: CORS is not needed unless explicitly configured.
    cors_origin = app.config.get("CORS_ORIGIN")
    if cors_origin:
        from flask_cors import CORS

        CORS(
            app,
            resources={r"/api/*": {"origins": cors_origin}},
            supports_credentials=True,
        )

    db.init_app(app)
    migrate.init_app(app, db)
    register_error_handlers(app)

    # Register API blueprints (all under /api)
    app.register_blueprint(auth_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(groups_bp)
    app.register_blueprint(expenses_bp)
    app.register_blueprint(balances_bp)
    app.register_blueprint(settlements_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(search_bp)

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if response.mimetype == "application/json":
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok"}), 200

    # Serve frontend static files at "/" while keeping "/api/*" strictly for the API.
    @app.get("/")
    def serve_index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.get("/<path:filename>")
    def serve_frontend_asset(filename: str):
        if filename.startswith("api/"):
            return jsonify({"error": {"code": "not_found", "message": "Endpoint not found.", "fields": {}}}), 404
        target = (FRONTEND_DIR / filename).resolve()
        if FRONTEND_DIR.resolve() in target.parents and target.is_file():
            return send_from_directory(FRONTEND_DIR, filename)
        return send_from_directory(FRONTEND_DIR, "index.html")

    with app.app_context():
        db.create_all()
        _ensure_schema_columns()

    return app


def _ensure_schema_columns() -> None:
    """Apply safe, idempotent additive column migrations for existing databases."""
    inspector = inspect(db.engine)
    if "group_members" in inspector.get_table_names():
        columns = {col["name"] for col in inspector.get_columns("group_members")}
        if "removed_at" not in columns:
            col_type = "TIMESTAMPTZ" if db.engine.dialect.name == "postgresql" else "DATETIME"
            with db.engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE group_members ADD COLUMN removed_at {col_type}"))


if __name__ == "__main__":
    create_app().run(host="localhost", port=5000, debug=False)
