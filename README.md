# Photo Code Competition App

Web app for a timed photo competition.

## How it works

1. **Admin** sets competition start/end dates and enables it, and manages the list of valid stored codes.
2. **Participants** upload a photo + unique code + email.
3. After every upload the system generates a **unique 8-digit number** and a **password**.
4. If the submitted code matches an active stored code **and** the competition is currently open → the entry receives **1 point** automatically and is marked activated.
5. Participants can later log in with their unique number + password to view their points.

## Run

```bash
source /home/workdir/venv/bin/activate
cd /home/workdir/artifacts/photo_code_app
python app.py
```

Open http://127.0.0.1:5000

### Admin credentials
- Username: `admin`
- Password: `admin123`

### Seeded test codes
- `DEMO-CODE-001`
- `EVENT-2026-VIP`

## Admin checklist to open a competition

1. Log in → **Competition Dates**
2. Set start & end (UTC) and turn on the “Competition enabled” switch → Save
3. Ensure at least one stored code is active (under **Stored Codes**)

## Notes

- Each upload creates a new participant identity (number + password).
- Points are stored against that identity.
- Admin can still manually activate pending entries (awards a point) or reject them.
- Change `SECRET_KEY` and admin password before real use.
