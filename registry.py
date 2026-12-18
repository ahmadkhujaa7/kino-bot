"""Platforma bazasi (panel.db): adminlar, botlar ro'yxati va ruxsatlar.

Har bir botning o'z ma'lumotlari (foydalanuvchilar, kinolar, buyurtmalar, reklamalar...) alohida
bazada saqlanadi — bu yerda faqat «qaysi botlar bor va kim qaysi botni boshqaradi».
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from werkzeug.security import generate_password_hash

import config

BOT_TYPES = {
    "kino": {"title": "Kino bot", "icon": "🎬", "desc": "Kod bo'yicha kino, premium obuna"},
    "stars": {"title": "Stars sotuvchi", "icon": "⭐", "desc": "Stars va Premium sotish, balans"},
    "p2p": {"title": "P2P to'ldirish", "icon": "💳", "desc": "Karta va chek orqali balans to'ldirish"},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS admins (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    is_super      INTEGER NOT NULL DEFAULT 0,  -- bosh admin: hamma botlar, adminlar, yangilash
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS bots (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    type        TEXT NOT NULL,                 -- kino | stars
    title       TEXT NOT NULL,
    token       TEXT NOT NULL,
    tg_id       INTEGER,                       -- Telegram bot ID (bitta bot ikki marta qo'shilmasin)
    username    TEXT,
    is_active   INTEGER NOT NULL DEFAULT 1,
    legacy      INTEGER NOT NULL DEFAULT 0,    -- 2.x dan ko'chgan kino bot: bazasi DB_PATH da
    sort        INTEGER NOT NULL DEFAULT 0,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Oddiy admin faqat shu yerda ko'rsatilgan botlarni boshqaradi
CREATE TABLE IF NOT EXISTS admin_bots (
    admin_id INTEGER NOT NULL,
    bot_id   INTEGER NOT NULL,
    PRIMARY KEY (admin_id, bot_id)
);
"""


def connect() -> sqlite3.Connection:
    Path(config.PANEL_DB).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.PANEL_DB, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


@contextmanager
def get_db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# ---------------- Bot fayllari ----------------

def bot_db_path(bot) -> Path:
    if bot["legacy"]:
        return Path(config.DB_PATH)
    return config.BOTS_DIR / str(bot["id"]) / "bot.db"


def bot_media_dir(bot) -> Path:
    if bot["legacy"]:
        return Path(config.MEDIA_DIR)
    return config.BOTS_DIR / str(bot["id"]) / "media"


# ---------------- Boshlang'ich sozlash va 2.x dan ko'chish ----------------

def init() -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        conn.execute("BEGIN IMMEDIATE")  # panel va bot bir vaqtda ishga tushsa ham bir marta ko'chadi
        if conn.execute("SELECT COUNT(*) FROM bots").fetchone()[0] == 0:
            _migrate_legacy_bot(conn)
        if conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0] == 0:
            _migrate_legacy_admins(conn)
        conn.commit()
    finally:
        conn.close()


def _migrate_legacy_bot(conn) -> None:
    """2.x versiyadagi yagona kino bot → 1-bot (bazasi o'z joyida qoladi)."""
    if not Path(config.DB_PATH).exists() and not config.BOT_TOKEN:
        return
    conn.execute(
        "INSERT INTO bots (type, title, token, is_active, legacy) VALUES ('kino', 'Kino bot', ?, ?, 1)",
        (config.BOT_TOKEN, 1 if config.BOT_TOKEN else 0),
    )


def _migrate_legacy_admins(conn) -> None:
    """Eski adminlar (kino.db dagi) → platformaga, hammasi bosh admin bo'lib (oldin ham hammasi ruxsatli edi)."""
    legacy = Path(config.DB_PATH)
    if legacy.exists():
        old = sqlite3.connect(legacy)
        try:
            rows = old.execute("SELECT username, password_hash FROM admins").fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            old.close()
        for username, ph in rows:
            conn.execute("INSERT OR IGNORE INTO admins (username, password_hash, is_super) VALUES (?,?,1)",
                         (username, ph))
    if conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0] == 0 and config.ADMIN_PASSWORD:
        conn.execute("INSERT INTO admins (username, password_hash, is_super) VALUES (?,?,1)",
                     (config.ADMIN_USERNAME, generate_password_hash(config.ADMIN_PASSWORD)))


# ---------------- Botlar ----------------

def list_bots(active_only: bool = False) -> list[sqlite3.Row]:
    with get_db() as db:
        where = "WHERE is_active=1" if active_only else ""
        return db.execute(f"SELECT * FROM bots {where} ORDER BY sort, id").fetchall()


def get_bot(bot_id: int):
    with get_db() as db:
        return db.execute("SELECT * FROM bots WHERE id=?", (bot_id,)).fetchone()


def add_bot(bot_type: str, title: str, token: str, tg_id: int, username: str) -> int:
    with get_db() as db:
        return db.execute(
            "INSERT INTO bots (type, title, token, tg_id, username) VALUES (?,?,?,?,?)",
            (bot_type, title, token, tg_id, username),
        ).lastrowid


def update_bot(bot_id: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with get_db() as db:
        db.execute(f"UPDATE bots SET {cols}, updated_at=CURRENT_TIMESTAMP WHERE id=?", (*fields.values(), bot_id))


def delete_bot(bot_id: int) -> None:
    with get_db() as db:
        db.execute("DELETE FROM bots WHERE id=?", (bot_id,))
        db.execute("DELETE FROM admin_bots WHERE bot_id=?", (bot_id,))


def find_by_tg_id(tg_id: int):
    with get_db() as db:
        return db.execute("SELECT * FROM bots WHERE tg_id=?", (tg_id,)).fetchone()


# ---------------- Adminlar va ruxsatlar ----------------

def get_admin(admin_id: int):
    with get_db() as db:
        return db.execute("SELECT * FROM admins WHERE id=?", (admin_id,)).fetchone()


def get_admin_by_username(username: str):
    with get_db() as db:
        return db.execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()


def list_admins() -> list[sqlite3.Row]:
    with get_db() as db:
        return db.execute("SELECT * FROM admins ORDER BY is_super DESC, id").fetchall()


def admin_bot_ids(admin_id: int) -> set[int]:
    with get_db() as db:
        return {r[0] for r in db.execute("SELECT bot_id FROM admin_bots WHERE admin_id=?", (admin_id,))}


def set_admin_bots(admin_id: int, bot_ids: list[int]) -> None:
    with get_db() as db:
        db.execute("DELETE FROM admin_bots WHERE admin_id=?", (admin_id,))
        db.executemany("INSERT INTO admin_bots (admin_id, bot_id) VALUES (?,?)", [(admin_id, b) for b in bot_ids])


def bots_for_admin(admin) -> list[sqlite3.Row]:
    """Admin ko'ra oladigan botlar."""
    bots = list_bots()
    if admin["is_super"]:
        return bots
    allowed = admin_bot_ids(admin["id"])
    return [b for b in bots if b["id"] in allowed]


def can_access(admin, bot_id: int) -> bool:
    return bool(admin["is_super"]) or bot_id in admin_bot_ids(admin["id"])


def set_identity(bot_id: int, tg_id: int, username: str) -> None:
    """Bot o'zini tanitganda (getMe) — updated_at o'zgartirilmaydi (qayta ishga tushirishga sabab bo'lmasin)."""
    with get_db() as db:
        db.execute("UPDATE bots SET tg_id=?, username=? WHERE id=?", (tg_id, username, bot_id))


def fingerprint(bot) -> tuple:
    """Bot jarayonini qayta ishga tushirish kerakmi — shu qiymatlar o'zgarsa."""
    return (bot["token"], bot["type"], bot["is_active"])
