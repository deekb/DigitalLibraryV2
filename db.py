"""
db.py – Database engine, session factory, and schema initialisation.

SQLite with WAL mode for concurrent readers, FTS5 for full-text search,
and auto-syncing triggers to keep the FTS index up to date.
"""

import os
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, Session
from models import Base   # imports all models including User, Collection

DATABASE_PATH = os.environ.get("DATABASE_PATH", "library.db")
DATABASE_URL  = f"sqlite:///{DATABASE_PATH}"

engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args={"check_same_thread": False},
    pool_pre_ping=True,
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA cache_size=-64000")    # ~64 MB page cache
    cur.execute("PRAGMA temp_store=MEMORY")
    cur.execute("PRAGMA mmap_size=268435456")  # 256 MB memory-mapped I/O
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

_FTS_CREATE = """
CREATE VIRTUAL TABLE IF NOT EXISTS books_fts
USING fts5(
    title,
    authors,
    description,
    content='books',
    content_rowid='id'
);
"""

_FTS_TRIGGERS = [
    """CREATE TRIGGER IF NOT EXISTS books_ai AFTER INSERT ON books BEGIN
  INSERT INTO books_fts(rowid, title, authors, description)
  VALUES (new.id, new.title, new.authors, new.description);
END""",
    """CREATE TRIGGER IF NOT EXISTS books_ad AFTER DELETE ON books BEGIN
  INSERT INTO books_fts(books_fts, rowid, title, authors, description)
  VALUES ('delete', old.id, old.title, old.authors, old.description);
END""",
    """CREATE TRIGGER IF NOT EXISTS books_au AFTER UPDATE ON books BEGIN
  INSERT INTO books_fts(books_fts, rowid, title, authors, description)
  VALUES ('delete', old.id, old.title, old.authors, old.description);
  INSERT INTO books_fts(rowid, title, authors, description)
  VALUES (new.id, new.title, new.authors, new.description);
END""",
]


def init_db():
    """Create all tables, FTS virtual table, and sync triggers. Idempotent."""
    Base.metadata.create_all(bind=engine)
    with engine.connect() as conn:
        conn.execute(text(_FTS_CREATE))
        for stmt in _FTS_TRIGGERS:
            conn.execute(text(stmt))
        conn.commit()


def get_session() -> Session:
    return SessionLocal()
