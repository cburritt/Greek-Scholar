import os
import secrets
from pathlib import Path

from sqlalchemy import event, inspect
from sqlmodel import Session, SQLModel, create_engine, select

# sqlite file sits next to this script, tests point GS_DB_PATH somewhere else
DB_PATH = Path(os.environ.get("GS_DB_PATH", Path(__file__).parent / "grades.db"))

engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})


@event.listens_for(engine, "connect")
def turn_on_foreign_keys(connection, record):
    # sqlite ignores foreign keys unless asked
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def check_schema():
    # create_all adds new tables but not new columns, so catch an old database early
    existing = inspect(engine)
    for table in SQLModel.metadata.sorted_tables:
        if not existing.has_table(table.name):
            continue
        have = {c["name"] for c in existing.get_columns(table.name)}
        missing = [c.name for c in table.columns if c.name not in have]
        if missing:
            raise RuntimeError(
                f"grades.db is from an older version (table {table.name} is missing {', '.join(missing)}). "
                "Stop the backend, delete backend/grades.db, then run python seed.py --sample for test data "
                "or python create_admin.py for real use."
            )
    # the one-house version had a house settings table, that now lives on each house
    if existing.has_table("housesettings"):
        raise RuntimeError(
            "grades.db is from the one-house version. Stop the backend, delete backend/grades.db, "
            "then run python seed.py --sample for test data or python create_admin.py for real use."
        )


def create_db():
    check_schema()
    SQLModel.metadata.create_all(engine)


# join codes skip 0, O, 1, I and L so they're easy to read out loud
JOIN_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
JOIN_LENGTH = 8


def normalize_join_code(code: str) -> str:
    # matched without case, dashes or spaces
    return code.replace("-", "").replace(" ", "").strip().upper()


def format_join_code(code: str) -> str:
    return code[:4] + "-" + code[4:]


def new_join_code(session: Session) -> str:
    from models import House

    while True:
        code = "".join(secrets.choice(JOIN_ALPHABET) for _ in range(JOIN_LENGTH))
        if session.exec(select(House).where(House.join_code == code)).first() is None:
            return code


def create_house_defaults(session: Session, house):
    # every new house gets the default grade scale and flag rules, saved with the house
    from grading import DEFAULT_SCALE
    from models import FlagRule, GradeScale
    from tracking import DEFAULT_FLAG_RULES

    for letter, min_percent, points in DEFAULT_SCALE:
        session.add(GradeScale(house_id=house.id, letter=letter, min_percent=min_percent, points=points))
    for kind, threshold, enabled in DEFAULT_FLAG_RULES:
        session.add(FlagRule(house_id=house.id, kind=kind, threshold=threshold, enabled=enabled))


def create_house(session: Session, name: str, school: str = ""):
    # the house, its join code and its defaults, the caller commits
    from models import House

    house = House(name=name, school=school, join_code=new_join_code(session))
    session.add(house)
    session.flush()
    create_house_defaults(session, house)
    return house


def get_session():
    with Session(engine) as session:
        yield session
