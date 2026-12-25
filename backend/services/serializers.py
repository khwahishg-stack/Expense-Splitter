"""JSON serializers aligned with RoomSplit frontend expectations."""

from models import Expense, Group, GroupMember, Notification, Settlement, User
from validators import normalize_email


def serialize_user(user: User) -> dict:
    """Serialize user without password hash or sensitive internals."""
    return {
        "id": user.id,
        "name": user.name,
        "email": normalize_email(user.email),
        "currency": user.currency,
        "notifyNewExpense": bool(user.notify_new_expense),
        "notifySettlement": bool(user.notify_settlement),
        "createdAt": user.created_at.isoformat() if user.created_at else None,
    }


def serialize_member(member: GroupMember) -> dict:
    return {
        "id": member.id,
        "groupId": member.group_id,
        "userId": member.user_id,
        "name": member.display_name,
        "displayName": member.display_name,
        "email": normalize_email(member.email),
    }


def serialize_group(group: Group) -> dict:
    creator_email = normalize_email(group.creator.email) if group.creator else ""
    active_members = [m for m in group.members if m.removed_at is None]
    return {
        "id": group.id,
        "name": group.name,
        "category": group.category,
        "description": group.description,
        "createdBy": group.created_by,
        "creatorEmail": creator_email,
        "members": [serialize_member(m) for m in active_members],
        "createdAt": group.created_at.isoformat() if group.created_at else None,
    }


def serialize_expense(expense: Expense) -> dict:
    payer_email = normalize_email(expense.payer.email) if expense.payer else ""
    shares_by_email: dict[str, int] = {}
    splits_list: list[dict] = []
    for sp in expense.splits:
        email = normalize_email(sp.member.email) if sp.member else ""
        shares_by_email[email] = sp.share_paise
        splits_list.append(
            {
                "memberId": sp.member_id,
                "memberEmail": email,
                "name": sp.member.display_name if sp.member else "",
                "sharePaise": sp.share_paise,
            }
        )

    return {
        "id": expense.id,
        "groupId": expense.group_id,
        "title": expense.title,
        "description": expense.description,
        "category": expense.category,
        "amountPaise": expense.amount_paise,
        "paidByMemberId": expense.paid_by_member_id,
        "paidByKey": payer_email,
        "date": expense.date,
        "splitMethod": expense.split_method,
        "shares": shares_by_email,
        "splits": splits_list,
        "createdBy": expense.created_by,
        "createdAt": expense.created_at.isoformat() if expense.created_at else None,
    }


def serialize_settlement(settlement: Settlement) -> dict:
    from_email = normalize_email(settlement.from_member.email) if settlement.from_member else ""
    to_email = normalize_email(settlement.to_member.email) if settlement.to_member else ""
    return {
        "id": settlement.id,
        "groupId": settlement.group_id,
        "fromMemberId": settlement.from_member_id,
        "fromKey": from_email,
        "fromName": settlement.from_member.display_name if settlement.from_member else "",
        "toMemberId": settlement.to_member_id,
        "toKey": to_email,
        "toName": settlement.to_member.display_name if settlement.to_member else "",
        "amountPaise": settlement.amount_paise,
        "date": settlement.date,
        "createdBy": settlement.created_by,
        "createdAt": settlement.created_at.isoformat() if settlement.created_at else None,
    }


def serialize_notification(notification: Notification) -> dict:
    created = notification.created_at
    return {
        "id": notification.id,
        "userId": notification.user_id,
        "type": notification.type,
        "message": notification.message,
        "date": created.date().isoformat() if created else "",
        "read": bool(notification.read),
        "createdAt": created.isoformat() if created else None,
    }
