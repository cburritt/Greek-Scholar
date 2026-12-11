# sets up the database
# usage:
#   python seed.py            just the tables, then use python create_admin.py for real use
#   python seed.py --sample   a dev admin, two houses with members, classes and weekly grades, for local testing only

import io
import random
import sys
from datetime import date, datetime, time, timedelta

from PIL import Image, ImageDraw, ImageFont
from sqlmodel import Session, select

from audit import fmt_percent, log
from auth import hash_password
from clock import house_now
from database import create_db, create_house, engine, format_join_code
from models import (
    ClassGrade,
    Course,
    FlagMute,
    House,
    Note,
    RosterEntry,
    Screenshot,
    Submission,
    Term,
    User,
    Week,
)
from roster import match_name
from screenshots import clean_image, save_file
from tracking import generate_weeks

add_sample = "--sample" in sys.argv

create_db()

COURSE_POOL = [
    ("CIS 501", 3), ("CIS 505", 3), ("MATH 221", 4), ("STAT 325", 3), ("ENGL 200", 3),
    ("PHYS 213", 4), ("ECON 110", 3), ("COMM 106", 2), ("BIOL 198", 4), ("PSYCH 110", 3),
]

# house a: name, email, pledge class, how their grades trend each week, is chair
HOUSE_A_PEOPLE = [
    ("Chris Walker", "chair@test.com", "Fall 2023", 0.2, True),
    ("Alex Carter", "alex@test.com", "Fall 2024", 0.3, False),
    ("Jordan Lee", "jordan@test.com", "Fall 2024", -0.9, False),
    ("Sam Rivera", "sam@test.com", "Spring 2025", 0.0, False),
    ("Taylor Brooks", "taylor@test.com", "Spring 2025", 0.5, False),
    ("Morgan Diaz", "morgan@test.com", "Fall 2025", -0.6, False),
    ("Casey Nguyen", "casey@test.com", "Fall 2025", 0.1, False),
    ("Riley Patel", "riley@test.com", "Spring 2026", -0.2, False),
]

# roster names nobody has signed up for yet
NOT_STARTED = [
    ("Drew Thompson", "drew@test.com", "Fall 2026"),
    ("Jamie Wilson", "", "Fall 2026"),
    ("Avery Johnson", "", "Spring 2026"),
]

HOUSE_B_PEOPLE = [
    ("Dana Brooks", "dana@test.com", "Fall 2024", 0.1, True),
    ("Eli Foster", "eli@test.com", "Spring 2025", -0.4, False),
    ("Finn Hayes", "finn@test.com", "Fall 2025", 0.3, False),
]

CHAIR_PASSWORD = "chair123"
MEMBER_PASSWORD = "test123"


def seed_admin(session: Session):
    existing = session.exec(select(User).where(User.email == "admin@test.com")).first()
    if existing:
        return
    session.add(
        User(
            name="Site Admin",
            email="admin@test.com",
            password_hash=hash_password("admin123"),
            role="admin",
            created_at=datetime(2026, 8, 1),
        )
    )
    session.commit()


def seed_term(session: Session, house: House) -> Term:
    # grades due sunday night
    term = Term(
        house_id=house.id,
        name="Fall 2026",
        start_date=date(2026, 8, 17),
        end_date=date(2026, 12, 11),
        due_weekday=6,
        due_time=time(23, 59),
    )
    session.add(term)
    session.commit()
    session.refresh(term)
    for week in generate_weeks(term):
        session.add(week)
    session.commit()
    return term


def seed_people(session: Session, house: House, term: Term, people, rng: random.Random, weeks_back=None) -> dict:
    # members with classes and weekly grades, returns email -> user
    weeks = session.exec(select(Week).where(Week.term_id == term.id).order_by(Week.number)).all()
    now = house_now()
    started = [w for w in weeks if w.start_date <= now.date()]
    if weeks_back is not None:
        started = started[-weeks_back:]

    users = {}
    for i, (name, email, pledge_class, trend, is_chair) in enumerate(people):
        password = MEMBER_PASSWORD
        if is_chair:
            password = CHAIR_PASSWORD
        user = User(
            house_id=house.id,
            name=name,
            email=email,
            password_hash=hash_password(password),
            pledge_class=pledge_class,
            is_chair=is_chair,
            created_at=datetime(2026, 8, 1),
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        users[email] = user

        courses = []
        for code, credits in rng.sample(COURSE_POOL, 4):
            course = Course(user_id=user.id, term_id=term.id, code=code, credits=credits, created_at=datetime(2026, 8, 17))
            session.add(course)
            courses.append(course)
        session.commit()

        # jordan drops a class after week 5
        drop_after = None
        if email == "jordan@test.com":
            drop_after = 5
            courses[-1].dropped_at = datetime.combine(weeks[5].start_date, time(12))
            session.add(courses[-1])
            session.commit()

        base = {c.id: rng.uniform(72, 95) for c in courses}

        for week in started:
            is_open = week.due_at > now
            roll = rng.random()
            # most people have not turned in the current week yet
            if is_open and roll < 0.7:
                continue
            if not is_open and roll < 0.08:
                continue  # missing

            submitted_at = week.due_at - timedelta(days=1)
            if not is_open and roll < 0.18:
                submitted_at = week.due_at + timedelta(days=1)  # late
            if submitted_at > now:
                submitted_at = now

            sub = Submission(user_id=user.id, week_id=week.id, submitted_at=submitted_at, updated_at=submitted_at)
            session.add(sub)
            session.commit()
            session.refresh(sub)

            shot_rows = []
            for c in courses:
                if drop_after is not None and c is courses[-1] and week.number > drop_after:
                    continue
                base[c.id] = min(100, max(40, base[c.id] + trend + rng.uniform(-3, 3)))
                percent = round(base[c.id], 1)
                session.add(ClassGrade(submission_id=sub.id, course_id=c.id, percent=percent))
                shot_rows.append((c.code, percent))

            # every submission comes with a screenshot
            image, content_type, ext = clean_image(fake_canvas(name, week.number, shot_rows))
            session.add(Screenshot(submission_id=sub.id, file_name=save_file(image, ext), content_type=content_type, size=len(image)))
            session.commit()
    return users


def fake_canvas(name: str, week_number: int, rows: list[tuple[str, float]]) -> bytes:
    # a plain picture that looks a bit like a canvas grades page, just for the demo
    img = Image.new("RGB", (720, 120 + 44 * len(rows)), "white")
    draw = ImageDraw.Draw(img)
    big = ImageFont.load_default(size=26)
    small = ImageFont.load_default(size=20)
    draw.rectangle([0, 0, 720, 64], fill="#2d3b45")
    draw.text((24, 18), "Canvas  ·  Grades", fill="white", font=big)
    draw.text((24, 76), f"{name}  ·  week {week_number}  (sample)", fill="#6b7280", font=small)
    y = 112
    for code, percent in rows:
        draw.line([24, y - 6, 696, y - 6], fill="#e2e5ea")
        draw.text((24, y), code, fill="#1f2430", font=small)
        draw.text((560, y), f"{percent:g}%", fill="#1f2430", font=small)
        y += 44
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def seed_management(session: Session, house: House, term: Term, users: dict):
    # a few chair actions so the member page has something to show
    chair = users["chair@test.com"]
    jordan = users["jordan@test.com"]
    riley = users["riley@test.com"]
    now = house_now()
    weeks = session.exec(select(Week).where(Week.term_id == term.id).order_by(Week.number)).all()
    due = [w for w in weeks if w.due_at < now]
    if not due:
        return
    last = due[-1]

    text = "Talked after chapter. Going to PHYS 213 office hours on Tuesdays."
    session.add(Note(user_id=jordan.id, week_id=last.id, author_id=chair.id, text=text, created_at=now, updated_at=now))
    log(session, chair.id, "add_note", jordan.id, house_id=house.id, week_id=last.id, new_value=text)

    # fix a typo on an older week
    sub = session.exec(select(Submission).where(Submission.user_id == jordan.id, Submission.week_id == due[2].id)).first()
    if sub is not None:
        grade = session.exec(select(ClassGrade).where(ClassGrade.submission_id == sub.id)).first()
        old = grade.percent
        grade.percent = round(old + 9, 1)
        grade.corrected_at = now
        grade.corrected_by = chair.id
        session.add(grade)
        log(session, chair.id, "correct_grade", jordan.id, house_id=house.id, week_id=due[2].id, course_id=grade.course_id,
            old_value=fmt_percent(old), new_value=fmt_percent(grade.percent), reason="Typo, checked his Canvas")

    session.add(FlagMute(user_id=jordan.id, week_id=last.id, kind="gpa_below", label="GPA below 2.5", reason="Already meeting weekly about it", muted_by=chair.id))
    log(session, chair.id, "mute_flag", jordan.id, house_id=house.id, week_id=last.id, detail="GPA below 2.5", reason="Already meeting weekly about it")

    riley.status = "inactive"
    session.add(riley)
    log(session, chair.id, "deactivate", riley.id, house_id=house.id, reason="Transferred schools")
    session.commit()


def seed_roster(session: Session, house: House, users: dict):
    # everyone active in house a is on the roster and matched, plus 3 who haven't signed up
    for email, user in users.items():
        if user.status != "active":
            continue
        session.add(RosterEntry(house_id=house.id, name=user.name, match_name=match_name(user.name), email=email,
                                pledge_class=user.pledge_class, user_id=user.id))
    for name, email, pledge_class in NOT_STARTED:
        entry_email = None
        if email:
            entry_email = email
        session.add(RosterEntry(house_id=house.id, name=name, match_name=match_name(name), email=entry_email, pledge_class=pledge_class))

    # one sign-up who isn't on the roster, waiting for the chair
    session.add(User(house_id=house.id, name="Parker Quinn", email="parker@test.com", password_hash=hash_password(MEMBER_PASSWORD),
                     pledge_class="Fall 2026", status="pending", created_at=house_now() - timedelta(days=1)))
    session.commit()


def seed_sample(session: Session):
    if session.exec(select(House)).first():
        print("houses already exist, skipping sample data (delete backend/grades.db to start over)")
        return

    rng = random.Random(42)
    seed_admin(session)

    house_a = create_house(session, "Pi Kappa Phi, Delta Chi", "Kansas State University")
    session.commit()
    term_a = seed_term(session, house_a)
    users_a = seed_people(session, house_a, term_a, HOUSE_A_PEOPLE, rng)
    seed_management(session, house_a, term_a, users_a)
    seed_roster(session, house_a, users_a)

    house_b = create_house(session, "Sample House", "Sample University")
    session.commit()
    term_b = seed_term(session, house_b)
    # a few weeks of grades is enough here
    seed_people(session, house_b, term_b, HOUSE_B_PEOPLE, rng, weeks_back=4)

    print()
    print("WARNING: admin@test.com / admin123 has no two-step login. It is for local testing only.")
    print("         For real use, start from an empty database and run python create_admin.py")
    print()
    print("Site admin:  admin@test.com / admin123")
    print()
    print(f"House A: {house_a.name}   join code {format_join_code(house_a.join_code)}")
    print("  chair:    chair@test.com / chair123 (Chris Walker)")
    print("  members:  alex, jordan, sam, taylor, morgan, casey @test.com / test123")
    print("  riley@test.com is deactivated, parker@test.com / test123 is waiting for approval")
    print("  roster:   7 joined, 3 not started (Drew Thompson, Jamie Wilson, Avery Johnson)")
    print()
    print(f"House B: {house_b.name}   join code {format_join_code(house_b.join_code)}")
    print("  chair:    dana@test.com / chair123 (Dana Brooks)")
    print("  members:  eli@test.com, finn@test.com / test123")
    print()
    print("Sign-up test: join House A with the name Drew Thompson to match the roster, any other name waits for approval.")


with Session(engine) as session:
    if add_sample:
        seed_sample(session)
    else:
        print("tables are ready. run python create_admin.py to make the site admin account.")
