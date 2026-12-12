# admin two-step login, rate limiting, temporary passwords and changing your password

from datetime import datetime, timedelta, timezone

import jwt
import pyotp
from sqlalchemy import delete
from sqlmodel import Session, select

import clock
from auth import SECRET_KEY, TEMP_WORDS, temp_password, verify_password
from conftest import PASSWORD, headers, login, make_user, register
from database import engine
from models import AuditLog, LoginAttempt, User


def admin_with_two_step():
    secret = pyotp.random_base32()
    uid = make_user("owner@test.com", name="Owner", role="admin", totp_secret=secret, totp_enabled=True)
    return uid, secret


def try_login(client, email, password=PASSWORD):
    return client.post("/login", data={"username": email, "password": password})


def test_password_alone_is_not_enough_for_the_admin(client):
    _, secret = admin_with_two_step()
    res = try_login(client, "owner@test.com")
    assert res.status_code == 200
    body = res.json()
    assert body["needs_code"] is True and body["access_token"] is None
    ticket = body["login_ticket"]

    # the ticket isn't a login token
    assert client.get("/me", headers=headers(ticket)).status_code == 401

    wrong = client.post("/login/code", json={"login_ticket": ticket, "code": "000000"})
    assert wrong.status_code == 401
    right = client.post("/login/code", json={"login_ticket": ticket, "code": pyotp.TOTP(secret).now()})
    assert right.status_code == 200, right.text
    token = right.json()["access_token"]
    assert client.get("/me", headers=headers(token)).json()["role"] == "admin"

    # admin tokens last 8 hours
    claims = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
    hours = (claims["exp"] - datetime.now(timezone.utc).timestamp()) / 3600
    assert 7.9 < hours <= 8

    # a normal login token can't stand in for a ticket
    assert client.post("/login/code", json={"login_ticket": token, "code": pyotp.TOTP(secret).now()}).status_code == 401


def test_admin_without_two_step_logs_in_with_the_password(client, monkeypatch):
    # for now an admin without two-step isn't refused, even outside dev mode
    make_user("plain@test.com", name="Plain Admin", role="admin")
    monkeypatch.delenv("GS_DEV", raising=False)
    res = try_login(client, "plain@test.com")
    assert res.status_code == 200
    assert res.json()["user"]["role"] == "admin"
    assert try_login(client, "plain@test.com", "wrong-pass").status_code == 401


def test_login_ticket_expires(client):
    uid, secret = admin_with_two_step()
    old = jwt.encode(
        {"sub": str(uid), "purpose": "totp", "exp": datetime.now(timezone.utc) - timedelta(seconds=1)},
        SECRET_KEY,
        algorithm="HS256",
    )
    res = client.post("/login/code", json={"login_ticket": old, "code": pyotp.TOTP(secret).now()})
    assert res.status_code == 401


def clear_lockouts():
    with Session(engine) as s:
        s.exec(delete(LoginAttempt))
        s.commit()


def code_step(client, ticket, code):
    return client.post("/login/code", json={"login_ticket": ticket, "code": code})


def test_a_ticket_and_a_code_only_work_once(client):
    _, secret = admin_with_two_step()
    code = pyotp.TOTP(secret).now()
    ticket = try_login(client, "owner@test.com").json()["login_ticket"]
    assert code_step(client, ticket, code).status_code == 200

    # the same ticket and code again
    again = code_step(client, ticket, code)
    assert again.status_code == 401
    assert "timed out" in again.json()["detail"]

    # a fresh ticket, but the code already logged in once
    fresh = try_login(client, "owner@test.com").json()["login_ticket"]
    reused = code_step(client, fresh, code)
    assert reused.status_code == 401
    assert reused.json()["detail"] == "That code isn't right. Check your authenticator app and try again."


def test_too_many_wrong_codes_close_the_ticket(client):
    _, secret = admin_with_two_step()
    ticket = try_login(client, "owner@test.com").json()["login_ticket"]
    # the ip + email lock is cleared each time, so only the ticket's own count is being tested
    details = []
    for _ in range(6):
        clear_lockouts()
        res = code_step(client, ticket, "000000")
        assert res.status_code == 401
        details.append(res.json()["detail"])
    assert details[:5] == ["That code isn't right. Check your authenticator app and try again."] * 5
    assert "timed out" in details[5]
    # the ticket is dead even with the right code
    clear_lockouts()
    assert code_step(client, ticket, pyotp.TOTP(secret).now()).status_code == 401
    # a new login still works
    fresh = try_login(client, "owner@test.com").json()["login_ticket"]
    assert code_step(client, fresh, pyotp.TOTP(secret).now()).status_code == 200


def test_member_tokens_last_a_day(client):
    register(client, "Alex", "alex@test.com")
    token = try_login(client, "alex@test.com").json()["access_token"]
    claims = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
    assert 23.9 < (claims["exp"] - datetime.now(timezone.utc).timestamp()) / 3600 <= 24


def test_lockout_after_five_and_it_looks_the_same_for_unknown_emails(client, travel):
    register(client, "Alex", "alex@test.com")
    known = [try_login(client, "alex@test.com", "wrong-pass") for _ in range(5)]
    unknown = [try_login(client, "nobody@test.com", "wrong-pass") for _ in range(5)]
    assert [r.status_code for r in known] == [401, 401, 401, 401, 429]
    assert [r.status_code for r in known] == [r.status_code for r in unknown]
    assert [r.json() for r in known] == [r.json() for r in unknown]
    assert known[0].json()["detail"] == "Wrong email or password"
    assert known[-1].json()["detail"] == "Too many tries, wait 15 minutes."

    # even the right password waits out the lock
    assert try_login(client, "alex@test.com").status_code == 429
    travel(clock.house_now() + timedelta(minutes=16))
    assert try_login(client, "alex@test.com").status_code == 200


def test_admin_lockout_looks_like_any_other_email(client):
    # the admin locks after the same number of tries as an unknown email, so the count doesn't give away the admin's email
    admin_with_two_step()
    admin = [try_login(client, "owner@test.com", "wrong-pass") for _ in range(6)]
    unknown = [try_login(client, "nobody@test.com", "wrong-pass") for _ in range(6)]
    assert [r.status_code for r in admin] == [401, 401, 401, 401, 429, 429]
    assert [r.status_code for r in admin] == [r.status_code for r in unknown]
    assert [r.json() for r in admin] == [r.json() for r in unknown]


def test_wrong_codes_count_toward_the_lockout(client):
    _, secret = admin_with_two_step()
    make_user("owner2@test.com", name="Owner 2", role="admin", totp_secret=secret, totp_enabled=True)
    ticket = try_login(client, "owner2@test.com").json()["login_ticket"]
    codes = [client.post("/login/code", json={"login_ticket": ticket, "code": "000000"}).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 401, 429]
    # the ticket is closed after 5 wrong codes, and a new password login waits out the lock
    assert client.post("/login/code", json={"login_ticket": ticket, "code": pyotp.TOTP(secret).now()}).status_code == 401
    assert try_login(client, "owner2@test.com").status_code == 429


def test_one_ip_cant_try_every_account(client):
    # four wrong tries each on many emails stays under the per-email limit, but the ip limit catches it
    statuses = []
    for n in range(31):
        statuses.append(try_login(client, "person" + str(n // 4) + "@test.com", "wrong-pass").status_code)
    assert statuses[:29] == [401] * 29
    assert statuses[29] == 429
    assert statuses[30] == 429
    # a real account from the same ip waits too, with the same message
    register(client, "Alex", "alex@test.com")
    res = try_login(client, "alex@test.com")
    assert res.status_code == 429
    assert res.json()["detail"] == "Too many tries, wait 15 minutes."


def test_a_good_login_resets_the_count(client):
    register(client, "Alex", "alex@test.com")
    for _ in range(4):
        try_login(client, "alex@test.com", "wrong-pass")
    assert try_login(client, "alex@test.com").status_code == 200
    statuses = [try_login(client, "alex@test.com", "wrong-pass").status_code for _ in range(4)]
    assert statuses == [401, 401, 401, 401]


def test_join_lookups_are_limited(client, house):
    statuses = [client.get("/join/AAAA-AAAA").status_code for _ in range(20)]
    assert set(statuses) == {404}
    assert client.get("/join/AAAA-AAAA").status_code == 429
    # the right code is refused too until the window passes
    assert client.get("/join/" + house[1]).status_code == 429


def test_temp_password(client, admin, house):
    uid, member = register(client, "Alex", "alex@test.com")
    _, _ = register(client, "Sam", "sam@test.com")
    sam = login(client, "sam@test.com")

    # only the admin can do this
    assert client.post(f"/admin/users/{uid}/temp-password", headers=member).status_code == 403
    assert client.post(f"/admin/users/{uid}/temp-password", headers=sam).status_code == 403

    res = client.post(f"/admin/users/{uid}/temp-password", headers=admin)
    assert res.status_code == 200, res.text
    temp = res.json()["temp_password"]
    assert res.json()["user"]["must_change_password"] is True
    assert len(temp.split("-")) == 4

    # only the hash is kept, and it isn't logged anywhere
    with Session(engine) as s:
        user = s.get(User, uid)
        assert user.password_hash != temp and verify_password(temp, user.password_hash)
        for row in s.exec(select(AuditLog)).all():
            assert temp not in (row.old_value or "") + (row.new_value or "") + row.detail + row.reason

    # the old password stops working, the temp one works but blocks everything else
    assert try_login(client, "alex@test.com").status_code == 401
    token = headers(try_login(client, "alex@test.com", temp).json()["access_token"])
    blocked = client.get("/weeks", headers=token)
    assert blocked.status_code == 403 and blocked.json()["code"] == "must_change_password"
    assert client.get("/courses", headers=token).status_code == 403
    assert client.get("/me", headers=token).status_code == 200

    # changing it clears the block
    bad = client.post("/change-password", json={"current_password": "nope-nope", "new_password": "brand-new-pass"}, headers=token)
    assert bad.status_code == 401
    short = client.post("/change-password", json={"current_password": temp, "new_password": "short"}, headers=token)
    assert short.status_code == 422
    same = client.post("/change-password", json={"current_password": temp, "new_password": temp}, headers=token)
    assert same.status_code == 400
    ok = client.post("/change-password", json={"current_password": temp, "new_password": "brand-new-pass"}, headers=token)
    assert ok.status_code == 200 and ok.json()["user"]["must_change_password"] is False
    token = headers(ok.json()["access_token"])
    assert client.get("/weeks", headers=token).status_code == 200
    assert try_login(client, "alex@test.com", "brand-new-pass").status_code == 200

    # the admin's own password is reset with the command line tool
    me = client.get("/me", headers=admin).json()["id"]
    assert client.post(f"/admin/users/{me}/temp-password", headers=admin).status_code == 400


def test_changing_the_password_ends_other_sessions(client, chair):
    other_tab = login(client, "chair@test.com")
    res = client.post("/change-password", json={"current_password": PASSWORD, "new_password": "another-pass"}, headers=chair)
    assert res.status_code == 200
    # the old tokens stop working, the one that came back works
    assert client.get("/me", headers=chair).status_code == 401
    assert client.get("/me", headers=other_tab).status_code == 401
    fresh = headers(res.json()["access_token"])
    assert client.get("/me", headers=fresh).json()["email"] == "chair@test.com"


def test_temp_password_ends_their_sessions(client, admin):
    register(client, "Alex", "alex@test.com")
    alex = login(client, "alex@test.com")
    uid = client.get("/me", headers=alex).json()["id"]
    assert client.post(f"/admin/users/{uid}/temp-password", headers=admin).status_code == 200
    assert client.get("/me", headers=alex).status_code == 401


def test_temp_password_shape():
    # three words and a two digit number
    for _ in range(50):
        parts = temp_password().split("-")
        assert len(parts) == 4
        assert all(word in TEMP_WORDS for word in parts[:3])
        assert parts[3].isdigit() and 10 <= int(parts[3]) <= 99


def test_anyone_can_change_their_password(client, chair):
    res = client.post("/change-password", json={"current_password": PASSWORD, "new_password": "another-pass"}, headers=chair)
    assert res.status_code == 200
    assert try_login(client, "chair@test.com", "another-pass").status_code == 200
