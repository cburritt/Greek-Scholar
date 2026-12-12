# rate limiting for logins and join code lookups, counted in the database so a restart doesn't reset it

from datetime import timedelta

from fastapi import Request
from sqlmodel import Session, select

import clock
from models import LoginAttempt

# five wrong logins for the same email from the same ip inside 15 minutes locks that pair for 15 minutes
# the same number for every email, known, unknown or the admin's, so the lockout doesn't show which emails exist
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_LOCK = timedelta(minutes=15)
LOGIN_LIMIT = 5
# and 30 wrong logins from one ip across any emails locks that ip, so one ip can't try a password on every account
IP_LOGIN_LIMIT = 30

# 20 join code lookups per ip per 10 minutes, so codes can't be guessed
JOIN_WINDOW = timedelta(minutes=10)
JOIN_LIMIT = 20

LOCKED_MESSAGE = "Too many tries, wait 15 minutes."
JOIN_LIMIT_MESSAGE = "Too many tries, wait 10 minutes."


def client_ip(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


def login_key(ip: str, email: str) -> str:
    return "login:" + ip + "|" + email.strip().lower()


def login_ip_key(ip: str) -> str:
    return "login-ip:" + ip


def join_key(ip: str) -> str:
    return "join:" + ip


def get_row(session: Session, key: str) -> LoginAttempt:
    row = session.exec(select(LoginAttempt).where(LoginAttempt.key == key)).first()
    if row is None:
        row = LoginAttempt(key=key, failed_count=0, window_start=clock.house_now())
    return row


def is_locked(session: Session, key: str) -> bool:
    row = session.exec(select(LoginAttempt).where(LoginAttempt.key == key)).first()
    if row is None or row.locked_until is None:
        return False
    return row.locked_until > clock.house_now()


def record_failure(session: Session, key: str, limit: int) -> bool:
    # counts one wrong try, returns true when this try locks the pair, saved right away
    now = clock.house_now()
    row = get_row(session, key)
    # an old window or a finished lock starts the count over
    if now - row.window_start > LOGIN_WINDOW or (row.locked_until is not None and row.locked_until <= now):
        row.failed_count = 0
        row.window_start = now
        row.locked_until = None
    row.failed_count += 1
    locked = False
    if row.failed_count >= limit:
        row.locked_until = now + LOGIN_LOCK
        locked = True
    session.add(row)
    session.commit()
    return locked


def clear(session: Session, key: str):
    row = session.exec(select(LoginAttempt).where(LoginAttempt.key == key)).first()
    if row is not None:
        session.delete(row)
        session.commit()


def allow_hit(session: Session, key: str, limit: int, window: timedelta) -> bool:
    # counts every call, false once there have been more than limit calls in the window
    now = clock.house_now()
    row = get_row(session, key)
    if now - row.window_start > window:
        row.failed_count = 0
        row.window_start = now
    row.failed_count += 1
    session.add(row)
    session.commit()
    return row.failed_count <= limit


def over_limit(session: Session, key: str, limit: int, window: timedelta) -> bool:
    # true when the window already has limit calls, without counting this one
    row = session.exec(select(LoginAttempt).where(LoginAttempt.key == key)).first()
    if row is None:
        return False
    if clock.house_now() - row.window_start > window:
        return False
    return row.failed_count >= limit
