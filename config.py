"""
config.py – Centralised configuration. All values can be overridden via env vars.
"""

import os
from pathlib import Path

EPUB_DIR     = Path(os.environ.get("EPUB_DIR",   "epubs"))
COVER_DIR    = Path(os.environ.get("COVER_DIR",  "static/covers"))
COVER_SIZE   = (300, 400)
FEED_TITLE   = os.environ.get("FEED_TITLE", "My EPUB Library")
FEED_ID      = os.environ.get("FEED_ID",    "urn:uuid:epub-opds-server")
ALPHABET     = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + ["#"]
PAGE_SIZE    = int(os.environ.get("PAGE_SIZE",    "50"))
RECENT_LIMIT = int(os.environ.get("RECENT_LIMIT", "50"))
