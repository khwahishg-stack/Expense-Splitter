"""Profile routes: GET/PUT /api/profile."""

from flask import Blueprint, g, jsonify, request

from errors import APIError
from extensions import db
from models import GroupMember, User
from services.auth_utils import require_auth
from services.serializers import serialize_user
from validators import (
    VALID_CURRENCIES,
    get_json_object,
    is_valid_email,
    normalize_email,
    validate_enum,
    validate_string,
)

profile_bp = Blueprint("profile", __name__, url_prefix="/api/profile")


@profile_bp.get("")
@require_auth
def get_profile():
    return jsonify(serialize_user(g.current_user)), 200


@profile_bp.put("")
@require_auth
def update_profile():
    user: User = g.current_user
    data = get_json_object(request)
    errors: dict[str, str] = {}

    name = validate_string(
        data.get("name", user.name),
        "name",
        min_len=2,
        max_len=120,
        errors=errors,
    )
    email = normalize_email(data.get("email", user.email))
    if not is_valid_email(email):
        errors["email"] = "Please provide a valid email address."
    elif len(email) > 254:
        errors["email"] = "Email must be at most 254 characters."

    currency = validate_enum(
        data.get("currency", user.currency),
        VALID_CURRENCIES,
        "currency",
        default=user.currency,
        lower=False,
        errors=errors,
    )

    if errors:
        raise APIError("validation_error", "Please fix the highlighted fields.", 422, errors)

    if email != normalize_email(user.email):
        existing = User.query.filter(User.email == email, User.id != user.id).first()
        if existing:
            raise APIError(
                "email_taken",
                "That email address is already used by another account.",
                409,
                {"email": "Email is already in use."},
            )

    user.name = name
    user.email = email
    user.currency = currency
    if "notifyNewExpense" in data:
        user.notify_new_expense = bool(data["notifyNewExpense"])
    if "notifySettlement" in data:
        user.notify_settlement = bool(data["notifySettlement"])

    # Keep linked GroupMember rows synchronized with updated name/email.
    linked_members = GroupMember.query.filter_by(user_id=user.id).all()
    for member in linked_members:
        member.display_name = user.name
        member.email = user.email

    db.session.commit()
    return jsonify(serialize_user(user)), 200
