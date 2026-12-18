"""Yangi versiyani o'rnatishdan oldingi avtomatik sinov.

updater.py uni yangi kod papkasida, barcha bazalarning NUSXALARI bilan ishga tushiradi.
Qo'lda ham ishlatsa bo'ladi:  DB_PATH=/tmp/t/legacy.db PANEL_DB=/tmp/t/panel.db BOTS_DIR=/tmp/t/bots python selftest.py
Har bir yangi funksiya qo'shilganda shu yerga sinov qo'shib boriladi.
"""
import compileall
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT), str(ROOT / "admin")]

if not os.getenv("KINO_SELFTEST") and not os.getenv("DB_PATH"):
    sys.exit("Haqiqiy bazani buzmaslik uchun DB_PATH ni vaqtinchalik faylga ko'rsating")

# 2.x yangilovchisi faqat DB_PATH beradi — platforma bazasi va botlar ham shu vaqtinchalik papkada bo'lsin
_work = Path(os.environ["DB_PATH"]).resolve().parent
os.environ.setdefault("PANEL_DB", str(_work / "panel.db"))
os.environ.setdefault("BOTS_DIR", str(_work / "bots"))
os.environ.setdefault("MEDIA_DIR", str(_work / "media"))
os.environ.setdefault("ADMIN_PASSWORD", "selftest-only")
os.environ.setdefault("SECRET_KEY", "selftest")


def check(name, fn):
    try:
        fn()
        print(f"  ✓ {name}")
    except BaseException as e:
        print(f"  ✗ {name}: {e!r}")
        raise SystemExit(1)


def t_compile():
    if not compileall.compile_dir(str(ROOT), quiet=1, workers=1,
                                  rx=re.compile(r"[/\\](venv|\.venv|\.git|backups|media|data)[/\\]")):
        raise RuntimeError("Sintaksis xatosi bor")


def t_db():
    import database
    import registry
    registry.init()  # 2.x dan ko'chish (nusxada)
    for b in registry.list_bots():
        path = registry.bot_db_path(b)
        path.parent.mkdir(parents=True, exist_ok=True)
        database.init_db(path)  # migratsiyalar har bir botning bazasi nusxasida
        token = database.use(path)
        try:
            database.stats()
            database.generate_code()
        finally:
            database.reset(token)


def _first_bot(bot_type):
    import registry
    return next((b for b in registry.list_bots() if b["type"] == bot_type), None)


def t_kino_features():
    import database
    import registry
    b = _first_bot("kino")
    if not b:
        return
    token = database.use(registry.bot_db_path(b))
    try:
        uid, chat = 999_000_000_001, "-100999000000"
        with database.get_db() as conn:
            conn.execute("DELETE FROM users WHERE id=?", (uid,))
            conn.execute("DELETE FROM payments WHERE user_id=?", (uid,))
            conn.execute("DELETE FROM join_requests WHERE user_id=?", (uid,))
        assert database.add_premium(uid, 3, source="admin") and database.is_premium(uid)
        database.add_join_request(uid, chat, None)
        assert database.has_join_request(uid, chat)
        database.broadcast_audience(skip_premium=True)
    finally:
        database.reset(token)


def t_stars_features():
    import database
    import registry
    import stars_db
    b = _first_bot("stars")
    if not b:
        return
    token = database.use(registry.bot_db_path(b))
    try:
        uid = 999_000_000_003
        database.add_user(uid, "selftest", None)
        stars_db.adjust_balance(uid, 1000, "admin", "selftest")
        oid = stars_db.create_order(uid, "selftest", 1, 1000)
        assert oid and stars_db.cancel_order(oid, "selftest") and stars_db.balance(uid) >= 1000
        stars_db.stats()
    finally:
        database.reset(token)


def t_p2p_features():
    import database
    import p2p_db
    import registry
    b = _first_bot("p2p")
    if not b:
        return
    token = database.use(registry.bot_db_path(b))
    try:
        uid = 999_000_000_004
        database.add_user(uid, "selftest", None)
        p2p_db.render("requisites", id=1, amount="1", card="", owner="", bank="", account="", minutes=1)
        p2p_db.expire_old()
        p2p_db.stats()
        p2p_db.cards_today()
    finally:
        database.reset(token)


def t_bot_import():
    import bot  # noqa: F401
    from bots import common, kino, p2p, stars  # noqa: F401  (aiogram o'rnatilgan va kod import bo'ladi)


def t_panel():
    import registry
    from app import app
    c = app.test_client()
    assert c.get("/login").status_code == 200, "/login ochilmadi"
    admin = registry.list_admins()[0]
    with c.session_transaction() as s:
        s["admin_id"], s["admin_name"] = admin["id"], admin["username"]
    pages = ["/bots", "/account"] + (["/admins", "/system"] if admin["is_super"] else [])
    for b in registry.bots_for_admin(admin):
        base = f"/b/{b['id']}"
        pages += [f"{base}/", f"{base}/broadcasts", f"{base}/broadcasts/new", f"{base}/channels", f"{base}/settings"]
        if b["type"] == "kino":
            pages += [f"{base}/movies", f"{base}/movies/add", f"{base}/premium"]
        elif b["type"] == "stars":
            pages += [f"{base}/orders", f"{base}/topups", f"{base}/customers", f"{base}/shop", f"{base}/growth"]
        elif b["type"] == "p2p":
            pages += [f"{base}/p2p/requests", f"{base}/p2p/cards", f"{base}/p2p/settings", f"{base}/p2p/texts"]
    for url in pages:
        code = c.get(url).status_code
        assert code == 200, f"{url} → HTTP {code}"


if __name__ == "__main__":
    print("Selftest:")
    check("Sintaksis", t_compile)
    check("Bazalar va migratsiyalar", t_db)
    check("Kino bot (premium, zayavka)", t_kino_features)
    check("Stars bot (balans, buyurtma)", t_stars_features)
    check("P2P bot (to'lovlar)", t_p2p_features)
    check("Bot kodi", t_bot_import)
    check("Admin panel sahifalari", t_panel)
    print("OK")
