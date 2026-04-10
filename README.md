# Digital Library

A self-hosted EPUB library server with an OPDS feed, full-text search, user accounts, and personal reading collections. Built with Flask and SQLite — designed to handle libraries of 300 000+ books without breaking a sweat.

---

## Table of Contents

1. [Features](#features)
2. [How It Works](#how-it-works)
3. [Project Structure](#project-structure)
4. [Local Setup](#local-setup)
5. [Importing Books](#importing-books)
6. [User Accounts & Admin](#user-accounts--admin)
7. [Collections](#collections)
8. [Configuration Reference](#configuration-reference)
9. [Remote Deployment (Linux VPS)](#remote-deployment-linux-vps)
10. [Nginx Configuration](#nginx-configuration)
11. [Nginx Proxy Manager](#nginx-proxy-manager)
12. [Keeping It Running (systemd)](#keeping-it-running-systemd)
13. [Updating the App](#updating-the-app)
14. [Database Reference](#database-reference)
15. [OPDS Feed](#opds-feed)
16. [Troubleshooting](#troubleshooting)

---

## Features

- **Browse** your entire EPUB collection by title, author (A–Z), or publication year
- **Full-text search** across titles, authors, and descriptions using SQLite FTS5
- **OPDS 1.2 feed** — compatible with Kybook, Panels, Moonreader, and any OPDS-capable reader app
- **Cover art** extracted from EPUBs and served as static files
- **User authentication** — login, registration, password management
- **Admin panel** — create, disable, promote, and delete users
- **Collections** — personal reading lists; mark books public or keep them private
- **Pagination** everywhere — handles 330 000+ books without loading them all into memory
- **Fast** — SQLite WAL mode, 64 MB page cache, FTS5 triggers, memory-mapped I/O

---

## How It Works

### Architecture

```
Browser / OPDS client
        │
        ▼
   Flask (Gunicorn)
        │
   ┌────┴────────────────┐
   │  Blueprints          │
   │  routes/web.py       │  HTML browsing, search, book detail
   │  routes/opds.py      │  OPDS Atom feed, cover & download endpoints
   │  routes/auth.py      │  Login, register, change password
   │  routes/admin.py     │  User management (admin only)
   │  routes/collections.py│  Personal reading collections
   └────┬────────────────┘
        │
   SQLite (library.db)
        │
   ┌────┴─────────────────────┐
   │  Tables                   │
   │  books                    │  One row per EPUB file
   │  books_fts (FTS5)         │  Full-text index, kept in sync by triggers
   │  users                    │  Accounts with hashed passwords
   │  collections              │  Named lists owned by a user
   │  collection_books         │  Many-to-many join
   └──────────────────────────┘
```

### Request Lifecycle

1. A request arrives at Gunicorn and is handed to Flask.
2. Flask-Login checks the session cookie and loads the current user from the `users` table.
3. The matching blueprint route opens a SQLAlchemy session from the connection pool.
4. The route queries SQLite and renders a Jinja2 template.
5. The session is closed in the `teardown_app_request` hook — no leaked connections.

### Book Import

Books are never scanned at request time. You run `import_books.py` once (or whenever you add books), and it:

1. Walks the EPUB directory recursively.
2. Spawns one worker process per CPU core.
3. Each worker opens the `.epub` (which is a ZIP file), parses `META-INF/container.xml` to find the OPF document, extracts Dublin Core metadata (title, author, language, publisher, date, description), and locates the cover image using three fallback strategies.
4. Covers are thumbnailed with Pillow (max 300×400 px) and written to `static/covers/<shard>/<hash>.ext`. The 256-shard subdirectory structure prevents any single directory from containing more than ~1 300 files.
5. Metadata is bulk-inserted into SQLite in batches of 500 rows. FTS5 sync triggers fire automatically on each insert.
6. The import is resumable — `INSERT OR IGNORE` on the unique `epub_path` column means re-running skips already-imported books.

### Search

Search uses SQLite's built-in FTS5 (Full Text Search version 5) virtual table. Three columns are indexed: `title`, `authors`, and `description`. Results are ranked by relevance (`ORDER BY rank`). If the query contains syntax that FTS5 rejects (e.g. a bare `-` or unmatched quotes), the route falls back to a `LIKE` scan automatically.

### Authentication

Passwords are hashed with Werkzeug's `generate_password_hash` (PBKDF2-SHA256, 260 000 iterations by default). Flask-Login manages session cookies. The `@login_required` decorator on every web route redirects unauthenticated users to `/auth/login`. The OPDS routes intentionally do **not** require login so that reader apps using Basic Auth can still connect — if you want to secure OPDS too, add `@login_required` to the OPDS blueprint routes.

### Collections

A collection is a named list owned by a user. The `collection_books` join table links collections to books. A collection can be marked public, in which case any logged-in user can browse it (read-only). The owner can add/remove books from any book's detail page.

---

## Project Structure

```
.
├── app.py                  # Flask application factory, blueprint registration
├── config.py               # All tuneable constants (env-var overrideable)
├── db.py                   # SQLAlchemy engine, session factory, FTS5 setup
├── models.py               # ORM models: Book, User, Collection
├── import_books.py         # One-shot CLI importer for EPUB files
├── requirements.txt
│
├── routes/
│   ├── __init__.py
│   ├── web.py              # HTML browsing routes (login required)
│   ├── opds.py             # OPDS feed, cover, download
│   ├── auth.py             # Login / register / change-password
│   ├── admin.py            # User management (admin only)
│   └── collections.py      # Collection CRUD + add/remove books
│
├── templates/
│   ├── base.html           # Layout, nav bar, flash messages, CSS
│   ├── index.html          # Home / collection tiles
│   ├── book_grid.html      # Paginated grid of book cards
│   ├── book_detail.html    # Single book + download + collection controls
│   ├── search.html         # Search results grid
│   ├── by_year.html        # Publication year index
│   ├── by_author_index.html
│   ├── by_author_letter.html
│   ├── auth/
│   │   ├── login.html
│   │   ├── register.html
│   │   └── change_password.html
│   ├── admin/
│   │   ├── users.html
│   │   ├── create_user.html
│   │   └── reset_password.html
│   └── collections/
│       ├── index.html
│       ├── create.html
│       ├── view.html
│       └── edit.html
│
├── static/
│   └── covers/             # Extracted cover images (created by importer)
│       └── <0-255>/        # 256 shards to keep directory sizes sane
│
├── epubs/                  # Your EPUB files (configure via EPUB_DIR)
└── library.db              # SQLite database (created on first run)
```

---

## Local Setup

### Requirements

- Python 3.11 or 3.12
- pip

### Steps

```bash
# 1. Clone or copy the project
cd /path/to/DigitalLibrary

# 2. Create a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Set a real secret key (required for sessions)
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"

# 5. Point to your EPUBs and run the importer
python import_books.py --epub-dir /path/to/your/epubs

# 6. Start the development server
python app.py --debug
```

Open http://localhost:5000 — you'll be redirected to the login page. The first account you register automatically gets admin privileges.

---

## Importing Books

```bash
python import_books.py [options]
```

| Option | Default | Description |
|---|---|---|
| `--epub-dir` | `epubs/` | Path to your EPUB files (searched recursively) |
| `--cover-dir` | `static/covers` | Where cover images are written |
| `--db` | `library.db` | SQLite database path |
| `--workers` | CPU count | Parallel worker processes |
| `--batch` | 500 | Books committed per transaction |
| `--resume` | on | Skip books already in the database |
| `--force` | off | Re-process everything, even if already imported |
| `--limit N` | — | Stop after N books (useful for testing) |
| `--verbose` | off | Print each book title as it's processed |

**Typical run for a large library:**

```bash
python import_books.py \
  --epub-dir /mnt/library/epubs \
  --workers 8 \
  --batch 500
```

Progress is printed every 1 000 books:

```
  1000/330000  ( 0.3%)   1243 books/s  ETA 4.4 min  errors: 2
  2000/330000  ( 0.6%)   1301 books/s  ETA 4.2 min  errors: 2
  ...
✓ Import complete in 253s — 330000 processed, 47 errors.
```

**Adding new books later:** drop the new EPUBs into your epub directory and re-run the importer. `--resume` (the default) skips already-imported paths. Then restart the app.

---

## User Accounts & Admin

### First-time setup

The first user to register at `/auth/register` is automatically granted admin privileges. After that, you can close registration by setting `REGISTRATION_OPEN=0` in your environment.

### Admin panel

Navigate to **Admin** (the people icon in the top bar, visible only to admins) → `/admin/users`.

From there you can:

- **Create users** directly without going through the registration form
- **Toggle admin** — grant or revoke admin privileges for any other user
- **Disable / enable** accounts — a disabled user cannot log in but their data is preserved
- **Reset password** — set a new password for any user
- **Delete users** — permanently removes the user and all their collections

### Registration control

```bash
# Open (default) — anyone can register
export REGISTRATION_OPEN=1

# Closed — only admins can create new accounts via /admin/users/create
export REGISTRATION_OPEN=0
```

---

## Collections

Collections are personal reading lists. Every logged-in user can:

- **Create** collections at `/collections/create` or via the "New collection" link on any book detail page
- **Add books** — from the book's detail page, click the `+` button next to any of your collections
- **Remove books** — click the `×` button next to a collection the book is already in
- **Make public** — tick "Make public" when creating or editing; public collections are visible (read-only) to all logged-in users
- **Edit** the name and description of any collection you own
- **Delete** a collection (does not delete the books, only the list)

---

## Configuration Reference

All settings have sensible defaults and can be overridden with environment variables.

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | hardcoded string | **Change this in production.** Used to sign session cookies. |
| `DATABASE_PATH` | `library.db` | Path to the SQLite database file |
| `EPUB_DIR` | `epubs` | Root directory of EPUB files (used for download paths) |
| `COVER_DIR` | `static/covers` | Root directory of extracted cover images |
| `FEED_TITLE` | `My EPUB Library` | Title shown in the UI and OPDS feed |
| `FEED_ID` | `urn:uuid:epub-opds-server` | Unique identifier for the OPDS feed |
| `PAGE_SIZE` | `50` | Books or authors shown per page |
| `RECENT_LIMIT` | `50` | Books shown in the "Recent Books" view |
| `REGISTRATION_OPEN` | `1` | Set to `0` to disable self-registration |

---

## Remote Deployment (Linux VPS)

This section walks through deploying to a fresh Ubuntu 22.04 or 24.04 server over SSH. Commands prefixed with `$` run on your local machine; commands prefixed with `server$` run on the remote server.

### 1. Connect to your server

```bash
$ ssh user@your-server-ip
```

### 2. Install system dependencies

```bash
server$ sudo apt update && sudo apt upgrade -y
server$ sudo apt install -y python3.12 python3.12-venv python3-pip nginx git
```

### 3. Create a dedicated user (optional but recommended)

Running the app as a separate user limits the damage if it's ever compromised.

```bash
server$ sudo useradd -m -s /bin/bash library
server$ sudo su - library
```

### 4. Upload the project

**Option A — copy with scp (from your local machine):**

```bash
$ scp -r /path/to/DigitalLibrary user@your-server-ip:/home/library/
```

**Option B — clone from git:**

```bash
server$ git clone https://your-repo-url.git /home/library/DigitalLibrary
```

### 5. Create the virtual environment and install packages

```bash
server$ cd /home/library/DigitalLibrary
server$ python3.12 -m venv .venv
server$ source .venv/bin/activate
server$ pip install -r requirements.txt
```

### 6. Upload your EPUBs

If your EPUB library is on your local machine, rsync it to the server. This can take a while for large collections:

```bash
$ rsync -avz --progress /local/path/to/epubs/ user@your-server-ip:/home/library/epubs/
```

### 7. Create the environment file

```bash
server$ cat > /home/library/DigitalLibrary/.env << 'EOF'
SECRET_KEY=replace-this-with-a-long-random-string
DATABASE_PATH=/home/library/DigitalLibrary/library.db
EPUB_DIR=/home/library/epubs
COVER_DIR=/home/library/DigitalLibrary/static/covers
FEED_TITLE=My Library
REGISTRATION_OPEN=1
EOF

server$ chmod 600 /home/library/DigitalLibrary/.env
```

Generate a real secret key:

```bash
server$ python3 -c "import secrets; print(secrets.token_hex(32))"
```

### 8. Run the importer

```bash
server$ cd /home/library/DigitalLibrary
server$ source .venv/bin/activate
server$ export $(cat .env | xargs)
server$ python import_books.py --epub-dir /home/library/epubs --workers 4
```

This runs in the foreground and may take several minutes for large libraries. You can run it inside `tmux` or `screen` if you want to disconnect during import:

```bash
server$ tmux new -s import
server$ # run the import command above
# Ctrl+B then D to detach, 'tmux attach -t import' to re-attach
```

### 9. Test the app manually

```bash
server$ cd /home/library/DigitalLibrary
server$ source .venv/bin/activate
server$ export $(cat .env | xargs)
server$ gunicorn -w 2 -b 127.0.0.1:5000 app:app
```

In another terminal, curl it:

```bash
server$ curl -s http://127.0.0.1:5000/ | head -5
```

If you see HTML, it's working. Press Ctrl+C to stop.

---

## Nginx Configuration

Nginx sits in front of Gunicorn as a reverse proxy. It handles SSL termination, serves static files (covers) directly without touching Python, and adds useful security headers.

### Standard nginx.conf (manual SSL with Certbot)

Create `/etc/nginx/sites-available/library`:

```nginx
server {
    listen 80;
    server_name library.yourdomain.com;

    # Redirect all HTTP to HTTPS
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name library.yourdomain.com;

    # SSL — managed by Certbot (run: certbot --nginx -d library.yourdomain.com)
    ssl_certificate     /etc/letsencrypt/live/library.yourdomain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/library.yourdomain.com/privkey.pem;
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         HIGH:!aNULL:!MD5;

    # Security headers
    add_header X-Content-Type-Options  nosniff;
    add_header X-Frame-Options         SAMEORIGIN;
    add_header X-XSS-Protection        "1; mode=block";
    add_header Referrer-Policy         strict-origin-when-cross-origin;

    # Serve cover images directly from disk — bypass Python entirely
    location /static/covers/ {
        alias /home/library/DigitalLibrary/static/covers/;
        expires 30d;
        add_header Cache-Control "public, immutable";
        access_log off;
    }

    # Serve other static files (CSS, JS if any)
    location /static/ {
        alias /home/library/DigitalLibrary/static/;
        expires 7d;
        access_log off;
    }

    # Everything else goes to Gunicorn
    location / {
        proxy_pass         http://127.0.0.1:5000;
        proxy_set_header   Host              $host;
        proxy_set_header   X-Real-IP         $remote_addr;
        proxy_set_header   X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto $scheme;

        # Allow large EPUB downloads without timing out
        proxy_read_timeout      300s;
        proxy_send_timeout      300s;
        proxy_connect_timeout   10s;

        # Buffer settings for large file downloads
        proxy_buffering         on;
        proxy_buffer_size       16k;
        proxy_buffers           8 16k;

        client_max_body_size    0;   # no upload size limit
    }
}
```

Enable it and reload:

```bash
server$ sudo ln -s /etc/nginx/sites-available/library /etc/nginx/sites-enabled/
server$ sudo nginx -t
server$ sudo systemctl reload nginx
```

Install a free SSL certificate with Certbot:

```bash
server$ sudo apt install -y certbot python3-certbot-nginx
server$ sudo certbot --nginx -d library.yourdomain.com
```

Certbot will edit the nginx config automatically and set up auto-renewal.

---

## Nginx Proxy Manager

If you're using Nginx Proxy Manager (NPM) — common with Docker home-lab setups — the configuration is simpler because NPM handles SSL for you via its UI.

### Proxy Host settings in NPM

| Field | Value |
|---|---|
| Domain Names | `library.yourdomain.com` |
| Scheme | `http` |
| Forward Hostname / IP | `your-server-ip` (or `172.17.0.1` if app is on the Docker host) |
| Forward Port | `5000` |
| Websockets Support | Off |
| Block Common Exploits | On |

Under the **SSL** tab:
- Request a new Let's Encrypt certificate
- Enable "Force SSL"
- Enable "HTTP/2 Support"

### Custom Nginx configuration in NPM

In the **Advanced** tab of the proxy host, paste the following into the "Custom Nginx Configuration" box. This tells NPM to serve cover images from disk directly and set proper timeouts for downloads:

```nginx
# Serve cover images directly — avoids round-tripping through Python
location /static/covers/ {
    alias /home/library/DigitalLibrary/static/covers/;
    expires 30d;
    add_header Cache-Control "public, immutable";
    access_log off;
}

location /static/ {
    alias /home/library/DigitalLibrary/static/;
    expires 7d;
    access_log off;
}

# Generous timeouts for large EPUB downloads
proxy_read_timeout    300s;
proxy_send_timeout    300s;
proxy_connect_timeout 10s;
client_max_body_size  0;
```

> **Note:** For the `alias` directive to work, the NPM container needs access to the path. Either mount the directory into the NPM container, or skip the static file optimisation and just let everything proxy through to Gunicorn — it'll work fine, just slightly less efficient for cover images.

---

## Keeping It Running (systemd)

Create a systemd service so the app starts on boot and restarts automatically if it crashes.

### Create the service file

```bash
server$ sudo nano /etc/systemd/system/library.service
```

Paste:

```ini
[Unit]
Description=Digital Library (Flask + Gunicorn)
After=network.target

[Service]
Type=simple
User=library
Group=library
WorkingDirectory=/home/library/DigitalLibrary

# Load environment variables from .env file
EnvironmentFile=/home/library/DigitalLibrary/.env

# Activate venv and launch Gunicorn
# -w 4       = 4 worker processes (use 2× CPU cores as a starting point)
# --timeout  = kill workers that take longer than 120s (handles slow downloads)
ExecStart=/home/library/DigitalLibrary/.venv/bin/gunicorn \
    -w 4 \
    -b 127.0.0.1:5000 \
    --timeout 120 \
    --access-logfile /home/library/DigitalLibrary/logs/access.log \
    --error-logfile  /home/library/DigitalLibrary/logs/error.log \
    app:app

Restart=on-failure
RestartSec=5s

# Security hardening
NoNewPrivileges=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
```

### Create the log directory and enable the service

```bash
server$ mkdir -p /home/library/DigitalLibrary/logs
server$ sudo systemctl daemon-reload
server$ sudo systemctl enable library
server$ sudo systemctl start library
server$ sudo systemctl status library
```

### Useful service commands

```bash
# Check status and recent log lines
sudo systemctl status library

# View live logs
sudo journalctl -u library -f

# Restart (e.g. after updating the code)
sudo systemctl restart library

# Stop
sudo systemctl stop library
```

---

## Updating the App

```bash
# 1. Upload new files to the server (scp or git pull)
$ scp -r ./routes user@your-server-ip:/home/library/DigitalLibrary/

# 2. If requirements changed, re-install
server$ cd /home/library/DigitalLibrary
server$ source .venv/bin/activate
server$ pip install -r requirements.txt

# 3. If you added new books, run the importer
server$ export $(cat .env | xargs)
server$ python import_books.py --epub-dir /home/library/epubs

# 4. Restart the app
server$ sudo systemctl restart library
```

Database schema changes (new columns, tables) are applied automatically on startup by `init_db()` — SQLAlchemy's `create_all` is additive and won't drop existing data.

---

## Database Reference

The SQLite database is a single file (`library.db`). You can open it with any SQLite browser (e.g. [DB Browser for SQLite](https://sqlitebrowser.org/)) or query it from the command line:

```bash
sqlite3 library.db
```

### Schema overview

```sql
-- Books imported from EPUB files
CREATE TABLE books (
    id               INTEGER PRIMARY KEY,
    title            TEXT    NOT NULL,
    authors          TEXT    NOT NULL DEFAULT '[]',  -- JSON: ["Author Name"]
    author_sort      TEXT    NOT NULL DEFAULT 'unknown',  -- lowercase, for ORDER BY
    language         TEXT,
    publisher        TEXT,
    publication_date TEXT,
    description      TEXT,
    identifier       TEXT,
    cover_path       TEXT,   -- relative to static/covers/
    epub_path        TEXT    NOT NULL UNIQUE,
    file_size        INTEGER,
    added_on         DATETIME
);

-- FTS5 full-text index (kept in sync by INSERT/UPDATE/DELETE triggers)
CREATE VIRTUAL TABLE books_fts USING fts5(
    title, authors, description,
    content='books', content_rowid='id'
);

-- User accounts
CREATE TABLE users (
    id            INTEGER PRIMARY KEY,
    username      TEXT    NOT NULL UNIQUE,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    is_admin      BOOLEAN NOT NULL DEFAULT 0,
    is_active     BOOLEAN NOT NULL DEFAULT 1,
    created_on    DATETIME,
    last_login    DATETIME
);

-- Named reading lists
CREATE TABLE collections (
    id          INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL,
    description TEXT,
    owner_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    is_public   BOOLEAN NOT NULL DEFAULT 0,
    created_on  DATETIME,
    UNIQUE(owner_id, name)
);

-- Many-to-many: which books are in which collection
CREATE TABLE collection_books (
    collection_id INTEGER REFERENCES collections(id) ON DELETE CASCADE,
    book_id       INTEGER REFERENCES books(id)       ON DELETE CASCADE,
    added_on      DATETIME,
    PRIMARY KEY (collection_id, book_id)
);
```

### Useful queries

```sql
-- Total book count
SELECT COUNT(*) FROM books;

-- Books with no cover
SELECT COUNT(*) FROM books WHERE cover_path IS NULL;

-- Full-text search (ranked by relevance)
SELECT b.title, b.authors
FROM books_fts f
JOIN books b ON b.id = f.rowid
WHERE f MATCH 'tolkien'
ORDER BY rank
LIMIT 20;

-- All users and their collection counts
SELECT u.username, COUNT(c.id) as collections
FROM users u
LEFT JOIN collections c ON c.owner_id = u.id
GROUP BY u.id;

-- Books in a specific collection
SELECT b.title, b.authors
FROM books b
JOIN collection_books cb ON cb.book_id = b.id
WHERE cb.collection_id = 1
ORDER BY b.title;

-- Rebuild FTS index from scratch (only needed after external bulk data manipulation)
INSERT INTO books_fts(books_fts) VALUES('rebuild');
```

### Backup

Because it's a single file, backing up is simple:

```bash
# Safe online backup (SQLite's backup API — works while the app is running)
sqlite3 library.db ".backup /backups/library-$(date +%Y%m%d).db"

# Or just copy the file when the app is stopped
sudo systemctl stop library
cp /home/library/DigitalLibrary/library.db /backups/library.db
sudo systemctl start library
```

---

## OPDS Feed

The OPDS feed lets you connect e-reader apps directly to your library and browse/download books without using the web UI.

**Feed URL:** `https://library.yourdomain.com/opds`

### Connecting from reader apps

| App | Platform | How to add |
|---|---|---|
| Kybook 3 | iOS | Settings → OPDS Catalogs → + → paste URL |
| Panels | iOS | Sources → + → OPDS → paste URL |
| Moon+ Reader | Android | Library → Network → OPDS → + |
| Lithium | Android | Store → OPDS Catalog → paste URL |
| KOReader | Kindle/Kobo | Search → OPDS Catalog |

The feed is paginated at 50 books per page. Reader apps follow the `next` link automatically.

### Securing OPDS

Currently the OPDS endpoints do not require login (so reader apps work without extra configuration). If you want to require authentication, open `routes/opds.py` and add `@login_required` to `opds_catalog`, `cover`, and `download`. Reader apps that support HTTP Basic Auth will prompt for credentials the first time.

---

## Troubleshooting

**App won't start — `ModuleNotFoundError`**
Make sure you activated the virtual environment: `source .venv/bin/activate`

**`OperationalError: no such table: users`**
The database hasn't been initialised yet. Start the app once (`python app.py`) — `init_db()` runs on startup and creates all tables.

**Import errors (books skipped)**
Run with `--verbose` to see per-book error messages. Common causes: corrupted ZIP, missing `META-INF/container.xml`, password-protected EPUB. These are skipped gracefully and counted in the error total.

**Covers not showing**
Check that `COVER_DIR` points to the same directory the importer wrote to. The path stored in the database is relative to `COVER_DIR`, so if you move the covers directory you only need to update `COVER_DIR` — not the database.

**Search returns no results**
The FTS index is populated by triggers on INSERT. If you loaded books by bypassing the app (e.g. raw `sqlite3` commands), the FTS index may be empty. Rebuild it:
```sql
INSERT INTO books_fts(books_fts) VALUES('rebuild');
```

**Nginx 502 Bad Gateway**
Gunicorn isn't running or crashed. Check: `sudo systemctl status library` and `sudo journalctl -u library -n 50`.

**Large downloads time out**
Increase `proxy_read_timeout` in nginx (default is 60s). The config above sets it to 300s which should handle any EPUB.

**Session not persisting after restart**
`SECRET_KEY` is changing between restarts. Set it to a fixed value in your `.env` file.
