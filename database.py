"""SQLite bazasi — bot ham, admin panel ham shu moduldan foydalanadi."""
import json
import random
import sqlite3
from contextlib import contextmanager

from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY,          -- Telegram user id
    full_name   TEXT,
    username    TEXT,
    is_blocked  INTEGER NOT NULL DEFAULT 0,   -- botni bloklagan (reklama yetib bormagan)
    joined_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS channels (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     TEXT UNIQUE NOT NULL,
    title       TEXT NOT NULL,
    invite_link TEXT NOT NULL,
    is_active   INTEGER NOT NULL DEFAULT 1,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Kino = bot admin bo'lgan kanaldagi post (link orqali saqlanadi)
CREATE TABLE IF NOT EXISTS movies (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    code         TEXT UNIQUE NOT NULL,        -- 5 xonali random kod
    title        TEXT NOT NULL,
    description  TEXT DEFAULT '',
    post_link    TEXT NOT NULL,               -- https://t.me/c/123/45 yoki https://t.me/kanal/45
    from_chat_id TEXT NOT NULL,
    message_id   INTEGER NOT NULL,
    views        INTEGER NOT NULL DEFAULT 0,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS broadcasts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    mode          TEXT NOT NULL,              -- compose (paneldan yozilgan) | copy (kanal postidan)
    text          TEXT DEFAULT '',
    media_type    TEXT,                       -- photo | video | document | NULL
    media_path    TEXT,
    media_file_id TEXT,                       -- birinchi yuborishdan keyin saqlanadi
    from_chat_id  TEXT,
    message_id    INTEGER,
    buttons       TEXT DEFAULT '[]',          -- [[{"text":..,"url":..}, ...], ...]
    is_test       INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'pending', -- pending|running|done|cancelled|failed
    total         INTEGER NOT NULL DEFAULT 0,
    sent          INTEGER NOT NULL DEFAULT 0,
    failed        INTEGER NOT NULL DEFAULT 0,
    last_user_id  INTEGER NOT NULL DEFAULT 0,
    error         TEXT,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    started_at    TIMESTAMP,
    finished_at   TIMESTAMP
);

CREATE TABLE IF NOT EXISTS admins (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

DEFAULT_SETTINGS = {
    "welcome_text": "👋 Assalomu alaykum, <b>{name}</b>!\n\n🎬 Kino kodini yuboring — men sizga kinoni yuboraman.",
    "protect_content": "0",  # 1 bo'lsa kinoni forward/saqlab bo'lmaydi
}


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")  # bot va panel bir vaqtda ishlashi uchun
    return conn


@contextmanager
def get_db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _columns(conn, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def init_db() -> None:
    with get_db() as db:
        # 1-versiyadan qolgan bazani moslashtirish
        if "movies" in {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
            if "post_link" not in _columns(db, "movies"):
                db.execute("ALTER TABLE movies RENAME TO movies_old_v1")
        db.executescript(SCHEMA)
        if "is_blocked" not in _columns(db, "users"):
            db.execute("ALTER TABLE users ADD COLUMN is_blocked INTEGER NOT NULL DEFAULT 0")
        for k, v in DEFAULT_SETTINGS.items():
            db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))


# ---------- Sozlamalar ----------

def get_setting(key: str) -> str:
    with get_db() as db:
        row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else DEFAULT_SETTINGS.get(key, "")


def set_setting(key: str, value: str) -> None:
    with get_db() as db:
        db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (key, value))


# ---------- Foydalanuvchilar / kanallar / kinolar ----------

def add_user(user_id: int, full_name: str, username: str | None) -> None:
    with get_db() as db:
        db.execute(
            """INSERT INTO users (id, full_name, username) VALUES (?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET full_name=excluded.full_name, username=excluded.username, is_blocked=0""",
            (user_id, full_name, username),
        )


def get_active_channels() -> list[sqlite3.Row]:
    with get_db() as db:
        return db.execute("SELECT * FROM channels WHERE is_active=1 ORDER BY id").fetchall()


def get_movie_by_code(code: str):
    with get_db() as db:
        return db.execute("SELECT * FROM movies WHERE code=?", (code,)).fetchone()


def increment_views(movie_id: int) -> None:
    with get_db() as db:
        db.execute("UPDATE movies SET views = views + 1 WHERE id=?", (movie_id,))


def generate_code(conn=None) -> str:
    """Band bo'lmagan 5 xonali tasodifiy kod."""
    own = conn is None
    conn = conn or connect()
    try:
        for _ in range(1000):
            code = str(random.randint(10000, 99999))
            if not conn.execute("SELECT 1 FROM movies WHERE code=?", (code,)).fetchone():
                return code
        raise RuntimeError("Bo'sh kod topilmadi")
    finally:
        if own:
            conn.close()


def stats() -> dict:
    with get_db() as db:
        one = lambda q: db.execute(q).fetchone()[0]
        return {
            "users": one("SELECT COUNT(*) FROM users"),
            "active": one("SELECT COUNT(*) FROM users WHERE is_blocked=0"),
            "today": one("SELECT COUNT(*) FROM users WHERE date(joined_at)=date('now')"),
            "movies": one("SELECT COUNT(*) FROM movies"),
            "views": one("SELECT COALESCE(SUM(views),0) FROM movies"),
            "channels": one("SELECT COUNT(*) FROM channels WHERE is_active=1"),
        }


# ---------- Reklama (broadcast) ----------

def next_broadcast():
    """Navbatdagi (yoki restartdan oldin to'xtab qolgan) xabar."""
    with get_db() as db:
        return db.execute(
            "SELECT * FROM broadcasts WHERE status IN ('running','pending') "
            "ORDER BY CASE status WHEN 'running' THEN 0 ELSE 1 END, id LIMIT 1"
        ).fetchone()


def get_broadcast(bid: int):
    with get_db() as db:
        return db.execute("SELECT * FROM broadcasts WHERE id=?", (bid,)).fetchone()


def update_broadcast(bid: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with get_db() as db:
        db.execute(f"UPDATE broadcasts SET {cols} WHERE id=?", (*fields.values(), bid))


def broadcast_user_ids(after_id: int, limit: int = 500) -> list[int]:
    with get_db() as db:
        rows = db.execute(
            "SELECT id FROM users WHERE is_blocked=0 AND id > ? ORDER BY id LIMIT ?", (after_id, limit)
        ).fetchall()
    return [r[0] for r in rows]


def mark_blocked(user_id: int) -> None:
    with get_db() as db:
        db.execute("UPDATE users SET is_blocked=1 WHERE id=?", (user_id,))


def parse_buttons(raw: str | None) -> list[list[dict]]:
    try:
        rows = json.loads(raw or "[]")
    except ValueError:
        return []
    clean = []
    for row in rows if isinstance(rows, list) else []:
        btns = [b for b in row if isinstance(b, dict) and b.get("text") and b.get("url")] if isinstance(row, list) else []
        if btns:
            clean.append(btns)
    return clean
