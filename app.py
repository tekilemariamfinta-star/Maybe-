import os
from functools import wraps
from decimal import Decimal, InvalidOperation
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
import mysql.connector
from mysql.connector import Error

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "change-this-development-secret")

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "kickoff_db"),
}

# Project demonstration payment details. These are display-only references:
# no bank/mobile-money API is connected and no real payment is processed.
PAYMENT_DETAILS = {
    "CBE": os.getenv("DEMO_CBE_ACCOUNT", "1000653924578"),
    "Telebirr": os.getenv("DEMO_TELEBIRR_NUMBER", "0967042672"),
}

MATCHES = [
    {"id": 1, "league": "Premier League", "home": "Arsenal", "away": "Chelsea",
     "time": "Demo fixture", "odds": {"home": Decimal("1.85"), "draw": Decimal("3.40"), "away": Decimal("4.20")}},
    {"id": 2, "league": "La Liga", "home": "Real Madrid", "away": "Barcelona",
     "time": "Demo fixture", "odds": {"home": Decimal("2.10"), "draw": Decimal("3.60"), "away": Decimal("2.85")}},
    {"id": 3, "league": "Serie A", "home": "Inter", "away": "AC Milan",
     "time": "Demo fixture", "odds": {"home": Decimal("1.95"), "draw": Decimal("3.25"), "away": Decimal("3.75")}},
]

def db():
    return mysql.connector.connect(**DB_CONFIG)

def init_db():
    """Create project tables. Create the database itself before first run (see README)."""
    conn = db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INT AUTO_INCREMENT PRIMARY KEY,
            username VARCHAR(60) NOT NULL UNIQUE,
            password_hash VARCHAR(255) NOT NULL,
            role ENUM('user','admin') NOT NULL DEFAULT 'user',
            balance DECIMAL(12,2) NOT NULL DEFAULT 1000.00,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            transaction_type ENUM('deposit','withdrawal') NOT NULL,
            method ENUM('CBE','Telebirr') NOT NULL,
            amount DECIMAL(12,2) NOT NULL,
            reference_note VARCHAR(120),
            status ENUM('pending','approved','rejected') NOT NULL DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS bets (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            match_name VARCHAR(120) NOT NULL,
            selection_name VARCHAR(60) NOT NULL,
            odds DECIMAL(7,2) NOT NULL,
            stake DECIMAL(12,2) NOT NULL,
            potential_return DECIMAL(12,2) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'demo_pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)
    conn.commit()
    cur.close()
    conn.close()

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id") or session.get("role") != "admin":
            flash("Admin access is required.", "error")
            return redirect(url_for("home"))
        return fn(*args, **kwargs)
    return wrapper

def get_user():
    conn = db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT id, username, role, balance FROM users WHERE id=%s", (session["user_id"],))
    user = cur.fetchone()
    cur.close()
    conn.close()
    return user

@app.route("/")
def home():
    user = get_user() if session.get("user_id") else None
    return render_template("index.html", user=user, matches=MATCHES)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if len(username) < 3 or len(password) < 8:
            flash("Username must be at least 3 characters and password at least 8 characters.", "error")
            return redirect(url_for("register"))
        conn = db()
        cur = conn.cursor()
        try:
            cur.execute("INSERT INTO users (username, password_hash) VALUES (%s,%s)",
                        (username, generate_password_hash(password)))
            conn.commit()
            flash("Account created. You can now log in.", "success")
            return redirect(url_for("login"))
        except Error:
            conn.rollback()
            flash("That username may already be taken.", "error")
        finally:
            cur.close()
            conn.close()
    return render_template("auth.html", mode="register")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = db()
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT * FROM users WHERE username=%s", (username,))
        user = cur.fetchone()
        cur.close()
        conn.close()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("home"))
        flash("Invalid username or password.", "error")
    return render_template("auth.html", mode="login")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/wallet", methods=["GET", "POST"])
@login_required
def wallet():
    if request.method == "POST":
        try:
            amount = Decimal(request.form.get("amount", "0"))
        except InvalidOperation:
            amount = Decimal("0")
        kind = request.form.get("kind")
        method = request.form.get("method")
        note = request.form.get("reference_note", "").strip()[:120]
        if amount <= 0 or amount > Decimal("1000000") or kind not in ("deposit", "withdrawal") or method not in ("CBE", "Telebirr"):
            flash("Enter a valid amount, transaction type and payment method.", "error")
            return redirect(url_for("wallet"))
        conn = db()
        cur = conn.cursor()
        cur.execute("""INSERT INTO transactions
            (user_id, transaction_type, method, amount, reference_note)
            VALUES (%s,%s,%s,%s,%s)""",
            (session["user_id"], kind, method, str(amount.quantize(Decimal("0.01"))), note))
        conn.commit()
        cur.close()
        conn.close()
        flash("Demo request submitted. No real payment was sent or received. Admin approval is simulated.", "success")
        return redirect(url_for("wallet"))

    user = get_user()
    conn = db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM transactions WHERE user_id=%s ORDER BY created_at DESC", (session["user_id"],))
    transactions = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("wallet.html", user=user, transactions=transactions, payment_details=PAYMENT_DETAILS)

@app.route("/bet", methods=["POST"])
@login_required
def place_bet():
    try:
        match_id = int(request.form.get("match_id", "0"))
        stake = Decimal(request.form.get("stake", "0"))
        selection = request.form.get("selection")
    except (ValueError, InvalidOperation):
        flash("Invalid bet details.", "error")
        return redirect(url_for("home"))
    match = next((m for m in MATCHES if m["id"] == match_id), None)
    if not match or selection not in ("home", "draw", "away") or stake <= 0:
        flash("Select a valid match and stake.", "error")
        return redirect(url_for("home"))
    odds = match["odds"][selection]
    conn = db()
    cur = conn.cursor()
    try:
        conn.start_transaction()
        cur.execute("SELECT balance FROM users WHERE id=%s FOR UPDATE", (session["user_id"],))
        row = cur.fetchone()
        if not row or Decimal(row[0]) < stake:
            conn.rollback()
            flash("Insufficient demo wallet balance.", "error")
            return redirect(url_for("home"))
        selection_name = {"home": match["home"], "draw": "Draw", "away": match["away"]}[selection]
        cur.execute("UPDATE users SET balance=balance-%s WHERE id=%s", (str(stake), session["user_id"]))
        cur.execute("""INSERT INTO bets
            (user_id,match_name,selection_name,odds,stake,potential_return)
            VALUES (%s,%s,%s,%s,%s,%s)""",
            (session["user_id"], f'{match["home"]} vs {match["away"]}', selection_name,
             str(odds), str(stake), str((stake * odds).quantize(Decimal("0.01")))))
        conn.commit()
        flash("Demo bet placed using project credits only.", "success")
    except Error:
        conn.rollback()
        flash("Could not place the demo bet.", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("home"))

@app.route("/my-bets")
@login_required
def my_bets():
    conn = db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM bets WHERE user_id=%s ORDER BY created_at DESC", (session["user_id"],))
    bets = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("bets.html", bets=bets)

@app.route("/admin")
@admin_required
def admin():
    conn = db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""SELECT t.*,u.username FROM transactions t
                   JOIN users u ON u.id=t.user_id ORDER BY t.created_at DESC""")
    transactions = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("admin.html", transactions=transactions)

@app.route("/admin/transaction/<int:transaction_id>/<action>", methods=["POST"])
@admin_required
def review_transaction(transaction_id, action):
    if action not in ("approve", "reject"):
        return redirect(url_for("admin"))
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        conn.start_transaction()
        cur.execute("SELECT * FROM transactions WHERE id=%s FOR UPDATE", (transaction_id,))
        tx = cur.fetchone()
        if not tx or tx["status"] != "pending":
            conn.rollback()
            flash("Transaction is no longer pending.", "error")
            return redirect(url_for("admin"))
        status = "approved" if action == "approve" else "rejected"
        if action == "approve":
            # Project simulation only: approving a deposit adds demo credits;
            # approving a withdrawal subtracts credits if available.
            cur.execute("SELECT balance FROM users WHERE id=%s FOR UPDATE", (tx["user_id"],))
            balance = Decimal(cur.fetchone()["balance"])
            amount = Decimal(tx["amount"])
            if tx["transaction_type"] == "deposit":
                cur.execute("UPDATE users SET balance=balance+%s WHERE id=%s", (str(amount), tx["user_id"]))
            elif balance >= amount:
                cur.execute("UPDATE users SET balance=balance-%s WHERE id=%s", (str(amount), tx["user_id"]))
            else:
                conn.rollback()
                flash("User does not have enough demo credits for this withdrawal request.", "error")
                return redirect(url_for("admin"))
        cur.execute("UPDATE transactions SET status=%s WHERE id=%s", (status, transaction_id))
        conn.commit()
        flash(f"Demo transaction {status}. No real funds moved.", "success")
    except Error:
        conn.rollback()
        flash("Could not update transaction.", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("admin"))

if __name__ == "__main__":
    try:
        init_db()
    except Error as exc:
        raise SystemExit(f"MySQL connection failed: {exc}. Check README setup steps.")
    app.run(debug=True)
