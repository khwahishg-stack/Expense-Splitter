"""Balance and simplified debt plan routes."""

from flask import Blueprint, g, jsonify

from services.auth_utils import require_auth, require_group_member
from services.balances import compute_dashboard_summary, compute_group_balances
from validators import normalize_email

balances_bp = Blueprint("balances", __name__, url_prefix="/api")


@balances_bp.get("/groups/<group_id>/balances")
@require_auth
def group_balances(group_id: str):
    group = require_group_member(group_id, g.current_user)
    data = compute_group_balances(group)
    user_key = normalize_email(g.current_user.email)
    return (
        jsonify(
            {
                "groupId": data["groupId"],
                "groupName": data["groupName"],
                "totalExpensesPaise": data["totalExpensesPaise"],
                "userNetPaise": data["netByMember"].get(user_key, 0),
                "netByMember": data["netByMember"],
                "members": data["members"],
            }
        ),
        200,
    )


@balances_bp.get("/groups/<group_id>/simplified")
@require_auth
def group_simplified(group_id: str):
    group = require_group_member(group_id, g.current_user)
    data = compute_group_balances(group)
    return (
        jsonify(
            {
                "groupId": data["groupId"],
                "transfers": data["pendingTransfers"],
            }
        ),
        200,
    )


@balances_bp.get("/balances/summary")
@require_auth
def balances_summary():
    return jsonify(compute_dashboard_summary(g.current_user)), 200
