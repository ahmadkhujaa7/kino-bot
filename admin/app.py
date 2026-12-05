"""Web admin panel (Flask).

Ishga tushirish:  python admin/app.py
"""
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from flask import (Flask, abort, flash, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)
from markupsafe import Markup
from werkzeug.security import check_password_hash, generate_password_hash

import database as db
import tghtml
import updater
from icons import icon
from config import (ADMIN_IDS, ADMIN_PASSWORD, ADMIN_USERNAME, BOT_TOKEN, MEDIA_DIR, PANEL_HOST,
                    PANEL_PORT, SECRET_KEY, TZ_OFFSET)

app = Flask(__name__)
app.config.update(
    SECRET_KEY=SECRET_KEY or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 7,
    MAX_CONTENT_LENGTH=50 * 1024 * 1024,  # Bot API orqali yuklash limiti — 50 MB
)
PER_PAGE = 25
PHOTO_EXT = {"jpg", "jpeg", "png", "webp"}
VIDEO_EXT = {"mp4", "mov", "m4v"}


# ---------------- Boshlang'ich sozlash ----------------

def bootstrap() -> None:
    db.init_db()
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    with db.get_db() as conn:
        if conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0] == 0:
            if not ADMIN_PASSWORD:
                sys.exit("Birinchi ishga tushirishda .env faylida ADMIN_PASSWORD ni kiriting")
            conn.execute("INSERT INTO admins (username, password_hash) VALUES (?, ?)",
                         (ADMIN_USERNAME, generate_password_hash(ADMIN_PASSWORD)))
            print(f"Admin yaratildi: {ADMIN_USERNAME}")
    if not SECRET_KEY:
        print("OGOHLANTIRISH: SECRET_KEY berilmagan — har restartda sessiyalar o'chadi")


# ---------------- Shablon yordamchilari ----------------

@app.template_filter("dt")
def fmt_dt(value, fmt="%d.%m.%Y %H:%M"):
    if not value:
        return "—"
    try:
        d = datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return value
    return (d + timedelta(hours=TZ_OFFSET)).strftime(fmt)


@app.template_filter("tg")
def tg_render(text):
    return Markup(tghtml.render(text or ""))


@app.template_filter("num")
def fmt_num(n):
    return f"{int(n or 0):,}".replace(",", " ")


# ---------------- Xavfsizlik: login, CSRF, urinishlar limiti ----------------

_failed: dict[str, list] = {}  # ip -> [xato_soni, bloklangan_vaqt]
MAX_FAILS, LOCK_SECONDS = 5, 300


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("admin_id"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapper


def csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


app.jinja_env.globals.update(csrf_token=csrf_token, icon=icon)


@app.before_request
def check_csrf():
    if request.method == "POST":
        token = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, session.get("csrf", "")):
            abort(400, "CSRF token noto'g'ri. Sahifani yangilab qayta urinib ko'ring.")


@app.errorhandler(413)
def too_large(_):
    flash("Fayl juda katta. Maksimum 50 MB. Kattaroq video uchun «Kanal postidan» usulini tanlang.", "error")
    return redirect(request.referrer or url_for("dashboard"))


# ---------------- Telegram Bot API ----------------

def tg(method: str, **params) -> dict:
    if not BOT_TOKEN:
        return {"ok": False, "description": "BOT_TOKEN berilmagan"}
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    data = urllib.parse.urlencode(params).encode()
    try:
        with urllib.request.urlopen(url, data=data, timeout=15) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except Exception:
            return {"ok": False, "description": f"HTTP {e.code}"}
    except Exception as e:
        return {"ok": False, "description": str(e)}


_bot_info: dict = {}
_bot_info_checked = 0.0


def bot_info() -> dict:
    """Bot username/id (keshlanadi; xato bo'lsa 5 daqiqada bir qayta uriniladi)."""
    global _bot_info_checked
    if not _bot_info and BOT_TOKEN and time.time() - _bot_info_checked > 300:
        _bot_info_checked = time.time()
        me = tg("getMe")
        if me.get("ok"):
            _bot_info.update(me["result"])
    return _bot_info


@app.context_processor
def inject_globals():
    return {"bot_username": bot_info().get("username", "") if session.get("admin_id") else ""}


LINK_RE = re.compile(
    r"^(?:https?://)?(?:t\.me|telegram\.me)/(?:c/(\d+)|([A-Za-z][A-Za-z0-9_]{3,}))/(?:\d+/)?(\d+)/?(?:\?.*)?$"
)


def parse_post_link(link: str):
    """https://t.me/c/123456/78 yoki https://t.me/kanal/78 → (chat_id, message_id)."""
    m = LINK_RE.match(link.strip())
    if not m:
        return None
    chat = f"-100{m.group(1)}" if m.group(1) else "@" + m.group(2)
    return chat, int(m.group(3))


def verify_post(link: str):
    """Linkni tekshiradi: bot kanalda adminmi, post mavjudmi. (chat_id, message_id, xato) qaytaradi."""
    parsed = parse_post_link(link)
    if not parsed:
        return None, None, "Link noto'g'ri. Masalan: https://t.me/c/1234567890/15 yoki https://t.me/kanal/15"
    chat, msg_id = parsed
    if not BOT_TOKEN:
        return chat, msg_id, None

    info = tg("getChat", chat_id=chat)
    if not info.get("ok"):
        return None, None, "Kanal topilmadi. Botni shu kanalga admin qilib qo'shing."
    chat_id = info["result"]["id"]
    member = tg("getChatMember", chat_id=chat_id, user_id=bot_info().get("id", 0))
    if member.get("result", {}).get("status") not in ("administrator", "creator"):
        return None, None, "Bot bu kanalda admin emas. Avval botni kanalga admin qiling."

    # Post borligini tekshirish: adminga jimgina nusxalab, darhol o'chiramiz
    if ADMIN_IDS:
        res = tg("copyMessage", chat_id=ADMIN_IDS[0], from_chat_id=chat_id, message_id=msg_id,
                 disable_notification="true")
        if res.get("ok"):
            tg("deleteMessage", chat_id=ADMIN_IDS[0], message_id=res["result"]["message_id"])
        elif "chat not found" not in res.get("description", "").lower():
            return None, None, f"Post topilmadi yoki nusxalab bo'lmaydi: {res.get('description')}"
    return str(chat_id), msg_id, None


# ---------------- Auth ----------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("admin_id"):
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        ip = request.headers.get("X-Real-IP") or request.remote_addr or "?"
        fails, locked_until = _failed.get(ip, [0, 0])
        if locked_until > time.time():
            flash(f"Juda ko'p xato urinish. {int(locked_until - time.time()) // 60 + 1} daqiqadan so'ng urinib ko'ring.", "error")
            return render_template("login.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        with db.get_db() as conn:
            admin = conn.execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()

        if admin and check_password_hash(admin["password_hash"], password):
            _failed.pop(ip, None)
            session.clear()
            session.permanent = True
            session["admin_id"] = admin["id"]
            session["admin_name"] = admin["username"]
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard"))

        fails += 1
        _failed[ip] = [fails, time.time() + LOCK_SECONDS if fails >= MAX_FAILS else 0]
        flash("Login yoki parol noto'g'ri", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------- Bosh sahifa ----------------

@app.route("/")
@login_required
def dashboard():
    with db.get_db() as conn:
        top = conn.execute("SELECT * FROM movies ORDER BY views DESC, id DESC LIMIT 5").fetchall()
        latest_users = conn.execute("SELECT * FROM users ORDER BY joined_at DESC LIMIT 6").fetchall()
        recent_bc = conn.execute("SELECT * FROM broadcasts WHERE is_test=0 ORDER BY id DESC LIMIT 4").fetchall()
        rows = conn.execute(
            "SELECT date(joined_at) d, COUNT(*) c FROM users WHERE joined_at >= date('now','-13 days') GROUP BY d"
        ).fetchall()
    counts = {r["d"]: r["c"] for r in rows}
    today = datetime.now(timezone.utc).date()
    chart = []
    for i in range(13, -1, -1):
        d = today - timedelta(days=i)
        chart.append({"label": d.strftime("%d.%m"), "value": counts.get(d.isoformat(), 0)})
    peak = max([c["value"] for c in chart] + [1])
    return render_template("dashboard.html", s=db.stats(), top=top, latest_users=latest_users,
                           recent_bc=recent_bc, chart=chart, peak=peak)


# ---------------- Kinolar ----------------

@app.route("/api/new-code")
@login_required
def api_new_code():
    return jsonify(code=db.generate_code())


@app.route("/movies")
@login_required
def movies():
    q = request.args.get("q", "").strip()
    page = max(request.args.get("page", 1, type=int), 1)
    where, params = "", []
    if q:
        where = "WHERE code = ? OR title LIKE ?"
        params = [q, f"%{q}%"]
    with db.get_db() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM movies {where}", params).fetchone()[0]
        rows = conn.execute(f"SELECT * FROM movies {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                            params + [PER_PAGE, (page - 1) * PER_PAGE]).fetchall()
    pages = max((total + PER_PAGE - 1) // PER_PAGE, 1)
    return render_template("movies.html", movies=rows, q=q, page=page, pages=pages, total=total)


def read_movie_form(conn, movie_id=None):
    f = request.form
    data = {k: f.get(k, "").strip() for k in ("code", "title", "description", "post_link")}
    if not re.fullmatch(r"\d{5}", data["code"]):
        return data, "Kod 5 xonali raqam bo'lishi kerak"
    if conn.execute("SELECT 1 FROM movies WHERE code=? AND id IS NOT ?", (data["code"], movie_id)).fetchone():
        return data, f"{data['code']} kodi band. 🎲 tugmasi bilan yangisini oling"
    if not data["title"]:
        return data, "Kino nomini kiriting"
    if not data["post_link"]:
        return data, "Kanaldagi post linkini kiriting"

    old = conn.execute("SELECT * FROM movies WHERE id=?", (movie_id,)).fetchone() if movie_id else None
    if old and old["post_link"] == data["post_link"]:
        data["from_chat_id"], data["message_id"] = old["from_chat_id"], old["message_id"]
    else:
        chat_id, msg_id, err = verify_post(data["post_link"])
        if err:
            return data, err
        data["from_chat_id"], data["message_id"] = chat_id, msg_id
    return data, None


@app.route("/movies/add", methods=["GET", "POST"])
@login_required
def movie_add():
    with db.get_db() as conn:
        if request.method == "POST":
            data, err = read_movie_form(conn)
            if not err:
                conn.execute(
                    "INSERT INTO movies (code, title, description, post_link, from_chat_id, message_id) "
                    "VALUES (?,?,?,?,?,?)",
                    (data["code"], data["title"], data["description"], data["post_link"],
                     data["from_chat_id"], data["message_id"]),
                )
                flash(f"«{data['title']}» qo'shildi. Kodi: {data['code']}", "success")
                return redirect(url_for("movie_add") if request.form.get("again") else url_for("movies"))
            flash(err, "error")
            movie = data
        else:
            movie = {"code": db.generate_code(conn)}
    return render_template("movie_form.html", movie=movie, is_edit=False)


@app.route("/movies/<int:movie_id>/edit", methods=["GET", "POST"])
@login_required
def movie_edit(movie_id):
    with db.get_db() as conn:
        movie = conn.execute("SELECT * FROM movies WHERE id=?", (movie_id,)).fetchone()
        if not movie:
            abort(404)
        if request.method == "POST":
            data, err = read_movie_form(conn, movie_id)
            if not err:
                conn.execute(
                    "UPDATE movies SET code=?, title=?, description=?, post_link=?, from_chat_id=?, message_id=? "
                    "WHERE id=?",
                    (data["code"], data["title"], data["description"], data["post_link"],
                     data["from_chat_id"], data["message_id"], movie_id),
                )
                flash("O'zgarishlar saqlandi", "success")
                return redirect(url_for("movies"))
            flash(err, "error")
            movie = {**dict(movie), **data}
    return render_template("movie_form.html", movie=movie, is_edit=True)


@app.route("/movies/<int:movie_id>/delete", methods=["POST"])
@login_required
def movie_delete(movie_id):
    with db.get_db() as conn:
        conn.execute("DELETE FROM movies WHERE id=?", (movie_id,))
    flash("Kino o'chirildi", "success")
    return redirect(request.referrer or url_for("movies"))


# ---------------- Reklama / xabar yuborish ----------------

def read_buttons(raw: str):
    rows = db.parse_buttons(raw)
    for row in rows:
        if len(row) > 8:
            return None, "Bir qatorda 8 tadan ko'p tugma bo'lmaydi"
        for b in row:
            b["text"], b["url"] = str(b["text"]).strip()[:64], str(b["url"]).strip()
            if not b["url"].startswith(("http://", "https://", "tg://")):
                return None, f"«{b['text']}» tugmasining havolasi https:// bilan boshlanishi kerak"
    return rows, None


def save_media(file):
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    media_type = "photo" if ext in PHOTO_EXT else "video" if ext in VIDEO_EXT else "document"
    if request.form.get("as_document"):
        media_type = "document"
    name = f"{uuid.uuid4().hex}.{ext or 'bin'}"
    file.save(MEDIA_DIR / name)
    return media_type, str(MEDIA_DIR / name)


@app.route("/broadcasts")
@login_required
def broadcasts():
    with db.get_db() as conn:
        rows = conn.execute("SELECT * FROM broadcasts ORDER BY id DESC LIMIT 100").fetchall()
    return render_template("broadcasts.html", items=rows)


@app.route("/broadcasts/new", methods=["GET", "POST"])
@login_required
def broadcast_new():
    form = {"mode": "compose", "text": "", "post_link": "", "buttons": "[]", "skip_premium": True}
    if request.method == "POST":
        f = request.form
        form = {"mode": f.get("mode", "compose"), "text": f.get("text", "").strip(),
                "post_link": f.get("post_link", "").strip(), "buttons": f.get("buttons", "[]"),
                "skip_premium": bool(f.get("skip_premium"))}
        is_test = f.get("action") == "test"
        err = None
        buttons, err = read_buttons(form["buttons"])
        row = {"mode": form["mode"], "buttons": json.dumps(buttons or [], ensure_ascii=False), "is_test": int(is_test),
               "skip_premium": int(form["skip_premium"])}

        if is_test and not ADMIN_IDS:
            err = err or ".env faylida ADMIN_IDS ko'rsatilmagan — test xabar kimga borishini bilmayman"

        if not err and form["mode"] == "copy":
            chat_id, msg_id, err = verify_post(form["post_link"])
            row.update(from_chat_id=chat_id, message_id=msg_id)
        elif not err:
            file = request.files.get("media")
            has_file = bool(file and file.filename)
            reuse = f.get("reuse_media", type=int)
            if not form["text"] and not has_file and not reuse:
                err = "Xabar matnini yozing yoki rasm/video yuklang"
            elif problems := tghtml.check(form["text"]):
                err = "Matnda xato: " + "; ".join(problems)
            else:
                limit = 1024 if (has_file or reuse) else 4096
                if tghtml.visible_length(form["text"]) > limit:
                    err = f"Matn juda uzun: {'rasm/video bilan' if limit == 1024 else ''} {limit} belgigacha bo'lishi mumkin"
            if not err:
                row["text"] = form["text"]
                if has_file:
                    row["media_type"], row["media_path"] = save_media(file)
                elif reuse:
                    src = db.get_broadcast(reuse)
                    if src and src["media_path"]:
                        row.update(media_type=src["media_type"], media_path=src["media_path"],
                                   media_file_id=src["media_file_id"])

        if err:
            flash(err, "error")
        else:
            cols = ", ".join(row)
            with db.get_db() as conn:
                bid = conn.execute(f"INSERT INTO broadcasts ({cols}) VALUES ({', '.join('?' * len(row))})",
                                   tuple(row.values())).lastrowid
            flash("Test xabar navbatga qo'yildi — Telegram'ingizni tekshiring" if is_test
                  else "Xabar navbatga qo'yildi. Bot hozir yuborishni boshlaydi", "success")
            return redirect(url_for("broadcast_view", bid=bid))
    reuse = request.args.get("from", type=int)
    if reuse and request.method == "GET":
        src = db.get_broadcast(reuse)
        if src:
            form = {"mode": src["mode"], "text": src["text"] or "", "buttons": src["buttons"] or "[]",
                    "post_link": "", "reuse": src, "skip_premium": bool(src["skip_premium"]),
                    "reuse_media_name": Path(src["media_path"]).name if src["media_path"] else ""}
    return render_template("broadcast_form.html", form=form, audience=db.broadcast_audience(),
                           audience_np=db.broadcast_audience(skip_premium=True), admin_count=len(ADMIN_IDS))


@app.route("/broadcasts/<int:bid>")
@login_required
def broadcast_view(bid):
    b = db.get_broadcast(bid)
    if not b:
        abort(404)
    return render_template("broadcast_view.html", b=b, buttons=db.parse_buttons(b["buttons"]),
                           media_name=Path(b["media_path"]).name if b["media_path"] else None,
                           audience=db.broadcast_audience(bool(b["skip_premium"])))


@app.route("/broadcasts/<int:bid>/status")
@login_required
def broadcast_status(bid):
    b = db.get_broadcast(bid)
    if not b:
        abort(404)
    return jsonify({k: b[k] for k in ("status", "total", "sent", "failed", "error")})


@app.route("/broadcasts/<int:bid>/send-all", methods=["POST"])
@login_required
def broadcast_send_all(bid):
    """Test qilingan xabarni hammaga yuborish (nusxa yaratiladi)."""
    b = db.get_broadcast(bid)
    if not b:
        abort(404)
    cols = ("mode", "text", "media_type", "media_path", "media_file_id", "from_chat_id", "message_id", "buttons",
            "skip_premium")
    with db.get_db() as conn:
        new_id = conn.execute(f"INSERT INTO broadcasts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                              tuple(b[c] for c in cols)).lastrowid
    flash("Xabar barcha foydalanuvchilarga yuborish uchun navbatga qo'yildi", "success")
    return redirect(url_for("broadcast_view", bid=new_id))


@app.route("/broadcasts/<int:bid>/cancel", methods=["POST"])
@login_required
def broadcast_cancel(bid):
    with db.get_db() as conn:
        conn.execute("UPDATE broadcasts SET status='cancelled', finished_at=CURRENT_TIMESTAMP "
                     "WHERE id=? AND status IN ('pending','running')", (bid,))
    flash("Yuborish to'xtatildi", "success")
    return redirect(url_for("broadcast_view", bid=bid))


@app.route("/broadcasts/<int:bid>/delete", methods=["POST"])
@login_required
def broadcast_delete(bid):
    with db.get_db() as conn:
        b = conn.execute("SELECT * FROM broadcasts WHERE id=?", (bid,)).fetchone()
        if b and b["status"] in ("pending", "running"):
            flash("Avval yuborishni to'xtating", "error")
            return redirect(url_for("broadcast_view", bid=bid))
        conn.execute("DELETE FROM broadcasts WHERE id=?", (bid,))
        if b and b["media_path"]:
            still_used = conn.execute("SELECT 1 FROM broadcasts WHERE media_path=?", (b["media_path"],)).fetchone()
            if not still_used:
                Path(b["media_path"]).unlink(missing_ok=True)
    flash("Xabar o'chirildi", "success")
    return redirect(url_for("broadcasts"))


@app.route("/media/<path:name>")
@login_required
def media(name):
    return send_from_directory(MEDIA_DIR, name)


# ---------------- Majburiy obuna kanallari ----------------

@app.route("/channels")
@login_required
def channels():
    with db.get_db() as conn:
        rows = conn.execute(
            "SELECT c.*, "
            "(SELECT COUNT(*) FROM join_requests j WHERE j.chat_id=c.chat_id) AS req_total, "
            "(SELECT COUNT(*) FROM join_requests j WHERE j.chat_id=c.chat_id AND date(j.created_at)=date('now')) AS req_today "
            "FROM channels c ORDER BY c.id").fetchall()
    return render_template("channels.html", channels=rows, has_token=bool(BOT_TOKEN))


def create_join_link(chat_id: str, name: str):
    """Bot nomidan zayavkali taklif havolasi yaratadi. (havola, xato) qaytaradi."""
    r = tg("createChatInviteLink", chat_id=chat_id, name=name[:32], creates_join_request="true")
    if not r.get("ok"):
        return None, f"Havola yaratib bo'lmadi: {r.get('description')}. Botga «Foydalanuvchilarni taklif qilish» huquqini bering."
    return r["result"]["invite_link"], None


@app.route("/channels/add", methods=["POST"])
@login_required
def channel_add():
    chat_id = request.form.get("chat_id", "").strip()
    invite_link = request.form.get("invite_link", "").strip()
    title = request.form.get("title", "").strip()
    is_request = request.form.get("kind") == "request"

    if chat_id.startswith(("https://t.me/", "t.me/")) and "+" not in chat_id and "joinchat" not in chat_id:
        chat_id = "@" + chat_id.split("t.me/", 1)[1].strip("/")
    if not chat_id:
        flash("Kanal ID yoki @username kiriting", "error")
        return redirect(url_for("channels"))
    if is_request and not BOT_TOKEN:
        flash("Zayavkali kanal uchun .env da BOT_TOKEN bo'lishi kerak", "error")
        return redirect(url_for("channels"))

    if BOT_TOKEN:
        chat = tg("getChat", chat_id=chat_id)
        if not chat.get("ok"):
            flash(f"Kanal topilmadi: {chat.get('description')}. Botni kanalga admin qilib qo'shing.", "error")
            return redirect(url_for("channels"))
        info = chat["result"]
        member = tg("getChatMember", chat_id=info["id"], user_id=bot_info().get("id", 0)).get("result", {})
        if member.get("status") != "administrator":
            flash("Bot bu kanalda admin emas. Avval botni kanalga admin qiling.", "error")
            return redirect(url_for("channels"))
        if is_request and not member.get("can_invite_users"):
            flash("Botda «Foydalanuvchilarni taklif qilish» (Invite users via link) huquqi yo'q. "
                  "Kanal sozlamalarida botga shu huquqni bering.", "error")
            return redirect(url_for("channels"))
        chat_id = str(info["id"])
        title = title or info.get("title", chat_id)
        if is_request:
            invite_link, err = create_join_link(chat_id, "Kino bot")
            if err:
                flash(err, "error")
                return redirect(url_for("channels"))
        elif not invite_link:
            invite_link = f"https://t.me/{info['username']}" if info.get("username") else info.get("invite_link", "")
    elif chat_id.startswith("@"):
        invite_link = invite_link or f"https://t.me/{chat_id[1:]}"
        title = title or chat_id

    if not title or not invite_link:
        flash("Kanal nomi va havolasi kerak (yopiq kanal uchun taklif havolasini kiriting)", "error")
        return redirect(url_for("channels"))

    with db.get_db() as conn:
        if conn.execute("SELECT 1 FROM channels WHERE chat_id=?", (chat_id,)).fetchone():
            flash("Bu kanal allaqachon qo'shilgan", "error")
        else:
            cid = conn.execute("INSERT INTO channels (chat_id, title, invite_link, join_request) VALUES (?,?,?,?)",
                               (chat_id, title, invite_link, int(is_request))).lastrowid
            if is_request:
                conn.execute("INSERT INTO channel_links (channel_id, invite_link, name) VALUES (?,?,?)",
                             (cid, invite_link, "Asosiy"))
            flash(f"«{title}» kanali qo'shildi" + (" — bot zayavkali havola yaratdi" if is_request else ""), "success")
    return redirect(url_for("channels"))


@app.route("/channels/<int:cid>")
@login_required
def channel_stats(cid):
    with db.get_db() as conn:
        ch = conn.execute("SELECT * FROM channels WHERE id=?", (cid,)).fetchone()
        if not ch:
            abort(404)
        links = conn.execute(
            "SELECT l.*, COUNT(j.id) AS total, "
            "COALESCE(SUM(date(j.created_at)=date('now')),0) AS today, "
            "COALESCE(SUM(j.created_at >= datetime('now','-7 days')),0) AS week "
            "FROM channel_links l LEFT JOIN join_requests j ON j.link_id=l.id "
            "WHERE l.channel_id=? GROUP BY l.id ORDER BY l.is_current DESC, l.id DESC", (cid,)).fetchall()
        one = lambda q: conn.execute(q, (ch["chat_id"],)).fetchone()[0]
        totals = {
            "all": one("SELECT COUNT(*) FROM join_requests WHERE chat_id=?"),
            "bot": one("SELECT COUNT(*) FROM join_requests WHERE chat_id=? AND link_id IS NOT NULL"),
            "today": one("SELECT COUNT(*) FROM join_requests WHERE chat_id=? AND date(created_at)=date('now')"),
            "week": one("SELECT COUNT(*) FROM join_requests WHERE chat_id=? AND created_at >= datetime('now','-7 days')"),
        }
        rows = conn.execute("SELECT date(created_at) d, COUNT(*) c FROM join_requests WHERE chat_id=? "
                            "AND created_at >= date('now','-13 days') GROUP BY d", (ch["chat_id"],)).fetchall()
    counts = {r["d"]: r["c"] for r in rows}
    today = datetime.now(timezone.utc).date()
    chart = [{"label": (today - timedelta(days=i)).strftime("%d.%m"),
              "value": counts.get((today - timedelta(days=i)).isoformat(), 0)} for i in range(13, -1, -1)]
    return render_template("channel_stats.html", ch=ch, links=links, totals=totals, chart=chart,
                           peak=max([c["value"] for c in chart] + [1]))


@app.route("/channels/<int:cid>/links", methods=["POST"])
@login_required
def channel_link_new(cid):
    with db.get_db() as conn:
        ch = conn.execute("SELECT * FROM channels WHERE id=?", (cid,)).fetchone()
    if not ch or not ch["join_request"]:
        abort(404)
    name = request.form.get("name", "").strip() or f"Havola {datetime.now():%d.%m %H:%M}"
    link, err = create_join_link(ch["chat_id"], name)
    if err:
        flash(err, "error")
        return redirect(url_for("channel_stats", cid=cid))
    make_current = bool(request.form.get("current"))
    with db.get_db() as conn:
        if make_current:
            conn.execute("UPDATE channel_links SET is_current=0 WHERE channel_id=?", (cid,))
            conn.execute("UPDATE channels SET invite_link=? WHERE id=?", (link, cid))
        conn.execute("INSERT INTO channel_links (channel_id, invite_link, name, is_current) VALUES (?,?,?,?)",
                     (cid, link, name, int(make_current)))
    flash(f"«{name}» havolasi yaratildi" + (" va botda ishlatilmoqda" if make_current else ""), "success")
    return redirect(url_for("channel_stats", cid=cid))


@app.route("/channels/<int:cid>/links/<int:lid>/<action>", methods=["POST"])
@login_required
def channel_link_action(cid, lid, action):
    with db.get_db() as conn:
        link = conn.execute("SELECT * FROM channel_links WHERE id=? AND channel_id=?", (lid, cid)).fetchone()
        ch = conn.execute("SELECT * FROM channels WHERE id=?", (cid,)).fetchone()
        if not link or not ch:
            abort(404)
        if action == "current":
            if link["revoked"]:
                flash("Bekor qilingan havolani ishlatib bo'lmaydi", "error")
            else:
                conn.execute("UPDATE channel_links SET is_current=(id=?) WHERE channel_id=?", (lid, cid))
                conn.execute("UPDATE channels SET invite_link=? WHERE id=?", (link["invite_link"], cid))
                flash(f"Endi botda «{link['name']}» havolasi beriladi", "success")
        elif action == "revoke":
            if link["is_current"]:
                flash("Botda ishlatilayotgan havolani bekor qilib bo'lmaydi — avval boshqasini joriy qiling", "error")
            else:
                r = tg("revokeChatInviteLink", chat_id=ch["chat_id"], invite_link=link["invite_link"])
                if r.get("ok") or "INVITE_HASH_EXPIRED" in str(r.get("description", "")):
                    conn.execute("UPDATE channel_links SET revoked=1, revoked_at=CURRENT_TIMESTAMP WHERE id=?", (lid,))
                    flash("Havola bekor qilindi (statistikasi saqlanib qoladi)", "success")
                else:
                    flash(f"Bekor qilib bo'lmadi: {r.get('description')}", "error")
        else:
            abort(404)
    return redirect(url_for("channel_stats", cid=cid))

@app.route("/channels/<int:cid>/toggle", methods=["POST"])
@login_required
def channel_toggle(cid):
    with db.get_db() as conn:
        conn.execute("UPDATE channels SET is_active = 1 - is_active WHERE id=?", (cid,))
    return redirect(url_for("channels"))


@app.route("/channels/<int:cid>/edit", methods=["POST"])
@login_required
def channel_edit(cid):
    title = request.form.get("title", "").strip()
    link = request.form.get("invite_link", "").strip()
    with db.get_db() as conn:
        ch = conn.execute("SELECT * FROM channels WHERE id=?", (cid,)).fetchone()
    if ch and ch["join_request"]:
        link = ch["invite_link"]  # zayavkali kanal havolasi statistika sahifasida boshqariladi
    if title and link:
        with db.get_db() as conn:
            conn.execute("UPDATE channels SET title=?, invite_link=? WHERE id=?", (title, link, cid))
        flash("Kanal yangilandi", "success")
    else:
        flash("Nom va havola bo'sh bo'lmasin", "error")
    return redirect(url_for("channels"))


@app.route("/channels/<int:cid>/delete", methods=["POST"])
@login_required
def channel_delete(cid):
    with db.get_db() as conn:
        conn.execute("DELETE FROM channels WHERE id=?", (cid,))
        conn.execute("DELETE FROM channel_links WHERE channel_id=?", (cid,))
    flash("Kanal o'chirildi", "success")
    return redirect(url_for("channels"))


# ---------------- Sozlamalar ----------------

@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    with db.get_db() as conn:
        if request.method == "POST":
            action = request.form.get("action")
            if action == "bot":
                welcome = request.form.get("welcome_text", "").strip()
                if not welcome:
                    flash("Start xabari bo'sh bo'lmasin", "error")
                elif problems := tghtml.check(welcome):
                    flash("Start xabarida xato: " + "; ".join(problems), "error")
                else:
                    db.set_setting("welcome_text", welcome)
                    db.set_setting("protect_content", "1" if request.form.get("protect_content") else "0")
                    flash("Bot sozlamalari saqlandi", "success")
            elif action == "password":
                me = conn.execute("SELECT * FROM admins WHERE id=?", (session["admin_id"],)).fetchone()
                old, new, new2 = (request.form.get(k, "") for k in ("old", "new", "new2"))
                if not check_password_hash(me["password_hash"], old):
                    flash("Joriy parol noto'g'ri", "error")
                elif len(new) < 6:
                    flash("Yangi parol kamida 6 belgidan iborat bo'lsin", "error")
                elif new != new2:
                    flash("Yangi parollar mos kelmadi", "error")
                else:
                    conn.execute("UPDATE admins SET password_hash=? WHERE id=?",
                                 (generate_password_hash(new), me["id"]))
                    flash("Parol o'zgartirildi", "success")
            elif action == "add_admin":
                username = request.form.get("username", "").strip()
                password = request.form.get("password", "")
                if not username or len(password) < 6:
                    flash("Login kiriting, parol kamida 6 belgi bo'lsin", "error")
                elif conn.execute("SELECT 1 FROM admins WHERE username=?", (username,)).fetchone():
                    flash("Bu login band", "error")
                else:
                    conn.execute("INSERT INTO admins (username, password_hash) VALUES (?,?)",
                                 (username, generate_password_hash(password)))
                    flash(f"«{username}» admin qo'shildi", "success")
            elif action == "delete_admin":
                aid = request.form.get("admin_id", type=int)
                if aid == session["admin_id"]:
                    flash("O'zingizni o'chira olmaysiz", "error")
                else:
                    conn.execute("DELETE FROM admins WHERE id=?", (aid,))
                    flash("Admin o'chirildi", "success")
            return redirect(url_for("settings"))
        admins = conn.execute("SELECT id, username FROM admins ORDER BY id").fetchall()
    return render_template("settings.html", admins=admins, welcome=db.get_setting("welcome_text"),
                           protect=db.get_setting("protect_content") == "1")


# ---------------- Premium (Telegram Stars) ----------------

def _int(name: str, lo: int, hi: int):
    v = request.form.get(name, type=int)
    return v if v is not None and lo <= v <= hi else None


@app.route("/premium")
@login_required
def premium():
    q = request.args.get("q", "").strip()
    with db.get_db() as conn:
        tariffs = conn.execute(
            "SELECT t.*, (SELECT COUNT(*) FROM payments p WHERE p.tariff_id=t.id AND p.status='paid' "
            "AND p.source='stars') AS sold FROM tariffs t ORDER BY sort, days").fetchall()
        where, params = "WHERE premium_until > datetime('now')", []
        if q:
            where += " AND (CAST(id AS TEXT)=? OR username LIKE ? OR full_name LIKE ?)"
            params = [q.lstrip("@"), f"%{q.lstrip('@')}%", f"%{q}%"]
        users = conn.execute(f"SELECT * FROM users {where} ORDER BY premium_until LIMIT 100", params).fetchall()
        payments = conn.execute(
            "SELECT p.*, u.full_name, u.username FROM payments p LEFT JOIN users u ON u.id=p.user_id "
            "ORDER BY p.id DESC LIMIT 50").fetchall()
        month = conn.execute("SELECT COALESCE(SUM(stars),0) FROM payments WHERE source='stars' AND status='paid' "
                             "AND created_at >= datetime('now','-30 days')").fetchone()[0]
    balance = None
    if BOT_TOKEN:
        r = tg("getMyStarBalance")
        if r.get("ok"):
            balance = r["result"].get("amount")
    return render_template("premium.html", tariffs=tariffs, users=users, payments=payments, q=q, s=db.stats(),
                           month=month, balance=balance,
                           texts={k: db.get_setting(k) for k in ("premium_text", "terms_text", "paysupport_text")})


@app.route("/premium/tariffs", methods=["POST"])
@login_required
def tariff_save():
    tid = request.form.get("id", type=int)
    name = request.form.get("name", "").strip()[:32]
    days, stars, sort = _int("days", 1, 3650), _int("stars", 1, 100000), request.form.get("sort", 0, type=int)
    desc = request.form.get("description", "").strip()[:255]
    if not name or not days or not stars:
        flash("Nom, muddat (1–3650 kun) va narx (1–100000 ⭐) to'g'ri kiritilsin", "error")
        return redirect(url_for("premium"))
    with db.get_db() as conn:
        if tid:
            conn.execute("UPDATE tariffs SET name=?, days=?, stars=?, description=?, sort=? WHERE id=?",
                         (name, days, stars, desc, sort, tid))
            flash(f"«{name}» tarifi saqlandi", "success")
        else:
            conn.execute("INSERT INTO tariffs (name, days, stars, description, sort) VALUES (?,?,?,?,?)",
                         (name, days, stars, desc, sort))
            flash(f"«{name}» tarifi qo'shildi", "success")
    return redirect(url_for("premium"))


@app.route("/premium/tariffs/<int:tid>/<action>", methods=["POST"])
@login_required
def tariff_action(tid, action):
    with db.get_db() as conn:
        if action == "toggle":
            conn.execute("UPDATE tariffs SET is_active = 1 - is_active WHERE id=?", (tid,))
        elif action == "delete":
            conn.execute("DELETE FROM tariffs WHERE id=?", (tid,))  # to'lovlar tarixida nomi saqlanib qoladi
            flash("Tarif o'chirildi", "success")
        else:
            abort(404)
    return redirect(url_for("premium"))


@app.route("/premium/grant", methods=["POST"])
@login_required
def premium_grant():
    uid = request.form.get("user_id", "").strip()
    days = _int("days", 1, 3650)
    if not uid.isdigit() or not days:
        flash("Foydalanuvchi ID va kunlar sonini to'g'ri kiriting", "error")
        return redirect(url_for("premium"))
    until = db.add_premium(int(uid), days, source="admin", note=f"{session.get('admin_name')} tomonidan berildi")
    if BOT_TOKEN:
        tg("sendMessage", chat_id=uid, parse_mode="HTML",
           text=f"🎁 Sizga <b>{days} kunlik premium</b> berildi!\nAmal qilish muddati: {fmt_dt(until)} gacha.")
    flash(f"{uid} ga {days} kunlik premium berildi ({fmt_dt(until)} gacha)", "success")
    return redirect(url_for("premium"))


@app.route("/premium/users/<int:uid>/revoke", methods=["POST"])
@login_required
def premium_revoke(uid):
    db.revoke_premium(uid)
    flash("Premium bekor qilindi", "success")
    return redirect(request.referrer or url_for("premium"))


@app.route("/premium/payments/<int:pid>/refund", methods=["POST"])
@login_required
def payment_refund(pid):
    with db.get_db() as conn:
        p = conn.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
    if not p or p["status"] != "paid":
        flash("To'lov topilmadi yoki allaqachon qaytarilgan", "error")
    elif p["source"] != "stars":
        db.mark_refunded(pid)
        flash("Qo'lda berilgan premium bekor qilindi", "success")
    else:
        r = tg("refundStarPayment", user_id=p["user_id"], telegram_payment_charge_id=p["charge_id"])
        if r.get("ok"):
            db.mark_refunded(pid)
            flash(f"{p['stars']} ⭐ foydalanuvchiga qaytarildi, premium muddati qisqartirildi", "success")
        else:
            flash(f"Qaytarib bo'lmadi: {r.get('description')}", "error")
    return redirect(url_for("premium"))


@app.route("/premium/texts", methods=["POST"])
@login_required
def premium_texts():
    for key in ("premium_text", "terms_text", "paysupport_text"):
        val = request.form.get(key, "").strip()
        if not val:
            flash("Matnlar bo'sh bo'lmasin", "error")
            return redirect(url_for("premium"))
        if problems := tghtml.check(val):
            flash("Matnda xato: " + "; ".join(problems), "error")
            return redirect(url_for("premium"))
    for key in ("premium_text", "terms_text", "paysupport_text"):
        db.set_setting(key, request.form[key].strip())
    flash("Matnlar saqlandi", "success")
    return redirect(url_for("premium"))


# ---------------- Tizim: kodni yangilash ----------------

@app.route("/system")
@login_required
def system():
    return render_template(
        "system.html", ver=updater.current_version(), status=updater.read_status(),
        sup=updater.supervisor_info(), is_git=updater.is_git_repo(), history=list(reversed(updater.history()))[:10],
        backups=updater.list_backups(), rollback=updater.can_rollback(), now=time.time(),
    )


@app.route("/system/check")
@login_required
def system_check():
    try:
        updater.fetch()
        return jsonify(ok=True, commits=updater.pending_commits(), remote_version=updater.remote_version())
    except updater.UpdateError as e:
        hint = ""
        if "Authentication" in str(e) or "could not read" in str(e) or "Permission denied" in str(e):
            hint = " Serverda GitHub'ga kirish sozlanmagan (deploy key yoki token kerak — README'ga qarang)."
        return jsonify(ok=False, error=str(e)[:500] + hint)


@app.route("/system/status")
@login_required
def system_status():
    return jsonify(updater.read_status())


@app.route("/system/<action>", methods=["POST"])
@login_required
def system_action(action):
    if action not in ("update", "rollback"):
        abort(404)
    try:
        updater.request(action, session.get("admin_name", "?"))
        flash("Yangilash boshlandi. Jarayonni shu sahifada kuzating" if action == "update"
              else "Oldingi versiyaga qaytish boshlandi", "success")
    except updater.UpdateError as e:
        flash(str(e), "error")
    return redirect(url_for("system"))


@app.route("/system/backups/<name>")
@login_required
def system_backup(name):
    return send_from_directory(updater.BACKUPS, name, as_attachment=True)


bootstrap()

if __name__ == "__main__":
    app.run(host=PANEL_HOST, port=PANEL_PORT, debug=False)
