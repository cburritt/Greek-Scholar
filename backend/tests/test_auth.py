from conftest import PASSWORD, acting, first_house, headers, login, register


def test_register_and_login(client):
    user_id, auth = register(client, "Alex Carter", "Alex@Test.com", backdate=False)
    me = client.get("/me", headers=auth).json()
    # emails are stored lowercase
    assert me["email"] == "alex@test.com"
    assert me["role"] == "member"
    login(client, "ALEX@test.com")


def test_register_rules(client):
    base = {"join_code": first_house()[1], "name": "A", "email": "a@test.com", "password": PASSWORD, "pledge_class": "Fall 2025"}
    assert client.post("/register", json={**base, "password": "short"}).status_code == 422
    # bcrypt can only use 72 bytes
    assert client.post("/register", json={**base, "password": "x" * 73}).status_code == 422
    assert client.post("/register", json={**base, "email": "not-an-email"}).status_code == 422
    assert client.post("/register", json={**base, "name": "   "}).status_code == 400
    assert client.post("/register", json=base).status_code == 200
    dup = client.post("/register", json={**base, "email": "A@TEST.COM"})
    assert dup.status_code == 400


def test_register_can_never_make_a_chair(client):
    res = client.post(
        "/register",
        json={
            "join_code": first_house()[1],
            "name": "Sneaky",
            "email": "s@test.com",
            "password": PASSWORD,
            "pledge_class": "",
            "role": "admin",
            "is_chair": True,
            "status": "active",
        },
    )
    assert res.status_code == 200
    user = res.json()["user"]
    assert (user["role"], user["is_chair"], user["status"]) == ("member", False, "pending")


def test_bad_logins_look_the_same(client):
    register(client, "Alex", "alex@test.com")
    wrong_password = client.post("/login", data={"username": "alex@test.com", "password": "nope-nope"})
    unknown_email = client.post("/login", data={"username": "nobody@test.com", "password": "nope-nope"})
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    # a huge password is a normal failure, not a crash
    too_long = client.post("/login", data={"username": "alex@test.com", "password": "x" * 500})
    assert too_long.status_code == 401


def test_tokens(client):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers=headers("garbage")).status_code == 401
    # a token signed with another key is rejected
    import jwt

    forged = jwt.encode({"sub": "1"}, "some-other-key-that-is-long-enough-for-hs256", algorithm="HS256")
    assert client.get("/me", headers=headers(forged)).status_code == 401


def test_roles(client, chair, term, admin, house):
    _, member = register(client, "Alex", "alex@test.com")
    chair_only = [
        ("get", "/members"),
        ("get", "/stats/weekly"),
        ("get", "/settings/flags"),
        ("get", "/pledge-classes"),
        ("get", "/members/1/log"),
        ("get", "/members/1/notes"),
        ("post", "/terms"),
        ("patch", "/members/2"),
    ]
    for method, path in chair_only:
        res = getattr(client, method)(path, headers=member)
        assert res.status_code in (403, 422), (path, res.status_code)
        if res.status_code == 422:
            # body checks can run first, but the route must still be chair only
            assert getattr(client, method)(path, headers=member, json={}).status_code in (403, 422)

    assert client.get("/members", headers=member).status_code == 403
    # the admin has no grades of their own
    as_admin = acting(admin, house[0])
    assert client.post("/courses", json={"code": "X 1", "credits": 3}, headers=as_admin).status_code == 403
    assert client.get("/submissions/me", headers=as_admin).status_code == 403


def test_tokens_must_expire(client):
    import jwt

    from auth import SECRET_KEY

    uid, auth = register(client, "Alex", "alex@test.com")
    # signed with the real key and otherwise valid, but no exp
    forever = jwt.encode({"sub": str(uid), "purpose": "access", "ver": 0}, SECRET_KEY, algorithm="HS256")
    assert client.get("/me", headers=headers(forever)).status_code == 401
    assert client.get("/me", headers=auth).status_code == 200


def test_api_docs_only_in_dev_mode(client, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from main import docs_settings

    # the tests run with GS_DEV=1, so the real app serves them
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200

    # without it, the same settings turn all three off
    monkeypatch.delenv("GS_DEV", raising=False)
    assert docs_settings() == {"docs_url": None, "redoc_url": None, "openapi_url": None}
    plain = TestClient(FastAPI(**docs_settings()))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert plain.get(path).status_code == 404
    monkeypatch.setenv("GS_DEV", "1")
    assert docs_settings() == {}
