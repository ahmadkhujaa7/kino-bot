"""⭐ Stars sotuvchi bot: balans, paketlar, buyurtmalar, to'lovlar.

Balans har doim tranzaksiya ichida o'zgaradi va st_balance_log ga yoziladi —
pul «yo'qolmaydi» va ikki marta yechilmaydi.
"""
import json
import sqlite3

import config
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
    "st_cost_per_star": "0",    # tannarx: 1 ⭐ sizga necha so'mga tushadi (foyda hisobi uchun)
    "st_ref_percent": "0",      # taklif qilgan do'stning har bir to'ldirishidan necha % bonus (0 — o'chiq)
    "st_require_phone": "1",    # botdan foydalanish uchun telefon raqami bilan ro'yxatdan o'tish majburiy
    "st_phone_uz_only": "0",    # faqat O'zbekiston (+998) raqamlari qabul qilinadi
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


# ---------------- Ro'yxatdan o'tish (telefon raqami) ----------------

def normalize_phone(raw: str) -> str:
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    return f"+{digits}" if digits else ""


def get_phone(user_id: int) -> str | None:
    with get_db() as conn:
        row = conn.execute("SELECT phone FROM users WHERE id=?", (user_id,)).fetchone()
    return row["phone"] if row and row["phone"] else None


def needs_phone(user_id: int) -> bool:
    return setting("st_require_phone") == "1" and get_phone(user_id) is None


def save_phone(user_id: int, raw: str) -> tuple[bool, str]:
    """Raqamni tekshirib saqlaydi. (ok, normallashtirilgan raqam yoki xato matni)."""
    phone = normalize_phone(raw)
    if not 9 <= len(phone) - 1 <= 15:
        return False, "Raqam noto'g'ri ko'rinadi. Iltimos, tugma orqali yuboring."
    if setting("st_phone_uz_only") == "1" and not phone.startswith("+998"):
        return False, "Kechirasiz, faqat O'zbekiston (+998) raqamlari bilan ro'yxatdan o'tish mumkin."
    with get_db() as conn:
        conn.execute("UPDATE users SET phone=?, phone_at=CURRENT_TIMESTAMP WHERE id=?", (phone, user_id))
    return True, phone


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

def create_order(user_id: int, recipient: str, stars: int, price: int, *, product: str = "stars",
                 months: int | None = None, cost: int = 0, discount: int = 0, promo_id: int | None = None) -> int | None:
    """Balansdan yechib buyurtma yaratadi. Balans yetmasa — None (hech narsa o'zgarmaydi).
    price — chegirmadan keyingi, mijoz to'laydigan summa."""
    with get_db() as db:
        cur = db.execute("UPDATE users SET balance = balance - ? WHERE id=? AND balance >= ?",
                         (price, user_id, price))
        if cur.rowcount == 0:
            return None
        oid = db.execute(
            "INSERT INTO st_orders (user_id, recipient, stars, price, product, months, cost, discount, promo_id) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (user_id, recipient, stars, price, product, months, cost, discount, promo_id)).lastrowid
        db.execute("INSERT INTO st_balance_log (user_id, delta, reason, ref) VALUES (?,?,?,?)",
                   (user_id, -price, "order", f"order:{oid}"))
        if promo_id:
            db.execute("UPDATE st_promo_uses SET order_id=? WHERE promo_id=? AND user_id=?", (oid, promo_id, user_id))
            db.execute("UPDATE users SET promo_pending=NULL WHERE id=?", (user_id,))
        return oid


def queue_position(oid: int) -> int:
    """Kutilayotgan buyurtmalar ichida nechanchi o'rinda (1 — birinchi)."""
    with get_db() as db:
        return db.execute("SELECT COUNT(*) FROM st_orders WHERE status='pending' AND id <= ?", (oid,)).fetchone()[0]


def order_title(o) -> str:
    if o["product"] == "premium":
        return f"💎 Telegram Premium {o['months']} oy"
    return f"⭐ {o['stars']:,} Stars".replace(",", " ")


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
        # referal: taklif qilgan do'stga to'ldirishning bir foizi
        row = db.execute("SELECT value FROM settings WHERE key='st_ref_percent'").fetchone()
        pct = int(row[0]) if row and str(row[0]).isdigit() else 0
        ref = db.execute("SELECT referred_by FROM users WHERE id=?", (t["user_id"],)).fetchone()
        if pct > 0 and ref and ref[0] and amount * pct // 100 > 0:
            _change(db, ref[0], amount * pct // 100, "referral", f"topup:{tid}")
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


# ---------------- Telegram Premium ----------------

def premium_plans(active_only: bool = True) -> list[sqlite3.Row]:
    with get_db() as db:
        where = "WHERE is_active=1" if active_only else ""
        return db.execute(f"SELECT * FROM st_premium {where} ORDER BY sort, months").fetchall()


def get_premium_plan(pid: int):
    with get_db() as db:
        return db.execute("SELECT * FROM st_premium WHERE id=?", (pid,)).fetchone()


# ---------------- Referal ----------------

def set_referrer(user_id: int, ref_id: int) -> bool:
    """Faqat birinchi marta va o'zini o'zi taklif qila olmaydi."""
    if user_id == ref_id:
        return False
    with get_db() as db:
        if not db.execute("SELECT 1 FROM users WHERE id=?", (ref_id,)).fetchone():
            return False
        cur = db.execute("UPDATE users SET referred_by=? WHERE id=? AND referred_by IS NULL", (ref_id, user_id))
        return cur.rowcount > 0


def referral_stats(user_id: int) -> dict:
    with get_db() as db:
        return {
            "count": db.execute("SELECT COUNT(*) FROM users WHERE referred_by=?", (user_id,)).fetchone()[0],
            "earned": db.execute("SELECT COALESCE(SUM(delta),0) FROM st_balance_log WHERE user_id=? AND reason='referral'",
                                 (user_id,)).fetchone()[0],
        }


def top_referrers(limit: int = 10) -> list[sqlite3.Row]:
    with get_db() as db:
        return db.execute(
            "SELECT u.id, u.full_name, u.username, (SELECT COUNT(*) FROM users r WHERE r.referred_by=u.id) AS invited, "
            "(SELECT COALESCE(SUM(delta),0) FROM st_balance_log l WHERE l.user_id=u.id AND l.reason='referral') AS earned "
            "FROM users u WHERE invited > 0 ORDER BY invited DESC LIMIT ?", (limit,)).fetchall()


# ---------------- Promokodlar ----------------

def get_promo(code: str):
    with get_db() as db:
        return db.execute("SELECT * FROM st_promos WHERE code=?", (code.strip(),)).fetchone()


def promos() -> list[sqlite3.Row]:
    with get_db() as db:
        return db.execute("SELECT * FROM st_promos ORDER BY is_active DESC, id DESC").fetchall()


def redeem_promo(user_id: int, code: str) -> tuple[bool, str]:
    """Promokodni ishlatish. (muvaffaqiyat, foydalanuvchiga xabar)."""
    with get_db() as db:
        p = db.execute("SELECT * FROM st_promos WHERE code=?", (code.strip(),)).fetchone()
        if not p or not p["is_active"]:
            return False, "❌ Bunday promokod yo'q yoki u o'chirilgan."
        if p["expires_at"] and db.execute("SELECT datetime('now') > ?", (p["expires_at"],)).fetchone()[0]:
            return False, "⌛ Bu promokodning muddati tugagan."
        if p["max_uses"] and p["used"] >= p["max_uses"]:
            return False, "😔 Bu promokod limiti tugagan."
        if db.execute("SELECT 1 FROM st_promo_uses WHERE promo_id=? AND user_id=?", (p["id"], user_id)).fetchone():
            return False, "Siz bu promokodni allaqachon ishlatgansiz."
        cur = db.execute("UPDATE st_promos SET used = used + 1 WHERE id=? AND (max_uses = 0 OR used < max_uses)",
                         (p["id"],))
        if not cur.rowcount:
            return False, "😔 Bu promokod limiti tugagan."
        db.execute("INSERT INTO st_promo_uses (promo_id, user_id) VALUES (?,?)", (p["id"], user_id))
        if p["kind"] == "bonus":
            _change(db, user_id, p["value"], "promo", f"promo:{p['code']}")
            return True, f"🎁 Promokod qabul qilindi! Balansingizga <b>{p['value']:,} so'm</b> qo'shildi.".replace(",", " ")
        db.execute("UPDATE users SET promo_pending=? WHERE id=?", (p["id"], user_id))
        return True, f"🎁 Promokod qabul qilindi! Keyingi buyurtmangizga <b>{p['value']}% chegirma</b>."


def pending_discount(user_id: int, price: int) -> tuple[int, sqlite3.Row | None]:
    """Foydalanuvchining kutilayotgan chegirmasi: (chegirma summasi, promokod)."""
    with get_db() as db:
        row = db.execute("SELECT p.* FROM users u JOIN st_promos p ON p.id = u.promo_pending WHERE u.id=?",
                         (user_id,)).fetchone()
    if not row or row["kind"] != "discount":
        return 0, None
    return price * row["value"] // 100, row


# ---------------- Yetmagan summani to'ldirgach buyurtmani davom ettirish ----------------

def set_pending_order(user_id: int, data: dict | None) -> None:
    with get_db() as db:
        db.execute("UPDATE users SET pending_order=? WHERE id=?", (json.dumps(data) if data else None, user_id))


def get_pending_order(user_id: int) -> dict | None:
    with get_db() as db:
        row = db.execute("SELECT pending_order FROM users WHERE id=?", (user_id,)).fetchone()
    try:
        return json.loads(row[0]) if row and row[0] else None
    except ValueError:
        return None


def admin_ids() -> list[int]:
    raw = get_setting("admin_ids") or ""
    ids = [int(x) for x in raw.replace(" ", "").split(",") if x.strip().lstrip("-").isdigit()]
    return ids or list(config.ADMIN_IDS)


def place_order(user_id: int, data: dict) -> int | None:
    """Buyurtma ma'lumotidan (bot holati yoki kutilayotgan buyurtma) buyurtma yaratadi, chegirmani qo'llaydi."""
    discount, promo = pending_discount(user_id, data["price"])
    return create_order(user_id, data["recipient"], data.get("stars") or 0, data["price"] - discount,
                        product=data.get("product", "stars"), months=data.get("months"), cost=data.get("cost", 0),
                        discount=discount, promo_id=promo["id"] if promo else None)


def after_topup(t) -> list[tuple[int, str]]:
    """Balans to'ldirilgandan keyin yuboriladigan xabarlar: mijozga, taklif qilgan do'stga,
    kutilayotgan buyurtma avtomatik yaratilsa — adminlarga ham. [(chat_id, matn), ...]"""
    msgs: list[tuple[int, str]] = []
    uid = t["user_id"]
    money = lambda n: f"{int(n):,}".replace(",", " ")
    msgs.append((uid, f"✅ <b>Hisobingiz {money(t['amount'])} so'mga to'ldirildi!</b>\n\n💰 Balans: {money(balance(uid))} so'm"))
    with get_db() as db:
        ref = db.execute("SELECT user_id, delta FROM st_balance_log WHERE reason='referral' AND ref=?",
                         (f"topup:{t['id']}",)).fetchone()
    if ref:
        msgs.append((ref[0], f"👥 Taklif qilgan do'stingiz hisobini to'ldirdi — sizga <b>{money(ref[1])} so'm</b> bonus!"))
    pend = get_pending_order(uid)
    if pend:
        discount, _ = pending_discount(uid, pend["price"])
        if balance(uid) >= pend["price"] - discount:
            oid = place_order(uid, pend)
            if oid:
                set_pending_order(uid, None)
                o = get_order(oid)
                title = order_title(o)
                msgs.append((uid, f"🧾 <b>Buyurtma #{oid} avtomatik yaratildi</b>\n\n{title} → @{o['recipient']}\n"
                                  f"💵 {money(o['price'])} so'm yechildi\n⏳ Navbatda: {queue_position(oid)}-o'rin"))
                for a in admin_ids():
                    msgs.append((a, f"🆕 <b>Buyurtma #{oid}</b>\n{title} → @{o['recipient']}\n💵 {money(o['price'])} so'm"))
    return msgs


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
            "stars_sold": one("SELECT COALESCE(SUM(stars),0) FROM st_orders WHERE status='done' AND product='stars'"),
            "orders_done": one("SELECT COUNT(*) FROM st_orders WHERE status='done'"),
            "revenue_today": one("SELECT COALESCE(SUM(amount),0) FROM st_topups WHERE status='approved' "
                                 "AND date(processed_at)=date('now')"),
            "revenue_total": one("SELECT COALESCE(SUM(amount),0) FROM st_topups WHERE status='approved'"),
            "balances": one("SELECT COALESCE(SUM(balance),0) FROM users"),
            "sales": one("SELECT COALESCE(SUM(price),0) FROM st_orders WHERE status='done'"),
            "cost": one("SELECT COALESCE(SUM(cost),0) FROM st_orders WHERE status='done'"),
            "premium_sold": one("SELECT COUNT(*) FROM st_orders WHERE status='done' AND product='premium'"),
            "sales_month": one("SELECT COALESCE(SUM(price),0) FROM st_orders WHERE status='done' "
                               "AND done_at >= datetime('now','-30 days')"),
            "cost_month": one("SELECT COALESCE(SUM(cost),0) FROM st_orders WHERE status='done' "
                              "AND done_at >= datetime('now','-30 days')"),
        }
