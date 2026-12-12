import sqlite3
import os
import re
import secrets
import base64
import json
from urllib.parse import urlencode
from urllib.request import urlopen
from urllib.error import HTTPError, URLError
from calendar import monthrange
from datetime import date
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
from flask import Flask, jsonify, request, g, send_from_directory, session

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(PROJECT_DIR, "static")
app = Flask(__name__, static_folder=None)
app.secret_key = os.environ.get("MEDICINE_TRACKER_SECRET") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")
DB = os.path.join(PROJECT_DIR, "medicines.db")


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify(error="Please log in to continue"), 401
        return fn(*args, **kwargs)
    return wrapped


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db:
        db.close()


def init_db():
    with sqlite3.connect(DB) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS medicines(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            dosage TEXT DEFAULT '',
            quantity INTEGER DEFAULT 1,
            expiry TEXT NOT NULL,
            notes TEXT DEFAULT '',
            category TEXT DEFAULT 'Tablet',
            location TEXT DEFAULT '',
            low_stock INTEGER DEFAULT 5,
            image TEXT DEFAULT '',
            user_id INTEGER REFERENCES users(id),
            batch_number TEXT DEFAULT '',
            price REAL DEFAULT 0,
            brand TEXT DEFAULT '',
            prescription INTEGER DEFAULT 0,
            person_id INTEGER,
            reminder_times TEXT DEFAULT '')""")
        db.execute("""CREATE TABLE IF NOT EXISTS people(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL,
            allergies TEXT DEFAULT '',
            UNIQUE(user_id, name COLLATE NOCASE))""")
        db.execute("""CREATE TABLE IF NOT EXISTS deleted_medicines(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            medicine_json TEXT NOT NULL,
            deleted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS dose_history(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            medicine_name TEXT NOT NULL,
            taken_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        # Add fields to older databases without affecting saved medicines.
        columns = {row[1] for row in db.execute("PRAGMA table_info(medicines)")}
        for name, declaration in (("category", "TEXT DEFAULT 'Tablet'"),
                                  ("location", "TEXT DEFAULT ''"),
                                  ("low_stock", "INTEGER DEFAULT 5"),
                                  ("image", "TEXT DEFAULT ''"),
                                  ("batch_number", "TEXT DEFAULT ''"),
                                  ("price", "REAL DEFAULT 0"),
                                  ("brand", "TEXT DEFAULT ''"),
                                  ("prescription", "INTEGER DEFAULT 0"),
                                  ("person_id", "INTEGER"),
                                  ("reminder_times", "TEXT DEFAULT ''"),
                                  ("barcode", "TEXT DEFAULT ''")):
            if name not in columns:
                db.execute(f"ALTER TABLE medicines ADD COLUMN {name} {declaration}")
        if "user_id" not in columns:
            db.execute("ALTER TABLE medicines ADD COLUMN user_id INTEGER REFERENCES users(id)")
        # Preserve the original single-user cabinet when its first account is created.
        if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1:
            first_user_id = db.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()[0]
            db.execute("UPDATE medicines SET user_id=? WHERE user_id IS NULL", (first_user_id,))


def normalize_login_identifier(value):
    value = str(value or "").strip()
    if "@" in value:
        value = value.lower()
        if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            return value
        return None
    phone = re.sub(r"[\s().-]", "", value)
    digits = phone[1:] if phone.startswith("+") else phone
    if phone.startswith("+") and not digits.isdigit():
        return None
    if not phone.startswith("+") and not phone.isdigit():
        return None
    return phone if 7 <= len(digits) <= 15 else None


@app.get("/api/session")
def get_session():
    if not session.get("user_id"):
        return jsonify(user=None)
    row = get_db().execute("SELECT id,name,email FROM users WHERE id=?", (session["user_id"],)).fetchone()
    if row is None:
        session.clear()
        return jsonify(user=None)
    return jsonify(user=dict(row))


@app.post("/api/signup")
def signup():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    identifier = normalize_login_identifier(d.get("identifier", d.get("email", "")))
    password = d.get("password", "")
    if not name or len(name) > 80:
        return jsonify(error="Enter your name (up to 80 characters)"), 400
    if not identifier:
        return jsonify(error="Enter a valid email address or phone number"), 400
    if not isinstance(password, str) or len(password) < 8:
        return jsonify(error="Password must be at least 8 characters"), 400
    db = get_db()
    try:
        cur = db.execute("INSERT INTO users(name,email,password_hash) VALUES(?,?,?)",
                         (name, identifier, generate_password_hash(password)))
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify(error="An account with this email or phone number already exists"), 409
    session.clear()
    session["user_id"] = cur.lastrowid
    return jsonify(user={"id": cur.lastrowid, "name": name, "email": identifier}), 201


@app.post("/api/login")
def login():
    d = request.get_json(silent=True) or {}
    identifier = normalize_login_identifier(d.get("identifier", d.get("email", "")))
    password = d.get("password", "")
    row = get_db().execute("SELECT * FROM users WHERE email=?", (identifier,)).fetchone() if identifier else None
    if row is None or not isinstance(password, str) or not check_password_hash(row["password_hash"], password):
        return jsonify(error="Email or password is incorrect"), 401
    session.clear()
    session["user_id"] = row["id"]
    return jsonify(user={"id": row["id"], "name": row["name"], "email": row["email"]})


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


def row_to_dict(r):
    d = dict(r)
    days = (date.fromisoformat(d["expiry"]) - date.today()).days
    d["days_left"] = days
    d["status"] = "expired" if days < 0 else "soon" if days <= 30 else "ok"
    d["low"] = d["quantity"] <= d.get("low_stock", 5)
    d["prescription"] = bool(d.get("prescription", 0))
    return d


def normalize_expiry(value):
    value = str(value or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}", value):
        year, month = map(int, value.split("-"))
        return date(year, month, monthrange(year, month)[1]).isoformat()
    return date.fromisoformat(value).isoformat()


def optional_medicine_fields(d):
    price = float(d.get("price") or 0)
    if price < 0:
        raise ValueError("Price cannot be negative")
    person_id = d.get("person_id") or None
    if person_id is not None:
        person_id = int(person_id)
        found = get_db().execute("SELECT 1 FROM people WHERE id=? AND user_id=?", (person_id, session["user_id"])).fetchone()
        if not found:
            raise ValueError("Choose a valid family profile")
    reminders = str(d.get("reminder_times") or "").strip()
    if reminders and any(not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t.strip()) for t in reminders.split(",")):
        raise ValueError("Enter reminder times in 24-hour format, like 08:00,20:00")
    prescription = d.get("prescription")
    if isinstance(prescription, str):
        prescription = prescription.strip().lower() in ("1", "true", "yes", "on")
    return (str(d.get("batch_number") or "").strip(), price,
            str(d.get("brand") or "").strip(), int(bool(prescription)),
            person_id, reminders, str(d.get("barcode") or "").strip())


def validated_image(value):
    if not value:
        return ""
    if not isinstance(value, str) or len(value) > 2_800_000:
        raise ValueError("Image is too large. Choose a photo under 2 MB.")
    match = re.fullmatch(r"data:(image/(?:jpeg|png|webp|gif));base64,([A-Za-z0-9+/]*={0,2})", value)
    if not match:
        raise ValueError("Choose a JPG, PNG, WEBP, or GIF image.")
    try:
        decoded = base64.b64decode(match.group(2), validate=True)
    except ValueError:
        raise ValueError("The selected image could not be read.")
    if len(decoded) > 2 * 1024 * 1024:
        raise ValueError("Image is too large. Choose a photo under 2 MB.")
    return value


@app.get("/")
def index():
    if not session.get("user_id"):
        return send_from_directory(STATIC_DIR, "login.html")
    return send_from_directory(PROJECT_DIR, "index.html")


@app.get("/style.css")
def stylesheet():
    return send_from_directory(PROJECT_DIR, "style.css", mimetype="text/css")


@app.get("/script.js")
def main_script():
    return send_from_directory(PROJECT_DIR, "script.js", mimetype="text/javascript")


@app.get("/offline.js")
def offline_script():
    return send_from_directory(PROJECT_DIR, "offline.js", mimetype="text/javascript")


@app.get("/manifest.json")
def manifest():
    return send_from_directory(PROJECT_DIR, "manifest.json", mimetype="application/manifest+json")


@app.get("/icon.svg")
def icon():
    return send_from_directory(PROJECT_DIR, "icon.svg", mimetype="image/svg+xml")


@app.get("/auth.css")
def auth_stylesheet():
    return send_from_directory(STATIC_DIR, "auth.css", mimetype="text/css")


@app.get("/login.js")
def login_script():
    return send_from_directory(STATIC_DIR, "login.js", mimetype="text/javascript")


@app.get("/signup.js")
def signup_script():
    return send_from_directory(STATIC_DIR, "signup.js", mimetype="text/javascript")


@app.get("/login")
def login_page():
    return send_from_directory(STATIC_DIR, "login.html")


@app.get("/signup")
def signup_page():
    return send_from_directory(STATIC_DIR, "signup.html")


@app.get("/api/medicines")
@login_required
def list_medicines():
    rows = get_db().execute("SELECT medicines.*,people.name AS person_name FROM medicines LEFT JOIN people ON medicines.person_id=people.id WHERE medicines.user_id=? ORDER BY medicines.expiry, medicines.name COLLATE NOCASE", (session["user_id"],)).fetchall()
    return jsonify([row_to_dict(r) for r in rows])


@app.get("/api/barcode/<code>")
@login_required
def barcode_lookup(code):
    if not re.fullmatch(r"\d{8,14}", code):
        return jsonify(medicine=None)
    candidates = list(dict.fromkeys((code, code.lstrip("0"), code[-12:])))
    for candidate in candidates:
        if not candidate:
            continue
        query = urlencode({"search": f'openfda.upc:"{candidate}"', "limit": 1})
        try:
            with urlopen(f"https://api.fda.gov/drug/ndc.json?{query}", timeout=4) as response:
                payload = json.loads(response.read().decode("utf-8"))
            item = (payload.get("results") or [None])[0]
            if item:
                return jsonify(medicine={
                    "name": item.get("brand_name") or item.get("generic_name") or "",
                    "brand": item.get("brand_name") or "",
                    "dosage": item.get("dosage_form") or ""
                })
        except HTTPError as error:
            if error.code != 404:
                return jsonify(error="Drug catalog lookup is unavailable"), 502
        except (URLError, TimeoutError, ValueError):
            return jsonify(error="Drug catalog lookup is unavailable"), 502
    return jsonify(medicine=None)


@app.post("/api/medicines")
@login_required
def add_medicine():
    d = request.get_json(force=True)
    if not d.get("name", "").strip() or not d.get("expiry"):
        return jsonify(error="name and expiry required"), 400
    try:
        quantity = max(0, int(d.get("quantity") or 0))
        low_stock = max(0, int(d.get("low_stock") if d.get("low_stock") is not None else 5))
        expiry = normalize_expiry(d["expiry"])
        image = validated_image(d.get("image", ""))
        extra = optional_medicine_fields(d)
    except (ValueError, TypeError):
        return jsonify(error="quantity, low stock, expiry date, or photo is invalid"), 400
    db = get_db()
    cur = db.execute(
        "INSERT INTO medicines(name,dosage,quantity,expiry,notes,category,location,low_stock,image,user_id,batch_number,price,brand,prescription,person_id,reminder_times,barcode) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (d["name"].strip(), d.get("dosage", ""), quantity, expiry, d.get("notes", ""),
         d.get("category") or "Tablet", d.get("location", ""), low_stock, image, session["user_id"], *extra))
    db.commit()
    r = db.execute("SELECT * FROM medicines WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify(row_to_dict(r)), 201


@app.put("/api/medicines/<int:mid>")
@login_required
def update_medicine(mid):
    d = request.get_json(force=True)
    if not d.get("name", "").strip() or not d.get("expiry"):
        return jsonify(error="name and expiry required"), 400
    try:
        quantity = max(0, int(d.get("quantity") or 0))
        low_stock = max(0, int(d.get("low_stock") if d.get("low_stock") is not None else 5))
        expiry = normalize_expiry(d["expiry"])
        image = validated_image(d.get("image", ""))
        extra = optional_medicine_fields(d)
    except (ValueError, TypeError):
        return jsonify(error="quantity, low stock, expiry date, or photo is invalid"), 400
    db = get_db()
    db.execute(
        "UPDATE medicines SET name=?,dosage=?,quantity=?,expiry=?,notes=?,category=?,location=?,low_stock=?,image=?,batch_number=?,price=?,brand=?,prescription=?,person_id=?,reminder_times=?,barcode=? WHERE id=? AND user_id=?",
        (d["name"].strip(), d.get("dosage", ""), quantity, expiry, d.get("notes", ""),
         d.get("category") or "Tablet", d.get("location", ""), low_stock, image, *extra, mid, session["user_id"]))
    db.commit()
    r = db.execute("SELECT * FROM medicines WHERE id=? AND user_id=?", (mid, session["user_id"])).fetchone()
    return (jsonify(row_to_dict(r)), 200) if r else (jsonify(error="not found"), 404)


@app.post("/api/medicines/<int:mid>/use")
@login_required
def use_medicine(mid):
    db = get_db()
    med = db.execute("SELECT name,quantity FROM medicines WHERE id=? AND user_id=?", (mid, session["user_id"])).fetchone()
    if not med:
        return jsonify(error="not found"), 404
    if med["quantity"] < 1:
        return jsonify(error="No units remaining"), 400
    db.execute("UPDATE medicines SET quantity=MAX(0, quantity-1) WHERE id=? AND user_id=?", (mid, session["user_id"]))
    db.execute("INSERT INTO dose_history(user_id,medicine_name) VALUES(?,?)", (session["user_id"], med["name"]))
    db.commit()
    r = db.execute("SELECT * FROM medicines WHERE id=?", (mid,)).fetchone()
    return jsonify(row_to_dict(r))


@app.post("/api/import")
@login_required
def import_medicines():
    items = request.get_json(force=True)
    if not isinstance(items, list):
        return jsonify(error="expected a list of medicines"), 400
    db = get_db()
    added = 0
    for item in items:
        try:
            name = str(item.get("name", "")).strip()
            expiry = normalize_expiry(item.get("expiry", ""))
            if not name:
                continue
            image = validated_image(item.get("image", ""))
            if item.get("person_name"):
                person_name = str(item["person_name"]).strip()
                found = db.execute("SELECT id FROM people WHERE user_id=? AND name=? COLLATE NOCASE", (session["user_id"], person_name)).fetchone()
                if not found and person_name:
                    cur_person = db.execute("INSERT INTO people(user_id,name) VALUES(?,?)", (session["user_id"], person_name))
                    item["person_id"] = cur_person.lastrowid
                elif found:
                    item["person_id"] = found["id"]
            elif item.get("person_id"):
                exists = db.execute("SELECT 1 FROM people WHERE id=? AND user_id=?", (item["person_id"], session["user_id"])).fetchone()
                if not exists:
                    item["person_id"] = None
            extra = optional_medicine_fields(item)
            db.execute("INSERT INTO medicines(name,dosage,quantity,expiry,notes,category,location,low_stock,image,user_id,batch_number,price,brand,prescription,person_id,reminder_times,barcode) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (name, item.get("dosage", ""), max(0, int(item.get("quantity", 1))), expiry,
                        item.get("notes", ""), item.get("category") or "Tablet", item.get("location", ""),
                        max(0, int(item.get("low_stock", 5))), image, session["user_id"], *extra))
            added += 1
        except (ValueError, TypeError, AttributeError):
            continue
    db.commit()
    return jsonify(imported=added), 201


@app.delete("/api/medicines/<int:mid>")
@login_required
def delete_medicine(mid):
    db = get_db()
    row = db.execute("SELECT * FROM medicines WHERE id=? AND user_id=?", (mid, session["user_id"])).fetchone()
    if row:
        cur = db.execute("INSERT INTO deleted_medicines(user_id,medicine_json) VALUES(?,?)",
                         (session["user_id"], json.dumps(dict(row))))
        db.execute("DELETE FROM medicines WHERE id=? AND user_id=?", (mid, session["user_id"]))
    else:
        return jsonify(error="not found"), 404
    db.commit()
    return jsonify(trash_id=cur.lastrowid)


@app.get("/api/trash")
@login_required
def list_trash():
    return jsonify([dict(r) for r in get_db().execute(
        "SELECT id,medicine_json,deleted_at FROM deleted_medicines WHERE user_id=? ORDER BY id DESC", (session["user_id"],)).fetchall()])


@app.post("/api/trash/<int:tid>/restore")
@login_required
def restore_trash(tid):
    db = get_db()
    row = db.execute("SELECT * FROM deleted_medicines WHERE id=? AND user_id=?", (tid, session["user_id"])).fetchone()
    if not row:
        return jsonify(error="Trash item not found"), 404
    item = json.loads(row["medicine_json"])
    cols = ["name", "dosage", "quantity", "expiry", "notes", "category", "location", "low_stock", "image", "batch_number", "price", "brand", "prescription", "person_id", "reminder_times", "barcode", "user_id"]
    vals = [item.get(c, None if c == "person_id" else "" if c in ("dosage", "notes", "category", "location", "image", "batch_number", "brand", "reminder_times", "barcode") else 0) for c in cols[:-1]] + [session["user_id"]]
    db.execute(f"INSERT INTO medicines({','.join(cols)}) VALUES({','.join('?' for _ in cols)})", vals)
    db.execute("DELETE FROM deleted_medicines WHERE id=?", (tid,))
    db.commit()
    return jsonify(ok=True)


@app.delete("/api/trash/<int:tid>")
@login_required
def purge_trash(tid):
    get_db().execute("DELETE FROM deleted_medicines WHERE id=? AND user_id=?", (tid, session["user_id"]))
    get_db().commit()
    return "", 204


@app.get("/api/people")
@login_required
def list_people():
    db = get_db()
    people = db.execute("SELECT id,name,allergies FROM people WHERE user_id=? ORDER BY id", (session["user_id"],)).fetchall()
    if not people:
        user = db.execute("SELECT name FROM users WHERE id=?", (session["user_id"],)).fetchone()
        db.execute("INSERT OR IGNORE INTO people(user_id,name) VALUES(?,?)", (session["user_id"], user["name"] if user else "Me"))
        db.commit()
        people = db.execute("SELECT id,name,allergies FROM people WHERE user_id=? ORDER BY id", (session["user_id"],)).fetchall()
        db.execute("UPDATE medicines SET person_id=? WHERE user_id=? AND person_id IS NULL", (people[0]["id"], session["user_id"]))
        db.commit()
    return jsonify([dict(p) for p in people])


@app.post("/api/people")
@login_required
def add_person():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    if not name or len(name) > 80:
        return jsonify(error="Enter a name up to 80 characters"), 400
    db = get_db()
    try:
        cur = db.execute("INSERT INTO people(user_id,name,allergies) VALUES(?,?,?)", (session["user_id"], name, str(d.get("allergies", "")).strip()))
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify(error="That family profile already exists"), 409
    return jsonify(id=cur.lastrowid, name=name, allergies=d.get("allergies", "")), 201


@app.put("/api/people/<int:pid>")
@login_required
def update_person(pid):
    d = request.get_json(silent=True) or {}
    allergies = str(d.get("allergies", "")).strip()[:500]
    cur = get_db().execute("UPDATE people SET allergies=? WHERE id=? AND user_id=?", (allergies, pid, session["user_id"]))
    get_db().commit()
    return (jsonify(ok=True), 200) if cur.rowcount else (jsonify(error="Profile not found"), 404)


@app.get("/api/history")
@login_required
def dose_history():
    rows = get_db().execute("SELECT medicine_name,taken_at FROM dose_history WHERE user_id=? ORDER BY id DESC LIMIT 100", (session["user_id"],)).fetchall()
    return jsonify([dict(r) for r in rows])


if __name__ == "__main__":
    init_db()
    # 0.0.0.0 lets your phone reach it on the same Wi-Fi
    app.run(host="0.0.0.0", port=5000, debug=False)


