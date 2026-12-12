import io
import json
import os
import shutil
import sys
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pytest

# point the app at a throwaway database and key before it is imported
TEST_DIR = tempfile.mkdtemp(prefix="greek-scholar-tests-")
os.environ["GS_DB_PATH"] = str(Path(TEST_DIR) / "test.db")
os.environ["GS_UPLOAD_DIR"] = str(Path(TEST_DIR) / "uploads")
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-hs256"
# dev mode turns on /docs, the test that needs it off unsets it
os.environ["GS_DEV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, SQLModel, select  # noqa: E402

import clock  # noqa: E402
from auth import hash_password  # noqa: E402
from database import create_db, create_house, engine  # noqa: E402
from main import app  # noqa: E402
from models import House, RosterEntry, User  # noqa: E402
from roster import match_name  # noqa: E402

PASSWORD = "password123"


@pytest.fixture
def client():
    # fresh database and empty uploads folder for every test
    shutil.rmtree(os.environ["GS_UPLOAD_DIR"], ignore_errors=True)
    SQLModel.metadata.drop_all(engine)
    create_db()
    with TestClient(app) as c:
        yield c


@pytest.fixture
def travel(monkeypatch):
    # travel(house_time) makes the app's clock read that chapter time, travel() goes back to the real clock
    real = clock.utc_now

    def go(house_time=None):
        if house_time is None:
            monkeypatch.setattr(clock, "utc_now", real)
            return
        instant = house_time.replace(tzinfo=clock.HOUSE_ZONE).astimezone(timezone.utc)
        monkeypatch.setattr(clock, "utc_now", lambda: instant)

    return go


def make_house(name="Test House"):
    # a house with its defaults and a join code, returns (id, join code)
    with Session(engine) as s:
        house = create_house(s, name, "Test U")
        s.commit()
        return house.id, house.join_code


def make_user(email, name="Someone", house_id=None, role="member", is_chair=False, status="active", **extra):
    with Session(engine) as s:
        user = User(
            name=name,
            email=email,
            password_hash=hash_password(PASSWORD),
            role=role,
            house_id=house_id,
            is_chair=is_chair,
            status=status,
            **extra,
        )
        s.add(user)
        s.commit()
        return user.id


@pytest.fixture
def house(client):
    return make_house()


@pytest.fixture
def chair(client, house):
    # the chair is a member of the house with chair permission, created now so old weeks don't count for them
    make_user("chair@test.com", name="Chair", house_id=house[0], is_chair=True)
    return login(client, "chair@test.com")


@pytest.fixture
def admin(client):
    make_user("admin@test.com", name="Admin", role="admin")
    return login(client, "admin@test.com")


def acting(auth, house_id):
    # the admin working in one house
    return {**auth, "X-House-Id": str(house_id)}


@pytest.fixture
def term(client, chair):
    # started three weeks ago, due the day before each new week starts
    start = clock.house_today() - timedelta(days=21)
    res = client.post(
        "/terms",
        json={
            "name": "Test Term",
            "start_date": start.isoformat(),
            "end_date": (clock.house_today() + timedelta(days=60)).isoformat(),
            "due_weekday": (start.weekday() + 6) % 7,
            "due_time": "23:59",
        },
        headers=chair,
    )
    assert res.status_code == 200, res.text
    return res.json()


def headers(token):
    return {"Authorization": "Bearer " + token}


def login(client, email, password=PASSWORD):
    res = client.post("/login", data={"username": email, "password": password})
    assert res.status_code == 200, res.text
    return headers(res.json()["access_token"])


def first_house():
    # tests that only need someone to sign up get a house made for them
    with Session(engine) as s:
        house = s.exec(select(House).order_by(House.id)).first()
        if house is not None:
            return house.id, house.join_code
    return make_house()


def add_roster(house_id, name, email=None, pledge_class=""):
    with Session(engine) as s:
        entry = RosterEntry(house_id=house_id, name=name, match_name=match_name(name), email=email, pledge_class=pledge_class)
        s.add(entry)
        s.commit()
        return entry.id


def register(client, name, email, pledge_class="Fall 2025", backdate=True, code=None, on_roster=True):
    # signs up with a join code, on_roster puts them on the roster first so they come out active
    house_id, join_code = first_house()
    if code is not None:
        with Session(engine) as s:
            house_id = s.exec(select(House).where(House.join_code == code)).first().id
        join_code = code
    if on_roster:
        add_roster(house_id, name, email.lower())
    res = client.post(
        "/register",
        json={"join_code": join_code, "name": name, "email": email, "password": PASSWORD, "pledge_class": pledge_class},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    if backdate:
        # pretend they joined before the term so old weeks count
        with Session(engine) as s:
            user = s.get(User, body["user"]["id"])
            user.created_at = clock.house_now() - timedelta(days=60)
            s.add(user)
            s.commit()
    return body["user"]["id"], headers(body["access_token"])


def weeks_oldest_first(client, auth):
    res = client.get("/weeks", headers=auth)
    assert res.status_code == 200, res.text
    return list(reversed(res.json()))


def during(week):
    # noon on the first day of a week from /weeks, before its deadline
    return datetime.combine(date.fromisoformat(week["start_date"]), time(12))


def add_course(client, auth, code, credits=3):
    res = client.post("/courses", json={"code": code, "credits": credits}, headers=auth)
    assert res.status_code == 200, res.text
    return res.json()["id"]


def make_image(fmt="PNG", size=(200, 100), color="white", exif=None):
    # a small real image made on the fly
    from PIL import Image

    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    if exif is not None:
        img.save(out, format=fmt, exif=exif)
    else:
        img.save(out, format=fmt)
    return out.getvalue()


def submit(client, auth, week_id, grades, image="png", filename="shot.png", content_type="image/png"):
    # grades and the screenshot go together as a form, image=None leaves the screenshot out
    files = None
    if image == "png":
        image = make_image()
    if image is not None:
        files = {"screenshot": (filename, image, content_type)}
    return client.post(
        "/submissions",
        data={"week_id": str(week_id), "grades": json.dumps([{"course_id": c, "percent": p} for c, p in grades.items()])},
        files=files,
        headers=auth,
    )


def upload_files():
    folder = Path(os.environ["GS_UPLOAD_DIR"])
    if not folder.exists():
        return []
    return sorted(p.name for p in folder.iterdir())


def user_exists(user_id):
    with Session(engine) as s:
        return s.get(User, user_id) is not None


def count(model, *where):
    with Session(engine) as s:
        return len(s.exec(select(model).where(*where)).all())
