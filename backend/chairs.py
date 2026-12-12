# who is the chair of a house, and handing the role to someone else
# the one-chair rule lives only here, so allowing more chairs later is one change

from fastapi import HTTPException
from sqlmodel import Session, select

from audit import log
from models import User

# one chair per house for now
MAX_CHAIRS = 1


def house_chairs(session: Session, house_id: int) -> list[User]:
    return list(session.exec(select(User).where(User.house_id == house_id, User.is_chair.is_(True))).all())


def hand_off_chair(session: Session, house_id: int, new_chair: User, actor: User):
    # gives new_chair the chair permission and, with one chair per house, takes it from the old chair
    # also works when the house has no chair, the caller commits so it is all one change
    if new_chair.house_id != house_id or new_chair.role != "member" or new_chair.status != "active":
        raise HTTPException(status_code=400, detail="Only an active member of this house can be the chair")
    if new_chair.is_chair:
        raise HTTPException(status_code=400, detail=new_chair.name + " is already the chair")

    current = house_chairs(session, house_id)
    old_names = []
    if len(current) >= MAX_CHAIRS:
        for old in current:
            old.is_chair = False
            session.add(old)
            old_names.append(old.name)

    new_chair.is_chair = True
    session.add(new_chair)

    old_value = None
    if old_names:
        old_value = ", ".join(old_names)
    log(session, actor.id, "handoff", new_chair.id, house_id=house_id, old_value=old_value, new_value=new_chair.name)
