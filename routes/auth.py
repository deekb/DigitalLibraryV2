"""
routes/auth.py – Login, logout, registration, and password change.

Registration is open by default so the first user can create an account.
The first registered user is automatically made an admin.
Subsequent registrations can be disabled by setting REGISTRATION_OPEN=0.
"""

import os
from datetime import datetime

from flask import (
    Blueprint, render_template, redirect, url_for,
    request, flash, g
)
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy import func

from db import get_session
from models import User

auth = Blueprint("auth", __name__, url_prefix="/auth")

REGISTRATION_OPEN = os.environ.get("REGISTRATION_OPEN", "1") != "0"


def get_db():
    if "db" not in g:
        g.db = get_session()
    return g.db


@auth.teardown_app_request
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ── Login ─────────────────────────────────────────────────────────────────────

@auth.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("web.index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        remember = bool(request.form.get("remember"))

        db   = get_db()
        user = db.query(User).filter_by(username=username).first()

        if not user or not user.check_password(password):
            flash("Invalid username or password.", "error")
            return render_template("auth/login.html")

        if not user.is_active:
            flash("Your account has been disabled.", "error")
            return render_template("auth/login.html")

        user.last_login = datetime.utcnow()
        db.commit()
        login_user(user, remember=remember)
        next_page = request.args.get("next") or url_for("web.index")
        return redirect(next_page)

    return render_template("auth/login.html")


# ── Logout ────────────────────────────────────────────────────────────────────

@auth.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You've been logged out.", "info")
    return redirect(url_for("auth.login"))


# ── Register ──────────────────────────────────────────────────────────────────

@auth.route("/register", methods=["GET", "POST"])
def register():
    db = get_db()

    # Check if registration is open or if no users exist yet (bootstrap)
    user_count = db.query(func.count(User.id)).scalar()
    if not REGISTRATION_OPEN and user_count > 0:
        flash("Registration is currently closed.", "error")
        return redirect(url_for("auth.login"))

    if current_user.is_authenticated:
        return redirect(url_for("web.index"))

    if request.method == "POST":
        username  = request.form.get("username",  "").strip()
        email     = request.form.get("email",     "").strip().lower()
        password  = request.form.get("password",  "")
        password2 = request.form.get("password2", "")

        errors = []
        if len(username) < 3:
            errors.append("Username must be at least 3 characters.")
        if "@" not in email:
            errors.append("Enter a valid email address.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        if password != password2:
            errors.append("Passwords do not match.")
        if db.query(User).filter_by(username=username).first():
            errors.append("Username already taken.")
        if db.query(User).filter_by(email=email).first():
            errors.append("Email already registered.")

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("auth/register.html")

        is_first = user_count == 0
        user = User(
            username=username,
            email=email,
            is_admin=is_first,   # first user becomes admin
            is_active=True,
        )
        user.set_password(password)
        db.add(user)
        db.commit()

        flash(f"Account created{'  — you have admin privileges' if is_first else ''}. Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html")


# ── Change password ───────────────────────────────────────────────────────────

@auth.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current  = request.form.get("current_password", "")
        new_pw   = request.form.get("new_password", "")
        new_pw2  = request.form.get("new_password2", "")

        if not current_user.check_password(current):
            flash("Current password is incorrect.", "error")
        elif len(new_pw) < 8:
            flash("New password must be at least 8 characters.", "error")
        elif new_pw != new_pw2:
            flash("New passwords do not match.", "error")
        else:
            db = get_db()
            user = db.query(User).get(current_user.id)
            user.set_password(new_pw)
            db.commit()
            flash("Password updated successfully.", "success")
            return redirect(url_for("web.index"))

    return render_template("auth/change_password.html")
