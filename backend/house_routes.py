# the chair's house tools: join code, roster and pending sign-ups

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from audit import log
from auth import Acting, require_chair, require_house
from cleanup import delete_user_rows
from clock import house_now
from database import format_join_code, get_session, new_join_code
from models import (
    ApproveIn,
    HouseOut,
    JoinEnabledIn,
    PendingOut,
    RosterAddedOut,
    RosterEntry,
    RosterEntryOut,
    RosterLineOut,
    RosterOut,
    RosterTextIn,
    User,
)
from roster import match_name, parse_roster
from screenshots import delete_file

router = APIRouter(tags=["house"])


# house and join code

def house_out(ctx: Acting) -> HouseOut:
    out = HouseOut(name=ctx.house.name, school=ctx.house.school)
    # only the chair and the admin see the join code
    if ctx.is_admin or ctx.user.is_chair:
        out.join_code = format_join_code(ctx.house.join_code)
        out.join_enabled = ctx.house.join_enabled
    return out


@router.get("/house", response_model=HouseOut)
def get_house(ctx: Acting = Depends(require_house)):
    return house_out(ctx)


@router.post("/house/join-code", response_model=HouseOut)
def make_join_code(ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    # the old code stops working right away
    ctx.house.join_code = new_join_code(session)
    session.add(ctx.house)
    log(session, ctx.user.id, "new_join_code", None, house_id=ctx.house_id)
    session.commit()
    session.refresh(ctx.house)
    return house_out(ctx)


@router.post("/house/join-enabled", response_model=HouseOut)
def set_join_enabled(data: JoinEnabledIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    if ctx.house.join_enabled != data.enabled:
        ctx.house.join_enabled = data.enabled
        session.add(ctx.house)
        log(session, ctx.user.id, "join_enabled", None, house_id=ctx.house_id, new_value=str(data.enabled))
        session.commit()
        session.refresh(ctx.house)
    return house_out(ctx)


# roster

def roster_entries(session: Session, house_id: int) -> list[RosterEntry]:
    return list(session.exec(select(RosterEntry).where(RosterEntry.house_id == house_id).order_by(RosterEntry.name)).all())


def roster_out(session: Session, house_id: int) -> RosterOut:
    entries = roster_entries(session, house_id)
    user_ids = [e.user_id for e in entries if e.user_id is not None]
    users = {u.id: u for u in session.exec(select(User).where(User.id.in_(user_ids))).all()}

    rows = []
    joined = 0
    not_started = 0
    for e in entries:
        row = RosterEntryOut(id=e.id, name=e.name, email=e.email, pledge_class=e.pledge_class, status="not_started")
        user = users.get(e.user_id)
        if user is None:
            not_started += 1
        else:
            row.user_id = user.id
            row.user_name = user.name
            if user.status == "active":
                row.status = "joined"
                joined += 1
            else:
                row.status = user.status
        rows.append(row)

    pending = len(session.exec(select(User.id).where(User.house_id == house_id, User.status == "pending")).all())
    return RosterOut(entries=rows, joined=joined, pending=pending, not_started=not_started)


@router.get("/roster", response_model=RosterOut)
def get_roster(ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    return roster_out(session, ctx.house_id)


@router.post("/roster/preview", response_model=list[RosterLineOut])
def preview_roster(data: RosterTextIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    # reads the pasted text without saving anything
    return [RosterLineOut(**row) for row in parse_roster(data.text, roster_entries(session, ctx.house_id))]


@router.post("/roster", response_model=RosterAddedOut)
def add_roster(data: RosterTextIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    # lines with a problem are skipped, the preview shows which ones
    rows = parse_roster(data.text, roster_entries(session, ctx.house_id))
    added = 0
    for row in rows:
        if row["problem"] is not None:
            continue
        email = None
        if row["email"]:
            email = row["email"]
        session.add(
            RosterEntry(
                house_id=ctx.house_id,
                name=row["name"],
                match_name=match_name(row["name"]),
                email=email,
                pledge_class=row["pledge_class"],
            )
        )
        added += 1
    if added:
        log(session, ctx.user.id, "add_roster", None, house_id=ctx.house_id, new_value=str(added))
    session.commit()
    return RosterAddedOut(added=added, roster=roster_out(session, ctx.house_id))


@router.delete("/roster/{entry_id}", response_model=RosterOut)
def remove_roster_entry(entry_id: int, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    # removing an entry never touches the person who signed up with it
    entry = session.get(RosterEntry, entry_id)
    if entry is None or entry.house_id != ctx.house_id:
        raise HTTPException(status_code=404, detail="Roster entry not found")
    log(session, ctx.user.id, "remove_roster", None, house_id=ctx.house_id, old_value=entry.name)
    session.delete(entry)
    session.commit()
    return roster_out(session, ctx.house_id)


# pending sign-ups

def get_pending(session: Session, ctx: Acting, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None or user.house_id != ctx.house_id or user.status != "pending":
        raise HTTPException(status_code=404, detail="That sign-up isn't waiting for approval")
    return user


@router.get("/pending", response_model=list[PendingOut])
def list_pending(ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    users = session.exec(
        select(User).where(User.house_id == ctx.house_id, User.status == "pending").order_by(User.created_at)
    ).all()
    return [PendingOut(id=u.id, name=u.name, email=u.email, pledge_class=u.pledge_class, created_at=u.created_at) for u in users]


@router.post("/pending/{user_id}/approve", response_model=PendingOut)
def approve(user_id: int, data: ApproveIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    user = get_pending(session, ctx, user_id)
    detail = ""
    if data.roster_entry_id is not None:
        entry = session.get(RosterEntry, data.roster_entry_id)
        if entry is None or entry.house_id != ctx.house_id:
            raise HTTPException(status_code=404, detail="Roster entry not found")
        if entry.user_id is not None:
            raise HTTPException(status_code=400, detail="That roster entry already belongs to someone")
        entry.user_id = user.id
        if entry.pledge_class:
            user.pledge_class = entry.pledge_class
        session.add(entry)
        detail = entry.name

    user.status = "active"
    # weeks due while they waited don't count against them
    user.approved_at = house_now()
    session.add(user)
    log(session, ctx.user.id, "approve_member", user.id, house_id=ctx.house_id, detail=detail)
    session.commit()
    session.refresh(user)
    return PendingOut(id=user.id, name=user.name, email=user.email, pledge_class=user.pledge_class, created_at=user.created_at)


@router.post("/pending/{user_id}/reject")
def reject(user_id: int, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    # rejecting deletes the account, one log row is kept without the name
    user = get_pending(session, ctx, user_id)
    image_files = delete_user_rows(session, user)
    log(session, ctx.user.id, "reject_member", None, house_id=ctx.house_id)
    session.commit()
    for name in image_files:
        delete_file(name)
    return {"message": "Sign-up rejected and the account deleted"}
