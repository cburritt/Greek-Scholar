import time
from datetime import datetime, timezone

import pytest

import clock
from conftest import add_course, register, submit, weeks_oldest_first


@pytest.fixture
def utc_server(monkeypatch):
    # make the process think it runs in utc, where the platform allows it (not on windows)
    monkeypatch.setenv("TZ", "UTC")
    if hasattr(time, "tzset"):
        time.tzset()
    yield
    monkeypatch.undo()
    if hasattr(time, "tzset"):
        time.tzset()


@pytest.fixture
def december_term(client, chair, travel):
    # starts monday dec 7, due sundays at 11:59pm chapter time
    travel(datetime(2026, 12, 7, 9, 0))
    res = client.post(
        "/terms",
        json={"name": "Winter", "start_date": "2026-12-07", "end_date": "2026-12-31", "due_weekday": 6, "due_time": "23:59"},
        headers=chair,
    )
    assert res.status_code == 200, res.text


def test_house_now_uses_the_chapter_zone(monkeypatch):
    # 2am utc on monday is still 8pm sunday in central (standard time)
    monkeypatch.setattr(clock, "utc_now", lambda: datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc))
    assert clock.house_now() == datetime(2026, 12, 13, 20, 0)
    assert clock.house_today().isoformat() == "2026-12-13"
    # daylight time is 5 hours behind
    monkeypatch.setattr(clock, "utc_now", lambda: datetime(2026, 7, 1, 4, 59, tzinfo=timezone.utc))
    assert clock.house_now() == datetime(2026, 6, 30, 23, 59)


def test_sunday_evening_submission_is_on_time_on_a_utc_server(client, chair, travel, utc_server, december_term):
    _, member = register(client, "Alex", "alex@test.com", backdate=False)
    course = add_course(client, member, "CIS 501")

    # sunday 8pm central, which is already monday in utc
    travel(datetime(2026, 12, 13, 20, 0))
    week1 = weeks_oldest_first(client, member)[-1]
    assert week1["number"] == 1
    res = submit(client, member, week1["id"], {course: 90})
    assert res.status_code == 200, res.text
    assert res.json()["late"] is False
    assert weeks_oldest_first(client, member)[0]["status"] == "on_time"
    assert client.get("/submissions/me", headers=member).json()["weeks"][0]["status"] == "on_time"


def test_missing_only_after_the_central_deadline(client, chair, travel, utc_server, december_term):
    register(client, "Sam", "sam@test.com", backdate=False)

    # 11:58pm central on the due day, the week is still open
    travel(datetime(2026, 12, 13, 23, 58))
    rows = client.get("/members", headers=chair).json()
    assert rows[0]["status"] == "open"

    # one minute past the deadline it is missing
    travel(datetime(2026, 12, 14, 0, 0, 30))
    week1 = weeks_oldest_first(client, chair)[0]["id"]
    rows = client.get(f"/members?week_id={week1}", headers=chair).json()
    assert rows[0]["status"] == "missing"
