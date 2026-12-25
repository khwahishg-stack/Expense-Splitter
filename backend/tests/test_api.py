"""Integration tests for RoomSplit Flask REST API."""

from tests.conftest import auth_headers, register_and_login


def test_health_and_security_headers(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"


def test_auth_register_login_logout_me_and_generic_error(client):
    user, token = register_and_login(client, "Aarav Sharma", "Aarav@Hostel.EDU")
    assert user["email"] == "aarav@hostel.edu"
    assert "password_hash" not in user
    assert "passwordHash" not in user

    me_res = client.get("/api/auth/me", headers=auth_headers(token))
    assert me_res.status_code == 200
    assert me_res.get_json()["user"]["id"] == user["id"]

    bad_pw = client.post(
        "/api/auth/login",
        json={"email": "aarav@hostel.edu", "password": "wrong"},
    )
    bad_email = client.post(
        "/api/auth/login",
        json={"email": "nobody@hostel.edu", "password": "wrong"},
    )
    assert bad_pw.status_code == 401
    assert bad_email.status_code == 401
    assert bad_pw.get_json()["error"]["message"] == bad_email.get_json()["error"]["message"]

    out_res = client.post("/api/auth/logout")
    assert out_res.status_code == 200


def test_register_links_pending_group_member(client):
    _, aarav_tok = register_and_login(client, "Aarav", "aarav@test.edu")
    grp_res = client.post(
        "/api/groups",
        headers=auth_headers(aarav_tok),
        json={
            "name": "Room 204",
            "category": "hostel",
            "members": [{"name": "Invited Rohan", "email": "rohan@test.edu"}],
        },
    )
    assert grp_res.status_code == 201
    group_id = grp_res.get_json()["id"]

    rohan, rohan_tok = register_and_login(client, "Rohan Verma", "rohan@test.edu")
    rohan_grp = client.get(f"/api/groups/{group_id}", headers=auth_headers(rohan_tok))
    assert rohan_grp.status_code == 200
    rohan_member = [m for m in rohan_grp.get_json()["members"] if m["email"] == "rohan@test.edu"][0]
    assert rohan_member["userId"] == rohan["id"]
    assert rohan_member["name"] == "Rohan Verma"


def test_idor_and_creator_only_group_delete(client):
    _, aarav_tok = register_and_login(client, "Aarav", "aarav@test.edu")
    _, rohan_tok = register_and_login(client, "Rohan", "rohan@test.edu")
    _, outsider_tok = register_and_login(client, "Outsider", "outsider@test.edu")

    grp_res = client.post(
        "/api/groups",
        headers=auth_headers(aarav_tok),
        json={
            "name": "Private Room",
            "category": "hostel",
            "members": [{"name": "Rohan", "email": "rohan@test.edu"}],
        },
    )
    group_id = grp_res.get_json()["id"]

    # Outsider blocked
    assert client.get(f"/api/groups/{group_id}", headers=auth_headers(outsider_tok)).status_code == 403
    assert client.get(f"/api/groups/{group_id}/balances", headers=auth_headers(outsider_tok)).status_code == 403
    assert client.get(f"/api/groups/{group_id}/expenses", headers=auth_headers(outsider_tok)).status_code == 403

    # Non-creator member cannot delete group
    assert client.delete(f"/api/groups/{group_id}", headers=auth_headers(rohan_tok)).status_code == 403

    # Creator can delete
    assert client.delete(f"/api/groups/{group_id}", headers=auth_headers(aarav_tok)).status_code == 200


def test_full_expense_balance_settlement_notification_search_flow(client):
    aarav, aarav_tok = register_and_login(client, "Aarav", "aarav@test.edu")
    _, rohan_tok = register_and_login(client, "Rohan", "rohan@test.edu")
    register_and_login(client, "Karan", "karan@test.edu")

    grp = client.post(
        "/api/groups",
        headers=auth_headers(aarav_tok),
        json={
            "name": "Hostel 204",
            "category": "hostel",
            "description": "Shared utilities",
            "members": [
                {"name": "Rohan", "email": "rohan@test.edu"},
                {"name": "Karan", "email": "karan@test.edu"},
            ],
        },
    ).get_json()
    gid = grp["id"]

    # Equal expense 10000 paise -> 3334 / 3333 / 3333
    exp_res = client.post(
        f"/api/groups/{gid}/expenses",
        headers=auth_headers(aarav_tok),
        json={
            "title": "Wi-Fi Bill",
            "amountPaise": 10000,
            "paidByKey": "aarav@test.edu",
            "date": "2026-12-10",
            "splitMethod": "equal",
            "participants": ["aarav@test.edu", "rohan@test.edu", "karan@test.edu"],
        },
    )
    assert exp_res.status_code == 201
    exp = exp_res.get_json()
    assert exp["shares"]["aarav@test.edu"] == 3334
    assert exp["shares"]["rohan@test.edu"] == 3333
    assert exp["shares"]["karan@test.edu"] == 3333

    # Reject invalid exact split
    bad_exp = client.post(
        f"/api/groups/{gid}/expenses",
        headers=auth_headers(aarav_tok),
        json={
            "title": "Bad",
            "amountPaise": 1000,
            "paidByKey": "aarav@test.edu",
            "splitMethod": "exact",
            "shares": {"aarav@test.edu": 500, "rohan@test.edu": 400},
        },
    )
    assert bad_exp.status_code == 422

    # Balances check
    bal = client.get(f"/api/groups/{gid}/balances", headers=auth_headers(aarav_tok)).get_json()
    assert bal["netByMember"]["aarav@test.edu"] == 6666
    assert bal["netByMember"]["rohan@test.edu"] == -3333
    assert bal["netByMember"]["karan@test.edu"] == -3333

    # Overpayment rejected
    over_stl = client.post(
        f"/api/groups/{gid}/settlements",
        headers=auth_headers(rohan_tok),
        json={
            "fromKey": "rohan@test.edu",
            "toKey": "aarav@test.edu",
            "amountPaise": 4000,
        },
    )
    assert over_stl.status_code == 422

    # Partial settlement allowed
    stl_res = client.post(
        f"/api/groups/{gid}/settlements",
        headers=auth_headers(rohan_tok),
        json={
            "fromKey": "rohan@test.edu",
            "toKey": "aarav@test.edu",
            "amountPaise": 1000,
        },
    )
    assert stl_res.status_code == 201
    stl_id = stl_res.get_json()["id"]

    bal_after = client.get(f"/api/groups/{gid}/balances", headers=auth_headers(aarav_tok)).get_json()
    assert bal_after["netByMember"]["rohan@test.edu"] == -2333
    assert bal_after["netByMember"]["aarav@test.edu"] == 5666

    # Undo settlement
    del_stl = client.delete(f"/api/settlements/{stl_id}", headers=auth_headers(rohan_tok))
    assert del_stl.status_code == 200
    bal_undo = client.get(f"/api/groups/{gid}/balances", headers=auth_headers(aarav_tok)).get_json()
    assert bal_undo["netByMember"]["rohan@test.edu"] == -3333

    # Dashboard summary
    summary = client.get("/api/balances/summary", headers=auth_headers(aarav_tok)).get_json()
    assert summary["totalOwedToYouPaise"] == 6666
    assert summary["totalYouOwePaise"] == 0
    assert summary["netBalancePaise"] == 6666

    # Notifications created on expense + settlement
    notifs = client.get("/api/notifications", headers=auth_headers(aarav_tok)).get_json()
    assert len(notifs) >= 2
    assert notifs[0]["read"] is False
    read_one = client.post(f"/api/notifications/{notifs[0]['id']}/read", headers=auth_headers(aarav_tok))
    assert read_one.status_code == 200
    assert read_one.get_json()["read"] is True
    assert client.post("/api/notifications/read-all", headers=auth_headers(aarav_tok)).status_code == 200

    # Search
    search = client.get("/api/search?q=wi-fi", headers=auth_headers(aarav_tok)).get_json()
    assert len(search["expenses"]) == 1
    assert search["expenses"][0]["title"] == "Wi-Fi Bill"

    # Profile update keeps email/name synced
    prof = client.put(
        "/api/profile",
        headers=auth_headers(aarav_tok),
        json={"name": "Aarav S.", "email": aarav["email"], "currency": "USD"},
    )
    assert prof.status_code == 200
    assert prof.get_json()["currency"] == "USD"
    assert prof.get_json()["name"] == "Aarav S."


def test_login_rate_limiting(client):
    register_and_login(client, "Rate User", "rate@test.edu")
    for _ in range(5):
        res = client.post("/api/auth/login", json={"email": "rate@test.edu", "password": "bad"})
        assert res.status_code == 401
    blocked = client.post("/api/auth/login", json={"email": "rate@test.edu", "password": "bad"})
    assert blocked.status_code == 429


def test_edit_group_creator_only_and_safe_member_removal(client):
    _, aarav_tok = register_and_login(client, "Aarav", "aarav@test.edu")
    _, rohan_tok = register_and_login(client, "Rohan", "rohan@test.edu")
    register_and_login(client, "Karan", "karan@test.edu")

    grp = client.post(
        "/api/groups",
        headers=auth_headers(aarav_tok),
        json={
            "name": "Room 101",
            "category": "hostel",
            "description": "Original description",
            "members": [{"name": "Rohan", "email": "rohan@test.edu"}],
        },
    ).get_json()
    gid = grp["id"]
    creator_member_id = [m["id"] for m in grp["members"] if m["email"] == "aarav@test.edu"][0]
    rohan_member_id = [m["id"] for m in grp["members"] if m["email"] == "rohan@test.edu"][0]

    # Non-creator cannot edit group, add members, or remove members
    assert (
        client.put(
            f"/api/groups/{gid}",
            headers=auth_headers(rohan_tok),
            json={"name": "Hacked Name"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/groups/{gid}/members",
            headers=auth_headers(rohan_tok),
            json={"name": "Karan", "email": "karan@test.edu"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/groups/{gid}/members/{creator_member_id}",
            headers=auth_headers(rohan_tok),
        ).status_code
        == 403
    )

    # Creator can edit name & description
    upd = client.put(
        f"/api/groups/{gid}",
        headers=auth_headers(aarav_tok),
        json={"name": "Room 101 Updated", "description": "New description"},
    )
    assert upd.status_code == 200
    assert upd.get_json()["name"] == "Room 101 Updated"
    assert upd.get_json()["description"] == "New description"

    # Creator cannot remove themselves
    assert (
        client.delete(
            f"/api/groups/{gid}/members/{creator_member_id}",
            headers=auth_headers(aarav_tok),
        ).status_code
        == 422
    )

    # Add Karan (no activity) and remove cleanly
    add_res = client.post(
        f"/api/groups/{gid}/members",
        headers=auth_headers(aarav_tok),
        json={"name": "Karan", "email": "karan@test.edu"},
    )
    assert add_res.status_code == 201
    karan_member_id = add_res.get_json()["id"]
    assert (
        client.delete(
            f"/api/groups/{gid}/members/{karan_member_id}",
            headers=auth_headers(aarav_tok),
        ).status_code
        == 200
    )

    # Create an expense shared between Aarav & Rohan
    exp_res = client.post(
        f"/api/groups/{gid}/expenses",
        headers=auth_headers(aarav_tok),
        json={
            "title": "Electricity",
            "amountPaise": 1000,
            "paidByKey": "aarav@test.edu",
            "splitMethod": "equal",
            "participants": ["aarav@test.edu", "rohan@test.edu"],
        },
    )
    assert exp_res.status_code == 201

    # Cannot remove Rohan while balance is non-zero
    blocked = client.delete(
        f"/api/groups/{gid}/members/{rohan_member_id}",
        headers=auth_headers(aarav_tok),
    )
    assert blocked.status_code == 409
    assert "balance" in blocked.get_json()["error"]["message"].lower()

    # Settle Rohan's balance to 0
    stl = client.post(
        f"/api/groups/{gid}/settlements",
        headers=auth_headers(rohan_tok),
        json={"fromKey": "rohan@test.edu", "toKey": "aarav@test.edu", "amountPaise": 500},
    )
    assert stl.status_code == 201

    # Now Rohan can be removed without losing expense history
    rem = client.delete(
        f"/api/groups/{gid}/members/{rohan_member_id}",
        headers=auth_headers(aarav_tok),
    )
    assert rem.status_code == 200

    # Rohan is no longer in active members and loses access to the group
    grp_after = client.get(f"/api/groups/{gid}", headers=auth_headers(aarav_tok)).get_json()
    assert [m["email"] for m in grp_after["members"]] == ["aarav@test.edu"]
    assert client.get(f"/api/groups/{gid}", headers=auth_headers(rohan_tok)).status_code == 403

    # Past expense history is completely preserved
    exps_after = client.get(f"/api/groups/{gid}/expenses", headers=auth_headers(aarav_tok)).get_json()
    assert exps_after["total"] == 1
    assert exps_after["items"][0]["title"] == "Electricity"
    assert exps_after["items"][0]["shares"]["rohan@test.edu"] == 500

    # Re-adding Rohan reactivates membership cleanly
    readd = client.post(
        f"/api/groups/{gid}/members",
        headers=auth_headers(aarav_tok),
        json={"name": "Rohan", "email": "rohan@test.edu"},
    )
    assert readd.status_code == 201
    assert client.get(f"/api/groups/{gid}", headers=auth_headers(rohan_tok)).status_code == 200


def test_forgot_and_reset_password_flow(client, app, monkeypatch):
    from datetime import timedelta

    from extensions import db
    from models import PasswordResetToken, utcnow
    from services.auth_utils import reset_rate_limits

    sent_emails = []

    def fake_send(to_email, to_name, reset_url):
        sent_emails.append({"to": to_email, "name": to_name, "url": reset_url})
        return True

    monkeypatch.setattr("routes.auth.send_password_reset_email", fake_send)

    register_and_login(client, "Aarav", "aarav@test.edu")

    # Identical response for unknown vs existing email
    unknown_res = client.post("/api/auth/forgot-password", json={"email": "nobody@test.edu"})
    known_res = client.post("/api/auth/forgot-password", json={"email": "aarav@test.edu"})
    assert unknown_res.status_code == 200
    assert known_res.status_code == 200
    assert unknown_res.get_json() == known_res.get_json()

    # Email only sent for existing user
    assert len(sent_emails) == 1
    assert sent_emails[0]["to"] == "aarav@test.edu"
    reset_url = sent_emails[0]["url"]
    assert "/#reset-password?token=" in reset_url
    raw_token = reset_url.split("token=")[1]

    # DB stores only the hash, not the raw token
    with app.app_context():
        row = PasswordResetToken.query.first()
        assert row is not None
        assert row.token_hash != raw_token
        assert len(row.token_hash) == 64

    # Expired token rejected
    with app.app_context():
        row = PasswordResetToken.query.first()
        row.expires_at = utcnow() - timedelta(minutes=1)
        db.session.commit()

    exp_res = client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "password": "newpassword123"},
    )
    assert exp_res.status_code == 400
    assert "expired" in exp_res.get_json()["error"]["message"].lower()

    # Issue a fresh token and reset successfully
    reset_rate_limits()
    fresh_res = client.post("/api/auth/forgot-password", json={"email": "aarav@test.edu"})
    assert fresh_res.status_code == 200
    fresh_token = sent_emails[-1]["url"].split("token=")[1]

    ok_res = client.post(
        "/api/auth/reset-password",
        json={"token": fresh_token, "password": "newpassword123"},
    )
    assert ok_res.status_code == 200

    # Single-use enforcement: reusing token fails
    reuse_res = client.post(
        "/api/auth/reset-password",
        json={"token": fresh_token, "password": "anotherpassword"},
    )
    assert reuse_res.status_code == 400

    # Old password fails, new password works
    old_login = client.post(
        "/api/auth/login",
        json={"email": "aarav@test.edu", "password": "Password123!"},
    )
    assert old_login.status_code == 401
    new_login = client.post(
        "/api/auth/login",
        json={"email": "aarav@test.edu", "password": "newpassword123"},
    )
    assert new_login.status_code == 200


def test_forgot_password_rate_limiting(client, monkeypatch):
    monkeypatch.setattr("routes.auth.send_password_reset_email", lambda *a, **k: True)
    for _ in range(3):
        res = client.post("/api/auth/forgot-password", json={"email": "any@test.edu"})
        assert res.status_code == 200
    blocked = client.post("/api/auth/forgot-password", json={"email": "any@test.edu"})
    assert blocked.status_code == 429
