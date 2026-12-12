# the site admin's pages: houses, users and house delete

from conftest import (
    PASSWORD,
    acting,
    add_course,
    count,
    login,
    make_house,
    make_user,
    register,
    submit,
    upload_files,
    weeks_oldest_first,
)
from models import AuditLog, ClassGrade, Course, FlagRule, GradeScale, House, RosterEntry, Submission, Term, User, Week


def new_house(client, admin, name="Delta House", email="newchair@test.com"):
    res = client.post(
        "/admin/houses",
        json={"name": name, "school": "State U", "chair_name": "Nina Chair", "chair_email": email},
        headers=admin,
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_admin_routes_refuse_members_and_chairs(client, chair, admin, house):
    _, member = register(client, "Alex", "alex@test.com")
    paths = [
        ("GET", "/admin/houses", None),
        ("POST", "/admin/houses", {"name": "X", "chair_name": "Y", "chair_email": "y@test.com"}),
        ("GET", f"/admin/houses/{house[0]}", None),
        ("PATCH", f"/admin/houses/{house[0]}", {"name": "X"}),
        ("DELETE", f"/admin/houses/{house[0]}", {"confirm_name": "Test House"}),
        ("POST", f"/admin/houses/{house[0]}/deactivate", None),
        ("POST", f"/admin/houses/{house[0]}/join-code", None),
        ("POST", f"/admin/houses/{house[0]}/chair", {"user_id": 1}),
        ("GET", "/admin/users", None),
        ("GET", "/admin/users/1", None),
        ("PATCH", "/admin/users/1", {"name": "X"}),
        ("POST", "/admin/users/1/temp-password", None),
    ]
    for auth in (member, chair):
        for method, path, body in paths:
            res = client.request(method, path, json=body, headers=auth)
            assert res.status_code == 403, (method, path, res.status_code)
    assert count(House) == 1


def test_create_house_with_its_chair(client, admin):
    created = new_house(client, admin)
    house_id = created["house"]["id"]
    temp = created["temp_password"]
    assert created["chair"]["is_chair"] is True and created["chair"]["must_change_password"] is True
    assert created["house"]["chair_name"] == "Nina Chair"

    # defaults and a join code shown with a dash
    assert count(GradeScale, GradeScale.house_id == house_id) == 5
    assert count(FlagRule, FlagRule.house_id == house_id) == 7
    code = created["house"]["join_code"]
    assert len(code) == 9 and code[4] == "-"
    for letter in "0O1IL":
        assert letter not in code.replace("-", "")

    # a second house gets a different code
    other = new_house(client, admin, "Gamma House", "other@test.com")
    assert other["house"]["join_code"] != code

    # the same chair email can't be used twice
    dup = client.post("/admin/houses", json={"name": "Z", "chair_name": "Z", "chair_email": "NewChair@test.com"}, headers=admin)
    assert dup.status_code == 400

    # the chair logs in with the temp password and has to pick a new one
    chair = login(client, "newchair@test.com", temp)
    assert client.get("/members", headers=chair).json()["code"] == "must_change_password"
    res = client.post("/change-password", json={"current_password": temp, "new_password": "nina-password"}, headers=chair)
    chair = {"Authorization": "Bearer " + res.json()["access_token"]}
    assert client.get("/members", headers=chair).status_code == 200
    assert client.get("/settings/flags", headers=chair).status_code == 200

    assert count(AuditLog, AuditLog.action == "create_house") == 2


def test_house_list_and_detail(client, chair, admin, house):
    register(client, "Alex", "alex@test.com")
    register(client, "Pat", "pat@test.com", on_roster=False)
    rows = client.get("/admin/houses", headers=admin).json()
    assert len(rows) == 1
    row = rows[0]
    assert (row["chair_name"], row["member_count"], row["pending_count"]) == ("Chair", 2, 1)

    detail = client.get(f"/admin/houses/{house[0]}", headers=admin).json()
    assert {m["name"]: m["status"] for m in detail["members"]} == {"Alex": "active", "Chair": "active", "Pat": "pending"}
    assert client.get("/admin/houses/99999", headers=admin).status_code == 404


def test_edit_deactivate_and_join_code(client, chair, admin, house):
    house_id, old_code = house
    res = client.patch(f"/admin/houses/{house_id}", json={"name": "Renamed", "join_enabled": False}, headers=admin)
    assert res.json()["name"] == "Renamed" and res.json()["join_enabled"] is False
    assert client.get("/join/" + old_code).status_code == 404

    res = client.post(f"/admin/houses/{house_id}/join-code", headers=admin)
    assert res.json()["join_code"].replace("-", "") != old_code

    assert client.post(f"/admin/houses/{house_id}/deactivate", headers=admin).status_code == 200
    assert client.get("/me", headers=chair).status_code == 401
    assert client.post("/login", data={"username": "chair@test.com", "password": PASSWORD}).status_code == 403
    assert client.post(f"/admin/houses/{house_id}/deactivate", headers=admin).status_code == 400
    # the admin can still look inside
    assert client.get("/members", headers=acting(admin, house_id)).status_code == 200

    assert client.post(f"/admin/houses/{house_id}/reactivate", headers=admin).status_code == 200
    assert client.post("/login", data={"username": "chair@test.com", "password": PASSWORD}).status_code == 200


def test_permanent_house_delete(client, chair, term, admin, house):
    uid, member = register(client, "Alex", "alex@test.com")
    course = add_course(client, member, "CIS 501")
    week = weeks_oldest_first(client, member)[-1]["id"]
    submit(client, member, week, {course: 60})
    client.post(f"/members/{uid}/notes", json={"text": "note"}, headers=chair)
    client.put(f"/members/{uid}/weeks/{week}/grades/{course}", json={"percent": 70, "reason": "x"}, headers=chair)
    assert len(upload_files()) == 1

    # a second house that must be untouched
    other_id, other_code = make_house("Other House")
    make_user("otherchair@test.com", name="Other Chair", house_id=other_id, is_chair=True)
    keep_id, _ = register(client, "Keep", "keep@test.com", code=other_code)

    bad = client.request("DELETE", f"/admin/houses/{house[0]}", json={"confirm_name": "test house"}, headers=admin)
    assert bad.status_code == 400
    res = client.request("DELETE", f"/admin/houses/{house[0]}", json={"confirm_name": "Test House"}, headers=admin)
    assert res.status_code == 200, res.text

    assert count(House) == 1
    assert count(User, User.house_id == house[0]) == 0
    assert count(Term, Term.house_id == house[0]) == 0
    assert count(Week) == 0
    assert count(Course) == 0 and count(Submission) == 0 and count(ClassGrade) == 0
    assert count(RosterEntry, RosterEntry.house_id == house[0]) == 0
    assert count(GradeScale, GradeScale.house_id == house[0]) == 0
    assert upload_files() == []
    assert client.post("/login", data={"username": "alex@test.com", "password": PASSWORD}).status_code == 401

    assert count(User, User.id == keep_id) == 1
    assert count(GradeScale, GradeScale.house_id == other_id) == 5
    assert count(AuditLog, AuditLog.action == "delete_house") == 1


def test_users_search_and_edit(client, chair, admin, house):
    uid, member = register(client, "Alex Carter", "alex@test.com")
    register(client, "Pat", "pat@test.com", on_roster=False)
    other_id, other_code = make_house("Other House")
    register(client, "Bea", "bea@test.com", code=other_code)

    def names(**params):
        return [u["name"] for u in client.get("/admin/users", params=params, headers=admin).json()]

    assert names(q="carter") == ["Alex Carter"]
    assert names(q="BEA@") == ["Bea"]
    assert names(house_id=other_id) == ["Bea"]
    assert names(role="chair") == ["Chair"]
    assert names(role="admin") == ["Admin"]
    assert names(status="pending") == ["Pat"]

    detail = client.get(f"/admin/users/{uid}", headers=admin).json()
    assert detail["house_name"] == "Test House" and detail["last_login_at"] is not None

    res = client.patch(f"/admin/users/{uid}", json={"name": "Alex C", "email": "Alex2@test.com", "pledge_class": "Fall 2024"}, headers=admin)
    assert res.status_code == 200
    assert (res.json()["name"], res.json()["email"]) == ("Alex C", "alex2@test.com")
    assert client.patch(f"/admin/users/{uid}", json={"email": "chair@test.com"}, headers=admin).status_code == 400
    assert client.patch(f"/admin/users/{uid}", json={"status": "inactive"}, headers=admin).json()["status"] == "inactive"
    assert client.get("/me", headers=member).status_code == 401
    # moving houses isn't offered
    client.patch(f"/admin/users/{uid}", json={"house_id": other_id}, headers=admin)
    assert client.get(f"/admin/users/{uid}", headers=admin).json()["house_id"] == house[0]
    # every admin edit is logged, the status change under its own name
    assert count(AuditLog, AuditLog.action == "edit_member", AuditLog.target_user_id == uid) == 3
    assert count(AuditLog, AuditLog.action == "deactivate", AuditLog.target_user_id == uid) == 1


def test_admin_change_chair_works_without_a_chair(client, admin):
    house_id, code = make_house()
    uid, _ = register(client, "Alex", "alex@test.com", code=code)
    pending_id, _ = register(client, "Pat", "pat@test.com", code=code, on_roster=False)
    assert client.post(f"/admin/houses/{house_id}/chair", json={"user_id": pending_id}, headers=admin).status_code == 400
    res = client.post(f"/admin/houses/{house_id}/chair", json={"user_id": uid}, headers=admin)
    assert res.status_code == 200 and res.json()["chair_name"] == "Alex"
    assert client.post(f"/admin/houses/{house_id}/chair", json={"user_id": 99999}, headers=admin).status_code == 404


def test_view_as_is_read_only_and_logged(client, chair, term, admin, house):
    uid, member = register(client, "Alex", "alex@test.com")
    course = add_course(client, member, "CIS 501")
    week = weeks_oldest_first(client, member)[-1]["id"]

    # only the admin can make one
    assert client.post(f"/admin/view-as/{uid}", headers=member).status_code == 403
    res = client.post(f"/admin/view-as/{uid}", headers=admin)
    assert res.status_code == 200, res.text
    assert res.json()["user"]["name"] == "Alex"
    viewing = {"Authorization": "Bearer " + res.json()["access_token"]}
    assert count(AuditLog, AuditLog.action == "view_as", AuditLog.target_user_id == uid) == 1

    # it sees what the member sees
    assert client.get("/me", headers=viewing).json()["id"] == uid
    assert client.get("/courses", headers=viewing).status_code == 200
    assert client.get("/submissions/me", headers=viewing).status_code == 200

    # and every write is refused, whatever the route
    writes = [
        ("POST", "/courses", {"code": "MATH 220", "credits": 3}),
        ("POST", "/change-password", {"current_password": PASSWORD, "new_password": "something-new-1"}),
        ("PUT", f"/members/{uid}/weeks/{week}/grades/{course}", {"percent": 90, "reason": "x"}),
        ("PATCH", f"/courses/{course}", {"credits": 4}),
        ("DELETE", f"/courses/{course}", None),
    ]
    for method, path, body in writes:
        res = client.request(method, path, json=body, headers=viewing)
        assert res.status_code == 403, (path, res.status_code)
        assert res.json()["code"] == "read_only"
    assert count(Course, Course.user_id == uid) == 1

    # viewing a chair can open the chair pages but still change nothing
    chair_uid = client.get("/me", headers=chair).json()["id"]
    as_chair = {"Authorization": "Bearer " + client.post(f"/admin/view-as/{chair_uid}", headers=admin).json()["access_token"]}
    assert client.get("/members", headers=as_chair).status_code == 200
    assert client.post(f"/members/{uid}/notes", json={"text": "x"}, headers=as_chair).status_code == 403


def test_view_as_only_for_house_members(client, chair, admin, house):
    admin_id = client.get("/me", headers=admin).json()["id"]
    assert client.post(f"/admin/view-as/{admin_id}", headers=admin).status_code == 400
    uid, _ = register(client, "Riley", "riley@test.com")
    client.post(f"/members/{uid}/deactivate", json={"reason": "left"}, headers=chair)
    assert client.post(f"/admin/view-as/{uid}", headers=admin).status_code == 400
    assert client.post("/admin/view-as/99999", headers=admin).status_code == 404


def test_status_changes_use_the_right_log_names(client, chair, admin, house):
    alex, _ = register(client, "Alex", "alex@test.com")
    pat, _ = register(client, "Pat", "pat@test.com", on_roster=False)

    def edit(uid, status):
        res = client.patch(f"/admin/users/{uid}", json={"status": status}, headers=admin)
        assert res.status_code == 200, res.text

    edit(alex, "inactive")
    edit(alex, "active")
    edit(pat, "active")
    assert count(AuditLog, AuditLog.action == "deactivate", AuditLog.target_user_id == alex) == 1
    assert count(AuditLog, AuditLog.action == "reactivate", AuditLog.target_user_id == alex) == 1
    assert count(AuditLog, AuditLog.action == "approve_member", AuditLog.target_user_id == pat) == 1
    # status changes are no longer logged as an edit of the status field
    assert count(AuditLog, AuditLog.action == "edit_member", AuditLog.detail == "status") == 0
