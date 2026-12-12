# chair actions on a member: mute flags, correct grades, notes, edit, deactivate, delete
# all of these act on the member as the chair, the chair never logs in as them
# every id is checked against the acting house, other houses get not found

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from audit import fmt_percent, log
from auth import Acting, require_chair
from chair_routes import get_house_member
from chairs import hand_off_chair
from cleanup import delete_user_rows
from clock import house_now
from database import get_session
from grading import load_scale
from models import (
    AuditLog,
    ClassGrade,
    CorrectIn,
    Course,
    DeleteMemberIn,
    FlagMute,
    LogEntryOut,
    MemberEditIn,
    MuteIn,
    Note,
    NoteIn,
    NoteOut,
    ReasonIn,
    Submission,
    User,
    UserOut,
    Week,
    user_out,
)
from screenshots import delete_file
from tracking import (
    CLASS_FLAG_KINDS,
    FLAG_KINDS,
    current_term,
    load_rules,
    started_weeks,
    user_history,
    week_in_house,
)

router = APIRouter(tags=["chair management"])

# log actions that carry note text, kept from the chair's own log
NOTE_ACTIONS = {"add_note", "edit_note", "delete_note"}


def get_member(session: Session, ctx: Acting, user_id: int) -> User:
    return get_house_member(session, ctx, user_id)


def get_week(session: Session, ctx: Acting, week_id: int) -> Week:
    week = week_in_house(session, week_id, ctx.house_id)
    if week is None:
        raise HTTPException(status_code=404, detail="Week not found")
    return week


def is_self(ctx: Acting, member: User) -> bool:
    # the chair is a member too, the admin is never in a house
    return not ctx.is_admin and member.id == ctx.user.id


def not_self(ctx: Acting, member: User, message: str):
    if is_self(ctx, member):
        raise HTTPException(status_code=400, detail=message)


def note_in_house(session: Session, ctx: Acting, note_id: int) -> Note:
    note = session.get(Note, note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="Note not found")
    member = session.get(User, note.user_id)
    # notes about the chair are hidden from the chair, like any member
    if member is None or member.house_id != ctx.house_id or is_self(ctx, member):
        raise HTTPException(status_code=404, detail="Note not found")
    return note


# mute flags

@router.post("/members/{user_id}/weeks/{week_id}/mutes", response_model=FlagMute)
def mute_flag(
    user_id: int,
    week_id: int,
    data: MuteIn,
    ctx: Acting = Depends(require_chair),
    session: Session = Depends(get_session),
):
    member = get_member(session, ctx, user_id)
    week = get_week(session, ctx, week_id)
    not_self(ctx, member, "You can't mute your own flags. The site admin can.")

    if data.kind not in FLAG_KINDS:
        raise HTTPException(status_code=400, detail=f"Unknown flag type {data.kind}")
    # class flags are muted per class, the rest have no class
    if data.kind in CLASS_FLAG_KINDS and data.course_id is None:
        raise HTTPException(status_code=400, detail="Pick which class's flag to mute")
    if data.kind not in CLASS_FLAG_KINDS and data.course_id is not None:
        raise HTTPException(status_code=400, detail="That flag isn't for a single class")

    # only flags that are showing right now can be muted, so nothing gets muted ahead of time
    term = current_term(session, ctx.house_id)
    weeks = []
    if term is not None:
        weeks = [w for w in started_weeks(session, term) if w.number <= week.number]
    if not weeks or weeks[-1].id != week.id:
        raise HTTPException(status_code=400, detail="You can only mute flags on weeks of the current term that have started")

    rules = load_rules(session, ctx.house_id)
    current = user_history(session, member, weeks, load_scale(session, ctx.house_id), rules)[-1]
    match = [f for f in current.flags if f.kind == data.kind and f.course_id == data.course_id]
    if not match:
        raise HTTPException(status_code=400, detail="That flag isn't showing for this week")
    if match[0].muted:
        raise HTTPException(status_code=400, detail="That flag is already muted")

    mute = FlagMute(
        user_id=member.id,
        week_id=week.id,
        kind=data.kind,
        course_id=data.course_id,
        label=match[0].label,
        reason=data.reason.strip(),
        muted_by=ctx.user.id,
    )
    session.add(mute)
    log(session, ctx.user.id, "mute_flag", member.id, house_id=ctx.house_id, week_id=week.id, course_id=data.course_id, detail=mute.label, reason=mute.reason)
    session.commit()
    session.refresh(mute)
    return mute


@router.delete("/mutes/{mute_id}")
def unmute_flag(mute_id: int, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    mute = session.get(FlagMute, mute_id)
    member = None
    if mute is not None:
        member = session.get(User, mute.user_id)
    if member is None or member.house_id != ctx.house_id:
        raise HTTPException(status_code=404, detail="Mute not found")
    not_self(ctx, member, "You can't unmute your own flags. The site admin can.")
    log(session, ctx.user.id, "unmute_flag", mute.user_id, house_id=ctx.house_id, week_id=mute.week_id, course_id=mute.course_id, detail=mute.label)
    session.delete(mute)
    session.commit()
    return {"message": f"Unmuted {mute.label}"}


# correct a grade

@router.put("/members/{user_id}/weeks/{week_id}/grades/{course_id}")
def correct_grade(
    user_id: int,
    week_id: int,
    course_id: int,
    data: CorrectIn,
    ctx: Acting = Depends(require_chair),
    session: Session = Depends(get_session),
):
    member = get_member(session, ctx, user_id)
    week = get_week(session, ctx, week_id)
    not_self(ctx, member, "You can't correct your own grades. The site admin can.")

    sub = session.exec(select(Submission).where(Submission.user_id == member.id, Submission.week_id == week.id)).first()
    if sub is None:
        raise HTTPException(status_code=400, detail="There's no submission for that week. The member has to submit it first.")

    grade = session.exec(
        select(ClassGrade).where(ClassGrade.submission_id == sub.id, ClassGrade.course_id == course_id)
    ).first()
    if grade is None:
        raise HTTPException(status_code=404, detail="That class isn't in this week's submission")
    if grade.percent == data.percent:
        raise HTTPException(status_code=400, detail="That's already the grade")

    old = grade.percent
    grade.percent = data.percent
    grade.corrected_at = house_now()
    grade.corrected_by = ctx.user.id
    session.add(grade)
    log(
        session,
        ctx.user.id,
        "correct_grade",
        member.id,
        house_id=ctx.house_id,
        week_id=week.id,
        course_id=course_id,
        old_value=fmt_percent(old),
        new_value=fmt_percent(data.percent),
        reason=data.reason.strip(),
    )
    session.commit()

    course = session.get(Course, course_id)
    return {"message": f"Corrected {course.code} for week {week.number} to {data.percent:g}%"}


# notes

def note_out(session: Session, note: Note) -> NoteOut:
    week_number = None
    if note.week_id is not None:
        week = session.get(Week, note.week_id)
        if week is not None:
            week_number = week.number
    author_name = "Deleted user"
    if note.author_id is not None:
        author = session.get(User, note.author_id)
        if author is not None:
            author_name = author.name
    return NoteOut(
        id=note.id,
        week_id=note.week_id,
        week_number=week_number,
        author_name=author_name,
        text=note.text,
        created_at=note.created_at,
        updated_at=note.updated_at,
    )


def short(text: str) -> str:
    # keep log rows readable
    if len(text) > 200:
        return text[:197] + "..."
    return text


def clean_note(session: Session, ctx: Acting, data: NoteIn) -> str:
    text = data.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="The note is empty")
    if data.week_id is not None:
        get_week(session, ctx, data.week_id)
    return text


@router.get("/members/{user_id}/notes", response_model=list[NoteOut])
def list_notes(user_id: int, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    member = get_member(session, ctx, user_id)
    # members never see notes about themselves, and the chair is a member
    if is_self(ctx, member):
        return []
    notes = session.exec(select(Note).where(Note.user_id == member.id).order_by(Note.created_at.desc())).all()
    return [note_out(session, n) for n in notes]


@router.post("/members/{user_id}/notes", response_model=NoteOut)
def add_note(user_id: int, data: NoteIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    member = get_member(session, ctx, user_id)
    not_self(ctx, member, "You can't add notes about yourself.")
    text = clean_note(session, ctx, data)
    now = house_now()
    # same time for both so the page can tell an edited note apart
    note = Note(user_id=member.id, week_id=data.week_id, author_id=ctx.user.id, text=text, created_at=now, updated_at=now)
    session.add(note)
    log(session, ctx.user.id, "add_note", member.id, house_id=ctx.house_id, week_id=data.week_id, new_value=short(text))
    session.commit()
    session.refresh(note)
    return note_out(session, note)


@router.put("/notes/{note_id}", response_model=NoteOut)
def edit_note(note_id: int, data: NoteIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    note = note_in_house(session, ctx, note_id)
    text = clean_note(session, ctx, data)
    log(session, ctx.user.id, "edit_note", note.user_id, house_id=ctx.house_id, week_id=data.week_id, old_value=short(note.text), new_value=short(text))
    note.text = text
    note.week_id = data.week_id
    note.updated_at = house_now()
    session.add(note)
    session.commit()
    session.refresh(note)
    return note_out(session, note)


@router.delete("/notes/{note_id}")
def delete_note(note_id: int, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    note = note_in_house(session, ctx, note_id)
    log(session, ctx.user.id, "delete_note", note.user_id, house_id=ctx.house_id, week_id=note.week_id, old_value=short(note.text))
    session.delete(note)
    session.commit()
    return {"message": "Note deleted"}


# edit, deactivate, delete

@router.patch("/members/{user_id}", response_model=UserOut)
def edit_member(user_id: int, data: MemberEditIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    member = get_member(session, ctx, user_id)

    changes = {}
    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Name can't be blank")
        changes["name"] = name
    if data.pledge_class is not None:
        changes["pledge_class"] = data.pledge_class.strip()

    for field, value in changes.items():
        old = getattr(member, field)
        if old != value:
            log(session, ctx.user.id, "edit_member", member.id, house_id=ctx.house_id, detail=field, old_value=old, new_value=value)
            setattr(member, field, value)

    session.add(member)
    session.commit()
    session.refresh(member)
    return user_out(member)


@router.post("/members/{user_id}/deactivate", response_model=UserOut)
def deactivate_member(user_id: int, data: ReasonIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    member = get_member(session, ctx, user_id)
    not_self(ctx, member, "You can't deactivate yourself.")
    if member.status == "inactive":
        raise HTTPException(status_code=400, detail="That member is already inactive")
    member.status = "inactive"
    session.add(member)
    log(session, ctx.user.id, "deactivate", member.id, house_id=ctx.house_id, reason=data.reason.strip())
    session.commit()
    session.refresh(member)
    return user_out(member)


@router.post("/members/{user_id}/reactivate", response_model=UserOut)
def reactivate_member(user_id: int, data: ReasonIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    member = get_member(session, ctx, user_id)
    if member.status == "active":
        raise HTTPException(status_code=400, detail="That member is already active")
    member.status = "active"
    session.add(member)
    log(session, ctx.user.id, "reactivate", member.id, house_id=ctx.house_id, reason=data.reason.strip())
    session.commit()
    session.refresh(member)
    return user_out(member)


@router.post("/members/{user_id}/make-chair", response_model=UserOut)
def make_chair(user_id: int, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    # the chair hands the role to another member and goes back to being a regular member
    member = get_member(session, ctx, user_id)
    not_self(ctx, member, "You're already the chair.")
    hand_off_chair(session, ctx.house_id, member, ctx.user)
    session.commit()
    session.refresh(member)
    return user_out(member)


@router.delete("/members/{user_id}")
def delete_member(user_id: int, data: DeleteMemberIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    member = get_member(session, ctx, user_id)
    not_self(ctx, member, "You can't delete yourself.")
    # typing the name is the confirmation, checked here too so the api can't skip it
    if data.confirm_name.strip() != member.name:
        raise HTTPException(status_code=400, detail="The name you typed doesn't match. Nothing was deleted.")

    image_files = delete_user_rows(session, member)

    # one row is kept so the chair can see a delete happened, without who it was
    log(session, ctx.user.id, "delete_member", None, house_id=ctx.house_id, reason=data.reason.strip())
    session.commit()

    # the image files go once the rows are gone
    for name in image_files:
        delete_file(name)
    return {"message": "Member and all their data were deleted"}


# change log

@router.get("/members/{user_id}/log", response_model=list[LogEntryOut])
def member_log(user_id: int, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    member = get_member(session, ctx, user_id)
    rows = session.exec(
        select(AuditLog).where(AuditLog.target_user_id == member.id).order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    ).all()
    # note rows hold the note text, and the chair doesn't see notes about themselves
    if is_self(ctx, member):
        rows = [r for r in rows if r.action not in NOTE_ACTIONS]

    # look up names once instead of per row
    user_ids = {r.actor_id for r in rows if r.actor_id is not None}
    names = {u.id: u.name for u in session.exec(select(User).where(User.id.in_(user_ids))).all()}
    week_ids = {r.week_id for r in rows if r.week_id is not None}
    weeks = {w.id: w.number for w in session.exec(select(Week).where(Week.id.in_(week_ids))).all()}
    course_ids = {r.course_id for r in rows if r.course_id is not None}
    codes = {c.id: c.code for c in session.exec(select(Course).where(Course.id.in_(course_ids))).all()}

    out = []
    for r in rows:
        out.append(
            LogEntryOut(
                id=r.id,
                actor_name=names.get(r.actor_id, "Deleted user"),
                action=r.action,
                week_number=weeks.get(r.week_id),
                course_code=codes.get(r.course_id),
                detail=r.detail,
                old_value=r.old_value,
                new_value=r.new_value,
                reason=r.reason,
                created_at=r.created_at,
            )
        )
    return out
