"""🎬 Kino bot: kod bo'yicha kino, Premium (Telegram Stars obuna)."""
import asyncio
import html
import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

import database as db
from bots import common
from bots.common import admin_ids, chat_ref, is_admin, local_time, require_subscription

log = logging.getLogger("bot.kino")
router = Router(name="kino")

COMMANDS = [
    BotCommand(command="start", description="Botni ishga tushirish"),
    BotCommand(command="premium", description="💎 Premium obuna"),
    BotCommand(command="terms", description="Foydalanish shartlari"),
    BotCommand(command="paysupport", description="To'lov bo'yicha yordam"),
]


def welcome_text(first_name: str | None) -> str:
    return db.get_setting("welcome_text").replace("{name}", html.escape(first_name or ""))


class KinoHooks(common.Hooks):
    async def after_subscribed(self, bot, chat_id, user, payload, via_join):
        if payload:
            if via_join:
                await bot.send_message(chat_id, "✅ So'rovingiz qabul qilindi! Mana kinongiz 👇")
            await handle_code(bot, chat_id, user.id, payload)
        elif via_join:
            await bot.send_message(chat_id, "✅ So'rovingiz qabul qilindi! Endi kino kodini yuboring 🎬")
        else:
            await bot.send_message(chat_id, welcome_text(user.first_name))

    def extra_subs_rows(self):
        if db.get_tariffs():
            return [[InlineKeyboardButton(text="💎 Premium — obunasiz foydalanish", callback_data="premium")]]
        return []


# ---------------- Kino yuborish (kanal postidan nusxa) ----------------

async def send_movie(bot: Bot, chat_id: int, movie) -> None:
    caption = f"🎬 <b>{html.escape(movie['title'])}</b>"
    if movie["description"]:
        caption += f"\n\n{html.escape(movie['description'][:700])}"
    caption += f"\n\n🔢 Kod: <code>{html.escape(movie['code'])}</code>"
    if common.BOT_USERNAME:
        caption += f"\n🤖 @{common.BOT_USERNAME}"

    markup = None
    if common.BOT_USERNAME:
        share = f"https://t.me/share/url?url=https://t.me/{common.BOT_USERNAME}?start={movie['code']}"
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
    if not await require_subscription(bot, chat_id, user_id, code):
        return  # kod eslab qolindi: zayavka/obunadan keyin kino avtomatik yuboriladi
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



@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, bot: Bot):
    u = message.from_user
    db.add_user(u.id, u.full_name, u.username)

    # t.me/bot?start=12345 havolasi orqali kelsa — darhol kinoni beramiz
    code = db.normalize_code(command.args) if command.args else None
    if code:
        await handle_code(bot, message.chat.id, u.id, code)
        return

    if await require_subscription(bot, message.chat.id, u.id):
        await message.answer(welcome_text(u.first_name))



@router.message(Command("stat"), is_admin)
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
    await common.notify_admins(bot, note)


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
    code = db.normalize_code(message.text)
    if not code:
        await message.answer("🔢 Iltimos, faqat kino kodini yuboring (masalan: <code>48213</code>).")
        return
    await handle_code(bot, message.chat.id, u.id, code)



def setup() -> tuple[Router, list]:
    """Router va fon vazifalari (bot.py chaqiradi)."""
    common.HOOKS = KinoHooks()
    return router, [premium_reminder_worker]
