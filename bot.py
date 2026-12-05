"""Telegram kino bot (aiogram 3) + reklama yuboruvchi.

Ishga tushirish:  python bot.py
"""
import asyncio
import html
import logging
import sys
from datetime import datetime, timezone

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

import database as db
from config import ADMIN_IDS, BOT_TOKEN, BROADCAST_RATE

log = logging.getLogger("kino-bot")
router = Router()
BOT_USERNAME = ""

SUBS_TEXT = (
    "❗ Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling.\n\n"
    "Obuna bo'lgach <b>✅ Tekshirish</b> tugmasini bosing."
)
OK_STATUSES = {"creator", "administrator", "member"}


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def chat_ref(chat_id: str):
    return int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id


def welcome_text(first_name: str | None) -> str:
    return db.get_setting("welcome_text").replace("{name}", html.escape(first_name or ""))


# ---------------- Majburiy obuna ----------------

async def get_unsubscribed(bot: Bot, user_id: int) -> list:
    """Foydalanuvchi obuna bo'lmagan faol kanallar ro'yxati."""
    if user_id in ADMIN_IDS:
        return []
    missing = []
    for ch in db.get_active_channels():
        try:
            member = await bot.get_chat_member(chat_ref(ch["chat_id"]), user_id)
        except Exception as e:  # bot kanalda admin bo'lmasa — foydalanuvchini to'smaymiz
            log.warning("Kanal %s ni tekshirib bo'lmadi: %s", ch["chat_id"], e)
            continue
        status = getattr(member.status, "value", member.status)
        if status in OK_STATUSES:
            continue
        if status == "restricted" and getattr(member, "is_member", False):
            continue
        missing.append(ch)
    return missing


def subs_keyboard(channels: list, code: str = "") -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"➕ {ch['title']}", url=ch["invite_link"])] for ch in channels]
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data=f"check:{code}"[:64])])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------------- Kino yuborish (kanal postidan nusxa) ----------------

async def send_movie(bot: Bot, chat_id: int, movie) -> None:
    caption = f"🎬 <b>{html.escape(movie['title'])}</b>"
    if movie["description"]:
        caption += f"\n\n{html.escape(movie['description'][:700])}"
    caption += f"\n\n🔢 Kod: <code>{html.escape(movie['code'])}</code>"
    if BOT_USERNAME:
        caption += f"\n🤖 @{BOT_USERNAME}"

    markup = None
    if BOT_USERNAME:
        share = f"https://t.me/share/url?url=https://t.me/{BOT_USERNAME}?start={movie['code']}"
        markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📤 Do'stlarga ulashish", url=share)]])

    protect = db.get_setting("protect_content") == "1"
    src, mid = chat_ref(movie["from_chat_id"]), movie["message_id"]
    try:
        await bot.copy_message(chat_id, src, mid, caption=caption, reply_markup=markup, protect_content=protect)
    except TelegramBadRequest as e:
        if "not found" in str(e).lower():
            raise
        # post matnli bo'lsa (caption qo'yib bo'lmaydi) — asl ko'rinishda yuboramiz
        await bot.copy_message(chat_id, src, mid, reply_markup=markup, protect_content=protect)
    db.increment_views(movie["id"])


async def handle_code(bot: Bot, chat_id: int, user_id: int, code: str) -> None:
    missing = await get_unsubscribed(bot, user_id)
    if missing:
        await bot.send_message(chat_id, SUBS_TEXT, reply_markup=subs_keyboard(missing, code))
        return
    movie = db.get_movie_by_code(code)
    if not movie:
        await bot.send_message(chat_id, "❌ Bu kod bo'yicha kino topilmadi. Kodni tekshirib qayta yuboring.")
        return
    try:
        await send_movie(bot, chat_id, movie)
    except TelegramBadRequest as e:
        log.error("Kino %s yuborilmadi: %s", movie["code"], e)
        await bot.send_message(chat_id, "⚠️ Kinoni yuborishda xatolik. Iltimos, keyinroq urinib ko'ring.")


# ---------------- Handlerlar ----------------

@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, bot: Bot):
    u = message.from_user
    db.add_user(u.id, u.full_name, u.username)

    # t.me/bot?start=12345 havolasi orqali kelsa — darhol kinoni beramiz
    if command.args:
        await handle_code(bot, message.chat.id, u.id, command.args.strip())
        return

    missing = await get_unsubscribed(bot, u.id)
    if missing:
        await message.answer(SUBS_TEXT, reply_markup=subs_keyboard(missing))
    else:
        await message.answer(welcome_text(u.first_name))


@router.callback_query(F.data.startswith("check:"))
async def cb_check(cb: CallbackQuery, bot: Bot):
    code = cb.data.split(":", 1)[1]
    missing = await get_unsubscribed(bot, cb.from_user.id)
    if missing:
        await cb.answer("❗ Hali barcha kanallarga obuna bo'lmadingiz", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=subs_keyboard(missing, code))
        except TelegramBadRequest:
            pass
        return

    await cb.answer("✅ Rahmat! Obuna tasdiqlandi")
    try:
        await cb.message.delete()
    except TelegramBadRequest:
        pass
    if code:
        await handle_code(bot, cb.message.chat.id, cb.from_user.id, code)
    else:
        await bot.send_message(cb.message.chat.id, welcome_text(cb.from_user.first_name))


@router.message(Command("stat"), F.from_user.id.in_(ADMIN_IDS))
async def cmd_stat(message: Message):
    s = db.stats()
    await message.answer(
        f"📊 <b>Statistika</b>\n\n👥 Foydalanuvchilar: {s['users']} (faol {s['active']}, bugun +{s['today']})\n"
        f"🎬 Kinolar: {s['movies']}\n👁 Ko'rishlar: {s['views']}\n📢 Majburiy kanallar: {s['channels']}"
    )


@router.message(F.text & ~F.text.startswith("/"))
async def on_code(message: Message, bot: Bot):
    u = message.from_user
    db.add_user(u.id, u.full_name, u.username)
    code = message.text.strip()
    if not code.isdigit() or len(code) > 10:
        await message.answer("🔢 Iltimos, faqat kino kodini yuboring (masalan: <code>48213</code>).")
        return
    await handle_code(bot, message.chat.id, u.id, code)


# ---------------- Reklama / xabar yuborish (admin paneldan navbatga qo'yiladi) ----------------

class FatalBroadcastError(Exception):
    """Xabarning o'zida xato (noto'g'ri HTML, post topilmadi...) — yuborishni to'xtatamiz."""


def build_markup(rows: list[list[dict]]) -> InlineKeyboardMarkup | None:
    if not rows:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=b["text"], url=b["url"]) for b in row] for row in rows]
    )


async def send_broadcast_message(bot: Bot, b: dict, user_id: int, markup) -> None:
    if b["mode"] == "copy":
        await bot.copy_message(user_id, chat_ref(b["from_chat_id"]), b["message_id"], reply_markup=markup)
        return

    if not b["media_type"]:
        await bot.send_message(user_id, b["text"], reply_markup=markup)
        return

    media = b["media_file_id"] or FSInputFile(b["media_path"])
    caption = b["text"] or None
    if b["media_type"] == "photo":
        msg = await bot.send_photo(user_id, media, caption=caption, reply_markup=markup)
        file_id = msg.photo[-1].file_id
    elif b["media_type"] == "video":
        msg = await bot.send_video(user_id, media, caption=caption, reply_markup=markup, supports_streaming=True)
        file_id = msg.video.file_id
    else:
        msg = await bot.send_document(user_id, media, caption=caption, reply_markup=markup)
        file_id = msg.document.file_id

    if not b["media_file_id"]:  # faylni bir marta yuklaymiz, keyin file_id bilan yuboramiz
        b["media_file_id"] = file_id
        db.update_broadcast(b["id"], media_file_id=file_id)


async def deliver(bot: Bot, b: dict, user_id: int, markup) -> str:
    """'ok' | 'blocked' | 'failed' qaytaradi, xabar xato bo'lsa FatalBroadcastError."""
    for _ in range(3):
        try:
            await send_broadcast_message(bot, b, user_id, markup)
            return "ok"
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except TelegramForbiddenError:
            return "blocked"
        except TelegramBadRequest as e:
            err = str(e).lower()
            if "chat not found" in err or "deactivated" in err or "user not found" in err:
                return "blocked"
            raise FatalBroadcastError(str(e)) from e
        except TelegramNetworkError:
            await asyncio.sleep(3)
    return "failed"


async def run_broadcast(bot: Bot, row) -> None:
    b = dict(row)
    bid = b["id"]
    markup = build_markup(db.parse_buttons(b["buttons"]))

    if b["status"] == "pending":
        total = len(ADMIN_IDS) if b["is_test"] else db.stats()["active"]
        db.update_broadcast(bid, status="running", started_at=now(), total=total)
        log.info("Xabar #%s yuborilmoqda (%s ta)", bid, total)

    sent, failed, last_id = b["sent"], b["failed"], b["last_user_id"]
    delay = 1 / max(BROADCAST_RATE, 1)

    try:
        while True:
            ids = [i for i in ADMIN_IDS if i > last_id] if b["is_test"] else db.broadcast_user_ids(last_id)
            if b["is_test"]:
                ids.sort()
            if not ids:
                break
            for n, uid in enumerate(ids, 1):
                result = await deliver(bot, b, uid, markup)
                if result == "ok":
                    sent += 1
                else:
                    failed += 1
                    if result == "blocked" and not b["is_test"]:
                        db.mark_blocked(uid)
                last_id = uid
                if n % 20 == 0:
                    db.update_broadcast(bid, sent=sent, failed=failed, last_user_id=last_id)
                    if db.get_broadcast(bid)["status"] == "cancelled":
                        log.info("Xabar #%s bekor qilindi", bid)
                        return
                await asyncio.sleep(delay)
            db.update_broadcast(bid, sent=sent, failed=failed, last_user_id=last_id)
            if db.get_broadcast(bid)["status"] == "cancelled":
                return
        db.update_broadcast(bid, status="done", finished_at=now())
        log.info("Xabar #%s tugadi: %s yuborildi, %s xato", bid, sent, failed)
    except asyncio.CancelledError:
        # bot to'xtatilmoqda (masalan, yangilash) — joyini saqlaymiz, qayta ishga tushganda davom etadi
        db.update_broadcast(bid, sent=sent, failed=failed, last_user_id=last_id)
        log.info("Xabar #%s to'xtatildi, %s-foydalanuvchidan davom etadi", bid, last_id)
        raise
    except FatalBroadcastError as e:
        db.update_broadcast(bid, status="failed", error=str(e)[:500], sent=sent, failed=failed,
                            last_user_id=last_id, finished_at=now())
        log.error("Xabar #%s to'xtatildi: %s", bid, e)
    except Exception as e:
        db.update_broadcast(bid, status="failed", error=f"Kutilmagan xato: {e}"[:500], sent=sent,
                            failed=failed, last_user_id=last_id, finished_at=now())
        log.exception("Xabar #%s da xato", bid)


async def broadcast_worker(bot: Bot) -> None:
    while True:
        try:
            b = db.next_broadcast()
            if b:
                await run_broadcast(bot, b)
                continue
        except Exception:
            log.exception("Broadcast worker xatosi")
        await asyncio.sleep(3)


# ---------------- Ishga tushirish ----------------

async def main() -> None:
    global BOT_USERNAME
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not BOT_TOKEN:
        sys.exit("BOT_TOKEN .env faylida ko'rsatilmagan")

    db.init_db()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    me = await bot.get_me()
    BOT_USERNAME = me.username or ""

    dp = Dispatcher()
    dp.include_router(router)
    worker = asyncio.create_task(broadcast_worker(bot))
    log.info("Bot ishga tushdi: @%s", BOT_USERNAME)
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    finally:
        worker.cancel()
        try:
            await worker
        except (asyncio.CancelledError, Exception):
            pass
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
