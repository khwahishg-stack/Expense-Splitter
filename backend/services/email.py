"""Transactional email helper using Brevo's HTTPS API (no SMTP)."""

import json
import logging
import urllib.error
import urllib.request

from flask import current_app

logger = logging.getLogger(__name__)

BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"


def send_password_reset_email(to_email: str, to_name: str, reset_url: str) -> bool:
    """Send a password reset link via Brevo HTTPS API.

    Reads BREVO_API_KEY, MAIL_FROM_EMAIL, and MAIL_FROM_NAME strictly from app config.
    Returns True on success, False if not configured or if the provider request fails.
    """
    api_key = (current_app.config.get("BREVO_API_KEY") or "").strip()
    sender_email = (current_app.config.get("MAIL_FROM_EMAIL") or "").strip()
    sender_name = (current_app.config.get("MAIL_FROM_NAME") or "RoomSplit").strip()

    if not api_key or not sender_email:
        logger.warning(
            "Password reset email skipped: BREVO_API_KEY or MAIL_FROM_EMAIL is not configured."
        )
        return False

    expires_minutes = int(current_app.config.get("PASSWORD_RESET_EXPIRES_MINUTES", 30))
    payload = {
        "sender": {"name": sender_name, "email": sender_email},
        "to": [{"email": to_email, "name": to_name or to_email}],
        "subject": "Reset your RoomSplit password",
        "textContent": (
            f"Hi {to_name or 'there'},\n\n"
            f"We received a request to reset your RoomSplit password.\n"
            f"Use the link below within {expires_minutes} minutes to choose a new password:\n\n"
            f"{reset_url}\n\n"
            f"If you did not request this, you can safely ignore this email."
        ),
        "htmlContent": (
            f"<p>Hi {to_name or 'there'},</p>"
            f"<p>We received a request to reset your RoomSplit password.</p>"
            f"<p><a href=\"{reset_url}\">Reset your password</a></p>"
            f"<p>This link expires in {expires_minutes} minutes and can only be used once.</p>"
            f"<p>If you did not request this, you can safely ignore this email.</p>"
        ),
    }

    req = urllib.request.Request(
        BREVO_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= getattr(resp, "status", 200) < 300
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
        logger.error("Failed to send password reset email via Brevo: %s", exc)
        return False
