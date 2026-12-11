# admin two-step login, rate limiting, temporary passwords and changing your password

from datetime import datetime, timedelta, timezone

import jwt
import pyotp
from sqlmodel import Session, select

import clock
from auth import SECRET_KEY, verify_password
from conftest import PASSWORD, headers, login, make_user, register
from database import engine
from models import AuditLog, User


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


def test_login_ticket_expires(client):
    uid, secret = admin_with_two_step()
    old = jwt.encode(
        {"sub": str(uid), "purpose": "totp", "exp": datetime.now(timezone.utc) - timedelta(seconds=1)},
        SECRET_KEY,
        algorithm="HS256",
    )
    res = client.post("/login/code", json={"login_ticket": old, "code": pyotp.TOTP(secret).now()})
    assert res.status_code == 401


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


def test_admin_locks_after_three_and_wrong_codes_count(client):
    _, secret = admin_with_two_step()
    statuses = [try_login(client, "owner@test.com", "wrong-pass").status_code for _ in range(3)]
    assert statuses == [401, 401, 429]

    make_user("owner2@test.com", name="Owner 2", role="admin", totp_secret=secret, totp_enabled=True)
    ticket = try_login(client, "owner2@test.com").json()["login_ticket"]
    codes = [client.post("/login/code", json={"login_ticket": ticket, "code": "000000"}).status_code for _ in range(3)]
    assert codes == [401, 401, 429]
    # locked, so even the right code is refused
    assert client.post("/login/code", json={"login_ticket": ticket, "code": pyotp.TOTP(secret).now()}).status_code == 429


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
    assert len(temp.split("-")) == 3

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
    assert ok.status_code == 200 and ok.json()["must_change_password"] is False
    assert client.get("/weeks", headers=token).status_code == 200
    assert try_login(client, "alex@test.com", "brand-new-pass").status_code == 200

    # the admin's own password is reset with the command line tool
    me = client.get("/me", headers=admin).json()["id"]
    assert client.post(f"/admin/users/{me}/temp-password", headers=admin).status_code == 400


def test_anyone_can_change_their_password(client, chair):
    res = client.post("/change-password", json={"current_password": PASSWORD, "new_password": "another-pass"}, headers=chair)
    assert res.status_code == 200
    assert try_login(client, "chair@test.com", "another-pass").status_code == 200
