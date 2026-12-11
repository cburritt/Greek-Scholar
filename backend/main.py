from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlmodel import Session, select

import admin_routes
import auth_routes
import chair_routes
import house_routes
import manage_routes
import member_routes
import screenshots
from auth import Acting, CodedError, is_read_only, require_house
from clock import house_now
from database import create_db, get_session
from grading import load_scale
from models import GradeScale, HouseSettingsOut, Submission, Term, WeekOut
from tracking import current_term, started_weeks, week_status


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db()
    yield


app = FastAPI(title="Greek Scholar API", lifespan=lifespan)


@app.exception_handler(CodedError)
async def coded_error(request: Request, err: CodedError):
    # the frontend reads code to send the user to the right page
    return JSONResponse(status_code=err.status_code, content={"detail": err.detail, "code": err.code})


# a screenshot is 5 MB at most, so anything much bigger is refused before it's read
MAX_REQUEST_BYTES = 6 * 1024 * 1024


@app.middleware("http")
async def limit_body_size(request: Request, call_next):
    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > MAX_REQUEST_BYTES:
        return JSONResponse(status_code=413, content={"detail": "The upload is too large (5 MB max for a screenshot)"})
    return await call_next(request)


# the admin's view-as token can look at everything but change nothing
READ_METHODS = {"GET", "HEAD", "OPTIONS"}


@app.middleware("http")
async def block_writes_when_viewing(request: Request, call_next):
    if request.method not in READ_METHODS:
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer ") and is_read_only(header[7:].strip()):
            return JSONResponse(status_code=403, content={"detail": "Read-only view", "code": "read_only"})
    return await call_next(request)


# let the frontend dev server call the api, added last so it wraps every response including errors
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5500", "http://127.0.0.1:5500"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_routes.router)
app.include_router(member_routes.router)
app.include_router(chair_routes.router)
app.include_router(manage_routes.router)
app.include_router(house_routes.router)
app.include_router(screenshots.router)
app.include_router(admin_routes.router)


# shared, for members of the house and the admin with X-House-Id

@app.get("/terms/current", response_model=Optional[Term], tags=["shared"])
def get_current_term(ctx: Acting = Depends(require_house), session: Session = Depends(get_session)):
    return current_term(session, ctx.house_id)


@app.get("/weeks", response_model=list[WeekOut], tags=["shared"])
def get_weeks(ctx: Acting = Depends(require_house), session: Session = Depends(get_session)):
    # weeks of the current term that have started, newest first
    term = current_term(session, ctx.house_id)
    if term is None:
        return []
    weeks = started_weeks(session, term)

    # house members get their own status for each week, the admin has none
    user = ctx.user
    is_member = user.role == "member"
    subs = {}
    if is_member:
        rows = session.exec(
            select(Submission).where(Submission.user_id == user.id, Submission.week_id.in_([w.id for w in weeks]))
        ).all()
        subs = {s.week_id: s for s in rows}

    now = house_now()
    out = []
    for w in reversed(weeks):
        item = WeekOut(id=w.id, number=w.number, start_date=w.start_date, due_at=w.due_at)
        if is_member:
            item.status = week_status(w, subs.get(w.id), user, now)
        out.append(item)
    return out


@app.get("/settings/grade-scale", response_model=list[GradeScale], tags=["shared"])
def get_grade_scale(ctx: Acting = Depends(require_house), session: Session = Depends(get_session)):
    return load_scale(session, ctx.house_id)


@app.get("/settings/house", response_model=HouseSettingsOut, tags=["shared"])
def get_house_settings(ctx: Acting = Depends(require_house)):
    return HouseSettingsOut(grade_entry=ctx.house.grade_entry)
