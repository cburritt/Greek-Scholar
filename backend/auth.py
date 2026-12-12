import hmac
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import bcrypt
import jwt
import pyotp
from fastapi import Depends, Header, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlmodel import Session

from database import get_session
from models import House, User

KEY_FILE = Path(__file__).parent / ".secret_key"


def load_secret_key() -> str:
    # use SECRET_KEY from the environment, otherwise make a random one once and keep it in a file
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    if KEY_FILE.exists():
        return KEY_FILE.read_text().strip()
    key = secrets.token_urlsafe(48)
    KEY_FILE.write_text(key)
    return key


SECRET_KEY = load_secret_key()


def dev_mode() -> bool:
    # GS_DEV=1 is for local testing only: the sample admin without two-step, and the /docs pages
    return os.environ.get("GS_DEV") == "1"
ALGORITHM = "HS256"
TOKEN_HOURS = 24
ADMIN_TOKEN_HOURS = 8
VIEW_AS_HOURS = 1
TICKET_MINUTES = 5

# tokenUrl makes the authorize button in /docs work
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")

# checked against when the email is unknown so login takes the same time either way
DUMMY_HASH = bcrypt.hashpw(b"not-a-real-password", bcrypt.gensalt()).decode()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    data = password.encode()
    # bcrypt rejects anything over 72 bytes, so that can never match
    if len(data) > 72:
        return False
    return bcrypt.checkpw(data, password_hash.encode())


# short, readable words for temporary passwords like river-maple-otter-42
TEMP_WORDS = (
    "acorn amber anchor apple arrow aspen atlas autumn badge bamboo banjo barley basil beacon berry birch "
    "bison blaze bloom boat bonfire breeze brick bridge brook bubble cabin cactus camel candle canoe canyon "
    "cedar chalk cherry chess cider cliff clover cobalt comet copper coral cotton crane creek crystal daisy "
    "delta desert dolphin dragon drum eagle ember falcon fern fiddle field flint forest fossil fox galaxy "
    "garden garnet geyser ginger glacier globe granite grape gravel harbor hazel heron hickory honey horizon "
    "island ivory jade jasmine jungle kayak kettle kite lagoon lake lantern lark lemon lilac linen lotus "
    "maple marble meadow melon mesa meteor mint mirror moss mountain nectar nickel north oak oasis ocean "
    "olive onyx orbit orchid otter owl paddle palm panda pebble pepper pine planet plum pond poppy prairie "
    "quartz quill rain raven reef ridge river robin rocket saddle sage salmon sand satin shell sierra silver "
    "sky slate snow sparrow spruce star stone storm summit sun swan thistle thunder tiger timber topaz trail "
    "tulip tundra valley velvet violet walnut wave willow wind winter wolf zephyr"
).split()


def temp_password() -> str:
    # three words and a two digit number, easy to read out, only ever shown once
    words = [secrets.choice(TEMP_WORDS) for _ in range(3)]
    number = secrets.randbelow(90) + 10
    return "-".join(words) + "-" + str(number)


def new_totp_secret() -> str:
    return pyotp.random_base32()


def totp_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="Greek Scholar")


def totp_step(secret: Optional[str], code: str) -> Optional[int]:
    # the 30 second step the code belongs to, or None if it is wrong
    # allows one step either way for a slow phone clock
    if not secret:
        return None
    code = code.replace(" ", "").strip()
    if len(code) != 6 or not code.isdigit():
        return None
    totp = pyotp.TOTP(secret)
    now = datetime.now()
    for offset in (-1, 0, 1):
        when = now + timedelta(seconds=offset * totp.interval)
        if hmac.compare_digest(totp.at(when), code):
            return totp.timecode(when)
    return None


def totp_ok(secret: Optional[str], code: str) -> bool:
    return totp_step(secret, code) is not None


class CodedError(Exception):
    # an error the frontend acts on, sent as {"detail": ..., "code": ...}
    def __init__(self, status_code: int, detail: str, code: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def token_hours(user: User) -> int:
    if user.role == "admin":
        return ADMIN_TOKEN_HOURS
    return TOKEN_HOURS


def create_token(user: User, viewer_id: Optional[int] = None) -> str:
    # tokens use the real utc clock, not the house clock
    # ver ties the token to the current password, a view-as token carries the member's own version
    payload = {"sub": str(user.id), "purpose": "access", "ver": user.token_version}
    hours = token_hours(user)
    if viewer_id is not None:
        # the admin looking at the app as this user, nothing can be changed with it
        payload["viewer"] = str(viewer_id)
        payload["read_only"] = True
        hours = VIEW_AS_HOURS
    payload["exp"] = datetime.now(timezone.utc) + timedelta(hours=hours)
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def new_ticket_id() -> str:
    return secrets.token_urlsafe(16)


def create_login_ticket(user: User, jti: str) -> str:
    # proves the password was right, only good for sending the two-step code
    # jti names the LoginTicket row that makes it single use
    expires = datetime.now(timezone.utc) + timedelta(minutes=TICKET_MINUTES)
    payload = {"sub": str(user.id), "purpose": "totp", "jti": jti, "exp": expires}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str, purpose: str) -> Optional[dict]:
    # the payload, or None if it is bad, expired or for something else
    try:
        # a token with no expiry or no user is never accepted
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], options={"require": ["exp", "sub"]})
        int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        return None
    if payload.get("purpose") != purpose:
        return None
    return payload


def is_read_only(token: str) -> bool:
    payload = decode_token(token, "access")
    if payload is None:
        return False
    return payload.get("read_only") is True


def get_current_user(token: str = Depends(oauth2_scheme), session: Session = Depends(get_session)) -> User:
    bad_token = HTTPException(status_code=401, detail="Invalid or expired token")
    payload = decode_token(token, "access")
    if payload is None:
        raise bad_token

    user = session.get(User, int(payload["sub"]))
    # deactivated members lose access right away, even with a token
    if user is None or user.status == "inactive":
        raise bad_token
    # so does every older token once the password changes
    if payload.get("ver") != user.token_version:
        raise bad_token
    # so does everyone in a deactivated house
    if user.house_id is not None:
        house = session.get(House, user.house_id)
        if house is None or not house.active:
            raise bad_token

    # a view-as token only works while the admin who made it still exists
    if payload.get("read_only") is True:
        viewer = None
        try:
            viewer = session.get(User, int(payload.get("viewer")))
        except (TypeError, ValueError):
            viewer = None
        if viewer is None or viewer.role != "admin":
            raise bad_token
    return user


def require_not_pending(user: User = Depends(get_current_user)) -> User:
    if user.status == "pending":
        raise CodedError(403, "Your scholarship chair hasn't approved you yet.", "pending")
    return user


def require_user(user: User = Depends(require_not_pending)) -> User:
    # every route except /me and /change-password goes through here
    if user.must_change_password:
        raise CodedError(403, "Pick a new password before going on.", "must_change_password")
    return user


@dataclass
class Acting:
    # who is asking, and which house they are working in
    user: User
    house: House

    @property
    def house_id(self) -> int:
        return self.house.id

    @property
    def is_admin(self) -> bool:
        return self.user.role == "admin"


def admin_house(session: Session, x_house_id: Optional[str]) -> House:
    # the admin picks a house with the X-House-Id header
    if x_house_id is None or not x_house_id.strip().isdigit():
        raise HTTPException(status_code=400, detail="Pick a house first (X-House-Id header)")
    house = session.get(House, int(x_house_id.strip()))
    if house is None:
        raise HTTPException(status_code=400, detail="That house doesn't exist")
    return house


def require_house_member(user: User = Depends(require_user)) -> User:
    # any active member of a house, chair included, the admin has no grades of their own
    if user.role != "member" or user.house_id is None:
        raise HTTPException(status_code=403, detail="Only house members can do this")
    return user


def require_house(
    user: User = Depends(require_user),
    x_house_id: Optional[str] = Header(default=None),
    session: Session = Depends(get_session),
) -> Acting:
    # members read their own house, the admin reads the house they picked
    if user.role == "admin":
        return Acting(user=user, house=admin_house(session, x_house_id))
    return Acting(user=user, house=session.get(House, user.house_id))


def require_chair(
    user: User = Depends(require_user),
    x_house_id: Optional[str] = Header(default=None),
    session: Session = Depends(get_session),
) -> Acting:
    if user.role == "admin":
        return Acting(user=user, house=admin_house(session, x_house_id))
    if not user.is_chair or user.house_id is None:
        raise CodedError(403, "Only the chair can do this", "not_chair")
    return Acting(user=user, house=session.get(House, user.house_id))


def require_admin(user: User = Depends(require_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only the site admin can do this")
    return user
