# makes the site admin account, always with two-step login
# usage:
#   python create_admin.py                 make the admin account
#   python create_admin.py --reset-password  pick a new admin password
#   python create_admin.py --reset-2fa       set up two-step login again on a new phone
# add --show-secret to also print the otpauth link, for adding the account to the app by hand

import sys
from getpass import getpass

import qrcode
from sqlalchemy import delete
from sqlmodel import Session, select

from auth import hash_password, new_totp_secret, totp_ok, totp_uri
from database import create_db, engine
from models import EMAIL_RE, LoginAttempt, User


def ask_email() -> str:
    while True:
        email = input("Admin email: ").strip().lower()
        if EMAIL_RE.match(email):
            return email
        print("That doesn't look like an email address.")


def ask_password() -> str:
    # getpass so the password never shows on screen or in the terminal history
    while True:
        password = getpass("Password (8 or more characters): ")
        if len(password) < 8:
            print("Use at least 8 characters.")
            continue
        if len(password.encode()) > 72:
            print("That's too long (72 bytes max).")
            continue
        if getpass("Type it again: ") != password:
            print("They don't match, try again.")
            continue
        return password


def set_up_two_step(email: str) -> str:
    # shows a qr code to scan, then asks for one code to be sure it works
    secret = new_totp_secret()
    uri = totp_uri(secret, email)
    print()
    print("Scan this with an authenticator app (Google Authenticator, 1Password, Authy, ...):")
    print()
    code = qrcode.QRCode(border=1)
    code.add_data(uri)
    code.make(fit=True)
    code.print_ascii(invert=True)
    print()
    # the link holds the secret itself, so it is only printed when asked for
    if "--show-secret" in sys.argv:
        print("Or add it by hand with this link (it holds your secret, don't share it):")
        print(uri)
    else:
        print("Can't scan it? Run again with --show-secret to print a link for adding it by hand.")
    print()
    while True:
        entered = input("Type the 6-digit code from the app to confirm (or q to quit): ").strip()
        if entered.lower() == "q":
            print("Nothing was saved.")
            sys.exit(1)
        if totp_ok(secret, entered):
            return secret
        print("That code isn't right. Wait for the next one and try again.")


def clear_lockouts(session: Session, email: str):
    # a locked-out owner can log in again right away, including a lock on their ip
    session.execute(delete(LoginAttempt).where(LoginAttempt.key.like("login:%|" + email)))
    session.execute(delete(LoginAttempt).where(LoginAttempt.key.like("login-ip:%")))


def find_admin(session: Session, email: str) -> User:
    user = session.exec(select(User).where(User.email == email)).first()
    if user is None or user.role != "admin":
        print("There's no admin account with that email.")
        sys.exit(1)
    return user


def create():
    with Session(engine) as session:
        email = ask_email()
        if session.exec(select(User).where(User.email == email)).first() is not None:
            print("That email already has an account. Use --reset-password or --reset-2fa to fix an admin login.")
            sys.exit(1)
        password = ask_password()
        secret = set_up_two_step(email)
        session.add(
            User(
                name="Site Admin",
                email=email,
                password_hash=hash_password(password),
                role="admin",
                house_id=None,
                totp_secret=secret,
                totp_enabled=True,
            )
        )
        session.commit()
        print("Admin account created with two-step login. Log in at the normal login page.")


def reset_password():
    with Session(engine) as session:
        user = find_admin(session, ask_email())
        user.password_hash = hash_password(ask_password())
        session.add(user)
        clear_lockouts(session, user.email)
        session.commit()
        print("Password changed.")


def reset_two_step():
    with Session(engine) as session:
        user = find_admin(session, ask_email())
        user.totp_secret = set_up_two_step(user.email)
        user.totp_enabled = True
        session.add(user)
        clear_lockouts(session, user.email)
        session.commit()
        print("Two-step login set up again. The old phone's codes no longer work.")


if __name__ == "__main__":
    create_db()
    if "--reset-password" in sys.argv:
        reset_password()
    elif "--reset-2fa" in sys.argv:
        reset_two_step()
    else:
        create()
