"""Expense CRUD routes with filtering, sorting, and pagination."""

from flask import Blueprint, g, jsonify, request
from sqlalchemy import asc, desc, or_

from errors import APIError
from extensions import db
from models import Expense, ExpenseSplit, Group, Notification, User
from services.auth_utils import require_auth, require_group_member
from services.serializers import serialize_expense
from services.splits import resolve_and_compute_shares, resolve_member
from validators import (
    VALID_CATEGORIES,
    VALID_SPLIT_METHODS,
    format_money,
    get_json_object,
    validate_amount_paise,
    validate_enum,
    validate_iso_date,
    validate_string,
)

expenses_bp = Blueprint("expenses", __name__, url_prefix="/api")


def _notify_group_members(group: Group, notif_type: str, message: str, *, pref_attr: str) -> None:
    for member in group.members:
        if member.removed_at is not None or not member.user_id:
            continue
        recipient = db.session.get(User, member.user_id)
        if not recipient or not getattr(recipient, pref_attr, True):
            continue
        db.session.add(
            Notification(
                user_id=recipient.id,
                type=notif_type,
                message=message,
                read=False,
            )
        )


@expenses_bp.get("/groups/<group_id>/expenses")
@require_auth
def list_group_expenses(group_id: str):
    group = require_group_member(group_id, g.current_user)
    query = Expense.query.filter_by(group_id=group.id).options(
        db.joinedload(Expense.payer),
        db.joinedload(Expense.splits).joinedload(ExpenseSplit.member),
    )

    date_from = request.args.get("dateFrom") or request.args.get("from")
    date_to = request.args.get("dateTo") or request.args.get("to")
    category = (request.args.get("category") or "").strip().lower()
    payer_param = (request.args.get("payer") or "").strip()
    search = (request.args.get("search") or request.args.get("q") or "").strip()

    if date_from:
        query = query.filter(Expense.date >= validate_iso_date(date_from, "dateFrom"))
    if date_to:
        query = query.filter(Expense.date <= validate_iso_date(date_to, "dateTo"))
    if category and category != "all":
        query = query.filter(Expense.category == category)
    if payer_param:
        payer = resolve_member(list(group.members), payer_param)
        if payer:
            query = query.filter(Expense.paid_by_member_id == payer.id)
        else:
            return jsonify({"items": [], "total": 0, "page": 1, "perPage": 20}), 200
    if search:
        like_term = f"%{search}%"
        query = query.filter(
            or_(Expense.title.ilike(like_term), Expense.description.ilike(like_term))
        )

    sort_by = (request.args.get("sortBy") or "date").strip()
    sort_dir = (request.args.get("sortDir") or "desc").strip().lower()
    sort_col_map = {
        "date": Expense.date,
        "amount": Expense.amount_paise,
        "amountPaise": Expense.amount_paise,
        "title": Expense.title,
        "createdAt": Expense.created_at,
    }
    sort_col = sort_col_map.get(sort_by, Expense.date)
    order_fn = asc if sort_dir == "asc" else desc
    query = query.order_by(order_fn(sort_col), desc(Expense.created_at))

    # Optional pagination
    page = max(1, request.args.get("page", type=int) or 1)
    per_page = min(100, max(1, request.args.get("perPage", type=int) or 50))
    total = query.count()
    items = query.offset((page - 1) * per_page).limit(per_page).all()

    return (
        jsonify(
            {
                "items": [serialize_expense(e) for e in items],
                "total": total,
                "page": page,
                "perPage": per_page,
            }
        ),
        200,
    )


@expenses_bp.post("/groups/<group_id>/expenses")
@require_auth
def create_expense(group_id: str):
    group = require_group_member(group_id, g.current_user)
    data = get_json_object(request)
    errors: dict[str, str] = {}

    title = validate_string(data.get("title"), "title", min_len=1, max_len=160, errors=errors)
    description = validate_string(
        data.get("description", ""), "description", required=False, max_len=500, errors=errors
    )
    amount_paise = validate_amount_paise(
        data.get("amountPaise") if "amountPaise" in data else data.get("amount_paise"),
        "amountPaise",
        errors=errors,
    )
    category = validate_enum(
        data.get("category"),
        VALID_CATEGORIES,
        "category",
        default=group.category,
        errors=errors,
    )
    exp_date = validate_iso_date(data.get("date"), "date", default_today=True, errors=errors)
    split_method = validate_enum(
        data.get("splitMethod") or data.get("split_method"),
        VALID_SPLIT_METHODS,
        "splitMethod",
        errors=errors,
    )

    if errors:
        raise APIError("validation_error", "Please fix the highlighted fields.", 422, errors)

    members = [m for m in group.members if m.removed_at is None]
    payer_key = (
        data.get("paidByMemberId")
        or data.get("paid_by_member_id")
        or data.get("paidByKey")
    )
    payer = resolve_member(members, payer_key)
    if not payer:
        raise APIError(
            "validation_error",
            "Payer must be a member of this group.",
            422,
            {"paidByKey": "Select a valid group member."},
        )

    shares_by_member_id = resolve_and_compute_shares(
        amount_paise, split_method, data, members
    )

    expense = Expense(
        group_id=group.id,
        title=title,
        description=description,
        amount_paise=amount_paise,
        paid_by_member_id=payer.id,
        category=category,
        date=exp_date,
        split_method=split_method,
        created_by=g.current_user.id,
    )
    db.session.add(expense)
    db.session.flush()

    for member_id, share_paise in shares_by_member_id.items():
        db.session.add(
            ExpenseSplit(
                expense_id=expense.id,
                member_id=member_id,
                share_paise=share_paise,
            )
        )

    msg = f'{payer.display_name} added "{expense.title}" ({format_money(amount_paise, g.current_user.currency)}) in {group.name}.'
    _notify_group_members(group, "expense", msg, pref_attr="notify_new_expense")

    db.session.commit()
    return jsonify(serialize_expense(expense)), 201


@expenses_bp.get("/expenses/<expense_id>")
@require_auth
def get_expense(expense_id: str):
    expense = db.session.get(Expense, expense_id)
    if not expense:
        raise APIError("not_found", "Expense not found.", 404)
    require_group_member(expense.group_id, g.current_user)
    return jsonify(serialize_expense(expense)), 200


@expenses_bp.put("/expenses/<expense_id>")
@require_auth
def update_expense(expense_id: str):
    expense = db.session.get(Expense, expense_id)
    if not expense:
        raise APIError("not_found", "Expense not found.", 404)
    group = require_group_member(expense.group_id, g.current_user)
    data = get_json_object(request)
    errors: dict[str, str] = {}

    title = validate_string(
        data.get("title", expense.title), "title", min_len=1, max_len=160, errors=errors
    )
    description = validate_string(
        data.get("description", expense.description),
        "description",
        required=False,
        max_len=500,
        errors=errors,
    )
    raw_amount = data.get("amountPaise", data.get("amount_paise", expense.amount_paise))
    amount_paise = validate_amount_paise(raw_amount, "amountPaise", errors=errors)
    category = validate_enum(
        data.get("category", expense.category),
        VALID_CATEGORIES,
        "category",
        default=expense.category,
        errors=errors,
    )
    exp_date = validate_iso_date(data.get("date", expense.date), "date", errors=errors)
    split_method = validate_enum(
        data.get("splitMethod", data.get("split_method", expense.split_method)),
        VALID_SPLIT_METHODS,
        "splitMethod",
        errors=errors,
    )

    if errors:
        raise APIError("validation_error", "Please fix the highlighted fields.", 422, errors)

    members = [m for m in group.members if m.removed_at is None]
    payer_key = (
        data.get("paidByMemberId")
        or data.get("paid_by_member_id")
        or data.get("paidByKey")
        or expense.paid_by_member_id
    )
    payer = resolve_member(members, payer_key)
    if not payer:
        raise APIError(
            "validation_error",
            "Payer must be a member of this group.",
            422,
            {"paidByKey": "Select a valid group member."},
        )

    shares_by_member_id = None
    if any(k in data for k in ("shares", "participants", "exactShares", "percentages")):
        shares_by_member_id = resolve_and_compute_shares(
            amount_paise, split_method, data, members
        )
    elif amount_paise != expense.amount_paise or split_method != expense.split_method:
        # Re-validate existing participants if amount/method changed
        existing_ids = [sp.member_id for sp in expense.splits]
        shares_by_member_id = resolve_and_compute_shares(
            amount_paise, split_method, {"participants": existing_ids}, members
        )

    expense.title = title
    expense.description = description
    expense.amount_paise = amount_paise
    expense.paid_by_member_id = payer.id
    expense.category = category
    expense.date = exp_date
    expense.split_method = split_method

    if shares_by_member_id is not None:
        ExpenseSplit.query.filter_by(expense_id=expense.id).delete()
        db.session.flush()
        for member_id, share_paise in shares_by_member_id.items():
            db.session.add(
                ExpenseSplit(
                    expense_id=expense.id,
                    member_id=member_id,
                    share_paise=share_paise,
                )
            )

    db.session.commit()
    return jsonify(serialize_expense(expense)), 200


@expenses_bp.delete("/expenses/<expense_id>")
@require_auth
def delete_expense(expense_id: str):
    expense = db.session.get(Expense, expense_id)
    if not expense:
        raise APIError("not_found", "Expense not found.", 404)
    require_group_member(expense.group_id, g.current_user)
    db.session.delete(expense)
    db.session.commit()
    return jsonify({"ok": True, "id": expense_id}), 200
