# the site admin: houses, users, temporary passwords and read-only view-as
# every admin write is logged with the admin as the actor, for history and debugging

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, or_
from sqlmodel import Session, select

from audit import log
from auth import create_token, hash_password, require_admin, temp_password
from chairs import hand_off_chair, house_chairs
from cleanup import delete_user_rows
from clock import house_now
from database import create_house, format_join_code, get_session, new_join_code
from models import (
    AdminUserEditIn,
    AdminUserRow,
    AuditLog,
    ChairPickIn,
    FlagRule,
    GradeScale,
    House,
    HouseCreatedOut,
    HouseCreateIn,
    HouseDeleteIn,
    HouseDetailOut,
    HouseEditIn,
    HouseRow,
    RosterEntry,
    TempPasswordOut,
    Term,
    TokenOut,
    User,
    Week,
    user_out,
)
from screenshots import delete_file

router = APIRouter(prefix="/admin", tags=["admin"])


def house_name(session: Session, user: User) -> Optional[str]:
    if user.house_id is None:
        return None
    house = session.get(House, user.house_id)
    if house is None:
        return None
    return house.name


def get_house(session: Session, house_id: int) -> House:
    house = session.get(House, house_id)
    if house is None:
        raise HTTPException(status_code=404, detail="House not found")
    return house


def get_user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def user_row(user: User, names: dict) -> AdminUserRow:
    row = AdminUserRow.model_validate(user)
    row.house_name = names.get(user.house_id)
    return row


def house_row(session: Session, house: House) -> HouseRow:
    row = HouseRow(
        id=house.id,
        name=house.name,
        school=house.school,
        join_code=format_join_code(house.join_code),
        join_enabled=house.join_enabled,
        active=house.active,
        created_at=house.created_at,
    )
    chairs = house_chairs(session, house.id)
    if chairs:
        row.chair_id = chairs[0].id
        row.chair_name = chairs[0].name
    row.member_count = session.exec(
        select(func.count()).select_from(User).where(User.house_id == house.id, User.role == "member", User.status == "active")
    ).one()
    row.pending_count = session.exec(
        select(func.count()).select_from(User).where(User.house_id == house.id, User.status == "pending")
    ).one()
    return row


def give_temp_password(session: Session, user: User) -> str:
    # saves only the hash, the caller shows the password once
    password = temp_password()
    user.password_hash = hash_password(password)
    user.must_change_password = True
    # anyone still logged in as them is logged out
    user.token_version += 1
    session.add(user)
    return password


def email_taken(session: Session, email: str, except_id: Optional[int] = None) -> bool:
    other = session.exec(select(User).where(User.email == email)).first()
    return other is not None and other.id != except_id


# houses

@router.get("/houses", response_model=list[HouseRow])
def list_houses(admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    houses = session.exec(select(House).order_by(House.name)).all()
    return [house_row(session, h) for h in houses]


@router.post("/houses", response_model=HouseCreatedOut)
def new_house(data: HouseCreateIn, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    # the house, its defaults, a join code and its first chair, all in one go
    name = data.name.strip()
    chair_name = data.chair_name.strip()
    chair_email = data.chair_email.strip().lower()
    if not name or not chair_name:
        raise HTTPException(status_code=400, detail="House name and chair name can't be blank")
    if email_taken(session, chair_email):
        raise HTTPException(status_code=400, detail="An account with that email already exists")

    house = create_house(session, name, data.school.strip())
    chair = User(
        house_id=house.id,
        name=chair_name,
        email=chair_email,
        password_hash="",
        role="member",
        is_chair=True,
        status="active",
    )
    password = give_temp_password(session, chair)
    session.flush()
    log(session, admin.id, "create_house", chair.id, house_id=house.id, detail=name, new_value=chair_name)
    session.commit()
    session.refresh(house)
    session.refresh(chair)
    return HouseCreatedOut(house=house_row(session, house), chair=user_row(chair, {house.id: house.name}), temp_password=password)


@router.get("/houses/{house_id}", response_model=HouseDetailOut)
def house_detail(house_id: int, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    house = get_house(session, house_id)
    users = session.exec(select(User).where(User.house_id == house.id).order_by(User.name)).all()
    names = {house.id: house.name}
    return HouseDetailOut(house=house_row(session, house), members=[user_row(u, names) for u in users])


@router.patch("/houses/{house_id}", response_model=HouseRow)
def edit_house(house_id: int, data: HouseEditIn, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    house = get_house(session, house_id)
    changes = {}
    if data.name is not None:
        if not data.name.strip():
            raise HTTPException(status_code=400, detail="House name can't be blank")
        changes["name"] = data.name.strip()
    if data.school is not None:
        changes["school"] = data.school.strip()
    if data.join_enabled is not None:
        changes["join_enabled"] = data.join_enabled
    for field, value in changes.items():
        old = getattr(house, field)
        if old != value:
            log(session, admin.id, "edit_house", None, house_id=house.id, detail=field, old_value=str(old), new_value=str(value))
            setattr(house, field, value)
    session.add(house)
    session.commit()
    session.refresh(house)
    return house_row(session, house)


def set_house_active(session: Session, admin: User, house_id: int, active: bool) -> HouseRow:
    house = get_house(session, house_id)
    if house.active == active:
        raise HTTPException(status_code=400, detail="Nothing to change")
    house.active = active
    session.add(house)
    action = "deactivate_house"
    if active:
        action = "reactivate_house"
    log(session, admin.id, action, None, house_id=house.id, detail=house.name)
    session.commit()
    session.refresh(house)
    return house_row(session, house)


@router.post("/houses/{house_id}/deactivate", response_model=HouseRow)
def deactivate_house(house_id: int, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    # hidden and nobody in it can log in, but all the data is kept
    return set_house_active(session, admin, house_id, False)


@router.post("/houses/{house_id}/reactivate", response_model=HouseRow)
def reactivate_house(house_id: int, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    return set_house_active(session, admin, house_id, True)


@router.post("/houses/{house_id}/join-code", response_model=HouseRow)
def admin_new_join_code(house_id: int, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    house = get_house(session, house_id)
    house.join_code = new_join_code(session)
    session.add(house)
    log(session, admin.id, "new_join_code", None, house_id=house.id)
    session.commit()
    session.refresh(house)
    return house_row(session, house)


@router.post("/houses/{house_id}/chair", response_model=HouseRow)
def admin_change_chair(house_id: int, data: ChairPickIn, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    # the same handoff the chair uses, and it works when the house has no chair
    house = get_house(session, house_id)
    new_chair = session.get(User, data.user_id)
    if new_chair is None or new_chair.house_id != house.id:
        raise HTTPException(status_code=404, detail="Member not found")
    hand_off_chair(session, house.id, new_chair, admin)
    session.commit()
    return house_row(session, house)


@router.delete("/houses/{house_id}")
def delete_house(house_id: int, data: HouseDeleteIn, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    house = get_house(session, house_id)
    # typing the house name is the confirmation, checked here so the api can't skip it
    if data.confirm_name.strip() != house.name:
        raise HTTPException(status_code=400, detail="The name you typed doesn't match. Nothing was deleted.")

    image_files = []
    for user in session.exec(select(User).where(User.house_id == house.id)).all():
        image_files.extend(delete_user_rows(session, user))
        session.flush()

    term_ids = list(session.exec(select(Term.id).where(Term.house_id == house.id)).all())
    week_ids = list(session.exec(select(Week.id).where(Week.term_id.in_(term_ids))).all())
    session.execute(delete(RosterEntry).where(RosterEntry.house_id == house.id))
    session.execute(delete(AuditLog).where(or_(AuditLog.house_id == house.id, AuditLog.week_id.in_(week_ids))))
    session.execute(delete(Week).where(Week.term_id.in_(term_ids)))
    session.execute(delete(Term).where(Term.house_id == house.id))
    session.execute(delete(GradeScale).where(GradeScale.house_id == house.id))
    session.execute(delete(FlagRule).where(FlagRule.house_id == house.id))
    name = house.name
    session.delete(house)
    log(session, admin.id, "delete_house", None, detail=name)
    session.commit()

    # the image files go once the rows are gone
    for file_name in image_files:
        delete_file(file_name)
    return {"message": name + " and all its data were deleted"}


# users

@router.get("/users", response_model=list[AdminUserRow])
def list_users(
    q: Optional[str] = None,
    house_id: Optional[int] = None,
    role: Optional[Literal["member", "chair", "admin"]] = None,
    status: Optional[Literal["active", "pending", "inactive"]] = None,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
):
    query = select(User)
    if q and q.strip():
        like = "%" + q.strip().lower() + "%"
        query = query.where(or_(func.lower(User.name).like(like), func.lower(User.email).like(like)))
    if house_id is not None:
        query = query.where(User.house_id == house_id)
    if role == "admin":
        query = query.where(User.role == "admin")
    elif role == "chair":
        query = query.where(User.role == "member", User.is_chair.is_(True))
    elif role == "member":
        query = query.where(User.role == "member")
    if status is not None:
        query = query.where(User.status == status)
    users = session.exec(query.order_by(User.name).limit(500)).all()
    names = {h.id: h.name for h in session.exec(select(House)).all()}
    return [user_row(u, names) for u in users]


@router.get("/users/{user_id}", response_model=AdminUserRow)
def get_user_detail(user_id: int, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    user = get_user(session, user_id)
    return user_row(user, {user.house_id: house_name(session, user)})


@router.patch("/users/{user_id}", response_model=AdminUserRow)
def edit_user(user_id: int, data: AdminUserEditIn, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    # the house can't be changed here, their classes and grades belong to the old house's terms
    user = get_user(session, user_id)
    changes = {}
    if data.name is not None:
        if not data.name.strip():
            raise HTTPException(status_code=400, detail="Name can't be blank")
        changes["name"] = data.name.strip()
    if data.email is not None:
        email = data.email.strip().lower()
        if email_taken(session, email, user.id):
            raise HTTPException(status_code=400, detail="Another account already uses that email")
        changes["email"] = email
    if data.pledge_class is not None:
        changes["pledge_class"] = data.pledge_class.strip()
    if data.status is not None and data.status != user.status:
        if user.role == "admin":
            raise HTTPException(status_code=400, detail="The admin account can't be deactivated")
        changes["status"] = data.status
        # approving a pending sign-up, weeks before today don't count against them
        if user.status == "pending" and data.status == "active":
            user.approved_at = house_now()

    for field, value in changes.items():
        old = getattr(user, field)
        if old == value:
            continue
        if field == "status":
            log(session, admin.id, status_action(old, value), user.id, house_id=user.house_id, old_value=old, new_value=value)
        else:
            log(session, admin.id, "edit_member", user.id, house_id=user.house_id, detail=field, old_value=old, new_value=value)
        setattr(user, field, value)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user_row(user, {user.house_id: house_name(session, user)})


def status_action(old: str, new: str) -> str:
    # the same log names the chair's own routes use
    if new == "inactive":
        return "deactivate"
    if old == "pending":
        return "approve_member"
    return "reactivate"


@router.post("/users/{user_id}/temp-password", response_model=TempPasswordOut)
def set_temp_password(user_id: int, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    user = get_user(session, user_id)
    if user.role == "admin":
        raise HTTPException(status_code=400, detail="Use python create_admin.py --reset-password for the admin account")
    password = give_temp_password(session, user)
    log(session, admin.id, "temp_password", user.id, house_id=user.house_id)
    session.commit()
    session.refresh(user)
    return TempPasswordOut(user=user_out(user, house_name(session, user)), temp_password=password)


# read-only view-as

@router.post("/view-as/{user_id}", response_model=TokenOut)
def view_as(user_id: int, admin: User = Depends(require_admin), session: Session = Depends(get_session)):
    # a short token that sees the app as this member, the server refuses every write made with it
    user = get_user(session, user_id)
    if user.role != "member" or user.house_id is None:
        raise HTTPException(status_code=400, detail="You can only view the app as a member of a house")
    if user.status == "inactive":
        raise HTTPException(status_code=400, detail="That account is inactive, so it can't log in to view")
    house = session.get(House, user.house_id)
    if house is None or not house.active:
        raise HTTPException(status_code=400, detail="That house is deactivated, so nobody in it can log in")
    log(session, admin.id, "view_as", user.id, house_id=user.house_id)
    session.commit()
    return TokenOut(access_token=create_token(user, viewer_id=admin.id), user=user_out(user, house.name))
