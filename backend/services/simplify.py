"""Greedy Debt Simplification algorithm using integer paise.

Time Complexity:  O(n log n) — sorting creditors and debtors by amount (and
                  deterministic ID tie-break), followed by a single two-pointer
                  pass that emits at most n - 1 transfers.
Space Complexity: O(n) — storing non-zero creditors, debtors, and output transfers.
"""


def simplify_debts(
    net_balances_by_id: dict[str, int],
    name_lookup: dict[str, str] | None = None,
    email_lookup: dict[str, str] | None = None,
) -> list[dict]:
    """Return a minimal list of integer-paise transfers settling all balances.

    Args:
        net_balances_by_id: Mapping of member/identity id -> net integer paise.
            Positive means owed money (creditor); negative means owes money (debtor).
        name_lookup: Optional display name map keyed by the same id.
        email_lookup: Optional email map keyed by the same id.
    """
    names = name_lookup or {}
    emails = email_lookup or {}

    creditors: list[list] = []
    debtors: list[list] = []

    for entity_id, net_paise in net_balances_by_id.items():
        if not isinstance(net_paise, int) or isinstance(net_paise, bool):
            raise ValueError(f"Net balance for {entity_id!r} must be an integer in paise.")
        if net_paise > 0:
            creditors.append([entity_id, net_paise])
        elif net_paise < 0:
            debtors.append([entity_id, -net_paise])

    # Largest amount first; deterministic tie-break by id ascending.
    creditors.sort(key=lambda item: (-item[1], item[0]))
    debtors.sort(key=lambda item: (-item[1], item[0]))

    transfers: list[dict] = []
    i = 0
    j = 0

    while i < len(debtors) and j < len(creditors):
        debtor_id, debtor_amount = debtors[i]
        creditor_id, creditor_amount = creditors[j]
        transfer_paise = min(debtor_amount, creditor_amount)

        if transfer_paise > 0:
            transfers.append(
                {
                    "fromId": debtor_id,
                    "fromMemberId": debtor_id,
                    "fromKey": emails.get(debtor_id, debtor_id),
                    "fromName": names.get(debtor_id, debtor_id),
                    "toId": creditor_id,
                    "toMemberId": creditor_id,
                    "toKey": emails.get(creditor_id, creditor_id),
                    "toName": names.get(creditor_id, creditor_id),
                    "amountPaise": transfer_paise,
                }
            )

        debtors[i][1] -= transfer_paise
        creditors[j][1] -= transfer_paise

        if debtors[i][1] == 0:
            i += 1
        if creditors[j][1] == 0:
            j += 1

    return transfers
