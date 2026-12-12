from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from auth import Acting, require_chair
from database import get_session
from grading import load_scale
from models import (
    Course,
    FlagRule,
    FlagRuleIn,
    GradeScale,
    GradeScaleIn,
    HistoryOut,
    MemberRow,
    Term,
    TermIn,
    User,
    WeekStat,
    user_out,
)
from tracking import (
    FLAG_KINDS,
    active_flags,
    current_term,
    generate_weeks,
    house_members,
    load_rules,
    started_weeks,
    user_history,
)

router = APIRouter(tags=["chair"])


def get_house_member(session: Session, ctx: Acting, user_id: int) -> User:
    # a member of the acting house, anything else is not found so ids in other houses can't be probed
    user = session.get(User, user_id)
    if user is None or user.role != "member" or user.house_id != ctx.house_id or user.status == "pending":
        raise HTTPException(status_code=404, detail="Member not found")
    return user


# terms

@router.get("/terms", response_model=list[Term])
def list_terms(ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    return session.exec(select(Term).where(Term.house_id == ctx.house_id).order_by(Term.start_date.desc())).all()


@router.post("/terms", response_model=Term)
def create_term(data: TermIn, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    if data.end_date <= data.start_date:
        raise HTTPException(status_code=400, detail="End date must be after the start date")
    # a typo in the year would otherwise make thousands of weeks
    if (data.end_date - data.start_date).days > 366:
        raise HTTPException(status_code=400, detail="A term can't be longer than a year")
    if not data.name.strip():
        raise HTTPException(status_code=400, detail="Term name can't be blank")

    term = Term.model_validate(data, update={"house_id": ctx.house_id})
    term.name = term.name.strip()
    session.add(term)
    # flush gets the id, the term and its weeks are saved together below
    session.flush()

    # make every week of the term up front
    for week in generate_weeks(term):
        session.add(week)
    session.commit()
    session.refresh(term)
    return term


# members table

@router.get("/pledge-classes", response_model=list[str])
def pledge_classes(ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    classes = {u.pledge_class for u in house_members(session, ctx.house_id) if u.pledge_class}
    return sorted(classes)


@router.get("/members", response_model=list[MemberRow])
def members(
    week_id: Optional[int] = None,
    pledge_class: Optional[str] = None,
    status: Optional[Literal["on_time", "late", "missing", "open", "submitted"]] = None,
    flag: Optional[str] = None,
    sort: Literal["name", "gpa", "change"] = "name",
    include_inactive: bool = False,
    ctx: Acting = Depends(require_chair),
    session: Session = Depends(get_session),
):
    term = current_term(session, ctx.house_id)
    if term is None:
        return []
    weeks = started_weeks(session, term)
    if not weeks:
        return []

    # default to the newest week, and only look at weeks up to the chosen one
    selected = weeks[-1]
    if week_id is not None:
        match = [w for w in weeks if w.id == week_id]
        if not match:
            raise HTTPException(status_code=404, detail="Week not found")
        selected = match[0]
    weeks = [w for w in weeks if w.number <= selected.number]

    scale = load_scale(session, ctx.house_id)
    rules = load_rules(session, ctx.house_id)

    rows = []
    for u in house_members(session, ctx.house_id, pledge_class, include_inactive):
        history = user_history(session, u, weeks, scale, rules)
        week = history[-1]
        row = MemberRow(
            user_id=u.id,
            name=u.name,
            email=u.email,
            pledge_class=u.pledge_class,
            active=u.status == "active",
            is_chair=u.is_chair,
            status=week.status,
            submitted_at=week.submitted_at,
            flags=week.flags,
            screenshot_id=week.screenshot_id,
        )
        # grades come from the newest submitted week up to the chosen one, status and flags stay from the chosen week
        latest = next((w for w in reversed(history) if w.submitted_at is not None), None)
        if latest is not None:
            row.gpa = latest.gpa
            row.gpa_change = latest.gpa_change
            row.gpa_week = latest.number
            row.classes = latest.classes
        rows.append(row)

    if status == "submitted":
        rows = [r for r in rows if r.status in ("on_time", "late")]
    elif status is not None:
        rows = [r for r in rows if r.status == status]

    # muted flags never count for the filters
    if flag == "any":
        rows = [r for r in rows if active_flags(r.flags)]
    elif flag:
        rows = [r for r in rows if any(f.kind == flag for f in active_flags(r.flags))]

    if sort == "gpa":
        # lowest first, no gpa at the bottom
        rows.sort(key=lambda r: (r.gpa is None, r.gpa or 0))
    elif sort == "change":
        # biggest drop first
        rows.sort(key=lambda r: (r.gpa_change is None, r.gpa_change or 0))
    else:
        rows.sort(key=lambda r: r.name.lower())

    return rows


@router.get("/members/{user_id}/history", response_model=HistoryOut)
def member_history(user_id: int, ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    user = get_house_member(session, ctx, user_id)

    term = current_term(session, ctx.house_id)
    if term is None:
        return HistoryOut(user=user_out(user), courses=[], weeks=[])

    weeks = started_weeks(session, term)
    courses = session.exec(select(Course).where(Course.user_id == user.id, Course.term_id == term.id)).all()
    history = user_history(session, user, weeks, load_scale(session, ctx.house_id), load_rules(session, ctx.house_id))
    return HistoryOut(user=user_out(user), courses=courses, weeks=history)


@router.get("/stats/weekly", response_model=list[WeekStat])
def weekly_stats(ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    term = current_term(session, ctx.house_id)
    if term is None:
        return []
    weeks = started_weeks(session, term)
    scale = load_scale(session, ctx.house_id)
    histories = [user_history(session, u, weeks, scale) for u in house_members(session, ctx.house_id)]

    stats = []
    # each member's latest recorded gpa so far, so the house average never goes blank on a week nobody sent
    latest = [None] * len(histories)
    for i, week in enumerate(weeks):
        counts = {"on_time": 0, "late": 0, "missing": 0, "open": 0, "not_member": 0}
        for j, history in enumerate(histories):
            entry = history[i]
            counts[entry.status] += 1
            if entry.gpa is not None:
                latest[j] = entry.gpa

        gpas = [g for g in latest if g is not None]

        avg = None
        if gpas:
            avg = round(sum(gpas) / len(gpas), 2)

        stats.append(
            WeekStat(
                week_id=week.id,
                number=week.number,
                due_at=week.due_at,
                avg_gpa=avg,
                on_time=counts["on_time"],
                late=counts["late"],
                missing=counts["missing"],
                expected=len(histories) - counts["not_member"],
            )
        )
    return stats


# settings

@router.get("/settings/flags", response_model=list[FlagRule])
def get_flags(ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    rules = {r.kind: r for r in load_rules(session, ctx.house_id)}
    # keep a stable order for the settings page
    return [rules[k] for k in FLAG_KINDS if k in rules]


@router.put("/settings/flags", response_model=list[FlagRule])
def update_flags(data: list[FlagRuleIn], ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    rules = {r.kind: r for r in load_rules(session, ctx.house_id)}
    for item in data:
        rule = rules.get(item.kind)
        if rule is None:
            raise HTTPException(status_code=400, detail=f"Unknown flag type {item.kind}")
        if item.threshold is not None and item.threshold < 0:
            raise HTTPException(status_code=400, detail="Thresholds cannot be negative")
        rule.enabled = item.enabled
        # missing and late have no number
        if rule.threshold is not None:
            if item.threshold is None:
                raise HTTPException(status_code=400, detail=f"{item.kind} needs a number")
            rule.threshold = item.threshold
        session.add(rule)
    session.commit()
    return get_flags(ctx, session)


@router.put("/settings/grade-scale", response_model=list[GradeScale])
def update_grade_scale(data: list[GradeScaleIn], ctx: Acting = Depends(require_chair), session: Session = Depends(get_session)):
    if not data:
        raise HTTPException(status_code=400, detail="The scale needs at least one row")
    letters = [row.letter.strip().upper() for row in data]
    if "" in letters:
        raise HTTPException(status_code=400, detail="Every row needs a letter")
    if len(letters) != len(set(letters)):
        raise HTTPException(status_code=400, detail="Each letter can only be listed once")
    if not any(row.min_percent == 0 for row in data):
        raise HTTPException(status_code=400, detail="One row needs a minimum of 0 so every grade gets a letter")
    mins = [row.min_percent for row in data]
    if len(mins) != len(set(mins)):
        raise HTTPException(status_code=400, detail="Each minimum % can only be used once")
    # a higher cutoff should never be worth fewer points
    ordered = sorted(data, key=lambda r: r.min_percent, reverse=True)
    for higher, lower in zip(ordered, ordered[1:], strict=False):
        if lower.points > higher.points:
            raise HTTPException(status_code=400, detail=f"{lower.letter} is worth more points than {higher.letter} but has a lower minimum")

    # replace the whole scale for this house
    for row in session.exec(select(GradeScale).where(GradeScale.house_id == ctx.house_id)).all():
        session.delete(row)
    for row, letter in zip(data, letters, strict=True):
        session.add(GradeScale(house_id=ctx.house_id, letter=letter, min_percent=row.min_percent, points=row.points))
    session.commit()
    return load_scale(session, ctx.house_id)
