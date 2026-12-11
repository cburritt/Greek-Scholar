# the chair is a member with chair permission

from conftest import acting, add_course, register, submit, weeks_oldest_first


def chair_id(client, chair):
    return client.get("/me", headers=chair).json()["id"]


def test_chair_submits_their_own_grades(client, chair, term):
    course = add_course(client, chair, "CIS 501")
    week = weeks_oldest_first(client, chair)[-1]["id"]
    assert submit(client, chair, week, {course: 88}).status_code == 200
    mine = client.get("/submissions/me", headers=chair).json()["weeks"][-1]
    assert mine["classes"][0]["percent"] == 88

    # and shows up in their own members table like anyone else
    rows = {r["name"]: r for r in client.get(f"/members?week_id={week}", headers=chair).json()}
    assert rows["Chair"]["is_chair"] is True
    assert rows["Chair"]["status"] == "on_time"


def test_chair_cannot_manage_themselves(client, chair, term, admin, house):
    me = chair_id(client, chair)
    course = add_course(client, chair, "CIS 501")
    week = weeks_oldest_first(client, chair)[-1]["id"]
    submit(client, chair, week, {course: 50})

    attempts = [
        ("PUT", f"/members/{me}/weeks/{week}/grades/{course}", {"percent": 95, "reason": "x"}),
        ("POST", f"/members/{me}/weeks/{week}/mutes", {"kind": "gpa_below", "reason": "x"}),
        ("POST", f"/members/{me}/notes", {"text": "about me"}),
        ("POST", f"/members/{me}/deactivate", {"reason": "x"}),
        ("DELETE", f"/members/{me}", {"confirm_name": "Chair", "reason": "x"}),
    ]
    for method, path, body in attempts:
        res = client.request(method, path, json=body, headers=chair)
        assert res.status_code == 400, (path, res.status_code)

    # editing their own name is fine
    assert client.patch(f"/members/{me}", json={"name": "Chair Person"}, headers=chair).status_code == 200

    # the admin can do what the chair can't
    as_admin = acting(admin, house[0])
    assert client.put(f"/members/{me}/weeks/{week}/grades/{course}", json={"percent": 95, "reason": "typo"}, headers=as_admin).status_code == 200
    note = client.post(f"/members/{me}/notes", json={"text": "about the chair"}, headers=as_admin)
    assert note.status_code == 200

    # the chair never sees notes about themselves, or the log rows that hold their text
    assert client.get(f"/members/{me}/notes", headers=chair).json() == []
    assert client.put(f"/notes/{note.json()['id']}", json={"text": "x"}, headers=chair).status_code == 404
    actions = [r["action"] for r in client.get(f"/members/{me}/log", headers=chair).json()]
    assert "add_note" not in actions and "correct_grade" in actions
    assert len(client.get(f"/members/{me}/notes", headers=as_admin).json()) == 1


def test_admin_can_mute_the_chairs_flag(client, chair, term, admin, house):
    me = chair_id(client, chair)
    course = add_course(client, chair, "CIS 501")
    week = weeks_oldest_first(client, chair)[-1]["id"]
    submit(client, chair, week, {course: 50})
    res = client.post(f"/members/{me}/weeks/{week}/mutes", json={"kind": "gpa_below", "reason": "x"}, headers=acting(admin, house[0]))
    assert res.status_code == 200
    assert client.delete(f"/mutes/{res.json()['id']}", headers=chair).status_code == 400


def test_former_chair_can_be_deleted_and_their_work_stays(client, chair, term, admin, house):
    # a chair's notes and corrections on other members survive the chair being deleted
    uid, member = register(client, "Alex", "alex@test.com")
    course = add_course(client, member, "CIS 501")
    week = weeks_oldest_first(client, member)[-1]["id"]
    submit(client, member, week, {course: 60})
    client.post(f"/members/{uid}/notes", json={"text": "kept"}, headers=chair)
    client.put(f"/members/{uid}/weeks/{week}/grades/{course}", json={"percent": 70, "reason": "typo"}, headers=chair)
    client.post(f"/members/{uid}/weeks/{week}/mutes", json={"kind": "gpa_below", "reason": "x"}, headers=chair)

    me = chair_id(client, chair)
    res = client.request("DELETE", f"/members/{me}", json={"confirm_name": "Chair", "reason": "left"}, headers=acting(admin, house[0]))
    assert res.status_code == 200, res.text

    as_admin = acting(admin, house[0])
    notes = client.get(f"/members/{uid}/notes", headers=as_admin).json()
    assert [(n["text"], n["author_name"]) for n in notes] == [("kept", "Deleted user")]
    log = client.get(f"/members/{uid}/log", headers=as_admin).json()
    assert {r["actor_name"] for r in log if r["action"] == "correct_grade"} == {"Deleted user"}
    history = client.get(f"/members/{uid}/history", headers=as_admin).json()
    assert history["weeks"][-1]["classes"][0]["percent"] == 70


def test_chair_hands_off_to_a_member(client, chair, term, admin, house):
    uid, member = register(client, "Jordan", "jordan@test.com")
    me = chair_id(client, chair)

    # the chair can't hand the role to themselves
    assert client.post(f"/members/{me}/make-chair", headers=chair).status_code == 400

    res = client.post(f"/members/{uid}/make-chair", headers=chair)
    assert res.status_code == 200, res.text
    assert res.json()["is_chair"] is True

    # the new chair has access right away, the old chair loses it on their next request
    assert client.get("/members", headers=member).status_code == 200
    old = client.get("/members", headers=chair)
    assert old.status_code == 403
    assert old.json()["code"] == "not_chair"
    assert client.get("/me", headers=chair).json()["is_chair"] is False

    # one chair in the house, and one handoff row in the log
    rows = client.get("/members", headers=member).json()
    assert [r["name"] for r in rows if r["is_chair"]] == ["Jordan"]
    log = client.get(f"/members/{uid}/log", headers=acting(admin, house[0])).json()
    handoffs = [r for r in log if r["action"] == "handoff"]
    assert len(handoffs) == 1
    assert handoffs[0]["old_value"] == "Chair" and handoffs[0]["new_value"] == "Jordan"


def test_handoff_only_to_active_members_of_the_house(client, chair, term, admin, house):
    uid, member = register(client, "Riley", "riley@test.com")
    client.post(f"/members/{uid}/deactivate", json={"reason": "left"}, headers=chair)
    assert client.post(f"/members/{uid}/make-chair", headers=chair).status_code == 400

    # someone in another house is not found
    other = client.post("/admin/houses", json={"name": "Other House", "school": "KSU", "chair_name": "Dana", "chair_email": "dana@test.com"}, headers=admin)
    assert other.status_code == 200, other.text
    users = client.get("/admin/users?q=dana", headers=admin).json()
    assert client.post(f"/members/{users[0]['id']}/make-chair", headers=chair).status_code == 404

    # the admin can hand off from the chair dashboard too
    uid2, _ = register(client, "Sam", "sam@test.com")
    res = client.post(f"/members/{uid2}/make-chair", headers=acting(admin, house[0]))
    assert res.status_code == 200, res.text
    assert client.get("/members", headers=chair).status_code == 403
