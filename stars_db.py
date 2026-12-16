"""⭐ Stars sotuvchi bot: balans, paketlar, buyurtmalar, to'lovlar.

Balans har doim tranzaksiya ichida o'zgaradi va st_balance_log ga yoziladi —
pul «yo'qolmaydi» va ikki marta yechilmaydi.
"""
import json
import sqlite3

from database import get_db, get_setting

DEFAULTS = {
    "st_welcome_text": "👋 Assalomu alaykum, <b>{name}</b>!\n\n⭐ Bu bot orqali Telegram Stars sotib olishingiz mumkin.\n"
                       "Quyidagi menyudan tanlang 👇",
    "st_support_text": "💬 Savol yoki muammo bo'lsa, adminga yozing: @admin",
    "st_card_number": "",
    "st_card_owner": "",
    "st_price_per_star": "0",   # 0 — ixtiyoriy miqdor o'chiq, faqat paketlar
    "st_min_stars": "50",
    "st_max_stars": "10000",
    "st_min_topup": "5000",
    "click_enabled": "0", "click_service_id": "", "click_merchant_id": "", "click_secret_key": "",
    "payme_enabled": "0", "payme_merchant_id": "", "payme_key": "", "payme_test": "0",
}


def setting(key: str) -> str:
    v = get_setting(key)
    return v if v not in (None, "") else DEFAULTS.get(key, "")


def int_setting(key: str) -> int:
    try:
        return int(setting(key) or 0)
    except ValueError:
        return 0


# ---------------- Balans ----------------

def balance(user_id: int) -> int:
    with get_db() as db:
        row = db.execute("SELECT balance FROM users WHERE id=?", (user_id,)).fetchone()
    return row[0] if row else 0


def _change(db, user_id: int, delta: int, reason: str, ref: str | None) -> None:
    db.execute("INSERT OR IGNORE INTO users (id, full_name) VALUES (?, ?)", (user_id, str(user_id)))
    db.execute("UPDATE users SET balance = balance + ? WHERE id=?", (delta, user_id))
    db.execute("INSERT INTO st_balance_log (user_id, delta, reason, ref) VALUES (?,?,?,?)",
               (user_id, delta, reason, ref))


def adjust_balance(user_id: int, delta: int, reason: str = "admin", ref: str | None = None) -> int:
    """Admin tomonidan qo'lda o'zgartirish. Manfiy bo'lsa ham balans 0 dan pastga tushmaydi."""
    with get_db() as db:
        cur = db.execute("SELECT balance FROM users WHERE id=?", (user_id,)).fetchone()
        if delta < 0 and (cur[0] if cur else 0) + delta < 0:
            raise ValueError("Balans yetarli emas")
        _change(db, user_id, delta, reason, ref)
        return db.execute("SELECT balance FROM users WHERE id=?", (user_id,)).fetchone()[0]


# ---------------- Paketlar ----------------

def packages(active_only: bool = True) -> list[sqlite3.Row]:
    with get_db() as db:
        where = "WHERE is_active=1" if active_only else ""
        return db.execute(f"SELECT * FROM st_packages {where} ORDER BY sort, stars").fetchall()


def get_package(pid: int):
    with get_db() as db:
        return db.execute("SELECT * FROM st_packages WHERE id=?", (pid,)).fetchone()


def price_for(stars: int) -> int | None:
    """Ixtiyoriy miqdor narxi (so'm). Ixtiyoriy miqdor o'chiq yoki chegaradan tashqari bo'lsa — None."""
    per = int_setting("st_price_per_star")
    if per <= 0 or not (int_setting("st_min_stars") <= stars <= int_setting("st_max_stars")):
        return None
    return stars * per


# ---------------- Buyurtmalar ----------------

def create_order(user_id: int, recipient: str, stars: int, price: int) -> int | None:
    """Balansdan yechib buyurtma yaratadi. Balans yetmasa — None (hech narsa o'zgarmaydi)."""
    with get_db() as db:
        cur = db.execute("UPDATE users SET balance = balance - ? WHERE id=? AND balance >= ?",
                         (price, user_id, price))
        if cur.rowcount == 0:
            return None
        oid = db.execute("INSERT INTO st_orders (user_id, recipient, stars, price) VALUES (?,?,?,?)",
                         (user_id, recipient, stars, price)).lastrowid
        db.execute("INSERT INTO st_balance_log (user_id, delta, reason, ref) VALUES (?,?,?,?)",
                   (user_id, -price, "order", f"order:{oid}"))
        return oid


def get_order(oid: int):
    with get_db() as db:
        return db.execute("SELECT * FROM st_orders WHERE id=?", (oid,)).fetchone()


def user_orders(user_id: int, limit: int = 10) -> list[sqlite3.Row]:
    with get_db() as db:
        return db.execute("SELECT * FROM st_orders WHERE user_id=? ORDER BY id DESC LIMIT ?",
                          (user_id, limit)).fetchall()


def complete_order(oid: int, by: str) -> sqlite3.Row | None:
    with get_db() as db:
        cur = db.execute("UPDATE st_orders SET status='done', done_by=?, done_at=CURRENT_TIMESTAMP "
                         "WHERE id=? AND status='pending'", (by, oid))
        return db.execute("SELECT * FROM st_orders WHERE id=?", (oid,)).fetchone() if cur.rowcount else None


def cancel_order(oid: int, by: str, note: str = "") -> sqlite3.Row | None:
    """Bekor qilish: pul balansga qaytariladi."""
    with get_db() as db:
        cur = db.execute("UPDATE st_orders SET status='cancelled', done_by=?, note=?, done_at=CURRENT_TIMESTAMP "
                         "WHERE id=? AND status='pending'", (by, note, oid))
        if not cur.rowcount:
            return None
        o = db.execute("SELECT * FROM st_orders WHERE id=?", (oid,)).fetchone()
        _change(db, o["user_id"], o["price"], "refund", f"order:{oid}")
        return o


# ---------------- Balansni to'ldirish ----------------

def create_topup(user_id: int, amount: int, method: str, status: str = "new") -> int:
    with get_db() as db:
        return db.execute("INSERT INTO st_topups (user_id, amount, method, status) VALUES (?,?,?,?)",
                          (user_id, amount, method, status)).lastrowid


def get_topup(tid: int):
    with get_db() as db:
        return db.execute("SELECT * FROM st_topups WHERE id=?", (tid,)).fetchone()


def attach_cheque(tid: int, photo_id: str) -> None:
    with get_db() as db:
        db.execute("UPDATE st_topups SET photo_id=?, status='pending' WHERE id=? AND status IN ('new','pending')",
                   (photo_id, tid))


def approve_topup(tid: int, by: str, amount: int | None = None) -> sqlite3.Row | None:
    """Tasdiqlash (karta cheki yoki Click/Payme to'lovi): balansga qo'shiladi. Faqat bir marta ishlaydi."""
    with get_db() as db:
        t = db.execute("SELECT * FROM st_topups WHERE id=?", (tid,)).fetchone()
        if not t or t["status"] not in ("new", "pending"):
            return None
        amount = amount if amount and amount > 0 else t["amount"]
        db.execute("UPDATE st_topups SET status='approved', amount=?, processed_by=?, processed_at=CURRENT_TIMESTAMP "
                   "WHERE id=? AND status IN ('new','pending')", (amount, by, tid))
        _change(db, t["user_id"], amount, "topup", f"topup:{tid}")
        return db.execute("SELECT * FROM st_topups WHERE id=?", (tid,)).fetchone()


def reject_topup(tid: int, by: str, reason: str = "") -> sqlite3.Row | None:
    with get_db() as db:
        cur = db.execute("UPDATE st_topups SET status='rejected', reason=?, processed_by=?, "
                         "processed_at=CURRENT_TIMESTAMP WHERE id=? AND status IN ('new','pending')", (reason, by, tid))
        return db.execute("SELECT * FROM st_topups WHERE id=?", (tid,)).fetchone() if cur.rowcount else None


def set_ext(tid: int, **fields) -> None:
    if "ext_data" in fields and not isinstance(fields["ext_data"], str):
        fields["ext_data"] = json.dumps(fields["ext_data"])
    cols = ", ".join(f"{k}=?" for k in fields)
    with get_db() as db:
        db.execute(f"UPDATE st_topups SET {cols} WHERE id=?", (*fields.values(), tid))


def find_ext(method: str, ext_id: str):
    with get_db() as db:
        return db.execute("SELECT * FROM st_topups WHERE method=? AND ext_id=?", (method, str(ext_id))).fetchone()


# ---------------- Holat (foydalanuvchi nima kiritayotgani) ----------------

def set_state(user_id: int, state: str | None, data: dict | None = None) -> None:
    with get_db() as db:
        db.execute("UPDATE users SET state=?, state_data=? WHERE id=?",
                   (state, json.dumps(data or {}), user_id))


def get_state(user_id: int) -> tuple[str | None, dict]:
    with get_db() as db:
        row = db.execute("SELECT state, state_data FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or not row[0]:
        return None, {}
    try:
        return row[0], json.loads(row[1] or "{}")
    except ValueError:
        return row[0], {}


# ---------------- Statistika ----------------

def stats() -> dict:
    with get_db() as db:
        one = lambda q: db.execute(q).fetchone()[0]
        return {
            "pending_orders": one("SELECT COUNT(*) FROM st_orders WHERE status='pending'"),
            "pending_topups": one("SELECT COUNT(*) FROM st_topups WHERE status='pending'"),
            "stars_sold": one("SELECT COALESCE(SUM(stars),0) FROM st_orders WHERE status='done'"),
            "orders_done": one("SELECT COUNT(*) FROM st_orders WHERE status='done'"),
            "revenue_today": one("SELECT COALESCE(SUM(amount),0) FROM st_topups WHERE status='approved' "
                                 "AND date(processed_at)=date('now')"),
            "revenue_total": one("SELECT COALESCE(SUM(amount),0) FROM st_topups WHERE status='approved'"),
            "balances": one("SELECT COALESCE(SUM(balance),0) FROM users"),
        }
