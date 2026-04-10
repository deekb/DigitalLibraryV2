"""
routes/opds.py – OPDS Atom feed + download + cover endpoints.

All data comes from SQLite; covers are served from static/covers/.
"""

import os
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, Response, send_file, abort, url_for, g, request
from sqlalchemy import func, text

from db import get_session
from models import Book
from config import FEED_TITLE, FEED_ID, COVER_DIR, EPUB_DIR, PAGE_SIZE

opds = Blueprint("opds", __name__)

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "opds": "http://opds-spec.org/2010/catalog",
    "dc":   "http://purl.org/dc/terms/",
}


# ── Session lifecycle ─────────────────────────────────────────────────────────

def get_db():
    if "db" not in g:
        g.db = get_session()
    return g.db


@opds.teardown_app_request
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cover_mime(ext: str) -> str:
    return "image/jpeg" if ext in (".jpg", ".jpeg") else f"image/{ext.lstrip('.')}"


def _build_feed(books: list[Book], self_url: str) -> bytes:
    from lxml import etree

    ATOM = NS["atom"]

    def sub(parent, tag, text_val=None, ns="atom", **attrs):
        child = etree.SubElement(parent, f"{{{NS[ns]}}}{tag}", **attrs)
        if text_val is not None:
            child.text = text_val
        return child

    feed = etree.Element(
        f"{{{ATOM}}}feed",
        nsmap={None: ATOM, "opds": NS["opds"], "dc": NS["dc"]},
    )
    sub(feed, "id",      FEED_ID)
    sub(feed, "title",   FEED_TITLE)
    sub(feed, "updated", _now_iso())
    etree.SubElement(feed, f"{{{ATOM}}}link",
                     rel="self", href=self_url,
                     type="application/atom+xml;profile=opds-catalog;kind=acquisition")
    etree.SubElement(feed, f"{{{ATOM}}}link",
                     rel="start",
                     href=url_for("opds.opds_catalog", _external=True),
                     type="application/atom+xml;profile=opds-catalog;kind=navigation")

    for book in books:
        entry = sub(feed, "entry")
        sub(entry, "id",      f"urn:epub:{book.id}")
        sub(entry, "title",   book.title or book.filename)
        sub(entry, "updated", _now_iso())
        auth = sub(entry, "author")
        sub(auth,  "name",    book.author or "Unknown")

        if book.description:
            sub(entry, "summary",   book.description)
        if book.language:
            sub(entry, "language",  book.language,         ns="dc")
        if book.publisher:
            sub(entry, "publisher", book.publisher,        ns="dc")
        if book.publication_date:
            sub(entry, "issued",    book.publication_date, ns="dc")

        if book.cover_path:
            ext      = book.cover_ext or ".jpg"
            mime     = _cover_mime(ext)
            cov_url  = url_for("opds.cover", book_id=book.id, _external=True)
            etree.SubElement(entry, f"{{{ATOM}}}link",
                             rel="http://opds-spec.org/image",
                             href=cov_url, type=mime)
            etree.SubElement(entry, f"{{{ATOM}}}link",
                             rel="http://opds-spec.org/image/thumbnail",
                             href=cov_url, type=mime)

        etree.SubElement(entry, f"{{{ATOM}}}link",
                         rel="http://opds-spec.org/acquisition",
                         href=url_for("opds.download", book_id=book.id, _external=True),
                         type="application/epub+zip")
        etree.SubElement(entry, f"{{{ATOM}}}link",
                         rel="alternate",
                         href=url_for("web.book_detail", book_id=book.id, _external=True),
                         type="text/html")

    return etree.tostring(feed, xml_declaration=True, encoding="UTF-8", pretty_print=True)


# ═══════════════════════════════════════════════════════════════════════════════
#  Endpoints
# ═══════════════════════════════════════════════════════════════════════════════

@opds.route("/opds")
@opds.route("/opds/catalog")
def opds_catalog():
    db   = get_db()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1

    books = (db.query(Book)
               .order_by(Book.title)
               .offset((page - 1) * PAGE_SIZE)
               .limit(PAGE_SIZE)
               .all())

    self_url = url_for("opds.opds_catalog", page=page, _external=True)
    return Response(
        _build_feed(books, self_url),
        mimetype="application/atom+xml;profile=opds-catalog",
    )


@opds.route("/opds/cover/<int:book_id>")
def cover(book_id):
    db   = get_db()
    book = db.query(Book).get(book_id)
    if not book or not book.cover_path:
        abort(404)

    # cover_path is relative to COVER_DIR
    cover_file = os.path.join(str(COVER_DIR), book.cover_path)
    if not os.path.isfile(cover_file):
        abort(404)

    ext  = book.cover_ext or ".jpg"
    mime = _cover_mime(ext)
    return send_file(cover_file, mimetype=mime)


@opds.route("/opds/download/<int:book_id>")
def download(book_id):
    db   = get_db()
    book = db.query(Book).get(book_id)
    if not book:
        abort(404)

    epub_path = book.epub_path
    if not os.path.isfile(epub_path):
        abort(404)

    return send_file(
        epub_path,
        mimetype="application/epub+zip",
        as_attachment=True,
        download_name=os.path.basename(epub_path),
    )
