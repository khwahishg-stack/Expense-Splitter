"""Settlement routes: list, create (partial allowed, no overpayment), undo (delete)."""

from flask import Blueprint, g, jsonify, request

from errors import APIError
from extensions import db
from models import Notification, Settlement, User
from services.auth_utils import require_auth, require_group_member
from services.balances import compute_group_balances
from services.serializers import serialize_settlement
from services.splits import resolve_member
from validators import format_money, get_json_object, validate_amount_paise, validate_iso_date

settlements_bp = Blueprint("settlements", __name__, url_prefix="/api")


@settlements_bp.get("/groups/<group_id>/settlements")
@require_auth
def list_settlements(group_id: str):
    group = require_group_member(group_id, g.current_user)
    settlements = (
        Settlement.query.filter_by(group_id=group.id)
        .options(
            db.joinedload(Settlement.from_member),
            db.joinedload(Settlement.to_member),
        )
        .order_by(Settlement.date.desc(), Settlement.created_at.desc())
        .all()
    )
    return jsonify([serialize_settlement(s) for s in settlements]), 200


@settlements_bp.post("/groups/<group_id>/settlements")
@require_auth
def create_settlement(group_id: str):
    group = require_group_member(group_id, g.current_user)
    data = get_json_object(request)

    members = [m for m in group.members if m.removed_at is None]
    from_key = data.get("fromMemberId") or data.get("from_member_id") or data.get("fromKey")
    to_key = data.get("toMemberId") or data.get("to_member_id") or data.get("toKey")

    from_member = resolve_member(members, from_key)
    to_member = resolve_member(members, to_key)
    if not from_member:
        raise APIError(
            "validation_error",
            "Payer must be a member of this group.",
            422,
            {"fromKey": "Select a valid group member."},
        )
    if not to_member:
        raise APIError(
            "validation_error",
            "Recipient must be a member of this group.",
            422,
            {"toKey": "Select a valid group member."},
        )
    if from_member.id == to_member.id:
        raise APIError(
            "validation_error",
            "Cannot settle a balance with yourself.",
            422,
            {"toKey": "Recipient must differ from payer."},
        )

    raw_amount = data.get("amountPaise") if "amountPaise" in data else data.get("amount_paise")
    amount_paise = validate_amount_paise(raw_amount, "amountPaise")
    stl_date = validate_iso_date(data.get("date"), "date", default_today=True)

    # Server-side validation: partial allowed, cannot exceed what is owed.
    balances = compute_group_balances(group)["netByMemberId"]
    from_net = balances.get(from_member.id, 0)
    to_net = balances.get(to_member.id, 0)
    max_allowed = min(-from_net, to_net) if (from_net < 0 and to_net > 0) else 0

    if max_allowed <= 0:
        raise APIError(
            "validation_error",
            "There is no outstanding debt from this payer to this recipient.",
            422,
            {"amountPaise": "No balance is owed between these members."},
        )
    if amount_paise > max_allowed:
        raise APIError(
            "validation_error",
            f"Settlement amount exceeds what is owed (max {max_allowed} paise).",
            422,
            {"amountPaise": f"Cannot exceed {max_allowed} paise."},
        )

    settlement = Settlement(
        group_id=group.id,
        from_member_id=from_member.id,
        to_member_id=to_member.id,
        amount_paise=amount_paise,
        date=stl_date,
        created_by=g.current_user.id,
    )
    db.session.add(settlement)

    msg = f"{from_member.display_name} settled {format_money(amount_paise, g.current_user.currency)} with {to_member.display_name} in {group.name}."
    for member in group.members:
        if not member.user_id:
            continue
        recipient = db.session.get(User, member.user_id)
        if not recipient or not recipient.notify_settlement:
            continue
        db.session.add(
            Notification(
                user_id=recipient.id,
                type="settlement",
                message=msg,
                read=False,
            )
        )

    db.session.commit()
    return jsonify(serialize_settlement(settlement)), 201


@settlements_bp.delete("/settlements/<settlement_id>")
@require_auth
def delete_settlement(settlement_id: str):
    settlement = db.session.get(Settlement, settlement_id)
    if not settlement:
        raise APIError("not_found", "Settlement not found.", 404)
    require_group_member(settlement.group_id, g.current_user)
    db.session.delete(settlement)
    db.session.commit()
    return jsonify({"ok": True, "id": settlement_id}), 200
