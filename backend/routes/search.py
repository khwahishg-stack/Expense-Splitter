"""Global search route across the caller's groups, expenses, and members."""

from flask import Blueprint, g, jsonify, request
from sqlalchemy import or_

from extensions import db
from models import Expense, ExpenseSplit, GroupMember
from services.auth_utils import require_auth
from services.balances import get_user_groups
from services.serializers import serialize_expense, serialize_group, serialize_member

search_bp = Blueprint("search", __name__, url_prefix="/api/search")


@search_bp.get("")
@require_auth
def global_search():
    q = (request.args.get("q") or "").strip()
    if len(q) > 100:
        q = q[:100]

    if not q:
        return jsonify({"query": "", "groups": [], "expenses": [], "members": []}), 200

    needle = q.lower()
    like_term = f"%{q}%"

    user_groups = get_user_groups(g.current_user)
    group_ids = [grp.id for grp in user_groups]

    matched_groups = [
        serialize_group(grp)
        for grp in user_groups
        if needle in grp.name.lower()
        or needle in grp.description.lower()
        or needle in grp.category.lower()
    ]

    matched_expenses = []
    matched_members = []
    if group_ids:
        expenses = (
            Expense.query.filter(
                Expense.group_id.in_(group_ids),
                or_(Expense.title.ilike(like_term), Expense.description.ilike(like_term)),
            )
            .options(
                db.joinedload(Expense.payer),
                db.joinedload(Expense.splits).joinedload(ExpenseSplit.member),
            )
            .order_by(Expense.date.desc())
            .limit(25)
            .all()
        )
        matched_expenses = [serialize_expense(e) for e in expenses]

        members = (
            GroupMember.query.filter(
                GroupMember.group_id.in_(group_ids),
                or_(
                    GroupMember.display_name.ilike(like_term),
                    GroupMember.email.ilike(like_term),
                ),
            )
            .limit(25)
            .all()
        )
        matched_members = [serialize_member(m) for m in members]

    return (
        jsonify(
            {
                "query": q,
                "groups": matched_groups,
                "expenses": matched_expenses,
                "members": matched_members,
            }
        ),
        200,
    )
