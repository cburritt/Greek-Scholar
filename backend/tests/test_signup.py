# join codes, sign-up, roster matching, pending approval and the roster page

from sqlmodel import Session

from conftest import (
    PASSWORD,
    add_roster,
    count,
    during,
    headers,
    login,
    make_house,
    make_user,
    register,
    user_exists,
    weeks_oldest_first,
)
from database import engine
from models import House, RosterEntry, User
from roster import find_roster_match, match_name, parse_roster


def sign_up(client, code, name, email, pledge_class="Fall 2025"):
    return client.post(
        "/register",
        json={"join_code": code, "name": name, "email": email, "password": PASSWORD, "pledge_class": pledge_class},
    )


def set_house(house_id, **fields):
    with Session(engine) as s:
        house = s.get(House, house_id)
        for key, value in fields.items():
            setattr(house, key, value)
        s.add(house)
        s.commit()


# join codes

def test_join_lookup(client, house):
    house_id, code = house
    res = client.get("/join/" + code)
    assert res.status_code == 200
    assert res.json() == {"house_name": "Test House", "school": "Test U"}
    # case and dashes don't matter
    assert client.get("/join/" + code[:4].lower() + "-" + code[4:].lower()).status_code == 200

    missing = client.get("/join/ZZZZ-ZZZZ")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "That code doesn't work. Check with your scholarship chair."

    set_house(house_id, join_enabled=False)
    assert client.get("/join/" + code).status_code == 404
    assert sign_up(client, code, "Alex", "alex@test.com").status_code == 404
    set_house(house_id, join_enabled=True, active=False)
    assert client.get("/join/" + code).status_code == 404
    assert sign_up(client, code, "Alex", "alex@test.com").status_code == 404
    assert count(User) == 0


def test_register_limit_stops_the_right_code_too(client, house):
    _, code = house
    statuses = [sign_up(client, "ZZZZ-ZZZZ", "Guess", "guess@test.com").status_code for _ in range(21)]
    assert statuses[:20] == [404] * 20
    assert statuses[20] == 429
    # once the limit is used up, the right code is refused as well
    res = sign_up(client, code, "Alex", "alex@test.com")
    assert res.status_code == 429
    assert count(User) == 0


# matching

def test_roster_email_match_comes_out_active(client, house):
    house_id, code = house
    entry = add_roster(house_id, "Alexander Carter", "alex@test.com", pledge_class="Spring 2025")
    res = sign_up(client, code, "Alex Carter", "ALEX@test.com", pledge_class="Fall 2024")
    user = res.json()["user"]
    assert (user["status"], user["pledge_class"], user["house_name"]) == ("active", "Spring 2025", "Test House")
    with Session(engine) as s:
        assert s.get(RosterEntry, entry).user_id == user["id"]


def test_single_name_match_comes_out_active(client, house):
    house_id, code = house
    add_roster(house_id, "Jordan O'Neil")
    res = sign_up(client, code, "  jordan   oneil ", "jordan@test.com")
    assert res.json()["user"]["status"] == "active"


def test_no_match_or_two_matches_is_pending(client, house):
    house_id, code = house
    add_roster(house_id, "Sam Rivera")
    add_roster(house_id, "Sam Rivera", "other-sam@test.com")
    assert sign_up(client, code, "Sam Rivera", "sam@test.com").json()["user"]["status"] == "pending"
    assert sign_up(client, code, "Nobody Listed", "nobody@test.com").json()["user"]["status"] == "pending"
    # a linked entry isn't matched twice
    add_roster(house_id, "Taylor Brooks", "taylor@test.com")
    assert sign_up(client, code, "Taylor Brooks", "taylor@test.com").json()["user"]["status"] == "active"
    assert sign_up(client, code, "Taylor Brooks", "taylor2@test.com").json()["user"]["status"] == "pending"


def test_name_alone_cannot_claim_an_entry_with_an_email(client, house):
    house_id, code = house
    entry = add_roster(house_id, "Jordan Lee", "jordan@ksu.edu")
    # someone with the join code types the listed name with their own email
    res = sign_up(client, code, "jordan  LEE", "attacker@evil.com")
    assert res.json()["user"]["status"] == "pending"
    with Session(engine) as s:
        assert s.get(RosterEntry, entry).user_id is None
    # the real jordan still gets in
    real = sign_up(client, code, "Jordan Lee", "jordan@ksu.edu").json()["user"]
    assert real["status"] == "active"
    with Session(engine) as s:
        assert s.get(RosterEntry, entry).user_id == real["id"]
    # an entry with no email still matches by name
    add_roster(house_id, "Casey Nguyen")
    assert sign_up(client, code, "casey nguyen", "casey@test.com").json()["user"]["status"] == "active"


def test_matching_order():
    entries = []

    class FakeSession:
        def exec(self, query):
            class Result:
                def all(self_inner):
                    return [e for e in entries if e.user_id is None]

            return Result()

    entries.append(RosterEntry(id=1, house_id=1, name="Pat Lee", match_name=match_name("Pat Lee"), email="pat@test.com"))
    entries.append(RosterEntry(id=2, house_id=1, name="Pat Lee", match_name=match_name("Pat Lee")))
    # email wins over two name matches
    assert find_roster_match(FakeSession(), 1, "Pat Lee", "PAT@test.com").id == 1
    assert find_roster_match(FakeSession(), 1, "Pat Lee", "else@test.com") is None


# pending

def test_pending_users_only_see_me(client, house):
    _, code = house
    token = headers(sign_up(client, code, "Pat", "pat@test.com").json()["access_token"])
    assert client.get("/me", headers=token).json()["status"] == "pending"
    for method, path, body in [
        ("GET", "/weeks", None),
        ("GET", "/terms/current", None),
        ("GET", "/courses", None),
        ("POST", "/courses", {"code": "X 1", "credits": 3}),
        ("GET", "/submissions/me", None),
        ("POST", "/change-password", {"current_password": PASSWORD, "new_password": "new-password"}),
    ]:
        res = client.request(method, path, json=body, headers=token)
        assert res.status_code == 403, (path, res.status_code)
        assert res.json()["code"] == "pending"
    # logging in again still works, it just lands on the waiting page
    assert client.post("/login", data={"username": "pat@test.com", "password": PASSWORD}).status_code == 200


def test_approve_and_reject(client, chair, term):
    house_id = 1
    pat_id, pat = register(client, "Pat", "pat@test.com", on_roster=False)
    sam_id, _ = register(client, "Sam", "sam@test.com", on_roster=False)
    entry = add_roster(house_id, "Patrick Quinn", pledge_class="Fall 2026")

    pending = client.get("/pending", headers=chair).json()
    assert [p["name"] for p in pending] == ["Pat", "Sam"]

    # pending people aren't in the members table
    assert {r["name"] for r in client.get("/members", headers=chair).json()} == {"Chair"}

    res = client.post(f"/pending/{pat_id}/approve", json={"roster_entry_id": entry}, headers=chair)
    assert res.status_code == 200 and res.json()["pledge_class"] == "Fall 2026"
    assert client.get("/me", headers=pat).json()["status"] == "active"
    assert client.get("/weeks", headers=pat).status_code == 200
    roster = client.get("/roster", headers=chair).json()
    assert roster["entries"][0]["status"] == "joined" and roster["entries"][0]["user_name"] == "Pat"
    # can't approve twice, and a used entry can't be picked again
    assert client.post(f"/pending/{pat_id}/approve", json={}, headers=chair).status_code == 404
    assert client.post(f"/pending/{sam_id}/approve", json={"roster_entry_id": entry}, headers=chair).status_code == 400

    assert client.post(f"/pending/{sam_id}/reject", headers=chair).status_code == 200
    assert not user_exists(sam_id)
    assert client.post("/login", data={"username": "sam@test.com", "password": PASSWORD}).status_code == 401
    actions = [r["action"] for r in client.get(f"/members/{pat_id}/log", headers=chair).json()]
    assert actions == ["approve_member"]


def test_approved_late_is_not_missing_for_weeks_while_waiting(client, chair, term, travel):
    # they sign up during week 1 and the chair approves them in week 3
    weeks = weeks_oldest_first(client, chair)
    travel(during(weeks[0]))
    pat_id, pat = register(client, "Pat", "pat@test.com", backdate=False, on_roster=False)
    travel(during(weeks[2]))
    assert client.post(f"/pending/{pat_id}/approve", json={}, headers=chair).status_code == 200
    travel()
    statuses = [w["status"] for w in weeks_oldest_first(client, pat)]
    assert statuses == ["not_member", "not_member", "missing", "open"]


def test_other_house_chair_cannot_touch_pending(client, chair, term):
    other_id, other_code = make_house("Other")
    make_user("chairb@test.com", name="Chair B", house_id=other_id, is_chair=True)
    chair_b = login(client, "chairb@test.com")
    pat_id, _ = register(client, "Pat", "pat@test.com", on_roster=False)
    entry = add_roster(1, "Somebody")
    assert client.get("/pending", headers=chair_b).json() == []
    assert client.post(f"/pending/{pat_id}/approve", json={}, headers=chair_b).status_code == 404
    assert client.post(f"/pending/{pat_id}/reject", headers=chair_b).status_code == 404
    assert client.request("DELETE", f"/roster/{entry}", headers=chair_b).status_code == 404
    assert user_exists(pat_id)


# roster parsing

def test_parse_plain_names_and_emails():
    rows = parse_roster("Alex Carter\n\n  Jordan Lee, JORDAN@test.com \nSam Rivera, sam@test.com, Fall 2025\n")
    assert [(r["name"], r["email"], r["pledge_class"], r["problem"]) for r in rows] == [
        ("Alex Carter", "", "", None),
        ("Jordan Lee", "jordan@test.com", "", None),
        ("Sam Rivera", "sam@test.com", "Fall 2025", None),
    ]


def test_parse_csv_with_header_in_any_order():
    text = 'Pledge Class,EMAIL,Name\nFall 2025,alex@test.com,Alex Carter\nSpring 2026,,"Lee, Jordan"\n'
    rows = parse_roster(text)
    assert [(r["name"], r["email"], r["pledge_class"]) for r in rows] == [
        ("Alex Carter", "alex@test.com", "Fall 2025"),
        ("Lee, Jordan", "", "Spring 2026"),
    ]


def test_parse_problems():
    existing = [RosterEntry(house_id=1, name="Old Name", match_name="old name", email="old@test.com")]
    text = "Alex Carter\nalex carter\n, nobody@test.com\nSam, not-an-email\nOld Name\nNew Person, old@test.com\nTaylor, t@test.com\nTay, T@test.com"
    problems = [r["problem"] for r in parse_roster(text, existing)]
    assert problems == [
        None,
        "Listed twice",
        "No name",
        "Email doesn't look right",
        "Already on the roster",
        "That email is already on the roster",
        None,
        "Email listed twice",
    ]


# roster page and join code

def test_roster_routes(client, chair, house):
    text = "Alex Carter, alex@test.com\nJordan Lee\nJordan Lee\nbad, nope"
    preview = client.post("/roster/preview", json={"text": text}, headers=chair).json()
    assert [r["problem"] for r in preview] == [None, None, "Listed twice", "Email doesn't look right"]
    assert count(RosterEntry) == 0

    res = client.post("/roster", json={"text": text}, headers=chair).json()
    assert res["added"] == 2
    assert (res["roster"]["joined"], res["roster"]["pending"], res["roster"]["not_started"]) == (0, 0, 2)

    uid, _ = register(client, "Alex Carter", "alex@test.com", on_roster=False)
    register(client, "Pat", "pat@test.com", on_roster=False)
    roster = client.get("/roster", headers=chair).json()
    assert (roster["joined"], roster["pending"], roster["not_started"]) == (1, 1, 1)

    # removing an entry leaves the person alone
    alex_entry = [e for e in roster["entries"] if e["name"] == "Alex Carter"][0]
    assert client.request("DELETE", f"/roster/{alex_entry['id']}", headers=chair).status_code == 200
    with Session(engine) as s:
        assert s.get(User, uid).status == "active"

    _, member = register(client, "Sam", "sam@test.com")
    assert client.get("/roster", headers=member).status_code == 403
    assert client.post("/roster", json={"text": "x"}, headers=member).status_code == 403


def test_house_join_code_for_the_chair(client, chair, house):
    _, member = register(client, "Alex", "alex@test.com")
    mine = client.get("/house", headers=member).json()
    assert mine["name"] == "Test House" and mine["join_code"] is None

    info = client.get("/house", headers=chair).json()
    assert info["join_code"].replace("-", "") == house[1] and info["join_enabled"] is True
    new = client.post("/house/join-code", headers=chair).json()
    assert new["join_code"].replace("-", "") != house[1]
    assert client.get("/join/" + house[1]).status_code == 404
    assert client.get("/join/" + new["join_code"]).status_code == 200

    off = client.post("/house/join-enabled", json={"enabled": False}, headers=chair).json()
    assert off["join_enabled"] is False
    assert client.get("/join/" + new["join_code"]).status_code == 404
    assert client.post("/house/join-code", headers=member).status_code == 403
    assert client.post("/house/join-enabled", json={"enabled": True}, headers=member).status_code == 403

