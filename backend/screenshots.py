# canvas screenshots: checking, saving and serving the images
# the app never reads what is in the picture, the chair just looks at it

import io
import os
import re
import secrets
import warnings
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from sqlmodel import Session

from auth import require_user
from database import get_session
from models import Screenshot, Submission, User

# tests point GS_UPLOAD_DIR somewhere else
UPLOAD_DIR = Path(os.environ.get("GS_UPLOAD_DIR", Path(__file__).parent / "uploads"))

MAX_BYTES = 5 * 1024 * 1024
# big screenshots are shrunk to this many pixels on the longest side
MAX_SIDE = 2500
# a small file can claim a giant size and unpack into hundreds of MB, so the size is checked before the pixels are read
# 12 megapixels is far more than any real screenshot (a 4k screen is about 8.3)
MAX_PIXELS = 12_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
TOO_MANY_PIXELS = "The screenshot is too big (12 megapixels max). Take a smaller screenshot or crop it."

# pillow format -> content type and file extension
ALLOWED = {
    "PNG": ("image/png", "png"),
    "JPEG": ("image/jpeg", "jpg"),
    "WEBP": ("image/webp", "webp"),
}

# only names we made ourselves, so a bad name can never point outside the folder
NAME_RE = re.compile(r"^[0-9a-f]{32}\.(png|jpg|webp)$")

router = APIRouter(tags=["screenshots"])


class ImageError(ValueError):
    pass


def clean_image(data: bytes) -> tuple[bytes, str, str]:
    # opens the image for real, then saves a fresh copy, which drops exif, location and anything hidden
    if len(data) > MAX_BYTES:
        raise ImageError("The screenshot is too large (5 MB max)")
    if not data:
        raise ImageError("The screenshot is empty")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as img:
                fmt = img.format
                if fmt not in ALLOWED:
                    raise ImageError("The screenshot has to be a PNG, JPG or WebP image")
                # only the header has been read so far, check the size before unpacking anything
                if img.width * img.height > MAX_PIXELS:
                    raise ImageError(TOO_MANY_PIXELS)
                img.load()
                if fmt == "JPEG":
                    picture = img.convert("RGB")
                else:
                    picture = img.convert("RGBA")
    except ImageError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImageError(TOO_MANY_PIXELS) from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise ImageError("That file isn't a readable image") from None

    picture.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    if fmt == "JPEG":
        picture.save(out, format="JPEG", quality=85)
    else:
        picture.save(out, format=fmt)

    content_type, ext = ALLOWED[fmt]
    return out.getvalue(), content_type, ext


def save_file(data: bytes, ext: str) -> str:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(16) + "." + ext
    (UPLOAD_DIR / name).write_bytes(data)
    return name


def file_path(name: str) -> Path:
    if not NAME_RE.match(name):
        raise ValueError("bad screenshot file name")
    return UPLOAD_DIR / name


def delete_file(name: str):
    try:
        file_path(name).unlink(missing_ok=True)
    except ValueError:
        pass


def can_see_screenshot(session: Session, user: User, sub: Submission) -> bool:
    if user.role == "admin" or sub.user_id == user.id:
        return True
    if not user.is_chair:
        return False
    owner = session.get(User, sub.user_id)
    return owner is not None and owner.house_id == user.house_id


@router.get("/screenshots/{screenshot_id}")
def get_screenshot(screenshot_id: int, user: User = Depends(require_user), session: Session = Depends(get_session)):
    shot = session.get(Screenshot, screenshot_id)
    sub = None
    if shot is not None:
        sub = session.get(Submission, shot.submission_id)

    # only the member who sent it, the chair of their house and the admin, everyone else gets the same not found
    if sub is None or not can_see_screenshot(session, user, sub):
        raise HTTPException(status_code=404, detail="Screenshot not found")

    path = file_path(shot.file_name)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Screenshot not found")

    return FileResponse(
        path,
        media_type=shot.content_type,
        headers={
            # the browser must treat it as an image and nothing else
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
            "Content-Disposition": "inline",
            "Cache-Control": "private, no-store",
        },
    )
