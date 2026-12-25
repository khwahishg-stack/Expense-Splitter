"""Unit tests for split math and greedy debt simplification."""

import pytest

from errors import APIError
from services.simplify import simplify_debts
from services.splits import (
    compute_equal_shares,
    compute_exact_shares,
    compute_percentage_shares_bps,
)


def test_equal_split_distributes_remainder_deterministically():
    shares = compute_equal_shares(10000, ["m1", "m2", "m3"])
    assert shares == {"m1": 3334, "m2": 3333, "m3": 3333}
    assert sum(shares.values()) == 10000


def test_equal_split_two_remainder():
    shares = compute_equal_shares(101, ["a", "b", "c"])
    assert shares == {"a": 34, "b": 34, "c": 33}
    assert sum(shares.values()) == 101


def test_exact_split_valid_and_invalid():
    assert compute_exact_shares(1000, {"a": 600, "b": 400}) == {"a": 600, "b": 400}
    with pytest.raises(APIError) as exc:
        compute_exact_shares(1000, {"a": 500, "b": 400})
    assert exc.value.status_code == 422


def test_percentage_split_remainder_handling():
    shares = compute_percentage_shares_bps(
        10000,
        [("a", 3333), ("b", 3333), ("c", 3334)],
    )
    assert sum(shares.values()) == 10000
    assert shares["c"] == 3334
    assert shares["a"] == 3333
    assert shares["b"] == 3333


def test_percentage_split_must_sum_to_100():
    with pytest.raises(APIError) as exc:
        compute_percentage_shares_bps(10000, [("a", 5000), ("b", 4000)])
    assert exc.value.status_code == 422


def test_simplify_debts_minimizes_transfers():
    # A is owed 1000, B owes 400, C owes 600 -> 2 transfers, largest debtor first
    net = {"a": 1000, "b": -400, "c": -600}
    transfers = simplify_debts(net, {"a": "A", "b": "B", "c": "C"})
    assert len(transfers) == 2
    assert transfers[0]["fromId"] == "c"
    assert transfers[0]["toId"] == "a"
    assert transfers[0]["amountPaise"] == 600
    assert transfers[1]["fromId"] == "b"
    assert transfers[1]["toId"] == "a"
    assert transfers[1]["amountPaise"] == 400


def test_simplify_debts_deterministic_tie_break():
    net = {"c": -500, "b": -500, "z": 500, "a": 500}
    transfers = simplify_debts(net)
    assert [(t["fromId"], t["toId"], t["amountPaise"]) for t in transfers] == [
        ("b", "a", 500),
        ("c", "z", 500),
    ]
