"""
routes/admin.py – Admin-only user management panel.

Only users with is_admin=True can access any route here.
Provides: user list, create user, toggle active/admin, delete user.
"""

from flask import (
    Blueprint, render_template, redirect, url_for,
    request, flash, g, abort
)
from flask_login import login_required, current_user
from sqlalchemy import func

from db import get_session
from models import User

admin = Blueprint("admin", __name__, url_prefix="/admin")


def get_db():
    if "db" not in g:
        g.db = get_session()
    return g.db


@admin.teardown_app_request
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _require_admin():
    if not current_user.is_authenticated or not current_user.is_admin:
        abort(403)


# ── User list ─────────────────────────────────────────────────────────────────

@admin.route("/users")
@login_required
def users():
    _require_admin()
    db    = get_db()
    users = db.query(User).order_by(User.username).all()
    return render_template("admin/users.html", users=users)


# ── Create user ───────────────────────────────────────────────────────────────

@admin.route("/users/create", methods=["GET", "POST"])
@login_required
def create_user():
    _require_admin()
    db = get_db()

    if request.method == "POST":
        username  = request.form.get("username",  "").strip()
        email     = request.form.get("email",     "").strip().lower()
        password  = request.form.get("password",  "")
        is_admin  = bool(request.form.get("is_admin"))

        errors = []
        if len(username) < 3:
            errors.append("Username must be at least 3 characters.")
        if "@" not in email:
            errors.append("Enter a valid email address.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        if db.query(User).filter_by(username=username).first():
            errors.append("Username already taken.")
        if db.query(User).filter_by(email=email).first():
            errors.append("Email already registered.")

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("admin/create_user.html")

        user = User(username=username, email=email, is_admin=is_admin, is_active=True)
        user.set_password(password)
        db.add(user)
        db.commit()
        flash(f"User '{username}' created.", "success")
        return redirect(url_for("admin.users"))

    return render_template("admin/create_user.html")


# ── Toggle admin / active ─────────────────────────────────────────────────────

@admin.route("/users/<int:user_id>/toggle-admin", methods=["POST"])
@login_required
def toggle_admin(user_id):
    _require_admin()
    if user_id == current_user.id:
        flash("You cannot change your own admin status.", "error")
        return redirect(url_for("admin.users"))

    db   = get_db()
    user = db.query(User).get(user_id)
    if not user:
        abort(404)
    user.is_admin = not user.is_admin
    db.commit()
    flash(f"{'Granted' if user.is_admin else 'Revoked'} admin for '{user.username}'.", "success")
    return redirect(url_for("admin.users"))


@admin.route("/users/<int:user_id>/toggle-active", methods=["POST"])
@login_required
def toggle_active(user_id):
    _require_admin()
    if user_id == current_user.id:
        flash("You cannot disable your own account.", "error")
        return redirect(url_for("admin.users"))

    db   = get_db()
    user = db.query(User).get(user_id)
    if not user:
        abort(404)
    user.is_active = not user.is_active
    db.commit()
    flash(f"User '{user.username}' {'enabled' if user.is_active else 'disabled'}.", "success")
    return redirect(url_for("admin.users"))


# ── Reset password ────────────────────────────────────────────────────────────

@admin.route("/users/<int:user_id>/reset-password", methods=["GET", "POST"])
@login_required
def reset_password(user_id):
    _require_admin()
    db   = get_db()
    user = db.query(User).get(user_id)
    if not user:
        abort(404)

    if request.method == "POST":
        new_pw  = request.form.get("password",  "")
        new_pw2 = request.form.get("password2", "")
        if len(new_pw) < 8:
            flash("Password must be at least 8 characters.", "error")
        elif new_pw != new_pw2:
            flash("Passwords do not match.", "error")
        else:
            user.set_password(new_pw)
            db.commit()
            flash(f"Password reset for '{user.username}'.", "success")
            return redirect(url_for("admin.users"))

    return render_template("admin/reset_password.html", target_user=user)


# ── Delete user ───────────────────────────────────────────────────────────────

@admin.route("/users/<int:user_id>/delete", methods=["POST"])
@login_required
def delete_user(user_id):
    _require_admin()
    if user_id == current_user.id:
        flash("You cannot delete your own account.", "error")
        return redirect(url_for("admin.users"))

    db   = get_db()
    user = db.query(User).get(user_id)
    if not user:
        abort(404)
    db.delete(user)
    db.commit()
    flash(f"User '{user.username}' deleted.", "success")
    return redirect(url_for("admin.users"))
