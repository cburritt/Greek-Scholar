# house isolation: nobody can reach another house's data, and the admin only with X-House-Id

from datetime import timedelta

import clock
from conftest import (
    acting,
    add_course,
    count,
    login,
    make_house,
    make_user,
    register,
    submit,
    weeks_oldest_first,
)
from models import FlagRule, GradeScale, House


def make_term(client, auth):
    start = clock.house_today() - timedelta(days=21)
    res = client.post(
        "/terms",
        json={
            "name": "Term",
            "start_date": start.isoformat(),
            "end_date": (clock.house_today() + timedelta(days=60)).isoformat(),
            "due_weekday": (start.weekday() + 6) % 7,
            "due_time": "23:59",
        },
        headers=auth,
    )
    assert res.status_code == 200, res.text
    return res.json()


def setup_house_b(client):
    # a second house with a chair, a member with a low grade, a note, a mute and a screenshot
    house_id, code = make_house("House B")
    make_user("chairb@test.com", name="Chair B", house_id=house_id, is_chair=True)
    chair_b = login(client, "chairb@test.com")
    make_term(client, chair_b)
    uid, member = register(client, "Bea", "bea@test.com", code=code)
    course = add_course(client, member, "MATH 221")
    week = weeks_oldest_first(client, member)[-1]["id"]
    assert submit(client, member, week, {course: 50}).status_code == 200

    note = client.post(f"/members/{uid}/notes", json={"text": "private"}, headers=chair_b).json()
    mute = client.post(f"/members/{uid}/weeks/{week}/mutes", json={"kind": "gpa_below", "reason": "x"}, headers=chair_b).json()
    shot = client.get(f"/members/{uid}/history", headers=chair_b).json()["weeks"][-1]["screenshot_id"]
    return {
        "house_id": house_id,
        "code": code,
        "chair": chair_b,
        "uid": uid,
        "member": member,
        "course": course,
        "week": week,
        "note": note["id"],
        "mute": mute["id"],
        "shot": shot,
    }


def test_chair_gets_not_found_for_another_house(client, chair, term):
    b = setup_house_b(client)
    uid, week, course = b["uid"], b["week"], b["course"]

    attempts = [
        ("GET", f"/members/{uid}/history", None),
        ("GET", f"/members/{uid}/notes", None),
        ("POST", f"/members/{uid}/notes", {"text": "hi"}),
        ("GET", f"/members/{uid}/log", None),
        ("PATCH", f"/members/{uid}", {"name": "x"}),
        ("POST", f"/members/{uid}/deactivate", {"reason": "x"}),
        ("POST", f"/members/{uid}/weeks/{week}/mutes", {"kind": "class_below", "course_id": course, "reason": "x"}),
        ("PUT", f"/members/{uid}/weeks/{week}/grades/{course}", {"percent": 99, "reason": "x"}),
        ("DELETE", f"/mutes/{b['mute']}", None),
        ("PUT", f"/notes/{b['note']}", {"text": "changed"}),
        ("DELETE", f"/notes/{b['note']}", None),
        ("DELETE", f"/members/{uid}", {"confirm_name": "Bea", "reason": "x"}),
        ("GET", f"/screenshots/{b['shot']}", None),
    ]
    for method, path, body in attempts:
        res = client.request(method, path, json=body, headers=chair)
        assert res.status_code == 404, (method, path, res.status_code)

    # a note can't be tied to another house's week either
    mine, _ = register(client, "Alex", "alex@test.com")
    res = client.post(f"/members/{mine}/notes", json={"text": "x", "week_id": week}, headers=chair)
    assert res.status_code == 404

    # nothing in house b changed, and the members table only has house a
    history = client.get(f"/members/{uid}/history", headers=b["chair"]).json()
    assert history["user"]["name"] == "Bea"
    assert history["weeks"][-1]["classes"][0]["percent"] == 50
    assert len(client.get(f"/members/{uid}/notes", headers=b["chair"]).json()) == 1
    assert {r["name"] for r in client.get("/members", headers=chair).json()} == {"Chair", "Alex"}


def test_member_cannot_see_another_houses_weeks_or_terms(client, chair, term):
    b = setup_house_b(client)
    _, alex = register(client, "Alex", "alex@test.com")
    house_a_weeks = {w["id"] for w in client.get("/weeks", headers=alex).json()}
    house_b_weeks = {w["id"] for w in client.get("/weeks", headers=b["member"]).json()}
    assert house_a_weeks and house_b_weeks and not (house_a_weeks & house_b_weeks)
    assert client.get("/terms/current", headers=b["member"]).json()["name"] == "Term"
    assert client.get("/terms/current", headers=alex).json()["name"] == "Test Term"

    # a house a week can't be used from house b
    a_week = max(house_a_weeks)
    assert client.get(f"/weeks/{a_week}/courses", headers=b["member"]).status_code == 404
    assert submit(client, b["member"], a_week, {b["course"]: 90}).status_code == 404

    # members can't read the other house's screenshots
    assert client.get(f"/screenshots/{b['shot']}", headers=alex).status_code == 404


def test_admin_works_in_a_house_only_with_the_header(client, chair, term, admin, house):
    b = setup_house_b(client)
    register(client, "Alex", "alex@test.com")

    assert client.get("/members", headers=admin).status_code == 400
    assert client.get("/members", headers=acting(admin, 99999)).status_code == 400
    assert client.get("/members", headers=acting(admin, "abc")).status_code == 400
    assert {r["name"] for r in client.get("/members", headers=acting(admin, house[0])).json()} == {"Chair", "Alex"}
    assert [r["name"] for r in client.get("/members", headers=acting(admin, b["house_id"])).json()] == ["Bea", "Chair B"]

    # ids from house b are not found while working in house a
    assert client.get(f"/members/{b['uid']}/history", headers=acting(admin, house[0])).status_code == 404
    assert client.get(f"/members/{b['uid']}/history", headers=acting(admin, b["house_id"])).status_code == 200
    # the admin can open any screenshot
    assert client.get(f"/screenshots/{b['shot']}", headers=admin).status_code == 200

    # a chair can't switch houses with the header
    rows = client.get("/members", headers=acting(chair, b["house_id"])).json()
    assert {r["name"] for r in rows} == {"Chair", "Alex"}


def test_each_house_has_its_own_settings(client, chair, term):
    b = setup_house_b(client)
    assert count(GradeScale, GradeScale.house_id == b["house_id"]) == 5
    assert count(FlagRule, FlagRule.house_id == b["house_id"]) == 7
    assert count(House) == 2

    client.put("/settings/flags", json=[{"kind": "gpa_below", "threshold": 3.5, "enabled": True}], headers=chair)
    scale = [{"letter": "P", "min_percent": 50, "points": 4}, {"letter": "F", "min_percent": 0, "points": 0}]
    assert client.put("/settings/grade-scale", json=scale, headers=chair).status_code == 200

    rules_b = {r["kind"]: r for r in client.get("/settings/flags", headers=b["chair"]).json()}
    assert rules_b["gpa_below"]["threshold"] == 2.5
    assert [r["letter"] for r in client.get("/settings/grade-scale", headers=b["member"]).json()] == ["A", "B", "C", "D", "F"]
    assert [r["letter"] for r in client.get("/settings/grade-scale", headers=chair).json()] == ["P", "F"]


def test_deactivated_house_locks_everyone_out(client, chair, term):
    from sqlmodel import Session

    from database import engine

    _, alex = register(client, "Alex", "alex@test.com")
    with Session(engine) as s:
        house = s.get(House, 1)
        house.active = False
        s.add(house)
        s.commit()
    assert client.get("/me", headers=alex).status_code == 401
    assert client.get("/members", headers=chair).status_code == 401
    res = client.post("/login", data={"username": "alex@test.com", "password": "password123"})
    assert res.status_code == 403
