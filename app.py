import os
from datetime import datetime, timezone
from functools import wraps

from bson import ObjectId
from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from flask_wtf import CSRFProtect
from pymongo import MongoClient
from werkzeug.security import check_password_hash, generate_password_hash
from ai import draft_job
from reset import register_reset

load_dotenv()
app = Flask(__name__)
app.secret_key = os.environ["SECRET_KEY"]
CSRFProtect(app)

db = MongoClient(os.environ["MONGO_URI"])["localhire"]
db.users.create_index("email", unique=True)

CATEGORIES = ["Electrician", "Plumber", "Carpenter", "Painter", "Tutor", "Cleaner", "Other"]


def login_required(role=None):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login"))
            if role and session["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def field(name):
    return request.form.get(name, "").strip()


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        role, email = field("role"), field("email").lower()
        password = request.form.get("password", "")
        if role not in ("customer", "worker") or not (field("name") and email and field("phone")) or len(password) < 8:
            flash("Fill in every field. Passwords need at least 8 characters.")
        elif db.users.find_one({"email": email}):
            flash("That email is already registered. Log in instead.")
        else:
            db.users.insert_one({"name": field("name"), "email": email, "phone": field("phone"),
                                 "role": role, "password_hash": generate_password_hash(password)})
            flash("Account created. Log in to continue.")
            return redirect(url_for("login"))
    return render_template("auth.html", mode="register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = db.users.find_one({"email": field("email").lower()})
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session.update(user_id=str(user["_id"]), name=user["name"], role=user["role"])
            return redirect(url_for("jobs"))
        flash("Email or password is incorrect.")
    return render_template("auth.html", mode="login")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/", methods=["GET"])
@login_required()
def jobs():
    uid = session["user_id"]
    category, area = request.args.get("category", ""), request.args.get("area", "").strip()
    if session["role"] == "customer":
        query = {"customer_id": uid}
    else:
        query = {"$or": [{"status": "Open"}, {"worker_id": uid}]}
    if category in CATEGORIES:
        query["category"] = category
    if area:
        query["area_key"] = area.lower()
    found = list(db.jobs.find(query).sort("created_at", -1))
    ids = {j.get("customer_id") for j in found} | {j.get("worker_id") for j in found}
    people = {str(u["_id"]): u for u in db.users.find(
        {"_id": {"$in": [ObjectId(i) for i in ids if i]}}, {"name": 1, "phone": 1})}
    return render_template("jobs.html", jobs=found, people=people, categories=CATEGORIES)


@app.post("/jobs")
@login_required("customer")
def post_job():
    title, description, area = field("title"), field("description"), field("area")
    if not (title and description and area) or field("category") not in CATEGORIES:
        flash("Fill in every field to post a job.")
    else:
        db.jobs.insert_one({"title": title, "description": description, "area": area,
                            "area_key": area.lower(), "category": field("category"),
                            "customer_id": session["user_id"], "worker_id": None,
                            "status": "Open", "created_at": datetime.now(timezone.utc)})
        flash("Job posted.")
    return redirect(url_for("jobs"))

@app.post("/jobs/draft")
@login_required("customer")
def draft():
    rough = field("rough")[:600]
    if not rough:
        return {"error": "Describe the work first."}, 400
    try:
        return draft_job(rough, CATEGORIES)
    except Exception:
        app.logger.exception("AI draft failed")
        return {"error": "AI is unavailable. Fill in the form yourself."}, 502
    
def change_job(job_id, match, update, success):
    if not ObjectId.is_valid(job_id):
        abort(404)
    # The filter and update run as one step, so two workers cannot take the same job
    result = db.jobs.update_one({"_id": ObjectId(job_id), **match}, {"$set": update})
    flash(success if result.modified_count else "That job is no longer available.")
    return redirect(url_for("jobs"))


@app.post("/jobs/<job_id>/accept")
@login_required("worker")
def accept(job_id):
    return change_job(job_id, {"status": "Open"},
                      {"status": "Accepted", "worker_id": session["user_id"]}, "Job accepted.")


@app.post("/jobs/<job_id>/complete")
@login_required("customer")
def complete(job_id):
    return change_job(job_id, {"status": "Accepted", "customer_id": session["user_id"]},
                      {"status": "Completed"}, "Job marked as completed.")
register_reset(app, db)
if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
