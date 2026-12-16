"""⭐ Stars sotuvchi bot sahifalari: buyurtmalar, to'lovlar (cheklar), mijozlar va balans, do'kon sozlamalari."""
import html
import urllib.request
from datetime import datetime, timedelta, timezone

from flask import Response, abort, flash, g, redirect, render_template, request, url_for

import config
import database as db
import stars_db as st
from app import app, bp, fmt_num, login_required, tg, tghtml


@app.template_filter("order_title")
def _order_title(o):
    return st.order_title(o)

ORDER_TABS = {"pending": "Kutilmoqda", "done": "Bajarilgan", "cancelled": "Bekor qilingan"}
TOPUP_TABS = {"pending": "Tekshirish kerak", "approved": "Tasdiqlangan", "rejected": "Rad etilgan", "new": "To'lanmagan"}
METHODS = {"card": "💳 Karta", "click": "🔵 Click", "payme": "🟢 Payme"}


def notify(user_id: int, text: str) -> None:
    """Foydalanuvchiga bot nomidan xabar (xato bo'lsa jim o'tadi — masalan, botni bloklagan)."""
    tg("sendMessage", chat_id=user_id, text=text, parse_mode="HTML")


def money(n) -> str:
    return fmt_num(n)


# ---------------- Bosh sahifa ----------------

def st_dashboard():
    with db.get_db() as conn:
        orders = conn.execute("SELECT o.*, u.full_name FROM st_orders o LEFT JOIN users u ON u.id=o.user_id "
                              "ORDER BY o.id DESC LIMIT 6").fetchall()
        topups = conn.execute("SELECT t.*, u.full_name FROM st_topups t LEFT JOIN users u ON u.id=t.user_id "
                              "WHERE t.status IN ('pending','approved') ORDER BY t.id DESC LIMIT 6").fetchall()
        rows = conn.execute("SELECT date(processed_at) d, SUM(amount) c FROM st_topups WHERE status='approved' "
                            "AND processed_at >= date('now','-13 days') GROUP BY d").fetchall()
    counts = {r["d"]: r["c"] for r in rows}
    today = datetime.now(timezone.utc).date()
    chart = [{"label": (today - timedelta(days=i)).strftime("%d.%m"),
              "value": counts.get((today - timedelta(days=i)).isoformat(), 0)} for i in range(13, -1, -1)]
    return render_template("st_dashboard.html", s=db.stats(), x=st.stats(), orders=orders, topups=topups,
                           chart=chart, peak=max([c["value"] for c in chart] + [1]), methods=METHODS)


# ---------------- Buyurtmalar ----------------

@bp.route("/orders")
@login_required
def st_orders():
    tab = request.args.get("tab", "pending")
    tab = tab if tab in ORDER_TABS else "pending"
    q = request.args.get("q", "").strip().lstrip("@#")
    where, params = "WHERE o.status=?", [tab]
    if q:
        where += " AND (CAST(o.id AS TEXT)=? OR CAST(o.user_id AS TEXT)=? OR o.recipient LIKE ? OR u.username LIKE ?)"
        params += [q, q, f"%{q}%", f"%{q}%"]
    with db.get_db() as conn:
        rows = conn.execute(f"SELECT o.*, u.full_name, u.username, u.phone FROM st_orders o LEFT JOIN users u ON u.id=o.user_id "
                            f"{where} ORDER BY o.id {'ASC' if tab == 'pending' else 'DESC'} LIMIT 200", params).fetchall()
        counts = dict(conn.execute("SELECT status, COUNT(*) FROM st_orders GROUP BY status").fetchall())
    return render_template("st_orders.html", rows=rows, tab=tab, tabs=ORDER_TABS, counts=counts, q=q)


@bp.route("/orders/<int:oid>/done", methods=["POST"])
@login_required
def st_order_done(oid):
    o = st.complete_order(oid, g.admin["username"])
    if not o:
        flash("Buyurtma topilmadi yoki allaqachon yopilgan", "error")
    else:
        notify(o["user_id"], f"✅ <b>Buyurtma #{oid} bajarildi!</b>\n\n{st.order_title(o)} "
                             f"@{html.escape(o['recipient'])} akkauntiga yuborildi. Xaridingiz uchun rahmat! 🙏")
        flash(f"#{oid} bajarildi — mijozga xabar yuborildi", "success")
    return redirect(request.referrer or url_for("b.st_orders"))


@bp.route("/orders/<int:oid>/cancel", methods=["POST"])
@login_required
def st_order_cancel(oid):
    reason = request.form.get("reason", "").strip()[:200]
    o = st.cancel_order(oid, g.admin["username"], reason)
    if not o:
        flash("Buyurtma topilmadi yoki allaqachon yopilgan", "error")
    else:
        notify(o["user_id"], f"❌ <b>Buyurtma #{oid} bekor qilindi.</b>\n\n💵 {money(o['price'])} so'm balansingizga "
                             "qaytarildi." + (f"\nSabab: {html.escape(reason)}" if reason else ""))
        flash(f"#{oid} bekor qilindi — {money(o['price'])} so'm mijoz balansiga qaytarildi", "success")
    return redirect(request.referrer or url_for("b.st_orders"))


# ---------------- To'lovlar (balans to'ldirish) ----------------

@bp.route("/topups")
@login_required
def st_topups():
    tab = request.args.get("tab", "pending")
    tab = tab if tab in TOPUP_TABS else "pending"
    with db.get_db() as conn:
        rows = conn.execute("SELECT t.*, u.full_name, u.username, u.phone, u.balance FROM st_topups t "
                            "LEFT JOIN users u ON u.id=t.user_id WHERE t.status=? "
                            f"ORDER BY t.id {'ASC' if tab == 'pending' else 'DESC'} LIMIT 200", (tab,)).fetchall()
        counts = dict(conn.execute("SELECT status, COUNT(*) FROM st_topups GROUP BY status").fetchall())
    return render_template("st_topups.html", rows=rows, tab=tab, tabs=TOPUP_TABS, counts=counts, methods=METHODS)


@bp.route("/topups/<int:tid>/cheque")
@login_required
def st_cheque(tid):
    """Chek rasmini Telegram'dan olib ko'rsatish (token brauzerga chiqmaydi)."""
    t = st.get_topup(tid)
    if not t or not t["photo_id"]:
        abort(404)
    f = tg("getFile", file_id=t["photo_id"])
    if not f.get("ok"):
        abort(404)
    url = f"https://api.telegram.org/file/bot{g.bot['token']}/{f['result']['file_path']}"
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            data, ctype = r.read(), r.headers.get("Content-Type", "image/jpeg")
    except Exception:
        abort(502)
    if f["result"]["file_path"].lower().endswith(".pdf"):
        ctype = "application/pdf"
    return Response(data, mimetype=ctype, headers={"Cache-Control": "private, max-age=3600"})


@bp.route("/topups/<int:tid>/approve", methods=["POST"])
@login_required
def st_topup_approve(tid):
    amount = request.form.get("amount", type=int)
    t = st.approve_topup(tid, g.admin["username"], amount)
    if not t:
        flash("To'lov topilmadi yoki allaqachon ko'rib chiqilgan", "error")
    else:
        msgs = st.after_topup(t)  # mijozga, referal do'stga; kutilgan buyurtma avtomatik yaratilsa — adminlarga
        for chat_id, text in msgs:
            notify(chat_id, text)
        auto = any("avtomatik yaratildi" in m[1] for m in msgs)
        flash(f"#{tid} tasdiqlandi — {money(t['amount'])} so'm balansga qo'shildi"
              + (". Mijozning kutilgan buyurtmasi avtomatik yaratildi" if auto else ""), "success")
    return redirect(request.referrer or url_for("b.st_topups"))


@bp.route("/topups/<int:tid>/reject", methods=["POST"])
@login_required
def st_topup_reject(tid):
    reason = request.form.get("reason", "").strip()[:200] or "Chek tasdiqlanmadi"
    t = st.reject_topup(tid, g.admin["username"], reason)
    if not t:
        flash("To'lov topilmadi yoki allaqachon ko'rib chiqilgan", "error")
    else:
        notify(t["user_id"], f"❌ <b>To'lov #{tid} rad etildi.</b>\nSabab: {html.escape(reason)}\n\n"
                             "Savol bo'lsa: /help")
        flash(f"#{tid} rad etildi", "success")
    return redirect(request.referrer or url_for("b.st_topups"))


# ---------------- Mijozlar va balans ----------------

@bp.route("/customers")
@login_required
def st_customers():
    q = request.args.get("q", "").strip().lstrip("@")
    where, params = "", []
    if q:
        where = "WHERE CAST(id AS TEXT)=? OR username LIKE ? OR full_name LIKE ?"
        params = [q, f"%{q}%", f"%{q}%"]
        digits = "".join(ch for ch in q if ch.isdigit())
        if len(digits) >= 4:  # telefon raqami (yoki uning qismi) bo'yicha
            where += " OR phone LIKE ?"
            params.append(f"%{digits}%")
    order = "joined_at DESC" if not q else "balance DESC"
    with db.get_db() as conn:
        rows = conn.execute(f"SELECT u.*, (SELECT COALESCE(SUM(stars),0) FROM st_orders o WHERE o.user_id=u.id "
                            f"AND o.status='done') AS bought FROM users u {where} ORDER BY {order} LIMIT 100",
                            params).fetchall()
        top = conn.execute("SELECT * FROM users WHERE balance > 0 ORDER BY balance DESC LIMIT 5").fetchall()
        reg = conn.execute("SELECT COUNT(*) AS total, COUNT(phone) AS phones FROM users").fetchone()
    return render_template("st_customers.html", rows=rows, q=q, top=top, reg=reg,
                           require_phone=st.setting("st_require_phone") == "1")


@bp.route("/customers/<int:uid>")
@login_required
def st_customer(uid):
    with db.get_db() as conn:
        u = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone() or abort(404)
        log = conn.execute("SELECT * FROM st_balance_log WHERE user_id=? ORDER BY id DESC LIMIT 100", (uid,)).fetchall()
        orders = conn.execute("SELECT * FROM st_orders WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,)).fetchall()
        topups = conn.execute("SELECT * FROM st_topups WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,)).fetchall()
        referrer = conn.execute("SELECT id, full_name, username FROM users WHERE id=?",
                                (u["referred_by"],)).fetchone() if u["referred_by"] else None
    return render_template("st_customer.html", u=u, log=log, orders=orders, topups=topups, methods=METHODS,
                           referrer=referrer, ref=st.referral_stats(uid))


@bp.route("/customers/<int:uid>/adjust", methods=["POST"])
@login_required
def st_customer_adjust(uid):
    delta = request.form.get("delta", type=int)
    note = request.form.get("note", "").strip()[:100]
    if not delta:
        flash("Summani kiriting (ayirish uchun minus bilan: -5000)", "error")
        return redirect(url_for("b.st_customer", uid=uid))
    try:
        new = st.adjust_balance(uid, delta, "admin", f"{g.admin['username']}: {note}" if note else g.admin["username"])
    except ValueError as e:
        flash(str(e), "error")
        return redirect(url_for("b.st_customer", uid=uid))
    if request.form.get("notify"):
        notify(uid, f"{'➕' if delta > 0 else '➖'} Balansingiz {money(abs(delta))} so'mga "
                    f"{'oshirildi' if delta > 0 else 'kamaytirildi'}." + (f"\n{html.escape(note)}" if note else "")
                    + f"\n💰 Balans: {money(new)} so'm")
    flash(f"Balans o'zgartirildi: {money(new)} so'm", "success")
    return redirect(url_for("b.st_customer", uid=uid))


# ---------------- Do'kon sozlamalari ----------------

SETTINGS_INT = ("st_price_per_star", "st_min_stars", "st_max_stars", "st_min_topup", "st_cost_per_star")
SETTINGS_TEXT = ("st_card_number", "st_card_owner", "click_service_id", "click_merchant_id", "click_secret_key",
                 "payme_merchant_id", "payme_key")
SETTINGS_FLAGS = ("click_enabled", "payme_enabled", "payme_test", "st_require_phone", "st_phone_uz_only")


@bp.route("/shop", methods=["GET", "POST"])
@login_required
def st_shop():
    if request.method == "POST":
        form = request.form
        ints = {}
        for k in SETTINGS_INT:
            if k not in form:
                continue  # formada yo'q maydon — eski qiymati qoladi
            v = form.get(k, "").replace(" ", "") or "0"
            if not v.isdigit():
                flash("Narx va chegaralar faqat raqam bo'lsin", "error")
                return redirect(url_for("b.st_shop"))
            ints[k] = int(v)
        lo = ints.get("st_min_stars", st.int_setting("st_min_stars"))
        hi = ints.get("st_max_stars", st.int_setting("st_max_stars"))
        if lo > hi:
            flash("Minimal miqdor maksimaldan katta bo'lmasin", "error")
            return redirect(url_for("b.st_shop"))
        support = form.get("st_support_text", "").strip()
        if problems := tghtml.check(support):
            flash("Yordam matnida xato: " + "; ".join(problems), "error")
            return redirect(url_for("b.st_shop"))
        for k, v in ints.items():
            db.set_setting(k, str(v))
        for k in SETTINGS_TEXT:
            if k in ("click_secret_key", "payme_key") and not form.get(k):
                continue  # maxfiy kalit bo'sh qoldirilsa — eskisi saqlanadi
            db.set_setting(k, form.get(k, "").strip())
        for k in SETTINGS_FLAGS:
            db.set_setting(k, "1" if form.get(k) else "0")
        db.set_setting("st_support_text", support or st.DEFAULTS["st_support_text"])
        flash("Sozlamalar saqlandi", "success")
        return redirect(url_for("b.st_shop"))
    cfg = {k: st.setting(k) for k in st.DEFAULTS}
    base = config.PUBLIC_URL or request.host_url.rstrip("/")
    hooks = {
        "payme": f"{base}{url_for('payme_webhook', bot_id=g.bot_id)}",
        "click_prepare": f"{base}{url_for('click_prepare', bot_id=g.bot_id)}",
        "click_complete": f"{base}{url_for('click_complete', bot_id=g.bot_id)}",
    }
    return render_template("st_shop.html", cfg=cfg, packages=st.packages(active_only=False), hooks=hooks,
                           plans=st.premium_plans(active_only=False), has_public=bool(config.PUBLIC_URL))


@bp.route("/shop/packages", methods=["POST"])
@login_required
def st_package_save():
    pid = request.form.get("id", type=int)
    stars = request.form.get("stars", type=int)
    price = request.form.get("price", type=int)
    sort = request.form.get("sort", 0, type=int)
    if not stars or not price or stars < 1 or price < 1:
        flash("Stars soni va narxini to'g'ri kiriting", "error")
        return redirect(url_for("b.st_shop"))
    with db.get_db() as conn:
        if pid:
            conn.execute("UPDATE st_packages SET stars=?, price=?, sort=? WHERE id=?", (stars, price, sort, pid))
        else:
            conn.execute("INSERT INTO st_packages (stars, price, sort) VALUES (?,?,?)", (stars, price, sort))
    flash(f"Paket saqlandi: {money(stars)} ⭐ — {money(price)} so'm", "success")
    return redirect(url_for("b.st_shop"))


@bp.route("/shop/packages/<int:pid>/<action>", methods=["POST"])
@login_required
def st_package_action(pid, action):
    with db.get_db() as conn:
        if action == "toggle":
            conn.execute("UPDATE st_packages SET is_active = 1 - is_active WHERE id=?", (pid,))
        elif action == "delete":
            conn.execute("DELETE FROM st_packages WHERE id=?", (pid,))
            flash("Paket o'chirildi", "success")
        else:
            abort(404)
    return redirect(url_for("b.st_shop"))


# ---------------- Telegram Premium tariflari ----------------

@bp.route("/shop/premium", methods=["POST"])
@login_required
def st_premium_save():
    pid = request.form.get("id", type=int)
    months = request.form.get("months", type=int)
    price = request.form.get("price", type=int)
    cost = request.form.get("cost", 0, type=int) or 0
    if months not in (3, 6, 12) or not price or price < 1 or cost < 0:
        flash("Muddat 3, 6 yoki 12 oy, narx musbat son bo'lsin", "error")
        return redirect(url_for("b.st_shop"))
    with db.get_db() as conn:
        if pid:
            conn.execute("UPDATE st_premium SET months=?, price=?, cost=? WHERE id=?", (months, price, cost, pid))
        else:
            conn.execute("INSERT INTO st_premium (months, price, cost, sort) VALUES (?,?,?,?)", (months, price, cost, months))
    flash(f"Premium {months} oy — {money(price)} so'm saqlandi", "success")
    return redirect(url_for("b.st_shop"))


@bp.route("/shop/premium/<int:pid>/<action>", methods=["POST"])
@login_required
def st_premium_action(pid, action):
    with db.get_db() as conn:
        if action == "toggle":
            conn.execute("UPDATE st_premium SET is_active = 1 - is_active WHERE id=?", (pid,))
        elif action == "delete":
            conn.execute("DELETE FROM st_premium WHERE id=?", (pid,))
            flash("Premium tarifi o'chirildi", "success")
        else:
            abort(404)
    return redirect(url_for("b.st_shop"))


# ---------------- Referal va promokodlar ----------------

@bp.route("/growth", methods=["GET", "POST"])
@login_required
def st_growth():
    if request.method == "POST":
        pct = request.form.get("st_ref_percent", "").strip()
        if not pct.isdigit() or int(pct) > 50:
            flash("Referal foizi 0 dan 50 gacha bo'lsin", "error")
        else:
            db.set_setting("st_ref_percent", str(int(pct)))
            flash("Referal sozlamasi saqlandi" if int(pct) else "Referal dasturi o'chirildi", "success")
        return redirect(url_for("b.st_growth"))
    with db.get_db() as conn:
        ref_total = conn.execute("SELECT COUNT(*) FROM users WHERE referred_by IS NOT NULL").fetchone()[0]
        ref_paid = conn.execute("SELECT COALESCE(SUM(delta),0) FROM st_balance_log WHERE reason='referral'").fetchone()[0]
        promo_paid = conn.execute("SELECT COALESCE(SUM(delta),0) FROM st_balance_log WHERE reason='promo'").fetchone()[0]
        discounts = conn.execute("SELECT COALESCE(SUM(discount),0) FROM st_orders WHERE status!='cancelled'").fetchone()[0]
    return render_template("st_growth.html", pct=st.int_setting("st_ref_percent"), top=st.top_referrers(),
                           promos=st.promos(), ref_total=ref_total, ref_paid=ref_paid, promo_paid=promo_paid,
                           discounts=discounts)


@bp.route("/growth/promos", methods=["POST"])
@login_required
def st_promo_add():
    code = request.form.get("code", "").strip().upper()
    kind = request.form.get("kind")
    value = request.form.get("value", type=int)
    max_uses = request.form.get("max_uses", 0, type=int) or 0
    days = request.form.get("days", 0, type=int) or 0
    if not code or not code.replace("_", "").isalnum() or len(code) > 32:
        flash("Kod faqat harf, raqam va _ dan iborat bo'lsin (32 belgigacha)", "error")
    elif kind not in ("bonus", "discount") or not value or value < 1 or (kind == "discount" and value > 90):
        flash("Qiymatni to'g'ri kiriting: bonus — so'm, chegirma — 1–90 %", "error")
    elif st.get_promo(code):
        flash(f"«{code}» kodi allaqachon bor", "error")
    else:
        with db.get_db() as conn:
            expires = conn.execute("SELECT datetime('now', ?)", (f"+{days} days",)).fetchone()[0] if days > 0 else None
            conn.execute("INSERT INTO st_promos (code, kind, value, max_uses, expires_at) VALUES (?,?,?,?,?)",
                         (code, kind, value, max_uses, expires))
        flash(f"«{code}» promokodi yaratildi", "success")
    return redirect(url_for("b.st_growth"))


@bp.route("/growth/promos/<int:pid>/<action>", methods=["POST"])
@login_required
def st_promo_action(pid, action):
    with db.get_db() as conn:
        if action == "toggle":
            conn.execute("UPDATE st_promos SET is_active = 1 - is_active WHERE id=?", (pid,))
        elif action == "delete":
            conn.execute("DELETE FROM st_promos WHERE id=?", (pid,))
            conn.execute("DELETE FROM st_promo_uses WHERE promo_id=?", (pid,))
            conn.execute("UPDATE users SET promo_pending=NULL WHERE promo_pending=?", (pid,))
            flash("Promokod o'chirildi", "success")
        else:
            abort(404)
    return redirect(url_for("b.st_growth"))
