"""💳 P2P to'ldirish boti sahifalari: to'lovlar (cheklar), kartalar, to'lov sozlamalari, matnlar va tugmalar."""
import json
import urllib.request
from datetime import datetime, timedelta, timezone

from flask import Response, abort, flash, g, redirect, render_template, request, url_for

import database as db
import p2p_db as p
from app import bot_admin_ids, bp, login_required, tg, tghtml

TABS = {"review": "Tekshirish kerak", "waiting": "To'lov kutilmoqda", "approved": "Tasdiqlangan",
        "rejected": "Rad etilgan", "closed": "Bekor / vaqti tugagan"}
TAB_STATUS = {"review": ("review",), "waiting": ("waiting",), "approved": ("approved",), "rejected": ("rejected",),
              "closed": ("cancelled", "expired")}
BADGE = {"waiting": ("b-wait", "To'lov kutilmoqda"), "review": ("b-wait", "Tekshirish kerak"),
         "approved": ("b-ok", "Tasdiqlangan"), "rejected": ("b-err", "Rad etilgan"),
         "cancelled": ("b-off", "Bekor qilingan"), "expired": ("b-off", "Vaqti tugagan")}


def _after_decision(r) -> None:
    """Mijozga natijani yozadi va adminlardagi chek xabaridan tugmalarni olib, natijani qo'shadi."""
    key = "approved" if r["status"] == "approved" else "rejected"
    tg("sendMessage", chat_id=r["user_id"], text=p.render(key, **p.request_vals(r)), parse_mode="HTML")
    msgs = p.admin_msgs(r)
    if not msgs:
        return
    with db.get_db() as conn:
        u = conn.execute("SELECT full_name, username, phone FROM users WHERE id=?", (r["user_id"],)).fetchone()
    caption = p.admin_caption(r, u["full_name"] if u else "", u["username"] if u else None,
                              u["phone"] if u else None) + p.decision_line(r)
    for chat_id, msg_id in msgs:
        tg("editMessageCaption", chat_id=chat_id, message_id=msg_id, caption=caption, parse_mode="HTML",
           reply_markup=json.dumps({"inline_keyboard": []}))


# ---------------- Bosh sahifa ----------------

def p2p_dashboard():
    with db.get_db() as conn:
        latest = conn.execute("SELECT r.*, u.full_name FROM p2p_requests r LEFT JOIN users u ON u.id=r.user_id "
                              "WHERE r.status IN ('review','approved','rejected') ORDER BY r.id DESC LIMIT 8").fetchall()
        rows = conn.execute("SELECT date(processed_at, ?) d, SUM(credited) c FROM p2p_requests WHERE status='approved' "
                            "AND processed_at >= date('now','-14 days') GROUP BY d", (f"+{p.TZ_OFFSET} hours",)).fetchall()
    counts = {r["d"]: r["c"] for r in rows}
    today = (datetime.now(timezone.utc) + timedelta(hours=p.TZ_OFFSET)).date()
    chart = [{"label": (today - timedelta(days=i)).strftime("%d.%m"),
              "value": counts.get((today - timedelta(days=i)).isoformat(), 0)} for i in range(13, -1, -1)]
    setup = []
    if not p.cards(active_only=True):
        setup.append(("Faol karta yo'q: mijozlarga rekvizit berilmaydi.", url_for("b.p2p_cards"), "Karta qo'shish"))
    if not p.setting("p2p_service"):
        setup.append(("Xizmat nomi kiritilmagan (masalan, fikrlash.uz).", url_for("b.p2p_settings"), "Sozlash"))
    if not bot_admin_ids():
        setup.append(("Botning Telegram adminlari kiritilmagan: cheklar hech kimga bormaydi.",
                      url_for("b.settings"), "Admin qo'shish"))
    return render_template("p2p_dashboard.html", s=db.stats(), x=p.stats(), latest=latest, chart=chart,
                           peak=max([c["value"] for c in chart] + [1]), setup=setup, badge=BADGE)


# ---------------- To'lovlar ----------------

@bp.route("/p2p/requests")
@login_required
def p2p_requests():
    tab = request.args.get("tab", "review")
    tab = tab if tab in TABS else "review"
    q = request.args.get("q", "").strip().lstrip("@#")
    statuses = TAB_STATUS[tab]
    where = f"WHERE r.status IN ({','.join('?' * len(statuses))})"
    params: list = list(statuses)
    if q:
        where += (" AND (CAST(r.id AS TEXT)=? OR CAST(r.user_id AS TEXT)=? OR r.account LIKE ? OR u.username LIKE ? "
                  "OR u.full_name LIKE ? OR u.phone LIKE ?)")
        params += [q, q, f"%{q}%", f"%{q}%", f"%{q}%", f"%{''.join(c for c in q if c.isdigit()) or q}%"]
    order = "ASC" if tab == "review" else "DESC"
    with db.get_db() as conn:
        rows = conn.execute("SELECT r.*, u.full_name, u.username, u.phone FROM p2p_requests r "
                            f"LEFT JOIN users u ON u.id=r.user_id {where} ORDER BY r.id {order} LIMIT 200",
                            params).fetchall()
        raw = dict(conn.execute("SELECT status, COUNT(*) FROM p2p_requests GROUP BY status").fetchall())
    counts = {k: sum(raw.get(s, 0) for s in v) for k, v in TAB_STATUS.items()}
    return render_template("p2p_requests.html", rows=rows, tab=tab, tabs=TABS, counts=counts, q=q, badge=BADGE)


@bp.route("/p2p/requests/<int:rid>/receipt")
@login_required
def p2p_receipt(rid):
    """Chek rasmini Telegram'dan olib ko'rsatish (bot tokeni brauzerga chiqmaydi)."""
    r = p.get_request(rid)
    if not r or not r["file_id"]:
        abort(404)
    f = tg("getFile", file_id=r["file_id"])
    if not f.get("ok"):
        abort(404)
    url = f"https://api.telegram.org/file/bot{g.bot['token']}/{f['result']['file_path']}"
    try:
        with urllib.request.urlopen(url, timeout=20) as resp:
            data, ctype = resp.read(), resp.headers.get("Content-Type", "image/jpeg")
    except Exception:
        abort(502)
    if f["result"]["file_path"].lower().endswith(".pdf"):
        ctype = "application/pdf"
    return Response(data, mimetype=ctype, headers={"Cache-Control": "private, max-age=3600"})


@bp.route("/p2p/requests/<int:rid>/approve", methods=["POST"])
@login_required
def p2p_request_approve(rid):
    credited = request.form.get("amount", "").replace(" ", "")
    r = p.approve(rid, g.admin["username"], int(credited) if credited.isdigit() else None)
    if not r:
        flash("To'lov topilmadi yoki allaqachon ko'rib chiqilgan", "error")
    else:
        _after_decision(r)
        flash(f"#{rid} tasdiqlandi: {p.money(r['credited'])} so'm. Mijozga xabar yuborildi", "success")
    return redirect(request.referrer or url_for("b.p2p_requests"))


@bp.route("/p2p/requests/<int:rid>/reject", methods=["POST"])
@login_required
def p2p_request_reject(rid):
    reason = request.form.get("reason", "").strip()[:200] or "Chek tasdiqlanmadi"
    r = p.reject(rid, g.admin["username"], reason)
    if not r:
        flash("To'lov topilmadi yoki allaqachon ko'rib chiqilgan", "error")
    else:
        _after_decision(r)
        flash(f"#{rid} rad etildi. Mijozga sababi yuborildi", "success")
    return redirect(request.referrer or url_for("b.p2p_requests"))


# ---------------- Kartalar ----------------

@bp.route("/p2p/cards")
@login_required
def p2p_cards():
    edit = p.get_card(request.args.get("edit", 0, type=int)) if request.args.get("edit") else None
    return render_template("p2p_cards.html", cards=p.cards(), today=p.cards_today(), edit=edit)


@bp.route("/p2p/cards/save", methods=["POST"])
@login_required
def p2p_card_save():
    f = request.form
    number = "".join(ch for ch in f.get("number", "") if ch.isdigit())
    owner, bank = f.get("owner", "").strip()[:64], f.get("bank", "").strip()[:40]
    limit = f.get("daily_limit", "0").replace(" ", "") or "0"
    sort = f.get("sort", "0").replace(" ", "") or "0"
    if len(number) != 16:
        flash("Karta raqami 16 ta raqamdan iborat bo'lishi kerak", "error")
    elif not owner:
        flash("Karta egasining ismini kiriting", "error")
    elif not limit.isdigit() or not sort.lstrip("-").isdigit():
        flash("Kunlik limit va tartib raqam bo'lsin", "error")
    else:
        cid = f.get("id", type=int)
        with db.get_db() as conn:
            if cid:
                conn.execute("UPDATE p2p_cards SET number=?, owner=?, bank=?, daily_limit=?, sort=? WHERE id=?",
                             (number, owner, bank, int(limit), int(sort), cid))
            else:
                conn.execute("INSERT INTO p2p_cards (number, owner, bank, daily_limit, sort) VALUES (?,?,?,?,?)",
                             (number, owner, bank, int(limit), int(sort)))
        flash("Karta saqlandi", "success")
        return redirect(url_for("b.p2p_cards"))
    return redirect(request.referrer or url_for("b.p2p_cards"))


@bp.route("/p2p/cards/<int:cid>/<action>", methods=["POST"])
@login_required
def p2p_card_action(cid, action):
    with db.get_db() as conn:
        if action == "toggle":
            conn.execute("UPDATE p2p_cards SET is_active=1-is_active WHERE id=?", (cid,))
            flash("Karta holati o'zgardi", "success")
        elif action == "delete":
            conn.execute("DELETE FROM p2p_cards WHERE id=?", (cid,))
            flash("Karta o'chirildi. Oldingi to'lovlardagi rekvizitlar tarixda qoladi", "success")
    return redirect(url_for("b.p2p_cards"))


# ---------------- To'lov sozlamalari ----------------

INT_FIELDS = {"p2p_min": (1, 1_000_000_000), "p2p_max": (1, 1_000_000_000), "p2p_minutes": (5, 1440)}
FLAGS = ("p2p_ask_account", "p2p_account_digits", "p2p_require_phone")


@bp.route("/p2p/settings", methods=["GET", "POST"])
@login_required
def p2p_settings():
    if request.method == "POST":
        f = request.form
        vals, errors = {}, []
        for k, (lo, hi) in INT_FIELDS.items():
            v = f.get(k, "").replace(" ", "")
            if not v.isdigit() or not lo <= int(v) <= hi:
                errors.append({"p2p_min": "Eng kam summa", "p2p_max": "Eng ko'p summa",
                               "p2p_minutes": "To'lov vaqti (5–1440 daqiqa)"}[k] + " noto'g'ri")
            else:
                vals[k] = v
        if not errors and int(vals["p2p_min"]) > int(vals["p2p_max"]):
            errors.append("Eng kam summa eng ko'pidan katta bo'lmasin")
        quick = [x for x in f.get("p2p_quick", "").replace(" ", "").split(",") if x]
        if any(not x.isdigit() for x in quick):
            errors.append("Tezkor summalar faqat raqam bo'lsin, vergul bilan ajrating")
        if errors:
            flash("; ".join(errors), "error")
            return redirect(url_for("b.p2p_settings"))
        vals["p2p_quick"] = ",".join(quick)
        vals["p2p_service"] = f.get("p2p_service", "").strip()[:60]
        for k in FLAGS:
            vals[k] = "1" if f.get(k) else "0"
        for k, v in vals.items():
            db.set_setting(k, v)
        flash("To'lov sozlamalari saqlandi", "success")
        return redirect(url_for("b.p2p_settings"))
    cfg = {k: p.setting(k) for k in p.DEFAULTS}
    cfg["p2p_service"] = db.get_setting("p2p_service") or ""
    return render_template("p2p_settings.html", cfg=cfg)


# ---------------- Matnlar va tugmalar ----------------

@bp.route("/p2p/texts", methods=["GET", "POST"])
@login_required
def p2p_texts():
    if request.method == "POST":
        f = request.form
        errors = []
        for k, (label, *_rest) in p.TEXTS.items():
            v = f.get(k, "").replace("\r\n", "\n").strip()
            if v and (problems := tghtml.check(v)):
                errors.append(f"«{label}»: " + "; ".join(problems))
        for k, (label, _d) in p.BUTTONS.items():
            if len(f.get(k, "").strip()) > 40:
                errors.append(f"«{label}» 40 belgidan uzun bo'lmasin")
        if errors:
            flash("Saqlanmadi. " + " | ".join(errors), "error")
            return render_template("p2p_texts.html", texts=p.TEXTS, buttons=p.BUTTONS,
                                   cur={k: f.get(k, "") for k in list(p.TEXTS) + list(p.BUTTONS)})
        btn_vals = [f.get(k, "").strip() or p.BUTTONS[k][1] for k in ("btn_topup", "btn_history", "btn_help")]
        if len(set(btn_vals)) < len(btn_vals):
            flash("Menyu tugmalari bir-biridan farq qilsin", "error")
            return redirect(url_for("b.p2p_texts"))
        for k in list(p.TEXTS) + list(p.BUTTONS):
            v = f.get(k, "").replace("\r\n", "\n").strip()
            default = p.TEXTS[k][1] if k in p.TEXTS else p.BUTTONS[k][1]
            db.set_setting(f"p2p_t_{k}", "" if v == default else v)  # bo'sh — standart matn
        flash("Matnlar saqlandi. Bot ularni darhol ishlatadi", "success")
        return redirect(url_for("b.p2p_texts"))
    cur = {k: p.text(k) for k in p.TEXTS} | {k: p.button(k) for k in p.BUTTONS}
    return render_template("p2p_texts.html", texts=p.TEXTS, buttons=p.BUTTONS, cur=cur)
