"""Telegram kino bot (aiogram 3) + reklama yuboruvchi.

Ishga tushirish:  python bot.py
"""
import asyncio
import html
import logging
import sys
from datetime import datetime, timedelta, timezone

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
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    ChatJoinRequest,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

import database as db
from config import ADMIN_IDS, BOT_TOKEN, BROADCAST_RATE, TZ_OFFSET

log = logging.getLogger("kino-bot")
router = Router()
BOT_USERNAME = ""

SUBS_TEXT = (
    "❗ Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling.\n\n"
    "Obuna bo'lgach <b>✅ Tekshirish</b> tugmasini bosing."
)
OK_STATUSES = {"creator", "administrator", "member"}
MEMBER_CACHE_TTL = 300  # obuna bo'lganlik natijasi 5 daqiqa eslab qolinadi (Telegram'ga kamroq so'rov)
_member_cache: dict[tuple[str, int], float] = {}


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def chat_ref(chat_id: str):
    return int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id


def local_time(utc_str: str | None) -> str:
    """Bazadagi UTC vaqtni mahalliy ko'rinishga (dd.mm.YYYY HH:MM)."""
    if not utc_str:
        return "—"
    d = datetime.strptime(str(utc_str)[:19], "%Y-%m-%d %H:%M:%S") + timedelta(hours=TZ_OFFSET)
    return d.strftime("%d.%m.%Y %H:%M")


def welcome_text(first_name: str | None) -> str:
    return db.get_setting("welcome_text").replace("{name}", html.escape(first_name or ""))


# ---------------- Majburiy obuna ----------------

async def get_unsubscribed(bot: Bot, user_id: int) -> list:
    """Foydalanuvchi obuna bo'lmagan faol kanallar ro'yxati."""
    if user_id in ADMIN_IDS or db.is_premium(user_id):
        return []
    missing = []
    now_ts = asyncio.get_running_loop().time()
    for ch in db.get_active_channels():
        key = (ch["chat_id"], user_id)
        if _member_cache.get(key, 0) > now_ts:
            continue
        # Zayavkali kanal: so'rov yuborgan bo'lsa yetarli (qabul qilinishi shart emas)
        if ch["join_request"] and db.has_join_request(user_id, ch["chat_id"]):
            _member_cache[key] = now_ts + MEMBER_CACHE_TTL
            continue
        try:
            member = await bot.get_chat_member(chat_ref(ch["chat_id"]), user_id)
        except Exception as e:  # bot kanalda admin bo'lmasa — foydalanuvchini to'smaymiz
            log.warning("Kanal %s ni tekshirib bo'lmadi: %s", ch["chat_id"], e)
            continue
        status = getattr(member.status, "value", member.status)
        if status in OK_STATUSES or (status == "restricted" and getattr(member, "is_member", False)):
            _member_cache[key] = now_ts + MEMBER_CACHE_TTL
            continue
        missing.append(ch)
    if len(_member_cache) > 50_000:  # xotira o'smasligi uchun eskilarini tozalash
        for k in [k for k, v in _member_cache.items() if v <= now_ts]:
            _member_cache.pop(k, None)
    return missing


def subs_keyboard(channels: list, code: str = "") -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"➕ {ch['title']}", url=ch["invite_link"])] for ch in channels]
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data=f"check:{code}"[:64])])
    if db.get_tariffs():
        rows.append([InlineKeyboardButton(text="💎 Premium — obunasiz foydalanish", callback_data="premium")])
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
        db.set_last_code(user_id, code)  # zayavka yuborilgach kino avtomatik yuboriladi
        await bot.send_message(chat_id, SUBS_TEXT, reply_markup=subs_keyboard(missing, code))
        return
    if code == db.get_last_code(user_id):
        db.set_last_code(user_id, None)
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


@router.chat_join_request()
async def on_join_request(req: ChatJoinRequest, bot: Bot):
    """Zayavka keldi: qayd qilamiz (qabul qilmaymiz). Hamma kanal bajarilgan bo'lsa — kinoni darhol yuboramiz."""
    chat_id = str(req.chat.id)
    if chat_id not in {c["chat_id"] for c in db.get_active_channels()}:
        return
    link = req.invite_link.invite_link if req.invite_link else None
    db.add_join_request(req.from_user.id, chat_id, link)
    user_chat = getattr(req, "user_chat_id", None) or req.from_user.id
    try:
        missing = await get_unsubscribed(bot, req.from_user.id)
        if missing:
            await bot.send_message(user_chat, "✅ So'rovingiz qabul qilindi!\n\nYana quyidagi kanallar qoldi 👇",
                                   reply_markup=subs_keyboard(missing, db.get_last_code(req.from_user.id) or ""))
            return
        code = db.get_last_code(req.from_user.id)
        if code:
            db.set_last_code(req.from_user.id, None)
            await bot.send_message(user_chat, "✅ So'rovingiz qabul qilindi! Mana kinongiz 👇")
            await handle_code(bot, user_chat, req.from_user.id, code)
        else:
            await bot.send_message(user_chat, "✅ So'rovingiz qabul qilindi! Endi kino kodini yuboring 🎬")
    except Exception as e:  # foydalanuvchi botni ishga tushirmagan bo'lishi mumkin — muhim emas
        log.info("Zayavkadan keyin xabar yuborilmadi (%s): %s", req.from_user.id, e)


@router.message(Command("stat"), F.from_user.id.in_(ADMIN_IDS))
async def cmd_stat(message: Message):
    s = db.stats()
    await message.answer(
        f"📊 <b>Statistika</b>\n\n👥 Foydalanuvchilar: {s['users']} (faol {s['active']}, bugun +{s['today']})\n"
        f"🎬 Kinolar: {s['movies']}\n👁 Ko'rishlar: {s['views']}\n📢 Majburiy kanallar: {s['channels']}\n"
        f"💎 Premium: {s['premium']} ta · jami {s['stars']} ⭐"
    )


# ---------------- Premium (Telegram Stars) ----------------

def premium_menu(user_id: int) -> tuple[str, InlineKeyboardMarkup | None]:
    tariffs = db.get_tariffs()
    until = db.premium_until(user_id)
    text = db.get_setting("premium_text")
    if until:
        text = f"💎 Sizda premium bor: <b>{local_time(until)}</b> gacha.\nUzaytirish mumkin 👇\n\n" + text
    if not tariffs:
        return text + "\n\n<i>Hozircha tariflar mavjud emas.</i>", None
    rows = [[InlineKeyboardButton(text=f"{t['name']} — {t['stars']} ⭐", callback_data=f"buy:{t['id']}")]
            for t in tariffs]
    rows.append([InlineKeyboardButton(text="📄 Shartlar", callback_data="terms"),
                 InlineKeyboardButton(text="💬 Yordam", callback_data="paysupport")])
    text += "\n\n<i>Xarid qilish orqali /terms shartlariga rozilik bildirasiz.</i>"
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def send_invoice(bot: Bot, chat_id: int, tariff) -> None:
    desc = (tariff["description"] or f"{tariff['days']} kunlik premium: majburiy obunasiz va reklamasiz.")[:255]
    await bot.send_invoice(
        chat_id=chat_id,
        title=f"Premium — {tariff['name']}"[:32],
        description=desc,
        payload=f"premium:{tariff['id']}:{tariff['days']}:{tariff['stars']}",
        currency="XTR",
        prices=[LabeledPrice(label=tariff["name"][:32], amount=tariff["stars"])],
        provider_token="",
    )


def parse_payload(payload: str):
    try:
        kind, tid, days, stars = payload.split(":")
        assert kind == "premium"
        return int(tid), int(days), int(stars)
    except (ValueError, AssertionError):
        return None


@router.message(Command("premium"))
async def cmd_premium(message: Message):
    db.add_user(message.from_user.id, message.from_user.full_name, message.from_user.username)
    text, kb = premium_menu(message.from_user.id)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "premium")
async def cb_premium(cb: CallbackQuery):
    text, kb = premium_menu(cb.from_user.id)
    await cb.message.answer(text, reply_markup=kb)
    await cb.answer()


@router.message(Command("terms"))
async def cmd_terms(message: Message):
    await message.answer(db.get_setting("terms_text"))


@router.message(Command("paysupport", "support"))
async def cmd_paysupport(message: Message):
    await message.answer(db.get_setting("paysupport_text") + f"\n\n🆔 Sizning ID: <code>{message.from_user.id}</code>")


@router.callback_query(F.data.in_({"terms", "paysupport"}))
async def cb_info(cb: CallbackQuery):
    if cb.data == "terms":
        await cb.message.answer(db.get_setting("terms_text"))
    else:
        await cb.message.answer(db.get_setting("paysupport_text") + f"\n\n🆔 Sizning ID: <code>{cb.from_user.id}</code>")
    await cb.answer()


@router.callback_query(F.data.startswith("buy:") | F.data.startswith("agree:"))
async def cb_buy(cb: CallbackQuery, bot: Bot):
    action, tid = cb.data.split(":", 1)
    tariff = db.get_tariff(int(tid)) if tid.isdigit() else None
    if not tariff or not tariff["is_active"]:
        await cb.answer("Bu tarif endi mavjud emas. /premium ni qayta oching", show_alert=True)
        return
    db.add_user(cb.from_user.id, cb.from_user.full_name, cb.from_user.username)
    if action == "agree":
        db.accept_terms(cb.from_user.id)
    elif not db.terms_accepted(cb.from_user.id):
        # Telegram qoidasi: xariddan oldin foydalanuvchi shartlarga rozi bo'lishi kerak
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Roziman, davom etish", callback_data=f"agree:{tariff['id']}")]])
        await cb.message.answer(db.get_setting("terms_text"), reply_markup=kb)
        await cb.answer()
        return
    await cb.answer()
    await send_invoice(bot, cb.message.chat.id, tariff)


@router.pre_checkout_query()
async def on_pre_checkout(query: PreCheckoutQuery):
    """10 soniya ichida javob berish shart — faqat tez tekshiruvlar."""
    parsed = parse_payload(query.invoice_payload)
    tariff = db.get_tariff(parsed[0]) if parsed else None
    if (not parsed or not tariff or not tariff["is_active"] or query.currency != "XTR"
            or tariff["stars"] != parsed[2] or tariff["days"] != parsed[1] or query.total_amount != parsed[2]):
        await query.answer(ok=False, error_message="Tarif o'zgargan. Iltimos, /premium orqali qayta tanlang.")
        return
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def on_paid(message: Message, bot: Bot):
    sp = message.successful_payment
    parsed = parse_payload(sp.invoice_payload)
    if sp.currency != "XTR" or not parsed:
        log.error("Noma'lum to'lov: %s", sp)
        await message.answer("⚠️ To'lov qabul qilindi, lekin tarif aniqlanmadi. /paysupport orqali murojaat qiling.")
        return
    tid, days, stars = parsed
    tariff = db.get_tariff(tid)
    until = db.add_premium(message.from_user.id, days, stars=sp.total_amount, tariff=tariff,
                           charge_id=sp.telegram_payment_charge_id)
    if until is None:  # shu to'lov avval qayd etilgan
        return
    await message.answer(
        f"✅ <b>Premium faollashtirildi!</b>\n\nAmal qilish muddati: <b>{local_time(until)}</b> gacha.\n"
        "Endi kinolarni majburiy obunasiz ko'rishingiz mumkin 🎬"
    )
    u = message.from_user
    note = (f"💎 Yangi to'lov: <b>{sp.total_amount} ⭐</b>\n"
            f"👤 {html.escape(u.full_name)} (<code>{u.id}</code>)\n📦 {html.escape(tariff['name'] if tariff else str(days) + ' kun')}")
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, note)
        except Exception:
            pass


async def premium_reminder_worker(bot: Bot) -> None:
    """Premium tugashiga 1 kun qolganda eslatadi."""
    while True:
        try:
            for row in db.users_to_remind():
                try:
                    await bot.send_message(
                        row["id"], f"⏳ Premium muddatingiz <b>{local_time(row['premium_until'])}</b> da tugaydi.\n"
                                   "Uzaytirish uchun: /premium")
                except Exception:
                    pass
                await asyncio.sleep(0.05)
        except Exception:
            log.exception("Premium eslatma xatosi")
        await asyncio.sleep(1800)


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
        total = len(ADMIN_IDS) if b["is_test"] else db.broadcast_audience(bool(b.get("skip_premium")))
        db.update_broadcast(bid, status="running", started_at=now(), total=total)
        log.info("Xabar #%s yuborilmoqda (%s ta)", bid, total)

    sent, failed, last_id = b["sent"], b["failed"], b["last_user_id"]
    delay = 1 / max(BROADCAST_RATE, 1)

    try:
        while True:
            ids = [i for i in ADMIN_IDS if i > last_id] if b["is_test"] else db.broadcast_user_ids(last_id, skip_premium=bool(b.get("skip_premium")))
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
    reminder = asyncio.create_task(premium_reminder_worker(bot))
    try:
        await bot.set_my_commands([
            BotCommand(command="start", description="Botni ishga tushirish"),
            BotCommand(command="premium", description="💎 Premium obuna"),
            BotCommand(command="terms", description="Foydalanish shartlari"),
            BotCommand(command="paysupport", description="To'lov bo'yicha yordam"),
        ])
    except Exception as e:
        log.warning("Buyruqlar menyusini o'rnatib bo'lmadi: %s", e)
    log.info("Bot ishga tushdi: @%s", BOT_USERNAME)
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        reminder.cancel()
        worker.cancel()
        try:
            await worker
        except (asyncio.CancelledError, Exception):
            pass
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
