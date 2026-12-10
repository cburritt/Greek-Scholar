# the chapter's clock: every deadline and timestamp is in the house time zone, not the server's
# times are stored without a zone attached, so these return plain house-time values

import os
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

HOUSE_TZ = os.environ.get("HOUSE_TZ", "America/Chicago")
HOUSE_ZONE = ZoneInfo(HOUSE_TZ)


def utc_now() -> datetime:
    # the one place the real clock is read, tests swap this out
    return datetime.now(timezone.utc)


def house_now() -> datetime:
    return utc_now().astimezone(HOUSE_ZONE).replace(tzinfo=None)


def house_today() -> date:
    return house_now().date()
