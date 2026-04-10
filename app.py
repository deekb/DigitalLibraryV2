"""
app.py – Flask OPDS / digital library server.

Start with:
    python app.py [--debug]
    gunicorn -w 4 -b 0.0.0.0:5000 app:app

Import books first:
    python import_books.py --epub-dir /path/to/epubs
"""

import os
from flask import Flask, redirect, url_for
from flask_login import LoginManager
from urllib.parse import quote as urlencode_str

from db import init_db, get_session
from models import User

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-in-production-use-a-long-random-string")
app.jinja_env.filters["urlencode"] = urlencode_str

# ── Flask-Login ───────────────────────────────────────────────────────────────
login_manager = LoginManager(app)
login_manager.login_view       = "auth.login"
login_manager.login_message    = "Please log in to access this page."
login_manager.login_message_category = "info"


@login_manager.user_loader
def load_user(user_id: str):
    db   = get_session()
    user = db.query(User).get(int(user_id))
    db.close()
    return user


# Flask-Login requires these on the User model (we add them as methods/props)
# is_authenticated, is_active, is_anonymous, get_id
User.is_authenticated = property(lambda self: True)
User.is_anonymous     = property(lambda self: False)
User.get_id           = lambda self: str(self.id)

# ── Blueprints ────────────────────────────────────────────────────────────────
from routes.web        import web
from routes.opds       import opds
from routes.auth       import auth
from routes.admin      import admin
from routes.collections import collections_bp

app.register_blueprint(web)
app.register_blueprint(opds)
app.register_blueprint(auth)
app.register_blueprint(admin)
app.register_blueprint(collections_bp)

# ── Bootstrap DB ──────────────────────────────────────────────────────────────
with app.app_context():
    init_db()

# ── Jinja filters ─────────────────────────────────────────────────────────────
@app.template_filter("filesizeformat")
def filesizeformat(value):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--host",  default="0.0.0.0")
    p.add_argument("--port",  default=5000, type=int)
    p.add_argument("--debug", action="store_true")
    args = p.parse_args()
    app.run(host=args.host, port=args.port, debug=args.debug)
