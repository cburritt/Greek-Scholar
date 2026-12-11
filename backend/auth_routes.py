# sign-up, login (with two-step for the admin), changing your password, and join code lookups

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlmodel import Session, select

import limits
from auth import (
    DUMMY_HASH,
    create_login_ticket,
    create_token,
    decode_token,
    get_current_user,
    hash_password,
    require_not_pending,
    totp_ok,
    verify_password,
)
from clock import house_now
from database import get_session, normalize_join_code
from models import (
    ChangePasswordIn,
    CodeIn,
    House,
    JoinOut,
    LoginOut,
    RegisterIn,
    TokenOut,
    User,
    UserOut,
    user_out,
)
from roster import find_roster_match

router = APIRouter(tags=["auth"])

BAD_CODE = "That code doesn't work. Check with your scholarship chair."
WRONG_LOGIN = "Wrong email or password"


def house_name_for(session: Session, user: User) -> Optional[str]:
    if user.house_id is None:
        return None
    house = session.get(House, user.house_id)
    if house is None:
        return None
    return house.name


def token_for(session: Session, user: User) -> TokenOut:
    return TokenOut(access_token=create_token(user), user=user_out(user, house_name_for(session, user)))


def open_house(session: Session, code: str) -> Optional[House]:
    # the house for a join code, only while it is active and joining is on
    clean = normalize_join_code(code)
    if not clean:
        return None
    house = session.exec(select(House).where(House.join_code == clean)).first()
    if house is None or not house.active or not house.join_enabled:
        return None
    return house


def login_limit(user: Optional[User]) -> int:
    if user is not None and user.role == "admin":
        return limits.ADMIN_LOGIN_LIMIT
    return limits.MEMBER_LOGIN_LIMIT


def failed(session: Session, key: str, user: Optional[User], message: str):
    # counts the wrong try, then answers the same way whether or not the email exists
    if limits.record_failure(session, key, login_limit(user)):
        raise HTTPException(status_code=429, detail=limits.LOCKED_MESSAGE)
    raise HTTPException(status_code=401, detail=message)


def finish_login(session: Session, key: str, user: User) -> LoginOut:
    limits.clear(session, key)
    user.last_login_at = house_now()
    session.add(user)
    session.commit()
    session.refresh(user)
    token = token_for(session, user)
    return LoginOut(access_token=token.access_token, user=token.user)


# join and register

@router.get("/join/{code}", response_model=JoinOut)
def join_lookup(code: str, request: Request, session: Session = Depends(get_session)):
    # every lookup counts, so codes can't be guessed
    if not limits.allow_hit(session, limits.join_key(limits.client_ip(request)), limits.JOIN_LIMIT, limits.JOIN_WINDOW):
        raise HTTPException(status_code=429, detail=limits.JOIN_LIMIT_MESSAGE)
    house = open_house(session, code)
    if house is None:
        raise HTTPException(status_code=404, detail=BAD_CODE)
    return JoinOut(house_name=house.name, school=house.school)


@router.post("/register", response_model=TokenOut)
def register(data: RegisterIn, request: Request, session: Session = Depends(get_session)):
    key = limits.join_key(limits.client_ip(request))
    house = open_house(session, data.join_code)
    if house is None:
        # a wrong code here counts toward the same limit as the lookup
        if not limits.allow_hit(session, key, limits.JOIN_LIMIT, limits.JOIN_WINDOW):
            raise HTTPException(status_code=429, detail=limits.JOIN_LIMIT_MESSAGE)
        raise HTTPException(status_code=404, detail=BAD_CODE)

    email = data.email.strip().lower()
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name can't be blank")
    existing = session.exec(select(User).where(User.email == email)).first()
    if existing:
        raise HTTPException(status_code=400, detail="An account with that email already exists")

    # everyone who registers is a member, people on the roster get in right away, everyone else waits for the chair
    user = User(
        house_id=house.id,
        name=name,
        email=email,
        password_hash=hash_password(data.password),
        role="member",
        pledge_class=data.pledge_class.strip(),
        status="pending",
        last_login_at=house_now(),
    )
    session.add(user)
    session.flush()

    entry = find_roster_match(session, house.id, name, email)
    if entry is not None:
        user.status = "active"
        entry.user_id = user.id
        if entry.pledge_class:
            user.pledge_class = entry.pledge_class
        session.add(entry)
    session.add(user)
    session.commit()
    session.refresh(user)
    return token_for(session, user)


# login

@router.post("/login", response_model=LoginOut)
def login(request: Request, form: OAuth2PasswordRequestForm = Depends(), session: Session = Depends(get_session)):
    # the form calls it username but it is the email
    email = form.username.strip().lower()
    key = limits.login_key(limits.client_ip(request), email)
    if limits.is_locked(session, key):
        raise HTTPException(status_code=429, detail=limits.LOCKED_MESSAGE)

    user = session.exec(select(User).where(User.email == email)).first()
    if user is None:
        # still check a password so a wrong email takes as long as a wrong password
        verify_password(form.password, DUMMY_HASH)
        failed(session, key, None, WRONG_LOGIN)
    if not verify_password(form.password, user.password_hash):
        failed(session, key, user, WRONG_LOGIN)

    if user.status == "inactive":
        raise HTTPException(status_code=403, detail="This account has been deactivated. Talk to your scholarship chair.")
    if user.house_id is not None:
        house = session.get(House, user.house_id)
        if house is None or not house.active:
            raise HTTPException(status_code=403, detail="This house has been deactivated.")

    # the right password isn't enough for an account with two-step login
    if user.totp_enabled:
        return LoginOut(needs_code=True, login_ticket=create_login_ticket(user))
    return finish_login(session, key, user)


@router.post("/login/code", response_model=LoginOut)
def login_code(data: CodeIn, request: Request, session: Session = Depends(get_session)):
    expired = HTTPException(status_code=401, detail="Your login timed out. Start again with your email and password.")
    payload = decode_token(data.login_ticket, "totp")
    if payload is None:
        raise expired
    user = session.get(User, int(payload["sub"]))
    if user is None or not user.totp_enabled or user.status == "inactive":
        raise expired

    key = limits.login_key(limits.client_ip(request), user.email)
    if limits.is_locked(session, key):
        raise HTTPException(status_code=429, detail=limits.LOCKED_MESSAGE)
    # a wrong code counts as a failed login
    if not totp_ok(user.totp_secret, data.code):
        failed(session, key, user, "That code isn't right. Check your authenticator app and try again.")
    return finish_login(session, key, user)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return user_out(user, house_name_for(session, user))


@router.post("/change-password", response_model=UserOut)
def change_password(
    data: ChangePasswordIn,
    request: Request,
    user: User = Depends(require_not_pending),
    session: Session = Depends(get_session),
):
    key = limits.login_key(limits.client_ip(request), user.email)
    if limits.is_locked(session, key):
        raise HTTPException(status_code=429, detail=limits.LOCKED_MESSAGE)
    if not verify_password(data.current_password, user.password_hash):
        failed(session, key, user, "Your current password isn't right")
    if data.new_password == data.current_password:
        raise HTTPException(status_code=400, detail="Pick a password that's different from the current one")

    user.password_hash = hash_password(data.new_password)
    user.must_change_password = False
    session.add(user)
    session.commit()
    limits.clear(session, key)
    session.refresh(user)
    return user_out(user, house_name_for(session, user))
