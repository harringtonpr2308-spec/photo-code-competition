#!/usr/bin/env python3
"""
Competition Photo + Unique Code App
- Timed competition (start / end date)
- Users upload photo + code + email
- System generates unique number + password after every upload
- If submitted code matches a stored code AND competition is open → 1 point awarded
- Participants can log in later with number + password to view their points
"""

import os
import secrets
import sqlite3
import string
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, abort
)
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = BASE_DIR / "uploads"
DB_PATH = BASE_DIR / "app.db"
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD_HASH = generate_password_hash("admin123")  # change in production

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-this-secret-key-in-production-please"
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH

UPLOAD_FOLDER.mkdir(exist_ok=True)


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS competition (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                title TEXT NOT NULL DEFAULT 'Photo Code Competition',
                start_at TEXT,
                end_at TEXT,
                is_open INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS stored_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                description TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                unique_code TEXT NOT NULL,
                photo_filename TEXT NOT NULL,
                participant_number TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                points INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                activated_at TEXT,
                notes TEXT
            );

            INSERT OR IGNORE INTO competition (id, title, is_open)
            VALUES (1, 'Photo Code Competition', 0);
        """)

        cur = conn.execute("SELECT COUNT(*) FROM stored_codes")
        if cur.fetchone()[0] == 0:
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT INTO stored_codes (code, description, created_at) VALUES (?, ?, ?)",
                ("DEMO-CODE-001", "Example valid code", now)
            )
            conn.execute(
                "INSERT INTO stored_codes (code, description, created_at) VALUES (?, ?, ?)",
                ("EVENT-2026-VIP", "VIP event code", now)
            )


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def generate_participant_number() -> str:
    while True:
        num = "".join(secrets.choice(string.digits) for _ in range(8))
        with get_db() as conn:
            exists = conn.execute(
                "SELECT 1 FROM submissions WHERE participant_number = ?", (num,)
            ).fetchone()
            if not exists:
                return num


def generate_password(length: int = 10) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def competition_status():
    with get_db() as conn:
        row = conn.execute("SELECT * FROM competition WHERE id = 1").fetchone()
    if not row:
        return {"is_open": False, "message": "Competition not configured", "row": None}

    now = datetime.now(timezone.utc)
    start = datetime.fromisoformat(row["start_at"]) if row["start_at"] else None
    end = datetime.fromisoformat(row["end_at"]) if row["end_at"] else None

    is_open = False
    message = "Competition is closed"

    if row["is_open"]:
        if start and end:
            if start <= now <= end:
                is_open = True
                message = f"Competition open until {end.strftime('%Y-%m-%d %H:%M UTC')}"
            elif now < start:
                message = f"Competition starts at {start.strftime('%Y-%m-%d %H:%M UTC')}"
            else:
                message = "Competition has ended"
        elif start and not end:
            if now >= start:
                is_open = True
                message = "Competition is open (no end date set)"
            else:
                message = f"Competition starts at {start.strftime('%Y-%m-%d %H:%M UTC')}"
        else:
            is_open = True
            message = "Competition is open"

    return {
        "is_open": is_open,
        "message": message,
        "row": row,
        "start": start,
        "end": end,
        "now": now,
    }


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin_logged_in"):
            flash("Please log in as administrator.", "warning")
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return decorated


# ---------------------------------------------------------------------------
# Public routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    status = competition_status()
    return render_template("index.html", status=status)


@app.route("/submit", methods=["GET", "POST"])
def submit():
    status = competition_status()

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        unique_code = (request.form.get("unique_code") or "").strip().upper()
        photo = request.files.get("photo")

        errors = []
        if not email or "@" not in email:
            errors.append("A valid email address is required.")
        if not unique_code:
            errors.append("A unique code is required.")
        if not photo or photo.filename == "":
            errors.append("A photo is required.")
        elif not allowed_file(photo.filename):
            errors.append("Only image files are allowed (png, jpg, jpeg, gif, webp).")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("submit.html", email=email, unique_code=unique_code, status=status)

        filename = secure_filename(photo.filename)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        name, ext = os.path.splitext(filename)
        unique_filename = f"{timestamp}_{name}{ext}"
        photo.save(UPLOAD_FOLDER / unique_filename)

        participant_number = generate_participant_number()
        plain_password = generate_password()
        password_hash = generate_password_hash(plain_password)

        now = datetime.now(timezone.utc).isoformat()
        points = 0
        status_val = "pending"
        activated_at = None
        notes = ""

        with get_db() as conn:
            match = conn.execute(
                "SELECT id FROM stored_codes WHERE code = ? AND is_active = 1",
                (unique_code,)
            ).fetchone()

            if status["is_open"] and match:
                points = 1
                status_val = "activated"
                activated_at = now
                notes = "Auto-activated: code matched and competition open"
            elif not status["is_open"]:
                status_val = "out_of_period"
                notes = "Submitted outside competition period"
            elif not match:
                status_val = "pending"
                notes = "Code did not match any active stored code"

            conn.execute(
                """INSERT INTO submissions
                   (email, unique_code, photo_filename, participant_number,
                    password_hash, points, status, created_at, activated_at, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (email, unique_code, unique_filename, participant_number,
                 password_hash, points, status_val, now, activated_at, notes)
            )

        return render_template(
            "credentials.html",
            participant_number=participant_number,
            password=plain_password,
            points=points,
            status_val=status_val,
            status=status,
        )

    return render_template("submit.html", status=status)


@app.route("/check", methods=["GET", "POST"])
def check_score():
    if request.method == "POST":
        number = (request.form.get("participant_number") or "").strip()
        password = request.form.get("password") or ""

        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM submissions WHERE participant_number = ?", (number,)
            ).fetchone()

        if row and check_password_hash(row["password_hash"], password):
            return render_template("score.html", sub=row)
        flash("Invalid unique number or password.", "danger")

    return render_template("check.html")


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


# ---------------------------------------------------------------------------
# Admin routes
# ---------------------------------------------------------------------------
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if username == ADMIN_USERNAME and check_password_hash(ADMIN_PASSWORD_HASH, password):
            session["admin_logged_in"] = True
            flash("Logged in successfully.", "success")
            return redirect(url_for("admin_dashboard"))
        flash("Invalid credentials.", "danger")
    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.pop("admin_logged_in", None)
    flash("Logged out.", "info")
    return redirect(url_for("index"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    status = competition_status()
    with get_db() as conn:
        pending = conn.execute(
            "SELECT * FROM submissions WHERE status IN ('pending','out_of_period') ORDER BY created_at DESC"
        ).fetchall()
        activated = conn.execute(
            "SELECT * FROM submissions WHERE status = 'activated' ORDER BY activated_at DESC LIMIT 50"
        ).fetchall()
        codes = conn.execute(
            "SELECT * FROM stored_codes ORDER BY created_at DESC"
        ).fetchall()
        stats = {
            "pending": conn.execute(
                "SELECT COUNT(*) FROM submissions WHERE status IN ('pending','out_of_period')"
            ).fetchone()[0],
            "activated": conn.execute(
                "SELECT COUNT(*) FROM submissions WHERE status='activated'"
            ).fetchone()[0],
            "total": conn.execute("SELECT COUNT(*) FROM submissions").fetchone()[0],
            "points": conn.execute(
                "SELECT COALESCE(SUM(points),0) FROM submissions"
            ).fetchone()[0],
            "codes": conn.execute(
                "SELECT COUNT(*) FROM stored_codes WHERE is_active=1"
            ).fetchone()[0],
        }
    return render_template(
        "admin_dashboard.html",
        pending=pending,
        activated=activated,
        codes=codes,
        stats=stats,
        status=status,
    )


@app.route("/admin/competition", methods=["GET", "POST"])
@admin_required
def admin_competition():
    if request.method == "POST":
        title = (request.form.get("title") or "Photo Code Competition").strip()
        start_at = request.form.get("start_at") or None
        end_at = request.form.get("end_at") or None
        is_open = 1 if request.form.get("is_open") == "on" else 0

        def to_utc_iso(val):
            if not val:
                return None
            try:
                dt = datetime.fromisoformat(val)
                return dt.replace(tzinfo=timezone.utc).isoformat()
            except ValueError:
                return None

        start_iso = to_utc_iso(start_at)
        end_iso = to_utc_iso(end_at)

        with get_db() as conn:
            conn.execute(
                """UPDATE competition
                   SET title=?, start_at=?, end_at=?, is_open=?
                   WHERE id=1""",
                (title, start_iso, end_iso, is_open)
            )
        flash("Competition settings saved.", "success")
        return redirect(url_for("admin_competition"))

    status = competition_status()
    return render_template("admin_competition.html", status=status)


@app.route("/admin/codes", methods=["GET", "POST"])
@admin_required
def admin_codes():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            code = (request.form.get("code") or "").strip().upper()
            description = (request.form.get("description") or "").strip()
            if not code:
                flash("Code cannot be empty.", "danger")
            else:
                try:
                    with get_db() as conn:
                        conn.execute(
                            "INSERT INTO stored_codes (code, description, created_at) VALUES (?, ?, ?)",
                            (code, description, datetime.now(timezone.utc).isoformat())
                        )
                    flash(f"Code '{code}' added.", "success")
                except sqlite3.IntegrityError:
                    flash(f"Code '{code}' already exists.", "warning")
        elif action == "toggle":
            code_id = request.form.get("code_id")
            with get_db() as conn:
                conn.execute(
                    "UPDATE stored_codes SET is_active = 1 - is_active WHERE id = ?",
                    (code_id,)
                )
            flash("Code status updated.", "info")
        elif action == "delete":
            code_id = request.form.get("code_id")
            with get_db() as conn:
                conn.execute("DELETE FROM stored_codes WHERE id = ?", (code_id,))
            flash("Code deleted.", "info")
        return redirect(url_for("admin_codes"))

    with get_db() as conn:
        codes = conn.execute("SELECT * FROM stored_codes ORDER BY created_at DESC").fetchall()
    return render_template("admin_codes.html", codes=codes)


@app.route("/admin/activate/<int:submission_id>", methods=["POST"])
@admin_required
def admin_activate(submission_id):
    with get_db() as conn:
        sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        if not sub:
            flash("Submission not found.", "danger")
            return redirect(url_for("admin_dashboard"))

        match = conn.execute(
            "SELECT id FROM stored_codes WHERE code = ? AND is_active = 1",
            (sub["unique_code"],)
        ).fetchone()

        if not match:
            flash(
                f"Cannot activate: code '{sub['unique_code']}' does not match any active stored code.",
                "danger"
            )
            return redirect(url_for("admin_dashboard"))

        now = datetime.now(timezone.utc).isoformat()
        new_points = max(sub["points"], 1)
        conn.execute(
            """UPDATE submissions
               SET status = 'activated', activated_at = ?, points = ?,
                   notes = COALESCE(notes,'') || ' | Manually activated by admin'
               WHERE id = ?""",
            (now, new_points, submission_id)
        )
        flash(f"Submission #{submission_id} activated and point awarded.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/reject/<int:submission_id>", methods=["POST"])
@admin_required
def admin_reject(submission_id):
    with get_db() as conn:
        conn.execute(
            "UPDATE submissions SET status = 'rejected', points = 0 WHERE id = ?",
            (submission_id,)
        )
    flash(f"Submission #{submission_id} rejected (points set to 0).", "info")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/submission/<int:submission_id>")
@admin_required
def admin_submission_detail(submission_id):
    with get_db() as conn:
        sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        if not sub:
            abort(404)
        valid = conn.execute(
            "SELECT * FROM stored_codes WHERE code = ? AND is_active = 1",
            (sub["unique_code"],)
        ).fetchone()
    return render_template("admin_submission.html", sub=sub, code_valid=bool(valid))


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    init_db()
    print("=" * 60)
    print("Competition Photo + Code App")
    print("Admin: username=admin  password=admin123")
    print("Open http://127.0.0.1:5000")
    print("=" * 60)
    app.run(host="0.0.0.0", port=5000, debug=True)
