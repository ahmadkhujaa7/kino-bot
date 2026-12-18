"""💳 P2P to'ldirish boti: mijoz kartaga o'tkazadi, chek skrinshotini yuboradi, admin tasdiqlaydi.

Bot o'zi pul ushlamaydi: u so'rovlarni yig'adi, rekvizit beradi va chekni adminga yetkazadi.
Admin pulni boshqa xizmatdagi hisobga (masalan, sayt balansiga) qo'lda tushiradi va «Tasdiqlash» bosadi.
Botdagi barcha matnlar, tugmalar va kartalar paneldan sozlanadi.
"""
import html
import json
import sqlite3
from datetime import datetime, timedelta, timezone

from config import TZ_OFFSET
from database import get_db, get_setting

DEFAULTS = {
    "p2p_service": "",            # xizmat nomi, masalan: fikrlash.uz
    "p2p_ask_account": "1",       # xizmatdagi ID/loginni so'rash
    "p2p_account_digits": "1",    # ID faqat raqamlardan iborat bo'lsin
    "p2p_min": "5000",
    "p2p_max": "5000000",
    "p2p_quick": "20000,50000,100000,200000",  # tezkor summa tugmalari
    "p2p_minutes": "30",          # rekvizit berilgach, to'lov uchun vaqt (daqiqa)
    "p2p_require_phone": "0",     # telefon raqami bilan ro'yxatdan o'tish majburiy
}

# Paneldagi «Matnlar» sahifasi shu ro'yxatdan quriladi: kalit → (nom, standart matn, o'zgaruvchilar)
TEXTS = {
    "welcome": ("/start xabari",
                "👋 Assalomu alaykum, <b>{name}</b>!\n\nBu bot orqali <b>{service}</b> balansingizni karta orqali "
                "to'ldirishingiz mumkin.\n\nQuyidagi tugmani bosing 👇", "name, service"),
    "ask_phone": ("Telefon raqamini so'rash",
                  "Botdan foydalanish uchun pastdagi tugma orqali telefon raqamingizni yuboring 👇", ""),
    "ask_account": ("Hisob ID'sini so'rash",
                    "🆔 <b>{service}</b> dagi ID raqamingizni yuboring.\n\n<i>ID'ni profil sahifangizda topasiz.</i>",
                    "service"),
    "bad_account": ("ID noto'g'ri bo'lsa",
                    "❗ ID noto'g'ri. Iltimos, ID'ni raqamlar bilan yuboring.", ""),
    "ask_amount": ("Summani so'rash",
                   "💵 Qancha summaga to'ldirmoqchisiz?\n\nSummani yozing yoki pastdan tanlang.\n"
                   "Eng kami: <b>{min} so'm</b>, eng ko'pi: <b>{max} so'm</b>.", "min, max, account, service"),
    "bad_amount": ("Summa noto'g'ri bo'lsa",
                   "❗ Summa {min} so'mdan {max} so'mgacha bo'lishi kerak. Faqat raqam yozing, masalan: "
                   "<code>50000</code>", "min, max"),
    "requisites": ("Rekvizitlar (to'lov ma'lumotlari)",
                   "🧾 <b>To'lov #{id}</b>\n\nQuyidagi kartaga aynan <b>{amount} so'm</b> o'tkazing:\n\n"
                   "💳 <code>{card}</code>\n👤 {owner}\n🏦 {bank}\n\n🆔 Hisob: <code>{account}</code>\n"
                   "⏳ To'lov uchun vaqt: <b>{minutes} daqiqa</b>\n\n"
                   "To'lagach, <b>«✅ To'ladim»</b> tugmasini bosing va chek skrinshotini yuboring.",
                   "id, amount, card, owner, bank, account, minutes, service"),
    "ask_receipt": ("Chekni so'rash",
                    "📸 To'lov chekining skrinshotini yuboring.\n\n"
                    "<i>Skrinshotda summa, sana va qabul qiluvchi karta ko'rinib tursin.</i>", "id, amount"),
    "receipt_received": ("Chek qabul qilinganda",
                         "✅ Chek qabul qilindi (to'lov #{id}).\n\nAdmin tekshirib, <b>{amount} so'm</b>ni "
                         "hisobingizga tushiradi. Natijasini shu yerga yozaman.", "id, amount, account"),
    "approved": ("Tasdiqlanganda",
                 "🎉 <b>To'lov #{id} tasdiqlandi!</b>\n\n<b>{amount} so'm</b> {service} hisobingizga "
                 "(<code>{account}</code>) tushirildi. Rahmat!", "id, amount, account, service"),
    "rejected": ("Rad etilganda",
                 "❌ <b>To'lov #{id} rad etildi.</b>\nSabab: {reason}\n\nSavol bo'lsa, «Yordam» bo'limiga yozing.",
                 "id, amount, reason"),
    "expired": ("Vaqt tugaganda",
                "⌛ To'lov #{id} uchun vaqt tugadi.\n\nAgar pulni o'tkazgan bo'lsangiz, <b>«✅ To'ladim»</b> ni "
                "bosib chekni yuboring. Aks holda yangi to'lov oching.", "id, amount"),
    "cancelled": ("Bekor qilinganda", "Bekor qilindi. Yana to'ldirmoqchi bo'lsangiz, menyudan tanlang 👇", ""),
    "no_card": ("Karta yo'q bo'lsa",
                "😔 Hozircha to'lov qabul qilinmayapti. Birozdan keyin urinib ko'ring.", ""),
    "has_open": ("Ochiq to'lov bo'lsa",
                 "Sizda hali yakunlanmagan to'lov bor. Avval uni to'lang yoki bekor qiling 👇", ""),
    "history_empty": ("To'lovlar yo'q bo'lsa", "Hali to'lovlar yo'q.", ""),
    "help": ("Yordam", "💬 Savol yoki muammo bo'lsa, adminga yozing: @admin", ""),
}

BUTTONS = {
    "btn_topup": ("Menyu: to'ldirish", "💳 Balansni to'ldirish"),
    "btn_history": ("Menyu: to'lovlarim", "🧾 To'lovlarim"),
    "btn_help": ("Menyu: yordam", "💬 Yordam"),
    "btn_paid": ("To'ladim tugmasi", "✅ To'ladim"),
    "btn_cancel": ("Bekor qilish tugmasi", "❌ Bekor qilish"),
    "btn_phone": ("Raqam yuborish tugmasi", "📱 Raqamni yuborish"),
}

STATUS = {"waiting": "⏳ To'lov kutilmoqda", "review": "🔎 Tekshirilmoqda", "approved": "✅ Tasdiqlangan",
          "rejected": "❌ Rad etilgan", "cancelled": "🚫 Bekor qilingan", "expired": "⌛ Vaqti tugagan"}
OPEN = ("waiting", "expired")   # chek yuborish mumkin bo'lgan holatlar


def setting(key: str) -> str:
    v = get_setting(key)
    return v if v not in (None, "") else DEFAULTS.get(key, "")


def int_setting(key: str) -> int:
    try:
        return int(setting(key) or 0)
    except ValueError:
        return 0


def money(n) -> str:
    return f"{int(n or 0):,}".replace(",", " ")


def service() -> str:
    return setting("p2p_service") or "xizmat"


def text(key: str) -> str:
    v = get_setting(f"p2p_t_{key}")
    return v if v else TEXTS[key][1]


def button(key: str) -> str:
    v = get_setting(f"p2p_t_{key}")
    return v if v else BUTTONS[key][1]


def render(key: str, **vals) -> str:
    """Matnga qiymatlarni qo'yadi. Qiymati bo'sh o'zgaruvchi turgan qator tushib qoladi (masalan, bank yo'q)."""
    vals.setdefault("service", html.escape(service()))
    vals = {k: str(v) for k, v in vals.items()}
    out = []
    for line in text(key).split("\n"):
        if any(f"{{{k}}}" in line and not v for k, v in vals.items()):
            continue
        for k, v in vals.items():
            line = line.replace(f"{{{k}}}", v)
        out.append(line)
    return "\n".join(out)


def request_vals(r) -> dict:
    """So'rov matnlari uchun o'zgaruvchilar (foydalanuvchi kiritgan qiymatlar HTML'dan tozalanadi)."""
    amount = r["credited"] if r["credited"] else r["amount"]
    return {"id": r["id"], "amount": money(amount), "card": format_card(r["card_number"] or ""),
            "owner": html.escape(r["card_owner"] or ""), "bank": html.escape(r["card_bank"] or ""),
            "account": html.escape(r["account"] or ""), "minutes": int_setting("p2p_minutes"),
            "reason": html.escape(r["reason"] or "")}


def format_card(number: str) -> str:
    d = "".join(ch for ch in number if ch.isdigit())
    return " ".join(d[i:i + 4] for i in range(0, len(d), 4)) if len(d) == 16 else number


def quick_amounts() -> list[int]:
    lo, hi = int_setting("p2p_min"), int_setting("p2p_max")
    out = []
    for x in setting("p2p_quick").replace(" ", "").split(","):
        if x.isdigit() and lo <= int(x) <= hi:
            out.append(int(x))
    return out[:6]


def check_account(raw: str) -> str | None:
    acc = (raw or "").strip()
    if not 1 <= len(acc) <= 64 or "\n" in acc:
        return None
    if setting("p2p_account_digits") == "1":
        acc = acc.replace(" ", "")
        return acc if acc.isdigit() else None
    return acc


def check_amount(raw: str) -> int | None:
    digits = (raw or "").replace(" ", "").replace(",", "").replace(".", "").replace("so'm", "").replace("som", "")
    if not digits.isdigit():
        return None
    n = int(digits)
    return n if int_setting("p2p_min") <= n <= int_setting("p2p_max") else None


# ---------------- Ro'yxatdan o'tish (ixtiyoriy) ----------------

def needs_phone(user_id: int) -> bool:
    if setting("p2p_require_phone") != "1":
        return False
    with get_db() as db:
        row = db.execute("SELECT phone FROM users WHERE id=?", (user_id,)).fetchone()
    return not (row and row["phone"])


def save_phone(user_id: int, raw: str) -> str | None:
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if not 9 <= len(digits) <= 15:
        return None
    with get_db() as db:
        db.execute("UPDATE users SET phone=?, phone_at=CURRENT_TIMESTAMP WHERE id=?", (f"+{digits}", user_id))
    return f"+{digits}"


# ---------------- Holat ----------------

def set_state(user_id: int, state: str | None, data: dict | None = None) -> None:
    with get_db() as db:
        db.execute("UPDATE users SET state=?, state_data=? WHERE id=?", (state, json.dumps(data or {}), user_id))


def get_state(user_id: int) -> tuple[str | None, dict]:
    with get_db() as db:
        row = db.execute("SELECT state, state_data FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or not row[0]:
        return None, {}
    try:
        return row[0], json.loads(row[1] or "{}")
    except ValueError:
        return row[0], {}


# ---------------- Kartalar ----------------

def cards(active_only: bool = False) -> list[sqlite3.Row]:
    with get_db() as db:
        return db.execute("SELECT * FROM p2p_cards" + (" WHERE is_active=1" if active_only else "")
                          + " ORDER BY sort, id").fetchall()


def get_card(cid: int):
    with get_db() as db:
        return db.execute("SELECT * FROM p2p_cards WHERE id=?", (cid,)).fetchone()


def _today_start_utc() -> str:
    """Mahalliy kun boshi (00:00) UTC vaqtda — kartaning kunlik limiti shu paytdan hisoblanadi."""
    local = datetime.now(timezone.utc) + timedelta(hours=TZ_OFFSET)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(hours=TZ_OFFSET)
    return start.strftime("%Y-%m-%d %H:%M:%S")


def _card_today(db, cid: int) -> int:
    """Bugun shu kartaga band qilingan summa: kutilayotgan, tekshirilayotgan va tasdiqlangan to'lovlar."""
    return db.execute("SELECT COALESCE(SUM(COALESCE(credited, amount)),0) FROM p2p_requests WHERE card_id=? "
                      "AND status IN ('waiting','review','approved') AND created_at >= ?",
                      (cid, _today_start_utc())).fetchone()[0]


def cards_today() -> dict[int, int]:
    with get_db() as db:
        return {c["id"]: _card_today(db, c["id"]) for c in db.execute("SELECT id FROM p2p_cards").fetchall()}


# ---------------- So'rovlar ----------------

def get_request(rid: int):
    with get_db() as db:
        return db.execute("SELECT * FROM p2p_requests WHERE id=?", (rid,)).fetchone()


def open_request(user_id: int):
    """Mijozning rekvizit berilgan, lekin hali chek yuborilmagan to'lovi."""
    with get_db() as db:
        return db.execute("SELECT * FROM p2p_requests WHERE user_id=? AND status='waiting' ORDER BY id DESC LIMIT 1",
                          (user_id,)).fetchone()


def latest_open(user_id: int):
    """Chek kutilayotgan oxirgi to'lov (vaqti tugagan bo'lsa ham — mijoz to'lab qo'ygan bo'lishi mumkin)."""
    with get_db() as db:
        return db.execute("SELECT * FROM p2p_requests WHERE user_id=? AND status IN ('waiting','expired') "
                          "AND created_at >= datetime('now','-1 day') ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()


def user_requests(user_id: int, limit: int = 10) -> list[sqlite3.Row]:
    with get_db() as db:
        return db.execute("SELECT * FROM p2p_requests WHERE user_id=? ORDER BY id DESC LIMIT ?",
                          (user_id, limit)).fetchall()


def last_account(user_id: int) -> str | None:
    with get_db() as db:
        row = db.execute("SELECT account FROM p2p_requests WHERE user_id=? AND account<>'' ORDER BY id DESC LIMIT 1",
                         (user_id,)).fetchone()
    return row[0] if row else None


def create_request(user_id: int, account: str, amount: int):
    """Kartani navbat bilan tanlaydi (kunlik limitga sig'adigani, eng uzoq ishlatilmagani) va so'rov ochadi.
    Mos karta bo'lmasa None."""
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        for c in db.execute("SELECT * FROM p2p_cards WHERE is_active=1 "
                            "ORDER BY COALESCE(last_used_at, '1970-01-01'), sort, id").fetchall():
            if c["daily_limit"] and _card_today(db, c["id"]) + amount > c["daily_limit"]:
                continue
            rid = db.execute("INSERT INTO p2p_requests (user_id, account, amount, card_id, card_number, card_owner, "
                             "card_bank) VALUES (?,?,?,?,?,?,?)",
                             (user_id, account, amount, c["id"], c["number"], c["owner"], c["bank"])).lastrowid
            db.execute("UPDATE p2p_cards SET uses=uses+1, last_used_at=CURRENT_TIMESTAMP WHERE id=?", (c["id"],))
            return db.execute("SELECT * FROM p2p_requests WHERE id=?", (rid,)).fetchone()
    return None


def cancel_request(rid: int, user_id: int) -> bool:
    with get_db() as db:
        return db.execute("UPDATE p2p_requests SET status='cancelled', processed_at=CURRENT_TIMESTAMP "
                          "WHERE id=? AND user_id=? AND status IN ('waiting','expired')", (rid, user_id)).rowcount > 0


def attach_receipt(rid: int, user_id: int, file_id: str, kind: str):
    """Chek skrinshoti: so'rov «tekshirilmoqda» holatiga o'tadi. Faqat o'z so'rovi va faqat bir marta."""
    with get_db() as db:
        cur = db.execute("UPDATE p2p_requests SET file_id=?, file_kind=?, status='review', paid_at=CURRENT_TIMESTAMP "
                         "WHERE id=? AND user_id=? AND status IN ('waiting','expired')", (file_id, kind, rid, user_id))
        return db.execute("SELECT * FROM p2p_requests WHERE id=?", (rid,)).fetchone() if cur.rowcount else None


def set_admin_msgs(rid: int, msgs: list[list[int]]) -> None:
    with get_db() as db:
        db.execute("UPDATE p2p_requests SET admin_msgs=? WHERE id=?", (json.dumps(msgs), rid))


def admin_msgs(r) -> list[list[int]]:
    try:
        return json.loads(r["admin_msgs"] or "[]")
    except ValueError:
        return []


def approve(rid: int, by: str, credited: int | None = None):
    """Tasdiqlash — faqat bir marta ishlaydi (panel va Telegram'dan bir vaqtda bosilsa ham)."""
    with get_db() as db:
        r = db.execute("SELECT * FROM p2p_requests WHERE id=?", (rid,)).fetchone()
        if not r:
            return None
        credited = credited if credited and credited > 0 else r["amount"]
        cur = db.execute("UPDATE p2p_requests SET status='approved', credited=?, processed_by=?, "
                         "processed_at=CURRENT_TIMESTAMP WHERE id=? AND status IN ('review','waiting','expired')",
                         (credited, by, rid))
        return db.execute("SELECT * FROM p2p_requests WHERE id=?", (rid,)).fetchone() if cur.rowcount else None


def reject(rid: int, by: str, reason: str = ""):
    with get_db() as db:
        cur = db.execute("UPDATE p2p_requests SET status='rejected', reason=?, processed_by=?, "
                         "processed_at=CURRENT_TIMESTAMP WHERE id=? AND status IN ('review','waiting','expired')",
                         (reason or "Chek tasdiqlanmadi", by, rid))
        return db.execute("SELECT * FROM p2p_requests WHERE id=?", (rid,)).fetchone() if cur.rowcount else None


def expire_old() -> list[sqlite3.Row]:
    """To'lov vaqti o'tgan, chek yuborilmagan so'rovlar «vaqti tugagan» bo'ladi (karta limiti bo'shaydi)."""
    minutes = max(int_setting("p2p_minutes"), 1)
    with get_db() as db:
        rows = db.execute("SELECT * FROM p2p_requests WHERE status='waiting' AND created_at <= "
                          "datetime('now', ?)", (f"-{minutes} minutes",)).fetchall()
        for r in rows:
            db.execute("UPDATE p2p_requests SET status='expired' WHERE id=? AND status='waiting'", (r["id"],))
    return rows


def decision_line(r) -> str:
    """Admin xabari ostiga qo'shiladigan natija qatori."""
    if r["status"] == "approved":
        return f"\n\n✅ <b>Tasdiqlandi</b>: {money(r['credited'] or r['amount'])} so'm ({html.escape(r['processed_by'] or '')})"
    return f"\n\n❌ <b>Rad etildi</b> ({html.escape(r['processed_by'] or '')}): {html.escape(r['reason'] or '')}"


def admin_caption(r, user_name: str, username: str | None, phone: str | None) -> str:
    who = html.escape(user_name or str(r["user_id"]))
    extra = " · ".join(x for x in (f"@{username}" if username else "", phone or "") if x)
    return (f"💳 <b>To'lov #{r['id']}</b> — <b>{money(r['amount'])} so'm</b>\n"
            f"👤 {who} (<code>{r['user_id']}</code>){' · ' + html.escape(extra) if extra else ''}\n"
            f"🆔 Hisob: <code>{html.escape(r['account'] or '—')}</code>\n"
            f"💳 Karta: {html.escape(format_card(r['card_number'] or ''))} ({html.escape(r['card_owner'] or '')})")


# ---------------- Statistika ----------------

def stats() -> dict:
    today = _today_start_utc()
    with get_db() as db:
        one = lambda q, *a: db.execute(q, a).fetchone()[0]  # noqa: E731
        return {
            "review": one("SELECT COUNT(*) FROM p2p_requests WHERE status='review'"),
            "waiting": one("SELECT COUNT(*) FROM p2p_requests WHERE status='waiting'"),
            "today_sum": one("SELECT COALESCE(SUM(credited),0) FROM p2p_requests WHERE status='approved' "
                             "AND processed_at >= ?", today),
            "today_count": one("SELECT COUNT(*) FROM p2p_requests WHERE status='approved' AND processed_at >= ?", today),
            "total_sum": one("SELECT COALESCE(SUM(credited),0) FROM p2p_requests WHERE status='approved'"),
            "total_count": one("SELECT COUNT(*) FROM p2p_requests WHERE status='approved'"),
            "payers": one("SELECT COUNT(DISTINCT user_id) FROM p2p_requests WHERE status='approved'"),
            "rejected": one("SELECT COUNT(*) FROM p2p_requests WHERE status='rejected'"),
            "cards": one("SELECT COUNT(*) FROM p2p_cards WHERE is_active=1"),
        }
