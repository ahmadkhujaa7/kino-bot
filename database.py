"""SQLite bazasi — bot ham, admin panel ham shu moduldan foydalanadi."""
import json
import random
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar

from config import DB_PATH

# Har bir botning bazasi alohida. Bot jarayoni bir marta set_path() qiladi,
# panel esa har bir so'rovda use() bilan tanlangan botning bazasini ulaydi.
_default_path = DB_PATH
_current_path: ContextVar[str | None] = ContextVar("db_path", default=None)


def set_path(path) -> None:
    global _default_path
    _default_path = str(path)


def use(path):
    """Joriy kontekst (panel so'rovi) uchun bazani tanlash. Token qaytaradi — reset() uchun."""
    return _current_path.set(str(path))


def reset(token) -> None:
    _current_path.reset(token)


def current_path() -> str:
    return _current_path.get() or _default_path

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

-- Zayavkali kanallar uchun bot yaratgan taklif havolalari (har biri alohida statistikaga ega)
CREATE TABLE IF NOT EXISTS channel_links (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id  INTEGER NOT NULL,
    invite_link TEXT UNIQUE NOT NULL,
    name        TEXT,
    is_current  INTEGER NOT NULL DEFAULT 1,   -- botda hozir shu havola beriladi
    revoked     INTEGER NOT NULL DEFAULT 0,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    revoked_at  TIMESTAMP
);

-- Kanalga qo'shilish so'rovlari (zayavka). So'rov yuborgan = obuna bo'lgan hisoblanadi
CREATE TABLE IF NOT EXISTS join_requests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    chat_id     TEXT NOT NULL,
    link_id     INTEGER,                      -- bot havolasi orqali bo'lsa; boshqa havola bo'lsa NULL
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, chat_id)
);
CREATE INDEX IF NOT EXISTS idx_jr_link ON join_requests (link_id, created_at);
CREATE INDEX IF NOT EXISTS idx_jr_chat ON join_requests (chat_id, created_at);

-- Premium tariflari (narx Telegram Stars'da)
CREATE TABLE IF NOT EXISTS tariffs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    days        INTEGER NOT NULL,
    stars       INTEGER NOT NULL,
    description TEXT DEFAULT '',
    is_active   INTEGER NOT NULL DEFAULT 1,
    sort        INTEGER NOT NULL DEFAULT 0,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    tariff_id   INTEGER,
    tariff_name TEXT,
    days        INTEGER NOT NULL,
    stars       INTEGER NOT NULL DEFAULT 0,
    charge_id   TEXT UNIQUE,                  -- telegram_payment_charge_id (refund uchun)
    source      TEXT NOT NULL DEFAULT 'stars',-- stars | admin (qo'lda berilgan)
    status      TEXT NOT NULL DEFAULT 'paid', -- paid | refunded
    note        TEXT,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    refunded_at TIMESTAMP
);

-- ===== Stars sotuvchi bot =====
-- Paketlar: necha Stars va narxi (so'm)
CREATE TABLE IF NOT EXISTS st_packages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    stars      INTEGER NOT NULL,
    price      INTEGER NOT NULL,
    is_active  INTEGER NOT NULL DEFAULT 1,
    sort       INTEGER NOT NULL DEFAULT 0
);

-- Buyurtmalar: admin Stars'ni qo'lda yuboradi va «Bajarildi» bosadi
CREATE TABLE IF NOT EXISTS st_orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    recipient   TEXT NOT NULL,               -- Stars yuboriladigan @username
    stars       INTEGER NOT NULL,
    price       INTEGER NOT NULL,             -- so'm, balansdan yechilgan
    status      TEXT NOT NULL DEFAULT 'pending', -- pending | done | cancelled
    note        TEXT,
    done_by     TEXT,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    done_at     TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_st_orders_status ON st_orders (status, id);

-- Balansni to'ldirish: karta (chek bilan), Click, Payme
CREATE TABLE IF NOT EXISTS st_topups (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    amount       INTEGER NOT NULL,            -- so'm
    method       TEXT NOT NULL,               -- card | click | payme
    status       TEXT NOT NULL DEFAULT 'new', -- new | pending | approved | rejected | cancelled
    photo_id     TEXT,                        -- chek rasmi (Telegram file_id)
    ext_id       TEXT,                        -- Click/Payme tranzaksiya ID
    ext_state    INTEGER,                     -- Payme holati: 1, 2, -1, -2
    ext_data     TEXT,                        -- Payme/Click vaqtlari (JSON)
    reason       TEXT,
    processed_by TEXT,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    processed_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_st_topups_status ON st_topups (status, id);
CREATE INDEX IF NOT EXISTS idx_st_topups_ext ON st_topups (method, ext_id);

-- Telegram Premium tariflari (admin qo'lda sovg'a qiladi)
CREATE TABLE IF NOT EXISTS st_premium (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    months     INTEGER NOT NULL,              -- 3 | 6 | 12
    price      INTEGER NOT NULL,              -- so'm
    cost       INTEGER NOT NULL DEFAULT 0,    -- tannarx (foyda hisobi uchun)
    is_active  INTEGER NOT NULL DEFAULT 1,
    sort       INTEGER NOT NULL DEFAULT 0
);

-- Promokodlar: bonus (balansga so'm) yoki chegirma (keyingi buyurtmaga %)
CREATE TABLE IF NOT EXISTS st_promos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    code       TEXT UNIQUE NOT NULL COLLATE NOCASE,
    kind       TEXT NOT NULL,                 -- bonus | discount
    value      INTEGER NOT NULL,              -- bonus: so'm, discount: foiz
    max_uses   INTEGER NOT NULL DEFAULT 0,    -- 0 — cheklanmagan
    used       INTEGER NOT NULL DEFAULT 0,
    expires_at TIMESTAMP,
    is_active  INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 💳 P2P to'ldirish boti: mijoz kartaga o'tkazadi, chek yuboradi, admin tasdiqlaydi
CREATE TABLE IF NOT EXISTS p2p_cards (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    number      TEXT NOT NULL,
    owner       TEXT NOT NULL DEFAULT '',
    bank        TEXT NOT NULL DEFAULT '',
    daily_limit INTEGER NOT NULL DEFAULT 0,      -- 0 — cheksiz
    is_active   INTEGER NOT NULL DEFAULT 1,
    sort        INTEGER NOT NULL DEFAULT 0,
    uses        INTEGER NOT NULL DEFAULT 0,
    last_used_at TIMESTAMP,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS p2p_requests (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    account      TEXT NOT NULL DEFAULT '',       -- xizmatdagi hisob (ID, login)
    amount       INTEGER NOT NULL,               -- mijoz kiritgan summa
    credited     INTEGER,                        -- admin tasdiqlagan haqiqiy summa
    card_id      INTEGER,
    card_number  TEXT, card_owner TEXT, card_bank TEXT,
    status       TEXT NOT NULL DEFAULT 'waiting', -- waiting | review | approved | rejected | cancelled | expired
    file_id      TEXT, file_kind TEXT,
    reason       TEXT,
    admin_msgs   TEXT,                           -- adminlarga yuborilgan xabarlar [[chat_id, message_id], ...]
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    paid_at      TIMESTAMP,
    processed_at TIMESTAMP,
    processed_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_p2p_req_status ON p2p_requests (status, id);
CREATE INDEX IF NOT EXISTS idx_p2p_req_user ON p2p_requests (user_id, id);

CREATE TABLE IF NOT EXISTS st_promo_uses (
    promo_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    order_id   INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (promo_id, user_id)
);

-- Balans o'zgarishlari tarixi (har bir so'm qayerdan kelib, qayerga ketgani)
CREATE TABLE IF NOT EXISTS st_balance_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    delta      INTEGER NOT NULL,
    reason     TEXT NOT NULL,                 -- topup | order | refund | admin
    ref        TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

DEFAULT_SETTINGS = {
    "welcome_text": "👋 Assalomu alaykum, <b>{name}</b>!\n\n🎬 Kino kodini yuboring — men sizga kinoni yuboraman.",
    "protect_content": "0",  # 1 bo'lsa kinoni forward/saqlab bo'lmaydi
    "premium_text": (
        "💎 <b>Premium obuna</b>\n\n"
        "✅ Majburiy kanallarga obuna bo'lmasdan kino ko'rish\n"
        "✅ Reklama xabarlarisiz\n\n"
        "Tarifni tanlang 👇"
    ),
    "terms_text": (
        "📄 <b>Foydalanish shartlari</b>\n\n"
        "1. Premium — tanlangan muddat davomida botdagi qo'shimcha imkoniyatlardan "
        "(majburiy obunasiz foydalanish, reklamasiz) foydalanish huquqi.\n"
        "2. To'lov faqat Telegram Stars orqali qabul qilinadi.\n"
        "3. Premium darhol faollashadi. Texnik muammo bo'lsa, /paysupport orqali murojaat qiling — "
        "asosli holatlarda to'lov qaytariladi.\n"
        "4. Telegram yordam xizmati bot orqali qilingan xaridlar bo'yicha yordam bera olmaydi. "
        "Barcha savollar — faqat /paysupport orqali.\n"
        "5. Shartlar o'zgartirilishi mumkin; o'zgarishlar botda e'lon qilinadi."
    ),
    "paysupport_text": (
        "💬 <b>To'lov bo'yicha yordam</b>\n\n"
        "Savol yoki muammo bo'lsa, adminga yozing: @admin\n"
        "Murojaatda to'lov sanasi va ID'ingizni ko'rsating."
    ),
}


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(current_path(), timeout=15)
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


def init_db(path=None) -> None:
    """Bazani yaratadi/yangilaydi. path berilsa — shu bazada (yangi bot qo'shilganda)."""
    token = use(path) if path else None
    try:
        _init_db()
    finally:
        if token is not None:
            reset(token)


def _init_db() -> None:
    with get_db() as db:
        # 1-versiyadan qolgan bazani moslashtirish
        if "movies" in {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
            if "post_link" not in _columns(db, "movies"):
                db.execute("ALTER TABLE movies RENAME TO movies_old_v1")
        db.executescript(SCHEMA)
        # Yangi ustunlar (eski bazalarga qo'shiladi — faqat qo'shish, hech narsa o'chirilmaydi)
        migrations = {
            "users": [("is_blocked", "INTEGER NOT NULL DEFAULT 0"), ("premium_until", "TIMESTAMP"), ("last_code", "TEXT"),
                      ("balance", "INTEGER NOT NULL DEFAULT 0"), ("state", "TEXT"), ("state_data", "TEXT"),
                      ("referred_by", "INTEGER"), ("pending_order", "TEXT"), ("promo_pending", "INTEGER"),
                      ("premium_reminded", "INTEGER NOT NULL DEFAULT 0"), ("terms_accepted", "INTEGER NOT NULL DEFAULT 0"),
                      ("phone", "TEXT"), ("phone_at", "TIMESTAMP")],
            "broadcasts": [("skip_premium", "INTEGER NOT NULL DEFAULT 0")],
            "channels": [("join_request", "INTEGER NOT NULL DEFAULT 0")],
            "st_orders": [("product", "TEXT NOT NULL DEFAULT 'stars'"), ("months", "INTEGER"),
                          ("cost", "INTEGER NOT NULL DEFAULT 0"), ("discount", "INTEGER NOT NULL DEFAULT 0"),
                          ("promo_id", "INTEGER")],
        }
        for table, cols in migrations.items():
            have = _columns(db, table)
            for name, ddl in cols:
                if name not in have:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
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


CODE_MAX_LEN = 9


def normalize_code(raw) -> str | None:
    """Kino kodi: 1 xonalidan 9 xonagacha raqam. Bo'shliqlar va boshidagi nollar olib tashlanadi
    («0042» → «42»), shunda foydalanuvchi qanday yozsa ham bitta kino topiladi."""
    s = str(raw or "").replace(" ", "").strip()
    if not s.isdigit():
        return None
    s = s.lstrip("0")
    return s if 1 <= len(s) <= CODE_MAX_LEN else None


def code_owner(code: str, exclude_id=None, conn=None):
    """Kod band bo'lsa, uni egallagan kino (id, title); bo'sh bo'lsa None."""
    q = "SELECT id, title FROM movies WHERE code=? AND id IS NOT ?"
    if conn is not None:
        return conn.execute(q, (code, exclude_id)).fetchone()
    with get_db() as db:
        return db.execute(q, (code, exclude_id)).fetchone()


def get_movie_by_code(code: str):
    code = normalize_code(code) or code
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
            "premium": one("SELECT COUNT(*) FROM users WHERE premium_until > datetime('now')"),
            "stars": one("SELECT COALESCE(SUM(stars),0) FROM payments WHERE source='stars' AND status='paid'"),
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


def broadcast_user_ids(after_id: int, limit: int = 500, skip_premium: bool = False) -> list[int]:
    extra = " AND (premium_until IS NULL OR premium_until <= datetime('now'))" if skip_premium else ""
    with get_db() as db:
        rows = db.execute(
            f"SELECT id FROM users WHERE is_blocked=0 AND id > ?{extra} ORDER BY id LIMIT ?", (after_id, limit)
        ).fetchall()
    return [r[0] for r in rows]


def broadcast_audience(skip_premium: bool = False) -> int:
    extra = " AND (premium_until IS NULL OR premium_until <= datetime('now'))" if skip_premium else ""
    with get_db() as db:
        return db.execute(f"SELECT COUNT(*) FROM users WHERE is_blocked=0{extra}").fetchone()[0]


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


# ---------- Premium ----------

def is_premium(user_id: int) -> bool:
    with get_db() as db:
        return db.execute("SELECT 1 FROM users WHERE id=? AND premium_until > datetime('now')",
                          (user_id,)).fetchone() is not None


def premium_until(user_id: int) -> str | None:
    with get_db() as db:
        row = db.execute("SELECT premium_until FROM users WHERE id=? AND premium_until > datetime('now')",
                         (user_id,)).fetchone()
    return row[0] if row else None


def get_tariffs(active_only: bool = True) -> list[sqlite3.Row]:
    with get_db() as db:
        where = "WHERE is_active=1" if active_only else ""
        return db.execute(f"SELECT * FROM tariffs {where} ORDER BY sort, days").fetchall()


def get_tariff(tariff_id: int):
    with get_db() as db:
        return db.execute("SELECT * FROM tariffs WHERE id=?", (tariff_id,)).fetchone()


def terms_accepted(user_id: int) -> bool:
    with get_db() as db:
        row = db.execute("SELECT terms_accepted FROM users WHERE id=?", (user_id,)).fetchone()
    return bool(row and row[0])


def accept_terms(user_id: int) -> None:
    with get_db() as db:
        db.execute("UPDATE users SET terms_accepted=1 WHERE id=?", (user_id,))


def add_premium(user_id: int, days: int, *, stars: int = 0, tariff=None, charge_id: str | None = None,
                source: str = "stars", note: str | None = None) -> str | None:
    """To'lovni yozadi va premium muddatini uzaytiradi. Yangi tugash vaqtini qaytaradi.
    Shu charge_id avval yozilgan bo'lsa (takroriy xabar) — None qaytaradi, muddat ikki marta qo'shilmaydi."""
    with get_db() as db:
        try:
            db.execute(
                "INSERT INTO payments (user_id, tariff_id, tariff_name, days, stars, charge_id, source, note) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (user_id, tariff["id"] if tariff else None, tariff["name"] if tariff else None,
                 days, stars, charge_id, source, note),
            )
        except sqlite3.IntegrityError:
            return None
        db.execute("INSERT OR IGNORE INTO users (id, full_name) VALUES (?, ?)", (user_id, str(user_id)))
        db.execute(
            "UPDATE users SET premium_reminded=0, premium_until=datetime("
            "CASE WHEN premium_until > datetime('now') THEN premium_until ELSE datetime('now') END, ?) WHERE id=?",
            (f"+{int(days)} days", user_id),
        )
        return db.execute("SELECT premium_until FROM users WHERE id=?", (user_id,)).fetchone()[0]


def mark_refunded(payment_id: int) -> None:
    """To'lov qaytarilganda: holatini o'zgartiradi va shu to'lov bergan kunlarni ayiradi."""
    with get_db() as db:
        p = db.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
        if not p or p["status"] == "refunded":
            return
        db.execute("UPDATE payments SET status='refunded', refunded_at=CURRENT_TIMESTAMP WHERE id=?", (payment_id,))
        db.execute("UPDATE users SET premium_until=datetime(premium_until, ?) WHERE id=? AND premium_until IS NOT NULL",
                   (f"-{int(p['days'])} days", p["user_id"]))


def revoke_premium(user_id: int) -> None:
    with get_db() as db:
        db.execute("UPDATE users SET premium_until=NULL WHERE id=?", (user_id,))


def users_to_remind() -> list[sqlite3.Row]:
    """Premiumi 24 soat ichida tugaydigan va hali eslatilmagan foydalanuvchilar."""
    with get_db() as db:
        rows = db.execute(
            "SELECT id, premium_until FROM users WHERE premium_reminded=0 AND is_blocked=0 "
            "AND premium_until > datetime('now') AND premium_until <= datetime('now', '+1 day')"
        ).fetchall()
        db.executemany("UPDATE users SET premium_reminded=1 WHERE id=?", [(r["id"],) for r in rows])
    return rows


# ---------- Zayavkali kanallar ----------

def has_join_request(user_id: int, chat_id: str) -> bool:
    with get_db() as db:
        return db.execute("SELECT 1 FROM join_requests WHERE user_id=? AND chat_id=?",
                          (user_id, str(chat_id))).fetchone() is not None


def add_join_request(user_id: int, chat_id: str, invite_link: str | None) -> bool:
    """So'rovni yozadi. Yangi bo'lsa True (shu foydalanuvchi shu kanalga avval so'rov yuborgan bo'lsa — False)."""
    with get_db() as db:
        link = db.execute("SELECT id FROM channel_links WHERE invite_link=?", (invite_link,)).fetchone() \
            if invite_link else None
        cur = db.execute("INSERT OR IGNORE INTO join_requests (user_id, chat_id, link_id) VALUES (?,?,?)",
                         (user_id, str(chat_id), link["id"] if link else None))
        return cur.rowcount > 0


def set_last_code(user_id: int, code: str | None) -> None:
    with get_db() as db:
        db.execute("UPDATE users SET last_code=? WHERE id=?", (code, user_id))


def get_last_code(user_id: int) -> str | None:
    with get_db() as db:
        row = db.execute("SELECT last_code FROM users WHERE id=?", (user_id,)).fetchone()
    return row[0] if row else None
