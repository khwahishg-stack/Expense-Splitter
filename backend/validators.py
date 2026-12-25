"""Input validation helpers and constants for RoomSplit API."""

import re
from datetime import date

from flask import current_app

from errors import APIError

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

VALID_CATEGORIES = {"hostel", "trip", "roommates", "other"}
VALID_CURRENCIES = {"INR", "USD", "EUR", "GBP"}
VALID_SPLIT_METHODS = {"equal", "exact", "percentage"}


def normalize_email(value: str | None) -> str:
    return str(value or "").strip().lower()


def is_valid_email(value: str | None) -> bool:
    return bool(EMAIL_RE.match(normalize_email(value)))


def validate_string(
    value,
    field_name: str,
    *,
    required: bool = True,
    min_len: int = 1,
    max_len: int = 120,
    errors: dict[str, str] | None = None,
) -> str:
    text = str(value if value is not None else "").strip()
    if required and not text:
        msg = f"{field_name} is required."
        if errors is not None:
            errors[field_name] = msg
            return ""
        raise APIError("validation_error", msg, 422, {field_name: msg})
    if text and len(text) < min_len:
        msg = f"{field_name} must be at least {min_len} characters."
        if errors is not None:
            errors[field_name] = msg
            return text
        raise APIError("validation_error", msg, 422, {field_name: msg})
    if len(text) > max_len:
        msg = f"{field_name} must be at most {max_len} characters."
        if errors is not None:
            errors[field_name] = msg
            return text
        raise APIError("validation_error", msg, 422, {field_name: msg})
    return text


def validate_amount_paise(
    value,
    field_name: str = "amountPaise",
    errors: dict[str, str] | None = None,
) -> int:
    max_amount = int(current_app.config.get("MAX_AMOUNT_PAISE", 100_000_000))
    if isinstance(value, bool) or value is None:
        msg = f"{field_name} must be a positive integer in paise."
        if errors is not None:
            errors[field_name] = msg
            return 0
        raise APIError("validation_error", msg, 422, {field_name: msg})
    if isinstance(value, float):
        msg = f"{field_name} must be an integer in paise (no floats)."
        if errors is not None:
            errors[field_name] = msg
            return 0
        raise APIError("validation_error", msg, 422, {field_name: msg})
    try:
        amount = int(value)
        if str(value).strip() != str(amount) and not isinstance(value, int):
            raise ValueError("non-integer string")
    except (TypeError, ValueError):
        msg = f"{field_name} must be a positive integer in paise."
        if errors is not None:
            errors[field_name] = msg
            return 0
        raise APIError("validation_error", msg, 422, {field_name: msg})

    if amount <= 0:
        msg = f"{field_name} must be greater than zero."
        if errors is not None:
            errors[field_name] = msg
            return 0
        raise APIError("validation_error", msg, 422, {field_name: msg})
    if amount > max_amount:
        msg = f"{field_name} cannot exceed {max_amount} paise."
        if errors is not None:
            errors[field_name] = msg
            return 0
        raise APIError("validation_error", msg, 422, {field_name: msg})
    return amount


def validate_iso_date(
    value,
    field_name: str = "date",
    *,
    default_today: bool = False,
    errors: dict[str, str] | None = None,
) -> str:
    text = str(value if value is not None else "").strip()
    if not text and default_today:
        return date.today().isoformat()
    if not DATE_RE.match(text):
        msg = f"{field_name} must be a valid YYYY-MM-DD date."
        if errors is not None:
            errors[field_name] = msg
            return text
        raise APIError("validation_error", msg, 422, {field_name: msg})
    try:
        date.fromisoformat(text)
    except ValueError:
        msg = f"{field_name} must be a valid calendar date."
        if errors is not None:
            errors[field_name] = msg
            return text
        raise APIError("validation_error", msg, 422, {field_name: msg})
    return text


def validate_enum(
    value,
    allowed: set[str],
    field_name: str,
    *,
    default: str | None = None,
    lower: bool = True,
    errors: dict[str, str] | None = None,
) -> str:
    text = str(value if value is not None else "").strip()
    if not text and default is not None:
        return default
    candidate = text.lower() if lower else text.upper()
    if candidate not in allowed:
        msg = f"{field_name} must be one of: {', '.join(sorted(allowed))}."
        if errors is not None:
            errors[field_name] = msg
            return candidate
        raise APIError("validation_error", msg, 422, {field_name: msg})
    return candidate


def get_json_object(request) -> dict:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise APIError("invalid_json", "Request body must be a JSON object.", 400)
    return payload


def format_money(paise: int, currency: str = "INR") -> str:
    symbols = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}
    sym = symbols.get(currency, "₹")
    return f"{sym}{paise / 100:,.2f}"
