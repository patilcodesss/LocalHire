import os, secrets
from datetime import datetime, timedelta, timezone
import requests
from flask import flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

def send_otp(email, otp):
    requests.post(
        "https://api.brevo.com/v3/smtp/email",
        headers={"api-key": os.environ["BREVO_API_KEY"]},
        json={"sender": {"name": "LocalHire", "email": os.environ["MAIL_SENDER"]},
              "to": [{"email": email}],
              "subject": "Your LocalHire code",
              "textContent": f"Your code is {otp}. It expires in 10 minutes."},
        timeout=10,
    ).raise_for_status()

def register_reset(app, db):
    @app.route("/forgot", methods=["GET", "POST"])
    def forgot():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            now = datetime.now(timezone.utc)
            recent = db.otps.find_one({"email": email, "sent_at": {"$gt": now - timedelta(seconds=60)}})
            if db.users.find_one({"email": email}) and not recent:
                otp = f"{secrets.randbelow(1000000):06d}"
                db.otps.update_one({"email": email}, {"$set": {
                    "hash": generate_password_hash(otp), "attempts": 0, "sent_at": now,
                    "expires_at": now + timedelta(minutes=10)}}, upsert=True)
                try:
                    send_otp(email, otp)
                except Exception:
                    app.logger.exception("OTP email failed")
            session["reset_email"] = email
            flash("If that email is registered, a code has been sent.")
            return redirect(url_for("reset"))
        return render_template("reset.html", step="email")

    @app.route("/reset", methods=["GET", "POST"])
    def reset():
        email = session.get("reset_email")
        if not email:
            return redirect(url_for("forgot"))
        if request.method == "POST":
            password = request.form.get("password", "")
            if len(password) < 8:
                flash("Passwords need at least 8 characters.")
            else:
                record = db.otps.find_one_and_update(
                    {"email": email, "attempts": {"$lt": 5},
                     "expires_at": {"$gt": datetime.now(timezone.utc)}},
                    {"$inc": {"attempts": 1}})
                if record and check_password_hash(record["hash"], request.form.get("otp", "").strip()):
                    db.users.update_one({"email": email},
                        {"$set": {"password_hash": generate_password_hash(password)}})
                    db.otps.delete_one({"email": email})
                    session.pop("reset_email")
                    flash("Password changed. Log in.")
                    return redirect(url_for("login"))
                flash("That code is wrong or expired.")
        return render_template("reset.html", step="code")