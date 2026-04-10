#!/usr/bin/env python3
"""
import_books.py – One-shot EPUB importer for large libraries.

Walks EPUB_DIR recursively, extracts metadata + cover images, and bulk-inserts
everything into the SQLite database.  Designed to handle 330 000+ books.

Usage:
    python import_books.py [--epub-dir /path/to/epubs] [--cover-dir static/covers]
                           [--db library.db] [--workers 4] [--batch 500]
                           [--resume] [--force]

Options:
    --epub-dir   Directory containing .epub files (default: epubs/)
    --cover-dir  Where to write extracted cover images (default: static/covers)
    --db         Path to the SQLite database file (default: library.db)
    --workers    Parallel workers for parsing (default: number of CPU cores)
    --batch      How many books to commit per transaction (default: 500)
    --resume     Skip EPUBs already present in the database (default: True)
    --force      Re-process all EPUBs, even if already imported
    --limit      Stop after N books (useful for testing)
    --verbose    Print each book as it's processed
"""

import argparse
import hashlib
import json
import multiprocessing
import os
import sys
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path

# ── Optional Pillow for cover thumbnailing ────────────────────────────────────
try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

# ── Constants ─────────────────────────────────────────────────────────────────
COVER_SIZE       = (300, 400)   # max width × height thumbnail
VALID_IMG_EXTS   = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
DC_NS            = "http://purl.org/dc/elements/1.1/"
OPF_NS           = "http://www.idpf.org/2007/opf"
CONTAINER_NS     = "urn:oasis:names:tc:opendocument:xmlns:container"


# ═══════════════════════════════════════════════════════════════════════════════
#  EPUB parsing (runs in worker processes – no Flask/SQLAlchemy imports here)
# ═══════════════════════════════════════════════════════════════════════════════

def _find_cover_href(opf_tree) -> str | None:
    """Three-strategy cover lookup inside an OPF document."""
    # Strategy 1: <meta name="cover" content="item-id"/>
    for m in opf_tree.findall(f".//{{{OPF_NS}}}meta"):
        if m.get("name") == "cover":
            cid = m.get("content", "")
            for item in opf_tree.findall(f".//{{{OPF_NS}}}item"):
                if item.get("id") == cid:
                    return item.get("href")
            break

    # Strategy 2: item with properties="cover-image"
    for item in opf_tree.findall(f".//{{{OPF_NS}}}item"):
        if "cover-image" in item.get("properties", "") and \
           "image" in item.get("media-type", ""):
            return item.get("href")

    # Strategy 3: any image whose href/id contains "cover"
    for item in opf_tree.findall(f".//{{{OPF_NS}}}item"):
        if "image" in item.get("media-type", "") and \
           "cover" in (item.get("href") or item.get("id") or "").lower():
            return item.get("href")

    return None


def parse_epub(epub_path: str, cover_dir: str) -> dict:
    """
    Parse a single EPUB and extract metadata + cover.

    Returns a dict ready for bulk-insert into the books table.
    Never raises – errors are captured in the 'error' key.
    """
    result = {
        "epub_path":        epub_path,
        "title":            Path(epub_path).stem,
        "authors":          "[]",
        "author_sort":      "unknown",
        "language":         None,
        "publisher":        None,
        "publication_date": None,
        "description":      None,
        "identifier":       None,
        "cover_path":       None,
        "file_size":        0,
        "error":            None,
    }

    try:
        result["file_size"] = os.path.getsize(epub_path)

        with zipfile.ZipFile(epub_path, "r") as zf:
            names = set(zf.namelist())

            # Locate OPF document via container.xml
            opf_path = None
            if "META-INF/container.xml" in names:
                from lxml import etree
                tree = etree.parse(zf.open("META-INF/container.xml"))
                rf = tree.findall(
                    f".//{{{CONTAINER_NS}}}rootfile"
                )
                if rf:
                    opf_path = rf[0].get("full-path")

            if not opf_path or opf_path not in names:
                return result  # can't find OPF – return filename-only record

            from lxml import etree as ET
            opf_dir  = str(Path(opf_path).parent)
            opf_tree = ET.parse(zf.open(opf_path))

            def _dc(tag) -> str | None:
                el = opf_tree.find(f".//{{{DC_NS}}}{tag}")
                if el is not None and el.text:
                    return el.text.strip() or None
                return None

            title   = _dc("title")   or result["title"]
            creator = _dc("creator")
            authors = [creator] if creator else []

            result.update({
                "title":            title,
                "language":         _dc("language"),
                "publisher":        _dc("publisher"),
                "publication_date": _dc("date"),
                "description":      _dc("description"),
                "identifier":       _dc("identifier"),
                "authors":          json.dumps(authors, ensure_ascii=False),
                "author_sort":      authors[0].lower() if authors else "unknown",
            })

            # ── Cover extraction ──────────────────────────────────────────────
            cover_href = _find_cover_href(opf_tree)
            if cover_href:
                # Resolve relative path from OPF directory
                if opf_dir and opf_dir != ".":
                    full_cover = f"{opf_dir}/{cover_href}".replace("\\", "/")
                else:
                    full_cover = cover_href.replace("\\", "/")

                # Normalize away any "./" prefixes
                full_cover = "/".join(
                    p for p in full_cover.split("/") if p not in ("", ".")
                )

                # Try exact match, then case-insensitive fallback
                actual_name = None
                if full_cover in names:
                    actual_name = full_cover
                else:
                    lower_map = {n.lower(): n for n in names}
                    actual_name = lower_map.get(full_cover.lower())

                if actual_name:
                    raw_ext = Path(cover_href).suffix.lower()
                    ext = raw_ext if raw_ext in VALID_IMG_EXTS else ".jpg"

                    # Shard covers into 256 subdirs to avoid giant flat dirs
                    path_hash = abs(hash(epub_path)) % (2**31)
                    shard     = path_hash % 256
                    shard_dir = os.path.join(cover_dir, str(shard))
                    os.makedirs(shard_dir, exist_ok=True)
                    dest = os.path.join(shard_dir, f"{path_hash}{ext}")

                    image_data = zf.read(actual_name)

                    if PIL_AVAILABLE:
                        try:
                            img = Image.open(BytesIO(image_data))
                            img.thumbnail(COVER_SIZE, Image.LANCZOS)
                            buf = BytesIO()
                            fmt = "JPEG" if ext in (".jpg", ".jpeg") else ext[1:].upper()
                            if fmt == "JPG":
                                fmt = "JPEG"
                            img.save(buf, format=fmt)
                            image_data = buf.getvalue()
                        except Exception:
                            pass  # keep raw bytes if PIL fails

                    with open(dest, "wb") as f:
                        f.write(image_data)

                    # Store path relative to cover_dir for portability
                    result["cover_path"] = os.path.relpath(dest, cover_dir)

    except Exception as e:
        result["error"] = str(e)

    return result


# ═══════════════════════════════════════════════════════════════════════════════
#  Worker initialiser – keeps cover_dir in process memory
# ═══════════════════════════════════════════════════════════════════════════════

_worker_cover_dir: str = ""

def _init_worker(cover_dir: str):
    global _worker_cover_dir
    _worker_cover_dir = cover_dir


def _worker_parse(epub_path: str) -> dict:
    return parse_epub(epub_path, _worker_cover_dir)


# ═══════════════════════════════════════════════════════════════════════════════
#  Main import logic
# ═══════════════════════════════════════════════════════════════════════════════

def collect_epubs(epub_dir: str) -> list[str]:
    """Walk epub_dir recursively and return all .epub paths."""
    paths = []
    for root, _, files in os.walk(epub_dir):
        for f in files:
            if f.lower().endswith(".epub"):
                paths.append(os.path.join(root, f))
    return paths


def get_existing_paths(session) -> set[str]:
    """Return the set of epub_path values already in the database."""
    from sqlalchemy import text
    rows = session.execute(text("SELECT epub_path FROM books")).fetchall()
    return {r[0] for r in rows}


def bulk_insert(session, rows: list[dict]):
    """Insert a batch of parsed book dicts into the database."""
    from sqlalchemy import text
    if not rows:
        return
    session.execute(
        text("""
            INSERT OR IGNORE INTO books
                (title, authors, author_sort, language, publisher,
                 publication_date, description, identifier,
                 cover_path, epub_path, file_size, added_on)
            VALUES
                (:title, :authors, :author_sort, :language, :publisher,
                 :publication_date, :description, :identifier,
                 :cover_path, :epub_path, :file_size, datetime('now'))
        """),
        rows,
    )
    session.commit()


def run_import(
    epub_dir:  str,
    cover_dir: str,
    db_path:   str,
    workers:   int,
    batch:     int,
    resume:    bool,
    limit:     int | None,
    verbose:   bool,
):
    # ── Bootstrap DB ──────────────────────────────────────────────────────────
    os.environ["DATABASE_PATH"] = db_path
    # Import here so DATABASE_PATH is set first
    from db import init_db, get_session
    init_db()

    session = get_session()

    # ── Collect EPUBs ─────────────────────────────────────────────────────────
    print(f"Scanning {epub_dir} for .epub files …")
    t0    = time.time()
    paths = collect_epubs(epub_dir)
    print(f"Found {len(paths):,} EPUB files in {time.time()-t0:.1f}s")

    if not paths:
        print("Nothing to import.")
        return

    if resume:
        existing = get_existing_paths(session)
        before   = len(paths)
        paths    = [p for p in paths if p not in existing]
        print(f"Resuming: skipping {before - len(paths):,} already-imported books, "
              f"{len(paths):,} remaining.")

    if limit:
        paths = paths[:limit]
        print(f"--limit applied: processing {len(paths):,} books.")

    if not paths:
        print("Nothing new to import.")
        session.close()
        return

    os.makedirs(cover_dir, exist_ok=True)

    # ── Parallel parse + insert ───────────────────────────────────────────────
    total    = len(paths)
    done     = 0
    errors   = 0
    t_start  = time.time()
    batch_buf: list[dict] = []

    print(f"Importing {total:,} books with {workers} worker(s), batch size {batch} …\n")

    with ProcessPoolExecutor(
        max_workers=workers,
        initializer=_init_worker,
        initargs=(cover_dir,),
    ) as executor:
        futures = {executor.submit(_worker_parse, p): p for p in paths}

        for future in as_completed(futures):
            done += 1
            try:
                result = future.result()
            except Exception as e:
                errors += 1
                if verbose:
                    print(f"  FATAL {futures[future]}: {e}")
                continue

            if result.get("error"):
                errors += 1
                if verbose:
                    print(f"  ERR  {result['epub_path']}: {result['error']}")
            else:
                if verbose:
                    print(f"  OK   {result['title'][:60]}")

            # Strip the internal-only 'error' key before insert
            result.pop("error", None)
            batch_buf.append(result)

            if len(batch_buf) >= batch:
                bulk_insert(session, batch_buf)
                batch_buf.clear()

            # Progress report every 1 000 books
            if done % 1000 == 0 or done == total:
                elapsed = time.time() - t_start
                rate    = done / elapsed if elapsed else 0
                eta     = (total - done) / rate if rate else 0
                print(
                    f"  {done:>8,}/{total:,}  "
                    f"({100*done/total:5.1f}%)  "
                    f"{rate:6.0f} books/s  "
                    f"ETA {eta/60:.1f} min  "
                    f"errors: {errors}",
                    flush=True,
                )

    # Final flush
    if batch_buf:
        bulk_insert(session, batch_buf)

    # ── Rebuild FTS index ─────────────────────────────────────────────────────
    # The INSERT triggers keep FTS in sync for incremental imports, but if we
    # used bulk INSERT OR IGNORE the triggers still fire.  A full rebuild is
    # only needed if you bypassed triggers (e.g. sqlite3 .import).
    # Uncomment the lines below to force a rebuild:
    #
    # print("\nRebuilding FTS index …")
    # from sqlalchemy import text
    # with session.bind.connect() as conn:
    #     conn.execute(text("INSERT INTO books_fts(books_fts) VALUES('rebuild')"))
    #     conn.commit()

    session.close()

    elapsed = time.time() - t_start
    print(f"\n✓ Import complete in {elapsed:.0f}s — "
          f"{done:,} processed, {errors:,} errors.")


# ═══════════════════════════════════════════════════════════════════════════════
#  CLI entry point
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    cpu_count = multiprocessing.cpu_count()

    p = argparse.ArgumentParser(
        description="Import EPUBs into the SQLite library database.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("--epub-dir",  default="epubs",         help="Directory of .epub files")
    p.add_argument("--cover-dir", default="static/covers", help="Output directory for covers")
    p.add_argument("--db",        default="library.db",    help="SQLite database path")
    p.add_argument("--workers",   type=int, default=cpu_count,
                   help="Parallel worker processes")
    p.add_argument("--batch",     type=int, default=500,
                   help="Books per database commit")
    p.add_argument("--resume",    action="store_true", default=True,
                   help="Skip books already in the database")
    p.add_argument("--force",     action="store_true",
                   help="Re-process all books (overrides --resume)")
    p.add_argument("--limit",     type=int, default=None,
                   help="Stop after N books (for testing)")
    p.add_argument("--verbose",   action="store_true",
                   help="Print each book as it is processed")
    args = p.parse_args()

    if args.force:
        args.resume = False

    run_import(
        epub_dir  = args.epub_dir,
        cover_dir = args.cover_dir,
        db_path   = args.db,
        workers   = args.workers,
        batch     = args.batch,
        resume    = args.resume,
        limit     = args.limit,
        verbose   = args.verbose,
    )


if __name__ == "__main__":
    main()
