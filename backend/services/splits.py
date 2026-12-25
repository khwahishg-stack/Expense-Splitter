"""Deterministic integer-paise expense split calculations."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from errors import APIError
from models import GroupMember
from validators import normalize_email


def compute_equal_shares(amount_paise: int, member_ids: list[str]) -> dict[str, int]:
    """Split amount_paise equally; first `remainder` members get +1 paisa.

    Example: 10000 / 3 -> 3334, 3333, 3333.
    """
    if amount_paise <= 0:
        raise APIError("validation_error", "Amount must be greater than zero.", 422, {"amountPaise": "Must be > 0."})
    if not member_ids:
        raise APIError("validation_error", "At least one participant is required.", 422, {"shares": "Select at least one participant."})
    if len(set(member_ids)) != len(member_ids):
        raise APIError("validation_error", "Duplicate participants are not allowed.", 422, {"shares": "Duplicate participant."})

    count = len(member_ids)
    base, remainder = divmod(amount_paise, count)
    return {
        member_id: base + (1 if idx < remainder else 0)
        for idx, member_id in enumerate(member_ids)
    }


def compute_exact_shares(amount_paise: int, exact_by_member: dict[str, int]) -> dict[str, int]:
    """Validate exact integer paise shares sum precisely to amount_paise."""
    if amount_paise <= 0:
        raise APIError("validation_error", "Amount must be greater than zero.", 422, {"amountPaise": "Must be > 0."})
    if not exact_by_member:
        raise APIError("validation_error", "At least one participant share is required.", 422, {"shares": "At least one share is required."})

    result: dict[str, int] = {}
    total = 0
    for member_id, raw_share in exact_by_member.items():
        if isinstance(raw_share, bool) or isinstance(raw_share, float):
            raise APIError("validation_error", "Exact shares must be integer paise.", 422, {"shares": "Use integer paise."})
        try:
            share = int(raw_share)
        except (TypeError, ValueError):
            raise APIError("validation_error", "Exact shares must be integer paise.", 422, {"shares": "Use integer paise."})
        if share < 0:
            raise APIError("validation_error", "Exact share cannot be negative.", 422, {"shares": "Shares must be >= 0."})
        result[member_id] = share
        total += share

    if total != amount_paise:
        raise APIError(
            "validation_error",
            f"Exact shares sum to {total} paise, expected {amount_paise} paise.",
            422,
            {"shares": f"Must sum exactly to {amount_paise} paise."},
        )
    return result


def _to_basis_points(raw_percent) -> int:
    """Convert a percentage (e.g. 33.33) to basis points (3333) without float drift."""
    if isinstance(raw_percent, bool):
        raise APIError("validation_error", "Percentage must be numeric.", 422, {"shares": "Invalid percentage."})
    try:
        dec = Decimal(str(raw_percent))
    except (InvalidOperation, ValueError):
        raise APIError("validation_error", "Percentage must be numeric.", 422, {"shares": "Invalid percentage."})
    if dec < 0 or dec > 100:
        raise APIError("validation_error", "Percentage must be between 0 and 100.", 422, {"shares": "Must be 0..100."})
    return int((dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def compute_percentage_shares_bps(
    amount_paise: int,
    entries_bps: list[tuple[str, int]],
) -> dict[str, int]:
    """Convert basis-point percentages (sum == 10000) into integer paise.

    Uses largest-remainder method with deterministic member_id tie-break.
    """
    if amount_paise <= 0:
        raise APIError("validation_error", "Amount must be greater than zero.", 422, {"amountPaise": "Must be > 0."})
    if not entries_bps:
        raise APIError("validation_error", "At least one participant is required.", 422, {"shares": "Required."})

    seen: set[str] = set()
    total_bps = 0
    for member_id, bps in entries_bps:
        if member_id in seen:
            raise APIError("validation_error", "Duplicate participants are not allowed.", 422, {"shares": "Duplicate participant."})
        seen.add(member_id)
        if bps < 0:
            raise APIError("validation_error", "Percentages cannot be negative.", 422, {"shares": "Must be >= 0."})
        total_bps += bps

    if total_bps != 10000:
        raise APIError(
            "validation_error",
            f"Percentages must total 100% (got {total_bps / 100:.2f}%).",
            422,
            {"shares": "Percentages must sum to exactly 100%."},
        )

    rows = []
    allocated = 0
    for member_id, bps in entries_bps:
        numerator = amount_paise * bps
        floored, rem = divmod(numerator, 10000)
        rows.append((member_id, floored, rem))
        allocated += floored

    leftover = amount_paise - allocated
    # Largest remainder first; deterministic tie-break by member_id ascending.
    order = sorted(range(len(rows)), key=lambda i: (-rows[i][2], rows[i][0]))
    shares: dict[str, int] = {member_id: floored for member_id, floored, _ in rows}
    for idx in order[:leftover]:
        member_id = rows[idx][0]
        shares[member_id] += 1

    return shares


def resolve_member(group_members: list[GroupMember], key: str | None) -> GroupMember | None:
    """Resolve a member by GroupMember.id or lowercased email within the group."""
    if not key:
        return None
    raw = str(key).strip()
    norm = normalize_email(raw)
    for m in group_members:
        if m.id == raw or normalize_email(m.email) == norm:
            return m
    return None


def resolve_and_compute_shares(
    amount_paise: int,
    split_method: str,
    payload: dict,
    group_members: list[GroupMember],
) -> dict[str, int]:
    """Server-side source-of-truth split validator and calculator.

    Accepts:
    - equal: `participants` (list of member id/email) OR `shares` (list or dict keys).
    - exact: `shares` (dict {member_id_or_email: share_paise}) OR `exactShares`.
    - percentage: `percentages` (dict {member_id_or_email: percent} or list of {id/memberId/email, percent/bps})
                  OR `shares` (dict {member_id_or_email: share_paise or percent}).
    """
    if split_method == "equal":
        raw_participants = payload.get("participants")
        if raw_participants is None:
            raw_shares = payload.get("shares")
            if isinstance(raw_shares, list):
                raw_participants = raw_shares
            elif isinstance(raw_shares, dict):
                raw_participants = list(raw_shares.keys())
        if not isinstance(raw_participants, list) or not raw_participants:
            raise APIError(
                "validation_error",
                "Select at least one participant for an equal split.",
                422,
                {"shares": "At least one participant is required."},
            )
        member_ids: list[str] = []
        for item in raw_participants:
            member = resolve_member(group_members, item)
            if not member:
                raise APIError(
                    "validation_error",
                    f"Participant '{item}' does not belong to this group.",
                    422,
                    {"shares": "All participants must be group members."},
                )
            member_ids.append(member.id)
        return compute_equal_shares(amount_paise, member_ids)

    if split_method == "exact":
        raw_shares = payload.get("exactShares")
        if raw_shares is None:
            raw_shares = payload.get("shares")
        if not isinstance(raw_shares, dict) or not raw_shares:
            raise APIError(
                "validation_error",
                "Provide exact shares as a map of member to integer paise.",
                422,
                {"shares": "Exact shares map is required."},
            )
        resolved: dict[str, int] = {}
        for key, value in raw_shares.items():
            member = resolve_member(group_members, key)
            if not member:
                raise APIError(
                    "validation_error",
                    f"Participant '{key}' does not belong to this group.",
                    422,
                    {"shares": "All participants must be group members."},
                )
            if member.id in resolved:
                raise APIError(
                    "validation_error",
                    "Duplicate participant in exact shares.",
                    422,
                    {"shares": "Duplicate participant."},
                )
            resolved[member.id] = value
        return compute_exact_shares(amount_paise, resolved)

    if split_method == "percentage":
        raw_pct = payload.get("percentages")
        if raw_pct is None:
            # Frontend currently computes paise locally and sends `shares`.
            # If percentages aren't supplied, validate `shares` strictly as exact integer paise.
            raw_shares = payload.get("shares")
            if isinstance(raw_shares, dict) and raw_shares:
                resolved_exact: dict[str, int] = {}
                for key, value in raw_shares.items():
                    member = resolve_member(group_members, key)
                    if not member:
                        raise APIError(
                            "validation_error",
                            f"Participant '{key}' does not belong to this group.",
                            422,
                            {"shares": "All participants must be group members."},
                        )
                    resolved_exact[member.id] = value
                return compute_exact_shares(amount_paise, resolved_exact)
            raise APIError(
                "validation_error",
                "Provide percentages summing to 100%.",
                422,
                {"shares": "Percentages are required."},
            )

        entries_bps: list[tuple[str, int]] = []
        if isinstance(raw_pct, dict):
            for key, pct_val in raw_pct.items():
                member = resolve_member(group_members, key)
                if not member:
                    raise APIError(
                        "validation_error",
                        f"Participant '{key}' does not belong to this group.",
                        422,
                        {"shares": "All participants must be group members."},
                    )
                entries_bps.append((member.id, _to_basis_points(pct_val)))
        elif isinstance(raw_pct, list):
            for item in raw_pct:
                if not isinstance(item, dict):
                    raise APIError("validation_error", "Invalid percentage entry.", 422, {"shares": "Invalid entry."})
                key = item.get("memberId") or item.get("member_id") or item.get("id") or item.get("email")
                member = resolve_member(group_members, key)
                if not member:
                    raise APIError(
                        "validation_error",
                        f"Participant '{key}' does not belong to this group.",
                        422,
                        {"shares": "All participants must be group members."},
                    )
                if "bps" in item:
                    raw_bps = item["bps"]
                    if isinstance(raw_bps, bool) or not isinstance(raw_bps, int):
                        raise APIError("validation_error", "bps must be an integer.", 422, {"shares": "Invalid bps."})
                    bps = raw_bps
                else:
                    bps = _to_basis_points(item.get("percent"))
                entries_bps.append((member.id, bps))
        else:
            raise APIError("validation_error", "percentages must be a dict or list.", 422, {"shares": "Invalid format."})

        return compute_percentage_shares_bps(amount_paise, entries_bps)

    raise APIError(
        "validation_error",
        "splitMethod must be equal, exact, or percentage.",
        422,
        {"splitMethod": "Invalid split method."},
    )
