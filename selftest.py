"""Yangi versiyani o'rnatishdan oldingi avtomatik sinov.

updater.py uni yangi kod papkasida, bazaning NUSXASI bilan ishga tushiradi.
Qo'lda ham ishlatsa bo'ladi:  DB_PATH=/tmp/test.db python selftest.py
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

os.environ["BOT_TOKEN"] = ""                      # sinovda Telegram'ga so'rov yubormaymiz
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
                                  rx=re.compile(r"[/\\](venv|\.venv|\.git|backups|media)[/\\]")):
        raise RuntimeError("Sintaksis xatosi bor")


def t_db():
    import database
    database.init_db()  # migratsiyalar bazaning nusxasida bajariladi
    database.stats()
    database.generate_code()


def t_premium():
    import database
    with database.get_db() as conn:
        uid = 999_000_000_001  # sinov foydalanuvchisi (faqat baza nusxasida)
        conn.execute("DELETE FROM users WHERE id=?", (uid,))
        conn.execute("DELETE FROM payments WHERE user_id=?", (uid,))
    assert database.add_premium(uid, 3, source="admin") and database.is_premium(uid)
    database.broadcast_audience(skip_premium=True)
    database.get_tariffs(active_only=False)


def t_join_requests():
    import database
    uid, chat = 999_000_000_002, "-100999000000"
    database.add_join_request(uid, chat, None)
    assert database.has_join_request(uid, chat)
    with database.get_db() as conn:
        conn.execute("DELETE FROM join_requests WHERE user_id=?", (uid,))


def t_bot_import():
    import bot  # noqa: F401  (aiogram o'rnatilgan va kod import bo'ladi)


def t_panel():
    from app import app
    import database
    c = app.test_client()
    assert c.get("/login").status_code == 200, "/login ochilmadi"
    with database.get_db() as conn:
        admin_id = conn.execute("SELECT id FROM admins LIMIT 1").fetchone()[0]
    with c.session_transaction() as s:
        s["admin_id"], s["admin_name"] = admin_id, "selftest"
    for url in ["/", "/movies", "/movies/add", "/broadcasts", "/broadcasts/new", "/channels", "/settings", "/system",
                "/premium"]:
        code = c.get(url).status_code
        assert code == 200, f"{url} → HTTP {code}"


if __name__ == "__main__":
    print("Selftest:")
    check("Sintaksis", t_compile)
    check("Baza va migratsiyalar", t_db)
    check("Premium", t_premium)
    check("Zayavkalar", t_join_requests)
    check("Bot kodi", t_bot_import)
    check("Admin panel sahifalari", t_panel)
    print("OK")
