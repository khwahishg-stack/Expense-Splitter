"""Environment-based configuration for the RoomSplit backend."""

import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _database_url() -> str:
    raw = os.environ.get("DATABASE_URL", "").strip()
    if raw:
        # Render/Heroku sometimes provide postgres:// which SQLAlchemy 2.x rejects.
        if raw.startswith("postgres://"):
            return "postgresql://" + raw[len("postgres://"):]
        return raw
    return f"sqlite:///{(BASE_DIR / 'roomsplit.db').as_posix()}"


_is_production = os.environ.get("FLASK_ENV", "development").strip().lower() == "production"


class Config:
    DEBUG = False
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-change-me-secret-key-roomsplit")
    JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY", SECRET_KEY)
    JWT_ALGORITHM = "HS256"
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        minutes=int(os.environ.get("JWT_ACCESS_EXPIRES_MINUTES", "60"))
    )
    JWT_COOKIE_NAME = os.environ.get("JWT_COOKIE_NAME", "roomsplit_access_token")
    # Secure cookies enabled automatically in production (HTTPS) or when explicitly set.
    JWT_COOKIE_SECURE = _as_bool(os.environ.get("JWT_COOKIE_SECURE"), default=_is_production)
    JWT_COOKIE_SAMESITE = os.environ.get("JWT_COOKIE_SAMESITE", "Lax")

    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    CORS_ORIGIN = os.environ.get("CORS_ORIGIN", "").strip()
    MAX_AMOUNT_PAISE = int(os.environ.get("MAX_AMOUNT_PAISE", "100000000"))  # ₹10,00,000.00 cap
    LOGIN_RATE_LIMIT_MAX = int(os.environ.get("LOGIN_RATE_LIMIT_MAX", "10"))
    LOGIN_RATE_LIMIT_WINDOW_SECONDS = int(
        os.environ.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "60")
    )
    FORGOT_PASSWORD_RATE_LIMIT_MAX = int(
        os.environ.get("FORGOT_PASSWORD_RATE_LIMIT_MAX", "5")
    )
    FORGOT_PASSWORD_RATE_LIMIT_WINDOW_SECONDS = int(
        os.environ.get("FORGOT_PASSWORD_RATE_LIMIT_WINDOW_SECONDS", "300")
    )
    PASSWORD_RESET_EXPIRES_MINUTES = int(
        os.environ.get("PASSWORD_RESET_EXPIRES_MINUTES", "30")
    )
    BREVO_API_KEY = os.environ.get("BREVO_API_KEY", "").strip()
    MAIL_FROM_EMAIL = os.environ.get("MAIL_FROM_EMAIL", "").strip()
    MAIL_FROM_NAME = os.environ.get("MAIL_FROM_NAME", "RoomSplit").strip() or "RoomSplit"
    APP_URL = os.environ.get("APP_URL", "").strip().rstrip("/")
    MAX_CONTENT_LENGTH = 1 * 1024 * 1024  # 1 MB request body cap


class TestingConfig(Config):
    TESTING = True
    SECRET_KEY = "test-secret-key"
    JWT_SECRET_KEY = "test-jwt-secret-key"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    JWT_COOKIE_SECURE = False
    CORS_ORIGIN = ""
    LOGIN_RATE_LIMIT_MAX = 5
    LOGIN_RATE_LIMIT_WINDOW_SECONDS = 60
    FORGOT_PASSWORD_RATE_LIMIT_MAX = 3
    FORGOT_PASSWORD_RATE_LIMIT_WINDOW_SECONDS = 60
    PASSWORD_RESET_EXPIRES_MINUTES = 30
    BREVO_API_KEY = "test-brevo-key"
    MAIL_FROM_EMAIL = "no-reply@roomsplit.test"
    MAIL_FROM_NAME = "RoomSplit"
    APP_URL = "https://roomsplit.test"
