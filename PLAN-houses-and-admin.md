# Plan: houses, admin account, join codes, roster, chair handoff

This turns Greek Scholar from "one house, run locally" into an app that holds many houses, run by one site admin (the owner). Every decision below was made with the owner. Don't reopen them; if something truly doesn't work, stop and ask.

## Before you start

1. **There is a lot of uncommitted work in this checkout** that this plan builds on: the clean modern UI redesign (sidebar, `style.css`, `app.js`), the house timezone fix (`backend/clock.py`, `house_now()`), and the pledge class list built from today's date (`pledgeClassOptions` in `app.js`). If you are in a fresh worktree or branch and `backend/clock.py` doesn't exist, **stop and ask the owner to commit that work first**.
2. Read `DESIGN.md` and `README.md`. This plan changes several things in them, and you'll update both at the end.
3. Run the backend tests (`cd backend`, then `.venv\Scripts\python -m pytest -q`) and make sure they pass before changing anything.
4. Work on a new branch, for example `houses-and-admin`. **Don't commit or push unless the owner asks.** When the owner wants it merged, walk them through opening a pull request first.

## Code conventions (the owner's rules)

- **No ternary or conditional expressions.** No `x ? a : b` in JS and no `a if cond else b` in Python. Use plain if/else.
- **Comments are all lowercase, very simple, no trailing period.** Example: `# only the chair of this house can see this`
- Match the existing style: plain HTML/CSS/JS, no frameworks, no build step. Set text with `textContent`, never `innerHTML`, for anything a user typed.
- Every new page uses the existing sidebar layout (`renderHeader` in `app.js`) and the classes in `style.css`.
- No Claude co-author trailer on commits.

## Decisions (locked)

| Topic | Decision |
|---|---|
| Admin | One admin account, the owner's. Created only by a server command, never through sign-up. Doesn't belong to any house. Sees and edits everything in every house. |
| Admin login | Same login page. Admin lands on an admin dashboard. **Two-step login (authenticator app code) is required** for the admin. |
| Threat model | No need to protect against a bad admin (the owner is the only admin). **Do protect against outside attackers.** |
| Passwords | Never visible to anyone (bcrypt hashes). Admin can **set a temporary password**. The user must change it at next login. |
| See what users see | **Read-only View-as.** Admin sees the app exactly as a user does, with a banner. Every write is blocked on the server. |
| New house | Admin creates the house and its first chair in one form. The chair gets a **temporary password** that the admin sends them. |
| Join code | One code per house. The chair can turn it off or make a new one. |
| Roster | The chair pastes a list of names (optionally email and pledge class, CSV text also accepted). Sign-ups that match a roster entry get in right away. |
| Not on the roster | **Pending** until the chair approves. A pending user sees only a "waiting for approval" screen. **Rejected means the account is deleted.** |
| Chairs | A chair is **a member with chair permission**. They add classes, submit grades and see their own history like everyone else. |
| Chairs per house | **One** for now (see Future work for limited roles). |
| Handoff | The chair picks a member and clicks "Make chair". The new chair gets the permission, and the old chair goes back to being a regular member. Admin can also do it. |
| Accounts | One house per account. Any email works (not just school emails). |
| Consent | The sign-up consent text also says the site admin can see their data. |
| Deleting a house | Deactivate (hidden, data kept, nobody in it can log in) by default. Permanent delete only after typing the house name. |
| Local data | Wipe `grades.db` and reseed. No migration needed, since nothing is deployed. |
| Out of MVP | Reminder emails, "copy reminder message" button, school-email check, self-serve house sign-up |

## Roles and permissions

| Who | Stored as | Can do |
|---|---|---|
| Member | `role = "member"`, `is_chair = false`, `house_id` set | Their own classes, submissions and history, in their own house |
| Chair | `role = "member"`, `is_chair = true` | Everything a member can, **plus** every chair tool for **their own house only** |
| Admin | `role = "admin"`, `house_id = null` | Every admin page, plus every chair tool in **any** house (by picking a house) |

**Backend dependencies** (replace the current ones in `auth.py`):
- `require_house_member` replaces `require_member`. Any active member of a house, chair included. Admin is refused here, since the admin has no grades of their own.
- `require_chair` checks `is_chair` for a member, or `role == "admin"`. It returns the **acting house**:
  - for a chair, `user.house_id`
  - for the admin, the house id sent in an `X-House-Id` header (required, 400 if missing or unknown)
- `require_admin` is admin only.
- **Every chair route that takes a member id, week id, course id, note id or mute id must check that row belongs to the acting house.** Return 404, not 403, so ids in other houses can't be probed. This is the most important security rule in the plan, so add tests for it (see Tests).

**A chair acting on themselves.** Since the chair is now also a member:
- The chair shows up in their own members table like any member.
- The chair **can't** correct their own grades, mute their own flags, add notes about themselves, or deactivate or delete themselves (400 with a plain message). The admin can.

## Data model changes

Wipe `backend/grades.db` and reseed. Update `check_schema` in `database.py` so its message still makes sense.

**New table: House**

| Field | Notes |
|---|---|
| id, name, school | name like "Pi Kappa Phi, Delta Chi" |
| join_code | unique, 8 characters from an unambiguous alphabet (no 0/O/1/I/L), shown as `7Q2F-K9MX`, matched without case or dash |
| join_enabled | bool, default true |
| active | bool, false when the admin deactivates the house |
| grade_entry | moves here from `HouseSettings` (`percent` for now). Delete the `HouseSettings` table. |
| created_at | `house_now()` |

**User changes**

| Field | Notes |
|---|---|
| house_id | foreign key, null only for the admin |
| role | `member` or `admin` (no more `chair` value) |
| is_chair | bool, default false |
| status | `pending`, `active` or `inactive`. Replaces the `active` bool. Update every place that reads `user.active`. |
| must_change_password | bool, set when the admin sets a temporary password, cleared when the user picks a new one |
| last_login_at | set on each successful login, shown on admin pages |
| totp_secret, totp_enabled | admin two-step login (see Admin account) |

**New table: RosterEntry**

| Field | Notes |
|---|---|
| id, house_id | |
| name, match_name | `match_name` is lowercased, trimmed, punctuation stripped, spaces collapsed |
| email | optional, lowercased |
| pledge_class | optional |
| user_id | null until someone signs up and matches |
| created_at | |

**New table: LoginAttempt** (for rate limiting): key (ip plus email), failed_count, window_start, locked_until. An in-memory dict is fine instead if you prefer, but it resets on restart. Note the choice in DESIGN.md.

**Add `house_id`** to: `Term`, `GradeScale`, `FlagRule` (its `kind` is unique **per house** now, not globally), and `AuditLog` (nullable, so admin-only actions can log without a house). Course, Week, Submission, ClassGrade, Screenshot, FlagMute and Note reach their house through their user or term, so they don't need it. Check the house through the parent row when scoping.

**Defaults per house:** `ensure_defaults()` currently makes one global grade scale and set of flag rules. Change it to `create_house_defaults(session, house)` and call it when a house is created.

**House-wide queries to scope** (each needs the acting house):
- `current_term(session)` in `tracking.py` becomes `current_term(session, house_id)`
- `load_scale` in `grading.py`
- flag rule loading in `chair_routes.py` and `manage_routes.py`
- the member list query (`select(User).where(User.role == "member")`), which now filters by house and status, and includes the chair
- terms list and create, pledge classes, weekly stats, settings routes, `/settings/house`, `/weeks`
- `/screenshots/{id}`: the owner, the chair of that member's house, or the admin

Grep for every `select(` in `backend/` and decide for each one whether it needs a house filter. Don't rely on this list alone.

## Features

### 1. Admin account and two-step login

- **`backend/create_admin.py`** (CLI): asks for an email and password (with `getpass`), creates the admin, then sets up two-step login. It generates a TOTP secret with `pyotp` (add to `requirements.txt`) and prints the `otpauth://` link plus a QR code in the terminal (the `qrcode` package's terminal output is fine) for the owner to scan into an authenticator app. It then asks for one code to confirm before saving.
- The same script with `--reset-password` or `--reset-2fa` handles a locked-out owner.
- **Login flow for the admin:**
  1. `POST /login` with a correct email and password for a TOTP-enabled account returns `{ "needs_code": true, "login_ticket": "..." }`, where the ticket is a short JWT (5 minutes, `purpose: "totp"`), instead of a token.
  2. `POST /login/code` with `{ login_ticket, code }` returns the normal token.
  3. Frontend: the login form shows a "6-digit code" step when `needs_code` comes back.
- Admin tokens last **8 hours**, versus 24 for everyone else.
- For dev only: `seed.py --sample` creates `admin@test.com` / `admin123` **without** two-step login, and prints a warning that it's for local testing only. `create_admin.py` always requires two-step login.

### 2. Rate limiting (all accounts)

- Five failed logins for the same email from the same IP inside 15 minutes locks that pair for 15 minutes. Admin accounts lock after **three**. Show the same "Wrong email or password" message either way, plus "Too many tries, wait 15 minutes" when locked.
- Wrong two-step codes count as failures too.
- `GET /join/{code}` is limited to 20 per IP per 10 minutes, so join codes can't be guessed.
- Keep the existing timing trick (a dummy bcrypt check for unknown emails).

### 3. Temporary passwords and changing your password

- Admin: `POST /admin/users/{id}/temp-password`. The server generates a readable temp password (like `river-lamp-42`), saves its hash, sets `must_change_password`, and returns the temp password **once** in the response. Never store or log it in plain text. The admin page shows it with a copy button.
- While `must_change_password` is true, every route except `/me`, `/change-password` and logout returns 403 `{"detail": "...", "code": "must_change_password"}`. The frontend sends the user to `change-password.html` whenever it sees that code.
- `POST /change-password` (any logged-in user): current password plus new password (same 8 to 72 byte rules). Add a "Change password" link in the sidebar user area for everyone.

### 4. Admin pages

The admin's sidebar shows: **Houses**, **Users**.

**`admin.html` (Houses):**
- Table: house name, school, chair, member count, pending count, join code (on/off), active.
- A "New house" button opens a form: house name, school, chair name, chair email. On submit:
  - creates the house, its defaults and a join code
  - creates the chair (`is_chair = true`, `status = active`, `must_change_password = true`) with a generated temp password
  - shows the temp password once, with a copy button and the line "Send this to the chair. They'll pick their own password when they log in."
- Clicking a house opens `admin-house.html`.

**`admin-house.html` (one house):**
- Header: name, school, active badge. Buttons: Edit (name, school), Deactivate or Reactivate, Delete (type the house name to confirm, like member delete; also deletes the house's screenshot files).
- Join code card: the code, on/off toggle, "New code" button.
- Chair card: who the chair is, and a "Change chair" picker (uses the same handoff logic as feature 8).
- Members table: name, email, pledge class, status, last login, with a "View as" button and an edit link to the user page.
- **"Open chair dashboard"** stores the house id in `sessionStorage` (`gs_admin_house`) and opens `chair.html`. `api.js` adds `X-House-Id` to every request while it's set, and the sidebar shows the chair links plus "Back to admin". The chair pages need no other changes.

**`admin-users.html` (all users):**
- Search by name or email, filter by house, role and status.
- The user page lets the admin edit name, email (must stay unique), pledge class, status and chair (through handoff). It also has "Set temporary password" and "View as" buttons, and shows created date and last login.
- **No moving users between houses** in this MVP. Their classes and grades belong to the old house's terms. Show house as read-only.

Every admin write goes into `AuditLog` with the admin as the actor. This is for history and debugging, not to police the admin.

### 5. Read-only View-as

- `POST /admin/view-as/{user_id}` (admin only, target must be a house member) returns a token with `sub` set to the target, `viewer` set to the admin id, `read_only: true`, lasting 1 hour. It writes a `view_as` audit row.
- `get_current_user` reads those claims. A dependency on every router (or one middleware) **rejects any request that isn't GET** while `read_only` is set, with 403 "Read-only view". Do this on the server, so a crafted request can't get through even if a button is missed.
- Frontend: keep the admin's own token under a separate `sessionStorage` key while viewing. Show a fixed banner on every page: "Viewing as Alex Carter (read only) · Exit". Exit throws away the view token and goes back to the admin page. Disable the save and submit buttons while viewing so it's clear, but the server is what actually enforces it.
- Change the "chair never logs in as a member" section in DESIGN.md: chairs still never can, and the admin's read-only View-as is the one exception, explained there.

### 6. Join code and sign-up (Phase 3)

The new sign-up flow on `index.html`:
1. **"Join your house"**: enter the join code, then `GET /join/{code}`. It returns `{ house_name, school }` or 404 "That code doesn't work. Check with your scholarship chair." (also 404 when `join_enabled` is false or the house is inactive).
2. Show **"Joining Pi Kappa Phi, Delta Chi"** at the top, then the form: name, email (any email), password, pledge class (the existing `pledgeClassOptions` dropdown), consent checkbox. New consent text: "I agree to share my grades, and the Canvas screenshots I upload with them, with my house's scholarship chair and the Greek Scholar site admin."
3. `POST /register` now takes `join_code`. The server checks the code again, then matches the roster (feature 7):
   - match: `status = active`, link the roster entry, and use the roster's pledge class if it has one
   - no match: `status = pending`
4. **Active:** go to `classes.html?welcome=1`, which shows "Add your classes for this term" with a short line about why, then a "Done" button. Then a done screen (or banner on `submit.html`): "You're all set. Grades are due every Sunday at 11:59 PM." Use the real due day and time from the current term.
5. **Pending:** go to `waiting.html`: "Waiting for your chair to approve you. You'll be able to log in and add your classes once they do." Every route except `/me` and logout returns 403 `code: "pending"` for pending users, and the frontend sends them back to `waiting.html`.

Week statuses already treat weeks due before someone's `created_at` as `not_member`, so late joiners aren't marked missing for old weeks. Approval doesn't change `created_at`, so check that a member approved days later isn't marked missing for weeks before approval. If they would be, add an `approved_at` and use it.

### 7. Roster (option B)

- New chair page **`roster.html`** (sidebar link "Roster" for chairs):
  - A textarea: "Paste your roster, one person per line." Accepts `Name`, `Name, email`, `Name, email, pledge class`, or CSV text with a header row (`name,email,pledge class` in any order, case doesn't matter).
  - **Preview before saving**: a table of what was read, with problem lines marked (blank name, duplicate name, bad email). Then "Add N people".
  - A roster table: name, email, pledge class, and **joined** (linked user name), **pending** (a pending user picked this entry) or **not started**. Each row has a remove button. Removing an entry never touches the user.
- **Matching at sign-up** (backend, one function with tests):
  1. If an unmatched roster entry has the same email (case doesn't matter), match it.
  2. Otherwise, if **exactly one** unmatched entry has the same `match_name`, match it.
  3. Otherwise (no match, or two entries with the same name), the user is pending.
- **Pending approvals** card on `chair.html`, shown only when there are any: each pending person's name, email, pledge class and sign-up date, with **Approve** (optionally pick which roster entry they are from a dropdown of unmatched entries) and **Reject** (confirm dialog, deletes the account). Both go in the audit log.
- Routes: `GET/POST /roster`, `DELETE /roster/{id}`, `POST /roster/preview` (parses without saving), `GET /pending`, `POST /pending/{id}/approve`, `POST /pending/{id}/reject`.

### 8. Who's joined card (Phase 4)

On `chair.html`, above the house trend card while the roster isn't fully joined:
- **"38 of 52 joined · 6 pending · 8 not started"**
- Joined is roster entries linked to active users. Pending is pending users. Not started is roster entries with nothing linked.
- A "Show who" toggle lists the not-started names, and a link goes to the roster page.
- No reminder messages or emails.

### 9. Chair handoff (Phase 5)

- On `member.html` (chair view), a **"Make chair"** button for active members. A confirm dialog says: "Make Jordan Lee the scholarship chair? You'll go back to being a regular member and lose access to the chair tools."
- `POST /members/{id}/make-chair`: in one transaction, set the target's `is_chair = true` and the current chair's `is_chair = false`. Write one audit row (`handoff`, old and new chair names). The old chair's next request no longer has chair access, since permissions are read from the database on every request. Their frontend should then send them to `submit.html`. Handle a 403 on chair pages by sending a former chair home.
- Admin version: the "Change chair" picker on `admin-house.html` calls `POST /admin/houses/{id}/chair` with the same logic. It also works when the house has no chair.
- Keep the "one chair per house" rule in one place, so allowing more chairs later is one change.

### 10. Sidebar and navigation

- **Member:** Submit, My classes, History (as now).
- **Chair:** the member links, then a small "Chair" group label, then Members, Roster, Settings.
- **Admin:** Houses, Users. While "Open chair dashboard" is active, also show the chair group plus "Back to admin".
- Show the **house name** under the logo for members and chairs.
- `homeFor(user)`: admin goes to `admin.html`, pending to `waiting.html`, `must_change_password` to `change-password.html`, chair to `chair.html`, member to `submit.html`.
- `requireRole` in `app.js` needs to understand the new roles. A chair passes `requireRole("member")` checks.

## API summary (new or changed)

| Method | Endpoint | Who |
|---|---|---|
| POST | `/login` | anyone (can return `needs_code`) |
| POST | `/login/code` | anyone with a login ticket |
| POST | `/change-password` | logged-in user |
| GET | `/join/{code}` | anyone (rate limited) |
| POST | `/register` | anyone with a join code (changed) |
| GET, POST, DELETE | `/roster`, `/roster/{id}`, `/roster/preview` | chair |
| GET, POST | `/pending`, `/pending/{id}/approve`, `/pending/{id}/reject` | chair |
| GET | `/house` | member or chair: name, school, and for the chair the join code and toggle |
| POST | `/house/join-code` (new code), `/house/join-enabled` | chair |
| POST | `/members/{id}/make-chair` | chair |
| GET, POST | `/admin/houses` | admin |
| GET, PATCH, DELETE | `/admin/houses/{id}` | admin |
| POST | `/admin/houses/{id}/deactivate`, `/reactivate`, `/chair`, `/join-code` | admin |
| GET | `/admin/users` (search and filters) | admin |
| GET, PATCH | `/admin/users/{id}` | admin |
| POST | `/admin/users/{id}/temp-password` | admin |
| POST | `/admin/view-as/{id}` | admin |
| (all chair routes) | with `X-House-Id` header | admin |

## Seed data (`seed.py`)

`python seed.py` with no flags: nothing but the tables (production uses `create_admin.py`, and the admin creates houses).

`python seed.py --sample`:
- dev admin `admin@test.com` / `admin123` (no two-step login, print a warning)
- **House A, "Pi Kappa Phi, Delta Chi"** (join code printed): the existing sample members and grades, the existing chair made a member with `is_chair = true` **plus their own classes and weekly grades**, a roster of about 10 names (7 matched, 3 not started), and 1 pending user
- **House B, "Sample House"** (a second join code): a chair and 2 members with a few grades, so isolation between houses can be tested by hand
- Print every login, both join codes, and the dev admin warning at the end.

## Tests to add (`backend/tests/`)

Keep every existing test passing. Update them for the new roles and fixtures (houses, `is_chair`, `status`). Add:

- **House isolation:** a chair of house A gets 404 for house B's members, history, notes, mutes, grade corrections, screenshots and log. A member of house B can't see house A's weeks or terms. The admin can see both only with `X-House-Id`.
- Admin routes refuse members and chairs (403).
- Admin login: password alone isn't enough when two-step is on, a wrong code fails, a right code works, and the ticket expires.
- Rate limiting: lockout after the limits, and lockout messages don't reveal whether an email exists.
- Temp password: the response shows it once, the hash is stored, `must_change_password` blocks other routes, and changing the password clears it.
- View-as: GET works, every POST/PUT/PATCH/DELETE is refused with a view-as token, and it's logged.
- Join and register: wrong or disabled code fails. A roster email match and a single name match come out active. No match, or a duplicate name, comes out pending.
- Pending users are blocked from everything except `/me`. Approve activates (and links the roster entry). Reject deletes.
- Roster parsing: plain names, `name, email`, CSV with a header in a different order, blank lines, duplicates.
- Handoff: the new chair has access, the old chair loses it on the next request, and only one chair per house exists afterward. The admin handoff works with no current chair.
- A chair can submit their own grades, and can't correct or mute their own.
- Creating a house makes its defaults (grade scale, flag rules) and a unique join code. Permanent house delete removes its users, data and screenshot files.

## Docs to update at the end

- `DESIGN.md`: overview (many houses, one admin), roles table, data model, new routes, the security section (admin, two-step login, rate limiting, house isolation, View-as as the one impersonation exception, temp passwords), sign-up flow, roster, handoff. Move done items out of Future work.
- `README.md`: setup now uses `python create_admin.py` for real use and `python seed.py --sample` for local testing. List the sample logins and join codes.

## Build order

Do these in order. Run the tests at the end of each step, and do a quick browser check where it changes pages. The owner uses the dev-workflow MCP (`open_greek_scholar_workflow`), which runs the backend on :8000 and the frontend on :5500.

1. **Houses in the data model and scoping:** House table, `house_id` everywhere above, `status` replacing `active`, per-house defaults, every query scoped, `X-House-Id` for the admin, seed with two houses, isolation tests. Existing chair and member features should work exactly as before, now inside a house.
2. **Chairs are members:** `is_chair`, the new permission dependencies, chairs submitting their own grades, the self-action limits, the sidebar chair group.
3. **Admin account and security:** `create_admin.py`, two-step login, rate limiting, temp passwords, the change-password page and its block.
4. **Admin pages:** houses list, create house plus chair, house page, users page, "Open chair dashboard".
5. **Join code, sign-up, roster, pending, who's joined.**
6. **Handoff**, for both the chair and the admin.
7. **Read-only View-as.**
8. **Docs, then a full browser pass:** sign up a new member with the House A code (roster match goes straight to classes), sign up someone not on the roster (pending, then approve as chair), hand off the chair, log in as admin (with the dev account), create a third house, log in as its chair with the temp password, and View-as a member. Check phone width too.

## Future work (not in this plan)

- **Limited chair roles:** more than one chair per house, plus restricted roles such as an assistant who can see everything but can't correct grades, mute flags or change settings. Keep the permission checks in one place so this is a small change.
- Reminder emails before deadlines and for missing weeks. Password reset by email.
- Per-house time zone (today `clock.py` uses one `HOUSE_TZ` for every house).
- Moving a member between houses.
- Self-serve house sign-up.
- QR code for the join code. Per-house colors and logo.
- Reading Canvas screenshots with OCR (Tesseract) to flag typed grades that don't match.
