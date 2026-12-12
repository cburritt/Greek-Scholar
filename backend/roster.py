# reading a pasted roster and matching sign-ups to it

import csv
import io
import re
from typing import Optional

from sqlmodel import Session, select

from models import EMAIL_RE, RosterEntry

# header names a pasted csv can use, in any order and any case
HEADER_NAMES = {
    "name": "name",
    "full name": "name",
    "email": "email",
    "e-mail": "email",
    "email address": "email",
    "pledge class": "pledge_class",
    "pledge_class": "pledge_class",
    "pledgeclass": "pledge_class",
    "class": "pledge_class",
}

MAX_LINES = 500


def match_name(name: str) -> str:
    # lowercased, punctuation stripped, spaces collapsed, so "O'Neil,  Pat" and "oneil pat" match
    text = re.sub(r"[^\w\s]", "", name.lower())
    text = text.replace("_", "")
    return " ".join(text.split())


def read_header(cells: list[str]) -> Optional[list[str]]:
    # the field for each column if this line is a header row, otherwise None
    fields = []
    for cell in cells:
        key = " ".join(cell.strip().lower().split())
        if key not in HEADER_NAMES:
            return None
        fields.append(HEADER_NAMES[key])
    if "name" not in fields:
        return None
    return fields


def parse_roster(text: str, existing: Optional[list[RosterEntry]] = None) -> list[dict]:
    # one dict per non-blank line: line, name, email, pledge_class, problem (None if fine)
    lines = [line for line in text.splitlines() if line.strip()]
    rows = []
    fields = ["name", "email", "pledge_class"]
    seen_names = set()
    seen_emails = set()
    for entry in existing or []:
        seen_names.add(entry.match_name)
        if entry.email:
            seen_emails.add(entry.email)
    existing_names = set(seen_names)
    existing_emails = set(seen_emails)

    for index, line in enumerate(lines[:MAX_LINES]):
        cells = next(csv.reader(io.StringIO(line), skipinitialspace=True), [])
        if index == 0:
            header = read_header(cells)
            if header is not None:
                fields = header
                continue

        values = {"name": "", "email": "", "pledge_class": ""}
        for field, cell in zip(fields, cells, strict=False):
            values[field] = cell.strip()

        name = " ".join(values["name"].split())[:100]
        email = values["email"].lower()[:254]
        pledge_class = values["pledge_class"][:40]
        key = match_name(name)

        problem = None
        if not key:
            problem = "No name"
        elif email and not EMAIL_RE.match(email):
            problem = "Email doesn't look right"
        elif key in existing_names:
            problem = "Already on the roster"
        elif key in seen_names:
            problem = "Listed twice"
        elif email and email in existing_emails:
            problem = "That email is already on the roster"
        elif email and email in seen_emails:
            problem = "Email listed twice"

        if problem is None:
            seen_names.add(key)
            if email:
                seen_emails.add(email)
        rows.append({"line": line.strip()[:200], "name": name, "email": email, "pledge_class": pledge_class, "problem": problem})
    return rows


def find_roster_match(session: Session, house_id: int, name: str, email: str) -> Optional[RosterEntry]:
    # 1 an unmatched entry with the same email
    # 2 exactly one unmatched entry with the same name, and only if that entry has no email
    # 3 nothing, so the chair approves them
    unmatched = session.exec(
        select(RosterEntry).where(RosterEntry.house_id == house_id, RosterEntry.user_id.is_(None))
    ).all()

    email = email.strip().lower()
    for entry in unmatched:
        if entry.email and entry.email == email:
            return entry

    key = match_name(name)
    same_name = [e for e in unmatched if e.match_name == key]
    # an entry with an email belongs to that email, so typing the name alone can't claim it
    if len(same_name) == 1 and not same_name[0].email:
        return same_name[0]
    return None
