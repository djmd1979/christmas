"""Don's Christmas Giving.

A small Flask site where invited family members each pick one charity.
Don then donates on their behalf. No payments happen on the site.

Settings are read from a .env file (see .env.example).
Run locally:   flask --app app run
Run for real:  gunicorn -b 127.0.0.1:8080 app:app
"""

import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
import time
from datetime import date, datetime
from functools import wraps

import qrcode
import qrcode.image.svg
from dotenv import load_dotenv
from flask import (Flask, Response, abort, g, redirect, render_template,
                   request, session, url_for)
from markupsafe import Markup

import notify_telegram

load_dotenv()

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.getenv("DATA_DIR", os.path.join(HERE, "data"))
DB_PATH = os.path.join(DATA_DIR, "picks.db")
CHARITIES_PATH = os.getenv("CHARITIES_FILE", os.path.join(HERE, "charities.json"))

ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
if ADMIN_PASSWORD == "change-me-please":
    ADMIN_PASSWORD = ""  # refuse the example password


def parse_deadline(value):
    """Last day people can choose (YYYY-MM-DD). Empty means no deadline."""
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        raise SystemExit(f"DEADLINE in .env should look like 2026-12-31, not {value!r}")


DEADLINE = parse_deadline(os.getenv("DEADLINE", "2026-12-31").strip())
DEADLINE_TEXT = f"{DEADLINE.day} {DEADLINE:%B %Y}" if DEADLINE else ""

app = Flask(__name__)
app.config.update(
    # Falls back to a key derived from the admin password so all gunicorn
    # workers agree; set SECRET_KEY in .env to be safe.
    SECRET_KEY=os.getenv("SECRET_KEY")
    or hashlib.sha256(("christmas:" + ADMIN_PASSWORD).encode()).hexdigest(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_SECURE=os.getenv("BASE_URL", "").startswith("https"),
    PERMANENT_SESSION_LIFETIME=12 * 3600,
    SITE_TITLE=os.getenv("SITE_TITLE", "Don's Christmas Giving"),
    HOST_NAME=os.getenv("HOST_NAME", "Don"),
    AMOUNT=os.getenv("DONATION_AMOUNT", "10"),
    GIFT_AID=os.getenv("GIFT_AID", "yes").strip().lower() in ("yes", "true", "1", "on"),
    BASE_URL=os.getenv("BASE_URL", "").rstrip("/"),
)


# ---------------------------------------------------------------- data ---

def load_charities():
    with open(CHARITIES_PATH, encoding="utf-8") as f:
        return json.load(f)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS people (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                token TEXT NOT NULL UNIQUE,
                charity_id TEXT,
                picked_at TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )


init_db()
load_charities()  # fail early if charities.json has a typo


def get_setting(key, default=None, conn=None):
    conn = conn or get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value, conn=None):
    conn = conn or get_db()
    conn.execute("INSERT INTO settings(key, value) VALUES(?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
    conn.commit()


def telegram_chat_id(discover=True):
    """Chat to notify: TELEGRAM_CHAT_ID, else the one found earlier, else look it up.

    Uses its own database connection so it can run in a background thread.
    """
    if notify_telegram.configured_chat_id():
        return notify_telegram.configured_chat_id()
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        chat = get_setting("telegram_chat_id", conn=conn)
        if chat or not discover or not notify_telegram.enabled():
            return chat
        found = notify_telegram.find_chat()
        if found:
            set_setting("telegram_chat_id", found[0], conn=conn)
            set_setting("telegram_chat_name", found[1], conn=conn)
            return found[0]
        return None
    finally:
        conn.close()


def manually_open():
    """Don's own open/closed switch on the admin page."""
    row = get_db().execute("SELECT value FROM settings WHERE key='open'").fetchone()
    return row is None or row["value"] == "1"


def deadline_passed():
    # Choices stay open until the end of the deadline day (server's local time).
    return DEADLINE is not None and date.today() > DEADLINE


def picks_open():
    return manually_open() and not deadline_passed()


def counts():
    rows = get_db().execute(
        "SELECT charity_id, COUNT(*) AS n FROM people "
        "WHERE charity_id IS NOT NULL GROUP BY charity_id"
    ).fetchall()
    return {r["charity_id"]: r["n"] for r in rows}


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _pounds(value):
    """£10, £12.50, £1,250 – pence only when needed."""
    return f"£{value:,.0f}" if value == int(value) else f"£{value:,.2f}"


def money(n, gift_aid=False):
    """Amount for n gifts; with gift_aid=True, what the charity receives."""
    try:
        total = int(app.config["AMOUNT"]) * n
    except ValueError:
        return ""
    return _pounds(total * 1.25 if gift_aid else total)


@app.context_processor
def site_vars():
    return {
        "site_title": app.config["SITE_TITLE"],
        "host_name": app.config["HOST_NAME"],
        "amount": app.config["AMOUNT"],
        "money": money,
        "deadline": DEADLINE_TEXT,
        "gift_aid": app.config["GIFT_AID"],
    }


@app.after_request
def headers(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


# ------------------------------------------------------------- public ---

@app.route("/")
def home():
    return render_template("home.html", charities=load_charities(), counts=counts(),
                           is_open=picks_open())


def find_person(token):
    if not token or len(token) > 64:
        abort(404)
    person = get_db().execute("SELECT * FROM people WHERE token=?", (token,)).fetchone()
    if not person:
        abort(404)
    return person


@app.route("/p/<token>", methods=["GET", "POST"])
def person_page(token):
    person = find_person(token)
    charities = load_charities()
    valid = {ch["id"]: ch["name"] for ch in charities}
    error = None

    if request.method == "POST":
        if not picks_open():
            return redirect(url_for("person_page", token=token))
        choice = request.form.get("charity", "")
        if choice in valid:
            db = get_db()
            db.execute("UPDATE people SET charity_id=?, picked_at=? WHERE id=?",
                       (choice, now(), person["id"]))
            db.commit()
            notify_pick(person, valid.get(person["charity_id"]), valid[choice])
            return redirect(url_for("person_page", token=token, thanks=1))
        error = "Please pick one of the charities below."

    return render_template(
        "person.html",
        person=person,
        charities=charities,
        counts=counts(),
        is_open=picks_open(),
        current_name=valid.get(person["charity_id"]),
        thanks=request.args.get("thanks") == "1" and person["charity_id"] in valid,
        error=error,
    )


def notify_pick(person, old_name, new_name):
    """Tell Don on Telegram (if set up). Never affects the person's pick."""
    if old_name == new_name or not notify_telegram.enabled():
        return
    try:
        row = get_db().execute(
            "SELECT COUNT(*) AS total, COUNT(charity_id) AS chosen FROM people").fetchone()
        if old_name:
            text = f"🔄 {person['name']} changed their choice from {old_name} to {new_name}"
        else:
            text = f"🎄 {person['name']} chose {new_name}"
        text += f"\n({row['chosen']} of {row['total']} have now chosen)"
        notify_telegram.send_in_background(text, telegram_chat_id)
    except Exception as exc:
        app.logger.warning("Could not queue Telegram notification: %s", exc)


@app.route("/health")
def health():
    return "ok"


@app.errorhandler(404)
def not_found(_e):
    return render_template("not_found.html"), 404


# -------------------------------------------------------------- admin ---

def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin"):
            return redirect(url_for("admin"))
        return view(*args, **kwargs)
    return wrapped


@app.route("/admin/login", methods=["POST"])
def admin_login():
    pw = request.form.get("password", "")
    if ADMIN_PASSWORD and hmac.compare_digest(pw.encode(), ADMIN_PASSWORD.encode()):
        session.clear()
        session.permanent = True
        session["admin"] = True
        return redirect(url_for("admin"))
    time.sleep(1.5)  # slow down guessing
    return render_template("login.html", error="That password didn't match.",
                           no_password=not ADMIN_PASSWORD), 401


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    session.clear()
    return redirect(url_for("admin"))


def base_url():
    return app.config["BASE_URL"] or request.host_url.rstrip("/")


@app.route("/admin")
def admin():
    if not session.get("admin"):
        status = 503 if not ADMIN_PASSWORD else 200
        return render_template("login.html", no_password=not ADMIN_PASSWORD), status
    charities = load_charities()
    people = get_db().execute("SELECT * FROM people ORDER BY name COLLATE NOCASE").fetchall()
    c = counts()
    waiting = sum(1 for p in people if not p["charity_id"])
    summary = [
        {
            "name": ch["name"],
            "n": c.get(ch["id"], 0),
            "who": ", ".join(p["name"] for p in people if p["charity_id"] == ch["id"]),
        }
        for ch in charities
    ]
    return render_template(
        "admin.html",
        people=people,
        names={ch["id"]: ch["name"] for ch in charities},
        summary=summary,
        waiting=waiting,
        is_open=picks_open(),
        manually_open=manually_open(),
        telegram_on=notify_telegram.enabled(),
        telegram_chat=telegram_chat_id(discover=False),
        telegram_name=get_setting("telegram_chat_name", ""),
        telegram_msg=session.pop("telegram_msg", None),
        deadline_passed=deadline_passed(),
        base=base_url(),
    )


@app.route("/admin/add", methods=["POST"])
@admin_required
def admin_add():
    db = get_db()
    for name in request.form.get("names", "").splitlines():
        name = name.strip()[:80]
        if name:
            db.execute("INSERT INTO people(name, token, created_at) VALUES(?,?,?)",
                       (name, secrets.token_urlsafe(9), now()))
    db.commit()
    return redirect(url_for("admin"))


@app.route("/admin/remove", methods=["POST"])
@admin_required
def admin_remove():
    db = get_db()
    db.execute("DELETE FROM people WHERE id=?", (request.form.get("id"),))
    db.commit()
    return redirect(url_for("admin"))


@app.route("/admin/clear", methods=["POST"])
@admin_required
def admin_clear():
    db = get_db()
    db.execute("UPDATE people SET charity_id=NULL, picked_at=NULL WHERE id=?",
               (request.form.get("id"),))
    db.commit()
    return redirect(url_for("admin"))


@app.route("/admin/toggle", methods=["POST"])
@admin_required
def admin_toggle():
    db = get_db()
    db.execute(
        "INSERT INTO settings(key, value) VALUES('open', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        ("0" if manually_open() else "1",),
    )
    db.commit()
    return redirect(url_for("admin"))


def qr_svg(text):
    """Return an inline SVG QR code for the given text."""
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage,
                      error_correction=qrcode.constants.ERROR_CORRECT_M, border=1)
    svg = img.to_string(encoding="unicode")
    if svg.startswith("<?xml"):
        svg = svg.split("?>", 1)[1]
    return Markup(svg)


@app.route("/admin/cards")
@admin_required
def admin_cards():
    """Printable A6 cards (four to an A4 sheet), each with a personal QR code."""
    db = get_db()
    which = request.args.get("which", "all")
    if request.args.get("id"):
        people = db.execute("SELECT * FROM people WHERE id=?", (request.args["id"],)).fetchall()
    elif which == "waiting":
        people = db.execute("SELECT * FROM people WHERE charity_id IS NULL "
                            "ORDER BY name COLLATE NOCASE").fetchall()
    else:
        people = db.execute("SELECT * FROM people ORDER BY name COLLATE NOCASE").fetchall()
    base = base_url()
    cards = []
    for p in people:
        link = base + url_for("person_page", token=p["token"])
        cards.append({"name": p["name"], "link": link, "qr": qr_svg(link)})
    sheets = [cards[i:i + 4] for i in range(0, len(cards), 4)]
    return render_template("cards.html", sheets=sheets, count=len(cards))


@app.route("/admin/telegram-test", methods=["POST"])
@admin_required
def admin_telegram_test():
    if request.form.get("forget"):
        get_db().execute("DELETE FROM settings WHERE key IN ('telegram_chat_id', 'telegram_chat_name')")
        get_db().commit()
    try:
        chat = telegram_chat_id()
    except Exception as exc:
        chat, error = None, f"Couldn't reach Telegram: {exc}"
    else:
        error = notify_telegram.send(f"🎅 Test from {app.config['SITE_TITLE']}: notifications are working!", chat)
    session["telegram_msg"] = error or "Test message sent. Check Telegram!"
    return redirect(url_for("admin") + "#telegram")


@app.route("/admin/picks.csv")
@admin_required
def admin_csv():
    names = {ch["id"]: ch["name"] for ch in load_charities()}
    people = get_db().execute("SELECT * FROM people ORDER BY name COLLATE NOCASE").fetchall()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Name", "Charity", "Chosen at", "Amount"])
    for p in people:
        w.writerow([p["name"], names.get(p["charity_id"], ""), p["picked_at"] or "",
                    app.config["AMOUNT"] if p["charity_id"] else ""])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="charity-picks.csv"'})


if __name__ == "__main__":
    app.run(debug=True, port=int(os.getenv("PORT", "8080")))
