"""
routes/web.py – HTML browsing routes (requires login).
"""

import json

from flask import Blueprint, render_template, request, redirect, abort, g
from flask_login import login_required, current_user
from sqlalchemy import text, func

from db import get_session
from models import Book, Collection
from config import ALPHABET, FEED_TITLE, PAGE_SIZE, RECENT_LIMIT

web = Blueprint("web", __name__)


def get_db():
    if "db" not in g:
        g.db = get_session()
    return g.db


@web.teardown_app_request
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _ctx(**kwargs):
    return {"feed_title": FEED_TITLE, **kwargs}


def _page_int() -> int:
    try:
        return max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        return 1


def _paginate(query, page: int):
    total = query.count()
    items = query.offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    return items, total, pages


def _user_collections():
    """Return current user's collections for the 'add to collection' dropdown."""
    if not current_user.is_authenticated:
        return []
    db = get_db()
    return (db.query(Collection)
              .filter_by(owner_id=current_user.id)
              .order_by(Collection.name)
              .all())


# ── Routes ────────────────────────────────────────────────────────────────────

@web.route("/")
@login_required
def index():
    db    = get_db()
    total = db.query(func.count(Book.id)).scalar()
    return render_template("index.html", **_ctx(
        back_url=None,
        total_books=total,
    ))


@web.route("/books")
@login_required
def all_books():
    db   = get_db()
    page = _page_int()
    q    = db.query(Book).order_by(Book.title)
    books, total, pages = _paginate(q, page)
    return render_template("book_grid.html", **_ctx(
        back_url="/",
        page_heading="All Books",
        books=books,
        page=page,
        total_pages=pages,
        total_books=total,
    ))


@web.route("/books/recent")
@login_required
def recent_books():
    db    = get_db()
    books = (db.query(Book)
               .order_by(Book.added_on.desc())
               .limit(RECENT_LIMIT)
               .all())
    return render_template("book_grid.html", **_ctx(
        back_url="/",
        page_heading="Recent Books",
        books=books,
        page=1,
        total_pages=1,
        total_books=len(books),
    ))


@web.route("/books/by-year")
@login_required
def by_year_index():
    db   = get_db()
    rows = db.execute(text(
        "SELECT substr(publication_date, 1, 4) AS yr, COUNT(*) AS cnt "
        "FROM books "
        "WHERE publication_date IS NOT NULL AND publication_date != '' "
        "  AND substr(publication_date,1,4) GLOB '[0-9][0-9][0-9][0-9]' "
        "GROUP BY yr ORDER BY yr DESC"
    )).fetchall()
    years = [(r[0], r[1]) for r in rows]
    return render_template("by_year.html", **_ctx(back_url="/", years=years))


@web.route("/books/by-year/<year>")
@login_required
def by_year(year):
    db   = get_db()
    page = _page_int()
    q    = (db.query(Book)
              .filter(Book.publication_date.like(f"{year}%"))
              .order_by(Book.title))
    books, total, pages = _paginate(q, page)
    return render_template("book_grid.html", **_ctx(
        back_url="/books/by-year",
        page_heading=f"Books from {year}",
        books=books, page=page, total_pages=pages, total_books=total,
    ))


@web.route("/books/by-author")
@login_required
def by_author_index():
    db   = get_db()
    rows = db.execute(text(
        "SELECT UPPER(SUBSTR(author_sort, 1, 1)) AS letter, COUNT(DISTINCT author_sort) AS cnt "
        "FROM books GROUP BY letter ORDER BY letter"
    )).fetchall()
    counts = {}
    for letter_raw, cnt in rows:
        letter = letter_raw if (letter_raw and letter_raw.isalpha()) else "#"
        counts[letter] = counts.get(letter, 0) + cnt
    letters = [(l, counts[l]) for l in ALPHABET if l in counts]
    return render_template("by_author_index.html", **_ctx(
        back_url="/", letters=letters, total_authors=sum(counts.values()),
    ))


@web.route("/books/by-author/<letter>")
@login_required
def by_author_letter(letter):
    letter = letter.upper()
    db     = get_db()
    page   = _page_int()

    if letter == "#":
        where, params = "WHERE author_sort GLOB '[^a-zA-Z]*'", {}
    else:
        where, params = "WHERE author_sort LIKE :prefix", {"prefix": f"{letter.lower()}%"}

    total_authors = db.execute(
        text(f"SELECT COUNT(DISTINCT author_sort) FROM books {where}"), params
    ).scalar() or 0

    total_pages = max(1, (total_authors + PAGE_SIZE - 1) // PAGE_SIZE)
    rows = db.execute(text(
        f"SELECT author_sort, MIN(authors) AS sample_authors, COUNT(*) AS cnt "
        f"FROM books {where} GROUP BY author_sort ORDER BY author_sort "
        f"LIMIT :limit OFFSET :offset"
    ), {**params, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}).fetchall()

    authors = []
    for sort_name, sample_json, cnt in rows:
        try:
            names   = json.loads(sample_json or "[]")
            display = names[0] if names else sort_name
        except (ValueError, TypeError):
            display = sort_name
        authors.append((display, cnt))

    present_rows = db.execute(text(
        "SELECT DISTINCT UPPER(SUBSTR(author_sort,1,1)) FROM books"
    )).fetchall()
    present  = {l if (l and l.isalpha()) else "#" for (l,) in present_rows}
    alphabet = [l for l in ALPHABET if l in present]

    return render_template("by_author_letter.html", **_ctx(
        back_url="/books/by-author",
        letter=letter, authors=authors, alphabet=alphabet,
        page=page, total_pages=total_pages, total_authors=total_authors,
    ))


@web.route("/books/by-author/<letter>/<path:author_name>")
@login_required
def author_books(letter, author_name):
    db   = get_db()
    page = _page_int()
    q    = (db.query(Book)
              .filter(Book.authors.contains(author_name))
              .order_by(Book.title))
    books, total, pages = _paginate(q, page)
    return render_template("book_grid.html", **_ctx(
        back_url=f"/books/by-author/{letter}",
        page_heading=author_name,
        books=books, page=page, total_pages=pages, total_books=total,
    ))


@web.route("/book/<int:book_id>")
@login_required
def book_detail(book_id):
    db   = get_db()
    book = db.query(Book).get(book_id)
    if not book:
        abort(404)

    user_collections = _user_collections()
    # Which of the user's collections already contain this book?
    in_collections = {
        col.id for col in user_collections if book in col.books
    }

    return render_template("book_detail.html", **_ctx(
        back_url=request.referrer or "/books",
        book=book,
        user_collections=user_collections,
        in_collections=in_collections,
    ))


@web.route("/search")
@login_required
def search():
    query = request.args.get("q", "").strip()
    if not query:
        return redirect("/")

    db   = get_db()
    page = _page_int()

    fts_query = query.replace('"', '""')
    try:
        id_rows = db.execute(text(
            "SELECT rowid FROM books_fts WHERE books_fts MATCH :q ORDER BY rank LIMIT 2000"
        ), {"q": fts_query}).fetchall()
        ids = [r[0] for r in id_rows]
    except Exception:
        like    = f"%{query}%"
        id_rows = db.execute(text(
            "SELECT id FROM books WHERE title LIKE :q OR authors LIKE :q OR description LIKE :q LIMIT 2000"
        ), {"q": like}).fetchall()
        ids = [r[0] for r in id_rows]

    total    = len(ids)
    pages    = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page_ids = ids[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]

    if page_ids:
        books    = db.query(Book).filter(Book.id.in_(page_ids)).all()
        id_order = {bid: i for i, bid in enumerate(page_ids)}
        books.sort(key=lambda b: id_order.get(b.id, 9999))
    else:
        books = []

    return render_template("search.html", **_ctx(
        back_url="/", query=query, search_query=query,
        books=books, page=page, total_pages=pages, total_books=total,
    ))
