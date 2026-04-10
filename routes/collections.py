"""
routes/collections.py – Personal reading collections.

Users can create named collections, add/remove books, and optionally
make them public so other users can browse them (read-only).
"""

from flask import (
    Blueprint, render_template, redirect, url_for,
    request, flash, g, abort
)
from flask_login import login_required, current_user

from db import get_session
from models import Collection, Book, collection_books

collections_bp = Blueprint("collections", __name__, url_prefix="/collections")


def get_db():
    if "db" not in g:
        g.db = get_session()
    return g.db


@collections_bp.teardown_app_request
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ── List current user's collections ──────────────────────────────────────────

@collections_bp.route("/")
@login_required
def index():
    db   = get_db()
    cols = (db.query(Collection)
              .filter_by(owner_id=current_user.id)
              .order_by(Collection.name)
              .all())
    return render_template("collections/index.html", collections=cols)


# ── Create ────────────────────────────────────────────────────────────────────

@collections_bp.route("/create", methods=["GET", "POST"])
@login_required
def create():
    if request.method == "POST":
        name      = request.form.get("name", "").strip()
        desc      = request.form.get("description", "").strip()
        is_public = bool(request.form.get("is_public"))

        if not name:
            flash("Collection name is required.", "error")
            return render_template("collections/create.html")

        db = get_db()
        if db.query(Collection).filter_by(owner_id=current_user.id, name=name).first():
            flash("You already have a collection with that name.", "error")
            return render_template("collections/create.html")

        col = Collection(
            name=name,
            description=desc or None,
            owner_id=current_user.id,
            is_public=is_public,
        )
        db.add(col)
        db.commit()
        flash(f"Collection '{name}' created.", "success")
        return redirect(url_for("collections.view", col_id=col.id))

    return render_template("collections/create.html")


# ── View a collection ─────────────────────────────────────────────────────────

@collections_bp.route("/<int:col_id>")
@login_required
def view(col_id):
    db  = get_db()
    col = db.query(Collection).get(col_id)
    if not col:
        abort(404)
    if col.owner_id != current_user.id and not col.is_public and not current_user.is_admin:
        abort(403)
    return render_template("collections/view.html", col=col)


# ── Edit metadata ─────────────────────────────────────────────────────────────

@collections_bp.route("/<int:col_id>/edit", methods=["GET", "POST"])
@login_required
def edit(col_id):
    db  = get_db()
    col = db.query(Collection).get(col_id)
    if not col:
        abort(404)
    if col.owner_id != current_user.id and not current_user.is_admin:
        abort(403)

    if request.method == "POST":
        name      = request.form.get("name", "").strip()
        desc      = request.form.get("description", "").strip()
        is_public = bool(request.form.get("is_public"))

        if not name:
            flash("Collection name is required.", "error")
        else:
            col.name        = name
            col.description = desc or None
            col.is_public   = is_public
            db.commit()
            flash("Collection updated.", "success")
            return redirect(url_for("collections.view", col_id=col.id))

    return render_template("collections/edit.html", col=col)


# ── Delete ────────────────────────────────────────────────────────────────────

@collections_bp.route("/<int:col_id>/delete", methods=["POST"])
@login_required
def delete(col_id):
    db  = get_db()
    col = db.query(Collection).get(col_id)
    if not col:
        abort(404)
    if col.owner_id != current_user.id and not current_user.is_admin:
        abort(403)
    name = col.name
    db.delete(col)
    db.commit()
    flash(f"Collection '{name}' deleted.", "success")
    return redirect(url_for("collections.index"))


# ── Add a book ────────────────────────────────────────────────────────────────

@collections_bp.route("/<int:col_id>/add/<int:book_id>", methods=["POST"])
@login_required
def add_book(col_id, book_id):
    db  = get_db()
    col = db.query(Collection).get(col_id)
    if not col or col.owner_id != current_user.id:
        abort(403)

    book = db.query(Book).get(book_id)
    if not book:
        abort(404)

    if book not in col.books:
        col.books.append(book)
        db.commit()
        flash(f"Added to '{col.name}'.", "success")
    else:
        flash(f"Already in '{col.name}'.", "info")

    return redirect(request.referrer or url_for("web.book_detail", book_id=book_id))


# ── Remove a book ─────────────────────────────────────────────────────────────

@collections_bp.route("/<int:col_id>/remove/<int:book_id>", methods=["POST"])
@login_required
def remove_book(col_id, book_id):
    db  = get_db()
    col = db.query(Collection).get(col_id)
    if not col or col.owner_id != current_user.id:
        abort(403)

    book = db.query(Book).get(book_id)
    if book and book in col.books:
        col.books.remove(book)
        db.commit()
        flash(f"Removed from '{col.name}'.", "success")

    return redirect(request.referrer or url_for("collections.view", col_id=col_id))
