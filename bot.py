"""Botlarni ishga tushirish.

  python bot.py --bot 2     # bitta bot (run.py har bir bot uchun shunday alohida jarayon ochadi)
  python bot.py             # paneldagi barcha faol botlar (har biri alohida jarayonda)

Har bir bot o'z bazasi bilan ishlaydi (registry.bot_db_path), ma'lumotlar aralashmaydi.
"""
import argparse
import asyncio
import logging
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import database as db  # noqa: E402
import registry  # noqa: E402

log = logging.getLogger("bot")


def load_type(bot_type: str):
    if bot_type == "kino":
        from bots import kino
        return kino
    if bot_type == "stars":
        from bots import stars
        return stars
    if bot_type == "p2p":
        from bots import p2p
        return p2p
    raise SystemExit(f"Noma'lum bot turi: {bot_type}")


async def run_bot(bot_id: int) -> None:
    from aiogram import Bot, Dispatcher
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode

    from bots import common

    registry.init()
    row = registry.get_bot(bot_id)
    if not row:
        raise SystemExit(f"Bot #{bot_id} topilmadi")
    if not row["token"]:
        raise SystemExit(f"Bot #{bot_id} uchun token kiritilmagan")

    db_path = registry.bot_db_path(row)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    registry.bot_media_dir(row).mkdir(parents=True, exist_ok=True)
    db.set_path(db_path)
    db.init_db()

    module = load_type(row["type"])
    router, workers = module.setup()

    bot = Bot(row["token"], default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    me = await bot.get_me()
    common.BOT_USERNAME = me.username or ""
    if row["username"] != me.username or row["tg_id"] != me.id:
        registry.set_identity(bot_id, me.id, me.username or "")

    dp = Dispatcher()
    dp.include_router(router)
    dp.include_router(common.router)
    tasks = [asyncio.create_task(common.broadcast_worker(bot))] + [asyncio.create_task(w(bot)) for w in workers]
    try:
        await bot.set_my_commands(module.COMMANDS)
    except Exception as e:
        log.warning("Buyruqlar menyusini o'rnatib bo'lmadi: %s", e)
    log.info("Bot #%s ishga tushdi: @%s (%s)", bot_id, common.BOT_USERNAME, row["type"])
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        await bot.session.close()


def run_all() -> None:
    """Barcha faol botlarni alohida jarayonlarda ishga tushiradi (run.py'siz ishlatish uchun)."""
    registry.init()
    procs: dict[int, subprocess.Popen] = {}
    stop = False

    def _stop(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    while not stop:
        active = {b["id"] for b in registry.list_bots(active_only=True) if b["token"]}
        for bid in active - procs.keys():
            procs[bid] = subprocess.Popen([sys.executable, str(ROOT / "bot.py"), "--bot", str(bid)], cwd=ROOT)
        for bid, p in list(procs.items()):
            if bid not in active or p.poll() is not None:
                if p.poll() is None:
                    p.terminate()
                    p.wait(25)
                procs.pop(bid)
        time.sleep(5)
    for p in procs.values():
        p.terminate()
    for p in procs.values():
        try:
            p.wait(25)
        except subprocess.TimeoutExpired:
            p.kill()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bot", type=int, help="Bot ID (panel → Botlar)")
    args = ap.parse_args()
    fmt = f"%(asctime)s %(levelname)s [bot {args.bot or '*'}] %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, format=fmt)
    if args.bot:
        asyncio.run(run_bot(args.bot))
    else:
        run_all()
