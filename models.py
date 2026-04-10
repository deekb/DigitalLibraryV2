"""
models.py – SQLAlchemy ORM models.

Tables:
  books       – EPUB metadata (one row per file)
  users       – Registered accounts (admin flag, hashed password)
  collections – Named lists of books owned by a user
  collection_books – Many-to-many join between collections and books
"""

from datetime import datetime
import json
import os

from sqlalchemy import (
    Column, Integer, String, Text, DateTime, Boolean,
    ForeignKey, Index, UniqueConstraint, Table
)
from sqlalchemy.orm import declarative_base, relationship
from werkzeug.security import generate_password_hash, check_password_hash

Base = declarative_base()


# ── Many-to-many join table ───────────────────────────────────────────────────

collection_books = Table(
    "collection_books",
    Base.metadata,
    Column("collection_id", Integer, ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True),
    Column("book_id",       Integer, ForeignKey("books.id",        ondelete="CASCADE"), primary_key=True),
    Column("added_on",      DateTime, default=datetime.utcnow),
)


# ── Book ─────────────────────────────────────────────────────────────────────

class Book(Base):
    __tablename__ = "books"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    title            = Column(Text,    nullable=False, default="Unknown")
    authors          = Column(Text,    nullable=False, default="[]")   # JSON list
    author_sort      = Column(Text,    nullable=False, default="unknown", index=True)
    language         = Column(String(20))
    publisher        = Column(Text)
    publication_date = Column(String(50))
    description      = Column(Text)
    identifier       = Column(Text)
    cover_path       = Column(Text)    # relative to static/covers/
    epub_path        = Column(Text,    nullable=False, unique=True)
    file_size        = Column(Integer)
    added_on         = Column(DateTime, default=datetime.utcnow)

    # Back-ref: which collection entries include this book
    collection_entries = relationship(
        "Collection", secondary=collection_books, back_populates="books"
    )

    __table_args__ = (
        Index("ix_books_author_sort", "author_sort"),
        Index("ix_books_pub_date",    "publication_date"),
    )

    def set_authors(self, authors_list: list[str]):
        clean = [a.strip() for a in (authors_list or []) if a and a.strip()]
        self.authors     = json.dumps(clean, ensure_ascii=False)
        self.author_sort = clean[0].lower() if clean else "unknown"

    def get_authors(self) -> list[str]:
        try:
            return json.loads(self.authors or "[]")
        except (ValueError, TypeError):
            return []

    @property
    def author(self) -> str:
        a = self.get_authors()
        return a[0] if a else "Unknown"

    @property
    def filename(self) -> str:
        return os.path.basename(self.epub_path)

    @property
    def cover_ext(self) -> str | None:
        if not self.cover_path:
            return None
        return os.path.splitext(self.cover_path)[1].lower() or None

    @property
    def date(self) -> str:
        return self.publication_date or ""

    def __repr__(self):
        return f"<Book id={self.id} title={self.title!r}>"


# ── User ─────────────────────────────────────────────────────────────────────

class User(Base):
    __tablename__ = "users"

    id            = Column(Integer, primary_key=True, autoincrement=True)
    username      = Column(String(80),  nullable=False, unique=True)
    email         = Column(String(200), nullable=False, unique=True)
    password_hash = Column(String(256), nullable=False)
    is_admin      = Column(Boolean, default=False, nullable=False)
    is_active     = Column(Boolean, default=True,  nullable=False)
    created_on    = Column(DateTime, default=datetime.utcnow)
    last_login    = Column(DateTime, nullable=True)

    collections = relationship(
        "Collection", back_populates="owner",
        cascade="all, delete-orphan",
        order_by="Collection.name",
    )

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User id={self.id} username={self.username!r} admin={self.is_admin}>"


# ── Collection ────────────────────────────────────────────────────────────────

class Collection(Base):
    __tablename__ = "collections"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    name        = Column(Text,    nullable=False)
    description = Column(Text,    nullable=True)
    owner_id    = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    is_public   = Column(Boolean, default=False, nullable=False)
    created_on  = Column(DateTime, default=datetime.utcnow)

    owner = relationship("User", back_populates="collections")
    books = relationship(
        "Book", secondary=collection_books,
        back_populates="collection_entries",
        order_by="Book.title",
    )

    __table_args__ = (
        UniqueConstraint("owner_id", "name", name="uq_collection_owner_name"),
    )

    @property
    def book_count(self) -> int:
        return len(self.books)

    def __repr__(self):
        return f"<Collection id={self.id} name={self.name!r} owner={self.owner_id}>"
