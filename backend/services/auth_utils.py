"""JWT token helpers, auth decorator, and basic login rate limiter."""

import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from functools import wraps

import jwt
from flask import current_app, g, request

from errors import APIError
from extensions import db
from models import Group, GroupMember, User
from validators import normalize_email


# Simple in-memory sliding-window rate limiters.
_login_attempts: dict[str, deque[float]] = defaultdict(deque)
_forgot_password_attempts: dict[str, deque[float]] = defaultdict(deque)


def reset_rate_limits() -> None:
    _login_attempts.clear()
    _forgot_password_attempts.clear()


def check_forgot_password_rate_limit(identifier: str) -> None:
    max_attempts = int(current_app.config.get("FORGOT_PASSWORD_RATE_LIMIT_MAX", 5))
    window_sec = int(
        current_app.config.get("FORGOT_PASSWORD_RATE_LIMIT_WINDOW_SECONDS", 300)
    )
    now = time.monotonic()
    bucket = _forgot_password_attempts[identifier]
    while bucket and now - bucket[0] > window_sec:
        bucket.popleft()
    if len(bucket) >= max_attempts:
        raise APIError(
            "rate_limited",
            "Too many password reset requests. Please try again later.",
            429,
        )
    bucket.append(now)


def check_login_rate_limit(identifier: str) -> None:
    max_attempts = int(current_app.config.get("LOGIN_RATE_LIMIT_MAX", 10))
    window_sec = int(current_app.config.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", 60))
    now = time.monotonic()
    bucket = _login_attempts[identifier]
    while bucket and now - bucket[0] > window_sec:
        bucket.popleft()
    if len(bucket) >= max_attempts:
        raise APIError(
            "rate_limited",
            "Too many login attempts. Please try again later.",
            429,
        )


def record_login_failure(identifier: str) -> None:
    _login_attempts[identifier].append(time.monotonic())


def clear_login_failures(identifier: str) -> None:
    _login_attempts.pop(identifier, None)


def create_access_token(user_id: str) -> str:
    now = datetime.now(timezone.utc)
    exp = now + current_app.config["JWT_ACCESS_TOKEN_EXPIRES"]
    payload = {
        "sub": user_id,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "type": "access",
    }
    return jwt.encode(
        payload,
        current_app.config["JWT_SECRET_KEY"],
        algorithm=current_app.config["JWT_ALGORITHM"],
    )


def set_auth_cookie(response, token: str) -> None:
    max_age = int(current_app.config["JWT_ACCESS_TOKEN_EXPIRES"].total_seconds())
    response.set_cookie(
        current_app.config["JWT_COOKIE_NAME"],
        token,
        max_age=max_age,
        httponly=True,
        secure=bool(current_app.config["JWT_COOKIE_SECURE"]),
        samesite=current_app.config["JWT_COOKIE_SAMESITE"],
        path="/",
    )


def clear_auth_cookie(response) -> None:
    response.delete_cookie(current_app.config["JWT_COOKIE_NAME"], path="/")


def extract_token() -> str | None:
    # Support Bearer Authorization header first (explicit per-request identity),
    # falling back to httpOnly cookie for browser sessions.
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    cookie_token = request.cookies.get(current_app.config["JWT_COOKIE_NAME"])
    if cookie_token:
        return cookie_token
    return None


def get_current_user() -> User | None:
    token = extract_token()
    if not token:
        return None
    try:
        payload = jwt.decode(
            token,
            current_app.config["JWT_SECRET_KEY"],
            algorithms=[current_app.config["JWT_ALGORITHM"]],
        )
    except jwt.PyJWTError:
        return None
    if payload.get("type") != "access":
        return None
    user_id = payload.get("sub")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            raise APIError("unauthorized", "Authentication required.", 401)
        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper


def require_group_member(group_id: str, user: User) -> Group:
    group = db.session.get(Group, group_id)
    if not group:
        raise APIError("not_found", "Group not found.", 404)
    email = normalize_email(user.email)
    is_member = (
        GroupMember.query.filter(
            GroupMember.group_id == group.id,
            GroupMember.removed_at.is_(None),
            (GroupMember.user_id == user.id) | (GroupMember.email == email),
        ).first()
        is not None
    )
    if not is_member:
        raise APIError("forbidden", "You do not have access to this group.", 403)
    return group
