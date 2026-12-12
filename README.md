# Greek Scholar

Members submit their class grades every week, and each house's scholarship chair tracks them over the term with filters, flags, and charts. One site holds many houses, run by one site admin.

See [DESIGN.md](DESIGN.md) for the design doc.

## Setup (first time)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

`requirements.txt` includes `pyotp` and `qrcode` for the admin's two-step login.

### For local testing

```bash
python seed.py --sample
```

This makes a dev admin, two sample houses with members, grades and screenshots, a roster and a pending sign-up. It prints every login and both join codes at the end.

The dev admin has no two-step login, so it logs in with just the password. For now the backend doesn't refuse an admin without two-step login, so never use the sample admin on a real server.

### For real use

```bash
python seed.py
python create_admin.py
```

`seed.py` with no flags only makes the tables. `create_admin.py` asks for your email and a password, shows a QR code for your authenticator app (Google Authenticator, 1Password, Authy...), and asks for one code to make sure it works before saving. The admin account always has two-step login. If you can't scan the QR code, run it with `--show-secret` to also print the `otpauth://` link for adding the account by hand (that link contains your secret, so don't share it).

After that, log in as the admin and create each house from the Houses page. Creating a house also makes its first chair and shows a temporary password once, for you to send them. They pick their own password at first login, set up the term in Settings, paste their roster, and share the house's join code with members.

If you lose the password or the phone:

```bash
python create_admin.py --reset-password
python create_admin.py --reset-2fa
```

Both also clear any login lockout on the admin account.

## Run it

Two terminals.

Backend (from `backend/`, with the venv active):

```bash
uvicorn main:app --port 8000
```

For local testing, turn on dev mode first so the API docs are served:

```powershell
$env:GS_DEV = "1"
uvicorn main:app --port 8000
```

Never set `GS_DEV` for real use.

Frontend (from the repo root):

```bash
python serve_frontend.py
```

This is a tiny server that tells the browser not to cache, so code changes show up on a normal reload. (`python -m http.server 5500 --directory frontend` also works, but the browser may keep old copies of the scripts; press Ctrl+Shift+R if a change doesn't show.)

Then open http://localhost:5500

Deadlines use the chapter's time zone, Central by default, and every house uses the same one for now. To use a different one, set `HOUSE_TZ` before starting the backend (and before running `seed.py`), e.g. `$env:HOUSE_TZ = "America/New_York"` in PowerShell. Any IANA zone name works.

With `GS_DEV=1` the API docs are at http://localhost:8000/docs. Without it, `/docs`, `/redoc` and `/openapi.json` are turned off.

## Sample logins

After `python seed.py --sample`:

| Who | Email | Password |
|---|---|---|
| Site admin (no two-step login) | admin@test.com | admin123 |
| **House A, "Pi Kappa Phi, Delta Chi"** | | |
| Chair (Chris Walker) | chair@test.com | chair123 |
| Members | alex, jordan, sam, taylor, morgan, casey @test.com | test123 |
| Deactivated | riley@test.com | test123 |
| Waiting for approval | parker@test.com | test123 |
| **House B, "Sample House"** | | |
| Chair (Dana Brooks) | dana@test.com | chair123 |
| Members | eli@test.com, finn@test.com | test123 |

**Join codes** are made fresh every time you seed, so they're printed at the end of `seed.py --sample`. The admin can also see them on the Houses page, and each chair on their Roster page.

To try sign-up, log out, enter House A's join code under "Join your house", and sign up as **Drew Thompson** (on the roster, so you go straight in) or any other name (you wait for the chair to approve you).

Chris, the House A chair, is also a member with his own classes and grades. Jordan's grades trend down, so that account shows the most flags. It also has a sample note, a corrected grade and a muted flag. Riley is deactivated, so Riley can't log in and only shows up with "Show inactive members".

Every sample submission has a generated "Canvas" screenshot, so the 📷 buttons work. Those images are in `backend/uploads/`, which is git-ignored.

The sample passwords are shorter than the 8 characters new accounts need, and the dev admin has no two-step login. That's fine on your own computer, but never use `--sample` for real use.

## Tests

From `backend/`, with the venv active:

```bash
pip install -r requirements-dev.txt
python -m pytest tests
```

The tests use their own throwaway database, so they never touch `grades.db`.

## Start over

Stop the backend, delete `backend/grades.db`, and run `python seed.py --sample` again (or `python seed.py` and `python create_admin.py` for a real start). You have to do this after pulling changes that add database columns; the backend will tell you if so. You can also delete `backend/uploads/` to clear old screenshots.

## Notes

- `uvicorn --reload` sometimes doesn't pick up changes on Windows. If the backend seems to be running old code, stop it and start it again.
