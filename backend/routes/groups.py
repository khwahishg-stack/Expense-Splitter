"""Group and membership routes."""

from flask import Blueprint, g, jsonify, request

from errors import APIError
from extensions import db
from models import Expense, ExpenseSplit, Group, GroupMember, Settlement, User, utcnow
from services.auth_utils import require_auth, require_group_member
from services.balances import compute_group_balances, get_user_groups
from services.serializers import serialize_group, serialize_member
from validators import (
    VALID_CATEGORIES,
    get_json_object,
    is_valid_email,
    normalize_email,
    validate_enum,
    validate_string,
)

groups_bp = Blueprint("groups", __name__, url_prefix="/api/groups")


@groups_bp.get("")
@require_auth
def list_groups():
    groups = get_user_groups(g.current_user)
    return jsonify([serialize_group(grp) for grp in groups]), 200


@groups_bp.post("")
@require_auth
def create_group():
    user: User = g.current_user
    data = get_json_object(request)
    errors: dict[str, str] = {}

    name = validate_string(data.get("name"), "name", min_len=2, max_len=120, errors=errors)
    category = validate_enum(
        data.get("category"),
        VALID_CATEGORIES,
        "category",
        default="other",
        errors=errors,
    )
    description = validate_string(
        data.get("description", ""),
        "description",
        required=False,
        max_len=500,
        errors=errors,
    )

    raw_members = data.get("members", [])
    if not isinstance(raw_members, list):
        errors["members"] = "Members must be a list."
        raw_members = []

    if errors:
        raise APIError("validation_error", "Please fix the highlighted fields.", 422, errors)

    group = Group(
        name=name,
        category=category,
        description=description,
        created_by=user.id,
    )
    db.session.add(group)
    db.session.flush()

    seen_emails: set[str] = set()
    creator_email = normalize_email(user.email)
    seen_emails.add(creator_email)
    db.session.add(
        GroupMember(
            group_id=group.id,
            user_id=user.id,
            display_name=user.name,
            email=creator_email,
        )
    )

    for entry in raw_members:
        if not isinstance(entry, dict):
            raise APIError("validation_error", "Each member must be an object.", 422, {"members": "Invalid member entry."})
        m_email = normalize_email(entry.get("email"))
        if not is_valid_email(m_email) or len(m_email) > 254:
            raise APIError(
                "validation_error",
                f"Invalid member email: {m_email!r}.",
                422,
                {"members": "All members must have a valid email."},
            )
        if m_email in seen_emails:
            continue
        seen_emails.add(m_email)
        m_name = validate_string(
            entry.get("displayName") or entry.get("display_name") or entry.get("name"),
            "member.name",
            min_len=1,
            max_len=120,
        )
        linked_user = User.query.filter_by(email=m_email).first()
        db.session.add(
            GroupMember(
                group_id=group.id,
                user_id=linked_user.id if linked_user else None,
                display_name=linked_user.name if linked_user else m_name,
                email=m_email,
            )
        )

    db.session.commit()
    return jsonify(serialize_group(group)), 201


@groups_bp.get("/<group_id>")
@require_auth
def get_group(group_id: str):
    group = require_group_member(group_id, g.current_user)
    return jsonify(serialize_group(group)), 200


@groups_bp.put("/<group_id>")
@require_auth
def update_group(group_id: str):
    group = require_group_member(group_id, g.current_user)
    if group.created_by != g.current_user.id:
        raise APIError("forbidden", "Only the group creator can edit this group.", 403)
    data = get_json_object(request)
    errors: dict[str, str] = {}

    group.name = validate_string(
        data.get("name", group.name), "name", min_len=2, max_len=120, errors=errors
    )
    group.category = validate_enum(
        data.get("category", group.category),
        VALID_CATEGORIES,
        "category",
        default=group.category,
        errors=errors,
    )
    group.description = validate_string(
        data.get("description", group.description),
        "description",
        required=False,
        max_len=500,
        errors=errors,
    )
    if errors:
        raise APIError("validation_error", "Please fix the highlighted fields.", 422, errors)

    db.session.commit()
    return jsonify(serialize_group(group)), 200


@groups_bp.delete("/<group_id>")
@require_auth
def delete_group(group_id: str):
    group = require_group_member(group_id, g.current_user)
    if group.created_by != g.current_user.id:
        raise APIError("forbidden", "Only the group creator can delete this group.", 403)
    db.session.delete(group)
    db.session.commit()
    return jsonify({"ok": True, "id": group_id}), 200


@groups_bp.post("/<group_id>/members")
@require_auth
def add_member(group_id: str):
    group = require_group_member(group_id, g.current_user)
    if group.created_by != g.current_user.id:
        raise APIError("forbidden", "Only the group creator can add members.", 403)
    data = get_json_object(request)
    errors: dict[str, str] = {}

    raw_name = data.get("displayName") or data.get("display_name") or data.get("name")
    display_name = validate_string(raw_name, "name", min_len=1, max_len=120, errors=errors)
    email = normalize_email(data.get("email"))
    if not is_valid_email(email) or len(email) > 254:
        errors["email"] = "Please provide a valid email address."

    if errors:
        raise APIError("validation_error", "Please fix the highlighted fields.", 422, errors)

    linked_user = User.query.filter_by(email=email).first()
    existing = GroupMember.query.filter_by(group_id=group.id, email=email).first()
    if existing:
        if existing.removed_at is None:
            raise APIError("member_exists", "This person is already a member of the group.", 409)
        existing.removed_at = None
        existing.user_id = linked_user.id if linked_user else existing.user_id
        existing.display_name = linked_user.name if linked_user else display_name
        db.session.commit()
        return jsonify(serialize_member(existing)), 201

    member = GroupMember(
        group_id=group.id,
        user_id=linked_user.id if linked_user else None,
        display_name=linked_user.name if linked_user else display_name,
        email=email,
    )
    db.session.add(member)
    db.session.commit()
    return jsonify(serialize_member(member)), 201


@groups_bp.delete("/<group_id>/members/<member_id>")
@require_auth
def remove_member(group_id: str, member_id: str):
    group = require_group_member(group_id, g.current_user)
    if group.created_by != g.current_user.id:
        raise APIError("forbidden", "Only the group creator can remove members.", 403)
    member = GroupMember.query.filter_by(
        id=member_id, group_id=group.id
    ).filter(GroupMember.removed_at.is_(None)).first()
    if not member:
        raise APIError("not_found", "Member not found in this group.", 404)

    if member.user_id == group.created_by:
        raise APIError("cannot_remove_creator", "The group creator cannot be removed.", 422)

    balances = compute_group_balances(group)
    net_paise = balances["netByMemberId"].get(member.id, 0)
    member_email = normalize_email(member.email)
    has_pending = any(
        t.get("fromKey") == member_email or t.get("toKey") == member_email
        for t in balances["pendingTransfers"]
    )
    if net_paise != 0 or has_pending:
        raise APIError(
            "member_has_balance",
            "Cannot remove a member who has a non-zero balance or pending settlement. Settle up first.",
            409,
        )

    has_expenses = Expense.query.filter_by(paid_by_member_id=member.id).first() is not None
    has_splits = ExpenseSplit.query.filter_by(member_id=member.id).first() is not None
    has_settlements = (
        Settlement.query.filter(
            (Settlement.from_member_id == member.id)
            | (Settlement.to_member_id == member.id)
        ).first()
        is not None
    )
    if has_expenses or has_splits or has_settlements:
        # Soft-remove so historical expenses, splits, and settlements remain intact.
        member.removed_at = utcnow()
    else:
        db.session.delete(member)

    db.session.commit()
    return jsonify({"ok": True, "id": member_id}), 200
