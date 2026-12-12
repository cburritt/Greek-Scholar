# Greek Scholar — Design Doc

## Overview

A web app for a fraternity or sorority scholarship program. Every week, members submit their current grade in each of their classes. The scholarship chair sees everyone's grades, how they change week to week, and flags for members who need attention.

One site holds **many houses**, run by **one site admin** (the owner). Each house has one scholarship chair, its own members, terms, grading scale and flag rules, and can't see any other house. Nothing is deployed yet; it runs locally.

## How it works

1. The site admin creates the house and its first chair. The chair pastes the house **roster** and shares the house's **join code**; members sign up with it (see Sign-up and roster).
2. The chair sets up a **term**: first day, last day, and the weekly due day and time (e.g. Sundays at 11:59pm, in the chapter's time zone). Every week of the term is generated up front.
3. Each member adds **their classes** for the term (course code, credits). They can add or drop classes at any time. A week's form asks for every current class, plus any class that was dropped *after* that week's deadline, so a class dropped late in the week still gets its grade.
4. Each week, the member enters a **current % for every class**. The app turns those into letter grades and a credit-weighted GPA using the house's grading scale.
5. A member can only submit or update the **current week**: the newest week that has started. Once the next week starts, the old one is closed, even to updates. A submission made after the deadline but while the week is still the current one counts for that week and is marked **late**. With the usual setup, where the deadline is on the last day of the week, the next week starts right after the deadline, so late can only happen on a term's last week.
6. Once a deadline passes, members who haven't submitted are marked **missing**, and a missed week stays missing for good, so the chair always sees that nothing came in that week.
7. The chair decides which **flags** apply and what their thresholds are.
8. Members can see their own history. The chair can see everyone's.

## Roles

| Role | Can do |
|---|---|
| **Member** | Sign up with a join code, manage their classes, submit weekly grades, view their own history |
| **Chair** | A member with chair permission (`User.is_chair`). Everything a member does with their own grades, plus: the members table, member history and house trends; terms, flag rules and the grading scale; mute flags, correct grades, keep notes, edit, deactivate or delete members; the roster, join code and pending approvals; hand the chair to someone else |
| **Site admin** | Every house: create, edit, deactivate or delete houses, pick a house's chair, see and edit every user, set temporary passwords, open any house's chair dashboard, and read-only View-as any member. `User.role = "admin"`, not in any house. |

There is **one chair per house** for now. The rule lives only in `backend/chairs.py` (`MAX_CHAIRS`), so allowing more later is one change. Permissions are read from the database on every request, so a handoff or deactivation takes effect on the very next request.

A chair can't use the chair tools on themselves: they can't correct their own grades, mute their own flags, see or keep notes about themselves, or deactivate, delete or hand off to themselves. The admin can do those for them.

A sign-up who wasn't on the roster is **pending** until the chair approves them. A pending user sees only a "waiting for approval" page; every route except `/me` returns 403 with `code: "pending"`.

## Tech stack

| Piece | Choice | Why |
|---|---|---|
| Backend | Python, FastAPI | Minimal, built-in `/docs` page for testing (only served with `GS_DEV=1`) |
| Database | SQLite via SQLModel | Single file, one class is both table and schema |
| Auth | bcrypt password hashes + JWT tokens, TOTP (`pyotp`) two-step login for the admin | Simple, and the one account that sees every house gets a second factor |
| Frontend | Plain HTML/CSS/JS | No build step |
| Charts | Chart.js (CDN) | Simple line and bar charts |

## Data model

Every house-owned row has a `house_id`, and every query is scoped to the house of the person asking (see Security).

| Table | Fields | Notes |
|---|---|---|
| **House** | name, school, join_code, join_enabled, active, grade_entry, created_at | `join_code` is 8 characters from a set with no look-alikes (no 0/O, 1/I/L), shown as `XXXX-XXXX`. `active` false hides the house and logs out everyone in it. `grade_entry` is `percent` for now, `letter` later. |
| **User** | house_id, name, email, password_hash, role, is_chair, pledge_class, created_at, approved_at, status, must_change_password, last_login_at, totp_secret, totp_enabled, totp_last_step, token_version | `role` is `member` or `admin` (the admin has no house). `status` is `pending`, `active` or `inactive`. `approved_at` (or `created_at` if later) is when they became a member, so weeks due before that don't count as missing. `totp_*` is the admin's two-step login. `token_version` goes up when the password changes, which ends older sessions. |
| **RosterEntry** | house_id, name, match_name, email, pledge_class, user_id, created_at | the chair's list of who should join. `match_name` is the name lower-cased with extra spaces and punctuation removed. `user_id` is set once someone joins as that entry. |
| **LoginAttempt** | key, failed_count, window_start, locked_until | rate limiting for logins and join-code lookups (see Security) |
| **LoginTicket** | jti, user_id, wrong_codes, closed, expires_at | one per two-step login, so a ticket works once and takes at most 5 wrong codes (see Security) |
| **Term** | house_id, name, start_date, end_date, due_weekday, due_time | `due_weekday`: 0 = Monday … 6 = Sunday |
| **Week** | term_id, number, start_date, due_at | generated when the term is created |
| **Course** | user_id, term_id, code, name, credits, dropped_at | dropping sets `dropped_at` instead of deleting, so past weeks keep the class |
| **Submission** | user_id, week_id, submitted_at, updated_at | one per user per week. `submitted_at` is the *first* submit time and decides late. |
| **ClassGrade** | submission_id, course_id, percent, letter, corrected_at, corrected_by | percent schools fill `percent`, letter schools would fill `letter`. `corrected_*` is set when the chair corrects it. |
| **FlagMute** | user_id, week_id, kind, course_id, label, reason, muted_by, created_at | see Chair management |
| **Note** | user_id, week_id, author_id, text, created_at, updated_at | chair and admin only |
| **AuditLog** | house_id, actor_id, action, target_user_id, week_id, course_id, detail, old_value, new_value, reason, created_at | the change log. `house_id` is null for admin actions that aren't about one house. |
| **Screenshot** | submission_id (unique), file_name, content_type, size, uploaded_at | the Canvas screenshot for a week. The file is in `backend/uploads/`. |
| **GradeScale** | house_id, letter, min_percent, points | editable by the chair |
| **FlagRule** | house_id, kind, threshold, enabled | editable by the chair, unique per house + kind |

Creating a house also creates its default grading scale and flag rules. Deleting a house removes every row that belongs to it, and its screenshot files.

When a user is deleted, the notes, mutes and corrections they made on *other* members are kept, with the author shown as "Deleted user".

GPA is never stored. It is calculated from the class grades, the course credits and the current scale, so editing the scale updates every week.

### Current term

Each house has its own terms. The current term is the house's **newest term that has started**. That way the chair can set up next term early without hiding this one. If only future terms exist, the soonest one is used.

### Week status

For each member and week:

| Status | Meaning |
|---|---|
| `on_time` | submitted before the deadline |
| `late` | submitted after the deadline |
| `missing` | deadline passed, nothing submitted |
| `open` | not due yet, nothing submitted |
| `not_member` | the week was due before they became a member (made their account, or were approved if they waited) |

### Time zone

All deadlines and timestamps are in the **chapter's time zone**, not the server's. It is set by `HOUSE_TZ` (default `America/Chicago`, Central), and can be changed with an environment variable of the same name. `backend/clock.py` has `house_now()` and `house_today()`, and every "now" in the backend comes from them, so a server running in UTC still marks a Sunday 8pm submission on time and doesn't mark anyone missing until 11:59pm chapter time has passed. Times are stored without a zone attached, and are all chapter time. Login token expiry is the one exception: it uses UTC, which is right for tokens.

## Grading

Members enter a percent for each class (0–120, to allow extra credit). The default scale:

| Letter | Min % | Points |
|---|---|---|
| A | 90 | 4.0 |
| B | 80 | 3.0 |
| C | 70 | 2.0 |
| D | 60 | 1.0 |
| F | 0 | 0.0 |

GPA = sum(points × credits) / sum(credits).

The scale is a table, so +/- grades just mean adding rows (A-, B+, …). Saving a scale is rejected unless:
- some row starts at 0
- letters and minimums are unique
- a higher cutoff is never worth fewer points

**Planned:** schools that only give letter grades. `House.grade_entry = "letter"` would make the submit form show a letter dropdown, and fill `ClassGrade.letter` instead of `percent`. GPA math already goes letter → points, so it works the same way.

## Flags

Flags are calculated whenever a week is loaded, so changing a rule updates the whole term right away. Each rule can be turned on or off, and its threshold edited, in Settings.

| Kind | Default | Triggers when |
|---|---|---|
| `missing` | on | the week is missing |
| `late` | on | the week was submitted late |
| `gpa_below` | 2.5 | GPA for the week is below the threshold |
| `class_below` | 70% | any class is below the threshold |
| `gpa_drop` | 0.3 | GPA dropped at least this much since the member's previous submitted week |
| `class_drop` | 10% | a class dropped at least this much since the member's previous submitted week (only compares classes in both weeks) |
| `missed_in_row` | 2 | this many missing weeks in a row, ending at this week |

Members never see flags.

### GPA change

A week's GPA **change** (and each class's change) compares it with the member's **previous submitted week**, not just the week before. If they missed week 3, week 4 is compared with week 2, so a missed week can't hide a drop from `gpa_drop` or `class_drop`. A week with no submission has no change.

### Latest GPA

The members table always shows each member's **most recent GPA**, even when the chosen week has nothing in it. If the chosen week has no submission, the row's `gpa`, `gpa_change` and class grades come from the member's newest submitted week up to the chosen one, and `gpa_week` says which week that was (null if they've never submitted). The row's `status`, `flags` and 📷 still come from the chosen week, so a missed week still says missing. Sorting by GPA or change uses these filled-in values. The table shows a small muted "from wk N" next to the GPA when it comes from an earlier week.

The house **Avg GPA** (`/stats/weekly`, shown in the dashboard tile and the house trend line) works the same way: for each week it averages every member's latest recorded GPA up to that week, so it never goes blank on a week where nobody has submitted yet. Members who have never submitted aren't counted. It is only empty before anyone has sent any grades. The on time, late and missing counts are still just for that week.

The history pages (`history.html` for the member, `member.html` for the chair) show a **Current GPA** summary at the top: the latest submitted GPA, its change, and which week it's from. It's worked out in the page from the history the page already loads, so there is no extra endpoint, and GPA is still never stored.

## Chair management

Every management action is done **as the chair** (or the admin from the chair dashboard), through chair-only routes, and is written to the **change log**. The chair never logs in as a member. Every week still has to be submitted; there is no "excused" status.

### Mute a flag

The chair can mute **one flag on one member's week**, with a reason. Example: mute "PHYS 213 below 70%" on week 8 because the member was sick.

- A mute matches the flag's `kind` plus, for class flags, its `course_id`. Muting "PHYS 213 below 70%" doesn't mute "MATH 221 below 70%".
- A muted flag still appears on the member page, grayed out with the reason, so the history is visible.
- A muted flag is skipped by the "Any flag" and per-flag filters, and doesn't give the row a red edge.
- **Status never changes.** A missing week stays missing in the table and in the house missing count.
- `missed_in_row` is muted only on the week it was muted on. If the streak keeps growing, it shows up again the next week, so a mute can't hide a growing problem.
- Members never see flags or mutes.

### Correct a grade

The chair can change one class's % on a week **that already has a submission**. A reason is required.

- The chair can't fill in a missing week. That week has to come from the member.
- On-time/late status doesn't change
- The member sees a **"corrected by chair"** marker on that grade, but not the reason
- If the member resubmits that week while it's still the current week, their new values replace the correction, and the marker goes away. The resubmit is logged too.

### Notes

Private chair notes about a member, either general or tied to one week. The chair can add, edit and delete them. Members never see notes.

### Edit a member

The chair can change a member's **name** and **pledge class**. Email and password belong to the member.

### Remove a member

| Action | What happens | Undo |
|---|---|---|
| **Deactivate** | They can't log in, and any token they already have stops working. They're hidden from the members table, stats, pledge class list and flags. All their data is kept, and the chair can still open their page from "Show inactive". | Reactivate |
| **Permanent delete** | Their account, classes, submissions, grades, notes, mutes and change log entries are all erased. The chair must type the member's full name to confirm, and the backend checks it too. One log entry ("deleted a member") is kept, with the reason but no name. | None |

The chair can't deactivate or delete themselves. The admin can, from the chair dashboard or the user page. The admin account can't be deactivated or deleted from the app.

### Change log

Every management action, plus every member resubmit that changes a grade, adds a row. Rows are never edited or deleted, except when the member they're about is permanently deleted.

| Action | Logged values |
|---|---|
| `correct_grade` | week, class, old % → new %, reason |
| `resubmit_grade` | week, class, old % → new % (actor is the member) |
| `mute_flag` / `unmute_flag` | week, flag label, reason |
| `add_note` / `edit_note` / `delete_note` | week (if any), note text |
| `edit_member` | field, old → new |
| `deactivate` / `reactivate` | reason (from the chair), or old → new status (when the admin changes it on the user page) |
| `delete_member` | reason only |
| `handoff` | old chair → new chair |
| `approve_member` / `reject_member` | approving from the chair dashboard or the admin user page (reject keeps no name, since the account is deleted) |
| `add_roster` / `remove_roster` | how many were added / who was removed |
| `new_join_code` / `join_enabled` | |
| `create_house`, `edit_house`, `deactivate_house` / `reactivate_house`, `delete_house`, `temp_password`, `view_as` | admin actions, with the admin as the actor |

Admin actions are logged for history and debugging, not to police the admin.

### New tables and fields

| Table / field | Fields | Notes |
|---|---|---|
| **FlagMute** | user_id, week_id, kind, course_id, label, reason, muted_by, created_at | unique per user + week + kind + course. `label` keeps the flag text, e.g. "PHYS 213 below 70%". |
| **Note** | user_id, week_id (optional), author_id, text, created_at, updated_at | |
| **AuditLog** | actor_id, action, target_user_id, week_id, course_id, detail, old_value, new_value, reason, created_at | `detail` holds a readable label, e.g. a flag label or a field name |
| `User.status` | `pending`, `active` or `inactive` (replaced the old `active` flag) | |
| `ClassGrade.corrected_at`, `corrected_by` | set when the chair corrects a grade | cleared when the member resubmits |

### New chair routes

| Method | Endpoint | What |
|---|---|---|
| POST | `/members/{id}/weeks/{week_id}/mutes` | mute a flag (`kind`, `course_id`, `reason`) |
| DELETE | `/mutes/{mute_id}` | unmute |
| PUT | `/members/{id}/weeks/{week_id}/grades/{course_id}` | correct a grade (`percent`, `reason`) |
| GET / POST | `/members/{id}/notes` | list / add notes |
| PUT / DELETE | `/notes/{note_id}` | edit / delete a note |
| PATCH | `/members/{id}` | edit name, pledge class |
| POST | `/members/{id}/deactivate`, `/members/{id}/reactivate` | remove / bring back (`reason`) |
| DELETE | `/members/{id}` | permanent delete (`confirm_name`, `reason`) |
| GET | `/members/{id}/log` | change log for a member, newest first |

`/members` also gets `include_inactive`, and every member row and flag says whether it is muted.

### Frontend

- **Member page (chair):**
  - **Header:** Edit, Deactivate / Reactivate, and Delete (a dialog where you type the name)
  - **Each week row:** a mute/unmute button on every flag, and "Correct" on submitted weeks
  - **Panels:** Notes (add, edit, delete) and Change log
- **Chair table:** a "Show inactive" checkbox, muted flags shown gray, and an "Inactive" badge
- **Member history:** a ✎ marker on corrected grades

## Sign-up and roster

### Join code

Each house has one join code. The chair sees it on the Roster page and can turn joining off or make a new code (the old one stops working). The admin can do the same from the house page. A code that is wrong, turned off, or belongs to a deactivated house all give the same 404: "That code doesn't work. Check with your scholarship chair." Typing is forgiving: lower case, spaces and dashes are all fine.

### Sign-up

1. **"Join your house"** on `index.html`: enter the code, which calls `GET /join/{code}` and returns the house name and school.
2. The form shows **"Joining Pi Kappa Phi, Delta Chi"**, then name, email (any email), password, pledge class and the consent checkbox: "I agree to share my grades, and the Canvas screenshots I upload with them, with my house's scholarship chair."
3. `POST /register` checks the code again, then looks for a roster match, in this order:
   - the email matches a roster entry's email
   - otherwise, exactly one unclaimed roster entry has the same name (after `match_name` cleanup) **and that entry has no email**. An entry with an email can only be claimed with that email, so someone who knows a listed name can't take that person's spot.
   - otherwise (no match, or two entries with that name) there is no match
4. **Match:** the account is `active`, the roster entry is linked, and the roster's pledge class is used if it has one. They go to `classes.html?welcome=1` ("Add your classes for this term", then Done), and then `submit.html` with "You're all set. Grades are due every Sunday at 11:59 PM." using the term's real due day and time.
5. **No match:** the account is `pending` and they go to `waiting.html`: "Waiting for your chair to approve you."

### Roster

The chair pastes a list into the Roster page. Each line is a name, optionally with an email and a pledge class, separated by commas. CSV text with a header row (`name`, `email`, `pledge class` in any order) also works. **Preview** shows what each line will become, and lines with problems (no name, a bad email, already on the roster, listed twice) are skipped when adding. The page shows each entry as joined, pending, inactive or not started, and the chair dashboard has a "who's joined" card ("8 of 10 joined · 1 pending · 2 not started").

### Pending approvals

The chair dashboard lists pending sign-ups. **Approve** activates the account, sets `approved_at` (so weeks they waited through aren't missing), and can link them to an unclaimed roster entry, which also sets their pledge class. **Reject** deletes the account.

## Chair handoff

On a member's page the chair has **"Make chair"** for active members. The confirm says "Make Jordan Lee the scholarship chair? You'll go back to being a regular member and lose access to the chair tools." `POST /members/{id}/make-chair` gives the new chair the permission and takes it from the old one in one transaction, with one `handoff` log row. The former chair is sent to `submit.html`; if they had another chair page open, its next request gets 403 `code: "not_chair"` and the frontend sends them home.

The admin can pick a chair from the house page (`POST /admin/houses/{id}/chair`). It uses the same `hand_off_chair` in `chairs.py`, and also works when the house has no chair.

## Site admin

There is one admin, the owner. It is made with `python create_admin.py`, never through the app, and always has two-step login.

- **Houses** (`admin.html`): every house with its chair, member counts and join code. "New house" creates the house, its defaults and its first chair in one form, and shows the chair's **temporary password** once.
- **House page** (`admin-house.html`): edit name and school, deactivate / reactivate, permanent delete (type the house name to confirm), the join code, the chair picker, and the members table with "View as" and an edit link. **"Open chair dashboard"** remembers the house in `sessionStorage` (`gs_admin_house`) and opens `chair.html`; `api.js` then sends `X-House-Id` with every request, and the sidebar shows the chair links plus "Back to admin". Every chair route works for the admin this way.
- **Users** (`admin-users.html`, `admin-user.html`): search by name or email, filter by house, role and status. The user page edits name, email, pledge class, status and chair, approves a pending sign-up, sets a temporary password, and has "View as". Users can't be moved between houses.
- **Temporary passwords:** three random words and a two-digit number (like `river-maple-otter-42`, about 29 bits, made with `secrets`), shown once and stored only as a hash. The user must pick a new one at their next login: every route except `/me` and `/change-password` returns 403 `code: "must_change_password"`, and the frontend sends them to `change-password.html`. The admin's own password is reset with `python create_admin.py --reset-password`.
- **Read-only View-as:** see Security.

## API

Every route except login, join and register needs a token. Chair routes also work for the admin with an `X-House-Id` header naming the house (400 if it's missing or unknown).

### Auth
| Method | Endpoint | Description |
|---|---|---|
| GET | `/join/{code}` | the house name and school for a join code, or 404. Rate limited. |
| POST | `/register` | `join_code`, name, email, password, pledge class. Returns token + user, `active` or `pending` (see Sign-up). |
| POST | `/login` | form with `username` (email) + `password`. Returns token + user, or for the admin `needs_code` + a 5-minute `login_ticket`. Rate limited. |
| POST | `/login/code` | the ticket and the 6-digit code from the authenticator app, returns token + user |
| GET | `/me` | the logged in user, with `is_chair`, `status`, `must_change_password` and `house_name` |
| POST | `/change-password` | current and new password. Clears `must_change_password`, logs out every other session, and returns a fresh token + user. |

### Shared (the house's members, and the admin with `X-House-Id`)
| Method | Endpoint | Description |
|---|---|---|
| GET | `/terms/current` | current term, or null |
| GET | `/weeks` | started weeks of the current term, newest first. Members also get their status for each week. |
| GET | `/settings/grade-scale` | the grading scale |
| GET | `/settings/house` | house settings (grade entry mode) |
| GET | `/screenshots/{id}` | the image, only for the member who sent it, their house's chair, or the admin |

### Member (chairs too)
| Method | Endpoint | Description |
|---|---|---|
| GET | `/courses?include_dropped=` | their classes this term |
| POST | `/courses` | add a class (`code`, `name`, `credits`) |
| DELETE | `/courses/{id}` | drop a class (kept for history) |
| GET | `/weeks/{id}/courses` | the classes that belong to that week (see below) |
| POST | `/submissions` | a form with `week_id`, `grades` (JSON: `[{course_id, percent}]`) and `screenshot` (image file), all required. `week_id` must be the current week (the newest started week), or it is rejected with 400 "You can only submit grades for the current week"; this applies to first submissions and resubmits alike. Must include exactly that week's classes. Grades and screenshot are saved together or not at all. Resubmitting needs a new screenshot, replaces the grades and the old image, keeps the original submit time, and logs every changed grade. |
| GET | `/submissions/me` | their history: every week with status, GPA, change, class grades |

### Chair
| Method | Endpoint | Description |
|---|---|---|
| GET/POST | `/terms` | list terms / create a term (weeks are generated) |
| GET | `/members` | one row per member for a week, with `is_chair`. The GPA, change and classes are the member's latest submitted ones up to that week, with `gpa_week` saying which week (see Latest GPA). Params: `week_id` (defaults to newest), `pledge_class`, `status` (`on_time`, `late`, `missing`, `open`, `submitted`), `flag` (a kind or `any`), `sort` (`name`, `gpa`, `change`), `include_inactive` |
| GET | `/members/{id}/history` | one member's weeks with flags |
| GET | `/stats/weekly` | per week: average of each member's latest GPA up to that week (see Latest GPA), on time, late, missing, expected |
| GET | `/pledge-classes` | for the filter dropdown |
| GET/PUT | `/settings/flags` | flag rules |
| PUT | `/settings/grade-scale` | replace the scale |
| POST | `/members/{id}/make-chair` | hand the chair to this member |

The management routes (mutes, corrections, notes, edit, deactivate, delete, log) are listed under Chair management.

### House (chair)
| Method | Endpoint | Description |
|---|---|---|
| GET | `/house` | the house, with its join code |
| POST | `/house/join-code` | make a new join code |
| POST | `/house/join-enabled` | turn joining on or off |
| GET | `/roster` | every entry with its status (joined, pending, inactive, not started), plus counts |
| POST | `/roster/preview` | what pasted text would add, line by line, without saving |
| POST | `/roster` | add the pasted lines that have no problems |
| DELETE | `/roster/{id}` | remove an entry (an account that joined with it is kept) |
| GET | `/pending` | sign-ups waiting for approval |
| POST | `/pending/{id}/approve` | activate, optionally linked to a roster entry (`roster_entry_id`) |
| POST | `/pending/{id}/reject` | delete the account |

### Admin
| Method | Endpoint | Description |
|---|---|---|
| GET/POST | `/admin/houses` | list houses / create a house and its first chair (returns the temporary password) |
| GET/PATCH/DELETE | `/admin/houses/{id}` | house page / edit name, school, join on/off / permanent delete (`confirm_name`) |
| POST | `/admin/houses/{id}/deactivate`, `/reactivate`, `/join-code`, `/chair` | |
| GET | `/admin/users` | search (`q`) and filter (`house_id`, `role`: member, chair or admin, `status`) |
| GET/PATCH | `/admin/users/{id}` | one user / edit name, email, pledge class, status |
| POST | `/admin/users/{id}/temp-password` | set a temporary password, shown once |
| POST | `/admin/view-as/{id}` | a 1-hour read-only token for a house member |

## Frontend pages

| Page | Who | What |
|---|---|---|
| `index.html` | anyone | log in (with the 6-digit code step for the admin), or "Join your house" with a join code and then the sign-up form. The pledge class dropdown is built from today's date, so it never goes out of date: January–May is Spring, June–December is Fall, and it lists next season first, then this season, then back about 4 years (9 options, newest first). It starts on a "Choose your pledge class" placeholder that has to be changed. The backend still takes any pledge class text up to 40 characters. |
| `waiting.html` | pending | "Waiting for your chair to approve you", with a Check again button |
| `change-password.html` | anyone logged in | pick a new password; the only page someone with a temporary password can use |
| `submit.html` | member, chair | always the current week (shown as text, there is no week picker), enter % per class with a live letter + GPA preview, and attach a required Canvas screenshot (file or paste). Shows a banner saying missed weeks were recorded as missed and can't be submitted now, and the screenshot already sent for this week. After sign-up it shows "You're all set". |
| `classes.html` | member, chair | add / drop classes, see dropped ones. After sign-up it opens with "Add your classes for this term". |
| `history.html` | member, chair | Current GPA summary, GPA chart, class grade chart, week-by-week table |
| `chair.html` | chair, admin | pending approvals, who's joined, house trend chart + stats for the week, members table with filters, a 📷 next to members who attached a screenshot, and "from wk N" next to a GPA that comes from an earlier week. Opens on the newest week that is already due. |
| `member.html` | chair, admin | Current GPA summary in the header, one member's charts, week table with flags, 📷 to view each week's Canvas screenshot, and the management tools including Make chair. On the chair's own page the tools are hidden. |
| `roster.html` | chair, admin | join code, paste and preview the roster, every entry with its status |
| `settings.html` | chair, admin | flag rules, grading scale, create a term |
| `admin.html`, `admin-house.html` | admin | houses list, new house, one house (see Site admin) |
| `admin-users.html`, `admin-user.html` | admin | every user, one user |

The sidebar shows the member links for everyone in a house, plus a "Chair" group for the chair, and the house name under the logo. The admin sees Houses and Users, and the chair links while a house's dashboard is open.

On both history pages the "All weeks" table scrolls inside its own box (up to 60% of the screen height), with the header row pinned to the top and the Week column pinned to the left, so the column names stay in view on long terms.

`api.js` has every call to the backend, `app.js` has shared helpers (header, badges, formatting, the View-as bar), and `charts.js` has the charts and history table.

## Project structure

```
scholarship-tracker/
  backend/
    main.py            # app setup, middleware (body size, read-only view-as) and shared routes
    auth_routes.py     # join, register, login, two-step code, me, change password
    member_routes.py   # classes and submissions
    chair_routes.py    # members table, history, stats, terms, settings
    manage_routes.py   # mutes, corrections, notes, edit, deactivate, delete, make chair, change log
    house_routes.py    # join code, roster, pending approvals
    admin_routes.py    # houses, users, temporary passwords, view-as
    chairs.py          # the one-chair rule and handoff
    roster.py          # roster parsing and name matching
    limits.py          # login and join-code rate limits
    cleanup.py         # deleting a user's rows
    audit.py           # writes change log rows
    screenshots.py     # canvas screenshot checks, storage and the image route
    tracking.py        # weeks, statuses, history, flags
    clock.py           # the chapter's time zone (HOUSE_TZ), house_now() and house_today()
    grading.py         # grade scale and gpa math
    models.py          # tables and request/response shapes
    database.py        # sqlite setup, join codes, new house defaults
    auth.py            # hashing, tokens, two-step codes, permission checks
    create_admin.py    # makes or resets the site admin account
    seed.py            # tables, and --sample data
    requirements.txt
    requirements-dev.txt   # adds pytest for the tests
    tests/             # pytest suite, runs against a throwaway database and uploads folder
    uploads/           # screenshot files (git-ignored)
  frontend/
    index.html  waiting.html  change-password.html
    submit.html  classes.html  history.html
    chair.html  member.html  roster.html  settings.html
    admin.html  admin-house.html  admin-users.html  admin-user.html
    api.js  app.js  charts.js  style.css
  serve_frontend.py    # local frontend server that turns off browser caching
  DESIGN.md
  README.md
```

## Security

- **House isolation.** Every route works out the acting house from the logged in user (or, for the admin, the `X-House-Id` header), and every id in a request (member, week, course, note, mute, roster entry, screenshot) is checked against that house. Anything from another house is a 404, the same as if it didn't exist.
- **Outside attackers are the threat.** The owner is the only admin, so the app doesn't try to protect against a bad admin; admin actions are logged for history only.
- Passwords are hashed with bcrypt and never stored, shown or logged in plain text, temporary ones included. They must be 8+ characters and at most 72 bytes (bcrypt's limit).
- **Two-step login for the admin.** After the password, the admin enters a 6-digit code from an authenticator app (TOTP, `pyotp`, one 30-second step of clock drift allowed). The password step returns only a 5-minute ticket that is good for nothing but the code step. Each ticket has a random id kept in the `LoginTicket` table, works **once**, and stops working after **5 wrong codes**. A code can't be used twice either: the 30-second step of the last code that logged in is kept on the user (`totp_last_step`), and any code from that step or earlier is refused. Wrong codes also count toward the login rate limit. Admin tokens last 8 hours. **For now** an admin account without two-step login (like the sample admin from `seed.py --sample`) logs in with just the password. Before real use this should go back to refusing it with 403 unless the backend runs with `GS_DEV=1`. Admins made with `create_admin.py` still always have two-step login.
- **Rate limiting.** Logins: 5 failed tries per IP + email in 15 minutes locks that pair for 15 minutes. That number is the same for **every email**, the admin's, a member's or one that doesn't exist, and so is the message, so neither the count nor the wording shows which emails have accounts or which one is the admin. On top of that, 30 failed tries from one IP across any emails in 15 minutes locks that IP for 15 minutes (same message), so one IP can't try a password on every account. Wrong two-step codes and wrong current passwords on change-password count as failed tries. Join-code lookups: 20 per IP per 10 minutes, and wrong codes at sign-up count too. Once the limit is used up, sign-up is refused before the code is even checked, so the right code waits too and the limit really stops guessing. The counters are kept in the `LoginAttempt` table, not in memory, so restarting the backend doesn't reset them. They are keyed by IP, so many people behind one network share a join-code limit; that's fine for chapter sizes.
- Logging in with a wrong email takes as long as a wrong password, and both give the same message, so you can't tell which emails have accounts. Registering with a used email does say it's taken.
- Tokens are signed with `SECRET_KEY` from the environment, or a random key the backend makes once and keeps in `backend/.secret_key` (git-ignored). Tokens last 24 hours (8 for the admin, 1 for View-as). A token says what it's for (`access` or the login ticket's `totp`), so one can't be used as the other. Access tokens also carry the user's `token_version` as `ver`. Changing your password or getting a temporary password from the admin raises it, so every token made before stops working right away (other tabs and devices are logged out). `/change-password` sends back a fresh token so the tab doing the change stays logged in. A View-as token carries the member's own version. A token with no `exp` or no `sub` is never accepted.
- Deactivated or deleted members, and everyone in a deactivated house, are locked out right away, even if they still have a token
- Sqlite foreign keys are turned on, so rows can't point at deleted data
- Everything the frontend shows is set with `textContent`, never as HTML, so a name or note can't inject script
- Chart.js loads with an integrity hash, so a changed CDN file won't run
- `/docs`, `/redoc` and `/openapi.json` are only served with `GS_DEV=1`, so a real server doesn't publish a map of every route
- `create_admin.py` only prints the `otpauth://` link (which holds the two-step secret) when run with `--show-secret`
- Members agree to share grades and Canvas screenshots with their chair when they sign up
- Screenshots are checked by opening them as images, re-saved to strip hidden data, stored under random names, and only served to their owner, their house's chair and the admin, with headers that stop the browser treating them as anything but an image
- Only the house's chair (and the admin) can see other members' grades. Members can't see flags.
- The backend checks permissions on every route, reading them from the database each time; the frontend checks are only for navigation
- **The chair never logs in as a member.** There is no "log in as" feature for chairs, and there shouldn't be. The chair sees member data only through chair routes (`/members`, `/members/{id}/history`) using the chair's own token, and every management action acts *on* the member, never *as* them.
- **Read-only View-as is the one exception, and only the site admin has it.** `POST /admin/view-as/{id}` gives the admin a token for a house member that lasts 1 hour and carries `viewer` (the admin's id) and `read_only: true`. With it the admin sees the app exactly as that person does, to help with "what am I looking at" questions. A middleware refuses **every request that isn't GET** with 403 "Read-only view" while that token is used, so nothing can be submitted, changed or deleted, even by a hand-made request. The token stops working if the admin account goes away. Each View-as is written to the change log (`view_as`). The frontend keeps the admin's own login aside while viewing, shows a "Viewing as NAME (read only) · Exit" bar on every page, and greys out the save buttons, but the server is what enforces it.
- Each browser tab keeps its own login (`sessionStorage`), so logging into a different account in another tab never changes who the current tab is logged in as. Closing the tab logs out.

## Canvas screenshots

### What's built (MVP)

Every time a member submits or updates a week, they must include a screenshot of their Canvas grades. The chair can open it from that member's page if they want to check it themselves. That's all:
- no processing or reading of the image
- no verify buttons or verification status
- no new flags or settings

**Member, on the submit page:**
- A **required** "Canvas screenshot" file picker under the grade boxes, also accepting paste from the clipboard. The Submit button stays disabled until there's an image.
- **Updating a week also needs a new screenshot**, since the old one wouldn't match the changed grades. The new one replaces the old one.
- The current screenshot for that week shows as a small thumbnail so the member can see what they sent. There's no remove button, because a submitted week always has one.
- A short reminder to crop out student IDs and anything that isn't grades
- **Grades and screenshot are sent together in one request.** The backend saves both or neither, so grades can never be saved without a screenshot.

Chair grade corrections don't need a screenshot. Weeks submitted before this feature was added simply have none.

**Chair, on the member page:**
- A 📷 button on any week that has a screenshot
- Clicking it opens the image in a popup, next to that week's typed grades
- On the members table, a small 📷 next to members who attached one that week, so the chair can see at a glance

### Data

| Table | Fields | Notes |
|---|---|---|
| **Screenshot** (new) | id, submission_id (unique), file_name, content_type, size, uploaded_at | one per submission. The image file is on disk in `backend/uploads/`, not in the database. |

`WeekResult` and `MemberRow` get a `screenshot_id` (or null) so the pages know when to show 📷.

### Routes

| Method | Endpoint | Who | What |
|---|---|---|---|
| POST | `/submissions` | member | **changed:** now a multipart form with the grades (as JSON) **and** the screenshot file, both required. It is rejected without a valid image. |
| GET | `/screenshots/{id}` | that member or the chair | the image |

### Keeping it safe (still needed for the MVP)

- **Checks:** only PNG, JPEG or WebP, checked by opening the image (not by trusting the file extension), 5 MB max. The image's width × height is checked from its header before any pixels are unpacked, and anything over 12 megapixels is refused ("too big"), so a small file that claims a giant size can't use up memory. Requests over 6 MB are refused with 413: right away when the `Content-Length` header says so, and otherwise as soon as more than 6 MB has arrived, so a chunked upload with no length can't get past it. This happens before the login check, so nobody can stream a huge upload to disk.
- **Re-encoding:** each image is re-saved with Pillow, which strips hidden data like location and EXIF
- **Storage:** files are saved under a random name in `backend/uploads/`, which is git-ignored and never served directly
- **Access:** only the member who uploaded it, their house's chair and the admin can open it. The page loads it with the login token, so no public image links exist.
- **Cleanup:** deleting a member deletes their image files, and replacing a screenshot deletes the old file. If saving the grades fails, the new file is deleted too.
- **Consent:** the registration checkbox now mentions that the chair may see Canvas screenshots

### How it was built

1. **Backend:**
   - the `Screenshot` table
   - change `POST /submissions` to take grades + image together, all or nothing
   - add the image route with the checks above
   - add `Pillow`, and `backend/uploads/` to `.gitignore`
2. **Submit page:** required picker and paste, Submit disabled until an image is picked, current thumbnail, crop reminder
3. **Chair:** 📷 button and image popup on the member page, 📷 marker in the members table
4. **Cleanup on member delete,** plus the consent text
5. **Tests:**
   - submitting without an image is rejected and saves nothing
   - updating a week without a new image is rejected
   - a new image replaces the old file
   - a fake image or oversized file is rejected
   - EXIF is stripped
   - another member gets 403, and the chair can view
   - deleting a member removes their files
   - the existing tests still pass
6. **Seed and docs:** a couple of sample screenshots in the seed data, then a browser check and doc update

An existing database doesn't need a reset: the backend creates the new `screenshot` table on startup, and weeks submitted before this feature simply have no screenshot.

`backend/screenshots.py` has the image checks, the file storage and the `GET /screenshots/{id}` route. The submit route lives in `member_routes.py`. Big images are shrunk to 2500 px on the longest side.

### Later, not part of the MVP

- **Chair verify** / "Doesn't match" buttons, logged, with a mismatch flag
- **Spot checks:** randomly pick members to check in person
- **Reading the screenshot** with OCR or an AI vision model, to compare it with the typed grades or fill them in automatically
- **Deleting old screenshots** automatically some time after the term ends

Reading grades straight from Canvas isn't possible right now: K-State blocks student access tokens, and the official route needs university approval. Screenshots can also be edited before they're taken, so they're a check, not proof. The end-of-term transcript is still the real verification.

## Future work

- **Limited chair roles:** more than one chair per house, plus restricted roles such as an assistant who can see everything but can't correct grades, mute flags or change settings. The permission checks are in one place (`auth.py`, `chairs.py`), so this is a small change.
- Letter grade entry and +/- scales for other schools
- Email reminders before the deadline and to members with missing weeks. Password reset by email.
- Per-house time zone (today `clock.py` uses one `HOUSE_TZ` for every house)
- Moving a member between houses
- Self-serve house sign-up
- QR code for the join code. Per-house colors and logo.
- Reading Canvas screenshots with OCR to flag typed grades that don't match
- Exports (CSV / PDF) for nationals
- Transcript verification at the end of the term
- Chair manages the pledge class list
- Postgres and deployment
