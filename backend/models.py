import re
from datetime import date, time
from typing import Optional

from pydantic import NaiveDatetime, field_validator
from sqlmodel import Field, SQLModel, UniqueConstraint

from clock import house_now

# tables

class House(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    school: str = ""
    # 8 characters with no look-alikes, shown as 7Q2F-K9MX
    join_code: str = Field(unique=True, index=True)
    join_enabled: bool = True
    # false when the admin deactivates the house, nobody in it can log in
    active: bool = True
    # percent for now, letter later
    grade_entry: str = "percent"
    created_at: NaiveDatetime = Field(default_factory=house_now)


class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    # null only for the admin
    house_id: Optional[int] = Field(default=None, foreign_key="house.id", index=True)
    name: str
    email: str = Field(unique=True, index=True)
    password_hash: str
    role: str = "member"  # member or admin
    # a chair is a member with chair permission
    is_chair: bool = False
    pledge_class: str = ""
    created_at: NaiveDatetime = Field(default_factory=house_now)
    # set when a pending sign-up is approved, weeks due before it don't count against them
    approved_at: Optional[NaiveDatetime] = None
    # pending, active or inactive
    status: str = "active"
    # set when the admin gives them a temporary password
    must_change_password: bool = False
    last_login_at: Optional[NaiveDatetime] = None
    # admin two-step login
    totp_secret: Optional[str] = None
    totp_enabled: bool = False
    # the 30 second step of the last code that logged in, a code from that step or earlier can't be used again
    totp_last_step: Optional[int] = None
    # goes up when the password changes, tokens made before that stop working
    token_version: int = 0


class LoginTicket(SQLModel, table=True):
    # one row per password step of a two-step login, so a ticket works once and only takes a few wrong codes
    id: Optional[int] = Field(default=None, primary_key=True)
    jti: str = Field(unique=True, index=True)
    # not a foreign key, tickets are short lived and never block deleting a user
    user_id: int
    wrong_codes: int = 0
    # set once the ticket logs in or has too many wrong codes
    closed: bool = False
    expires_at: NaiveDatetime


class RosterEntry(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    house_id: int = Field(foreign_key="house.id", index=True)
    name: str
    # lowercased, punctuation stripped, spaces collapsed
    match_name: str = Field(index=True)
    email: Optional[str] = None
    pledge_class: str = ""
    # null until someone signs up and matches
    user_id: Optional[int] = Field(default=None, foreign_key="user.id")
    created_at: NaiveDatetime = Field(default_factory=house_now)


class LoginAttempt(SQLModel, table=True):
    # failed logins and join code lookups, kept in the database so a restart doesn't reset them
    id: Optional[int] = Field(default=None, primary_key=True)
    key: str = Field(unique=True, index=True)
    failed_count: int = 0
    window_start: NaiveDatetime = Field(default_factory=house_now)
    locked_until: Optional[NaiveDatetime] = None


class Term(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    house_id: int = Field(foreign_key="house.id", index=True)
    name: str
    start_date: date
    end_date: date
    due_weekday: int  # 0 = monday, 6 = sunday
    due_time: time


class Week(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    term_id: int = Field(foreign_key="term.id", index=True)
    number: int
    start_date: date
    due_at: NaiveDatetime


class Course(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    term_id: int = Field(foreign_key="term.id")
    code: str
    name: str = ""
    credits: int
    created_at: NaiveDatetime = Field(default_factory=house_now)
    # dropped classes are kept so old weeks still show them
    dropped_at: Optional[NaiveDatetime] = None


class Submission(SQLModel, table=True):
    # one submission per member per week
    __table_args__ = (UniqueConstraint("user_id", "week_id"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    week_id: int = Field(foreign_key="week.id")
    # first time they submitted, used for late
    submitted_at: NaiveDatetime = Field(default_factory=house_now)
    updated_at: NaiveDatetime = Field(default_factory=house_now)


class ClassGrade(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    submission_id: int = Field(foreign_key="submission.id", index=True)
    course_id: int = Field(foreign_key="course.id")
    # percent schools fill percent, letter schools would fill letter
    percent: Optional[float] = None
    letter: Optional[str] = None
    # set when the chair corrects this grade, cleared when the member resubmits
    corrected_at: Optional[NaiveDatetime] = None
    corrected_by: Optional[int] = Field(default=None, foreign_key="user.id")


class Screenshot(SQLModel, table=True):
    # one canvas screenshot per submission, the file itself lives in backend/uploads
    id: Optional[int] = Field(default=None, primary_key=True)
    submission_id: int = Field(foreign_key="submission.id", unique=True)
    file_name: str
    content_type: str
    size: int
    uploaded_at: NaiveDatetime = Field(default_factory=house_now)


class GradeScale(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    house_id: int = Field(foreign_key="house.id", index=True)
    letter: str
    min_percent: float
    points: float


class FlagRule(SQLModel, table=True):
    # each house has its own set of rules
    __table_args__ = (UniqueConstraint("house_id", "kind"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    house_id: int = Field(foreign_key="house.id", index=True)
    kind: str
    threshold: Optional[float] = None
    enabled: bool = True


class FlagMute(SQLModel, table=True):
    # one mute per flag per member per week, course_id is only for class flags
    __table_args__ = (UniqueConstraint("user_id", "week_id", "kind", "course_id"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    week_id: int = Field(foreign_key="week.id")
    kind: str
    course_id: Optional[int] = Field(default=None, foreign_key="course.id")
    # the flag text when it was muted, e.g. "PHYS 213 below 70%"
    label: str = ""
    reason: str
    # cleared if the person who muted it is deleted
    muted_by: Optional[int] = Field(default=None, foreign_key="user.id")
    created_at: NaiveDatetime = Field(default_factory=house_now)


class Note(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    week_id: Optional[int] = Field(default=None, foreign_key="week.id")
    # cleared if the author is deleted
    author_id: Optional[int] = Field(default=None, foreign_key="user.id")
    text: str
    created_at: NaiveDatetime = Field(default_factory=house_now)
    updated_at: NaiveDatetime = Field(default_factory=house_now)


class AuditLog(SQLModel, table=True):
    # rows are only ever added, never edited
    id: Optional[int] = Field(default=None, primary_key=True)
    # null for admin actions that aren't about one house
    house_id: Optional[int] = Field(default=None, foreign_key="house.id", index=True)
    actor_id: Optional[int] = Field(default=None, foreign_key="user.id")
    action: str
    target_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    week_id: Optional[int] = Field(default=None, foreign_key="week.id")
    course_id: Optional[int] = Field(default=None, foreign_key="course.id")
    detail: str = ""
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    reason: str = ""
    created_at: NaiveDatetime = Field(default_factory=house_now)


# request and response shapes

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def check_password(password: str) -> str:
    # bcrypt only reads the first 72 bytes and newer versions reject longer ones
    if len(password.encode()) > 72:
        raise ValueError("Password is too long (72 bytes max)")
    return password


class RegisterIn(SQLModel):
    join_code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8)
    pledge_class: str = Field(max_length=40)

    @field_validator("password")
    @classmethod
    def password_length(cls, value):
        return check_password(value)

    @field_validator("email")
    @classmethod
    def email_shape(cls, value):
        # something@something.something, real checking would need a confirmation email
        if not EMAIL_RE.match(value.strip()):
            raise ValueError("Enter a valid email address")
        return value


class UserOut(SQLModel):
    id: int
    name: str
    email: str
    role: str
    is_chair: bool = False
    pledge_class: str
    status: str = "active"
    active: bool = True
    must_change_password: bool = False
    house_id: Optional[int] = None
    house_name: Optional[str] = None


def user_out(user: User, house_name: Optional[str] = None) -> UserOut:
    out = UserOut.model_validate(user)
    out.active = user.status == "active"
    out.house_name = house_name
    return out


class TokenOut(SQLModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class LoginOut(SQLModel):
    # either a token, or needs_code with a ticket for the two-step code
    access_token: Optional[str] = None
    token_type: str = "bearer"
    user: Optional[UserOut] = None
    needs_code: bool = False
    login_ticket: Optional[str] = None


class CodeIn(SQLModel):
    login_ticket: str = Field(max_length=2000)
    code: str = Field(max_length=10)


class ChangePasswordIn(SQLModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(min_length=8)

    @field_validator("new_password")
    @classmethod
    def password_length(cls, value):
        return check_password(value)


class JoinOut(SQLModel):
    house_name: str
    school: str


class TempPasswordOut(SQLModel):
    # the temporary password is only ever sent this once, the server keeps just the hash
    user: UserOut
    temp_password: str


# house, roster and pending sign-ups

class HouseOut(SQLModel):
    name: str
    school: str
    # only for the chair and the admin
    join_code: Optional[str] = None
    join_enabled: Optional[bool] = None


class JoinEnabledIn(SQLModel):
    enabled: bool


class RosterTextIn(SQLModel):
    text: str = Field(max_length=100_000)


class RosterLineOut(SQLModel):
    line: str
    name: str
    email: str
    pledge_class: str
    problem: Optional[str] = None


class RosterEntryOut(SQLModel):
    id: int
    name: str
    email: Optional[str] = None
    pledge_class: str
    # joined, pending, inactive or not_started
    status: str
    user_id: Optional[int] = None
    user_name: Optional[str] = None


class RosterOut(SQLModel):
    entries: list[RosterEntryOut]
    joined: int
    pending: int
    not_started: int


class RosterAddedOut(SQLModel):
    added: int
    roster: RosterOut


class PendingOut(SQLModel):
    id: int
    name: str
    email: str
    pledge_class: str
    created_at: NaiveDatetime


class ApproveIn(SQLModel):
    roster_entry_id: Optional[int] = None


# admin

class HouseCreateIn(SQLModel):
    name: str = Field(min_length=1, max_length=100)
    school: str = Field(default="", max_length=100)
    chair_name: str = Field(min_length=1, max_length=100)
    chair_email: str = Field(min_length=3, max_length=254)

    @field_validator("chair_email")
    @classmethod
    def email_shape(cls, value):
        if not EMAIL_RE.match(value.strip()):
            raise ValueError("Enter a valid email address")
        return value


class HouseEditIn(SQLModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    school: Optional[str] = Field(default=None, max_length=100)
    join_enabled: Optional[bool] = None


class HouseDeleteIn(SQLModel):
    confirm_name: str = Field(max_length=200)


class ChairPickIn(SQLModel):
    user_id: int


class AdminUserRow(SQLModel):
    id: int
    name: str
    email: str
    role: str
    is_chair: bool
    status: str
    pledge_class: str
    house_id: Optional[int] = None
    house_name: Optional[str] = None
    created_at: NaiveDatetime
    last_login_at: Optional[NaiveDatetime] = None
    must_change_password: bool = False
    totp_enabled: bool = False


class HouseRow(SQLModel):
    id: int
    name: str
    school: str
    join_code: str
    join_enabled: bool
    active: bool
    created_at: NaiveDatetime
    chair_id: Optional[int] = None
    chair_name: Optional[str] = None
    member_count: int = 0
    pending_count: int = 0


class HouseDetailOut(SQLModel):
    house: HouseRow
    members: list[AdminUserRow]


class HouseCreatedOut(SQLModel):
    house: HouseRow
    chair: AdminUserRow
    temp_password: str


class AdminUserEditIn(SQLModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    email: Optional[str] = Field(default=None, min_length=3, max_length=254)
    pledge_class: Optional[str] = Field(default=None, max_length=40)
    status: Optional[str] = None

    @field_validator("email")
    @classmethod
    def email_shape(cls, value):
        if value is not None and not EMAIL_RE.match(value.strip()):
            raise ValueError("Enter a valid email address")
        return value

    @field_validator("status")
    @classmethod
    def status_value(cls, value):
        # pending users are approved by setting them active
        if value is not None and value not in ("active", "inactive"):
            raise ValueError("Status must be active or inactive")
        return value


class HouseSettingsOut(SQLModel):
    grade_entry: str


class TermIn(SQLModel):
    name: str = Field(min_length=1, max_length=40)
    start_date: date
    end_date: date
    due_weekday: int = Field(ge=0, le=6)
    due_time: time


class WeekOut(SQLModel):
    id: int
    number: int
    start_date: date
    due_at: NaiveDatetime
    # only filled in for members
    status: Optional[str] = None


class CourseIn(SQLModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(default="", max_length=100)
    credits: int = Field(gt=0, le=12)


class GradeEntry(SQLModel):
    course_id: int
    percent: float = Field(ge=0, le=120)


class SubmissionIn(SQLModel):
    week_id: int
    grades: list[GradeEntry] = Field(min_length=1, max_length=20)


class ClassResult(SQLModel):
    course_id: int
    code: str
    credits: int
    percent: Optional[float] = None
    letter: Optional[str] = None
    change: Optional[float] = None
    corrected: bool = False


class FlagOut(SQLModel):
    kind: str
    label: str
    course_id: Optional[int] = None
    muted: bool = False
    mute_id: Optional[int] = None
    mute_reason: Optional[str] = None


class WeekResult(SQLModel):
    week_id: int
    number: int
    due_at: NaiveDatetime
    status: str  # on_time, late, missing, open, not_member
    submitted_at: Optional[NaiveDatetime] = None
    gpa: Optional[float] = None
    gpa_change: Optional[float] = None
    classes: list[ClassResult] = []
    flags: list[FlagOut] = []
    screenshot_id: Optional[int] = None


class MemberRow(SQLModel):
    user_id: int
    name: str
    email: str
    pledge_class: str
    active: bool
    is_chair: bool = False
    status: str
    submitted_at: Optional[NaiveDatetime] = None
    gpa: Optional[float] = None
    gpa_change: Optional[float] = None
    # the week gpa, gpa_change and classes came from, older than the chosen week if that one has no submission
    gpa_week: Optional[int] = None
    classes: list[ClassResult] = []
    flags: list[FlagOut] = []
    screenshot_id: Optional[int] = None


class HistoryOut(SQLModel):
    user: UserOut
    courses: list[Course]
    weeks: list[WeekResult]


class WeekStat(SQLModel):
    week_id: int
    number: int
    due_at: NaiveDatetime
    avg_gpa: Optional[float] = None
    on_time: int
    late: int
    missing: int
    expected: int


class FlagRuleIn(SQLModel):
    kind: str
    threshold: Optional[float] = None
    enabled: bool


class GradeScaleIn(SQLModel):
    letter: str = Field(min_length=1, max_length=3)
    min_percent: float = Field(ge=0, le=120)
    points: float = Field(ge=0, le=5)


# chair management

class MuteIn(SQLModel):
    kind: str
    course_id: Optional[int] = None
    reason: str = Field(min_length=1, max_length=500)


class CorrectIn(SQLModel):
    percent: float = Field(ge=0, le=120)
    reason: str = Field(min_length=1, max_length=500)


class NoteIn(SQLModel):
    text: str = Field(min_length=1, max_length=2000)
    week_id: Optional[int] = None


class NoteOut(SQLModel):
    id: int
    week_id: Optional[int] = None
    week_number: Optional[int] = None
    author_name: str
    text: str
    created_at: NaiveDatetime
    updated_at: NaiveDatetime


class MemberEditIn(SQLModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    pledge_class: Optional[str] = Field(default=None, max_length=40)


class ReasonIn(SQLModel):
    reason: str = Field(min_length=1, max_length=500)


class DeleteMemberIn(SQLModel):
    confirm_name: str
    reason: str = Field(min_length=1, max_length=500)


class LogEntryOut(SQLModel):
    id: int
    actor_name: str
    action: str
    week_number: Optional[int] = None
    course_code: Optional[str] = None
    detail: str
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    reason: str
    created_at: NaiveDatetime
