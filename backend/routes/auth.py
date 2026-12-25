"""Authentication routes: register, login, logout, me, forgot/reset password."""

import hashlib
import secrets
from datetime import timedelta, timezone

from flask import Blueprint, current_app, g, jsonify, make_response, request
from werkzeug.security import check_password_hash, generate_password_hash

from errors import APIError
from extensions import db
from models import GroupMember, PasswordResetToken, User, utcnow
from services.auth_utils import (
    check_forgot_password_rate_limit,
    check_login_rate_limit,
    clear_auth_cookie,
    clear_login_failures,
    create_access_token,
    record_login_failure,
    require_auth,
    set_auth_cookie,
)
from services.email import send_password_reset_email
from services.serializers import serialize_user
from validators import get_json_object, is_valid_email, normalize_email, validate_string

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@auth_bp.post("/register")
def register():
    data = get_json_object(request)
    errors: dict[str, str] = {}

    raw_name = data.get("name") if data.get("name") is not None else data.get("fullName")
    name = validate_string(raw_name, "name", min_len=2, max_len=120, errors=errors)
    email = normalize_email(data.get("email"))
    if not is_valid_email(email):
        errors["email"] = "Please provide a valid email address."
    elif len(email) > 254:
        errors["email"] = "Email must be at most 254 characters."

    password = str(data.get("password") or "")
    if len(password) < 8:
        errors["password"] = "Password must be at least 8 characters."
    elif len(password) > 128:
        errors["password"] = "Password must be at most 128 characters."

    if errors:
        raise APIError("validation_error", "Please fix the highlighted fields.", 422, errors)

    if User.query.filter_by(email=email).first() is not None:
        raise APIError(
            "email_taken",
            "An account with this email already exists.",
            409,
            {"email": "Email is already registered."},
        )

    user = User(
        name=name,
        email=email,
        password_hash=generate_password_hash(password, method="scrypt"),
        currency="INR",
    )
    db.session.add(user)
    db.session.flush()

    # Link any pending invited GroupMember rows matching this email.
    pending_members = GroupMember.query.filter_by(email=email, user_id=None).all()
    for member in pending_members:
        member.user_id = user.id
        member.display_name = user.name

    db.session.commit()

    token = create_access_token(user.id)
    resp = make_response(
        jsonify({"user": serialize_user(user), "accessToken": token}), 201
    )
    set_auth_cookie(resp, token)
    return resp


@auth_bp.post("/login")
def login():
    data = get_json_object(request)
    email = normalize_email(data.get("email"))
    password = str(data.get("password") or "")

    client_ip = request.remote_addr or "unknown"
    rate_key = f"{client_ip}:{email}"
    check_login_rate_limit(rate_key)

    user = User.query.filter_by(email=email).first() if email else None
    if not user or not password or not check_password_hash(user.password_hash, password):
        record_login_failure(rate_key)
        raise APIError("invalid_credentials", "Invalid email or password.", 401)

    clear_login_failures(rate_key)
    token = create_access_token(user.id)
    resp = make_response(
        jsonify({"user": serialize_user(user), "accessToken": token}), 200
    )
    set_auth_cookie(resp, token)
    return resp


@auth_bp.post("/logout")
def logout():
    resp = make_response(jsonify({"ok": True}), 200)
    clear_auth_cookie(resp)
    return resp


@auth_bp.get("/me")
@require_auth
def me():
    return jsonify({"user": serialize_user(g.current_user)}), 200


_FORGOT_PASSWORD_RESPONSE = {
    "ok": True,
    "message": "If an account exists for that email, we've sent a password reset link.",
}


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


@auth_bp.post("/forgot-password")
def forgot_password():
    data = get_json_object(request)
    email = normalize_email(data.get("email"))
    client_ip = request.remote_addr or "unknown"

    # Rate-limit by IP+email and also by IP to prevent abuse.
    check_forgot_password_rate_limit(f"ip:{client_ip}")
    if email:
        check_forgot_password_rate_limit(f"email:{client_ip}:{email}")

    if not is_valid_email(email):
        return jsonify(_FORGOT_PASSWORD_RESPONSE), 200

    user = User.query.filter_by(email=email).first()
    if user:
        now = utcnow()
        # Invalidate any prior unused reset tokens for this user.
        PasswordResetToken.query.filter_by(user_id=user.id, used_at=None).update(
            {"used_at": now}
        )

        raw_token = secrets.token_urlsafe(32)
        expires_minutes = int(current_app.config.get("PASSWORD_RESET_EXPIRES_MINUTES", 30))
        reset_row = PasswordResetToken(
            user_id=user.id,
            token_hash=_hash_reset_token(raw_token),
            expires_at=now + timedelta(minutes=expires_minutes),
        )
        db.session.add(reset_row)
        db.session.commit()

        app_url = (current_app.config.get("APP_URL") or request.host_url.rstrip("/")).rstrip("/")
        reset_url = f"{app_url}/#reset-password?token={raw_token}"
        send_password_reset_email(user.email, user.name, reset_url)

    return jsonify(_FORGOT_PASSWORD_RESPONSE), 200


@auth_bp.post("/reset-password")
def reset_password():
    data = get_json_object(request)
    raw_token = str(data.get("token") or "").strip()
    new_password = str(data.get("password") or "")

    errors: dict[str, str] = {}
    if not raw_token:
        errors["token"] = "Reset token is required."
    if len(new_password) < 8:
        errors["password"] = "Password must be at least 8 characters."
    elif len(new_password) > 128:
        errors["password"] = "Password must be at most 128 characters."
    if errors:
        raise APIError("validation_error", "Please fix the highlighted fields.", 422, errors)

    token_hash = _hash_reset_token(raw_token)
    reset_row = PasswordResetToken.query.filter_by(token_hash=token_hash).first()
    if not reset_row or reset_row.used_at is not None:
        raise APIError("invalid_token", "This reset link is invalid or has already been used.", 400)

    expires_at = reset_row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < utcnow():
        reset_row.used_at = utcnow()
        db.session.commit()
        raise APIError("token_expired", "This reset link has expired. Please request a new one.", 400)

    user = db.session.get(User, reset_row.user_id)
    if not user:
        raise APIError("invalid_token", "This reset link is invalid.", 400)

    user.password_hash = generate_password_hash(new_password, method="scrypt")
    reset_row.used_at = utcnow()
    db.session.commit()

    clear_login_failures(f"{request.remote_addr or 'unknown'}:{normalize_email(user.email)}")
    return jsonify({"ok": True, "message": "Password updated. You can now log in."}), 200
