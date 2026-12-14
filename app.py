from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import sqlite3
from pathlib import Path
import uuid

app = Flask(__name__)
app.secret_key = "change-this-secret-key-before-deployment"
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB max upload size

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "studentswap.db"
UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "pdf", "doc", "docx", "txt"}


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS listings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                exchange_for TEXT,
                image_filename TEXT,
                owner_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(owner_id) REFERENCES users(id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                listing_id INTEGER NOT NULL,
                requester_id INTEGER NOT NULL,
                message TEXT,
                status TEXT DEFAULT 'Pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(listing_id, requester_id),
                FOREIGN KEY(listing_id) REFERENCES listings(id),
                FOREIGN KEY(requester_id) REFERENCES users(id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL,
                receiver_id INTEGER NOT NULL,
                body TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(sender_id) REFERENCES users(id),
                FOREIGN KEY(receiver_id) REFERENCES users(id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS webinars (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                topic TEXT NOT NULL,
                meeting_url TEXT NOT NULL,
                scheduled_for TEXT,
                host_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(host_id) REFERENCES users(id)
            )
        """)
        cols = [row["name"] for row in db.execute("PRAGMA table_info(listings)").fetchall()]
        if "image_filename" not in cols:
            db.execute("ALTER TABLE listings ADD COLUMN image_filename TEXT")


init_db()


@app.errorhandler(413)
def file_too_large(e):
    flash("File is too large. Maximum allowed size is 10 MB.")
    return redirect(url_for("new_listing"))


@app.route("/")
def home():
    with get_db() as db:
        listings = db.execute("""
            SELECT listings.*, users.name AS owner_name
            FROM listings JOIN users ON users.id = listings.owner_id
            ORDER BY listings.created_at DESC LIMIT 6
        """).fetchall()
    return render_template("index.html", listings=listings)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not email or len(password) < 6:
            flash("Please fill all fields. Password must be at least 6 characters.")
            return redirect(url_for("register"))
        try:
            with get_db() as db:
                db.execute(
                    "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
                    (name, email, generate_password_hash(password))
                )
            flash("Account created. Please log in.")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("That email is already registered.")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with get_db() as db:
            user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            return redirect(url_for("dashboard"))
        flash("Email or password is incorrect.")
    return render_template("login.html")


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not email or len(new_password) < 6:
            flash("Please enter a valid email and a password of at least 6 characters.")
            return redirect(url_for("forgot_password"))

        if new_password != confirm_password:
            flash("Passwords do not match.")
            return redirect(url_for("forgot_password"))

        with get_db() as db:
            user = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if not user:
                flash("No account found with that email.")
                return redirect(url_for("forgot_password"))

            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), user["id"])
            )

        flash("Password updated. Please log in with your new password.")
        return redirect(url_for("login"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
    with get_db() as db:
        mine = db.execute(
            "SELECT * FROM listings WHERE owner_id = ? ORDER BY created_at DESC",
            (session["user_id"],)
        ).fetchall()
        incoming = db.execute("""
            SELECT requests.*, listings.title, users.name AS requester_name
            FROM requests
            JOIN listings ON listings.id = requests.listing_id
            JOIN users ON users.id = requests.requester_id
            WHERE listings.owner_id = ?
            ORDER BY requests.created_at DESC
        """, (session["user_id"],)).fetchall()
    return render_template("dashboard.html", listings=mine, requests=incoming)


@app.route("/listings")
def browse():
    search = request.args.get("q", "").strip()
    with get_db() as db:
        listings = db.execute("""
            SELECT listings.*, users.name AS owner_name
            FROM listings JOIN users ON users.id = listings.owner_id
            WHERE (listings.title LIKE ? OR listings.category LIKE ? OR listings.description LIKE ?)
            ORDER BY listings.created_at DESC
        """, (f"%{search}%", f"%{search}%", f"%{search}%")).fetchall()
    return render_template("listings.html", listings=listings, search=search)


@app.route("/listings/new", methods=["GET", "POST"])
def new_listing():
    if "user_id" not in session:
        return redirect(url_for("login"))
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "").strip()
        description = request.form.get("description", "").strip()
        exchange_for = request.form.get("exchange_for", "").strip()
        file = request.files.get("attachment") or request.files.get("image")

        if not title or not category or not description:
            flash("Please complete the required fields.")
            return redirect(url_for("new_listing"))

        image_filename = None
        if file and file.filename:
            if not allowed_file(file.filename):
                flash("Allowed files: PNG, JPG, JPEG, WEBP, PDF, DOC, DOCX, or TXT.")
                return redirect(url_for("new_listing"))
            ext = secure_filename(file.filename).rsplit(".", 1)[1].lower()
            UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
            image_filename = f"{uuid.uuid4().hex}.{ext}"
            file.save(UPLOAD_FOLDER / image_filename)

        with get_db() as db:
            db.execute("""
                INSERT INTO listings (title, category, description, exchange_for, image_filename, owner_id)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (title, category, description, exchange_for, image_filename, session["user_id"]))
        flash("Your listing has been published.")
        return redirect(url_for("dashboard"))
    return render_template("new_listing.html")


@app.route("/request/<int:listing_id>", methods=["POST"])
def send_request(listing_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    message = request.form.get("message", "").strip()
    try:
        with get_db() as db:
            listing = db.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
            if not listing:
                flash("Listing not found.")
            elif listing["owner_id"] == session["user_id"]:
                flash("You cannot request your own listing.")
            else:
                db.execute(
                    "INSERT INTO requests (listing_id, requester_id, message) VALUES (?, ?, ?)",
                    (listing_id, session["user_id"], message)
                )
                flash("Exchange request sent.")
    except sqlite3.IntegrityError:
        flash("You have already requested this listing.")
    return redirect(url_for("browse"))


@app.route("/request/<int:request_id>/<action>", methods=["POST"])
def update_request(request_id, action):
    if "user_id" not in session or action not in ("accept", "reject"):
        return redirect(url_for("login"))
    status = "Accepted" if action == "accept" else "Rejected"
    with get_db() as db:
        db.execute("""
            UPDATE requests SET status = ?
            WHERE id = ? AND listing_id IN
            (SELECT id FROM listings WHERE owner_id = ?)
        """, (status, request_id, session["user_id"]))
    flash(f"Request {status.lower()}.")
    return redirect(url_for("dashboard"))


@app.route("/listings/<int:listing_id>/delete", methods=["POST"])
def delete_listing(listing_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    with get_db() as db:
        listing = db.execute(
            "SELECT * FROM listings WHERE id = ? AND owner_id = ?",
            (listing_id, session["user_id"])
        ).fetchone()
        if not listing:
            flash("Listing not found or you do not have permission to delete it.")
            return redirect(url_for("dashboard"))

        if listing["image_filename"]:
            file_path = UPLOAD_FOLDER / listing["image_filename"]
            if file_path.exists():
                file_path.unlink()

        db.execute("DELETE FROM requests WHERE listing_id = ?", (listing_id,))
        db.execute("DELETE FROM listings WHERE id = ? AND owner_id = ?", (listing_id, session["user_id"]))

    flash("Listing deleted.")
    return redirect(url_for("dashboard"))


@app.route("/inbox")
def inbox():
    if "user_id" not in session:
        return redirect(url_for("login"))
    uid = session["user_id"]
    with get_db() as db:
        users = db.execute("SELECT id, name, email FROM users WHERE id != ? ORDER BY name", (uid,)).fetchall()
        recent = db.execute("""
            SELECT m.*, u.name AS other_name, u.id AS other_id
            FROM messages m
            JOIN users u ON u.id = CASE WHEN m.sender_id = ? THEN m.receiver_id ELSE m.sender_id END
            WHERE m.sender_id = ? OR m.receiver_id = ?
            ORDER BY m.created_at DESC
        """, (uid, uid, uid)).fetchall()
    return render_template("inbox.html", users=users, recent=recent)


@app.route("/chat/<int:other_user_id>", methods=["GET", "POST"])
def chat(other_user_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    uid = session["user_id"]
    if other_user_id == uid:
        flash("You cannot message yourself.")
        return redirect(url_for("inbox"))

    with get_db() as db:
        other = db.execute("SELECT id, name, email FROM users WHERE id = ?", (other_user_id,)).fetchone()
        if not other:
            flash("User not found.")
            return redirect(url_for("inbox"))

        if request.method == "POST":
            body = request.form.get("body", "").strip()
            if body:
                db.execute(
                    "INSERT INTO messages (sender_id, receiver_id, body) VALUES (?, ?, ?)",
                    (uid, other_user_id, body)
                )
            return redirect(url_for("chat", other_user_id=other_user_id))

        msgs = db.execute("""
            SELECT messages.*, users.name AS sender_name
            FROM messages
            JOIN users ON users.id = messages.sender_id
            WHERE (sender_id = ? AND receiver_id = ?) OR (sender_id = ? AND receiver_id = ?)
            ORDER BY messages.created_at ASC, messages.id ASC
        """, (uid, other_user_id, other_user_id, uid)).fetchall()

    return render_template("chat.html", other=other, messages=msgs)


@app.route("/webinars", methods=["GET", "POST"])
def webinars():
    if request.method == "POST":
        if "user_id" not in session:
            return redirect(url_for("login"))
        title = request.form.get("title", "").strip()
        topic = request.form.get("topic", "").strip()
        meeting_url = request.form.get("meeting_url", "").strip()
        scheduled_for = request.form.get("scheduled_for", "").strip()

        if not title or not topic or not meeting_url:
            flash("Please enter title, topic, and meeting link (Google Meet / Zoom / Jitsi).")
            return redirect(url_for("webinars"))

        if not (meeting_url.startswith("http://") or meeting_url.startswith("https://")):
            meeting_url = "https://" + meeting_url

        with get_db() as db:
            db.execute("""
                INSERT INTO webinars (title, topic, meeting_url, scheduled_for, host_id)
                VALUES (?, ?, ?, ?, ?)
            """, (title, topic, meeting_url, scheduled_for, session["user_id"]))
        flash("Webinar session posted.")
        return redirect(url_for("webinars"))

    with get_db() as db:
        sessions_list = db.execute("""
            SELECT webinars.*, users.name AS host_name
            FROM webinars JOIN users ON users.id = webinars.host_id
            ORDER BY webinars.created_at DESC
        """).fetchall()
    return render_template("webinars.html", webinars=sessions_list)


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
