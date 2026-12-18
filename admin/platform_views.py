"""Platforma sahifalari: Botlar, Adminlar va ruxsatlar, Profil (parol)."""
import sqlite3

from flask import abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import database as db
import registry
import updater
from app import app, login_required, super_required, tg_call

TOKEN_HINT = "Token @BotFather'dan olinadi va 123456789:AA... ko'rinishida bo'ladi"

# Yangi botga boshqa (shu turdagi) botdan ko'chiriladigan sozlama jadvallari. Foydalanuvchilar,
# to'lovlar, kanallar va reklamalar ko'chirilmaydi — ular har botning o'ziniki.
COPY_TABLES = {"kino": ["tariffs"], "stars": ["st_packages", "st_premium"], "p2p": ["p2p_cards"]}
SKIP_COLS = {"id", "uses", "last_used_at", "created_at"}


def _bot_counts(bot) -> dict:
    """Bot bazasidan qisqa raqamlar (bot ro'yxati uchun)."""
    path = registry.bot_db_path(bot)
    if not path.exists():
        return {"users": 0, "today": 0}
    token = db.use(path)
    try:
        s = db.stats()
        return {"users": s["users"], "today": s["today"]}
    except Exception:
        return {"users": 0, "today": 0}
    finally:
        db.reset(token)


@app.route("/bots")
@login_required
def bots_page():
    sup = updater.supervisor_info() or {}
    procs = sup.get("bots", {})
    items = []
    for b in registry.bots_for_admin(g.admin):
        p = procs.get(str(b["id"]))
        if not b["is_active"]:
            status = ("b-off", "O'chirilgan")
        elif not b["token"]:
            status = ("b-err", "Token yo'q")
        elif not sup:
            status = ("b-off", "run.py ishlamayapti")
        elif p and p["alive"]:
            status = ("b-ok", "Ishlayapti")
        elif p:
            status = ("b-err", "Xato — qayta ishga tushirilmoqda")
        else:
            status = ("b-wait", "Ishga tushmoqda...")
        items.append({"bot": b, "status": status, **_bot_counts(b)})
    counts: dict[str, int] = {}
    for it in items:
        counts[it["bot"]["type"]] = counts.get(it["bot"]["type"], 0) + 1
    ftype = request.args.get("type", "")
    ftype = ftype if ftype in counts else ""
    q = request.args.get("q", "").strip().lstrip("@").lower()
    shown = [it for it in items if (not ftype or it["bot"]["type"] == ftype)
             and (not q or q in it["bot"]["title"].lower() or q in (it["bot"]["username"] or "").lower())]
    new_type = request.args.get("new") or ftype or "kino"
    return render_template("bots.html", items=shown, total=len(items), counts=counts, ftype=ftype, q=q,
                           new_type=new_type if new_type in registry.BOT_TYPES else "kino",
                           sources=[it["bot"] for it in items])


def copy_bot_settings(src, dst) -> list[str]:
    """Sozlamalar (matnlar, narxlar, to'lov sozlamalari, Telegram adminlari) va turga xos jadvallarni ko'chiradi."""
    s = sqlite3.connect(registry.bot_db_path(src))
    d = sqlite3.connect(registry.bot_db_path(dst))
    copied = []
    try:
        rows = s.execute("SELECT key, value FROM settings").fetchall()
        d.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", rows)
        if rows:
            copied.append(f"{len(rows)} ta sozlama")
        for table in COPY_TABLES.get(src["type"], []):
            cols = [r[1] for r in s.execute(f"PRAGMA table_info({table})") if r[1] not in SKIP_COLS]
            dcols = {r[1] for r in d.execute(f"PRAGMA table_info({table})")}
            cols = [c for c in cols if c in dcols]
            data = s.execute(f"SELECT {','.join(cols)} FROM {table}").fetchall()
            d.executemany(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", data)
            if data:
                copied.append({"tariffs": "tariflar", "st_packages": "paketlar", "st_premium": "Premium tariflar",
                               "p2p_cards": "kartalar"}[table] + f" ({len(data)})")
        d.commit()
    finally:
        s.close()
        d.close()
    return copied


def _check_token(token: str):
    if ":" not in token:
        return None, TOKEN_HINT
    me = tg_call(token, "getMe")
    if not me.get("ok"):
        return None, f"Token noto'g'ri: {me.get('description')}. {TOKEN_HINT}"
    return me["result"], None


@app.route("/bots/add", methods=["POST"])
@super_required
def bot_add():
    bot_type = request.form.get("type")
    token = request.form.get("token", "").strip()
    if bot_type not in registry.BOT_TYPES:
        flash("Bot turini tanlang", "error")
        return redirect(url_for("bots_page"))
    me, err = _check_token(token)
    if err:
        flash(err, "error")
        return redirect(url_for("bots_page"))
    if registry.find_by_tg_id(me["id"]):
        flash(f"@{me.get('username')} allaqachon qo'shilgan", "error")
        return redirect(url_for("bots_page"))
    title = request.form.get("title", "").strip() or me.get("first_name") or me.get("username")
    bid = registry.add_bot(bot_type, title, token, me["id"], me.get("username", ""))
    row = registry.get_bot(bid)
    path = registry.bot_db_path(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    registry.bot_media_dir(row).mkdir(parents=True, exist_ok=True)
    db.init_db(path)
    extra = ""
    src = registry.get_bot(request.form.get("copy_from", 0, type=int) or 0)
    if src and src["type"] == bot_type and registry.bot_db_path(src).exists():
        try:
            copied = copy_bot_settings(src, row)
            extra = f". «{src['title']}» dan ko'chirildi: {', '.join(copied)}" if copied else ""
        except Exception as e:  # ko'chirib bo'lmasa ham bot qo'shiladi
            extra = f". Sozlamalarni ko'chirib bo'lmadi: {e}"
    flash(f"@{me.get('username')} qo'shildi — bir necha soniyada ishga tushadi{extra}", "success")
    return redirect(url_for("b.dashboard", bot_id=bid))


@app.route("/bots/<int:bot_id>/edit", methods=["POST"])
@super_required
def bot_edit(bot_id):
    b = registry.get_bot(bot_id) or abort(404)
    fields = {}
    title = request.form.get("title", "").strip()
    if title:
        fields["title"] = title[:64]
    token = request.form.get("token", "").strip()
    if token and token != b["token"]:
        me, err = _check_token(token)
        if err:
            flash(err, "error")
            return redirect(url_for("bots_page"))
        if b["tg_id"] and me["id"] != b["tg_id"]:
            flash("Bu boshqa botning tokeni. Yangi bot uchun «Bot qo'shish» dan foydalaning.", "error")
            return redirect(url_for("bots_page"))
        fields.update(token=token, tg_id=me["id"], username=me.get("username", ""))
    registry.update_bot(bot_id, **fields)
    flash("Bot saqlandi" + (" — yangi token bilan qayta ishga tushadi" if "token" in fields else ""), "success")
    return redirect(url_for("bots_page"))


@app.route("/bots/<int:bot_id>/toggle", methods=["POST"])
@super_required
def bot_toggle(bot_id):
    b = registry.get_bot(bot_id) or abort(404)
    registry.update_bot(bot_id, is_active=0 if b["is_active"] else 1)
    flash(f"«{b['title']}» " + ("to'xtatildi" if b["is_active"] else "yoqildi"), "success")
    return redirect(url_for("bots_page"))


@app.route("/bots/<int:bot_id>/delete", methods=["POST"])
@super_required
def bot_delete(bot_id):
    b = registry.get_bot(bot_id) or abort(404)
    registry.delete_bot(bot_id)
    flash(f"«{b['title']}» paneldan o'chirildi. Ma'lumotlari serverda saqlanib qoldi: "
          f"{registry.bot_db_path(b)}", "success")
    return redirect(url_for("bots_page"))


# ---------------- Adminlar ----------------

@app.route("/admins")
@super_required
def admins_page():
    bots = registry.list_bots()
    rows = [{"a": a, "bots": registry.admin_bot_ids(a["id"])} for a in registry.list_admins()]
    return render_template("admins.html", rows=rows, bots=bots)


def _selected_bots() -> list[int]:
    valid = {b["id"] for b in registry.list_bots()}
    return [int(x) for x in request.form.getlist("bots") if x.isdigit() and int(x) in valid]


@app.route("/admins/add", methods=["POST"])
@super_required
def admin_add():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if not username or len(password) < 6:
        flash("Login kiriting, parol kamida 6 belgi bo'lsin", "error")
    elif registry.get_admin_by_username(username):
        flash("Bu login band", "error")
    else:
        with registry.get_db() as conn:
            aid = conn.execute("INSERT INTO admins (username, password_hash, is_super) VALUES (?,?,?)",
                               (username, generate_password_hash(password), 1 if request.form.get("is_super") else 0)
                               ).lastrowid
        registry.set_admin_bots(aid, _selected_bots())
        flash(f"«{username}» admin qo'shildi", "success")
    return redirect(url_for("admins_page"))


def _supers_left_without(admin_id: int) -> int:
    return sum(1 for a in registry.list_admins() if a["is_super"] and a["id"] != admin_id)


@app.route("/admins/<int:admin_id>/edit", methods=["POST"])
@super_required
def admin_edit(admin_id):
    a = registry.get_admin(admin_id) or abort(404)
    is_super = 1 if request.form.get("is_super") else 0
    if a["is_super"] and not is_super and not _supers_left_without(admin_id):
        flash("Kamida bitta bosh admin qolishi kerak", "error")
        return redirect(url_for("admins_page"))
    password = request.form.get("password", "")
    with registry.get_db() as conn:
        conn.execute("UPDATE admins SET is_super=? WHERE id=?", (is_super, admin_id))
        if password:
            if len(password) < 6:
                flash("Parol kamida 6 belgi bo'lsin", "error")
                return redirect(url_for("admins_page"))
            conn.execute("UPDATE admins SET password_hash=? WHERE id=?", (generate_password_hash(password), admin_id))
    registry.set_admin_bots(admin_id, _selected_bots())
    flash(f"«{a['username']}» ruxsatlari saqlandi", "success")
    return redirect(url_for("admins_page"))


@app.route("/admins/<int:admin_id>/delete", methods=["POST"])
@super_required
def admin_delete(admin_id):
    a = registry.get_admin(admin_id) or abort(404)
    if admin_id == g.admin["id"]:
        flash("O'zingizni o'chira olmaysiz", "error")
    elif a["is_super"] and not _supers_left_without(admin_id):
        flash("Kamida bitta bosh admin qolishi kerak", "error")
    else:
        with registry.get_db() as conn:
            conn.execute("DELETE FROM admins WHERE id=?", (admin_id,))
            conn.execute("DELETE FROM admin_bots WHERE admin_id=?", (admin_id,))
        flash(f"«{a['username']}» o'chirildi", "success")
    return redirect(url_for("admins_page"))


# ---------------- Profil ----------------

@app.route("/account", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST":
        old, new, new2 = (request.form.get(k, "") for k in ("old", "new", "new2"))
        if not check_password_hash(g.admin["password_hash"], old):
            flash("Joriy parol noto'g'ri", "error")
        elif len(new) < 6:
            flash("Yangi parol kamida 6 belgidan iborat bo'lsin", "error")
        elif new != new2:
            flash("Yangi parollar mos kelmadi", "error")
        else:
            with registry.get_db() as conn:
                conn.execute("UPDATE admins SET password_hash=? WHERE id=?", (generate_password_hash(new), g.admin["id"]))
            flash("Parol o'zgartirildi", "success")
        return redirect(url_for("account"))
    return render_template("account.html")
