"""Balance calculations computed directly from relational tables (no cached totals).

Formula per member:
    balance = total_paid - total_owed_shares + settlements_received - settlements_paid

Wait — sign convention check!
- A member who PAYS an expense of 1000 owes their own share (say 250):
    paid (+1000) - owed (-250) = +750 (owed to them).
- A member who OWES 250 without paying:
    paid (0) - owed (250) = -250 (they owe).
- When a debtor (from_member, -250) settles 250 to a creditor (to_member, +750):
    from_member's balance increases by +250 (-250 + 250 = 0).
    to_member's balance decreases by -250 (+750 - 250 = +500).
So in integer ledger terms:
    net_paise = paid_paise - share_paise + settlements_sent_paise - settlements_received_paise
which matches frontend/script.js:
    netByMember[st.fromKey] += st.amountPaise;
    netByMember[st.toKey] -= st.amountPaise;
"""

from sqlalchemy import func

from extensions import db
from models import Expense, ExpenseSplit, Group, GroupMember, Settlement, User
from services.simplify import simplify_debts
from validators import normalize_email


def get_user_groups(user: User) -> list[Group]:
    """Return all groups where user is an active member (matched by user_id or email)."""
    email = normalize_email(user.email)
    return (
        Group.query.join(GroupMember, GroupMember.group_id == Group.id)
        .filter(
            GroupMember.removed_at.is_(None),
            (GroupMember.user_id == user.id) | (GroupMember.email == email),
        )
        .distinct()
        .order_by(Group.created_at.desc())
        .all()
    )


def compute_group_balances(group: Group) -> dict:
    """Compute per-member net balance (paise) and total expenses for a single group."""
    members = list(group.members)
    net_by_member_id: dict[str, int] = {m.id: 0 for m in members}
    name_by_member_id: dict[str, str] = {m.id: m.display_name for m in members}
    email_by_member_id: dict[str, str] = {m.id: normalize_email(m.email) for m in members}

    # Paid totals per member
    paid_rows = (
        db.session.query(
            Expense.paid_by_member_id,
            func.coalesce(func.sum(Expense.amount_paise), 0),
        )
        .filter(Expense.group_id == group.id)
        .group_by(Expense.paid_by_member_id)
        .all()
    )
    total_expenses_paise = 0
    for member_id, amount_sum in paid_rows:
        amt = int(amount_sum or 0)
        total_expenses_paise += amt
        net_by_member_id[member_id] = net_by_member_id.get(member_id, 0) + amt

    # Owed share totals per member
    split_rows = (
        db.session.query(
            ExpenseSplit.member_id,
            func.coalesce(func.sum(ExpenseSplit.share_paise), 0),
        )
        .join(Expense, Expense.id == ExpenseSplit.expense_id)
        .filter(Expense.group_id == group.id)
        .group_by(ExpenseSplit.member_id)
        .all()
    )
    for member_id, share_sum in split_rows:
        net_by_member_id[member_id] = net_by_member_id.get(member_id, 0) - int(share_sum or 0)

    # Settlements sent (debtor pays off debt -> net moves toward 0, i.e., +amount)
    sent_rows = (
        db.session.query(
            Settlement.from_member_id,
            func.coalesce(func.sum(Settlement.amount_paise), 0),
        )
        .filter(Settlement.group_id == group.id)
        .group_by(Settlement.from_member_id)
        .all()
    )
    for member_id, sent_sum in sent_rows:
        net_by_member_id[member_id] = net_by_member_id.get(member_id, 0) + int(sent_sum or 0)

    # Settlements received (creditor is paid back -> net moves toward 0, i.e., -amount)
    recv_rows = (
        db.session.query(
            Settlement.to_member_id,
            func.coalesce(func.sum(Settlement.amount_paise), 0),
        )
        .filter(Settlement.group_id == group.id)
        .group_by(Settlement.to_member_id)
        .all()
    )
    for member_id, recv_sum in recv_rows:
        net_by_member_id[member_id] = net_by_member_id.get(member_id, 0) - int(recv_sum or 0)

    active_member_ids = {m.id for m in members if m.removed_at is None}
    net_by_email = {
        email_by_member_id[mid]: net
        for mid, net in net_by_member_id.items()
        if mid in email_by_member_id and (mid in active_member_ids or net != 0)
    }

    pending_transfers = [
        {**t, "groupId": group.id, "groupName": group.name}
        for t in simplify_debts(net_by_member_id, name_by_member_id, email_by_member_id)
    ]

    member_balances = [
        {
            "memberId": m.id,
            "userId": m.user_id,
            "name": m.display_name,
            "email": normalize_email(m.email),
            "netPaise": net_by_member_id.get(m.id, 0),
        }
        for m in members
        if m.removed_at is None
    ]

    return {
        "groupId": group.id,
        "groupName": group.name,
        "totalExpensesPaise": total_expenses_paise,
        "netByMemberId": net_by_member_id,
        "netByMember": net_by_email,
        "members": member_balances,
        "pendingTransfers": pending_transfers,
    }


def compute_dashboard_summary(user: User) -> dict:
    """Aggregate balances across all groups the user belongs to."""
    user_key = normalize_email(user.email)
    user_groups = get_user_groups(user)
    group_ids = [g.id for g in user_groups]

    member_name_by_key: dict[str, str] = {user_key: user.name}
    overall_net_by_key: dict[str, int] = {}
    pairwise_with_user: dict[str, int] = {}

    groups_summary: list[dict] = []
    pending_transactions: list[dict] = []
    total_all_group_expenses_paise = 0

    for group in user_groups:
        gb = compute_group_balances(group)
        total_all_group_expenses_paise += gb["totalExpensesPaise"]
        pending_transactions.extend(gb["pendingTransfers"])

        for m in group.members:
            key = normalize_email(m.email)
            member_name_by_key[key] = m.display_name
            overall_net_by_key.setdefault(key, 0)
            if key != user_key:
                pairwise_with_user.setdefault(key, 0)

        for key, net in gb["netByMember"].items():
            overall_net_by_key[key] = overall_net_by_key.get(key, 0) + net

        groups_summary.append(
            {
                "groupId": group.id,
                "name": group.name,
                "category": group.category,
                "totalExpensesPaise": gb["totalExpensesPaise"],
                "userNetPaise": gb["netByMember"].get(user_key, 0),
                "netByMember": gb["netByMember"],
                "members": gb["members"],
                "pendingTransfers": gb["pendingTransfers"],
            }
        )

    if group_ids:
        # Pairwise net balances with current user across all shared groups
        expenses = (
            Expense.query.filter(Expense.group_id.in_(group_ids))
            .options(db.joinedload(Expense.payer), db.joinedload(Expense.splits).joinedload(ExpenseSplit.member))
            .all()
        )
        for exp in expenses:
            payer_key = normalize_email(exp.payer.email)
            for sp in exp.splits:
                sp_key = normalize_email(sp.member.email)
                if payer_key == user_key and sp_key != user_key:
                    pairwise_with_user[sp_key] = pairwise_with_user.get(sp_key, 0) + sp.share_paise
                elif sp_key == user_key and payer_key != user_key:
                    pairwise_with_user[payer_key] = pairwise_with_user.get(payer_key, 0) - sp.share_paise

        settlements = (
            Settlement.query.filter(Settlement.group_id.in_(group_ids))
            .options(db.joinedload(Settlement.from_member), db.joinedload(Settlement.to_member))
            .all()
        )
        for st in settlements:
            from_key = normalize_email(st.from_member.email)
            to_key = normalize_email(st.to_member.email)
            if to_key == user_key and from_key != user_key:
                pairwise_with_user[from_key] = pairwise_with_user.get(from_key, 0) - st.amount_paise
            elif from_key == user_key and to_key != user_key:
                pairwise_with_user[to_key] = pairwise_with_user.get(to_key, 0) + st.amount_paise

    individual_balances = sorted(
        [
            {
                "memberKey": key,
                "name": member_name_by_key.get(key, key),
                "netPaise": net,
            }
            for key, net in pairwise_with_user.items()
        ],
        key=lambda item: (-abs(item["netPaise"]), item["name"].lower()),
    )

    total_owed_to_you = sum(i["netPaise"] for i in individual_balances if i["netPaise"] > 0)
    total_you_owe = sum(-i["netPaise"] for i in individual_balances if i["netPaise"] < 0)
    net_balance = total_owed_to_you - total_you_owe

    pending_transactions.sort(key=lambda t: (-t["amountPaise"], t["fromName"].lower()))
    optimized_plan = simplify_debts(
        overall_net_by_key,
        name_lookup=member_name_by_key,
        email_lookup={k: k for k in overall_net_by_key},
    )

    return {
        "userKey": user_key,
        "totalOwedToYouPaise": total_owed_to_you,
        "totalYouOwePaise": total_you_owe,
        "netBalancePaise": net_balance,
        "totalAllGroupExpensesPaise": total_all_group_expenses_paise,
        "individualBalances": individual_balances,
        "pendingTransactions": pending_transactions,
        "optimizedPlan": optimized_plan,
        "groups": groups_summary,
    }
